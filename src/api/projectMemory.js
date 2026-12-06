import api from './index'

export const projectMemoryAPI = {
  listProjects(params = {}) {
    return api.get('/project-memory/projects', { params })
  },
  getGraph(projectId) {
    return api.get(`/project-memory/projects/${encodeURIComponent(projectId)}/graph`)
  },
  updateProject(projectId, payload) {
    return api.patch(`/project-memory/projects/${encodeURIComponent(projectId)}`, payload)
  },
  reviewNode(nodeId, payload) {
    return api.patch(`/project-memory/nodes/${encodeURIComponent(nodeId)}`, payload)
  },
  deleteNode(nodeId) {
    return api.delete(`/project-memory/nodes/${encodeURIComponent(nodeId)}`)
  },
  sync() {
    return api.post('/project-memory/sync')
  },
  syncStatus(params = {}) {
    return api.get('/project-memory/sync-status', { params })
  }
}
