<template>
  <span class="cli-brand-icon" :class="sizeClass" :title="label" aria-hidden="true">
    <img v-if="imageSrc" :src="imageSrc" alt="" />
    <svg v-else-if="brand" viewBox="0 0 24 24" role="img">
      <path :d="brand.path" :fill="`#${brand.hex}`" />
    </svg>
    <svg v-else viewBox="0 0 24 24" fill="none">
      <rect width="24" height="24" rx="6" fill="#334155" />
      <path d="M8 12h8M12 8v8" stroke="#E2E8F0" stroke-width="2" stroke-linecap="round" />
    </svg>
  </span>
</template>

<script setup>
import { computed } from 'vue'
import {
  siClaude,
  siCursor,
  siDeepseek,
  siGithubcopilot,
  siHermes,
  siOpencode,
  siQwen
} from 'simple-icons'
import openaiIcon from '@/assets/cli/openai.png'
import antigravityIcon from '@/assets/cli/antigravity.png'
import kiroIcon from '@/assets/cli/kiro.png'

const props = defineProps({
  provider: { type: String, default: '' },
  size: { type: String, default: 'md' }
})

const aliases = {
  gemini: 'antigravity',
  google: 'antigravity',
  dsh: 'deepseek_harness',
  deepseek: 'deepseek_harness',
  'deepseek-harness': 'deepseek_harness',
  copilot: 'github_copilot',
  'github-copilot': 'github_copilot',
  cursor: 'cursor_agent',
  'cursor-agent': 'cursor_agent',
  'qwen-code': 'qwen',
  'kiro-cli': 'kiro',
  'hermes-agent': 'hermes'
}

const brandIcons = {
  claude: siClaude,
  opencode: siOpencode,
  qwen: siQwen,
  github_copilot: siGithubcopilot,
  cursor_agent: siCursor,
  deepseek_harness: siDeepseek,
  hermes: siHermes
}

const imageIcons = {
  codex: openaiIcon,
  antigravity: antigravityIcon,
  kiro: kiroIcon
}

const labels = {
  codex: 'Codex',
  claude: 'Claude',
  opencode: 'OpenCode',
  antigravity: 'Antigravity',
  deepseek_harness: 'DeepSeek Harness',
  qwen: 'Qwen Code',
  github_copilot: 'GitHub Copilot',
  cursor_agent: 'Cursor Agent',
  kiro: 'Kiro',
  hermes: 'Hermes'
}

const normalized = computed(() => {
  const key = String(props.provider || '').trim().toLowerCase().replace(/^cli\./, '')
  return aliases[key] || key
})

const brand = computed(() => brandIcons[normalized.value] || null)
const imageSrc = computed(() => imageIcons[normalized.value] || '')
const label = computed(() => labels[normalized.value] || props.provider || 'CLI')
const sizeClass = computed(() => `size-${props.size || 'md'}`)
</script>

<style scoped>
.cli-brand-icon {
  display: inline-flex;
  flex-shrink: 0;
  overflow: hidden;
  border-radius: 7px;
  background: #fff;
}
.cli-brand-icon img,
.cli-brand-icon svg {
  width: 100%;
  height: 100%;
  display: block;
}
.cli-brand-icon img {
  object-fit: contain;
  padding: 3px;
}
.size-sm { width: 18px; height: 18px; border-radius: 5px; }
.size-md { width: 24px; height: 24px; }
.size-lg { width: 36px; height: 36px; border-radius: 10px; }
</style>
