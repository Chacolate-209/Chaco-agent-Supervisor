const fs = require('fs')
const http = require('http')
const net = require('net')
const { randomBytes } = require('crypto')
const path = require('path')
const { spawn, spawnSync } = require('child_process')

const DEFAULT_HOST = '127.0.0.1'
const DEFAULT_PORT = Number(process.env.CHACO_SERVER_PORT || 7000)
const MAX_PORT_PROBE_ATTEMPTS = Number(process.env.CHACO_SERVER_PORT_PROBE_ATTEMPTS || 20)
const HEALTH_PATH = '/api/system/health'
const HEALTH_TIMEOUT_MS = 90_000
const HEALTH_POLL_INTERVAL_MS = 700
const voicePanelToken = randomBytes(32).toString('hex')

const state = {
  child: null,
  baseUrl: `http://${DEFAULT_HOST}:${DEFAULT_PORT}`,
  managed: false,
  pid: null,
  runtimeRoot: '',
  dataRoot: '',
  logDir: '',
  chacoRoot: ''
}

const pendingLogWrites = new Map()
let logFlushTimer = null

const DOCKER_TEMPLATE_LAYOUT = {
  searxng: {
    excludePrefixes: [],
    ensureDirs: []
  }
}

function resolveBundledResourcesRoot(app) {
  if (app.isPackaged) {
    return process.resourcesPath || ''
  }

  try {
    const appPath = app?.getAppPath?.()
    if (!appPath) {
      return ''
    }

    const normalizedAppPath = path.resolve(appPath)
    if (path.basename(normalizedAppPath).toLowerCase() !== 'app.asar') {
      return ''
    }

    return path.dirname(normalizedAppPath)
  } catch (_error) {
    return ''
  }
}

function resolvePaths(app) {
  const bundledResourcesRoot = resolveBundledResourcesRoot(app)
  const useBundledResources = Boolean(bundledResourcesRoot)
  const projectRoot = useBundledResources
    ? bundledResourcesRoot
    : path.resolve(__dirname, '..')

  const serverRoot = useBundledResources
    ? path.join(projectRoot, 'server')
    : path.join(projectRoot, 'server')

  const frontendDist = useBundledResources
    ? path.join(projectRoot, 'frontend-dist')
    : path.join(__dirname, 'dist')

  const dockerTemplatesRoot = useBundledResources
    ? path.join(projectRoot, 'docker-templates')
    : path.join(projectRoot, 'infra', 'docker')

  const dataSeedRoot = useBundledResources
    ? path.join(projectRoot, 'data-seed')
    : path.join(__dirname, '.desktop', 'data-seed')

  const packagedPython = process.platform === 'win32'
    ? path.join(projectRoot, 'python-env', 'python.exe')
    : path.join(projectRoot, 'python-env', 'bin', 'python3')

  const preparedPython = process.platform === 'win32'
    ? path.join(__dirname, '.desktop', 'python-env', 'python.exe')
    : path.join(__dirname, '.desktop', 'python-env', 'bin', 'python3')

  return {
    useBundledResources,
    bundledResourcesRoot,
    projectRoot,
    serverRoot,
    frontendDist,
    dockerTemplatesRoot,
    dataSeedRoot,
    packagedPython,
    preparedPython
  }
}

function resolvePythonExecutable(paths, app) {
  const configured = String(process.env.CHACO_DESKTOP_PYTHON || '').trim()
  if (configured && fs.existsSync(configured)) {
    return {
      executable: configured,
      source: 'configured'
    }
  }
  if (!paths.useBundledResources && !app.isPackaged && fs.existsSync(paths.preparedPython)) {
    return {
      executable: paths.preparedPython,
      source: 'prepared'
    }
  }
  if (fs.existsSync(paths.packagedPython)) {
    return {
      executable: paths.packagedPython,
      source: 'packaged'
    }
  }
  if (app.isPackaged || paths.useBundledResources) {
    throw new Error(`Packaged python runtime not found: ${paths.packagedPython}`)
  }
  return {
    executable: process.platform === 'win32' ? 'python' : 'python3',
    source: 'system'
  }
}

