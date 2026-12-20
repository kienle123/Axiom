import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import { verifyPrivateExecutable } from '../electron/backend.mjs';
import {
  buildHardenedWebPreferences,
  classifyNavigation,
  classifyWindowOpen,
  isAllowedPermission,
  parseLoopbackOrigin,
  redactSecrets,
  validateLaunchUrl,
} from '../electron/security.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');

test('buildHardenedWebPreferences enforces strict sandbox and rejects non-.cjs preload', () => {
  const prefs = buildHardenedWebPreferences('/tmp/preload.cjs');
  assert.equal(prefs.contextIsolation, true);
  assert.equal(prefs.nodeIntegration, false);
  assert.equal(prefs.nodeIntegrationInWorker, false);
  assert.equal(prefs.nodeIntegrationInSubFrames, false);
  assert.equal(prefs.sandbox, true);
  assert.equal(prefs.webSecurity, true);
  assert.equal(prefs.allowRunningInsecureContent, false);
  assert.equal(prefs.webviewTag, false);
  assert.equal(prefs.navigateOnDragDrop, false);
  assert.equal(Object.isFrozen(prefs), true);

  assert.throws(() => buildHardenedWebPreferences('/tmp/preload.mjs'));
});

test('validateLaunchUrl and parseLoopbackOrigin validate loopback #axiom_token URLs strictly', () => {
  assert.equal(parseLoopbackOrigin('http://127.0.0.1:8000'), 'http://127.0.0.1:8000');
  assert.equal(parseLoopbackOrigin('http://127.0.0.1:8000/'), 'http://127.0.0.1:8000');
  assert.throws(() => parseLoopbackOrigin('https://127.0.0.1:8000'));
  assert.throws(() => parseLoopbackOrigin('http://localhost:8000'));
  assert.throws(() => parseLoopbackOrigin('http://user:pass@127.0.0.1:8000'));
  assert.throws(() => parseLoopbackOrigin('http://127.0.0.1:8000/extra'));

  const valid = validateLaunchUrl('http://127.0.0.1:8000/#axiom_token=AbCdEfGhIjKlMnOpQrStUv');
  assert.deepEqual(valid, {
    origin: 'http://127.0.0.1:8000',
    port: 8000,
    launchUrl: 'http://127.0.0.1:8000/#axiom_token=AbCdEfGhIjKlMnOpQrStUv',
  });

  for (const bad of [
    'https://127.0.0.1:8000/#axiom_token=AbCdEfGhIjKlMnOpQrStUv',
    'file:///index.html#axiom_token=AbCdEfGhIjKlMnOpQrStUv',
    'http://localhost:8000/#axiom_token=AbCdEfGhIjKlMnOpQrStUv',
    'http://evil.com:8000/#axiom_token=AbCdEfGhIjKlMnOpQrStUv',
    'http://127.0.0.1:8000/#axiom_token=too_short',
    'http://user@127.0.0.1:8000/#axiom_token=AbCdEfGhIjKlMnOpQrStUv',
    'http://127.0.0.1:99999/#axiom_token=AbCdEfGhIjKlMnOpQrStUv',
  ]) {
    assert.throws(() => validateLaunchUrl(bad), `Expected rejection for ${bad}`);
  }
});

test('classifyNavigation permits same-origin loopback, opens safe externals, and denies unsafe schemes', () => {
  const origin = 'http://127.0.0.1:8000';

  assert.deepEqual(classifyNavigation('http://127.0.0.1:8000/?view=visualize', origin), {
    action: 'allow',
  });
  assert.deepEqual(classifyNavigation('https://arxiv.org/abs/1508.05949', origin), {
    action: 'external',
    url: 'https://arxiv.org/abs/1508.05949',
  });
  assert.deepEqual(classifyNavigation('zotero://select/items/1_ABCD2345', origin), {
    action: 'external',
    url: 'zotero://select/items/1_ABCD2345',
  });

  for (const denied of [
    'file:///etc/passwd',
    'javascript:alert(1)',
    'data:text/html,<h1>x</h1>',
    'http://127.0.0.1:9999/',
    'http://localhost:8000/',
    'https://user:secret@arxiv.org/',
  ]) {
    assert.deepEqual(classifyNavigation(denied, origin), { action: 'deny' });
  }
});

