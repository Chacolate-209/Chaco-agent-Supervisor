import api from './index'

export const getAgentWorkbenchCatalog = () => api.get('/multi-agent/tools/catalog')

export const listAgentWorkbenchProfiles = () => api.get('/agent-workbench/profiles')

export const getAgentWorkbenchBoard = () => api.get('/agent-workbench/board')

export const assignAgentWorkbenchStation = (stationId, roleId = '') =>
  api.put(`/agent-workbench/board/stations/${encodeURIComponent(stationId)}`, { role_id: roleId })

export const updateAgentWorkbenchBoardLayout = (stations) =>
  api.put('/agent-workbench/board/layout', { stations })

export const getAgentWorkbenchScheduleStatus = () => api.get('/task-triggers/schedule/status')

export const listWorkbenchCliProviders = () => api.get('/agent-workbench/cli-providers')

export const listImportableCliSessions = (agentId, params = {}) =>
  api.get(`/agent-workbench/profiles/${encodeURIComponent(agentId)}/cli-sessions/importable`, { params })

export const importWorkbenchCliSession = (agentId, payload) =>
  api.post(`/agent-workbench/profiles/${encodeURIComponent(agentId)}/cli-sessions/import`, payload)

export const getWorkbenchCliThread = (agentId, params = {}) =>
  api.get(`/agent-workbench/profiles/${encodeURIComponent(agentId)}/cli-thread`, { params })

export const listAgentWorkbenchAvatars = () => api.get('/agent-workbench/avatars')

export const createAgentWorkbenchProfile = (payload) => api.post('/agent-workbench/profiles', payload)

export const updateAgentWorkbenchProfile = (agentId, payload) =>
  api.put(`/agent-workbench/profiles/${encodeURIComponent(agentId)}`, payload)

export const uploadAgentWorkbenchAvatar = (agentId, formData) =>
  api.post(`/agent-workbench/profiles/${encodeURIComponent(agentId)}/avatar`, formData)

export const listFunctionPackages = () => api.get('/agent-workbench/function-packages')

export const getFunctionPackage = (packageId) =>
  api.get(`/agent-workbench/function-packages/${encodeURIComponent(packageId)}`)

export const bindAgentFunctionPackage = (agentId, packageId) =>
  api.put(`/agent-workbench/profiles/${encodeURIComponent(agentId)}/function-package`, {
    function_package_id: packageId || ''
  })

export const listAgentWorkspaceSkills = (agentId) =>
  api.get(`/agent-workbench/profiles/${encodeURIComponent(agentId)}/workspace-skills`)

export const installAgentWorkspaceSkill = (agentId, payload) =>
  api.post(`/agent-workbench/profiles/${encodeURIComponent(agentId)}/workspace-skills`, payload)

export const removeAgentWorkspaceSkill = (agentId, skillId) =>
  api.delete(
    `/agent-workbench/profiles/${encodeURIComponent(agentId)}/workspace-skills/${encodeURIComponent(skillId)}`
  )

export const listAgentWorkbenchRuns = (params = {}) => api.get('/agent-workbench/runs', { params })

export const getRoleInvocationStatistics = () => api.get('/agent-workbench/statistics/roles')

export const getTokenUsageStatistics = (params = {}) => api.get('/charts/token-usage', { params })

export const listAgentWorkRecords = (agentId, params = {}) =>
  api.get(`/agent-workbench/profiles/${encodeURIComponent(agentId)}/work-records`, { params })

export const listAgentWorkbenchConversations = (params = {}) =>
  api.get('/agent-workbench/conversations', { params })

export const deleteAgentWorkbenchConversation = (payload) =>
  api.delete('/agent-workbench/conversations', { data: payload })

export const createAgentWorkbenchRun = (payload) => api.post('/agent-workbench/runs', payload)

export const getAgentWorkbenchRun = (runId) =>
  api.get(`/agent-workbench/runs/${encodeURIComponent(runId)}`)

export const listAgentWorkbenchResults = (agentId) =>
  api.get(`/agent-workbench/profiles/${encodeURIComponent(agentId)}/results`)

export const importAgentWorkbenchMaterials = (agentId, formData) =>
  api.post(`/agent-workbench/profiles/${encodeURIComponent(agentId)}/materials/import`, formData)

export const submitAgentWorkbenchResults = (agentId, payload) =>
  api.post(`/agent-workbench/profiles/${encodeURIComponent(agentId)}/results/submit`, payload)

export const openAgentWorkbenchResult = (agentId, payload) =>
  api.post(`/agent-workbench/profiles/${encodeURIComponent(agentId)}/results/open`, payload)

export const revealAgentWorkbenchPath = (agentId, payload) =>
  api.post(`/agent-workbench/profiles/${encodeURIComponent(agentId)}/files/reveal`, payload)

export const openAgentWorkbenchTerminal = (agentId, payload = {}) =>
  api.post(`/agent-workbench/profiles/${encodeURIComponent(agentId)}/terminal`, payload)

export const closeAgentWorkbenchTerminal = (agentId, conversationId = '') =>
  api.post(`/agent-workbench/profiles/${encodeURIComponent(agentId)}/terminal/close`, { conversation_id: conversationId })