function ensureDir(target) {
  fs.mkdirSync(target, { recursive: true })
}

function normalizeRelativePath(relativePath) {
  return String(relativePath || '').split(path.sep).join('/')
}

function isExcludedDockerPath(relativePath, layout) {
  const normalized = normalizeRelativePath(relativePath)
  return layout.excludePrefixes.some(
    (prefix) => normalized === prefix || normalized.startsWith(`${prefix}/`)
  )
}

function copyDirectoryEntries(sourceDir, targetDir, layout) {
  ensureDir(targetDir)

  for (const entry of fs.readdirSync(sourceDir, { withFileTypes: true })) {
    const relativePath = entry.name
    if (isExcludedDockerPath(relativePath, layout)) {
      continue
    }

    const sourcePath = path.join(sourceDir, entry.name)
    const targetPath = path.join(targetDir, entry.name)

    if (entry.isDirectory()) {
      fs.cpSync(sourcePath, targetPath, { recursive: true, force: true })
      continue
    }

    ensureDir(path.dirname(targetPath))
    fs.copyFileSync(sourcePath, targetPath)
  }
}

function syncDirectory(sourceDir, targetDir) {
  if (!sourceDir || !fs.existsSync(sourceDir)) {
    return
  }
  ensureDir(targetDir)
  fs.cpSync(sourceDir, targetDir, { recursive: true, force: true })
}

function hasDirectoryEntries(target) {
  return fs.existsSync(target) && fs.readdirSync(target).length > 0
}

function seedDirectory(sourceDir, targetDir) {
  if (!sourceDir || !fs.existsSync(sourceDir) || hasDirectoryEntries(targetDir)) {
    return
  }
  ensureDir(path.dirname(targetDir))
  fs.cpSync(sourceDir, targetDir, { recursive: true, force: true })
}

function seedEmbeddingDirectory(sourceDir, targetDir) {
  if (!sourceDir || !fs.existsSync(sourceDir)) {
    return
  }
  const sourceManifest = path.join(sourceDir, 'chaco_embedding.json')
  const targetManifest = path.join(targetDir, 'chaco_embedding.json')
  const sourceVersion = fs.existsSync(sourceManifest) ? fs.readFileSync(sourceManifest, 'utf8') : ''
  const targetVersion = fs.existsSync(targetManifest) ? fs.readFileSync(targetManifest, 'utf8') : ''
  // The embedding cache is derived, unlike user data. Replace it when a new
  // packaged model profile is shipped so 768-dimension legacy vectors do not
  // survive a 512-dimension model update.
  if (!hasDirectoryEntries(targetDir) || (sourceVersion && sourceVersion !== targetVersion)) {
    fs.rmSync(targetDir, { recursive: true, force: true })
    ensureDir(path.dirname(targetDir))
    fs.cpSync(sourceDir, targetDir, { recursive: true, force: true })
  }
}

