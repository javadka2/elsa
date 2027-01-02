import { contextBridge, ipcRenderer } from 'electron';

contextBridge.exposeInMainWorld('elsaDesktop', {
  close: () => ipcRenderer.send('window:close'),
  copyText: (text) => ipcRenderer.invoke('clipboard:write-text', text),
  // Tells the main process where the dock is so the native blur window can sit under it.
  reportDock: (rect) => ipcRenderer.send('dock:bounds', rect),
  // Asks macOS for microphone access the first time; resolves 'granted' or 'denied'.
  requestMicrophone: () => ipcRenderer.invoke('mic:request'),
});
