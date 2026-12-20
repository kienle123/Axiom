import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { app, BrowserWindow, dialog, Menu, screen, session, shell } from 'electron';

import { createBackendController } from './backend.mjs';
import { buildApplicationMenu } from './menu.mjs';
import {
  buildHardenedWebPreferences,
  classifyNavigation,
  classifyWindowOpen,
  isAllowedLoopbackOrigin,
  isAllowedPermission,
  redactSecrets,
} from './security.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const APP_ROOT = path.resolve(__dirname, '..');
const PRELOAD_PATH = path.join(__dirname, 'preload.cjs');
const DEV_ICON_PATH = path.join(APP_ROOT, 'output', 'desktop-assets', 'icon.png');
const DEFAULT_WINDOW_BOUNDS = { width: 1440, height: 920 };
const MIN_WINDOW_WIDTH = 1024;
const MIN_WINDOW_HEIGHT = 680;

let expectedOrigin = null;
let mainWindow = null;
let openingMainWindow = null;
let quitCleanupRunning = false;
let quitCleanupDone = false;

app.setName('Axiom');

const singleInstanceLock = app.requestSingleInstanceLock();
if (!singleInstanceLock) {
  app.quit();
}

const backend = createBackendController({
  appRoot: APP_ROOT,
  isPackaged: app.isPackaged,
});

function safeOrigin(urlString) {
  if (typeof urlString !== 'string' || !urlString) {
    return null;
  }
  try {
    return new URL(urlString).origin;
  } catch {
    return null;
  }
}

function windowStatePath() {
  return path.join(app.getPath('userData'), 'window-state.json');
}

function loadWindowState() {
  const fallback = { ...DEFAULT_WINDOW_BOUNDS, isMaximized: false };
  try {
    const raw = fs.readFileSync(windowStatePath(), 'utf8');
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') {
      return fallback;
    }
    const width =
      typeof parsed.width === 'number' && Number.isFinite(parsed.width)
        ? Math.max(MIN_WINDOW_WIDTH, Math.round(parsed.width))
        : DEFAULT_WINDOW_BOUNDS.width;
    const height =
      typeof parsed.height === 'number' && Number.isFinite(parsed.height)
        ? Math.max(MIN_WINDOW_HEIGHT, Math.round(parsed.height))
        : DEFAULT_WINDOW_BOUNDS.height;
    const hasCoords =
      typeof parsed.x === 'number' &&
      Number.isFinite(parsed.x) &&
      typeof parsed.y === 'number' &&
      Number.isFinite(parsed.y);
    const candidate = hasCoords
      ? { width, height, x: Math.round(parsed.x), y: Math.round(parsed.y) }
      : { width, height };
    const display = hasCoords
      ? screen.getDisplayMatching({
          x: candidate.x,
          y: candidate.y,
          width: candidate.width,
          height: candidate.height,
        })
      : screen.getPrimaryDisplay();
    const area = display.workArea;
    const clampedWidth = Math.min(candidate.width, area.width);
    const clampedHeight = Math.min(candidate.height, area.height);
    if (hasCoords) {
      const x = Math.min(Math.max(candidate.x, area.x), area.x + Math.max(0, area.width - clampedWidth));
      const y = Math.min(Math.max(candidate.y, area.y), area.y + Math.max(0, area.height - clampedHeight));
      return {
        width: clampedWidth,
        height: clampedHeight,
        x,
        y,
        isMaximized: Boolean(parsed.isMaximized),
      };
    }
    return {
      width: clampedWidth,
      height: clampedHeight,
      isMaximized: Boolean(parsed.isMaximized),
    };
  } catch {
    return fallback;
  }
}

