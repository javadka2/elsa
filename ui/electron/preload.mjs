import { contextBridge, ipcRenderer } from 'electron';

contextBridge.exposeInMainWorld('elsaDesktop', {
  close: () => ipcRenderer.send('window:close'),
  // Tells the main process where the dock is so the native blur window can sit under it.
  reportDock: (rect) => ipcRenderer.send('dock:bounds', rect),
});
