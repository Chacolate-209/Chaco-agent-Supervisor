import api from './index'

/** @deprecated Fixed channels — kept for optional server listing */
export const listSourceHubPlugins = (params = {}) =>
  api.get('/source-hub/plugins', { params })

export const listSourceHubActions = (pluginId) =>
  api.get(`/source-hub/plugins/${encodeURIComponent(pluginId)}/actions`)

/** Channel backend actions (topic_news/github/bilibili packages). */
export const runSourceHubAction = async (pluginId, action, payload = {}) => {
  const response = await api.post(
    `/source-hub/plugins/${encodeURIComponent(pluginId)}/actions/${encodeURIComponent(action)}`,
    payload
  )

  // The route returns { success, result: { ok, data, error } }.  Channel views
  // should consume the action payload itself, not the transport envelope.
  if (response?.success === false) {
    throw new Error(response.error || '信源操作失败')
  }
  const result = response?.result
  if (result?.ok === false) {
    throw new Error(result.error || '信源操作失败')
  }
  return result?.data ?? result ?? response
}

export const sourceHubKbIngest = (payload) =>
  api.post('/source-hub/kb/ingest', payload)

export const getSourceHubProfile = () => api.get('/source-hub/profile')

export const saveSourceHubProfile = (payload) =>
  api.put('/source-hub/profile', payload)

export const getSourceHubChannelSpecialty = (channelId) =>
  api.get(`/source-hub/profile/channels/${encodeURIComponent(channelId)}`)

export const saveSourceHubChannelSpecialty = (channelId, payload) =>
  api.put(`/source-hub/profile/channels/${encodeURIComponent(channelId)}`, payload)

export const getSourceHubResolvedProfile = (channelId) =>
  api.get(`/source-hub/profile/channels/${encodeURIComponent(channelId)}/resolved`)

export const getMaterialsOverview = () => api.get('/source-hub/materials/overview')
/** Files sent by paired Workers; this is separate from curated material items. */
export const listWorkerInboxFiles = (params = {}) =>
  api.get('/source-hub/worker-inbox', { params })
export const listMaterials = (params = {}) =>
  api.get('/source-hub/materials', { params })

export const saveMaterial = (payload) =>
  api.post('/source-hub/materials', payload)

export const getMaterial = (itemId) =>
  api.get(`/source-hub/materials/${encodeURIComponent(itemId)}`)

export const deleteMaterial = (itemId) =>
  api.delete(`/source-hub/materials/${encodeURIComponent(itemId)}`)

export const updateMaterialStatus = (itemId, status) =>
  api.put(`/source-hub/materials/${encodeURIComponent(itemId)}/status`, { status })

export const listMaterialNotes = (itemId, params = {}) =>
  api.get(`/source-hub/materials/${encodeURIComponent(itemId)}/notes`, { params })

export const addMaterialNote = (itemId, payload) =>
  api.post(`/source-hub/materials/${encodeURIComponent(itemId)}/notes`, payload)

export const listMaterialCollections = () =>
  api.get('/source-hub/materials/collections')

export const saveMaterialCollection = (payload) =>
  api.post('/source-hub/materials/collections', payload)

export const addMaterialToCollection = (collectionId, itemId) =>
  api.post(`/source-hub/materials/collections/${encodeURIComponent(collectionId)}/items`, {
    item_id: itemId
  })

export const listMaterialArchives = (params = {}) =>
  api.get('/source-hub/materials/archives', { params })

export const migrateLegacyMaterials = (payload = { force: true }) =>
  api.post('/source-hub/materials/migrate-legacy', payload)

export const publishMaterialsToChaco = (payload) =>
  api.post('/source-hub/materials/publish-chaco', payload)

export const publishArchiveToChaco = (archiveId, payload = {}) =>
  api.post(
    `/source-hub/materials/archives/${encodeURIComponent(archiveId)}/publish-chaco`,
    payload
  )

/** Recent Source Hub → system warehouse (data/chaco) publishes. */
export const listWarehouseRecent = (params = {}) =>
  api.get('/source-hub/materials/warehouse-recent', { params })

export const getWarehouseItem = (params = {}) =>
  api.get('/source-hub/materials/warehouse-item', { params })

export const getWarehouseTree = (params = {}) =>
  api.get('/source-hub/materials/warehouse-tree', { params })

export const getWarehouseFile = (params = {}) =>
  api.get('/source-hub/materials/warehouse-file', { params })

/** One ISO week of collected materials (cache), grouped by channel. */
export const getWeeklyReport = (params = {}, config = {}) =>
  api.get('/source-hub/materials/weekly', { ...config, params })

/** Plugin manager: local zip install, enable/disable, uninstall, template. */
export const installSourceHubPlugin = (file) => {
  const form = new FormData()
  form.append('file', file)
  return api.post('/source-hub/plugins/install', form, {
    headers: { 'Content-Type': 'multipart/form-data' }
  })
}

export const getSourceHubPluginStatus = (pluginId) =>
  api.get(`/source-hub/plugins/${encodeURIComponent(pluginId)}/status`)

export const setSourceHubPluginEnabled = (pluginId, enabled) =>
  api.post(`/source-hub/plugins/${encodeURIComponent(pluginId)}/${enabled ? 'enable' : 'disable'}`)

export const uninstallSourceHubPlugin = (pluginId) =>
  api.delete(`/source-hub/plugins/${encodeURIComponent(pluginId)}`)
