// A home submission crosses one client-side route transition.
let pendingPrompt = ''

export function stageHomePrompt(text) {
  pendingPrompt = text
}

export function takeHomePrompt() {
  const text = pendingPrompt
  pendingPrompt = ''
  return text
}
