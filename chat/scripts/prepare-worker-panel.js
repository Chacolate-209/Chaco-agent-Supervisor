const fs = require('fs')
const path = require('path')
const { spawnSync } = require('child_process')

const chatRoot = path.resolve(__dirname, '..')
const repositoryRoot = path.resolve(chatRoot, '..')
const desktopRoot = path.join(repositoryRoot, 'chaco_worker', 'desktop')
const executableName = process.platform === 'win32' ? 'chaco-worker-desktop.exe' : 'chaco-worker-desktop'
const integratedName = process.platform === 'win32' ? 'chaco-worker-integrated.exe' : 'chaco-worker-integrated'
const executable = path.join(repositoryRoot, 'chaco_worker', 'desktop', 'src-tauri', 'target', 'release', executableName)
const outputDir = path.join(chatRoot, '.desktop', 'worker-panel')

const npmCommand = 'npm'
const frontend = spawnSync(npmCommand, ['run', 'build:worker'], {
  cwd: desktopRoot,
  stdio: 'inherit',
  shell: process.platform === 'win32'
})
if (frontend.error) throw frontend.error
if (frontend.status !== 0) process.exit(frontend.status || 1)
const result = spawnSync('cargo', ['build', '--release', '--features', 'custom-protocol', '--manifest-path', path.join(desktopRoot, 'src-tauri', 'Cargo.toml')], {
  cwd: repositoryRoot,
  stdio: 'inherit',
  shell: process.platform === 'win32'
})
if (result.error) throw result.error
if (result.status !== 0) process.exit(result.status || 1)
if (!fs.existsSync(executable)) {
  throw new Error(`Worker executable was not produced: ${executable}`)
}
fs.mkdirSync(outputDir, { recursive: true })
fs.copyFileSync(executable, path.join(outputDir, integratedName))
console.log(`Prepared integrated Worker panel: ${path.join(outputDir, integratedName)}`)

// Build the fixed host form as a separate artifact.  It embeds dist-host and
// never starts the local Worker service.
const hostName = process.platform === 'win32' ? 'chaco-panel-host.exe' : 'chaco-panel-host'
const hostBuild = spawnSync(
  'npx',
  ['tauri', 'build', '--config', 'src-tauri/tauri.host.conf.json', '--no-bundle', '--features', 'custom-protocol'],
  {
    cwd: desktopRoot,
    stdio: 'inherit',
    shell: process.platform === 'win32'
  }
)
if (hostBuild.error) throw hostBuild.error
if (hostBuild.status !== 0) process.exit(hostBuild.status || 1)
if (!fs.existsSync(executable)) {
  throw new Error(`Host panel executable was not produced: ${executable}`)
}
fs.copyFileSync(executable, path.join(outputDir, hostName))
console.log(`Prepared host panel: ${path.join(outputDir, hostName)}`)
