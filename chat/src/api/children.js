import api from './index'

const LONG_TIMEOUT = 120000

/** List helper workers registered on the master. */
export const listChildren = (config) => api.get('/agent/children', config)

/** Upsert a helper worker (Tailscale host/IP). */
export const upsertChild = (payload = {}) => api.post('/agent/children', payload, { timeout: 60000 })

export const deleteChild = (childId) => api.delete(`/agent/children/${encodeURIComponent(childId)}`)

export const probeChild = (childId) => api.post(`/agent/children/${encodeURIComponent(childId)}/probe`, {}, { timeout: 30000 })

export const runChild = (childId, payload = {}) =>
  api.post(`/agent/children/${encodeURIComponent(childId)}/runs`, payload, { timeout: LONG_TIMEOUT })

export const getChildRun = (childId, runId) =>
  api.get(`/agent/children/${encodeURIComponent(childId)}/runs/${encodeURIComponent(runId)}`, { timeout: LONG_TIMEOUT })

/** Pull a Worker artifact into the master Worker receipt queue. */
export const importChildArtifact = (childId, runId, path) =>
  api.post(
    `/agent/children/${encodeURIComponent(childId)}/runs/${encodeURIComponent(runId)}/artifacts/import`,
    { path },
    { timeout: LONG_TIMEOUT }
  )

export const listChildWorkspace = (childId, params = {}) =>
  api.get(`/agent/children/${encodeURIComponent(childId)}/workspace/files`, {
    params,
    timeout: 30000
  })

/** Browser upload or host-path copy onto worker temp/storage. */
export const sendChildWorkspaceFile = (childId, payload) => {
  if (payload instanceof FormData) {
    return api.post(`/agent/children/${encodeURIComponent(childId)}/workspace/send`, payload, {
      timeout: LONG_TIMEOUT
    })
  }
  return api.post(`/agent/children/${encodeURIComponent(childId)}/workspace/send`, payload, {
    timeout: LONG_TIMEOUT
  })
}

/** List master warehouse files that can be sent to the selected Worker. */
export const listChildWorkspaceSources = (childId, params = {}) =>
  api.get(`/agent/children/${encodeURIComponent(childId)}/workspace/sources`, { params })

/** Pull a Worker workspace file into the master Worker receipt queue. */
export const importChildWorkspaceFile = (childId, payload = {}) =>
  api.post(`/agent/children/${encodeURIComponent(childId)}/workspace/import`, payload, {
    timeout: LONG_TIMEOUT
  })

/**
 * Send one command to a paired Worker as a signed, asynchronous v2 job.
 *
 * `allow_cli` names the executor the node should use (codex / claude /
 * deepseek_harness); an empty list lets the node fall back to its panel default.
 */
export const submitChildJob = (childId, payload = {}) =>
  api.post(`/agent/children/${encodeURIComponent(childId)}/jobs`, payload, {
    timeout: 60000
  })

/** Poll a submitted job; the response carries the Worker run and result manifest. */
export const getChildJob = (childId, jobId) =>
  api.get(
    `/agent/children/${encodeURIComponent(childId)}/jobs/${encodeURIComponent(jobId)}`,
    { timeout: 30000 }
  )

export const openChildTerminal = (childId, payload = {}) =>
  api.post(`/agent/children/${encodeURIComponent(childId)}/terminal/open`, payload, { timeout: 30000 })

export const listChildTerminalFiles = (childId, terminalId) =>
  api.get(`/agent/children/${encodeURIComponent(childId)}/terminal/${encodeURIComponent(terminalId)}/files`)

export const pushChildTerminalFile = (childId, terminalId, file) => {
  const form = new FormData()
  form.append('file', file)
  return api.post(
    `/agent/children/${encodeURIComponent(childId)}/terminal/${encodeURIComponent(terminalId)}/files`,
    form,
    { timeout: 120000 }
  )
}

export const listChildTerminalHistory = (childId) =>
  api.get(`/agent/children/${encodeURIComponent(childId)}/terminal/history`)

/** Browse one directory of the Worker workspace (file-manager view). */
export const listChildWorkspaceBrowser = (childId, path = '', internal = false) =>
  api.get(`/agent/children/${encodeURIComponent(childId)}/workspace/browse`, {
    params: { path, internal: internal ? 1 : 0 },
    timeout: 30000
  })

/** Upload one file into a directory of the Worker workspace. */
export const uploadChildWorkspaceBrowser = (childId, path, file, conflict = 'error') => {
  const form = new FormData()
  form.append('path', path || '')
  form.append('conflict', conflict || 'error')
  form.append('file', file)
  return api.post(
    `/agent/children/${encodeURIComponent(childId)}/workspace/browse`,
    form,
    { timeout: 120000 }
  )
}

/** Create one folder in the Worker workspace. */
export const createChildWorkspaceDir = (childId, path) =>
  api.post(
    `/agent/children/${encodeURIComponent(childId)}/workspace/browse/mkdir`,
    { path },
    { timeout: 30000 }
  )

/** Rename or move one entry inside the Worker workspace. */
export const moveChildWorkspaceEntry = (childId, from, to) =>
  api.post(
    `/agent/children/${encodeURIComponent(childId)}/workspace/browse/move`,
    { from, to },
    { timeout: 60000 }
  )

/** Delete one file or directory from the Worker workspace. */
export const deleteChildWorkspaceEntry = (childId, path) =>
  api.post(
    `/agent/children/${encodeURIComponent(childId)}/workspace/browse/delete`,
    { path },
    { timeout: 30000 }
  )

/** Direct download URL for one Worker workspace file. */
export const childWorkspaceDownloadUrl = (childId, path) =>
  `${
    (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/$/, '')
  }/agent/children/${encodeURIComponent(childId)}/workspace/browse/download?path=${encodeURIComponent(path)}`
