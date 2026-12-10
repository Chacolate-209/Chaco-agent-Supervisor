// Electron-builder afterPack hook.
//
// The project disables electron-builder's own executable editing
// (`signAndEditExecutable: false`) because extracting winCodeSign fails on this
// machine, which also means the app keeps the default Electron icon.  Do the
// one edit we need here with the rcedit binary that is already cached.

const { execFileSync } = require('child_process')
const fs = require('fs')
const os = require('os')
const path = require('path')

function findRcedit() {
  const cacheRoot = path.join(
    process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local'),
    'electron-builder',
    'Cache',
    'winCodeSign',
  )
  if (!fs.existsSync(cacheRoot)) return ''
  const candidates = []
  for (const entry of fs.readdirSync(cacheRoot)) {
    const dir = path.join(cacheRoot, entry)
    if (!fs.statSync(dir).isDirectory()) continue
    const exe = path.join(dir, 'rcedit-x64.exe')
    if (fs.existsSync(exe)) candidates.push(exe)
  }
  return candidates.sort().pop() || ''
}

module.exports = async function afterPack(context) {
  if (context.electronPlatformName !== 'win32') return
  const exeName = `${context.packager.appInfo.productFilename}.exe`
  const exePath = path.join(context.appOutDir, exeName)
  const iconPath = path.join(__dirname, '..', 'build', 'icon.ico')
  if (!fs.existsSync(exePath) || !fs.existsSync(iconPath)) {
    console.log('[afterPack] skip icon: missing exe or icon')
    return
  }
  const rcedit = findRcedit()
  if (!rcedit) {
    console.log('[afterPack] skip icon: rcedit not found in cache')
    return
  }
  try {
    execFileSync(rcedit, [exePath, '--set-icon', iconPath], { stdio: 'inherit' })
    console.log('[afterPack] icon applied:', iconPath)
  } catch (error) {
    console.log('[afterPack] icon failed:', error && error.message)
  }
}
