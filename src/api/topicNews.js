import api from '@/api'

export const listTopicNewsProfiles = () => api.get('/topic-news/profiles')

export const listTopicNewsSourcePacks = () => api.get('/topic-news/source-packs')

/** Auto-generate a topic source pack + assembly recipe. */
export const generateTopicNewsSourcePack = (payload) =>
  api.post('/topic-news/source-packs/generate', payload)

export const listTopicNewsSourcePackLibrary = () => api.get('/topic-news/source-packs/library')

export const saveTopicNewsSourcePackLibrary = (payload) =>
  api.post('/topic-news/source-packs/library', payload)

export const deleteTopicNewsSourcePackLibrary = (packId) =>
  api.delete(`/topic-news/source-packs/library/${encodeURIComponent(packId)}`)

export const createTopicNewsProfile = (payload) => api.post('/topic-news/profiles', payload)

export const generateTopicNewsProfile = (payload) => api.post('/topic-news/profiles/generate', payload)

export const updateTopicNewsProfile = (profileId, payload) =>
  api.put(`/topic-news/profiles/${encodeURIComponent(profileId)}`, payload)

export const deleteTopicNewsProfile = (profileId) =>
  api.delete(`/topic-news/profiles/${encodeURIComponent(profileId)}`)

export const runTopicNewsProfile = (profileId, payload = {}) =>
  api.post(`/topic-news/profiles/${encodeURIComponent(profileId)}/run`, payload)

export const listTopicNewsJobs = (params = {}) => api.get('/topic-news/jobs', { params })

export const getTopicNewsJob = (jobId) =>
  api.get(`/topic-news/jobs/${encodeURIComponent(jobId)}`)

export const listTopicNewsRuns = (params = {}) => api.get('/topic-news/runs', { params })

export const getTopicNewsRun = (runId) =>
  api.get(`/topic-news/runs/${encodeURIComponent(runId)}`)

export const listTopicNewsArticles = (params = {}) => api.get('/topic-news/articles', { params })

export const listTopicNewsEntities = (params = {}) => api.get('/topic-news/entities', { params })

export const listTopicNewsReports = (params = {}) => api.get('/topic-news/reports', { params })

export const searchTopicNews = (params = {}) => api.get('/topic-news/search', { params })

export const getTopicNewsStats = (params = {}) => api.get('/topic-news/stats', { params })

export const getTopicNewsHomeToday = (params = {}) => api.get('/topic-news/home/today', { params })

/** Personalized feed (global interest + TopicProfile ranking). */
export const getTopicNewsRecommendToday = (params = {}) =>
  api.get('/topic-news/recommend/today', { params })

export const parseTopicNewsExportToKb = (profileId, reportDate, payload = {}) =>
  api.post(`/topic-news/exports/${encodeURIComponent(profileId)}/${encodeURIComponent(reportDate)}/parse-kb`, payload)

export const openTopicNewsFile = (payload) => api.post('/topic-news/files/open', payload)

export const revealTopicNewsFile = (payload) => api.post('/topic-news/files/reveal', payload)
