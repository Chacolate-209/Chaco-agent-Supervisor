import axios from 'axios'
import { message } from 'ant-design-vue'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || '/api'
const REQUEST_TIMEOUT = 15000
const baseConfig = {
  baseURL: API_BASE_URL,
  timeout: REQUEST_TIMEOUT,
  withCredentials: true
}

axios.defaults.baseURL = API_BASE_URL
axios.defaults.timeout = REQUEST_TIMEOUT
axios.defaults.withCredentials = true

const api = axios.create({
  ...baseConfig,
  headers: {
    'Content-Type': 'application/json'
  }
})

// SSE 基础URL
export const SSE_BASE_URL = import.meta.env.VITE_SSE_BASE_URL || ''

const attachInterceptors = (client, options) => {
  client.interceptors.request.use(config => {
    // Let the browser set the multipart boundary itself.
    if (config?.data instanceof FormData) delete config.headers?.['Content-Type']
    return config
  }, error => Promise.reject(error))

  client.interceptors.response.use(
    response => (options.unwrapData ? response.data : response),
    error => {
      if (options.showMessage && !error?.config?.suppressErrorToast && error?.response?.status) {
        switch (error.response.status) {
          case 403:
            message.error('拒绝访问')
            break
          case 404:
            message.error('请求错误，未找到该资源')
            break
          case 500:
            message.error('服务器错误')
            break
          default:
            message.error(error.response.data?.message || error.response.data?.error || '请求失败')
        }
      }
      return Promise.reject(error)
    }
  )
}

attachInterceptors(api, { unwrapData: true, showMessage: true })
attachInterceptors(axios, { unwrapData: false, showMessage: false })

export default api
