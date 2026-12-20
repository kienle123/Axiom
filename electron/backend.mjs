import { execFile as execFileCallback, spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { promisify } from 'node:util';

import { redactSecrets, validateLaunchUrl } from './security.mjs';

const execFile = promisify(execFileCallback);
const DEFAULT_PORT = 8000;
const HEALTH_POLL_INTERVAL_MS = 250;
const HEALTH_POLL_TIMEOUT_MS = 35_000;
const MAX_HTTP_JSON_BYTES = 1024 * 1024;
const STOP_GRACE_MS = 5000;

function resolveExpectedUid(uid) {
  if (typeof uid === 'number') {
    return uid;
  }
  return typeof process.getuid === 'function' ? process.getuid() : null;
}

export function verifyPrivateExecutable(controlPath, { uid } = {}) {
  if (typeof controlPath !== 'string' || !controlPath.trim()) {
    throw new Error('Control executable path must be non-empty');
  }
  const resolved = path.resolve(controlPath);
  const parentDir = path.dirname(resolved);
  const expectedUid = resolveExpectedUid(uid);

  let parentStat;
  try {
    parentStat = fs.lstatSync(parentDir);
  } catch (err) {
    throw new Error(`Service directory not accessible: ${err.message}`, { cause: err });
  }
  if (parentStat.isSymbolicLink() || !parentStat.isDirectory()) {
    throw new Error(`Refusing non-directory or symlinked service directory: ${parentDir}`);
  }
  if (expectedUid !== null && parentStat.uid !== expectedUid) {
    throw new Error(`Service directory is not owned by the current user: ${parentDir}`);
  }
  if (process.platform !== 'win32' && (parentStat.mode & 0o022) !== 0) {
    throw new Error(`Service directory has unsafe write permissions: ${parentDir}`);
  }

  let fileStat;
  try {
    fileStat = fs.lstatSync(resolved);
  } catch (err) {
    throw new Error(`Service executable not found: ${err.message}`, { cause: err });
  }
  if (fileStat.isSymbolicLink() || !fileStat.isFile()) {
    throw new Error(`Refusing missing or symlinked service executable: ${resolved}`);
  }
  if (expectedUid !== null && fileStat.uid !== expectedUid) {
    throw new Error(`Service executable is not owned by the current user: ${resolved}`);
  }
  if (process.platform !== 'win32') {
    if ((fileStat.mode & 0o100) === 0) {
      throw new Error(`Service executable is not owner-executable: ${resolved}`);
    }
    if ((fileStat.mode & 0o022) !== 0) {
      throw new Error(`Service executable has unsafe write permissions: ${resolved}`);
    }
  }
  return resolved;
}

function readPrivateTokenFile(tokenPath, { uid } = {}) {
  const expectedUid = resolveExpectedUid(uid);
  let stat;
  try {
    stat = fs.lstatSync(tokenPath);
  } catch (err) {
    throw new Error(`Auth token file unavailable at ${tokenPath}: ${err.message}`, { cause: err });
  }
  if (stat.isSymbolicLink() || !stat.isFile()) {
    throw new Error(`Refusing symlinked or non-regular auth token file: ${tokenPath}`);
  }
  if (expectedUid !== null && stat.uid !== expectedUid) {
    throw new Error(`Auth token file is not owned by current user: ${tokenPath}`);
  }
  if (process.platform !== 'win32' && (stat.mode & 0o077) !== 0) {
    throw new Error(`Auth token file permissions must be private (0600): ${tokenPath}`);
  }
  const value = fs.readFileSync(tokenPath, 'utf8').trim();
  if (value.length < 16) {
    throw new Error(`Auth token in ${tokenPath} is shorter than minimum length`);
  }
  return value;
}

export async function httpJsonLocalhost(port, method, urlPath, headers = {}) {
  return new Promise((resolve, reject) => {
    const req = http.request(
      {
        host: '127.0.0.1',
        port,
        path: urlPath,
        method,
        headers,
        timeout: 3000,
      },
      (res) => {
        const chunks = [];
        let totalBytes = 0;
        res.on('data', (chunk) => {
          totalBytes += chunk.length;
          if (totalBytes > MAX_HTTP_JSON_BYTES) {
            req.destroy(new Error('Localhost JSON response exceeded safety limit'));
            return;
          }
          chunks.push(chunk);
        });
        res.on('end', () => {
          const raw = Buffer.concat(chunks).toString('utf8');
          let body = null;
          if (raw) {
            try {
              body = JSON.parse(raw);
            } catch {
              body = null;
            }
          }
          resolve({ statusCode: res.statusCode ?? 0, body });
        });
      },
    );
    req.on('timeout', () => {
      req.destroy(new Error(`Localhost request timed out for ${method} ${urlPath}`));
    });
    req.on('error', reject);
    req.end();
  });
}

export async function startViaLaunchAgent(controlPath) {
  const verified = verifyPrivateExecutable(controlPath);
  let stdout;
  try {
    ({ stdout } = await execFile(verified, ['start', '--with-auth'], {
      timeout: 45_000,
      maxBuffer: 1024 * 1024,
      env: process.env,
    }));
  } catch (err) {
    const detail = redactSecrets(err?.stderr || err?.message || 'Unknown service error');
    throw new Error(`Failed to start Axiom service via axiomctl: ${detail}`, { cause: err });
  }

  let payload;
  try {
    payload = JSON.parse(stdout);
  } catch (err) {
    throw new Error('axiomctl start --with-auth did not return valid JSON', { cause: err });
  }
  const validated = validateLaunchUrl(payload?.launch_url);
  return {
    mode: 'launchd',
    origin: validated.origin,
    launchUrl: validated.launchUrl,
    port: validated.port,
  };
}

export async function mintBootstrapUrl(port, dataDir, env = process.env) {
  const envToken = typeof env.AXIOM_AUTH_TOKEN === 'string' ? env.AXIOM_AUTH_TOKEN.trim() : '';
  const token = envToken ? envToken : readPrivateTokenFile(path.join(dataDir, '.auth_token'));
  if (token.length < 16) {
    throw new Error('AXIOM_AUTH_TOKEN must be at least 16 characters');
  }
  const { statusCode, body } = await httpJsonLocalhost(port, 'POST', '/api/auth/bootstrap', {
    'X-Axiom-Token': token,
  });
  if (statusCode !== 200 || typeof body?.code !== 'string' || body.code.length < 16) {
    throw new Error(`Failed to mint local bootstrap code (HTTP ${statusCode})`);
  }
  const validated = validateLaunchUrl(`http://127.0.0.1:${port}/#axiom_token=${body.code}`);
  return {
    origin: validated.origin,
    launchUrl: validated.launchUrl,
    port: validated.port,
  };
}

async function probeHealth(port) {
  try {
    const { statusCode, body } = await httpJsonLocalhost(port, 'GET', '/api/health');
    if (statusCode === 200 && body && body.application === 'axiom') {
      return body;
    }
  } catch {
    return null;
  }
  return null;
}

function resolveDefaultDataDir({ appRoot, env, platform }) {
  if (typeof env.AXIOM_DATA_DIR === 'string' && env.AXIOM_DATA_DIR.trim()) {
    return path.resolve(env.AXIOM_DATA_DIR.trim());
  }
  if (platform === 'darwin') {
    const launchdData = path.join(os.homedir(), 'Library', 'Application Support', 'Axiom', 'data');
    if (fs.existsSync(path.join(launchdData, 'knowledge.sqlite'))) {
      return launchdData;
    }
  }
  return path.join(appRoot, 'data');
}

function resolvePort(env) {
  const raw = env.AXIOM_PORT ?? String(DEFAULT_PORT);
  const port = Number.parseInt(String(raw), 10);
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error(`AXIOM_PORT must be an integer between 1 and 65535 (got ${raw})`);
  }
  return port;
}

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export function createBackendController({
  appRoot,
  isPackaged = false,
  env = process.env,
  platform = process.platform,
} = {}) {
  let ownedChild = null;
  let pendingStart = null;

  function launchdControlPath() {
    return path.join(os.homedir(), 'Library', 'Application Support', 'Axiom', 'axiomctl');
  }

  function hasLaunchdControl(controlPath) {
    try {
      fs.lstatSync(controlPath);
      return true;
    } catch {
      return false;
    }
  }

  async function ensureLocalFallback() {
    const port = resolvePort(env);
    const dataDir = resolveDefaultDataDir({ appRoot, env, platform });

    const existingHealth = await probeHealth(port);
    if (existingHealth) {
      const targetDataDir =
        typeof existingHealth.data_dir === 'string' && existingHealth.data_dir
          ? existingHealth.data_dir
          : dataDir;
      const auth = await mintBootstrapUrl(port, targetDataDir, env);
      return { mode: 'local-existing', ...auth };
    }

    const pythonBin =
      (typeof env.AXIOM_DESKTOP_PYTHON === 'string' && env.AXIOM_DESKTOP_PYTHON.trim()) ||
      path.join(appRoot, '.venv', 'bin', 'python');
    if (isPackaged && !env.AXIOM_DESKTOP_PYTHON && !fs.existsSync(pythonBin)) {
      throw new Error(
        'Axiom background service is not installed yet. Install it from the repository checkout via .venv/bin/python scripts/macos/service.py install.',
      );
    }
    if (!fs.existsSync(pythonBin)) {
      throw new Error(
        `Python runtime not found at ${pythonBin}. Run npm run build and ensure .venv exists or install the macOS service.`,
      );
    }

    const child = spawn(pythonBin, ['-m', 'backend.run', '--port', String(port), '--data-dir', dataDir], {
      cwd: appRoot,
      env: { ...env, AXIOM_DATA_DIR: dataDir },
      stdio: ['ignore', 'pipe', 'pipe'],
      detached: false,
    });
    ownedChild = child;

    let recentLogs = '';
    const appendLog = (chunk) => {
      recentLogs = (recentLogs + chunk.toString('utf8')).slice(-4096);
    };
    child.stdout?.on('data', appendLog);
    child.stderr?.on('data', appendLog);

    let exited = false;
    let exitInfo = '';
    child.once('exit', (code, signal) => {
      exited = true;
      exitInfo = `code=${code ?? 'null'} signal=${signal ?? 'null'}`;
      if (ownedChild === child) {
        ownedChild = null;
      }
    });

    const deadline = Date.now() + HEALTH_POLL_TIMEOUT_MS;
    while (Date.now() < deadline) {
      if (exited) {
        const detail = redactSecrets(recentLogs.trim());
        throw new Error(`Local Axiom backend exited prematurely (${exitInfo})${detail ? `: ${detail}` : ''}`);
      }
      const health = await probeHealth(port);
      if (health) {
        const targetDataDir =
          typeof health.data_dir === 'string' && health.data_dir ? health.data_dir : dataDir;
        const auth = await mintBootstrapUrl(port, targetDataDir, env);
        return { mode: 'local-spawned', ...auth };
      }
      await delay(HEALTH_POLL_INTERVAL_MS);
    }

    await stopOwned();
    const detail = redactSecrets(recentLogs.trim());
    throw new Error(
      `Timed out waiting for local Axiom backend on port ${port}${detail ? `: ${detail}` : ''}`,
    );
  }

  async function ensureRunning() {
    if (pendingStart) {
      return pendingStart;
    }
    pendingStart = (async () => {
      const forceLocal = env.AXIOM_DESKTOP_BACKEND === 'local';
      const controlPath = launchdControlPath();
      if (platform === 'darwin' && !forceLocal && hasLaunchdControl(controlPath)) {
        return startViaLaunchAgent(controlPath);
      }
      return ensureLocalFallback();
    })();
    try {
      return await pendingStart;
    } finally {
      pendingStart = null;
    }
  }

  async function stopOwned() {
    const child = ownedChild;
    if (!child || child.exitCode !== null || child.killed) {
      ownedChild = null;
      return;
    }
    ownedChild = null;
    await new Promise((resolve) => {
      const timer = setTimeout(() => {
        try {
          child.kill('SIGKILL');
        } catch {
          // Ignore ESRCH if child exited concurrently.
        }
        resolve();
      }, STOP_GRACE_MS);

      child.once('exit', () => {
        clearTimeout(timer);
        resolve();
      });

      try {
        child.kill('SIGTERM');
      } catch {
        clearTimeout(timer);
        resolve();
      }
    });
  }

  return {
    ensureRunning,
    stopOwned,
  };
}
