import api from './index'

export const semanticMemoryAPI = {
  listFacts(params = {}) {
    return api.get('/semantic-memory/facts', { params })
  },

  updateFact(factId, payload) {
    return api.patch(`/semantic-memory/facts/${factId}`, payload)
  }
}
