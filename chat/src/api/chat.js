import api from './index'

export const chatAPI = {
  // 发送聊天消息
  sendMessage(prompt, history, type, chatMode, clientId) {
    return api.post('/chat/', {
      prompt,
      history,
      type,
      chat_mode: chatMode,
      client_id: clientId
    })
  },

  // 获取聊天状态
  getChatStatus() {
    return api.get('/chat/')
  },
  
  // 连接SSE
  connectSSE(clientId, clientType = 'web') {
    return new EventSource(`/api/chat/sse?client_id=${clientId}&client_type=${clientType}`)
  }
}
