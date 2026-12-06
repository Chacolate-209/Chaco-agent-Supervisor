import api from './index'

export const getWorkspaceContext = () => api.get('/workspace/context')

export const getWorkspaceFiles = (params = {}) => api.get('/workspace/files', { params })

export const getWorkspaceCategories = () => api.get('/workspace/categories')

export const setWorkspaceFileCategory = (payload) => api.post('/workspace/files/category', payload)

export const setWorkspaceFileRetention = (payload) => api.post('/workspace/files/retention', payload)

export const setWorkspaceFileKnowledge = (payload) => api.post('/workspace/files/knowledge', payload)

export const getWorkspaceCleanupCandidates = (params = {}) =>
  api.get('/workspace/cleanup/candidates', { params })

export const deleteWorkspaceCleanupBatch = (payload) =>
  api.post('/workspace/cleanup/delete', payload)

export const getWorkspaceDirectories = (params = {}) => api.get('/workspace/directories', { params })

export const uploadWorkspaceFiles = (formData) => api.post('/workspace/files/upload', formData)

export const moveWorkspaceFile = (payload) => api.post('/workspace/files/move', payload)

export const renameWorkspaceFile = (payload) => api.post('/workspace/files/rename', payload)

export const archiveWorkspaceFiles = (payload) => api.post('/workspace/files/archive', payload)

export const rejectWorkspaceFiles = (payload) => api.post('/workspace/files/reject', payload)

export const deleteWorkspaceFile = (payload) => api.post('/workspace/files/delete', payload)

export const openWorkspaceFile = (payload) => api.post('/workspace/files/open', payload)

export const revealWorkspaceFile = (payload) => api.post('/workspace/files/reveal', payload)

export const getWorkspaceTrash = (params = {}) => api.get('/workspace/trash', { params })

export const restoreWorkspaceTrash = (payload) => api.post('/workspace/trash/restore', payload)

export const purgeWorkspaceTrash = (payload = {}) => api.post('/workspace/trash/purge', payload)

/** Refresh searchable-zone indexes (no extension-based folder moves). */
export const organizeWorkspaceFiles = () => api.post('/workspace/organize')

/** Start the unified Tauri desktop panel in main-system mode. */
export const launchDesktopPanel = () => api.post('/workspace/desktop-panel/launch')

/** List warehouse skill packages under source_hub/skills for chat import picker. */
export const listWorkspaceSkillCatalog = (params = {}) =>
  api.get('/workspace/skills/catalog', { params })

/** Copy warehouse skill package(s) into a work-dir skills/ folder (no skill_id). */
export const importWorkspaceSkill = (payload = {}) => api.post('/workspace/skills/import', payload)

export const listImportedWorkspaceSkills = (params = {}) =>
  api.get('/workspace/skills/imported', { params })

export const promoteExchangeFile = (payload) => api.post('/workspace/exchange/promote', payload)
