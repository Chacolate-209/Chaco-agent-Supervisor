<template>
  <div class="settings-page">
<header class="settings-header">
      <div class="header-leading">
        <PageBackLink />
        <div class="header-breadcrumb">SETTINGS / SYSTEM CONSOLE</div>
        <h1>系统配置中心</h1>
        <p>集中管理模型、CLI 智能体、聊天偏好、设备连接与本机数据。</p>
      </div>
    </header>

    <section class="settings-body">
<aside class="settings-tabs">
        <div class="settings-tabs-head">
          <div class="settings-tabs-title">功能模块</div>
          <div class="settings-tabs-sub">{{ tabs.length }} 个模块</div>
        </div>
        <button
          v-for="tab in tabs"
          :key="tab.key"
          class="tab-button"
          :class="{ active: activeTab === tab.key }"
          type="button"
          @click="switchTab(tab.key)"
        >
          <span class="tab-title">{{ tab.label }}</span>
          <span class="tab-desc">{{ tab.desc }}</span>
        </button>
      </aside>

      <div class="settings-content">
        <section class="module-shell">
          <div class="base-settings">
            <aside class="base-nav">
              <div class="base-nav-head">
                <div class="base-nav-title">配置分区</div>
                <div class="base-nav-sub">{{ moduleSections.length }} 个面板</div>
              </div>
              <button
                v-for="section in moduleSections"
                :key="section.key"
                class="base-nav-button"
                :class="{ active: activeBaseSection === section.key }"
                type="button"
                @click="switchBaseSection(section.key)"
              >
                <span class="nav-button-title">{{ section.title }}</span>
                <span class="nav-button-desc">{{ section.desc }}</span>
              </button>
            </aside>

            <div class="base-main">
              <section v-if="activeTab === 'model'" class="base-panel">
                  <div class="base-panel-header">
                    <div>
                      <div class="panel-kicker">SYSTEM ZONE</div>
                      <h2>{{ activeSection.title }}</h2>
                      <p>{{ activeSection.desc }}</p>
                    </div>
                    <div
                      class="panel-status"
                      :class="{
                        loading: baseLoading,
                        saving: baseSaving
                      }"
                    >
                      {{ baseSaving ? '保存中' : baseLoading ? '加载中' : '可编辑' }}
                    </div>
                  </div>

                  <div v-if="llmVendorPrefix" class="llm-vendor-card">
                    <div class="llm-vendor-head">
                      <div>
                        <div class="llm-vendor-title">接口厂商</div>
                        <p class="llm-vendor-desc">点厂商自动填 Base URL 并拉取模型；API Key 填在下方字段，保存后生效。</p>
                      </div>
                      <button
                        class="llm-vendor-refresh"
                        type="button"
                        :disabled="llmVendorLoading || !llmSelected[activeBaseSection]"
                        @click="reloadVendorModels"
                      >
                        {{ llmVendorLoading ? '拉取中…' : '拉取模型' }}
                      </button>
                    </div>
                    <div class="llm-vendor-chips">
                      <button
                        v-for="vendor in llmVendors"
                        :key="vendor.id"
                        type="button"
                        class="llm-chip"
                        :class="{
                          active: llmSelected[activeBaseSection] === vendor.id,
                          plan: vendor.kind === 'plan'
                        }"
                        @click="chooseVendor(vendor)"
                      >
                        {{ vendor.label }}
                        <span v-if="vendor.kind === 'plan'" class="llm-chip-tag">套餐</span>
                      </button>
                    </div>
                    <p v-if="activeVendor" class="llm-vendor-hint">
                      {{ activeVendor.hint }}
                      <a v-if="activeVendor.keyUrl" :href="activeVendor.keyUrl" target="_blank" rel="noreferrer">获取 API Key</a>
                    </p>
                    <p v-if="llmVendorNotice[activeBaseSection]" class="llm-vendor-note">{{ llmVendorNotice[activeBaseSection] }}</p>
                    <div v-if="llmVendorModelList.length" class="llm-model-list">
                      <button
                        v-for="model in llmVendorModelList"
                        :key="model.id"
                        type="button"
                        class="llm-model-chip"
                        :class="{ active: baseForm[`${llmVendorPrefix}_MODEL_NAME`] === model.id }"
                        :title="model.name && model.name !== model.id ? model.name : model.id"
                        @click="pickVendorModel(model)"
                      >
                        {{ model.id }}
                      </button>
                    </div>
                  </div>

                  <div v-if="activeSection.fields.length === 0 && !activeSectionGuide" class="base-empty">
                    <p>选择左侧分区后可编辑对应字段。</p>
                    <p>当前可管理 {{ baseTotalFieldCount }} 项系统参数。</p>
                  </div>

                  <div v-if="activeSection.fields.length > 0" class="base-form">
                    <div
                      v-for="field in activeSection.fields"
                      :key="field.name"
                      class="base-field-card"
                    >
                      <div class="field-header">
                        <label>{{ field.label }}</label>
                        <span
                          class="field-tag"
                          :class="{
                            ok: isFieldConfigured(field),
                            warn: !isFieldConfigured(field)
                          }"
                        >
                          {{ isFieldConfigured(field) ? '已配置' : '待配置' }}
                        </span>
                      </div>
                      <div class="field-control">
                        <input
                          v-if="field.type === 'text'"
                          v-model="baseForm[field.name]"
                          type="text"
                          :placeholder="field.placeholder || ''"
                          :disabled="baseLoading || baseSaving"
                        />
                        <input
                          v-else-if="field.type === 'password'"
                          v-model="baseForm[field.name]"
                          type="password"
                          :placeholder="field.placeholder || ''"
                          :disabled="baseLoading || baseSaving"
                        />
                        <input
                          v-else-if="field.type === 'number'"
                          v-model="baseForm[field.name]"
                          type="number"
                          :placeholder="field.placeholder || ''"
                          :disabled="baseLoading || baseSaving"
                        />
                        <div v-else-if="field.type === 'path'" class="path-input-group">
                          <input
                            v-model="baseForm[field.name]"
                            type="text"
                            :placeholder="field.placeholder || ''"
                            :disabled="baseLoading || baseSaving"
                          />
                          <button
                            v-if="canSelectLocalPath"
                            class="path-picker-button"
                            type="button"
                            :disabled="baseLoading || baseSaving"
                            @click="browseBaseFieldPath(field)"
                          >
                            导入
                          </button>
                        </div>
                        <select
                          v-else-if="field.type === 'select'"
                          v-model="baseForm[field.name]"
                          :disabled="baseLoading || baseSaving"
                        >
                          <option
                            v-for="opt in field.options || []"
                            :key="`${field.name}-${opt.value}`"
                            :value="opt.value"
                          >
                            {{ opt.label }}
                          </option>
                        </select>
                        <label v-else class="switch-label">
                          <input v-model="baseForm[field.name]" type="checkbox" :disabled="baseLoading || baseSaving" />
                          <span>{{ baseForm[field.name] ? '已启用' : '未启用' }}</span>
                        </label>
                      </div>
                    </div>
                  </div>

                  <div v-if="activeSectionGuide" class="section-guide">
                    <div class="section-guide-head">
                      <div class="section-guide-kicker">配置说明</div>
                      <div class="section-guide-title">{{ activeSectionGuide.title }}</div>
                    </div>
                    <p class="section-guide-desc">{{ activeSectionGuide.desc }}</p>
                    <ul class="section-guide-list">
                      <li v-for="(item, idx) in activeSectionGuide.items" :key="`${activeSectionGuide.title}-${idx}`">
                        {{ item }}
                      </li>
                    </ul>
                    <pre v-if="activeSectionGuide.example" class="section-guide-code">{{ activeSectionGuide.example }}</pre>
                  </div>

                  <div class="base-panel-actions">
                    <button
                      class="action-button muted"
                      type="button"
                      :disabled="baseLoading || baseSaving"
                      @click="reloadBaseSettings"
                    >
                      重载配置
                    </button>
                    <button
                      class="action-button primary"
                      type="button"
                      :disabled="baseLoading || baseSaving"
                      @click="saveBaseSettings"
                    >
                      保存全部
                    </button>
                  </div>

                  <div class="base-note">{{ baseNotice || '配置会写入 server/.env，建议保存后重启服务。' }}</div>
                
              </section>

              <section v-else-if="activeTab === 'chat' && activeBaseSection === 'chat-profile'" class="base-panel">
            <div class="base-panel-header">
              <div>
                <div class="panel-kicker">CHAT PROFILE</div>
                <h2>聊天设置</h2>
                <p>这里控制聊天提示词中的用户称呼和基础偏好；记忆库内部仍统一把当前使用者写作“用户”。</p>
              </div>
              <div
                class="panel-status"
                :class="{
                  loading: chatSettingsLoading,
                  saving: chatSettingsSaving
                }"
              >
                {{ chatSettingsSaving ? '保存中' : chatSettingsLoading ? '加载中' : '可编辑' }}
              </div>
            </div>

            <div class="chat-profile-grid">
              <label class="chat-profile-field">
                <span>如何称呼我</span>
                <input
                  v-model="chatProfileForm.display_name"
                  type="text"
                  placeholder="例如：程哥、主人、你的名字"
                  :disabled="chatSettingsLoading || chatSettingsSaving"
                />
              </label>
              <label class="chat-profile-field">
                <span>我的自我指代别名</span>
                <input
                  v-model="chatProfileForm.self_aliases"
                  type="text"
                  placeholder="用逗号分隔，例如：我，本人，用户"
                  :disabled="chatSettingsLoading || chatSettingsSaving"
                />
              </label>
              <label class="chat-profile-field chat-profile-field--wide">
                <span>聊天基础偏好</span>
                <textarea
                  v-model="chatProfileForm.basic_preferences"
                  rows="8"
                  placeholder="例如：回答尽量简洁；涉及开发时先讲结论；不要保存一次性操作请求。"
                  :disabled="chatSettingsLoading || chatSettingsSaving"
                ></textarea>
              </label>
            </div>

            <div class="section-guide">
              <div class="section-guide-head">
                <div class="section-guide-kicker">记忆库规则</div>
                <div class="section-guide-title">称呼不等于图谱主体</div>
              </div>
              <p class="section-guide-desc">
                这些设置会进入聊天系统提示词，用于自然回复。偏好记忆、语义事实和图数据的新写入会统一归到“用户”，避免“我/用户/昵称”形成多个主体。
              </p>
            </div>

            <div class="base-panel-actions">
              <button
                class="action-button muted"
                type="button"
                :disabled="chatSettingsLoading || chatSettingsSaving"
                @click="loadChatSettings"
              >
                重载
              </button>
              <button
                class="action-button primary"
                type="button"
                :disabled="chatSettingsLoading || chatSettingsSaving"
                @click="saveChatSettings"
              >
                保存聊天设置
              </button>
            </div>

            <div class="base-note">{{ chatSettingsNotice || '保存后新的聊天会立即使用；不需要重启服务。' }}</div>
            
              </section>

              <section v-else-if="activeTab === 'chat' && activeBaseSection === 'chat-voice'" class="base-panel">
                <VoiceChatSettings />
              </section>

              <section v-else-if="activeTab === 'chat'" class="base-panel base-panel--flush">
                <ChatExpressionSettings />
              </section>

              <section v-else-if="activeTab === 'cli'" class="base-panel base-panel--flush">
                <CliConfigView embedded />
              </section>

              <section v-else-if="activeTab === 'connection'" class="base-panel base-panel--flush">
                <HelperDevicesPanel />
              </section>

              <section v-else-if="activeTab === 'data' && activeBaseSection === 'data-password'" class="base-panel">
              <div class="base-panel-header">
                <div>
                  <div class="panel-kicker">DOWNLOAD PASSWORD</div>
                  <h2>下载密码</h2>
                  <p>手机取回文件、Worker 面板拉取文件时会要求输入这个本地密码；它不是账号登录，也没有会话。</p>
                </div>
              </div>
              <div class="chat-profile-grid">
                <label class="chat-profile-field">
                  <span>当前密码</span>
                  <input
                    v-model="downloadPasswordForm.current"
                    type="password"
                    placeholder="默认 123"
                    :disabled="downloadPasswordSaving"
                  />
                </label>
                <label class="chat-profile-field">
                  <span>新密码</span>
                  <input
                    v-model="downloadPasswordForm.next"
                    type="password"
                    :disabled="downloadPasswordSaving"
                  />
                </label>
                <label class="chat-profile-field">
                  <span>确认新密码</span>
                  <input
                    v-model="downloadPasswordForm.confirm"
                    type="password"
                    :disabled="downloadPasswordSaving"
                  />
                </label>
              </div>
              <div class="base-panel-actions">
                <button
                  class="action-button primary"
                  type="button"
                  :disabled="downloadPasswordSaving || !downloadPasswordForm.current || !downloadPasswordForm.next"
                  @click="saveDownloadPassword"
                >
                  {{ downloadPasswordSaving ? '保存中...' : '更新下载密码' }}
                </button>
              </div>
              <div class="base-note">{{ downloadPasswordNotice || '改完立即生效，下次手机或 Worker 取文件时使用新密码。' }}</div>
              </section>

              <section v-else-if="activeTab === 'data' && activeBaseSection === 'data-backup'" class="base-panel base-panel--flush">
