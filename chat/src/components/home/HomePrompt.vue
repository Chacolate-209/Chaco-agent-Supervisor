<template>
  <section class="home-prompt" aria-label="快捷交办">
    <p>{{ dateLabel }}</p>
    <form @submit.prevent="submit">
      <input
        v-model="draft"
        type="text"
        maxlength="2000"
        placeholder="问个问题，或交办一件事"
        aria-label="发给主管的消息"
      />
      <button type="submit" :disabled="busy || !draft.trim()" aria-label="发送给主管" title="发送给主管">
        <ArrowRightOutlined aria-hidden="true" />
      </button>
    </form>
    <small v-if="error" role="alert">{{ error }}</small>
  </section>
</template>

<script setup>
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowRightOutlined } from '@ant-design/icons-vue'
import { stageHomePrompt, takeHomePrompt } from '@/utils/homePrompt'

defineProps({ dateLabel: { type: String, required: true } })

const router = useRouter()
const draft = ref('')
const busy = ref(false)
const error = ref('')

async function submit() {
  const text = draft.value.trim()
  if (!text || busy.value) return
  busy.value = true
  error.value = ''
  stageHomePrompt(text)
  try {
    const failure = await router.push('/intact')
    if (failure || router.currentRoute.value.name !== 'intact') {
      takeHomePrompt()
      error.value = '未能打开主管对话，请重试。'
    }
  } catch {
    takeHomePrompt()
    error.value = '未能打开主管对话，请重试。'
  } finally {
    busy.value = false
  }
}
</script>

<style scoped>
.home-prompt { width: min(100%, 460px); }
p { margin: 0 0 10px; color: #334d61; font-size: 13px; font-weight: 650; letter-spacing: .06em; }
form {
  position: relative;
  display: grid;
  grid-template-columns: minmax(0, 1fr) 52px;
  min-height: 53px;
  border: 1px solid #8397a8;
  border-bottom-color: #274f68;
  background: linear-gradient(105deg, rgba(249,253,255,.95), rgba(234,243,248,.84));
  box-shadow: 0 10px 24px rgba(24, 52, 74, .12);
}
form::after {
  content: "";
  position: absolute;
  inset: auto 0 -1px;
  height: 2px;
  background: #b1843c;
  transform: scaleX(0);
  transform-origin: left;
  transition: transform .26s ease;
  pointer-events: none;
}
form:focus-within::after { transform: scaleX(1); }
input { min-width: 0; padding: 0 14px; border: 0; outline: 0; background: transparent; color: var(--ink); font: inherit; }
input::placeholder { color: #566b7d; }
button { border: 0; background: #17364c; color: #f1d591; font-size: 19px; cursor: pointer; }
button:hover:not(:disabled) { background: #28516b; }
button:disabled { color: #526979; background: #dae5eb; cursor: default; }
button:focus-visible { outline: 2px solid #986b22; outline-offset: -3px; }
small { display: block; margin-top: 6px; color: #802e21; }
@media (prefers-reduced-motion: reduce) { form::after { transition: none; } }
</style>
