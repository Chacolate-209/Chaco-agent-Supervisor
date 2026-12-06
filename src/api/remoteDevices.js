import api from './index'

export const getRemoteDeviceConfig = () => api.get('/agent/remote-devices/config')

export const saveRemoteDeviceConfig = (payload = {}) =>
  api.put('/agent/remote-devices/config', payload)

export const getRemoteDeviceWorkbench = (targetId = '') =>
  api.get('/agent/remote-devices/workbench', {
    params: targetId ? { target_id: targetId } : {}
  })

export const openLocalProviderSession = (payload = {}) =>
  api.post('/agent/remote-devices/local-session/open', payload)

export const getLocalProviderSessionHistory = (params = {}) =>
  api.get('/agent/remote-devices/local-session/history', { params })
