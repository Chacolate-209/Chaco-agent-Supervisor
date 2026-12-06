import api from './index'

/** Unified workbench targets: local CLI providers + helper workers. */
export const getWorkbench = (targetId = '') =>
  api.get('/agent/remote-devices/workbench', {
    params: targetId ? { target_id: targetId } : {}
  })

export const workbenchSend = (payload = {}) =>
  api.post('/agent/workbench/send', payload, { timeout: 120000 })

export const workbenchStatus = (params = {}) =>
  api.get('/agent/workbench/status', { params, timeout: 30000 })
