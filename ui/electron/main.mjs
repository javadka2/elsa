import { app, BrowserWindow, clipboard, globalShortcut, ipcMain, screen, session, systemPreferences } from 'electron';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const isDev = !app.isPackaged;
app.setName('ALEXA');

/* Native blur behind the dock (macOS only).
   A transparent window cannot blur the desktop behind it with CSS, so a second,
   click-through window with macOS vibrancy sits exactly under the dock and the
   main HUD window is drawn on top of it.
   BLUR_MATERIAL: 'hud' (darker, default) | 'under-window' (lighter) | 'sidebar' | 'popover'
   BLUR_INSET: px the blur is pulled in from the dock edge so it stays inside the border. */
const BLUR_MATERIAL = 'hud';
const BLUR_INSET = 3;

let mainWin = null;
let blurWin = null;
let lastDock = null;

function createBlurWindow() {
  if (process.platform !== 'darwin') return null;
  const win = new BrowserWindow({
    width: 400,
    height: 300,
    x: 0,
    y: 0,
    show: false,
    frame: false,
    transparent: true,
    hasShadow: false,
    movable: false,
    focusable: false,
    skipTaskbar: true,
    fullscreenable: false,
    minimizable: false,
    maximizable: false,
    backgroundColor: '#00000000',
    vibrancy: BLUR_MATERIAL,
    visualEffectState: 'active',
    title: 'ALEXA blur',
    webPreferences: { sandbox: true },
  });
  win.setIgnoreMouseEvents(true);
  win.loadURL('data:text/html,<body style="margin:0;background:transparent"></body>');
  return win;
}

function placeBlur() {
  if (!blurWin || blurWin.isDestroyed() || !mainWin || mainWin.isDestroyed() || !lastDock) return;
  const c = mainWin.getContentBounds();
  const i = BLUR_INSET;
  blurWin.setBounds({
    x: Math.round(c.x + lastDock.x + i),
    y: Math.round(c.y + lastDock.y + i),
    width: Math.max(1, Math.round(lastDock.width - 2 * i)),
    height: Math.max(1, Math.round(lastDock.height - 2 * i)),
  });
  if (!blurWin.isVisible() && !mainWin.isFullScreen() && !mainWin.isMinimized()) {
    blurWin.showInactive();
    mainWin.moveTop();
  }
}

function createWindow() {
  const primary = screen.getPrimaryDisplay().workAreaSize;
  blurWin = createBlurWindow();
  const win = new BrowserWindow({
    width: primary.width,
    height: primary.height,
    x: 0,
    y: 0,
    minWidth: 1200,
    minHeight: 760,
    frame: false,
    transparent: true,
    hasShadow: false,
    resizable: true,
    movable: true,
    fullscreenable: true,
    backgroundColor: '#00000000',
    title: 'ALEXA — Optical HUD',
    webPreferences: {
      preload: path.join(__dirname, 'preload.mjs'),
      contextIsolation: true,
      sandbox: false,
      nodeIntegration: false,
      devTools: true,
    },
  });
  mainWin = win;

  win.on('move', placeBlur);
  win.on('resize', placeBlur);
  win.on('focus', () => win.moveTop());
  win.on('minimize', () => blurWin?.hide());
  win.on('restore', placeBlur);
  win.on('enter-full-screen', () => blurWin?.hide());
  win.on('leave-full-screen', () => setTimeout(placeBlur, 300));
  win.on('closed', () => {
    mainWin = null;
    if (blurWin && !blurWin.isDestroyed()) blurWin.destroy();
    blurWin = null;
  });

  if (isDev) {
    win.loadURL('http://127.0.0.1:5173');
    // DevTools no longer open by themselves. Start with ELSA_DEVTOOLS=1 to open them.
    if ((process.env.ELSA_DEVTOOLS ?? process.env.EDITH_DEVTOOLS) === '1') win.webContents.openDevTools({ mode: 'detach' });
  } else {
    win.loadFile(path.join(__dirname, '..', 'dist', 'index.html'));
  }

}

// User-initiated text copy; only the trusted main HUD renderer may invoke it.
// No shell, cloud request, clipboard read or logging.
ipcMain.handle('clipboard:write-text', (event, text) => {
  if (!mainWin || mainWin.isDestroyed() || event.sender !== mainWin.webContents) {
    throw new Error('Untrusted clipboard sender');
  }
  if (typeof text !== 'string' || Buffer.byteLength(text, 'utf8') > 2 * 1024 * 1024) {
    throw new Error('Invalid or oversized clipboard text');
  }
  clipboard.writeText(text);
  return true;
});

ipcMain.on('window:close', (event) => {
  if (mainWin && event.sender === mainWin.webContents) app.quit();
});

ipcMain.on('dock:bounds', (event, rect) => {
  if (!mainWin || event.sender !== mainWin.webContents) return;
  if (!rect || ![rect.x, rect.y, rect.width, rect.height].every(Number.isFinite)) return;
  lastDock = { x: rect.x, y: rect.y, width: rect.width, height: rect.height };
  placeBlur();
});

function registerWindowShortcuts() {
  globalShortcut.register('CommandOrControl+Shift+F', () => {
    if (!mainWin || mainWin.isDestroyed()) return;
    mainWin.setFullScreen(!mainWin.isFullScreen());
  });

  globalShortcut.register('Escape', () => {
    if (mainWin && !mainWin.isDestroyed() && mainWin.isFullScreen()) {
      mainWin.setFullScreen(false);
    }
  });
}

// Microphone: the HUD may record audio (and nothing else, no camera/screen) to talk to ALEXA.
ipcMain.handle('mic:request', async () => {
  if (process.platform !== 'darwin') return 'granted';
  const status = systemPreferences.getMediaAccessStatus('microphone');
  if (status === 'granted') return 'granted';
  if (status === 'not-determined') return (await systemPreferences.askForMediaAccess('microphone')) ? 'granted' : 'denied';
  return 'denied';
});

app.whenReady().then(() => {
  session.defaultSession.setPermissionRequestHandler((_webContents, permission, callback, details) => {
    const types = details?.mediaTypes ?? [];
    callback(permission === 'media' && types.length > 0 && types.every((type) => type === 'audio'));
  });
  registerWindowShortcuts();
  createWindow();
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit();
});

app.on('will-quit', () => {
  globalShortcut.unregisterAll();
});
