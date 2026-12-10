const fs = require('fs')
const path = require('path')
const { spawnSync } = require('child_process')

// Keep the packaged runtime hermetic: `pip freeze` and module probes must not
// see the developer's %APPDATA%\Python\Python311\site-packages, which would
// otherwise leak unrelated packages into requirements-desktop-lock.txt.
process.env.PYTHONNOUSERSITE = '1'

const PROJECT_ROOT = path.resolve(__dirname, '..', '..')
const CHAT_ROOT = path.resolve(__dirname, '..')
const DESKTOP_ROOT = path.join(CHAT_ROOT, '.desktop')
const TARGET_ROOT = path.join(DESKTOP_ROOT, 'python-env')
const DATA_SEED_ROOT = path.join(DESKTOP_ROOT, 'data-seed')
const MANIFEST_PATH = path.join(TARGET_ROOT, '.chaco-python-env.json')
const RUNTIME_VALIDATION_PATH = path.join(TARGET_ROOT, '.chaco-runtime-validation.json')
const EXPORT_ROOT = path.join(CHAT_ROOT, 'desktop-env')
const MODEL_EMBEDDING_SOURCE = path.join(PROJECT_ROOT, 'data', 'model_embedding')
const DEFAULT_ENV_NAME = process.env.CHACO_DESKTOP_CONDA_ENV || 'Chaco'
const TARGET_PYTHON = process.platform === 'win32'
  ? path.join(TARGET_ROOT, 'python.exe')
  : path.join(TARGET_ROOT, 'bin', 'python3')

const SOURCE_PROBE_MODULES = [
  'quart',
  'hypercorn',
  'onnxruntime',
  'tokenizers'
]

const REQUIRED_RUNTIME_MODULES = [
  'quart',
  'quart_cors',
  'hypercorn',
  'onnxruntime',
  'tokenizers',
  'numpy',
  'requests',
  'tinydb',
  'winpty',
  'dotenv',
  'yaml',
  'tzdata'
]

// These capabilities degrade independently when their optional package is
// unavailable. They must never make the default desktop runtime depend on a
// networked pip install during packaging.
const OPTIONAL_RUNTIME_MODULES = [
  'apscheduler',
  'sqlite_vec',
  'bilibili_api',
  'qrcode',
  'yt_dlp',
  'httpx'
]

const AUTO_INSTALL_DISTRIBUTIONS = {
  apscheduler: 'APScheduler>=3.10,<4',
  winpty: 'pywinpty==3.1.0',
  sqlite_vec: 'sqlite-vec==0.1.9',
  // pip name → import name mapping for optional source-hub bilibili stack
  bilibili_api: 'bilibili-api-python>=16.2.0',
  qrcode: 'qrcode[pil]>=7.4.0',
  yt_dlp: 'yt-dlp>=2024.8.0'
}

