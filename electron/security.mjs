/**
 * Pure, framework-free security policy helpers for the Axiom Electron shell.
 * Keeping these checks dependency-free allows deterministic Node unit tests
 * across macOS and headless Linux CI.
 */

const LAUNCH_URL_PATTERN = /^http:\/\/127\.0\.0\.1:(\d+)\/#axiom_token=([A-Za-z0-9._~-]{16,})$/;
const PDF_CHILD_PATH_PATTERN = /^\/api\/documents\/[^/]+\/pdf$/;

function tryParseUrl(urlString) {
  if (typeof urlString !== 'string' || !urlString.trim()) {
    return null;
  }
  try {
    return new URL(urlString);
  } catch {
    return null;
  }
}

export function buildHardenedWebPreferences(preloadPath) {
  if (typeof preloadPath !== 'string' || !preloadPath.endsWith('.cjs')) {
    throw new Error('Electron preload must be a CommonJS .cjs file when sandbox is enabled');
  }
  return Object.freeze({
    preload: preloadPath,
    contextIsolation: true,
    nodeIntegration: false,
    nodeIntegrationInWorker: false,
    nodeIntegrationInSubFrames: false,
    sandbox: true,
    webSecurity: true,
    allowRunningInsecureContent: false,
    webviewTag: false,
    navigateOnDragDrop: false,
    spellcheck: true,
  });
}

export function parseLoopbackOrigin(urlString) {
  const parsed = tryParseUrl(urlString);
  if (!parsed) {
    throw new Error('Invalid loopback origin URL');
  }
  if (parsed.protocol !== 'http:' || parsed.hostname !== '127.0.0.1') {
    throw new Error('Loopback origin must use http://127.0.0.1');
  }
  if (parsed.username || parsed.password) {
    throw new Error('Loopback origin must not contain credentials');
  }
  if (parsed.pathname !== '/' || parsed.search || parsed.hash) {
    throw new Error('Loopback origin must not contain path, query, or fragment');
  }
  const portMatch = /^http:\/\/127\.0\.0\.1:(\d+)\/?$/.exec(urlString);
  if (!portMatch) {
    throw new Error('Loopback origin must specify an explicit TCP port');
  }
  const port = Number.parseInt(portMatch[1], 10);
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error('Loopback port must be between 1 and 65535');
  }
  return parsed.origin;
}

export function validateLaunchUrl(urlString) {
  if (typeof urlString !== 'string') {
    throw new Error('Launch URL must be a string');
  }
  const match = LAUNCH_URL_PATTERN.exec(urlString.trim());
  if (!match) {
    throw new Error('Launch URL did not match expected http://127.0.0.1:<port>/#axiom_token=... format');
  }
  const port = Number.parseInt(match[1], 10);
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error('Launch URL port must be between 1 and 65535');
  }
  const origin = parseLoopbackOrigin(`http://127.0.0.1:${port}`);
  return {
    origin,
    port,
    launchUrl: `${origin}/#axiom_token=${match[2]}`,
  };
}

export function isAllowedLoopbackOrigin(urlString, expectedOrigin) {
  let normalizedOrigin;
  try {
    normalizedOrigin = parseLoopbackOrigin(expectedOrigin);
  } catch {
    return false;
  }
  const parsed = tryParseUrl(urlString);
  if (!parsed) {
    return false;
  }
  return (
    parsed.protocol === 'http:' && parsed.origin === normalizedOrigin && !parsed.username && !parsed.password
  );
}

function isLoopbackHost(hostname) {
  const lower = hostname.toLowerCase();
  return (
    lower === 'localhost' ||
    lower.endsWith('.localhost') ||
    lower === '127.0.0.1' ||
    lower.startsWith('127.') ||
    lower === '::1' ||
    lower === '[::1]' ||
    lower === '0.0.0.0'
  );
}

export function isSafeExternalUrl(urlString) {
  const parsed = tryParseUrl(urlString);
  if (!parsed || parsed.username || parsed.password) {
    return false;
  }
  if (parsed.protocol === 'zotero:') {
    return true;
  }
  if (parsed.protocol === 'https:') {
    return Boolean(parsed.hostname);
  }
  if (parsed.protocol === 'http:') {
    return Boolean(parsed.hostname) && !isLoopbackHost(parsed.hostname);
  }
  return false;
}

export function classifyNavigation(urlString, expectedOrigin) {
  if (isAllowedLoopbackOrigin(urlString, expectedOrigin)) {
    return { action: 'allow' };
  }
  if (isSafeExternalUrl(urlString)) {
    return { action: 'external', url: urlString };
  }
  return { action: 'deny' };
}

export function classifyWindowOpen(urlString, expectedOrigin) {
  const parsed = tryParseUrl(urlString);
  if (!parsed) {
    return { action: 'deny' };
  }
  if (isAllowedLoopbackOrigin(urlString, expectedOrigin)) {
    if (parsed.pathname === '/' && parsed.searchParams.get('view') === 'visualize') {
      return {
        action: 'allow-child',
        kind: 'visualize',
        title: 'Axiom — Visualization',
        width: 920,
        height: 760,
      };
    }
    if (PDF_CHILD_PATH_PATTERN.test(parsed.pathname)) {
      return {
        action: 'allow-child',
        kind: 'pdf',
        title: 'Axiom — PDF',
        width: 1080,
        height: 840,
      };
    }
    return { action: 'deny' };
  }
  if (isSafeExternalUrl(urlString)) {
    return { action: 'external', url: urlString };
  }
  return { action: 'deny' };
}

export function isAllowedPermission(permission, requestingOrigin, expectedOrigin) {
  let normalizedOrigin;
  try {
    normalizedOrigin = parseLoopbackOrigin(expectedOrigin);
  } catch {
    return false;
  }
  return permission === 'clipboard-sanitized-write' && requestingOrigin === normalizedOrigin;
}

export function redactSecrets(text) {
  if (typeof text !== 'string') {
    return '';
  }
  return text
    .replace(/(#axiom_token=)[^\s"'&]+/g, '$1[REDACTED]')
    .replace(/(X-Axiom-Token\s*[:=]\s*)\S+/gi, '$1[REDACTED]')
    .replace(/(AXIOM_AUTH_TOKEN=)\S+/g, '$1[REDACTED]')
    .replace(/("code"\s*:\s*")[^"]+(")/g, '$1[REDACTED]$2');
}