<PortableDataBackupPanel
              :status="backupStatus"
              :loading="backupLoading"
              :exporting="backupExporting"
              :importing="backupImporting"
              :notice="backupNotice"
              :notice-type="backupNoticeType"
              @refresh="loadBackupStatus"
              @export-backup="downloadPortableBackup"
              @import-backup="restorePortableBackup"
            />
              </section>

              <section v-else-if="activeTab === 'data'" class="base-panel base-panel--flush">
<DesktopMigrationPanel
              :diagnostics="desktopReadiness"
              :loading="migrationLoading"
              :exporting="migrationExporting"
              :importing="migrationImporting"
              :notice="migrationNotice"
              @refresh="refreshDesktopReadiness"
              @export-config="downloadSettingsExport"
              @import-config="importSettingsPayload"
            />
              </section>
            </div>
          </div>
        </section>
      </div>
    </section>
  </div>
</template>

<script setup>
import PageBackLink from '@/components/PageBackLink.vue'
import { computed, defineAsyncComponent, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import DesktopMigrationPanel from '@/components/settings/DesktopMigrationPanel.vue'
import PortableDataBackupPanel from '@/components/settings/PortableDataBackupPanel.vue'
import ChatExpressionSettings from '@/components/settings/ChatExpressionSettings.vue'
import VoiceChatSettings from '@/components/settings/VoiceChatSettings.vue'
import HelperDevicesPanel from '@/components/HelperDevicesPanel.vue'
import {
  changeDownloadPassword,
  exportPortableDataBackup,
  exportSystemSettings,
  getChatExpressionConfig,
  getDesktopReadiness,
  fetchLlmVendorModels,
  getPortableDataBackupStatus,
  getSystemSettings,
  listLlmVendors,
  importPortableDataBackup,
  importSystemSettings,
  saveChatExpressionConfig,
  saveSystemSettings
} from '@/api/user'

const CliConfigView = defineAsyncComponent(() => import('./CliConfigView.vue'))

const router = useRouter()
const route = useRoute()

const tabs = [
  { key: 'model', label: '模型', desc: '管理系统、工具与视觉模型。' },
  { key: 'cli', label: 'CLI 智能体', desc: '登记 CLI，并为每个智能体选择执行模型。' },
  { key: 'chat', label: '聊天与个人偏好', desc: '配置称呼、基础偏好与高级聊天表述。' },
  { key: 'connection', label: '连接', desc: '管理 Worker、Tailscale 与外部消息入口。' },
  { key: 'data', label: '数据与安全', desc: '备份、迁移、运行诊断与下载密码。' }
]

const MODULE_SECTIONS = {
  chat: [
    { key: 'chat-profile', title: '聊天设置', desc: '称呼、自我指代与基础偏好' },
    { key: 'chat-expression', title: '表述提示词', desc: '聊天语气与表达规则' },
    { key: 'chat-voice', title: '语音对话', desc: '安装和管理本机语音插件' }
  ],
  cli: [
    { key: 'cli-agents', title: 'CLI 智能体', desc: '登记本机 CLI 与执行模型' }
  ],
  connection: [
    { key: 'connection-workers', title: '远程 Worker', desc: 'Tailscale 地址、命令与文件' }
  ],
  data: [
    { key: 'data-password', title: '下载密码', desc: '手机 / Worker 取文件确认' },
    { key: 'data-backup', title: '数据备份', desc: '记忆与角色的导出恢复' },
    { key: 'data-migration', title: '桌面迁移', desc: '配置迁移与运行自检' }
  ]
}
const DEFAULT_SECTION = {
  model: 'keys',
  chat: 'chat-profile',
  cli: 'cli-agents',
  connection: 'connection-workers',
  data: 'data-password'
}
const activeTab = ref('model')
const baseSections = [
  {
    key: 'keys',
    title: '系统模型',
    desc: '主管对话、资料整理与系统推理使用的默认模型。',
    fields: [
      { name: 'SYSTEM_LLM_API_KEY', label: '系统 API Key', type: 'password' },
      { name: 'SYSTEM_LLM_BASE_URL', label: '系统 Base URL', type: 'text' },
      { name: 'SYSTEM_LLM_MODEL_NAME', label: '系统 Model Name', type: 'text' }
    ]
  },
  {
    key: 'tool_llm',
    title: '工具 LLM',
    desc: '用于子任务与工具执行的模型配置。',
    fields: [
      { name: 'TOOL_LLM_API_KEY', label: 'API Key', type: 'password' },
      { name: 'TOOL_LLM_BASE_URL', label: 'Base URL', type: 'text' },
      { name: 'TOOL_LLM_MODEL_NAME', label: 'Model Name', type: 'text' }
    ]
  },
  {
    key: 'vision_llm',
    title: '视觉 LLM',
    desc: '用于图像理解与多模态能力。',
    fields: [
      { name: 'VISION_LLM_API_KEY', label: 'API Key', type: 'password' },
      { name: 'VISION_LLM_BASE_URL', label: 'Base URL', type: 'text' },
      { name: 'VISION_LLM_MODEL_NAME', label: 'Model Name', type: 'text' }
    ]
  }
]

const auxiliaryFields = [
]

const activeBaseSection = ref('keys')

const moduleSections = computed(() => {
  if (activeTab.value === 'model') {
    return baseSections.map((section) => ({
      key: section.key,
      title: section.title,
      desc: section.desc
    }))
  }
  return MODULE_SECTIONS[activeTab.value] || []
})
const baseLoading = ref(false)
const baseSaving = ref(false)
const baseNotice = ref('')
const desktopReadiness = ref({})
const migrationLoading = ref(false)
const migrationExporting = ref(false)
const migrationImporting = ref(false)
const migrationNotice = ref('')
const backupStatus = ref({})
const backupLoading = ref(false)
const backupExporting = ref(false)
const backupImporting = ref(false)
const backupNotice = ref('')
const backupNoticeType = ref('')
const downloadPasswordForm = reactive({ current: '', next: '', confirm: '' })
const downloadPasswordSaving = ref(false)
const downloadPasswordNotice = ref('')
const saveDownloadPassword = async () => {
  if (downloadPasswordForm.next !== downloadPasswordForm.confirm) {
    downloadPasswordNotice.value = '两次输入的新密码不一致'
    return
  }
  downloadPasswordSaving.value = true
  try {
    const data = await changeDownloadPassword({
      current_password: downloadPasswordForm.current,
      new_password: downloadPasswordForm.next
    })
    downloadPasswordNotice.value = data?.message || '下载密码已更新'
    downloadPasswordForm.current = ''
    downloadPasswordForm.next = ''
    downloadPasswordForm.confirm = ''
  } catch (error) {
    downloadPasswordNotice.value =
      error?.response?.data?.message || error?.message || '更新下载密码失败'
  } finally {
    downloadPasswordSaving.value = false
  }
}
const chatSettingsLoading = ref(false)
const chatSettingsSaving = ref(false)
const chatSettingsNotice = ref('')
const chatExpressionConfig = ref(null)
const chatProfileForm = reactive({
  display_name: '',
  self_aliases: '我, 本人, 用户, 当前用户, 自己',
  basic_preferences: ''
})
const baseForm = reactive({})
baseSections.forEach((section) => {
  section.fields.forEach((field) => {
    if (baseForm[field.name] !== undefined) return
    if (field.type === 'bool') {
      baseForm[field.name] = false
      return
    }
    if (field.type === 'select') {
      baseForm[field.name] = field.options?.[0]?.value ?? ''
      return
    }
    baseForm[field.name] = ''
  })
})
auxiliaryFields.forEach((field) => {
  if (baseForm[field.name] !== undefined) return
  baseForm[field.name] = field.type === 'bool' ? false : ''
})

const llmPrefixBySection = {
  keys: 'SYSTEM_LLM',
  tool_llm: 'TOOL_LLM',
  vision_llm: 'VISION_LLM'
}
const llmVendors = ref([])
const llmSelected = reactive({})
const llmVendorModels = reactive({})
const llmVendorNotice = reactive({})
const llmVendorLoading = ref(false)
const llmVendorPrefix = computed(() => llmPrefixBySection[activeBaseSection.value] || '')
const activeVendor = computed(() => llmVendors.value.find((item) => item.id === llmSelected[activeBaseSection.value]) || null)
const llmVendorModelList = computed(() => llmVendorModels[activeBaseSection.value] || [])
const normalizeBaseUrl = (value) => String(value || '').trim().replace(/\/+$/, '').toLowerCase()
const vendorHostOf = (value) => {
  try {
    return new URL(value).host
  } catch (_err) {
    return ''
  }
}

const detectVendorForSection = (sectionKey) => {
  const prefix = llmPrefixBySection[sectionKey]
  if (!prefix) return
  const url = normalizeBaseUrl(baseForm[`${prefix}_BASE_URL`])
  if (!url) return
  let matched = llmVendors.value.find((item) => item.baseUrl && normalizeBaseUrl(item.baseUrl) === url)
  if (!matched) {
    const sameHost = llmVendors.value.filter((item) => item.baseUrl && vendorHostOf(item.baseUrl) === vendorHostOf(url))
    matched =
      sameHost.find((item) => normalizeBaseUrl(item.baseUrl).startsWith(url)) ||
      sameHost.find((item) => url.startsWith(normalizeBaseUrl(item.baseUrl))) ||
      (sameHost.length === 1 ? sameHost[0] : null)
  }
  if (matched) llmSelected[sectionKey] = matched.id
}
const loadLlmVendors = async () => {
  try {
    const response = await listLlmVendors()
    const data = response?.data ?? response
    llmVendors.value = Array.isArray(data?.vendors) ? data.vendors : []
    Object.keys(llmPrefixBySection).forEach(detectVendorForSection)
  } catch (err) {
    console.error('load llm vendors failed', err)
  }
}
const fetchVendorModelsFor = async (sectionKey) => {
  const prefix = llmPrefixBySection[sectionKey]
  const vendor = llmVendors.value.find((item) => item.id === llmSelected[sectionKey])
  if (!prefix || !vendor) return
  llmVendorLoading.value = true
  llmVendorNotice[sectionKey] = ''
  try {
    const response = await fetchLlmVendorModels({
      vendor: vendor.id,
      apiKey: String(baseForm[`${prefix}_API_KEY`] || '').trim(),
      baseUrl: String(baseForm[`${prefix}_BASE_URL`] || vendor.baseUrl || '').trim()
    })
    const data = response?.data ?? response
    const models = Array.isArray(data?.models) ? data.models : []
    llmVendorModels[sectionKey] = models
    if (data?.source === 'fallback') {
      llmVendorNotice[sectionKey] = `实时拉取失败，显示 ${models.length} 个常用模型${data.warning ? `（${data.warning}）` : ''}`
    } else if (data?.source === 'live') {
      llmVendorNotice[sectionKey] = `已拉取 ${models.length} 个可用模型`
    } else {
      llmVendorNotice[sectionKey] = '该厂商没有模型清单，直接填模型名'
    }
  } catch (err) {
    llmVendorNotice[sectionKey] = '拉取模型失败，检查 Base URL 或 API Key 后重试'
    console.error('fetch llm vendor models failed', err)
  } finally {
    llmVendorLoading.value = false
  }
}
const chooseVendor = async (vendor) => {
  const sectionKey = activeBaseSection.value
  const prefix = llmPrefixBySection[sectionKey]
  if (!prefix || !vendor) return
  llmSelected[sectionKey] = vendor.id
  llmVendorNotice[sectionKey] = ''
  if (vendor.baseUrl) {
    baseForm[`${prefix}_BASE_URL`] = vendor.baseUrl
  }
  await fetchVendorModelsFor(sectionKey)
}
const reloadVendorModels = async () => {
  await fetchVendorModelsFor(activeBaseSection.value)
}
const pickVendorModel = (model) => {
  const prefix = llmPrefixBySection[activeBaseSection.value]
  if (prefix && model?.id) baseForm[`${prefix}_MODEL_NAME`] = model.id
}
const detectAllVendors = () => {
  Object.keys(llmPrefixBySection).forEach(detectVendorForSection)
}

const activeSection = computed(() => {
  const found = baseSections.find((item) => item.key === activeBaseSection.value)
  return found || baseSections[0]
})
const sectionGuideMap = {
  tool_llm: {
    title: '工具 LLM 用途边界',
    desc: '工具 LLM 只负责工具调用决策与子任务执行，不等同于图像/视频模型配置。',
    items: [
      '建议与系统 LLM 分开配置，避免主对话与工具调度争用额度。',
      '若工具调用稳定性优先，建议使用支持 function-calling 的模型。',
      '图像/视频生成能力的 provider、model、api_key 不在这里配置。'
    ],
    example: ''
  }
}
const activeSectionGuide = computed(() => sectionGuideMap[activeSection.value?.key] || null)
const baseAllFields = computed(() => baseSections.flatMap((section) => section.fields))
const baseTotalFieldCount = computed(() => baseAllFields.value.length)
const baseBoolFieldCount = computed(() => baseAllFields.value.filter((field) => field.type === 'bool').length)

const isFieldConfigured = (field) => {
  if (!field || !field.name) return false
  if (field.type === 'bool') return true
  return String(baseForm[field.name] ?? '').trim().length > 0
}

const baseConfiguredCount = computed(() =>
  baseAllFields.value.reduce((count, field) => count + (isFieldConfigured(field) ? 1 : 0), 0)
)
const baseEnabledBoolCount = computed(() =>
  baseAllFields.value.reduce((count, field) => {
    if (field.type !== 'bool') return count
    return count + (baseForm[field.name] ? 1 : 0)
  }, 0)
)
const canSelectLocalPath =
  typeof window !== 'undefined' && typeof window.electronAPI?.dialog?.selectFile === 'function'

const normalizeTab = (value) => {
  const key = String(value || '').trim()
  return tabs.some((item) => item.key === key) ? key : 'model'
}

const normalizeBaseSection = (value, tab = activeTab.value) => {
  const key = String(value || '').trim()
  const list = tab === 'model' ? baseSections : (MODULE_SECTIONS[tab] || [])
  if (list.some((item) => item.key === key)) return key
  return DEFAULT_SECTION[tab] || list[0]?.key || ''
}

const switchTab = (key) => {
  const next = normalizeTab(key)
  activeTab.value = next
  activeBaseSection.value = normalizeBaseSection(route.query.section, next)
  router.replace({
    path: '/settings',
    query: { ...route.query, tab: next, section: activeBaseSection.value }
  })
}

const switchBaseSection = (key) => {
  const next = normalizeBaseSection(key)
  activeBaseSection.value = next
  router.replace({
    path: '/settings',
    query: { ...route.query, tab: activeTab.value, section: next }
  })
}

onMounted(() => {
  activeTab.value = normalizeTab(route.query.tab)
  activeBaseSection.value = normalizeBaseSection(route.query.section, activeTab.value)
})

watch(
  () => route.query.tab,
  (val) => {
    const next = normalizeTab(val)
    if (next !== activeTab.value) {
      activeTab.value = next
      activeBaseSection.value = normalizeBaseSection('', next)
    }
  }
)

watch(
  () => route.query.section,
  (val) => {
    const next = normalizeBaseSection(val)
    if (next !== activeBaseSection.value) {
      activeBaseSection.value = next
    }
  }
)

const applyBaseValues = (values) => {
  if (!values || typeof values !== 'object') return
  const managedFields = [...baseSections.flatMap((section) => section.fields), ...auxiliaryFields]
  managedFields.forEach((field) => {
      const raw = values[field.name]
      if (field.type === 'bool') {
        if (typeof raw === 'boolean') {
          baseForm[field.name] = raw
        } else {
          const text = String(raw ?? '').trim().toLowerCase()
          baseForm[field.name] = ['1', 'true', 'yes', 'on'].includes(text)
        }
      } else if (field.type === 'select') {
        const fallback = field.options?.[0]?.value ?? ''
        baseForm[field.name] = raw == null ? fallback : String(raw)
      } else {
        baseForm[field.name] = raw == null ? '' : String(raw)
      }
  })
  detectAllVendors()
}

const collectBaseValues = () => {
  const values = {}
  const managedFields = [...baseSections.flatMap((section) => section.fields), ...auxiliaryFields]
  managedFields.forEach((field) => {
      const value = baseForm[field.name]
      if (field.type === 'bool') {
        values[field.name] = Boolean(value)
      } else if (field.type === 'number') {
        const text = String(value ?? '').trim()
        values[field.name] = text
      } else {
        values[field.name] = String(value ?? '').trim()
      }
  })
  return values
}

const normalizeAliasText = (value) => {
  const rawItems = String(value || '')
    .replace(/，/g, ',')
    .replace(/；/g, ',')
    .replace(/;/g, ',')
    .split(',')
  const result = []
  const seen = new Set()
  rawItems.forEach((item) => {
    const text = String(item || '').trim()
    const key = text.toLowerCase().replace(/\s+/g, '')
    if (!text || !key || seen.has(key)) return
    seen.add(key)
    result.push(text)
  })
  return result
}

const applyChatProfile = (config) => {
  const profile = config?.user_profile && typeof config.user_profile === 'object'
    ? config.user_profile
    : {}
  chatProfileForm.display_name = String(profile.display_name || '')
  const aliases = Array.isArray(profile.self_aliases) ? profile.self_aliases : []
  chatProfileForm.self_aliases = aliases.length
    ? aliases.map((item) => String(item || '').trim()).filter(Boolean).join(', ')
    : '我, 本人, 用户, 当前用户, 自己'
  chatProfileForm.basic_preferences = String(profile.basic_preferences || '')
}

const loadChatSettings = async () => {
  chatSettingsLoading.value = true
  chatSettingsNotice.value = ''
  try {
    const data = await getChatExpressionConfig()
    chatExpressionConfig.value = data?.config || {}
    applyChatProfile(chatExpressionConfig.value)
    chatSettingsNotice.value = '聊天设置已加载'
  } catch (err) {
    console.error('load chat settings failed', err)
    chatSettingsNotice.value = '加载聊天设置失败'
  } finally {
    chatSettingsLoading.value = false
  }
}

const saveChatSettings = async () => {
  chatSettingsSaving.value = true
  chatSettingsNotice.value = ''
  try {
    const baseConfig = chatExpressionConfig.value && typeof chatExpressionConfig.value === 'object'
      ? JSON.parse(JSON.stringify(chatExpressionConfig.value))
      : {}
    baseConfig.user_profile = {
      display_name: String(chatProfileForm.display_name || '').trim(),
      self_aliases: normalizeAliasText(chatProfileForm.self_aliases),
      basic_preferences: String(chatProfileForm.basic_preferences || '').trim()
    }
    const data = await saveChatExpressionConfig(baseConfig)
    chatExpressionConfig.value = data?.config || baseConfig
    applyChatProfile(chatExpressionConfig.value)
    chatSettingsNotice.value = data?.message || '聊天设置已保存'
  } catch (err) {
    console.error('save chat settings failed', err)
    chatSettingsNotice.value =
      String(err?.response?.data?.message || err?.response?.data?.error || '').trim() ||
      '保存聊天设置失败'
  } finally {
    chatSettingsSaving.value = false
  }
}

const browseBaseFieldPath = async (field) => {
  if (!field?.name || !canSelectLocalPath) return
  try {
    const selected = await window.electronAPI.dialog.selectFile({
      title: field.label || '选择文件',
      buttonLabel: '导入',
      filters: [{ name: 'Executable', extensions: ['exe'] }]
    })
    if (selected) {
      baseForm[field.name] = String(selected)
    }
  } catch (err) {
    console.error('browse local path failed', err)
    baseNotice.value = '打开文件选择器失败，请手动粘贴路径'
  }
}

const downloadJsonFile = (filename, payload) => {
  const blob = new Blob([`${JSON.stringify(payload, null, 2)}\n`], {
    type: 'application/json;charset=utf-8'
  })
  const url = window.URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
  window.URL.revokeObjectURL(url)
}

const downloadBlobFile = (filename, blob) => {
  const url = window.URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
  window.URL.revokeObjectURL(url)
}

const backupFileName = () => {
  const stamp = new Date().toISOString().replace(/[:]/g, '-').replace(/\.\d+Z$/, '')
  return `chaco-memory-roles-${stamp}.chaco-backup`
}

const buildExportFileName = (payload) => {
  const raw = String(payload?.exported_at || '')
  const stamp = raw
    ? raw.replace(/[:]/g, '-').replace(/\.\d+Z?$/, '').replace(/[^\dT-]/g, '_')
    : new Date().toISOString().replace(/[:]/g, '-').replace(/\.\d+Z$/, '')
  return `chaco-settings-${stamp}.json`
}

const loadBaseSettings = async () => {
  baseLoading.value = true
  baseNotice.value = ''
  try {
    const data = await getSystemSettings()
    applyBaseValues(data?.values || {})
    baseNotice.value = '已加载后端配置'
  } catch (err) {
    console.error('load base settings failed', err)
    baseNotice.value = '加载失败，请检查登录状态或后端服务'
  } finally {
    baseLoading.value = false
  }
}

const reloadBaseSettings = async () => {
  await loadBaseSettings()
  await refreshDesktopReadiness()
}

const saveBaseSettings = async () => {
  baseSaving.value = true
  baseNotice.value = ''
  try {
    const payload = collectBaseValues()
    const data = await saveSystemSettings(payload)
    applyBaseValues(data?.values || payload)
    baseNotice.value = data?.message || '保存成功'
    await refreshDesktopReadiness()
  } catch (err) {
    console.error('save base settings failed', err)
    baseNotice.value = '保存失败，请稍后重试'
  } finally {
    baseSaving.value = false
  }
}

const refreshDesktopReadiness = async () => {
  migrationLoading.value = true
  migrationNotice.value = ''
  try {
    const data = await getDesktopReadiness()
    desktopReadiness.value = data?.readiness || {}
    migrationNotice.value = '桌面运行时诊断已刷新'
  } catch (err) {
    console.error('load desktop readiness failed', err)
    migrationNotice.value = '桌面运行时诊断加载失败'
  } finally {
    migrationLoading.value = false
  }
}

const loadBackupStatus = async () => {
  backupLoading.value = true
  backupNoticeType.value = ''
  try {
    const data = await getPortableDataBackupStatus()
    backupStatus.value = data?.backup || {}
  } catch (err) {
    console.error('load portable backup status failed', err)
    backupNotice.value = '无法读取当前资料统计'
    backupNoticeType.value = 'error'
  } finally {
    backupLoading.value = false
  }
}

const downloadPortableBackup = async () => {
  backupExporting.value = true
  backupNotice.value = ''
  backupNoticeType.value = ''
  try {
    const blob = await exportPortableDataBackup()
    downloadBlobFile(backupFileName(), blob)
    backupNotice.value = '资料备份已导出。文件包含私人记忆，请妥善保管。'
  } catch (err) {
    console.error('export portable backup failed', err)
    backupNotice.value = '资料导出失败，请检查后端日志'
    backupNoticeType.value = 'error'
  } finally {
    backupExporting.value = false
  }
}

const restorePortableBackup = async (file) => {
  backupImporting.value = true
  backupNotice.value = ''
  backupNoticeType.value = ''
  try {
    const data = await importPortableDataBackup(file)
    await loadBackupStatus()
    backupNotice.value = `恢复完成：${Number(data?.role_count || 0)} 个角色，${Number(data?.memory_file_count || 0)} 个记忆主文件；向量索引正在后台重建。`
  } catch (err) {
    console.error('import portable backup failed', err)
    backupNotice.value = String(err?.response?.data?.message || '恢复失败，请确认文件来自 Chaco 资料备份')
    backupNoticeType.value = 'error'
  } finally {
    backupImporting.value = false
  }
}

const downloadSettingsExport = async () => {
  migrationExporting.value = true
  migrationNotice.value = ''
  try {
    const data = await exportSystemSettings()
    const payload = data?.export || {}
    downloadJsonFile(buildExportFileName(payload), payload)
    const ignoredCount = Array.isArray(data?.ignored_keys) ? data.ignored_keys.length : 0
    migrationNotice.value = ignoredCount > 0
      ? `配置已导出，已自动忽略 ${ignoredCount} 个机器相关字段`
      : '配置已导出'
  } catch (err) {
    console.error('export settings failed', err)
    migrationNotice.value = '配置导出失败'
  } finally {
    migrationExporting.value = false
  }
}

const importSettingsPayload = async (payload) => {
  migrationImporting.value = true
  migrationNotice.value = ''
  try {
    const data = await importSystemSettings(payload)
    applyBaseValues(data?.values || {})
    await refreshDesktopReadiness()
    const updatedCount = Array.isArray(data?.updated_keys) ? data.updated_keys.length : 0
    const ignoredCount = Array.isArray(data?.ignored_keys) ? data.ignored_keys.length : 0
    migrationNotice.value = ignoredCount > 0
      ? `配置已导入，更新 ${updatedCount} 项，忽略 ${ignoredCount} 个机器相关字段`
      : `配置已导入，更新 ${updatedCount} 项`
  } catch (err) {
    console.error('import settings failed', err)
    migrationNotice.value = '配置导入失败，请确认文件格式正确'
  } finally {
    migrationImporting.value = false
  }
}

onMounted(async () => {
  await Promise.all([loadBaseSettings(), refreshDesktopReadiness(), loadBackupStatus(), loadChatSettings(), loadLlmVendors()])
})
</script>

<style scoped>
.settings-page {
  min-height: 100vh;
  background: radial-gradient(1200px 800px at 20% 0%, rgba(53, 124, 255, 0.18), transparent 60%),
    radial-gradient(900px 700px at 80% 10%, rgba(16, 199, 216, 0.16), transparent 55%),
    #0b0f17;
  --sv-text: #162b4f;
  --sv-subtext: rgba(24, 43, 78, 0.74);
  --sv-border: rgba(120, 148, 192, 0.42);
  --sv-border-soft: rgba(123, 151, 194, 0.28);
  --sv-shadow: 0 12px 30px rgba(18, 36, 72, 0.2);
  --sv-surface-main: linear-gradient(
    145deg,
    rgba(206, 216, 233, 0.9) 0%,
    rgba(191, 204, 225, 0.88) 46%,
    rgba(173, 189, 215, 0.88) 100%
  );
  --sv-surface-soft: linear-gradient(
    145deg,
    rgba(220, 228, 240, 0.92) 0%,
    rgba(203, 214, 232, 0.9) 100%
  );
  --sv-surface-card: linear-gradient(
    145deg,
    rgba(231, 237, 245, 0.92) 0%,
    rgba(210, 220, 235, 0.9) 100%
  );
  --sv-accent: #4d78c7;
  --sv-accent-strong: #335ea9;
  --sv-accent-grad: linear-gradient(140deg, #547fcc 0%, #3962ad 100%);
  color: var(--sv-text);
  padding: 24px 32px 40px;
  display: flex;
  flex-direction: column;
}

.desktop-settings-stack {
  display: grid;
  gap: 18px;
}

.settings-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  padding: 16px 20px;
  border: 1px solid var(--sv-border);
  border-radius: 20px;
  background: var(--sv-surface-main);
  box-shadow: var(--sv-shadow);
}

.header-leading {
  min-width: 0;
}

.header-breadcrumb {
  margin-bottom: 8px;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.18em;
  color: rgba(43, 71, 125, 0.76);
  text-transform: uppercase;
}

.header-leading h1 {
  margin: 0;
  font-size: clamp(20px, 3.2vw, 30px);
  line-height: 1.1;
  letter-spacing: 0.01em;
  font-weight: 700;
  background: linear-gradient(135deg, #355ea7 0%, #4a72bd 54%, #3964b0 100%);
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
  background-clip: text;
}

.header-leading p {
  margin: 6px 0 0;
  max-width: 760px;
  color: var(--sv-subtext);
  line-height: 1.45;
  font-size: 12px;
}

.header-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.action-button {
  border-radius: 10px;
  height: 40px;
  padding: 0 18px;
  font-weight: 600;
  font-size: 13px;
  letter-spacing: 0.02em;
  cursor: pointer;
  transition: all 0.2s ease;
}

.action-button:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.action-button.ghost {
  border: 1px solid var(--sv-border);
  background: var(--sv-surface-card);
  color: var(--sv-text);
}

.action-button.muted {
  border: 1px solid var(--sv-border);
  background: var(--sv-surface-soft);
  color: var(--sv-text);
}

.action-button.primary {
  border: 1px solid transparent;
  background: var(--sv-accent-grad);
  color: #ffffff;
  box-shadow: 0 4px 14px rgba(49, 88, 159, 0.35);
}

.action-button:not(:disabled):hover {
  transform: translateY(-1px);
  box-shadow: 0 8px 18px rgba(32, 60, 108, 0.28);
}

.settings-body {
  margin-top: 20px;
  display: grid;
  grid-template-columns: 300px minmax(0, 1fr);
  gap: 18px;
  flex: 1;
  min-height: 0;
}

.settings-tabs {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 18px;
  border-radius: 20px;
  border: 1px solid var(--sv-border);
  background: var(--sv-surface-main);
  box-shadow: var(--sv-shadow);
  min-height: 0;
  overflow: auto;
}

.settings-tabs-head {
  margin-bottom: 4px;
}

.settings-tabs-title {
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.09em;
  text-transform: uppercase;
  color: rgba(41, 68, 120, 0.82);
}

.settings-tabs-sub {
  margin-top: 5px;
  font-size: 12px;
  color: rgba(34, 58, 106, 0.64);
}

.tab-button {
  text-align: left;
  padding: 12px 14px;
  border-radius: 12px;
  border: 1px solid var(--sv-border-soft);
  background: var(--sv-surface-card);
  color: var(--sv-text);
  display: flex;
  flex-direction: column;
  gap: 5px;
  cursor: pointer;
  transition: all 0.2s ease;
}

.tab-title {
  font-size: 15px;
  font-weight: 700;
}

.tab-desc {
  font-size: 12px;
  line-height: 1.5;
  color: rgba(35, 60, 107, 0.68);
}

.tab-button.active,
.tab-button:hover {
  background: var(--sv-accent-grad);
  color: #ffffff;
  border-color: transparent;
  box-shadow: 0 6px 16px rgba(41, 75, 136, 0.36);
}

.tab-button.active .tab-desc,
.tab-button:hover .tab-desc {
  color: rgba(242, 247, 255, 0.88);
}

.settings-content {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding-right: 4px;
}

.module-shell {
  border-radius: 20px;
  border: 1px solid var(--sv-border);
  background: var(--sv-surface-main);
  box-shadow: var(--sv-shadow);
  padding: 18px;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.module-head {
  padding: 14px 16px;
  border-radius: 14px;
  border: 1px solid var(--sv-border-soft);
  background: var(--sv-surface-soft);
}

.module-kicker {
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: rgba(44, 71, 125, 0.64);
}

.module-head h2 {
  margin: 8px 0 0;
  font-size: clamp(24px, 3vw, 34px);
  font-weight: 700;
  color: var(--sv-accent-strong);
}

.module-head p {
  margin: 8px 0 0;
  color: var(--sv-subtext);
  font-size: 13px;
}

.module-content {
  min-height: 0;
}

.module-content-embed {
  min-height: 0;
}

.panel-wrap {
  border-radius: 20px;
  border: 1px solid var(--sv-border);
  background: var(--sv-surface-main);
  box-shadow: var(--sv-shadow);
  padding: 20px;
}

.sub-tabs {
  display: flex;
  gap: 8px;
  padding: 6px;
  border: 1px solid var(--sv-border-soft);
  border-radius: 12px;
  background: var(--sv-surface-soft);
  margin-bottom: 16px;
}

.sub-button {
  flex: 0 0 auto;
  padding: 9px 16px;
  border-radius: 8px;
  background: var(--sv-surface-card);
  border: 1px solid var(--sv-border-soft);
  color: var(--sv-text);
  font-weight: 600;
  font-size: 13px;
  cursor: pointer;
  transition: all 0.2s ease;
}

.sub-button.active {
  background: var(--sv-accent-grad);
  color: #ffffff;
  border-color: transparent;
  box-shadow: 0 4px 12px rgba(43, 77, 138, 0.32);
}

.sub-content {
  border-radius: 16px;
  min-height: 0;
  overflow: auto;
}

.base-settings {
  display: grid;
  grid-template-columns: 280px minmax(0, 1fr);
  gap: 20px;
  align-items: start;
  min-height: 0;
}

.base-nav {
  border: 1px solid var(--sv-border);
  border-radius: 20px;
  padding: 20px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-height: 0;
  max-height: 100%;
  overflow: auto;
  background: var(--sv-surface-soft);
  box-shadow: inset 0 1px 0 rgba(245, 249, 255, 0.42);
}

.base-nav-head {
  margin-bottom: 8px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--sv-border-soft);
}

.base-nav-title {
  font-size: 13px;
  color: var(--sv-text);
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}

.base-nav-sub {
  margin-top: 6px;
  color: rgba(34, 58, 106, 0.62);
  font-size: 12px;
}

.base-nav-button {
  text-align: left;
  padding: 14px 16px;
  border-radius: 12px;
  border: 1px solid var(--sv-border-soft);
  background: var(--sv-surface-card);
  color: var(--sv-text);
  cursor: pointer;
  transition: all 0.2s ease;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.nav-button-title {
  font-weight: 700;
  font-size: 14px;
}

.nav-button-desc {
  font-size: 12px;
  line-height: 1.5;
  color: rgba(35, 60, 107, 0.68);
}

.base-nav-button.active,
.base-nav-button:hover {
  background: var(--sv-accent-grad);
  color: #ffffff;
  border-color: transparent;
  box-shadow: 0 6px 16px rgba(40, 73, 133, 0.34);
}

.base-nav-button.active .nav-button-desc,
.base-nav-button:hover .nav-button-desc {
  color: rgba(255, 255, 255, 0.85);
}

.base-main {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-height: 0;
  max-height: 100%;
}

.base-main > * {
  flex: 1 1 auto;
  min-height: 0;
}

.base-panel {
  border-radius: 20px;
  padding: 24px;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 18px;
  overflow: auto;
  border: 1px solid var(--sv-border);
  background: var(--sv-surface-soft);
  box-shadow: inset 0 1px 0 rgba(244, 248, 255, 0.38);
}

.chat-settings-panel {
  border-radius: 20px;
  padding: 24px;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 18px;
  overflow: auto;
  border: 1px solid var(--sv-border);
  background: var(--sv-surface-soft);
  box-shadow: inset 0 1px 0 rgba(244, 248, 255, 0.38);
}

.settings-stack {
  display: grid;
  grid-auto-rows: max-content;
  align-content: start;
  gap: 18px;
  padding: 18px;
  overflow: auto;
}

.connection-panel {
  border: 1px solid var(--sv-border-soft);
  border-radius: 18px;
  background: rgba(219, 228, 242, 0.82);
  box-shadow: var(--sv-shadow);
  overflow: hidden;
}

.chat-profile-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.chat-profile-field {
  border-radius: 14px;
  border: 1px solid var(--sv-border-soft);
  background: var(--sv-surface-card);
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.chat-profile-field--wide {
  grid-column: 1 / -1;
}

.chat-profile-field span {
  color: var(--sv-text);
  font-weight: 700;
  font-size: 13px;
}

.chat-profile-field input,
.chat-profile-field textarea {
  width: 100%;
  background: linear-gradient(140deg, rgba(225, 234, 245, 0.9), rgba(205, 218, 236, 0.9));
  border: 1px solid var(--sv-border);
  border-radius: 8px;
  padding: 10px 14px;
  color: var(--sv-text);
  font-size: 13px;
  line-height: 1.5;
  transition: all 0.2s ease;
  resize: vertical;
}

.chat-profile-field input:focus,
.chat-profile-field textarea:focus {
  outline: none;
  border-color: rgba(68, 105, 167, 0.72);
  box-shadow: 0 0 0 3px rgba(70, 106, 166, 0.16);
}

.chat-profile-field input:disabled,
.chat-profile-field textarea:disabled {
  opacity: 0.5;
  cursor: not-allowed;
  background: rgba(193, 204, 222, 0.8);
}

.base-panel-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--sv-border-soft);
}

.panel-kicker {
  margin-bottom: 6px;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.2em;
  color: rgba(44, 71, 125, 0.62);
  text-transform: uppercase;
}

.base-panel-header h2 {
  margin: 0;
  font-size: clamp(22px, 3.2vw, 36px);
  background: linear-gradient(135deg, #355ea7 0%, #4970ba 100%);
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
  background-clip: text;
  font-weight: 700;
  line-height: 1.1;
}

.base-panel-header p {
  margin: 8px 0 0;
  color: var(--sv-subtext);
  max-width: 760px;
  font-size: 13px;
}

.panel-status {
  padding: 8px 16px;
  border-radius: 8px;
  background: var(--sv-surface-card);
  color: var(--sv-text);
  font-weight: 700;
  font-size: 12px;
  border: 1px solid var(--sv-border-soft);
}

.panel-status.loading {
  background: linear-gradient(135deg, rgba(243, 229, 196, 0.82), rgba(230, 211, 170, 0.82));
  color: #8a6d00;
  border-color: rgba(200, 160, 60, 0.3);
}

.panel-status.saving {
  background: linear-gradient(135deg, rgba(199, 235, 221, 0.82), rgba(178, 218, 202, 0.82));
  color: #3f6c8b;
  border-color: rgba(60, 180, 130, 0.3);
}

.base-empty {
  border: 2px dashed rgba(110, 141, 190, 0.38);
  border-radius: 16px;
  padding: 32px;
  color: rgba(33, 58, 104, 0.64);
  background: var(--sv-surface-card);
  text-align: center;
}

.base-empty p {
  margin: 0;
}

.base-empty p + p {
  margin-top: 8px;
}

.base-form {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.base-field-card {
  border-radius: 14px;
  border: 1px solid var(--sv-border-soft);
  background: var(--sv-surface-card);
  padding: 16px;
  transition: all 0.2s ease;
}

.base-field-card:hover {
  border-color: rgba(90, 126, 183, 0.48);
  box-shadow: 0 6px 14px rgba(29, 53, 95, 0.18);
}

.field-header {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  align-items: center;
  margin-bottom: 10px;
}

.field-header label {
  color: var(--sv-text);
  font-weight: 700;
  font-size: 13px;
}

.field-tag {
  padding: 3px 10px;
  border-radius: 6px;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.02em;
}

.field-tag.ok {
  background: linear-gradient(135deg, #eef1f1 0%, #d8dfe1 100%);
  color: #3f6c8b;
  border: 1px solid rgba(60, 180, 130, 0.3);
}

.field-tag.warn {
  background: linear-gradient(135deg, #fff8e6 0%, #ffefcc 100%);
  color: #8a6d00;
  border: 1px solid rgba(200, 160, 60, 0.3);
}

.field-control input[type='text'],
.field-control input[type='password'],
.field-control input[type='number'],
.field-control select {
  width: 100%;
  background: linear-gradient(140deg, rgba(225, 234, 245, 0.9), rgba(205, 218, 236, 0.9));
  border: 1px solid var(--sv-border);
  border-radius: 8px;
  padding: 10px 14px;
  color: var(--sv-text);
  font-size: 13px;
  transition: all 0.2s ease;
}

.field-control input:focus,
.field-control select:focus {
  outline: none;
  border-color: rgba(68, 105, 167, 0.72);
  box-shadow: 0 0 0 3px rgba(70, 106, 166, 0.16);
}

.field-control input:disabled,
.field-control select:disabled {
  opacity: 0.5;
  cursor: not-allowed;
  background: rgba(193, 204, 222, 0.8);
}

.path-input-group {
  display: flex;
  align-items: center;
  gap: 8px;
}

.path-input-group input {
  flex: 1 1 auto;
  min-width: 0;
}

.path-picker-button {
  flex: 0 0 auto;
  height: 38px;
  padding: 0 12px;
  border-radius: 8px;
  border: 1px solid var(--sv-border-soft);
  background: var(--sv-surface-card);
  color: var(--sv-text);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s ease;
}

.path-picker-button:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.path-picker-button:not(:disabled):hover {
  transform: translateY(-1px);
  box-shadow: 0 4px 12px rgba(32, 60, 108, 0.24);
}

.switch-label {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  color: var(--sv-text);
  font-weight: 600;
  font-size: 13px;
}

.switch-label input[type='checkbox'] {
  width: 18px;
  height: 18px;
  accent-color: #5b8def;
}

.base-note {
  padding: 12px 16px;
  border-radius: 10px;
  border: 1px solid var(--sv-border-soft);
  color: rgba(34, 58, 106, 0.74);
  background: var(--sv-surface-card);
  font-size: 12px;
}

.section-guide {
  border-radius: 12px;
  border: 1px solid var(--sv-border-soft);
  background: var(--sv-surface-card);
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.section-guide-head {
  display: flex;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
}

.section-guide-kicker {
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: rgba(47, 76, 132, 0.7);
}

.section-guide-title {
  font-size: 14px;
  font-weight: 700;
  color: var(--sv-text);
}

.section-guide-desc {
  margin: 0;
  font-size: 12px;
  line-height: 1.55;
  color: var(--sv-subtext);
}

.section-guide-list {
  margin: 0;
  padding-left: 18px;
  display: grid;
  gap: 6px;
  color: var(--sv-text);
  font-size: 12px;
  line-height: 1.55;
}

.section-guide-code {
  margin: 0;
  border-radius: 8px;
  border: 1px solid var(--sv-border-soft);
  background: var(--sv-surface-soft);
  color: var(--sv-text);
  padding: 10px 12px;
  font-size: 12px;
  line-height: 1.5;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-word;
}

.base-panel-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}

.overview-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}

.overview-card {
  border-radius: 16px;
  border: 1px solid var(--sv-border-soft);
  background: var(--sv-surface-card);
  color: var(--sv-text);
  padding: 18px;
  text-align: center;
  transition: all 0.2s ease;
}

.overview-card:hover {
  border-color: rgba(88, 126, 185, 0.46);
  box-shadow: 0 6px 14px rgba(29, 53, 95, 0.18);
}

.overview-title {
  font-size: 11px;
  text-transform: uppercase;
  letter-spacing: 0.1em;
  color: rgba(47, 76, 132, 0.7);
  font-weight: 700;
}

.overview-value {
  margin-top: 8px;
  font-size: 28px;
  font-weight: 700;
  background: linear-gradient(135deg, #355ea7 0%, #4970ba 100%);
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
  background-clip: text;
}

.overview-value.small {
  font-size: 24px;
}

.overview-sub {
  margin-top: 6px;
  font-size: 12px;
  color: rgba(35, 60, 107, 0.68);
}

.kb-panel {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-height: 0;
  padding: 8px;
}

.kb-header {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: flex-start;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--sv-border-soft);
}

.kb-title {
  font-size: 16px;
  font-weight: 700;
  color: var(--sv-text);
}

.kb-sub {
  font-size: 13px;
  color: rgba(35, 60, 107, 0.68);
  margin-top: 4px;
}

.kb-actions {
  display: flex;
  gap: 8px;
}

.kb-create {
  display: grid;
  grid-template-columns: 180px 180px minmax(0, 1fr) auto;
  gap: 14px;
  align-items: end;
  padding: 18px;
  border-radius: 14px;
  border: 1px solid var(--sv-border-soft);
  background: var(--sv-surface-card);
}

.kb-field {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.kb-field label {
  font-size: 12px;
  color: rgba(47, 76, 132, 0.8);
  font-weight: 600;
}

.kb-field input {
  border: 1px solid var(--sv-border);
  background: linear-gradient(140deg, rgba(225, 234, 245, 0.9), rgba(205, 218, 236, 0.9));
  color: var(--sv-text);
  border-radius: 8px;
  padding: 10px 14px;
  font-size: 13px;
  transition: all 0.2s ease;
}

.kb-field input:focus {
  outline: none;
  border-color: rgba(68, 105, 167, 0.72);
  box-shadow: 0 0 0 3px rgba(70, 106, 166, 0.16);
}

.kb-field-wide {
  min-width: 0;
}

.kb-create-actions {
  display: flex;
  justify-content: flex-end;
}

.kb-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  border-top: 1px solid var(--sv-border-soft);
  padding-top: 14px;
  overflow: auto;
}

.kb-row {
  display: grid;
  grid-template-columns: 180px 160px minmax(0, 1fr) 80px 180px;
  gap: 12px;
  align-items: center;
  padding: 14px 16px;
  background: var(--sv-surface-card);
  border: 1px solid var(--sv-border-soft);
  border-radius: 12px;
  color: var(--sv-text);
  font-size: 13px;
  transition: all 0.2s ease;
}

.kb-row:hover {
  border-color: rgba(88, 126, 185, 0.46);
  box-shadow: 0 6px 14px rgba(29, 53, 95, 0.18);
}

.kb-row input {
  width: 100%;
  background: linear-gradient(140deg, rgba(225, 234, 245, 0.9), rgba(205, 218, 236, 0.9));
  border: 1px solid var(--sv-border);
  border-radius: 6px;
  color: var(--sv-text);
  padding: 6px 10px;
  font-size: 13px;
}

.kb-row.kb-head {
  background: transparent;
  border: none;
  color: rgba(47, 76, 132, 0.7);
  font-size: 11px;
  text-transform: uppercase;
  letter-spacing: 0.1em;
  font-weight: 700;
  padding-bottom: 0;
}

.kb-row.kb-head:hover {
  box-shadow: none;
}

.kb-id {
  font-size: 11px;
  color: rgba(47, 76, 132, 0.52);
  margin-top: 2px;
}

.mini-button {
  border: 1px solid var(--sv-border-soft);
  border-radius: 8px;
  height: 32px;
  padding: 0 14px;
  font-size: 12px;
  font-weight: 600;
  color: var(--sv-text);
  background: var(--sv-surface-card);
  cursor: pointer;
  transition: all 0.2s ease;
}

.mini-button.primary {
  background: var(--sv-accent-grad);
  color: #ffffff;
  border-color: transparent;
}

.mini-button.danger {
  background: linear-gradient(135deg, rgba(232, 198, 206, 0.92), rgba(220, 178, 188, 0.92));
  color: #715524;
  border-color: rgba(150, 78, 92, 0.3);
}

.mini-button:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.mini-button:not(:disabled):hover {
  transform: translateY(-1px);
  box-shadow: 0 4px 12px rgba(32, 60, 108, 0.24);
}

.kb-actions-cell {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}

.kb-empty {
  padding: 20px;
  color: rgba(47, 76, 132, 0.54);
  text-align: center;
}

/* Embedded modules: unify nested pages inside SettingsView. */
.module-content-embed :deep(.capability-manage),
.module-content-embed :deep(.agent-create-page),
.module-content-embed :deep(.manage-page) {
  min-height: 0;
  height: auto;
  padding: 0;
  background: transparent;
  color: var(--sv-text);
}

.module-content-embed :deep(.capability-manage.embedded) {
  max-height: none;
}

.module-content-embed :deep(.capability-manage .manage-header),
.module-content-embed :deep(.manage-page .manage-header),
.module-content-embed :deep(.agent-create-page .create-header),
.module-content-embed :deep(.capability-manage .panel),
.module-content-embed :deep(.manage-page .panel-card),
.module-content-embed :deep(.agent-create-page .panel-card),
.module-content-embed :deep(.manage-page .section-card),
.module-content-embed :deep(.manage-page .manager-item),
.module-content-embed :deep(.capability-manage .cap-card),
.module-content-embed :deep(.agent-create-page .agent-item),
.module-content-embed :deep(.manage-page .kb-item),
.module-content-embed :deep(.manage-page .binding-item) {
  background: var(--sv-surface-card);
  border-color: var(--sv-border-soft);
  color: var(--sv-text);
  box-shadow: none;
}

.module-content-embed :deep(.capability-manage .panel-title),
.module-content-embed :deep(.manage-page .panel-title),
.module-content-embed :deep(.agent-create-page .panel-card h3),
.module-content-embed :deep(.manage-page .section-title),
.module-content-embed :deep(.capability-manage .cap-title),
.module-content-embed :deep(.agent-create-page .agent-name),
.module-content-embed :deep(.manage-page .kb-name),
.module-content-embed :deep(.manage-page .manager-name) {
  color: var(--sv-text);
}

.module-content-embed :deep(.capability-manage .outline-button),
.module-content-embed :deep(.capability-manage .ghost-button),
.module-content-embed :deep(.manage-page .outline-button),
.module-content-embed :deep(.manage-page .ghost-button),
.module-content-embed :deep(.manage-page .primary-button),
.module-content-embed :deep(.agent-create-page .outline-button),
.module-content-embed :deep(.agent-create-page .ghost-button),
.module-content-embed :deep(.agent-create-page .primary-button) {
  background: var(--sv-surface-soft);
  border-color: var(--sv-border-soft);
  color: var(--sv-text);
}

.module-content-embed :deep(.capability-manage .primary-button),
.module-content-embed :deep(.manage-page .primary-button),
.module-content-embed :deep(.agent-create-page .primary-button) {
  background: var(--sv-accent-grad);
  color: #ffffff;
  border-color: transparent;
}

.module-content-embed :deep(input),
.module-content-embed :deep(textarea),
.module-content-embed :deep(select) {
  background: linear-gradient(140deg, rgba(225, 234, 245, 0.9), rgba(205, 218, 236, 0.9));
  border-color: var(--sv-border);
  color: var(--sv-text);
}

/* ===== Neon compact override (desktop-first) ===== */
.settings-page {
  height: 100vh;
  min-height: 0;
  overflow: hidden;
  padding: 12px 14px 14px;
  gap: 10px;
  background:
    radial-gradient(1200px 820px at 12% -8%, rgba(61, 124, 255, 0.24), transparent 62%),
    radial-gradient(1100px 760px at 88% 6%, rgba(51, 228, 214, 0.22), transparent 58%),
    #060c16;
  --sv-text: #cfe8ff;
  --sv-subtext: rgba(184, 217, 244, 0.76);
  --sv-border: rgba(108, 179, 236, 0.42);
  --sv-border-soft: rgba(103, 164, 224, 0.28);
  --sv-shadow: 0 10px 24px rgba(4, 12, 25, 0.55);
  --sv-surface-main: linear-gradient(132deg, rgba(8, 16, 34, 0.9) 0%, rgba(10, 21, 42, 0.88) 52%, rgba(10, 26, 45, 0.86) 100%);
  --sv-surface-soft: linear-gradient(136deg, rgba(9, 18, 36, 0.92) 0%, rgba(12, 24, 45, 0.9) 100%);
  --sv-surface-card: linear-gradient(140deg, rgba(8, 16, 33, 0.9) 0%, rgba(10, 20, 40, 0.88) 100%);
  --sv-accent-grad: linear-gradient(135deg, rgba(105, 231, 246, 0.88) 0%, rgba(109, 193, 255, 0.84) 55%, rgba(116, 236, 223, 0.8) 100%);
}

.settings-header,
.settings-tabs,
.module-shell {
  border-radius: 14px;
}

.settings-header {
  padding: 10px 14px;
  gap: 10px;
}

.header-breadcrumb {
  font-size: 10px;
  color: rgba(149, 205, 247, 0.8);
}

.header-leading h1 {
  font-size: clamp(18px, 2.4vw, 24px);
  line-height: 1;
  background: linear-gradient(135deg, #d8dfe1 0%, #8fb6d6 42%, #d6b564 100%);
}

.header-leading p {
  margin-top: 5px;
  max-width: 720px;
  line-height: 1.35;
  font-size: 11px;
}

.header-actions {
  gap: 8px;
}

.action-button {
  height: 32px;
  padding: 0 14px;
  font-size: 12px;
  border-radius: 8px;
}

.action-button.ghost,
.action-button.muted {
  background: var(--sv-surface-card);
  border-color: var(--sv-border-soft);
  color: var(--sv-text);
}

.action-button.primary {
  color: #072132;
  border-color: rgba(138, 231, 246, 0.35);
  box-shadow: 0 0 14px rgba(105, 217, 246, 0.35);
}

.settings-body {
  margin-top: 0;
  grid-template-columns: 230px minmax(0, 1fr);
  gap: 10px;
  overflow: hidden;
}

.settings-tabs {
  padding: 10px;
  gap: 8px;
}

.settings-tabs-title {
  font-size: 11px;
  color: rgba(155, 211, 247, 0.84);
}

.settings-tabs-sub {
  margin-top: 4px;
  font-size: 11px;
  color: rgba(161, 199, 232, 0.72);
}

.tab-button {
  padding: 10px 11px;
  border-radius: 10px;
}

.tab-title {
  font-size: 13px;
}

.tab-desc {
  font-size: 11px;
  line-height: 1.35;
  color: rgba(177, 209, 238, 0.76);
}

.tab-button.active,
.tab-button:hover {
  background: linear-gradient(135deg, rgba(98, 176, 255, 0.3), rgba(91, 248, 226, 0.22));
  color: #dffbff;
  border-color: rgba(120, 230, 248, 0.48);
  box-shadow: inset 0 0 18px rgba(92, 194, 255, 0.18), 0 0 16px rgba(92, 194, 255, 0.16);
}

.settings-content,
.module-shell,
.module-content {
  min-height: 0;
  overflow: hidden;
}

.settings-content {
  display: flex;
}

.module-shell {
  padding: 10px;
  gap: 8px;
  width: 100%;
}

.module-head {
  padding: 10px 12px;
  border-radius: 10px;
  flex: 0 0 auto;
}

.module-kicker,
.panel-kicker {
  font-size: 9px;
  letter-spacing: 0.16em;
  color: rgba(147, 203, 241, 0.65);
}

.module-head h2,
.base-panel-header h2 {
  line-height: 1;
  /* `background` shorthand resets background-clip, so re-apply the text clip
     after the gradient or the heading renders as a solid bar. */
  background: linear-gradient(135deg, #d8dfe1 0%, #8fb6d6 52%, #d6b564 100%);
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
}

.module-head h2 {
  margin-top: 6px;
  font-size: clamp(28px, 2.7vw, 42px);
}

.module-head p {
  margin-top: 6px;
  font-size: 11px;
}

.module-content-embed,
.sub-content {
  flex: 1;
  min-height: 0;
  overflow: hidden;
}

.module-bridge-card {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  align-items: flex-start;
  padding: 14px 16px;
  margin-bottom: 10px;
  border-radius: 12px;
  border: 1px solid var(--sv-border-soft);
  background:
    radial-gradient(circle at top right, rgba(98, 176, 255, 0.16), transparent 36%),
    linear-gradient(140deg, rgba(9, 18, 36, 0.94), rgba(12, 24, 45, 0.9));
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.04);
}

.module-bridge-card h2 {
  margin: 8px 0 8px;
  font-size: clamp(18px, 2vw, 24px);
  line-height: 1.08;
  background: linear-gradient(135deg, #d8dfe1 0%, #8fb6d6 52%, #d6b564 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}

.module-bridge-card p {
  margin: 0;
  max-width: 760px;
  font-size: 12px;
  line-height: 1.5;
  color: rgba(177, 209, 238, 0.78);
}

.module-bridge-actions {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}

.base-settings {
  grid-template-columns: 170px minmax(0, 1fr);
  gap: 10px;
  height: 100%;
  min-height: 0;
  overflow: hidden;
}

.base-nav {
  border-radius: 12px;
  padding: 10px;
  gap: 6px;
}

.base-nav-title {
  font-size: 11px;
  color: rgba(181, 222, 249, 0.86);
}

.base-nav-sub {
  margin-top: 4px;
  font-size: 10px;
  color: rgba(168, 203, 232, 0.7);
}

.base-nav-button {
  padding: 8px 9px;
  border-radius: 9px;
  gap: 2px;
}

.nav-button-title {
  font-size: 12px;
}

.nav-button-desc {
  font-size: 10px;
  line-height: 1.35;
  color: rgba(173, 208, 237, 0.72);
}

.base-main {
  gap: 8px;
  overflow: hidden;
}

.base-panel {
  border-radius: 12px;
  padding: 12px;
  gap: 10px;
}

.base-panel-header {
  gap: 10px;
  padding-bottom: 8px;
}

.base-panel-header h2 {
  font-size: clamp(26px, 2.2vw, 34px);
}

.base-panel-header p {
  margin-top: 6px;
  max-width: 620px;
  font-size: 11px;
}

.panel-status {
  padding: 6px 12px;
  border-radius: 999px;
  font-size: 11px;
  background: rgba(12, 26, 47, 0.86);
  color: #bfe8ff;
}

.base-empty {
  border-radius: 12px;
  padding: 20px;
  font-size: 12px;
  color: rgba(175, 210, 236, 0.75);
  background: rgba(10, 21, 41, 0.62);
}

.base-form {
  gap: 8px;
}

.base-field-card {
  border-radius: 10px;
  padding: 10px;
}

.field-header {
  margin-bottom: 7px;
}

.field-header label {
  font-size: 12px;
}

.field-tag {
  font-size: 10px;
  border-radius: 999px;
}

.field-control input[type='text'],
.field-control input[type='password'],
.field-control input[type='number'],
.field-control select {
  padding: 7px 10px;
  font-size: 12px;
  background: rgba(8, 20, 39, 0.82);
  border-color: var(--sv-border-soft);
  color: var(--sv-text);
}

.path-picker-button {
  height: 32px;
  padding: 0 10px;
  font-size: 11px;
  background: var(--sv-surface-soft);
  border-color: var(--sv-border-soft);
}

.switch-label {
  font-size: 12px;
}

.switch-label input[type='checkbox'] {
  width: 16px;
  height: 16px;
  accent-color: #3f6c8b;
}

.base-note {
  padding: 8px 10px;
  border-radius: 8px;
  font-size: 11px;
  color: rgba(176, 210, 235, 0.78);
  background: rgba(8, 20, 39, 0.72);
}

.base-panel-actions {
  gap: 8px;
}

.overview-grid {
  gap: 8px;
}

.overview-card {
  padding: 9px 10px;
  border-radius: 10px;
}

.overview-title {
  font-size: 10px;
}

.overview-value {
  margin-top: 4px;
  font-size: 20px;
  color: #9ce6ff;
}

.overview-value.small {
  font-size: 18px;
}

.overview-sub {
  margin-top: 3px;
  font-size: 10px;
  color: rgba(171, 204, 233, 0.72);
}

.kb-panel {
  gap: 8px;
  min-height: 0;
  height: 100%;
  overflow: hidden;
  padding: 2px;
}

.kb-header {
  gap: 10px;
  padding-bottom: 8px;
}

.kb-title {
  font-size: 14px;
}

.kb-sub {
  margin-top: 3px;
  font-size: 11px;
  color: rgba(173, 209, 238, 0.74);
}

.kb-actions {
  gap: 6px;
}

.kb-create {
  grid-template-columns: 140px 140px minmax(0, 1fr) auto;
  gap: 8px;
  padding: 10px;
  border-radius: 10px;
}

.kb-field {
  gap: 6px;
}

.kb-field label {
  font-size: 11px;
  color: rgba(167, 211, 241, 0.8);
}

.kb-field input,
.kb-row input {
  padding: 7px 10px;
  font-size: 12px;
  background: rgba(8, 20, 39, 0.82);
  border-color: var(--sv-border-soft);
  color: var(--sv-text);
}

.kb-list {
  gap: 6px;
  padding-top: 8px;
  min-height: 0;
  overflow: auto;
}

.kb-row {
  grid-template-columns: 150px 130px minmax(0, 1fr) 60px 155px;
  gap: 8px;
  padding: 9px 10px;
  border-radius: 10px;
  font-size: 12px;
}

.kb-row.kb-head {
  font-size: 10px;
  padding: 0 2px;
  color: rgba(165, 209, 239, 0.7);
}

.kb-id {
  font-size: 10px;
  color: rgba(158, 197, 230, 0.58);
}

.mini-button {
  height: 28px;
  padding: 0 10px;
  font-size: 11px;
  border-radius: 7px;
}

.mini-button.primary {
  color: #072132;
  border-color: rgba(124, 233, 246, 0.34);
}

.mini-button.danger {
  background: rgba(110, 36, 57, 0.44);
  color: #d6b564;
  border-color: rgba(230, 122, 152, 0.34);
}

.kb-empty {
  padding: 14px;
  font-size: 12px;
  color: rgba(165, 202, 233, 0.62);
}

/* Embedded modules: keep all 4 panels in one screen with internal scroll */
.module-content-embed {
  max-height: calc(100vh - 210px);
}

.module-content-embed :deep(.capability-manage),
.module-content-embed :deep(.agent-create-page),
.module-content-embed :deep(.manage-page),
.module-content-embed :deep(.capability-manage.embedded),
.module-content-embed :deep(.manage-page.embedded) {
  min-height: 0;
  height: 100%;
  max-height: 100%;
  padding: 0;
  overflow: hidden;
  background: transparent;
  color: var(--sv-text);
  display: flex;
  flex-direction: column;
}

.module-content-embed :deep(.capability-manage .manage-header),
.module-content-embed :deep(.manage-page .manage-header),
.module-content-embed :deep(.agent-create-page .create-header) {
  padding: 10px 12px;
}

.module-content-embed :deep(.capability-manage .manage-header),
.module-content-embed :deep(.manage-page .manage-header),
.module-content-embed :deep(.agent-create-page .create-header),
.module-content-embed :deep(.capability-manage .panel),
.module-content-embed :deep(.manage-page .panel-card),
.module-content-embed :deep(.agent-create-page .panel-card),
.module-content-embed :deep(.manage-page .section-card),
.module-content-embed :deep(.manage-page .manager-item),
.module-content-embed :deep(.agent-create-page .agent-item),
.module-content-embed :deep(.manage-page .kb-item),
.module-content-embed :deep(.manage-page .binding-item),
.module-content-embed :deep(.capability-manage .tool-item),
.module-content-embed :deep(.capability-manage .resource-item) {
  background: var(--sv-surface-card);
  border-color: var(--sv-border-soft);
  color: var(--sv-text);
  box-shadow: none;
}

.module-content-embed :deep(.capability-manage .manage-body),
.module-content-embed :deep(.capability-manage .resource-body),
.module-content-embed :deep(.manage-page .manage-body),
.module-content-embed :deep(.agent-create-page .create-body) {
  min-height: 0;
  overflow: hidden;
  gap: 10px;
}

.module-content-embed :deep(.capability-manage .manage-body) {
  flex: 1;
}

.module-content-embed :deep(.capability-manage .resource-body) {
  min-height: 150px;
  max-height: 38%;
}

.module-content-embed :deep(.agent-create-page .create-body) {
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
}

.module-content-embed :deep(.tool-list),
.module-content-embed :deep(.resource-list),
.module-content-embed :deep(.detail-body),
.module-content-embed :deep(.manager-list),
.module-content-embed :deep(.kb-scroll),
.module-content-embed :deep(.kb-items),
.module-content-embed :deep(.category-nav),
.module-content-embed :deep(.binding-items),
.module-content-embed :deep(.agent-list) {
  min-height: 0;
  overflow: auto;
}

.module-content-embed :deep(.capability-manage .panel-title),
.module-content-embed :deep(.manage-page .panel-title),
.module-content-embed :deep(.agent-create-page .panel-card h3),
.module-content-embed :deep(.manage-page .section-title),
.module-content-embed :deep(.agent-create-page .agent-name),
.module-content-embed :deep(.manage-page .kb-name),
.module-content-embed :deep(.manage-page .manager-name) {
  color: var(--sv-text);
  font-size: 0.82rem;
}

.module-content-embed :deep(.capability-manage .outline-button),
.module-content-embed :deep(.capability-manage .ghost-button),
.module-content-embed :deep(.manage-page .outline-button),
.module-content-embed :deep(.manage-page .ghost-button),
.module-content-embed :deep(.manage-page .primary-button),
.module-content-embed :deep(.agent-create-page .outline-button),
.module-content-embed :deep(.agent-create-page .ghost-button),
.module-content-embed :deep(.agent-create-page .primary-button) {
  height: 30px;
  padding: 0 10px;
  font-size: 11px;
  background: var(--sv-surface-soft);
  border-color: var(--sv-border-soft);
  color: var(--sv-text);
}

.module-content-embed :deep(.capability-manage .primary-button),
.module-content-embed :deep(.manage-page .primary-button),
.module-content-embed :deep(.agent-create-page .primary-button) {
  background: var(--sv-accent-grad);
  color: #072132;
  border-color: rgba(124, 233, 246, 0.34);
}

.module-content-embed :deep(input),
.module-content-embed :deep(textarea),
.module-content-embed :deep(select) {
  background: rgba(8, 20, 39, 0.82);
  border-color: var(--sv-border-soft);
  color: var(--sv-text);
  font-size: 12px;
}

.module-content-embed :deep(.capability-manage) {
  --bg-main: #0b1118;
  --bg-panel: #111b28;
  --bg-soft: #182535;
  --line: rgba(126, 149, 181, 0.28);
  --line-strong: rgba(72, 190, 213, 0.48);
  --text-main: #e0ebf7;
  --text-soft: #b7c7d9;
  --text-dim: #8195ad;
  --accent: #38c7d7;
  --accent-2: #58d39a;
  color: var(--text-main);
}

.module-content-embed :deep(.capability-manage .manage-header),
.module-content-embed :deep(.capability-manage .panel),
.module-content-embed :deep(.capability-manage .tool-item),
.module-content-embed :deep(.capability-manage .profile-box),
.module-content-embed :deep(.capability-manage .alert),
.module-content-embed :deep(.capability-manage pre),
.module-content-embed :deep(.capability-manage .input),
.module-content-embed :deep(.capability-manage .btn),
.module-content-embed :deep(.capability-manage .chips span),
.module-content-embed :deep(.capability-manage .type),
.module-content-embed :deep(.capability-manage .dialog-panel) {
  border-color: var(--line);
  border-radius: 8px;
  box-shadow: none;
}

.module-content-embed :deep(.capability-manage .manage-header),
.module-content-embed :deep(.capability-manage .panel),
.module-content-embed :deep(.capability-manage .profile-box),
.module-content-embed :deep(.capability-manage .alert) {
  background: rgba(17, 27, 40, 0.9);
  color: var(--text-main);
}

.module-content-embed :deep(.capability-manage .tool-item) {
  background: rgba(21, 35, 58, 0.84);
  color: var(--text-main);
}

.module-content-embed :deep(.capability-manage .tool-item.active),
.module-content-embed :deep(.capability-manage .btn.active) {
  border-color: rgba(102, 207, 251, 0.82);
  background: rgba(20, 47, 76, 0.92);
}

.module-content-embed :deep(.capability-manage .btn) {
  min-height: 32px;
  padding: 0 11px;
  color: #d7ecff;
  background: rgba(14, 26, 44, 0.9);
  font-size: 12px;
}

.module-content-embed :deep(.capability-manage .btn.small) {
  min-height: 26px;
  padding: 0 8px;
  font-size: 11px;
}

.module-content-embed :deep(.capability-manage input),
.module-content-embed :deep(.capability-manage textarea),
.module-content-embed :deep(.capability-manage select),
.module-content-embed :deep(.capability-manage .input),
.module-content-embed :deep(.capability-manage .field-input) {
  background: rgba(8, 16, 28, 0.88);
  border-color: var(--line);
  color: var(--text-main);
}

.module-content-embed :deep(.capability-manage .primary-button),
.module-content-embed :deep(.capability-manage .primary-btn),
.module-content-embed :deep(.capability-manage .mode-button.active),
.module-content-embed :deep(.capability-manage .chip.active) {
  color: #06202b;
  background: linear-gradient(140deg, rgba(37, 156, 178, 0.96), rgba(65, 196, 143, 0.86));
  border-color: rgba(72, 190, 213, 0.34);
}

@media (max-width: 1280px) {
  .settings-body {
    grid-template-columns: 200px minmax(0, 1fr);
  }

  .base-form {
    grid-template-columns: 1fr;
  }

  .kb-create {
    grid-template-columns: 1fr 1fr;
  }

  .kb-row {
    grid-template-columns: 130px 120px minmax(0, 1fr) 56px 145px;
  }
}

@media (max-width: 980px) {
  .settings-page {
    height: auto;
    min-height: 100vh;
    overflow: auto;
    padding: 12px;
  }

  .settings-body {
    grid-template-columns: 1fr;
    gap: 10px;
    overflow: visible;
  }

  .settings-header {
    flex-direction: column;
    align-items: flex-start;
  }

  .header-actions,
  .module-bridge-card,
  .module-bridge-actions {
    width: 100%;
    flex-direction: column;
    align-items: stretch;
  }

  .base-panel-actions {
    width: 100%;
    justify-content: flex-start;
    flex-wrap: wrap;
  }

  .settings-tabs {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(165px, 1fr));
    overflow: visible;
  }

  .settings-tabs-head {
    grid-column: 1 / -1;
  }

  .base-settings {
    grid-template-columns: 1fr;
  }

  .base-nav {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
  }

  .base-nav-head {
    grid-column: 1 / -1;
  }

  .base-main {
    display: flex;
  }

  .overview-grid {
    grid-template-columns: 1fr;
  }

  .kb-create {
    grid-template-columns: 1fr;
  }

  .kb-row {
    grid-template-columns: 1fr;
  }

  .settings-content,
  .module-shell,
  .module-content,
  .module-content-embed,
  .sub-content {
    overflow: visible;
    max-height: none;
  }

  .module-content-embed :deep(.agent-create-page .create-body),
  .module-content-embed :deep(.capability-manage .manage-body),
  .module-content-embed :deep(.capability-manage .resource-body),
  .module-content-embed :deep(.manage-page .manage-body) {
    overflow: visible;
    max-height: none;
    min-height: 0;
    grid-template-columns: 1fr;
  }
}
.llm-vendor-card {
  border-radius: 0;
  border: 1px solid rgba(var(--command-gold-rgb), 0.3);
  background: rgba(255, 255, 255, 0.42);
  padding: 14px 16px;
  margin-bottom: 12px;
  display: flex;
  flex-direction: column;
  gap: 11px;
  color: var(--command-ink);
}

.llm-vendor-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
}

.llm-vendor-title {
  font-size: 13px;
  font-weight: 700;
  letter-spacing: 0.02em;
  color: var(--command-ink);
}

.llm-vendor-desc {
  margin-top: 3px;
  font-size: 11px;
  line-height: 1.5;
  color: var(--command-ink-soft);
}

.llm-vendor-refresh {
  flex-shrink: 0;
  padding: 5px 12px;
  border-radius: 0;
  border: 1px solid rgba(var(--command-gold-rgb), 0.45);
  background: rgba(255, 255, 255, 0.55);
  color: var(--command-blue-dark);
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
  transition: all 0.15s ease;
}

.llm-vendor-refresh:hover:not(:disabled) {
  border-color: var(--command-blue);
  background: rgba(var(--command-blue-rgb), 0.08);
}

.llm-vendor-refresh:disabled {
  opacity: 0.45;
  cursor: default;
}

.llm-vendor-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.llm-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 12px;
  border-radius: 0;
  border: 1px solid rgba(var(--command-blue-rgb), 0.32);
  background: rgba(255, 255, 255, 0.45);
  color: var(--command-ink);
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.15s ease;
}

.llm-chip:hover {
  border-color: var(--command-blue);
  background: rgba(var(--command-blue-rgb), 0.08);
  color: var(--command-blue-dark);
}

.llm-chip.active {
  border-color: var(--command-blue);
  background: rgba(var(--command-blue-rgb), 0.14);
  color: var(--command-blue-dark);
  box-shadow: inset 0 -2px 0 var(--command-blue);
}

.llm-chip.plan:not(.active) {
  border-color: rgba(var(--command-gold-rgb), 0.55);
  background: rgba(var(--command-gold-rgb), 0.08);
  color: var(--command-gold-dark);
}

.llm-chip-tag {
  padding: 1px 6px;
  border-radius: 0;
  background: rgba(var(--command-gold-rgb), 0.18);
  color: var(--command-gold-dark);
  font-size: 10px;
  font-weight: 700;
}

.llm-chip.active .llm-chip-tag {
  background: rgba(var(--command-blue-rgb), 0.18);
  color: var(--command-blue-dark);
}

.llm-vendor-hint {
  margin: 0;
  font-size: 11px;
  line-height: 1.6;
  color: var(--command-ink-soft);
}

.llm-vendor-hint a {
  margin-left: 6px;
  color: var(--command-blue-dark);
  font-weight: 700;
  text-decoration: underline;
}

.llm-vendor-note {
  margin: 0;
  font-size: 11px;
  color: var(--command-ink-soft);
}

.llm-model-list {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  max-height: 128px;
  overflow-y: auto;
  padding: 1px;
}

.llm-model-chip {
  padding: 3px 9px;
  border-radius: 0;
  border: 1px solid rgba(var(--command-gold-rgb), 0.26);
  background: rgba(255, 255, 255, 0.5);
  color: var(--command-ink);
  font-size: 11px;
  font-family: Consolas, 'Courier New', monospace;
  cursor: pointer;
}

.llm-model-chip:hover {
  border-color: var(--command-blue);
  color: var(--command-blue-dark);
}

.llm-model-chip.active {
  background: rgba(var(--command-blue-rgb), 0.14);
  border-color: var(--command-blue);
  color: var(--command-blue-dark);
  font-weight: 700;
}

</style>

