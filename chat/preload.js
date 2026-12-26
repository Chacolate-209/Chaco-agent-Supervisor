const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('electronAPI', {
  platform: process.platform,
  versions: process.versions,
  getVersion: () => ipcRenderer.invoke('get-version'),
  openExternal: (url) => ipcRenderer.invoke('shell:open-external', url),
  dialog: {
    selectFile: (options = {}) => ipcRenderer.invoke('dialog:select-file', options),
    selectFiles: (options = {}) => ipcRenderer.invoke('dialog:select-files', options),
    selectDirectory: (options = {}) => ipcRenderer.invoke('dialog:select-directory', options)
  },
  fs: {
    readTextFile: (filePath) => ipcRenderer.invoke('fs:read-text-file', filePath)
  },
  desktopPets: {
    setConversations: (ids) => ipcRenderer.invoke('desktop-pets:set-conversations', ids),
    onOpenTerminal(callback) {
      const handler = (_event, pet) => callback(pet)
      ipcRenderer.on('desktop-pets:open-terminal', handler)
      return () => ipcRenderer.removeListener('desktop-pets:open-terminal', handler)
    }
  },
  workerDock: {
    initialize: (rect) => ipcRenderer.invoke('worker-dock:initialize', rect),
    updateAnchor: (rect) => ipcRenderer.invoke('worker-dock:update-anchor', rect),
    dock: (rect) => ipcRenderer.invoke('worker-dock:dock', rect),
    setHomeVisible: (visible) => ipcRenderer.invoke('worker-dock:set-home-visible', visible),
    getState: () => ipcRenderer.invoke('worker-dock:get-state'),
    onSyncRequest(callback) {
      if (typeof callback !== 'function') return () => {}
      const handler = () => callback()
      ipcRenderer.on('worker-dock:sync-request', handler)
      return () => ipcRenderer.removeListener('worker-dock:sync-request', handler)
    }
  },
  window: {
    getState: () => ipcRenderer.invoke('window:get-state'),
    enterImmersive: () => ipcRenderer.invoke('window:enter-immersive'),
    enterCompact: () => ipcRenderer.invoke('window:enter-compact'),
    toggleMode: () => ipcRenderer.invoke('window:toggle-mode'),
    minimize: () => ipcRenderer.invoke('window:minimize'),
    quit: () => ipcRenderer.invoke('window:quit'),
    onStateChanged(callback) {
      if (typeof callback !== 'function') {
        return () => {}
      }

      const handler = (_event, payload) => {
        callback(payload)
      }

      ipcRenderer.on('window-state-changed', handler)
      return () => {
        ipcRenderer.removeListener('window-state-changed', handler)
      }
    }
  }
})
