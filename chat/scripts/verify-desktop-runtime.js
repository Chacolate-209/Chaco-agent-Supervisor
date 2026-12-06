const fs = require('fs')
const path = require('path')

const CHAT_ROOT = path.resolve(__dirname, '..')
const TARGET_ROOT = path.join(CHAT_ROOT, '.desktop', 'python-env')
const TARGET_PYTHON = process.platform === 'win32'
  ? path.join(TARGET_ROOT, 'python.exe')
  : path.join(TARGET_ROOT, 'bin', 'python3')
const MANIFEST_PATH = path.join(TARGET_ROOT, '.chaco-python-env.json')
const VALIDATION_PATH = path.join(TARGET_ROOT, '.chaco-runtime-validation.json')
const FRONTEND_DIST_ROOT = path.join(CHAT_ROOT, 'dist')
const FRONTEND_INDEX = path.join(FRONTEND_DIST_ROOT, 'index.html')

function exists(target) {
  return Boolean(target) && fs.existsSync(target)
}

function readJsonFile(target) {
  return JSON.parse(fs.readFileSync(target, 'utf8'))
}

function main() {
  const errors = []
  const warnings = []

  if (!exists(TARGET_PYTHON)) {
    errors.push(`prepared desktop python not found: ${TARGET_PYTHON}`)
  }

  if (!exists(MANIFEST_PATH)) {
    errors.push(`desktop python manifest not found: ${MANIFEST_PATH}`)
  }

  if (!exists(VALIDATION_PATH)) {
    errors.push(`desktop runtime validation file not found: ${VALIDATION_PATH}`)
  }

  if (!exists(FRONTEND_INDEX)) {
    errors.push(`frontend dist is missing index.html: ${FRONTEND_INDEX}`)
  }

  let validationPayload = null
  if (errors.length === 0) {
    validationPayload = readJsonFile(VALIDATION_PATH)
    const validation = validationPayload.validation || validationPayload
    const missingRequired = validation.missingRequired || validation.missing_required || []
    const missingOptional = validation.missingOptional || validation.missing_optional || []

    if (missingRequired.length > 0) {
      errors.push(`desktop runtime missing required modules: ${missingRequired.join(', ')}`)
    }

    if (missingOptional.length > 0) {
      warnings.push(`desktop runtime missing optional modules: ${missingOptional.join(', ')}`)
    }
  }

  console.log(
    JSON.stringify(
      {
        targetRoot: TARGET_ROOT,
        targetPython: TARGET_PYTHON,
        manifestPath: MANIFEST_PATH,
        validationPath: VALIDATION_PATH,
        frontendDistRoot: FRONTEND_DIST_ROOT,
        warnings,
        validation: validationPayload
          ? {
              generatedAt: validationPayload.generatedAt || '',
              reusePreparedRuntime: Boolean(validationPayload.reusePreparedRuntime),
              installed: validationPayload.validation?.installed || validationPayload.installed || [],
              missingRequired:
                validationPayload.validation?.missingRequired ||
                validationPayload.missingRequired ||
                validationPayload.validation?.missing_required ||
                validationPayload.missing_required ||
                [],
              missingOptional:
                validationPayload.validation?.missingOptional ||
                validationPayload.missingOptional ||
                validationPayload.validation?.missing_optional ||
                validationPayload.missing_optional ||
                []
            }
          : null
      },
      null,
      2
    )
  )

  if (errors.length > 0) {
    for (const error of errors) {
      console.error(error)
    }
    process.exit(1)
  }
}

main()
