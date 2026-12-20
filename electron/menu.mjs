import { Menu } from 'electron';

export function buildApplicationMenu({
  onReloadConnection,
  onOpenMainWindow,
  isDev = false,
  platform = process.platform,
} = {}) {
  const isMac = platform === 'darwin';

  const appMenu = isMac
    ? [
        {
          label: 'Axiom',
          submenu: [
            { role: 'about', label: 'About Axiom' },
            { type: 'separator' },
            {
              label: 'Open Workspace Window',
              accelerator: 'CmdOrCtrl+N',
              click: () => onOpenMainWindow?.(),
            },
            {
              label: 'Reconnect Service',
              accelerator: 'CmdOrCtrl+Shift+R',
              click: () => onReloadConnection?.(),
            },
            { type: 'separator' },
            { role: 'services' },
            { type: 'separator' },
            { role: 'hide' },
            { role: 'hideOthers' },
            { role: 'unhide' },
            { type: 'separator' },
            { role: 'quit' },
          ],
        },
      ]
    : [];

  const template = [
    ...appMenu,
    {
      label: 'File',
      submenu: [
        ...(!isMac
          ? [
              {
                label: 'Open Workspace Window',
                accelerator: 'CmdOrCtrl+N',
                click: () => onOpenMainWindow?.(),
              },
              {
                label: 'Reconnect Service',
                accelerator: 'CmdOrCtrl+Shift+R',
                click: () => onReloadConnection?.(),
              },
              { type: 'separator' },
            ]
          : []),
        isMac ? { role: 'close' } : { role: 'quit' },
      ],
    },
    {
      label: 'Edit',
      submenu: [
        { role: 'undo' },
        { role: 'redo' },
        { type: 'separator' },
        { role: 'cut' },
        { role: 'copy' },
        { role: 'paste' },
        ...(isMac
          ? [{ role: 'pasteAndMatchStyle' }, { role: 'delete' }, { role: 'selectAll' }]
          : [{ role: 'delete' }, { type: 'separator' }, { role: 'selectAll' }]),
      ],
    },
    {
      label: 'View',
      submenu: [
        { role: 'reload' },
        { role: 'forceReload' },
        ...(isDev
          ? [{ role: 'toggleDevTools' }]
          : [{ role: 'toggleDevTools', accelerator: isMac ? 'Alt+Command+I' : 'Ctrl+Shift+I' }]),
        { type: 'separator' },
        { role: 'resetZoom' },
        { role: 'zoomIn' },
        { role: 'zoomOut' },
        { type: 'separator' },
        { role: 'togglefullscreen' },
      ],
    },
    {
      label: 'Window',
      submenu: [
        { role: 'minimize' },
        { role: 'zoom' },
        ...(isMac
          ? [
              { type: 'separator' },
              { role: 'front' },
              {
                label: 'Axiom Workspace',
                click: () => onOpenMainWindow?.(),
              },
            ]
          : [{ role: 'close' }]),
      ],
    },
  ];

  return Menu.buildFromTemplate(template);
}