test('classifyWindowOpen allows only visualization and PDF child windows on expected loopback origin', () => {
  const origin = 'http://127.0.0.1:8000';

  const viz = classifyWindowOpen('http://127.0.0.1:8000/?view=visualize', origin);
  assert.equal(viz.action, 'allow-child');
  assert.equal(viz.kind, 'visualize');

  const pdf = classifyWindowOpen('http://127.0.0.1:8000/api/documents/doc_1/pdf#page=4', origin);
  assert.equal(pdf.action, 'allow-child');
  assert.equal(pdf.kind, 'pdf');

  assert.deepEqual(classifyWindowOpen('https://arxiv.org/pdf/1508.05949v1', origin), {
    action: 'external',
    url: 'https://arxiv.org/pdf/1508.05949v1',
  });

  for (const denied of [
    'http://127.0.0.1:8000/api/export',
    'http://127.0.0.1:8000/other',
    'http://127.0.0.1:9999/?view=visualize',
    'javascript:window.open()',
    'file:///tmp/test.pdf',
  ]) {
    assert.deepEqual(classifyWindowOpen(denied, origin), { action: 'deny' });
  }
});

test('isAllowedPermission allows clipboard-sanitized-write only on expected origin', () => {
  const origin = 'http://127.0.0.1:8000';
  assert.equal(isAllowedPermission('clipboard-sanitized-write', origin, origin), true);
  assert.equal(isAllowedPermission('clipboard-sanitized-write', 'https://evil.com', origin), false);
  assert.equal(isAllowedPermission('media', origin, origin), false);
  assert.equal(isAllowedPermission('geolocation', origin, origin), false);
  assert.equal(isAllowedPermission('notifications', origin, origin), false);
});

test('redactSecrets scrubs bootstrap tokens, auth headers, env secrets, and bootstrap codes', () => {
  const raw =
    'http://127.0.0.1:8000/#axiom_token=SecretCode123456789 X-Axiom-Token: MasterSecret123 AXIOM_AUTH_TOKEN=EnvSecret99 {"code": "Bootstrap999"}';
  const cleaned = redactSecrets(raw);
  assert.equal(cleaned.includes('SecretCode123456789'), false);
  assert.equal(cleaned.includes('MasterSecret123'), false);
  assert.equal(cleaned.includes('EnvSecret99'), false);
  assert.equal(cleaned.includes('Bootstrap999'), false);
  assert.match(cleaned, /#axiom_token=\[REDACTED\]/);
  assert.match(cleaned, /"code": "\[REDACTED\]"/);
});

test('verifyPrivateExecutable validates ownership, non-symlink paths, and private modes', () => {
  const tempRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'axiom-electron-priv-'));
  try {
    const safeDir = path.join(tempRoot, 'safe');
    fs.mkdirSync(safeDir, { mode: 0o700 });
    const safeBin = path.join(safeDir, 'axiomctl');
    fs.writeFileSync(safeBin, '#!/bin/sh\nexit 0\n', { mode: 0o700 });
    assert.equal(verifyPrivateExecutable(safeBin), safeBin);

    const nonExecBin = path.join(safeDir, 'nonexec');
    fs.writeFileSync(nonExecBin, '#!/bin/sh\nexit 0\n', { mode: 0o600 });
    assert.throws(() => verifyPrivateExecutable(nonExecBin));

    const symlinkBin = path.join(safeDir, 'symlink');
    fs.symlinkSync(safeBin, symlinkBin);
    assert.throws(() => verifyPrivateExecutable(symlinkBin));

    const looseDir = path.join(tempRoot, 'loose');
    fs.mkdirSync(looseDir, { mode: 0o755 });
    fs.chmodSync(looseDir, 0o775);
    const binInLooseDir = path.join(looseDir, 'axiomctl');
    fs.writeFileSync(binInLooseDir, '#!/bin/sh\nexit 0\n', { mode: 0o700 });
    assert.throws(() => verifyPrivateExecutable(binInLooseDir));
  } finally {
    fs.rmSync(tempRoot, { recursive: true, force: true });
  }
});

test('electron/preload.cjs exposes only frozen axiomDesktop metadata without Node APIs', () => {
  const preloadSource = fs.readFileSync(path.join(ROOT, 'electron', 'preload.cjs'), 'utf8');
  assert.match(preloadSource, /contextBridge\.exposeInMainWorld\(/);
  assert.match(preloadSource, /'axiomDesktop'/);
  for (const forbidden of ['ipcRenderer', 'node:fs', "require('fs')", 'child_process', 'process.env']) {
    assert.equal(
      preloadSource.includes(forbidden),
      false,
      `preload.cjs must not reference ${forbidden}`,
    );
  }
});
