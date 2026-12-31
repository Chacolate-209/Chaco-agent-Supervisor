import { shallowReactive } from 'vue'

// Retain only unfinished exchanges when the view is remounted. The server
// keeps durable dialogue history and can replay events for a single request.
export const chatClientId = 'web-' + Date.now() + '-' + Math.random().toString(36).slice(2)
export const pendingTurns = shallowReactive(new Map())