function normalizePath(value) {
  return String(value || '').trim().replace(/^["']|["']$/g, '')
}

function exists(target) {
  return Boolean(target) && fs.existsSync(target)
}

function ensureDir(target) {
  fs.mkdirSync(target, { recursive: true })
}

function writeTextFile(target, content) {
  ensureDir(path.dirname(target))
  fs.writeFileSync(target, content, 'utf8')
}

function readJsonFile(target) {
  if (!exists(target)) {
    return null
  }

  return JSON.parse(fs.readFileSync(target, 'utf8'))
}

function candidatePythonPaths() {
  const candidates = []
  const configured = normalizePath(process.env.CHACO_DESKTOP_PYTHON)
  const condaPrefix = normalizePath(process.env.CONDA_PREFIX)
  const userHome = process.env.USERPROFILE || process.env.HOME || ''
  const envName = normalizePath(DEFAULT_ENV_NAME)

  if (configured) {
    candidates.push(configured)
  }

  // Prefer the named build environment over an active Conda base environment.
  // The base environment can satisfy a shallow import probe while still
  // carrying incompatible native wheels for the packaged runtime.
  if (userHome && envName) {
    const roots = [
      path.join(userHome, 'anaconda3'),
      path.join(userHome, 'miniconda3'),
      path.join(process.env.LOCALAPPDATA || '', 'anaconda3'),
      path.join(process.env.LOCALAPPDATA || '', 'miniconda3')
    ].filter(Boolean)

    for (const root of roots) {
      candidates.push(path.join(root, 'envs', envName, process.platform === 'win32' ? 'python.exe' : 'bin/python3'))
    }
  }

  if (condaPrefix) {
    candidates.push(path.join(condaPrefix, process.platform === 'win32' ? 'python.exe' : 'bin/python3'))
  }

  return [...new Set(candidates.filter(exists))]
}

function runCommand(command, args, options = {}) {
  return spawnSync(command, args, {
    cwd: options.cwd || PROJECT_ROOT,
    encoding: 'utf8',
    stdio: ['ignore', 'pipe', 'pipe'],
    windowsHide: true,
    env: options.env || process.env
  })
}

function buildProbeCode(modules) {
  const modulePayload = JSON.stringify(modules)
  return [
    'import importlib',
    'import json',
    'import sys',
    `mods = ${modulePayload}`,
    'missing = []',
    'for name in mods:',
    '    try:',
    '        importlib.import_module(name)',
    '    except Exception:',
    '        missing.append(name)',
    'print("__CHACO_PYTHON__=" + sys.executable)',
    'print("__CHACO_MISSING__=" + json.dumps(missing, ensure_ascii=False))'
  ].join('\n')
}

function probePythonModules(pythonExecutable, modules) {
  const result = runCommand(pythonExecutable, ['-c', buildProbeCode(modules)])
  if (result.status !== 0) {
    return null
  }

  const lines = String(result.stdout || '')
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)

  const resolvedExecutable = lines
    .find((line) => line.startsWith('__CHACO_PYTHON__='))
    ?.replace('__CHACO_PYTHON__=', '')
    .trim()

  const missingLine = lines
    .find((line) => line.startsWith('__CHACO_MISSING__='))
    ?.replace('__CHACO_MISSING__=', '')
    .trim()

  if (!resolvedExecutable) {
    return null
  }

  let missing = []
  if (missingLine) {
    try {
      const payload = JSON.parse(missingLine)
      if (Array.isArray(payload)) {
        missing = payload.filter(Boolean)
      }
    } catch (_error) {
      missing = []
    }
  }

  return {
    executable: resolvedExecutable,
    missing,
    stdout: String(result.stdout || ''),
    stderr: String(result.stderr || '')
  }
}

function canUsePython(pythonExecutable) {
  const probe = probePythonModules(pythonExecutable, SOURCE_PROBE_MODULES)
  if (!probe || probe.missing.length > 0) {
    return null
  }
  return probe.executable
}

function tryResolveSourcePythonExecutable() {
  for (const candidate of candidatePythonPaths()) {
    const resolved = canUsePython(candidate)
    if (resolved) {
      return resolved
    }
  }

  const fallbackCommands = process.platform === 'win32'
    ? [['python'], ['py', '-3']]
    : [['python3'], ['python']]

  for (const [command, ...prefixArgs] of fallbackCommands) {
    const result = runCommand(command, [...prefixArgs, '-c', buildProbeCode(SOURCE_PROBE_MODULES)])
    if (result.status !== 0) {
      continue
    }

    const lines = String(result.stdout || '')
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean)

    const resolvedExecutable = lines
      .find((line) => line.startsWith('__CHACO_PYTHON__='))
      ?.replace('__CHACO_PYTHON__=', '')
      .trim()

    const missingLine = lines
      .find((line) => line.startsWith('__CHACO_MISSING__='))
      ?.replace('__CHACO_MISSING__=', '')
      .trim()

    if (!resolvedExecutable || !exists(resolvedExecutable)) {
      continue
    }

    let missing = []
    if (missingLine) {
      try {
        const payload = JSON.parse(missingLine)
        if (Array.isArray(payload)) {
          missing = payload.filter(Boolean)
        }
      } catch (_error) {
        missing = []
      }
    }

    if (missing.length === 0) {
      return resolvedExecutable
    }
  }

  return null
}

function resolvePreparedTargetPython() {
  if (!exists(TARGET_PYTHON)) {
    return null
  }

  return canUsePython(TARGET_PYTHON)
}

function buildSummaryFromManifest(manifest) {
  const distributions = Array.isArray(manifest?.distributions)
    ? manifest.distributions
    : (Array.isArray(manifest?.root_distributions) ? manifest.root_distributions : [])
  return {
    target_dir: TARGET_ROOT,
    source_python: manifest?.source_python || null,
    distribution_count: distributions.length,
    copied_distribution_count: Array.isArray(manifest?.copied_distributions) ? manifest.copied_distributions.length : 0,
    fallback_module_count: Array.isArray(manifest?.fallback_modules) ? manifest.fallback_modules.length : 0,
    unresolved_import_count: Array.isArray(manifest?.unresolved_imports) ? manifest.unresolved_imports.length : 0,
    missing_required_import_count: Array.isArray(manifest?.missing_required_imports) ? manifest.missing_required_imports.length : 0,
    missing_optional_import_count: Array.isArray(manifest?.missing_optional_imports) ? manifest.missing_optional_imports.length : 0,
    reused_existing_runtime: true
  }
}

