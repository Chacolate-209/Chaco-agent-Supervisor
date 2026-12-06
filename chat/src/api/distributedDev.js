import api from './index'

export const getDistributedDevInventory = () =>
  api.get('/distributed-dev/inventory')

export const listDistributedDevJobs = () =>
  api.get('/distributed-dev/jobs')

export const createDistributedDevJob = (payload = {}) =>
  api.post('/distributed-dev/jobs', payload)

export const getDistributedDevJob = (jobId) =>
  api.get(`/distributed-dev/jobs/${encodeURIComponent(jobId)}`)

export const updateDistributedDevJob = (jobId, payload = {}) =>
  api.put(`/distributed-dev/jobs/${encodeURIComponent(jobId)}`, payload)

export const getDistributedDevWorkspace = (jobId) =>
  api.get(`/distributed-dev/jobs/${encodeURIComponent(jobId)}/workspace`)

export const readDistributedDevJobFile = (jobId, payload = {}) =>
  api.post(`/distributed-dev/jobs/${encodeURIComponent(jobId)}/files/read`, payload)

export const openDistributedDevJobPath = (jobId, payload = {}) =>
  api.post(`/distributed-dev/jobs/${encodeURIComponent(jobId)}/files/open`, payload)

export const revealDistributedDevJobPath = (jobId, payload = {}) =>
  api.post(`/distributed-dev/jobs/${encodeURIComponent(jobId)}/files/reveal`, payload)

export const generateDistributedDevStage = (jobId, stage, payload = {}) =>
  api.post(`/distributed-dev/jobs/${encodeURIComponent(jobId)}/stages/${encodeURIComponent(stage)}/generate`, payload)

export const generateDistributedDevStageAsync = (jobId, stage, payload = {}) =>
  api.post(`/distributed-dev/jobs/${encodeURIComponent(jobId)}/stages/${encodeURIComponent(stage)}/generate-async`, payload)

export const reviseDistributedDevStage = (jobId, stage, payload = {}) =>
  api.post(`/distributed-dev/jobs/${encodeURIComponent(jobId)}/stages/${encodeURIComponent(stage)}/revise`, payload)

export const reviseDistributedDevStageAsync = (jobId, stage, payload = {}) =>
  api.post(`/distributed-dev/jobs/${encodeURIComponent(jobId)}/stages/${encodeURIComponent(stage)}/revise-async`, payload)

export const confirmDistributedDevStage = (jobId, stage) =>
  api.post(`/distributed-dev/jobs/${encodeURIComponent(jobId)}/stages/${encodeURIComponent(stage)}/confirm`)

export const createDistributedDevPlanDraft = (jobId, payload = {}) =>
  api.post(`/distributed-dev/jobs/${encodeURIComponent(jobId)}/plan-drafts`, payload)

export const createDistributedDevPlanDraftAsync = (jobId, payload = {}) =>
  api.post(`/distributed-dev/jobs/${encodeURIComponent(jobId)}/plan-drafts/async`, payload)

export const getDistributedDevPlanDraft = (jobId, draftId) =>
  api.get(`/distributed-dev/jobs/${encodeURIComponent(jobId)}/plan-drafts/${encodeURIComponent(draftId)}`)

export const applyDistributedDevPlanDraft = (jobId, draftId, payload = {}) =>
  api.post(
    `/distributed-dev/jobs/${encodeURIComponent(jobId)}/plan-drafts/${encodeURIComponent(draftId)}/apply`,
    payload
  )

export const addDistributedDevSubtask = (jobId, payload = {}) =>
  api.post(`/distributed-dev/jobs/${encodeURIComponent(jobId)}/subtasks`, payload)

export const updateDistributedDevSubtask = (jobId, subtaskId, payload = {}) =>
  api.put(
    `/distributed-dev/jobs/${encodeURIComponent(jobId)}/subtasks/${encodeURIComponent(subtaskId)}`,
    payload
  )

export const dispatchDistributedDevSubtask = (jobId, subtaskId, payload = {}) =>
  api.post(
    `/distributed-dev/jobs/${encodeURIComponent(jobId)}/subtasks/${encodeURIComponent(subtaskId)}/dispatch`,
    payload
  )

export const dispatchDistributedDevSubtaskAsync = (jobId, subtaskId, payload = {}) =>
  api.post(
    `/distributed-dev/jobs/${encodeURIComponent(jobId)}/subtasks/${encodeURIComponent(subtaskId)}/dispatch-async`,
    payload
  )

export const dispatchDistributedDevSubtasksBatch = (jobId, payload = {}) =>
  api.post(
    `/distributed-dev/jobs/${encodeURIComponent(jobId)}/subtasks/dispatch-batch`,
    payload
  )

export const dispatchDistributedDevSubtasksBatchAsync = (jobId, payload = {}) =>
  api.post(
    `/distributed-dev/jobs/${encodeURIComponent(jobId)}/subtasks/dispatch-batch-async`,
    payload
  )

export const getDistributedDevBackgroundTask = (taskId) =>
  api.get(`/distributed-dev/background-tasks/${encodeURIComponent(taskId)}`)

export const listDistributedDevBackgroundTasks = (jobId) =>
  api.get(`/distributed-dev/jobs/${encodeURIComponent(jobId)}/background-tasks`)

export const recordDistributedDevSubtaskResult = (jobId, subtaskId, payload = {}) =>
  api.post(
    `/distributed-dev/jobs/${encodeURIComponent(jobId)}/subtasks/${encodeURIComponent(subtaskId)}/result`,
    payload
  )