function parseEnvFile(content) {
  const values = {}
  for (const rawLine of String(content || '').split(/\r?\n/)) {
    const line = rawLine.trim()
    if (!line || line.startsWith('#')) {
      continue
    }
    const match = line.match(/^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/)
    if (!match) {
      continue
    }
    const [, key, rawValue] = match
    let value = String(rawValue || '').replace(/^\s+/, '')

    if (!value) {
      values[key] = ''
      continue
    }

    const quote = value[0]
    if (quote === '"' || quote === "'") {
      let collected = quote
      let escaped = false
      let closed = false
      for (let index = 1; index < value.length; index += 1) {
        const char = value[index]
        collected += char
        if (char === quote && !escaped) {
          closed = true
          break
        }
        if (char === '\\' && !escaped) {
          escaped = true
          continue
        }
        escaped = false
      }

      if (closed) {
        if (quote === '"') {
          try {
            value = JSON.parse(collected)
          } catch (_error) {
            value = collected.slice(1, -1)
          }
        } else {
          value = collected.slice(1, -1).replace(/\\\\/g, '\\').replace(/\\'/g, "'")
        }
      } else {
        value = collected.slice(1)
      }
    } else {
      let collected = ''
      for (let index = 0; index < value.length; index += 1) {
        const char = value[index]
        const previous = index > 0 ? value[index - 1] : ''
        if (char === '#' && (index === 0 || /\s/.test(previous))) {
          break
        }
        collected += char
      }
      value = collected.trimEnd()
    }
    values[key] = value
  }
  return values
}

function normalizeDockerCliValue(rawValue) {
  const text = String(rawValue || '').trim().replace(/^"+|"+$/g, '')
  if (!text) {
    return ''
  }

  const defaultDockerCli = resolveDefaultDockerCliPath()
  if (text.length > 512 || /\\{3,}/.test(text)) {
    return defaultDockerCli || text.replace(/\\{2,}/g, '\\')
  }

  if (fs.existsSync(text)) {
    return text
  }

  if (defaultDockerCli) {
    return defaultDockerCli
  }

  return text
}

function stringifyEnvValue(value) {
  const text = String(value ?? '')
  if (!text) {
    return ''
  }
  if (/^[A-Za-z0-9_./:@+\-\\]+$/.test(text)) {
    return text
  }
  return JSON.stringify(text)
}

function serializeEnvFile(values) {
  const lines = ['# Generated desktop runtime env for Chaco']
  for (const [key, value] of Object.entries(values)) {
    lines.push(`${key}=${stringifyEnvValue(value)}`)
  }
  return `${lines.join('\n')}\n`
}

function resolveDefaultDockerCliPath() {
  if (process.platform !== 'win32') {
    return ''
  }

  const candidates = [
    path.join(process.env.ProgramFiles || 'C:\\Program Files', 'Docker', 'Docker', 'resources', 'bin', 'docker.exe'),
    path.join(process.env['ProgramFiles(x86)'] || 'C:\\Program Files (x86)', 'Docker', 'Docker', 'resources', 'bin', 'docker.exe')
  ]

  for (const candidate of candidates) {
    if (candidate && fs.existsSync(candidate)) {
      return candidate
    }
  }
  return ''
}

function buildDesktopEnv(paths, runtime, host, port) {
  const baseEnvPath = path.join(paths.serverRoot, '.env')
  const baseValues = fs.existsSync(baseEnvPath)
    ? parseEnvFile(fs.readFileSync(baseEnvPath, 'utf8'))
    : {}
  const existingValues = fs.existsSync(runtime.envPath)
    ? parseEnvFile(fs.readFileSync(runtime.envPath, 'utf8'))
    : {}
  const mergedValues = {
    ...existingValues,
    ...baseValues
  }

  mergedValues.CHACO_DOCKER_EXE_PATH = normalizeDockerCliValue(mergedValues.CHACO_DOCKER_EXE_PATH)

  if (!mergedValues.CHACO_DOCKER_EXE_PATH) {
    const defaultDockerCli = resolveDefaultDockerCliPath()
    if (defaultDockerCli) {
      mergedValues.CHACO_DOCKER_EXE_PATH = defaultDockerCli
    }
  }

  const runtimeValues = {
    CHACO_DESKTOP_MODE: 'true',
    CHACO_VOICE_PANEL_TOKEN: voicePanelToken,
    CHACO_SERVER_HOST: host,
    CHACO_SERVER_PORT: String(port),
    CHACO_PROJECT_ROOT: paths.projectRoot,
    CHACO_RUNTIME_ROOT: runtime.runtimeRoot,
    CHACO_DATA_PATH: runtime.dataRoot,
    CHACO_LOG_DIR: runtime.logDir,
    CHACO_DOCKER_ROOT: runtime.dockerRoot,
    CHACO_ENV_PATH: runtime.envPath
  }

  const finalValues = {
    ...mergedValues,
    ...runtimeValues
  }

  fs.writeFileSync(runtime.envPath, serializeEnvFile(finalValues), 'utf8')
  return finalValues
}

function syncDockerTemplates(sourceRoot, targetRoot) {
  if (!sourceRoot || !fs.existsSync(sourceRoot)) {
    return
  }

  ensureDir(targetRoot)

  for (const [serviceName, layout] of Object.entries(DOCKER_TEMPLATE_LAYOUT)) {
    const sourceDir = path.join(sourceRoot, serviceName)
    const targetDir = path.join(targetRoot, serviceName)
    if (!fs.existsSync(sourceDir)) {
      continue
    }

    ensureDir(targetDir)
    copyDirectoryEntries(sourceDir, targetDir, layout)

    for (const dir of layout.ensureDirs) {
      ensureDir(path.join(targetDir, dir))
    }
  }
}

function appendLog(logFile, chunk, label) {
  const text = String(chunk || '')
  if (!text) {
    return
  }
  const entry = `[${label}] ${text}`
  pendingLogWrites.set(logFile, `${pendingLogWrites.get(logFile) || ''}${entry}`)
  if (!logFlushTimer) {
    logFlushTimer = setTimeout(flushPendingLogs, 80)
    if (typeof logFlushTimer.unref === 'function') {
      logFlushTimer.unref()
    }
  }
}

function flushPendingLogs() {
  logFlushTimer = null
  const writes = Array.from(pendingLogWrites.entries())
  pendingLogWrites.clear()
  for (const [logFile, text] of writes) {
    fs.promises.appendFile(logFile, text).catch((error) => {
      safeConsole('error', 'Failed to write backend log file:', error)
    })
  }
}

function flushPendingLogsSync() {
  if (logFlushTimer) {
    clearTimeout(logFlushTimer)
    logFlushTimer = null
  }
  const writes = Array.from(pendingLogWrites.entries())
  pendingLogWrites.clear()
  for (const [logFile, text] of writes) {
    try {
      fs.appendFileSync(logFile, text)
    } catch (error) {
      safeConsole('error', 'Failed to flush backend log file:', error)
    }
  }
}

function safeConsole(method, ...args) {
  try {
    const target = console[method]
    if (typeof target === 'function') {
      target(...args)
    }
  } catch (_error) {
    // Ignore broken stdout/stderr in packaged GUI mode.
  }
}

function safeStreamWrite(stream, text) {
  try {
    if (stream && typeof stream.write === 'function') {
      stream.write(text)
    }
  } catch (_error) {
    // Ignore broken pipes from detached GUI processes.
  }
}

function requestJson(url, options = {}) {
  const timeoutMs = Number(options.timeoutMs || 4000)
  const method = String(options.method || 'GET').toUpperCase()
  const headers = options.headers || {}
  const body = options.body

  return new Promise((resolve, reject) => {
    const req = http.request(url, { method, timeout: timeoutMs, headers }, (res) => {
      let raw = ''
      res.setEncoding('utf8')
      res.on('data', (chunk) => {
        raw += chunk
      })
      res.on('end', () => {
        if (res.statusCode !== 200) {
          reject(new Error(`HTTP ${res.statusCode}: ${raw}`))
          return
        }
        try {
          resolve(JSON.parse(raw))
        } catch (error) {
          reject(error)
        }
      })
    })
    if (body !== undefined && body !== null && body !== '') {
      req.write(body)
    }
    req.end()
    req.on('error', reject)
    req.on('timeout', () => {
      req.destroy(new Error('request timeout'))
    })
  })
}

async function waitForHealth(baseUrl, timeoutMs = HEALTH_TIMEOUT_MS) {
  const deadline = Date.now() + timeoutMs
  let lastError = null

  while (Date.now() < deadline) {
    try {
      const payload = await requestJson(`${baseUrl}${HEALTH_PATH}`)
      if (payload?.status === 'ok') {
        return payload
      }
      lastError = new Error(`Unexpected health payload: ${JSON.stringify(payload)}`)
    } catch (error) {
      lastError = error
    }
    await new Promise((resolve) => setTimeout(resolve, HEALTH_POLL_INTERVAL_MS))
  }

  throw lastError || new Error('backend health check timeout')
}

function isPortAvailable(host, port) {
  return new Promise((resolve) => {
    const server = net.createServer()
    server.once('error', () => resolve(false))
    server.once('listening', () => {
      server.close(() => resolve(true))
    })
    server.listen(port, host)
  })
}

async function resolveDesktopBackendPort(host, preferredPort, options = {}) {
  const reuseAnyHealthy = Boolean(options.reuseAnyHealthy)
  const baseUrl = `http://${host}:${preferredPort}`
  try {
    const existing = await waitForHealth(baseUrl, 2500)
    if ((existing?.desktop_mode || reuseAnyHealthy) && Number(existing?.pid || 0)) {
      return {
        port: preferredPort,
        baseUrl,
        existing,
      }
    }
  } catch (_error) {
    if (await isPortAvailable(host, preferredPort)) {
      return {
        port: preferredPort,
        baseUrl,
        existing: null,
      }
    }
  }

  for (let offset = 1; offset <= MAX_PORT_PROBE_ATTEMPTS; offset += 1) {
    const port = preferredPort + offset
    if (await isPortAvailable(host, port)) {
      return {
        port,
        baseUrl: `http://${host}:${port}`,
        existing: null,
      }
    }
  }

  throw new Error(`No available backend port from ${preferredPort} to ${preferredPort + MAX_PORT_PROBE_ATTEMPTS}`)
}

function prepareRuntime(app, paths) {
  const runtimeRoot = path.join(app.getPath('userData'), 'runtime')
  const dataRoot = path.join(runtimeRoot, 'data')
  const logDir = path.join(runtimeRoot, 'logs')
  const dockerRoot = path.join(runtimeRoot, 'docker')
  const envPath = path.join(runtimeRoot, 'config', 'desktop.env')
  const embeddingModelPath = path.join(dataRoot, 'model_embedding')

  ;[runtimeRoot, dataRoot, logDir, dockerRoot, path.dirname(envPath)].forEach(ensureDir)
  syncDockerTemplates(paths.dockerTemplatesRoot, dockerRoot)
  seedEmbeddingDirectory(path.join(paths.dataSeedRoot, 'model_embedding'), embeddingModelPath)

  return {
    runtimeRoot,
    dataRoot,
    logDir,
    dockerRoot,
    envPath
  }
}

async function startBackend(app, options = {}) {
  if (state.child) {
    return state
  }

  const host = DEFAULT_HOST
  const desktopBackend = await resolveDesktopBackendPort(host, DEFAULT_PORT, options)
  const port = desktopBackend.port
  const baseUrl = desktopBackend.baseUrl
  state.baseUrl = baseUrl

  if (desktopBackend.existing) {
    const existing = desktopBackend.existing
    state.pid = Number(existing?.pid || 0) || null
    state.managed = false
    state.runtimeRoot = String(existing?.runtime_root || '')
    state.dataRoot = String(existing?.data_path || '')
    state.logDir = String(existing?.log_dir || '')
    state.chacoRoot = String(existing?.chaco_root || '')
    state.pythonSource = 'attached'
    return state
  }

  const paths = resolvePaths(app)
  const runtime = prepareRuntime(app, paths)
  const pythonRuntime = resolvePythonExecutable(paths, app)
  const pythonExecutable = pythonRuntime.executable
  const entryScript = path.join(paths.serverRoot, 'desktop_entry.py')
  const logFile = path.join(runtime.logDir, 'backend.log')
  const desktopEnvValues = buildDesktopEnv(paths, runtime, host, port)
  // The Bilibili Source Hub channel resolves its bundled `bilinote` package itself.
  // Keep the desktop backend independent from a sibling checkout.
  const pythonPathParts = [paths.projectRoot]
  if (process.env.PYTHONPATH) {
    pythonPathParts.push(process.env.PYTHONPATH)
  }
  const pythonPath = pythonPathParts.join(path.delimiter)

  if (!fs.existsSync(entryScript)) {
    throw new Error(`Backend entry not found: ${entryScript}`)
  }

  const env = {
    ...process.env,
    ...desktopEnvValues,
    PYTHONUNBUFFERED: '1',
    PYTHONDONTWRITEBYTECODE: '1',
    // The bundled runtime must not import packages from the user's global
    // Python 3.11 site-packages; a stray numpy/pydantic there can break it.
    PYTHONNOUSERSITE: '1',
    PYTHONPATH: pythonPath,
    CHACO_DESKTOP_MODE: 'true',
    CHACO_SERVER_HOST: host,
    CHACO_SERVER_PORT: String(port),
    CHACO_PROJECT_ROOT: paths.projectRoot,
    CHACO_RUNTIME_ROOT: runtime.runtimeRoot,
    CHACO_DATA_PATH: runtime.dataRoot,
    CHACO_LOG_DIR: runtime.logDir,
    CHACO_ENV_PATH: runtime.envPath,
    CHACO_DOCKER_ROOT: runtime.dockerRoot,
    CHACO_FRONTEND_DIST: fs.existsSync(paths.frontendDist) ? paths.frontendDist : ''
  }

  const child = spawn(pythonExecutable, [entryScript], {
    cwd: paths.projectRoot,
    env,
    stdio: ['ignore', 'pipe', 'pipe'],
    windowsHide: true
  })

  child.stdout.on('data', (chunk) => {
    safeStreamWrite(process.stdout, `[backend] ${chunk}`)
    appendLog(logFile, chunk, 'stdout')
  })
  child.stderr.on('data', (chunk) => {
    safeStreamWrite(process.stderr, `[backend] ${chunk}`)
    appendLog(logFile, chunk, 'stderr')
  })
  child.on('exit', (code, signal) => {
    state.child = null
    state.managed = false
    state.pid = null
    appendLog(logFile, `backend exited code=${code} signal=${signal}\n`, 'lifecycle')
    flushPendingLogsSync()
  })

  state.child = child
  state.managed = true
  state.pid = child.pid || null
  state.runtimeRoot = runtime.runtimeRoot
  state.dataRoot = runtime.dataRoot
  state.logDir = runtime.logDir
  state.chacoRoot = path.join(runtime.dataRoot, 'chaco')
  state.pythonExecutable = pythonExecutable
  state.pythonSource = pythonRuntime.source

  try {
    const health = await waitForHealth(baseUrl, HEALTH_TIMEOUT_MS)
    if (!health?.desktop_mode) {
      throw new Error(`Backend on ${baseUrl} is healthy but not in desktop mode`)
    }
    state.pid = Number(health?.pid || child.pid || 0) || (child.pid || null)
    state.runtimeRoot = String(health?.runtime_root || state.runtimeRoot)
    state.dataRoot = String(health?.data_path || state.dataRoot)
    state.logDir = String(health?.log_dir || state.logDir)
    state.chacoRoot = String(health?.chaco_root || state.chacoRoot)
    return state
  } catch (error) {
    stopBackend()
    throw error
  }
}

function stopBackend() {
  flushPendingLogsSync()
  const child = state.child
  const targetPid = Number(child?.pid || state.pid || 0) || null
  const shouldStopManagedBackend = Boolean(state.managed && targetPid)

  state.child = null
  state.managed = false
  state.pid = null

  if (!shouldStopManagedBackend) {
    return
  }

  if (process.platform === 'win32') {
    spawnSync('taskkill', ['/pid', String(targetPid), '/t', '/f'], { windowsHide: true })
    return
  }

  if (child) {
    try {
      child.kill('SIGTERM')
    } catch (_error) {
      // ignore
    }
  }

  try {
    process.kill(targetPid, 'SIGKILL')
  } catch (_error) {
    // ignore
  }
}

function getBackendState() {
  return {
    baseUrl: state.baseUrl,
    managed: state.managed,
    runtimeRoot: state.runtimeRoot,
    dataRoot: state.dataRoot,
    logDir: state.logDir,
    chacoRoot: state.chacoRoot,
    pythonExecutable: state.pythonExecutable || '',
    pythonSource: state.pythonSource || '',
    pid: state.pid
  }
}

module.exports = {
  voicePanelToken,
  getBackendState,
  startBackend,
  stopBackend,
  flushPendingLogsSync
}