function hasDirectoryEntries(target) {
  return exists(target) && fs.readdirSync(target).length > 0
}

function refreshSeedDirectory(sourceDir, targetDir) {
  fs.rmSync(targetDir, { recursive: true, force: true })
  if (!hasDirectoryEntries(sourceDir)) {
    return false
  }
  ensureDir(path.dirname(targetDir))
  fs.cpSync(sourceDir, targetDir, { recursive: true, force: true })
  return true
}

function ensureEmbeddingSeed(sourcePython) {
  const manifestPath = path.join(MODEL_EMBEDDING_SOURCE, 'chaco_embedding.json')
  if (exists(manifestPath)) {
    return false
  }
  if (!sourcePython) {
    throw new Error(
      'lightweight ONNX embedding seed is missing and no source Python is available to prepare it. ' +
      'Set CHACO_DESKTOP_PYTHON, then rerun prepare-desktop-python.'
    )
  }
  const result = runCommand(sourcePython, [
    path.join(PROJECT_ROOT, 'server', 'scripts', 'prepare_onnx_embedding_model.py')
  ])
  if (result.status !== 0) {
    throw new Error(result.stderr || result.stdout || 'failed to prepare the ONNX embedding seed')
  }
  if (!exists(manifestPath)) {
    throw new Error('ONNX embedding preparation completed without a model manifest')
  }
  return true
}

function installMissingRuntimeModules(targetPython, missingModules) {
  const specs = [...new Set(
    missingModules
      .map((name) => AUTO_INSTALL_DISTRIBUTIONS[name])
      .filter(Boolean)
  )]

  if (specs.length === 0) {
    return {
      installed: [],
      stderr: ''
    }
  }

  const result = runCommand(targetPython, [
    '-m',
    'pip',
    'install',
    '--disable-pip-version-check',
    ...specs
  ])

  if (result.status !== 0) {
    throw new Error(result.stderr || result.stdout || `failed to install required desktop runtime packages: ${specs.join(', ')}`)
  }

  return {
    installed: specs,
    stderr: String(result.stderr || '')
  }
}

function ensurePipAvailable(targetPython) {
  const versionResult = runCommand(targetPython, ['-m', 'pip', '--version'])
  if (versionResult.status === 0) {
    return
  }

  const ensurePipResult = runCommand(targetPython, ['-m', 'ensurepip', '--upgrade'])
  if (ensurePipResult.status !== 0) {
    throw new Error(ensurePipResult.stderr || ensurePipResult.stdout || 'failed to bootstrap pip in desktop runtime')
  }
}

function validateTargetRuntime(targetPython) {
  ensurePipAvailable(targetPython)

  let probe = probePythonModules(targetPython, [...REQUIRED_RUNTIME_MODULES, ...OPTIONAL_RUNTIME_MODULES])
  if (!probe) {
    throw new Error('desktop runtime validation failed: probe execution failed')
  }

  let missingRequired = probe.missing.filter((name) => REQUIRED_RUNTIME_MODULES.includes(name))
  let missingOptional = probe.missing.filter((name) => OPTIONAL_RUNTIME_MODULES.includes(name))
  let installed = []

  const unresolvedRequired = missingRequired.filter((name) => !AUTO_INSTALL_DISTRIBUTIONS[name])
  if (unresolvedRequired.length > 0) {
    throw new Error(`desktop runtime missing required modules without installer mapping: ${unresolvedRequired.join(', ')}`)
  }

  const installable = missingRequired.filter(
    (name) => AUTO_INSTALL_DISTRIBUTIONS[name]
  )
  if (installable.length > 0) {
    installed = installMissingRuntimeModules(targetPython, installable).installed
    probe = probePythonModules(targetPython, [...REQUIRED_RUNTIME_MODULES, ...OPTIONAL_RUNTIME_MODULES])
    if (!probe) {
      throw new Error('desktop runtime validation failed after package installation')
    }
    missingRequired = probe.missing.filter((name) => REQUIRED_RUNTIME_MODULES.includes(name))
    missingOptional = probe.missing.filter((name) => OPTIONAL_RUNTIME_MODULES.includes(name))
  }

  if (missingRequired.length > 0) {
    throw new Error(`desktop runtime validation failed, missing required modules: ${missingRequired.join(', ')}`)
  }

  return {
    installed,
    missingOptional,
    missingRequired: []
  }
}