function saveWindowState(win) {
  if (!win || win.isDestroyed()) {
    return;
  }
  try {
    const isMaximized = win.isMaximized();
    const bounds = isMaximized ? win.getNormalBounds() : win.getBounds();
    const payload = {
      width: bounds.width,
      height: bounds.height,
      x: bounds.x,
      y: bounds.y,
      isMaximized,
    };
    const stateFile = windowStatePath();
    fs.mkdirSync(path.dirname(stateFile), { recursive: true, mode: 0o700 });
    fs.writeFileSync(stateFile, JSON.stringify(payload, null, 2), { encoding: 'utf8', mode: 0o600 });
  } catch {
    // Best-effort UI geometry persistence only.
  }
}

function wireMainWindowState(win) {
  let saveTimer = null;
  const scheduleSave = () => {
    if (saveTimer) {
      clearTimeout(saveTimer);
    }
    saveTimer = setTimeout(() => saveWindowState(win), 250);
  };
  win.on('resize', scheduleSave);
  win.on('move', scheduleSave);
  win.on('close', () => {
    if (saveTimer) {
      clearTimeout(saveTimer);
      saveTimer = null;
    }
    saveWindowState(win);
  });
}

async function promptStartupFailure(title, detail) {
  const safeDetail = redactSecrets(detail || 'Unable to reach local Axiom backend.');
  const { response } = await dialog.showMessageBox({
    type: 'error',
    title,
    message: title,
    detail: safeDetail,
    buttons: ['Retry', 'Quit'],
    defaultId: 0,
    cancelId: 1,
  });
  return response === 0;
}

async function loadWorkspaceIntoWindow(win) {
  const sessionInfo = await backend.ensureRunning();
  expectedOrigin = sessionInfo.origin;
  await win.loadURL(sessionInfo.launchUrl);
}

async function openMainWindow() {
  if (mainWindow && !mainWindow.isDestroyed()) {
    if (mainWindow.isMinimized()) {
      mainWindow.restore();
    }
    mainWindow.show();
    mainWindow.focus();
    return mainWindow;
  }
  if (openingMainWindow) {
    return openingMainWindow;
  }

  openingMainWindow = (async () => {
    let sessionInfo;
    while (!sessionInfo) {
      try {
        sessionInfo = await backend.ensureRunning();
        expectedOrigin = sessionInfo.origin;
      } catch (err) {
        const retry = await promptStartupFailure(
          'Axiom could not start',
          err instanceof Error ? err.message : String(err),
        );
        if (!retry) {
          app.quit();
          return null;
        }
      }
    }

    const savedState = loadWindowState();
    const win = new BrowserWindow({
      width: savedState.width,
      height: savedState.height,
      ...(typeof savedState.x === 'number' && typeof savedState.y === 'number'
        ? { x: savedState.x, y: savedState.y }
        : {}),
      minWidth: MIN_WINDOW_WIDTH,
      minHeight: MIN_WINDOW_HEIGHT,
      title: 'Axiom',
      backgroundColor: '#f8faf8',
      show: false,
      webPreferences: buildHardenedWebPreferences(PRELOAD_PATH),
    });

    mainWindow = win;
    wireMainWindowState(win);

    let shown = false;
    const showWindow = () => {
      if (shown || win.isDestroyed()) {
        return;
      }
      shown = true;
      if (savedState.isMaximized) {
        win.maximize();
      }
      win.show();
      win.focus();
    };
    const showTimer = setTimeout(showWindow, 2500);
    win.once('ready-to-show', () => {
      clearTimeout(showTimer);
      showWindow();
    });
    win.once('closed', () => {
      clearTimeout(showTimer);
      if (mainWindow === win) {
        mainWindow = null;
      }
    });

    win.webContents.on(
      'did-fail-load',
      async (_event, errorCode, errorDescription, validatedURL, isMainFrame) => {
        if (!isMainFrame || errorCode === -3 || win.isDestroyed()) {
          return;
        }
        const target = redactSecrets(validatedURL || '');
        const retry = await promptStartupFailure(
          'Axiom failed to load workspace',
          `${errorDescription} (${errorCode})${target ? ` at ${target}` : ''}`,
        );
        if (retry && !win.isDestroyed()) {
          try {
            await loadWorkspaceIntoWindow(win);
          } catch (err) {
            await promptStartupFailure(
              'Axiom reconnect failed',
              err instanceof Error ? err.message : String(err),
            );
          }
        }
      },
    );

    await win.loadURL(sessionInfo.launchUrl);
    return win;
  })();

  try {
    return await openingMainWindow;
  } finally {
    openingMainWindow = null;
  }
}

