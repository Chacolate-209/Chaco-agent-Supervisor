import api from './index'

export const listScheduledAgents = (conversationId) =>
  api.get(`/agent/conversations/${encodeURIComponent(conversationId)}/scheduled-agents/`)

export const listConsultations = (conversationId) =>
  api.get(`/agent/conversations/${encodeURIComponent(conversationId)}/consultations/`)

export const clearConsultationHistory = (conversationId, provider) =>
  api.delete(
    `/agent/conversations/${encodeURIComponent(conversationId)}/consultations/${encodeURIComponent(provider)}`
  )

export const getAgentThread = (conversationId, agentSlotId, params = {}) =>
  api.get(
    `/agent/conversations/${encodeURIComponent(conversationId)}/agents/${encodeURIComponent(agentSlotId)}/thread/`,
    { params }
  )

export const getAgentTerminalState = (conversationId, agentSlotId) =>
  api.get(
    `/agent/conversations/${encodeURIComponent(conversationId)}/agents/${encodeURIComponent(agentSlotId)}/terminal/state`
  )

export const openAgentTerminal = (conversationId, agentSlotId, payload = {}) =>
  api.post(
    `/agent/conversations/${encodeURIComponent(conversationId)}/agents/${encodeURIComponent(agentSlotId)}/terminal/open`,
    payload
  )

export const closeAgentTerminal = (conversationId, agentSlotId, terminalId) =>
  api.post(
    `/agent/conversations/${encodeURIComponent(conversationId)}/agents/${encodeURIComponent(agentSlotId)}/terminal/close`,
    { terminal_id: terminalId }
  )

export const listTaskPackages = (conversationId, params = {}) =>
  api.get(`/agent/conversations/${encodeURIComponent(conversationId)}/task-packages/`, { params })

export const getTaskPackage = (conversationId, packageId) =>
  api.get(
    `/agent/conversations/${encodeURIComponent(conversationId)}/task-packages/${encodeURIComponent(packageId)}/`
  )

export const deleteTaskPackage = (conversationId, packageId) =>
  api.delete(
    `/agent/conversations/${encodeURIComponent(conversationId)}/task-packages/${encodeURIComponent(packageId)}/`
  )

export const listTaskPackageTrash = (conversationId) =>
  api.get(
    `/agent/conversations/${encodeURIComponent(conversationId)}/task-packages-trash/`
  )

export const restoreTaskPackage = (conversationId, packageId) =>
  api.post(
    `/agent/conversations/${encodeURIComponent(conversationId)}/task-packages-trash/${encodeURIComponent(packageId)}/restore`,
    {}
  )

export const getConversationWorkspace = (conversationId) =>
  api.get(`/agent/conversations/${encodeURIComponent(conversationId)}/workspace/`)

export const setConversationWorkspace = (conversationId, workspaceDir) =>
  api.put(`/agent/conversations/${encodeURIComponent(conversationId)}/workspace/`, {
    workspace_dir: workspaceDir
  })

export const getConversationProjectCapture = (conversationId) =>
  api.get(`/agent/conversations/${encodeURIComponent(conversationId)}/project-capture/`)

export const setConversationProjectCapture = (conversationId, enabled) =>
  api.put(`/agent/conversations/${encodeURIComponent(conversationId)}/project-capture/`, {
    enabled: Boolean(enabled)
  })


export const createDirectAgent = (conversationId, payload = {}) =>
  api.post(`/agent/conversations/${encodeURIComponent(conversationId)}/direct-agents`, payload, { suppressErrorToast: true })