function exportRequirementsLock(pythonExecutable, outputPath) {
  ensurePipAvailable(pythonExecutable)
  const result = runCommand(pythonExecutable, ['-m', 'pip', 'freeze'])
  if (result.status !== 0) {
    throw new Error(result.stderr || result.stdout || 'pip freeze failed')
  }
  writeTextFile(outputPath, String(result.stdout || '').trimEnd() + '\n')
}

function exportSourceEnvironmentArtifact(sourcePython, outputPath, reusePreparedRuntime) {
  writeTextFile(
    outputPath,
    [
      'name: chaco-desktop-build-source',
      'dependencies:',
      '  - python=3.11',
      'metadata:',
      `  source_python: ${sourcePython || 'null'}`,
      `  reuse_prepared_runtime: ${reusePreparedRuntime ? 'true' : 'false'}`,
      '  packaged_requirements: requirements-desktop-lock.txt',
      '  note: the developer Conda environment is intentionally not exported; only the packaged runtime lock is authoritative'
    ].join('\n') + '\n'
  )

  return {
    exported: true,
    sourcePython: sourcePython || null
  }
}

function exportDesktopEnvironmentArtifacts({
  sourcePython,
  targetPython,
  manifest,
  summary,
  preparedSeeds,
  validation,
  reusePreparedRuntime
}) {
  ensureDir(EXPORT_ROOT)

  exportRequirementsLock(targetPython, path.join(EXPORT_ROOT, 'requirements-desktop-lock.txt'))
  writeTextFile(
    path.join(EXPORT_ROOT, 'requirements-desktop-bootstrap.txt'),
    [
      '# Bootstrap additions required for the packaged desktop runtime.',
      ...Object.values(AUTO_INSTALL_DISTRIBUTIONS)
    ].join('\n') + '\n'
  )

  const sourceEnvironment = exportSourceEnvironmentArtifact(
    sourcePython,
    path.join(EXPORT_ROOT, 'environment-source.yml'),
    reusePreparedRuntime
  )

  writeTextFile(
    path.join(EXPORT_ROOT, 'desktop-python-manifest.json'),
    `${JSON.stringify({
      generatedAt: new Date().toISOString(),
      sourcePython,
      targetPython,
      reusePreparedRuntime,
      preparedSeeds,
      summary,
      requiredRuntimeModules: REQUIRED_RUNTIME_MODULES,
      optionalRuntimeModules: OPTIONAL_RUNTIME_MODULES,
      validation,
      sourceEnvironment,
      runtimeManifest: manifest
    }, null, 2)}\n`
  )

  return {
    sourceEnvironment
  }
}

function writeRuntimeValidationArtifact({
  sourcePython,
  targetPython,
  summary,
  validation,
  reusePreparedRuntime,
  manifest
}) {
  writeTextFile(
    RUNTIME_VALIDATION_PATH,
    `${JSON.stringify(
      {
        generatedAt: new Date().toISOString(),
        sourcePython,
        targetPython,
        reusePreparedRuntime,
        summary,
        validation,
        runtimeManifest: manifest
          ? {
              sourcePython: manifest.source_python || null,
              sourceRoot: manifest.source_root || null,
              pythonVersion: manifest.python_version || null,
              missingRequiredImports: manifest.missing_required_imports || [],
              missingOptionalImports: manifest.missing_optional_imports || [],
              unresolvedImports: manifest.unresolved_imports || []
            }
          : null
      },
      null,
      2
    )}\n`
  )
}

const VENDOR_DIR = path.join(CHAT_ROOT, 'vendor')

/**
 * pywinpty is required by the Worker PTY but the desktop lock file does not
 * always carry it, and packaging machines may be offline.  A vendored copy is
 * merged into the prepared runtime when pip cannot provide it.
 */
