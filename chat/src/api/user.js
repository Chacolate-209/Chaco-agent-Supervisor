import api from './index'

export const getSystemSettings = () => api.get('/user/settings')

export const saveSystemSettings = (values = {}) =>
  api.put('/user/settings', {
    values
  })

export const exportSystemSettings = () => api.get('/user/settings/export')

export const importSystemSettings = (payload = {}) =>
  api.post('/user/settings/import', payload)

export const getDesktopReadiness = () => api.get('/user/desktop-readiness')

export const getPortableDataBackupStatus = () => api.get('/user/data-backup/status')

export const exportPortableDataBackup = () =>
  api.get('/user/data-backup/export', {
    responseType: 'blob',
    timeout: 120000
  })

export const importPortableDataBackup = (file) => {
  const formData = new FormData()
  formData.append('file', file)
  return api.post('/user/data-backup/import', formData, {
    timeout: 120000
  })
}

export const getChatExpressionConfig = () => api.get('/user/chat-expression-config')

export const saveChatExpressionConfig = (config = {}) =>
  api.put('/user/chat-expression-config', {
    config
  })

/** Change the local password used to confirm file downloads (no login session). */
export const changeDownloadPassword = (payload = {}) =>
  api.post('/user/download-password', payload, { timeout: 30000 })

export const listLlmVendors = () => api.get('/user/llm-vendors')

export const fetchLlmVendorModels = (payload = {}) =>
  api.post('/user/llm-vendors/models', payload, { timeout: 30000 })
