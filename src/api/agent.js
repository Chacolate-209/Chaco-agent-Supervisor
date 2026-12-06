import api from './index'

export const listCliProviders = () => api.get('/agent/cli-providers')

export const listCliProviderModels = (refresh = false) => api.get('/agent/cli-providers/models', {
  params: refresh ? { refresh: 1 } : undefined,
  timeout: refresh ? 30000 : undefined
})

export const importCliProviders = () => api.post('/agent/cli-providers/import')

export const installCliProvider = (provider) => api.post(
  '/agent/cli-providers/install',
  { provider },
  { timeout: 30000 }
)

export const getCliProviderInstall = (jobId) => api.get(`/agent/cli-providers/install/${encodeURIComponent(jobId)}`)

export const registerCliProvider = (payload) => api.post('/agent/cli-providers/register', payload)

export const saveCliProviders = (providers) => api.put('/agent/cli-providers', { providers })