function installVendoredWinpty(targetPython) {
  if (process.platform !== 'win32') return false
  const sitePackages = path.join(DESKTOP_ROOT, 'python-env', 'Lib', 'site-packages')
  const vendorPkg = path.join(VENDOR_DIR, 'pywinpty', 'winpty')
  const vendorInfo = path.join(VENDOR_DIR, 'pywinpty', 'pywinpty-2.0.10.dist-info')
  const targetPkg = path.join(sitePackages, 'winpty')
  if (!exists(vendorPkg) || exists(targetPkg)) return false
  fs.mkdirSync(sitePackages, { recursive: true })
  fs.cpSync(vendorPkg, targetPkg, { recursive: true })
  if (exists(vendorInfo)) {
    fs.cpSync(vendorInfo, path.join(sitePackages, 'pywinpty-2.0.10.dist-info'), { recursive: true })
  }
  console.log('  vendored pywinpty merged into the prepared runtime')
  return true
}

function main() {
  ensureDir(DESKTOP_ROOT)

  const sourcePython = tryResolveSourcePythonExecutable()
  let summary = null
  let manifest = null
  let buildSourcePython = sourcePython
  let reusePreparedRuntime = false

  if (sourcePython) {
    const result = runCommand(sourcePython, [
      path.join(CHAT_ROOT, 'scripts', 'build-python-env.py'),
      '--project-root',
      PROJECT_ROOT,
      '--target-dir',
      TARGET_ROOT,
      '--source-python',
      sourcePython
    ])

    if (result.status !== 0) {
      throw new Error(result.stderr || result.stdout || 'prepare python env failed')
    }

    const payload = String(result.stdout || '')
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean)
      .pop()

    if (!payload) {
      throw new Error('prepare python env did not return a summary payload')
    }

    summary = JSON.parse(payload)
    manifest = readJsonFile(MANIFEST_PATH)
  } else {
    const preparedTargetPython = resolvePreparedTargetPython()
    if (!preparedTargetPython) {
      throw new Error(
        'No usable desktop Python environment found, and the existing prepared desktop runtime is also unavailable. Set CHACO_DESKTOP_PYTHON to a Python that can import quart, hypercorn, onnxruntime, and tokenizers.'
      )
    }

    manifest = readJsonFile(MANIFEST_PATH)
    summary = buildSummaryFromManifest(manifest)
    buildSourcePython = manifest?.source_python || null
    reusePreparedRuntime = true
  }

  const preparedSeeds = []

  if (ensureEmbeddingSeed(buildSourcePython)) {
    preparedSeeds.push('model_embedding_downloaded')
  }
  if (refreshSeedDirectory(MODEL_EMBEDDING_SOURCE, path.join(DATA_SEED_ROOT, 'model_embedding'))) {
    preparedSeeds.push('model_embedding')
  }

  if (!exists(TARGET_PYTHON)) {
    throw new Error(`prepared desktop runtime not found: ${TARGET_PYTHON}`)
  }

  installVendoredWinpty(TARGET_PYTHON)
  const validation = validateTargetRuntime(TARGET_PYTHON)
  const exportArtifacts = exportDesktopEnvironmentArtifacts({
    sourcePython: buildSourcePython,
    targetPython: TARGET_PYTHON,
    manifest,
    summary,
    preparedSeeds,
    validation,
    reusePreparedRuntime
  })
  writeRuntimeValidationArtifact({
    sourcePython: buildSourcePython,
    targetPython: TARGET_PYTHON,
    summary,
    validation,
    reusePreparedRuntime,
    manifest
  })

  console.log(
    JSON.stringify(
      {
        pythonExecutable: buildSourcePython,
        reusePreparedRuntime,
        targetPython: TARGET_PYTHON,
        targetDir: TARGET_ROOT,
        dataSeedRoot: DATA_SEED_ROOT,
        exportRoot: EXPORT_ROOT,
        preparedSeeds,
        distributionCount: summary.distribution_count,
        copiedDistributionCount: summary.copied_distribution_count,
        fallbackModuleCount: summary.fallback_module_count,
        sourceUnresolvedImportCount: summary.unresolved_import_count,
        sourceMissingRequiredImportCount: summary.missing_required_import_count,
        sourceMissingOptionalImportCount: summary.missing_optional_import_count,
        installedDistributions: validation.installed,
        packagedMissingRequiredModules: validation.missingRequired,
        missingOptionalModules: validation.missingOptional,
        sourceEnvironmentExported: exportArtifacts.sourceEnvironment.exported,
        manifest: manifest
          ? {
              sourceRoot: manifest.source_root,
              pythonVersion: manifest.python_version,
              missingRequiredImports: manifest.missing_required_imports || [],
              missingOptionalImports: manifest.missing_optional_imports || []
            }
          : null
      },
      null,
      2
    )
  )
}

main()
