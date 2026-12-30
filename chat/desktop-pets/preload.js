const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('desktopPets', {
  onRender(callback) {
    ipcRenderer.on('desktop-pets:render', (_event, pets) => callback(pets))
  },
  onCompletions(callback) {
    ipcRenderer.on('desktop-pets:completions', (_event, key, notices) => callback(key, notices))
  },
  onCelebrate(callback) {
    ipcRenderer.on('desktop-pets:celebrate', (_event, keys) => callback(keys))
  },
  onAttention(callback) {
    ipcRenderer.on('desktop-pets:attention', () => callback())
  },
  onPark(callback) {
    ipcRenderer.on('desktop-pets:park', (_event, key) => callback(key))
  },
  hitRegions: (regions) => ipcRenderer.send('desktop-pets:hit-regions', regions),
  open: (key, noticeId) => ipcRenderer.send('desktop-pets:open', key, noticeId),
  showMenu: (key) => ipcRenderer.send('desktop-pets:menu', key),
  move: (key, center, cursorOffsetY, vx, vy) => ipcRenderer.send('desktop-pets:move', key, center, cursorOffsetY, vx, vy)
})
