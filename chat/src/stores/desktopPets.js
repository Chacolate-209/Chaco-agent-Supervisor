import { shallowRef } from 'vue'

const storageKey = 'chaco-desktop-pet-conversations'
export const desktopPetBridge = window.electronAPI?.platform === 'win32'
  ? window.electronAPI.desktopPets
  : null

function readEnabledConversations() {
  try {
    const ids = JSON.parse(localStorage.getItem(storageKey) || '[]')
    return Array.isArray(ids) ? ids.filter((id) => typeof id === 'string') : []
  } catch {
    return []
  }
}

export const desktopPetConversations = shallowRef(desktopPetBridge ? readEnabledConversations() : [])
export const selectedPetConversation = shallowRef(localStorage.getItem('intact-view-active-conversation-id') || '')
export const desktopPetTarget = shallowRef(null)

export async function toggleDesktopPets(conversationId) {
  if (!desktopPetBridge || !conversationId) return
  const ids = new Set(desktopPetConversations.value)
  if (ids.has(conversationId)) ids.delete(conversationId)
  else ids.add(conversationId)
  const next = [...ids]
  desktopPetConversations.value = next
  try {
    localStorage.setItem(storageKey, JSON.stringify(next))
  } catch {
    // Keep the toggle usable for the current app session.
  }
}