async function reconnectWorkspace() {
  if (!mainWindow || mainWindow.isDestroyed()) {
    await openMainWindow();
    return;
  }
  try {
    await loadWorkspaceIntoWindow(mainWindow);
    mainWindow.focus();
  } catch (err) {
    await promptStartupFailure('Axiom reconnect failed', err instanceof Error ? err.message : String(err));
  }
}

app.on('web-contents-created', (_event, contents) => {
  contents.on('will-attach-webview', (event) => {
    event.preventDefault();
  });

  contents.on('will-navigate', (event, url) => {
    const decision = classifyNavigation(url, expectedOrigin);
    if (decision.action === 'allow') {
      return;
    }
    event.preventDefault();
    if (decision.action === 'external') {
      void shell.openExternal(decision.url);
    }
  });

  contents.on('will-redirect', (event, url) => {
    if (!isAllowedLoopbackOrigin(url, expectedOrigin)) {
      event.preventDefault();
    }
  });

  contents.setWindowOpenHandler(({ url }) => {
    const decision = classifyWindowOpen(url, expectedOrigin);
    if (decision.action === 'allow-child') {
      return {
        action: 'allow',
        overrideBrowserWindowOptions: {
          width: decision.width,
          height: decision.height,
          title: decision.title,
          backgroundColor: '#f8faf8',
          autoHideMenuBar: true,
          webPreferences: buildHardenedWebPreferences(PRELOAD_PATH),
        },
      };
    }
    if (decision.action === 'external') {
      void shell.openExternal(decision.url);
    }
    return { action: 'deny' };
  });
});

if (singleInstanceLock) {
  app.on('second-instance', () => {
    void openMainWindow();
  });

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      void openMainWindow();
    } else if (mainWindow && !mainWindow.isDestroyed()) {
      if (mainWindow.isMinimized()) {
        mainWindow.restore();
      }
      mainWindow.show();
      mainWindow.focus();
    }
  });

  app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') {
      app.quit();
    }
  });

  app.on('before-quit', async (event) => {
    if (quitCleanupDone || quitCleanupRunning) {
      return;
    }
    event.preventDefault();
    quitCleanupRunning = true;
    try {
      await backend.stopOwned();
    } finally {
      quitCleanupDone = true;
      quitCleanupRunning = false;
      app.quit();
    }
  });

  app.whenReady().then(async () => {
    if (process.platform === 'darwin' && !app.isPackaged && fs.existsSync(DEV_ICON_PATH)) {
      app.dock?.setIcon(DEV_ICON_PATH);
    }

    await session.defaultSession.setProxy({ mode: 'direct' });

    session.defaultSession.setPermissionRequestHandler((wc, permission, callback, details) => {
      const origin = safeOrigin(details?.requestingUrl || wc?.getURL());
      callback(isAllowedPermission(permission, origin, expectedOrigin));
    });

    session.defaultSession.setPermissionCheckHandler((_wc, permission, requestingOrigin) => {
      return isAllowedPermission(permission, requestingOrigin, expectedOrigin);
    });

    session.defaultSession.on('will-download', (event, item) => {
      if (!isAllowedLoopbackOrigin(item.getURL(), expectedOrigin)) {
        event.preventDefault();
      }
    });

    Menu.setApplicationMenu(
      buildApplicationMenu({
        onReloadConnection: () => {
          void reconnectWorkspace();
        },
        onOpenMainWindow: () => {
          void openMainWindow();
        },
        isDev: !app.isPackaged,
      }),
    );

    await openMainWindow();
  });
}
