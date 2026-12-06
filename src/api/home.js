import api from './index'

export const getHomeFileStats = (params) => api.get('/home/file-stats', { params })

/** Recent Source Hub materials published into system warehouse (data/chaco). */
export const getHomeSourceHubWarehouse = (params = {}) =>
  api.get('/home/source-hub-warehouse', { params })

