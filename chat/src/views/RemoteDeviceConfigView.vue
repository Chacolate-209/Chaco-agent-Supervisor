<template>
  <div class="remote-device-config-page">
    <header class="hero-card">
      <div class="hero-copy">
        <div class="hero-kicker">MASTER / HELPERS</div>
        <h1>本机与辅助设备</h1>
        <p>
          管理本机身份、本机外部 CLI，以及通过 Tailscale IP 绑定的远程轻量 Worker。本机伴随面板无需注册为 Worker。
        </p>
      </div>
      <div class="hero-actions">
        <button class="ghost-button" type="button" @click="refreshAll">
          刷新全部
        </button>
        <button class="ghost-button" type="button" @click="openRemoteWorkbench">
          返回工作台
        </button>
        <button class="primary-button" type="button" @click="refreshAll">
          重新读取配置
        </button>
      </div>
    </header>

    <section class="overview-grid">
      <article class="overview-card">
        <span>本机站点</span>
        <strong>{{ localNode.display_name || localNode.register_name || '未命名站点' }}</strong>
        <p>{{ localNode.site_name || '未填写站点名' }}</p>
      </article>
      <article class="overview-card">
        <span>本机系统</span>
        <strong>{{ deviceForm.systemSummary || '未读取' }}</strong>
        <p>{{ deviceMeta.configPath || '未读取到配置文件路径' }}</p>
      </article>
      <article class="overview-card">
        <span>远程辅助 Worker</span>
        <strong>{{ enabledHelperCount }} / {{ helperCount }}</strong>
        <p>仅另一台设备 · Tailscale 绑定</p>
      </article>
      <article class="overview-card overview-card--action">
        <span>本机外部智能体</span>
        <strong>{{ deviceForm.providerSummary || '未发现已启用能力' }}</strong>
        <p>这里直接维护 Codex、Claude、OpenCode、Antigravity、DeepSeek Harness 等本机外部智能体。</p>
      </article>
    </section>

    <section class="config-shell">
      <aside class="config-nav">
        <div class="config-nav__kicker">CONFIG SECTIONS</div>
        <button
          v-for="section in configSectionOptions"
          :key="section.key"
          type="button"
          class="config-nav__item"
          :class="{ active: activeConfigSection === section.key }"
          @click="activeConfigSection = section.key"
        >
          <strong>{{ section.label }}</strong>
          <span>{{ section.hint }}</span>
        </button>
      </aside>

      <div class="config-body">
        <section v-if="activeConfigSection === 'local'" class="panel-card">
          <div class="panel-head">
            <div>
              <div class="panel-kicker">LOCAL NODE</div>
              <h2>本机身份配置</h2>
              <p>只维护这台主机的身份和用途；远程连接由独立 Worker 配置负责。</p>
            </div>
            <button class="primary-button" type="button" :disabled="deviceSaving" @click="handleSaveDeviceConfig">
              {{ deviceSaving ? '保存中...' : '保存本机配置' }}
            </button>
          </div>

          <div class="section-stack">
            <article class="subpanel-card">
              <div class="subpanel-card__head">
                <div>
                  <h3>基础身份</h3>
                  <p>定义本机在局域网中的名称、用途和说明。</p>
                </div>
              </div>
              <div class="field-grid">
                <label class="field-card">
                  <span>设备 ID</span>
                  <input v-model="deviceForm.nodeId" type="text" placeholder="devbox-a" />
                </label>
                <label class="field-card">
                  <span>显示名</span>
                  <input v-model="deviceForm.displayName" type="text" placeholder="Devbox A" />
                </label>
                <label class="field-card">
                  <span>站点名</span>
                  <input v-model="deviceForm.siteName" type="text" placeholder="开发机 A" />
                </label>

                <label class="field-card">
                  <span>用户名</span>
                  <input v-model="deviceForm.username" type="text" placeholder="alice" />
                </label>
                <label class="field-card">
                  <span>负责人</span>
                  <input v-model="deviceForm.owner" type="text" placeholder="张三" />
                </label>
                <label class="field-card">
                  <span>位置</span>
                  <input v-model="deviceForm.location" type="text" placeholder="二楼办公室" />
                </label>
                <label class="field-card">
                  <span>用途</span>
                  <select v-model="deviceForm.purpose">
                    <option value="mixed">mixed</option>
                    <option value="coding">coding</option>
                    <option value="text_life">text_life</option>
                  </select>
                </label>

                <label class="field-card field-card--wide">
                  <span>说明</span>
                  <textarea v-model="deviceForm.description" rows="3" placeholder="描述本机主要职责"></textarea>
                </label>
                <label class="field-card field-card--wide">
                  <span>标签</span>
                  <input v-model="deviceForm.tagsText" type="text" placeholder="mac-mini, documents, coding" />
                </label>
              </div>
            </article>

            <article class="subpanel-card">
              <div class="workspace-metrics">
                <div class="info-strip">
                  <span>本机外部能力摘要</span>
                  <strong>{{ deviceForm.providerSummary || '未发现已启用的本机外部能力' }}</strong>
                </div>
                <div class="info-strip">
                  <span>配置文件</span>
                  <strong>{{ deviceMeta.configPath || '-' }}</strong>
                </div>
              </div>
            </article>
          </div>

          <div class="notice-line">{{ deviceNotice || `配置文件: ${deviceMeta.configPath || '-'}` }}</div>
        </section>

        <section v-else-if="activeConfigSection === 'providers'" class="panel-card panel-card--workspace">
          <div class="panel-head">
            <div>
              <div class="panel-kicker">LOCAL PROVIDERS</div>
              <h2>本机外部智能体</h2>
              <p>自动探测各 CLI 的目录与命令；启用状态表示集成可运行，是否交给主管使用由下方调度名单单独决定。</p>
            </div>
            <button class="primary-button" type="button" :disabled="deviceSaving" @click="handleSaveDeviceConfig">
              {{ deviceSaving ? '保存中...' : '保存本机与 Provider 配置' }}
            </button>
          </div>

          <div class="workspace-metrics">
            <div class="info-strip">
              <span>启用数量</span>
              <strong>{{ enabledProviderCount }} / {{ providerEntries.length }}</strong>
            </div>
            <div class="info-strip">
              <span>本机已发现目录</span>
              <strong>{{ detectedProviderCount }} 个</strong>
            </div>
            <div class="info-strip">
              <span>命令已确认</span>
              <strong>{{ availableProviderCount }} 个</strong>
            </div>
          </div>

          <article class="subpanel-card scheduler-policy-card">
            <div class="subpanel-card__head">
              <div>
                <h3>系统调度</h3>
                <p>启用即参与调度；在 CLI 页启用/停用某个 CLI，调度名单会自动同步。</p>
              </div>
              <span class="badge active">{{ schedulableProviderCount }} 个</span>
            </div>
            <p class="muted-hint">当前调度：{{ schedulerPolicy.schedulableProviders.join('、') || '无（请在 CLI 页启用）' }}</p>
            <label class="role-author-setting">
              <span>角色档案起草 CLI</span>
              <select v-model="schedulerPolicy.roleAuthorProvider">
                <option v-for="provider in providerEntries" :key="provider.key" :value="provider.key">
                  {{ provider.label }}{{ provider.enabled ? '' : '（已停用）' }}
                </option>
              </select>
            </label>
          </article>

          <div v-if="!providerEntries.length" class="empty-state">
            当前没有可编辑的本机外部智能体配置。
          </div>

          <div v-else class="split-workspace">
            <aside class="selection-column selection-column--narrow">
              <div class="selection-column__head">
                <h3>Provider 列表</h3>
                <p>选择一个本机外部智能体后，在右侧集中编辑。</p>
              </div>

              <div class="selection-list selection-list--compact">
                <button
                  v-for="provider in providerEntries"
                  :key="provider.key"
                  type="button"
                  class="selection-item"
                  :class="{ active: selectedProviderKey === provider.key }"
                  @click="selectedProviderKey = provider.key"
                >
                  <div class="selection-item__title-row">
                    <strong>{{ provider.label }}</strong>
                    <span class="badge" :class="{ active: provider.enabled }">
                      {{ provider.enabled ? '已启用' : '未启用' }}
                    </span>
                  </div>
                  <p>
                    {{ provider.detected ? '已发现本机目录' : '未发现本机目录' }}
                    ·
                    {{ provider.available || provider.binaryAvailable ? '命令可执行' : '命令待确认' }}
                  </p>
                  <div class="selection-item__meta">{{ provider.homeDir || provider.workdir || 'PROJECT' }}</div>
                </button>
              </div>
            </aside>

            <div class="detail-column">
              <div v-if="selectedProvider" class="detail-panel">
                <div class="detail-panel__head">
                  <div>
                    <div class="panel-kicker">SELECTED PROVIDER</div>
                    <h3>{{ selectedProvider.label }}</h3>
                    <p>发现本机目录后会自动登记。这里控制 CLI 集成本身是否启用；主管调度范围在上方单独选择。</p>
                  </div>
                  <span class="badge" :class="{ active: selectedProvider.detected }">
                    {{ selectedProvider.detected ? '已发现目录' : '未发现目录' }}
                  </span>
                </div>

                <div class="install-banner" :class="{ found: selectedProvider.detected }">
                  <div>
                    <strong>{{ selectedProvider.detected ? '本机已登记该 CLI' : '本机尚未发现该 CLI 目录' }}</strong>
                    <p v-if="selectedProvider.homeDir">主目录：{{ selectedProvider.homeDir }}</p>
                    <p v-else>会扫描 ~/.{{ selectedProvider.key }}、Windows 用户目录以及 PATH 中的命令。</p>
                    <p v-if="selectedProvider.sessionsDir">会话目录：{{ selectedProvider.sessionsDir }}</p>
                    <p v-if="selectedProvider.binaryPath">命令：{{ selectedProvider.binaryPath }}</p>
                  </div>
                  <button
                    class="primary-button"
                    type="button"
                    :class="{ 'ghost-button': selectedProvider.enabled }"
                    @click="toggleProviderCallable(selectedProvider)"
                  >
                    {{ selectedProvider.enabled ? '停用 CLI 集成' : '启用 CLI 集成' }}
                  </button>
                </div>

                <div class="field-grid field-grid--two">
                  <label class="field-card field-card--toggle">
                    <span>启用 CLI 集成</span>
                    <input v-model="selectedProvider.enabled" type="checkbox" />
                  </label>
                  <label class="field-card">
                    <span>超时(秒)</span>
                    <input v-model.number="selectedProvider.timeoutSec" type="number" min="1" />
                  </label>
                  <label class="field-card">
                    <span>工作目录</span>
                    <input v-model="selectedProvider.workdir" type="text" placeholder="PROJECT" />
                  </label>
                  <label class="field-card">
                    <span>输出模式</span>
                    <input v-model="selectedProvider.output" type="text" placeholder="stdout_last_message / json" />
                  </label>
                  <label class="field-card field-card--wide">
                    <span>命令模板</span>
                    <input v-model="selectedProvider.commandTemplate" type="text" placeholder="codex exec --full-auto {PROMPT}" />
                  </label>
                  <label class="field-card field-card--wide">
                    <span>继承环境变量</span>
                    <input v-model="selectedProvider.envFromText" type="text" placeholder="OPENAI_API_KEY" />
                  </label>
                  <label class="field-card field-card--wide">
                    <span>必需环境变量</span>
                    <input v-model="selectedProvider.requiredEnvText" type="text" placeholder="OPENAI_API_KEY" />
                  </label>
                </div>

                <div class="detail-panel work-profile-panel">
                  <div class="detail-panel__head">
                    <div>
                      <div class="panel-kicker">WORK PROFILE</div>
                      <h3>工作画像（配置时定责，调用时选型）</h3>
                      <p>
                        在这里写「这个 AI 主要负责什么」；auto 委托会按画像匹配任务，而不是代码写死偏好。
                        命令模板只管怎么跑，画像只管适合跑什么。confirmed 后进入 selection-brief。
                      </p>
                    </div>
                    <span class="badge" :class="{ active: providerWorkProfile?.draft_status === 'confirmed' }">
                      {{ providerWorkProfile?.draft_status || 'no profile' }}
                    </span>
                  </div>
                  <div v-if="providerWorkProfileError" class="notice-line">{{ providerWorkProfileError }}</div>
                  <div v-else-if="providerWorkProfileNotice" class="notice-line">{{ providerWorkProfileNotice }}</div>
                  <div v-if="providerWorkProfileLoading" class="empty-state">加载工作画像…</div>
                  <div v-else-if="providerWorkProfile" class="field-grid field-grid--two">
                    <label class="field-card field-card--wide">
                      <span>主要负责（Suitable For）</span>
                      <textarea
                        v-model="providerWorkProfile.suitable_for"
                        rows="3"
                        placeholder="例：本机修 bug、实现补丁、仓库内调试（用自然语言写清楚，auto 选型会读这段）"
                      ></textarea>
                    </label>
                    <label class="field-card field-card--wide">
                      <span>不负责（Not Suitable For）</span>
                      <textarea
                        v-model="providerWorkProfile.not_suitable_for"
                        rows="2"
                        placeholder="例：纯闲聊；只需口头 review 不改代码"
                      ></textarea>
                    </label>
                    <label class="field-card">
                      <span>同类偏好序（越小越优先，仅接近时作 tie-break）</span>
                      <input v-model.number="providerWorkProfile.preference_rank" type="number" min="0" />
                    </label>
                    <label class="field-card">
                      <span>确认状态</span>
                      <select v-model="providerWorkProfile.draft_status">
                        <option value="draft">draft（不进 auto 选型）</option>
                        <option value="confirmed">confirmed（参与 auto 选型）</option>
                        <option value="rejected">rejected</option>
                      </select>
                    </label>
                    <label class="field-card field-card--wide">
                      <span>Tags（逗号分隔）</span>
                      <input v-model="providerWorkProfileTagsText" type="text" placeholder="coding, review, implement" />
                    </label>

                    <div class="field-card field-card--wide work-profile-skills">
                      <div class="work-profile-skills__head">
                        <span>绑定 Skills / 子能力</span>
                        <button
                          class="ghost-button"
                          type="button"
                          :disabled="providerWorkProfileSaving || providerWorkProfileSyncing"
                          @click="syncProviderWorkProfileSkills"
                        >
                          {{ providerWorkProfileSyncing ? '同步中…' : '从本机扫描刷新 Skills' }}
                        </button>
                      </div>
                      <p class="work-profile-skills__hint">
                        列表来自该 CLI 已挂 skills 扫描；说明进入 brief 后可参与匹配。可改描述或关掉不参与选型的项。
                      </p>
                      <div v-if="!(providerWorkProfile.capabilities || []).length" class="empty-state">
                        暂无绑定 skills。可点「从本机扫描刷新」，或在 CLI 侧安装 skill 后再同步。
                      </div>
                      <div
                        v-for="(cap, idx) in providerWorkProfile.capabilities || []"
                        :key="`${cap.id || idx}`"
                        class="work-profile-skill-row"
                      >
                        <label class="work-profile-skill-row__enable">
                          <input v-model="cap.enabled" type="checkbox" />
                          <strong>{{ cap.name || cap.id || `skill-${idx + 1}` }}</strong>
                          <em v-if="cap.source">{{ cap.source }}</em>
                        </label>
                        <input
                          v-model.trim="cap.description"
                          type="text"
                          placeholder="子能力说明（给选型 brief 读；空描述不会进入 brief）"
                        />
                      </div>
                    </div>

                    <div class="field-card field-card--wide field-card--actions">
                      <button class="ghost-button" type="button" :disabled="providerWorkProfileSaving" @click="reloadProviderWorkProfile">
                        重新加载
                      </button>
                      <button class="primary-button" type="button" :disabled="providerWorkProfileSaving" @click="saveProviderWorkProfile">
                        {{ providerWorkProfileSaving ? '保存中…' : '保存工作画像' }}
                      </button>
                    </div>
                  </div>
                  <div v-else class="empty-state">
                    尚未生成该 provider 的工作画像。点「从本机扫描刷新 Skills」或去能力中心「同步画像草稿」。
                    <div class="field-card--actions" style="margin-top: 10px">
                      <button
                        class="primary-button"
                        type="button"
                        :disabled="providerWorkProfileSyncing"
                        @click="syncProviderWorkProfileSkills"
                      >
                        {{ providerWorkProfileSyncing ? '同步中…' : '同步本机 CLI 画像草稿' }}
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>

          <div class="notice-line">{{ deviceNotice || `配置文件: ${deviceMeta.configPath || '-'}` }}</div>
        </section>

        <section v-else-if="activeConfigSection === 'helpers'" class="panel-card panel-card--workspace">
          <HelperDevicesPanel ref="helperDevicesPanelRef" />
        </section>


        <section v-else-if="activeConfigSection === 'expression'" class="panel-card panel-card--workspace">
          <div class="panel-head">
            <div>
              <div class="panel-kicker">CHAT EXPRESSION</div>
              <h2>聊天表述人设配置</h2>
              <p>改成二级页签，只显示当前正在编辑的表达区块，避免情绪和 JSON 同时堆在一页。</p>
            </div>
            <div class="panel-actions">
              <button class="ghost-button" type="button" :disabled="expressionLoading" @click="loadChatExpressionConfig">
                重新加载
              </button>
              <button class="ghost-button" type="button" @click="resetChatExpressionConfig">
                恢复默认结构
              </button>
              <button class="primary-button" type="button" :disabled="expressionSaving" @click="handleSaveChatExpressionConfig">
                {{ expressionSaving ? '保存中...' : '保存聊天表述配置' }}
              </button>
            </div>
          </div>

          <div class="expression-summary-grid">
            <article class="overview-card expression-summary-card">
              <span>配置文件</span>
              <strong>{{ expressionMeta.configPath || '未生成配置文件' }}</strong>
              <p>{{ expressionMeta.configExists ? '已存在自定义配置' : '当前使用内置默认配置' }}</p>
            </article>
            <article class="overview-card expression-summary-card">
              <span>作用范围</span>
              <strong>仅聊天表述</strong>
              <p>直接聊天、主动聊天、情绪表达会使用这里；任务规划和贴纸逻辑不改。</p>
            </article>
          </div>

          <div class="tab-strip">
            <button
              v-for="tab in expressionTabOptions"
              :key="tab.key"
              type="button"
              class="tab-button"
              :class="{ active: activeExpressionTab === tab.key }"
              @click="activeExpressionTab = tab.key"
            >
              {{ tab.label }}
            </button>
          </div>

          <template v-if="chatExpressionEditor">
            <div v-if="activeExpressionTab === 'persona'" class="expression-stack">
              <article class="expression-card expression-card--wide">
                <div class="expression-card__head">
                  <h3>主体人设</h3>
                  <p>控制整体说话风格和基础设定。</p>
                </div>
                <label class="expression-field">
                  <span>核心人设</span>
                  <textarea v-model="chatExpressionEditor.base_persona.core" rows="10"></textarea>
                </label>
              </article>
            </div>

            <div v-else-if="activeExpressionTab === 'modes'" class="expression-stack">
              <article class="expression-card expression-card--wide">
                <div class="expression-card__head">
                  <h3>聊天模式</h3>
                  <p>区分普通聊天和主动发起聊天时的语气规则。</p>
                </div>
                <div class="expression-two-col">
                  <label class="expression-field">
                    <span>日常对话</span>
                    <textarea v-model="chatExpressionEditor.chat_modes.basic" rows="10"></textarea>
                  </label>
                  <label class="expression-field">
                    <span>主动对话</span>
                    <textarea v-model="chatExpressionEditor.chat_modes.proactive" rows="10"></textarea>
                  </label>
                </div>
              </article>
            </div>

            <div v-else-if="activeExpressionTab === 'moods'" class="expression-stack">
              <article
                v-for="moodKey in moodSectionOrder"
                :key="moodKey"
                class="expression-card expression-card--wide"
              >
                <div class="expression-card__head expression-card__head--inline">
                  <div>
                    <h3>{{ moodSectionLabelMap[moodKey] || moodKey }}</h3>
                    <p>编辑该情绪段的状态说明、话术和示例句。</p>
                  </div>
                  <div class="range-inline">
                    <label class="expression-inline-field">
                      <span>区间起点</span>
                      <input v-model.number="chatExpressionEditor.mood_states[moodKey].range[0]" type="number" min="0" max="100" />
                    </label>
                    <label class="expression-inline-field">
                      <span>区间终点</span>
                      <input v-model.number="chatExpressionEditor.mood_states[moodKey].range[1]" type="number" min="0" max="100" />
                    </label>
                    <button class="ghost-button" type="button" @click="addMoodState(chatExpressionEditor.mood_states[moodKey])">
                      新增状态
                    </button>
                  </div>
                </div>

                <div class="mood-state-list">
                  <section
                    v-for="(state, stateIndex) in chatExpressionEditor.mood_states[moodKey].states"
                    :key="`${moodKey}-${stateIndex}`"
                    class="mood-state-card"
                  >
                    <div class="mood-state-card__toolbar">
                      <strong>状态 {{ stateIndex + 1 }}</strong>
                      <button
                        class="text-danger-button"
                        type="button"
                        :disabled="chatExpressionEditor.mood_states[moodKey].states.length <= 1"
                        @click="removeMoodState(chatExpressionEditor.mood_states[moodKey], stateIndex)"
                      >
                        删除状态
                      </button>
                    </div>
                    <div class="expression-two-col">
                      <label class="expression-field">
                        <span>状态名称</span>
                        <input v-model="state.name" type="text" />
                      </label>
                      <label class="expression-field">
                        <span>状态语气说明</span>
                        <textarea v-model="state.prompt" rows="4"></textarea>
                      </label>
                    </div>
                    <div class="example-editor">
                      <div class="example-editor__head">
                        <span>示例句</span>
                        <button class="ghost-button" type="button" @click="addExample(state.examples)">
                          新增示例
                        </button>
                      </div>
                      <div class="example-editor__list">
                        <div
                          v-for="(example, exampleIndex) in state.examples"
                          :key="`${moodKey}-${stateIndex}-example-${exampleIndex}`"
                          class="example-line"
                        >
                          <input v-model="state.examples[exampleIndex]" type="text" />
                          <button
                            class="text-danger-button"
                            type="button"
                            :disabled="state.examples.length <= 1"
                            @click="removeExample(state.examples, exampleIndex)"
                          >
                            删除
                          </button>
                        </div>
                      </div>
                    </div>
                  </section>
                </div>
              </article>
            </div>

            <div v-else class="expression-stack">
              <div class="json-editor-actions">
                <strong>原始 JSON</strong>
                <div class="panel-actions">
                  <button class="ghost-button" type="button" @click="handleApplyJsonToExpressionEditor">
                    从 JSON 同步表单
                  </button>
                </div>
              </div>

              <label class="json-editor-block">
                <textarea
                  v-model="chatExpressionJsonText"
                  rows="22"
                  spellcheck="false"
                  placeholder="{&quot;base_persona&quot;:{...},&quot;chat_modes&quot;:{...},&quot;mood_states&quot;:{...}}"
                ></textarea>
              </label>
            </div>
          </template>

          <div class="notice-line">
            {{ expressionNotice || '建议保留现有结构字段，只修改 base_persona、chat_modes、mood_states 中的聊天表述内容。' }}
          </div>
        </section>
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed, defineAsyncComponent, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { getChatExpressionConfig, saveChatExpressionConfig } from '@/api/user'
import {
  getRemoteDeviceConfig,
  getRemoteDeviceWorkbench,
  saveRemoteDeviceConfig
} from '@/api/remoteDevices'
import { listChildren } from '@/api/children'

const HelperDevicesPanel = defineAsyncComponent(() => import('@/components/HelperDevicesPanel.vue'))

const router = useRouter()

const providerLabels = {
  codex: 'Codex',
  claude: 'Claude',
  opencode: 'OpenCode',
  antigravity: 'Antigravity',
  deepseek_harness: 'DeepSeek Harness',
  qwen: 'Qwen Code',
  hermes: 'Hermes'
}

const deviceSaving = ref(false)
const helperDevicesPanelRef = ref(null)
const helperChildren = ref([])
const expressionLoading = ref(false)
const expressionSaving = ref(false)
const deviceNotice = ref('')
const expressionNotice = ref('')
const activeConfigSection = ref('local')
const activeExpressionTab = ref('persona')
const selectedProviderKey = ref('')
const deviceMeta = reactive({
  configPath: ''
})
const expressionMeta = reactive({
  configPath: '',
  configExists: false
})

const localNode = reactive({})
const deviceForm = reactive({
  nodeId: '',
  displayName: '',
  siteName: '',
  username: '',
  description: '',
  location: '',
  owner: '',
  purpose: 'mixed',
  tagsText: '',
  systemSummary: '',
  providerSummary: ''
})
const providerEntries = ref([])
const providerInstalls = ref({})
const schedulerPolicy = reactive({ schedulableProviders: ['codex'], roleAuthorProvider: 'codex' })
const chatExpressionJsonText = ref('')
const chatExpressionDefaultConfig = ref(null)
const chatExpressionEditor = ref(null)
const syncExpressionJsonPaused = ref(false)
const moodSectionOrder = ['depressed', 'calm', 'happy', 'excited']
const moodSectionLabelMap = {
  depressed: '低落阶段',
  calm: '平稳阶段',
  happy: '愉快阶段',
  excited: '高兴阶段'
}
const configSectionOptions = [
  { key: 'local', label: '本机设备', hint: '身份 / 用途' },
  { key: 'providers', label: '本机外部智能体', hint: 'CLI / 工作目录 / 命令模板' },
  { key: 'helpers', label: '辅助设备', hint: 'Worker / Tailscale IP' },
  { key: 'expression', label: '聊天表述', hint: '人设 / 情绪 / JSON' }
]
const expressionTabOptions = [
  { key: 'persona', label: '主体人设' },
  { key: 'modes', label: '聊天模式' },
  { key: 'moods', label: '情绪状态' },
  { key: 'json', label: '原始 JSON' }
]

const normalizeTagsText = (value) =>
  String(value || '')
    .split(/[\n,，；;]+/)
    .map((item) => item.trim())
    .filter(Boolean)

const helperCount = computed(() => helperChildren.value.length)
const enabledHelperCount = computed(
  () => helperChildren.value.filter((item) => item?.enabled !== false).length
)

const normalizeCommaList = (value) =>
  String(value || '')
    .split(/[\n,，；;]+/)
    .map((item) => item.trim())
    .filter(Boolean)

const enabledProviderCount = computed(() => providerEntries.value.filter((item) => item?.enabled !== false).length)
const schedulableProviderCount = computed(() => schedulerPolicy.schedulableProviders.length)

const availableProviderCount = computed(() => providerEntries.value.filter((item) => !!item?.available || !!item?.binaryAvailable).length)

const detectedProviderCount = computed(() => providerEntries.value.filter((item) => !!item?.detected).length)

const toggleProviderCallable = async (provider) => {
  if (!provider) return
  provider.enabled = !provider.enabled
  await handleSaveDeviceConfig()
}

const isProviderSchedulable = (providerKey) =>
  schedulerPolicy.schedulableProviders.includes(String(providerKey || '').trim())

const toggleProviderScheduling = (provider) => {
  const key = String(provider?.key || '').trim()
  if (!key) return
  const current = [...schedulerPolicy.schedulableProviders]
  const index = current.indexOf(key)
  if (provider?.enabled === false && index < 0) return
  if (index >= 0) {
    if (current.length <= 1) {
      deviceNotice.value = '参与系统调度的 CLI 至少保留 1 个'
      return
    }
    current.splice(index, 1)
  } else {
    if (current.length >= 4) {
      deviceNotice.value = '参与系统调度的 CLI 最多选择 4 个'
      return
    }
    current.push(key)
  }
  schedulerPolicy.schedulableProviders = current
}

const selectedProvider = computed(
  () => providerEntries.value.find((item) => item?.key === selectedProviderKey.value) || providerEntries.value[0] || null
)

const providerWorkProfile = ref(null)
const providerWorkProfileTagsText = ref('')
const providerWorkProfileLoading = ref(false)
const providerWorkProfileSaving = ref(false)
const providerWorkProfileSyncing = ref(false)
const providerWorkProfileError = ref('')
const providerWorkProfileNotice = ref('')

const providerWorkProfileId = (providerKey) => {
  const key = String(providerKey || '').trim().toLowerCase()
  return key ? `cli.${key}.local` : ''
}

const mapEntryToWorkProfileDraft = (entry, fallbackId = '') => ({
  id: String(entry?.id || fallbackId || ''),
  suitable_for: String(entry?.suitable_for || ''),
  not_suitable_for: String(entry?.not_suitable_for || ''),
  preference_rank: Number(entry?.preference_rank || 100),
  draft_status: String(entry?.draft_status || 'draft'),
  tags: Array.isArray(entry?.tags) ? [...entry.tags] : [],
  capabilities: Array.isArray(entry?.capabilities)
    ? entry.capabilities.map((cap) => ({
        id: String(cap?.id || ''),
        name: String(cap?.name || cap?.id || ''),
        description: String(cap?.description || ''),
        enabled: cap?.enabled !== false,
        source: String(cap?.source || ''),
        source_ref: String(cap?.source_ref || '')
      }))
    : []
})

const loadProviderWorkProfile = async (providerKey) => {
  const entryId = providerWorkProfileId(providerKey)
  providerWorkProfileError.value = ''
  providerWorkProfileNotice.value = ''
  providerWorkProfile.value = null
  providerWorkProfileTagsText.value = ''
  if (!entryId) return
  providerWorkProfileLoading.value = true
  try {
    const response = await fetch(`/api/capability-registry/entries/${encodeURIComponent(entryId)}`)
    const data = await response.json().catch(() => ({}))
    if (!response.ok || !data?.entry) {
      providerWorkProfile.value = null
      return
    }
    providerWorkProfile.value = mapEntryToWorkProfileDraft(data.entry, entryId)
    providerWorkProfileTagsText.value = (providerWorkProfile.value.tags || []).join(', ')
  } catch (error) {
    providerWorkProfileError.value = error instanceof Error ? error.message : 'load work profile failed'
  } finally {
    providerWorkProfileLoading.value = false
  }
}

const reloadProviderWorkProfile = async () => {
  await loadProviderWorkProfile(selectedProvider.value?.key || selectedProviderKey.value)
}

const syncProviderWorkProfileSkills = async () => {
  providerWorkProfileSyncing.value = true
  providerWorkProfileError.value = ''
  providerWorkProfileNotice.value = ''
  try {
    const response = await fetch('/api/capability-registry/sync', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ include_cli: true, include_mcp: false, include_skills: false })
    })
    const data = await response.json().catch(() => ({}))
    if (!response.ok) throw new Error(String(data?.error || 'sync failed'))
    await loadProviderWorkProfile(selectedProvider.value?.key || selectedProviderKey.value)
    const count = Array.isArray(providerWorkProfile.value?.capabilities)
      ? providerWorkProfile.value.capabilities.length
      : 0
    providerWorkProfileNotice.value = `已同步本机 CLI 画像草稿；当前 provider 绑定 ${count} 项 skills/子能力。请补全「主要负责」并 confirmed。`
  } catch (error) {
    providerWorkProfileError.value = error instanceof Error ? error.message : 'sync work profile failed'
  } finally {
    providerWorkProfileSyncing.value = false
  }
}

const saveProviderWorkProfile = async () => {
  const draft = providerWorkProfile.value
  if (!draft?.id) {
    providerWorkProfileError.value = 'no work profile entry'
    return
  }
  providerWorkProfileSaving.value = true
  providerWorkProfileError.value = ''
  providerWorkProfileNotice.value = ''
  try {
    const tags = String(providerWorkProfileTagsText.value || '')
      .split(/[,，]/)
      .map((item) => item.trim())
      .filter(Boolean)
    const response = await fetch(`/api/capability-registry/entries/${encodeURIComponent(draft.id)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        suitable_for: String(draft.suitable_for || ''),
        not_suitable_for: String(draft.not_suitable_for || ''),
        preference_rank: Number(draft.preference_rank || 100),
        draft_status: String(draft.draft_status || 'draft'),
        tags,
        capabilities: Array.isArray(draft.capabilities) ? draft.capabilities : []
      })
    })
    const data = await response.json().catch(() => ({}))
    if (!response.ok || !data?.entry) throw new Error(String(data?.error || 'save failed'))
    providerWorkProfile.value = mapEntryToWorkProfileDraft(data.entry, draft.id)
    providerWorkProfileTagsText.value = (providerWorkProfile.value.tags || []).join(', ')
    providerWorkProfileNotice.value =
      providerWorkProfile.value.draft_status === 'confirmed'
        ? '工作画像已 confirmed：auto 委托将按此处「主要负责 / skills」匹配本 provider。'
        : '工作画像已保存（仍为 draft 时不会进入 auto 选型）。'
  } catch (error) {
    providerWorkProfileError.value = error instanceof Error ? error.message : 'save work profile failed'
  } finally {
    providerWorkProfileSaving.value = false
  }
}

watch(
  () => selectedProvider.value?.key || selectedProviderKey.value || '',
  (key) => {
    loadProviderWorkProfile(key)
  },
  { immediate: true }
)

const applyDeviceConfig = (payload) => {
  const device = payload?.device || {}
  const providers = payload?.providers || {}
  const policy = payload?.policy || {}
  const deviceInfo = payload?.local_device || {}
  deviceForm.nodeId = String(device.deviceId || deviceInfo.device_id || '')
  deviceForm.displayName = String(device.displayName || deviceInfo.display_name || '')
  deviceForm.siteName = String(device.siteName || deviceInfo.site_name || '')
  deviceForm.username = String(device.username || deviceInfo.username || '')
  deviceForm.description = String(device.description || deviceInfo.description || '')
  deviceForm.location = String(device.location || deviceInfo.location || '')
  deviceForm.owner = String(device.owner || deviceInfo.owner || '')
  deviceForm.purpose = String(device.purpose || deviceInfo.purpose || 'mixed')
  deviceForm.tagsText = Array.isArray(device.tags)
    ? device.tags.join(', ')
    : Array.isArray(deviceInfo.tags)
      ? deviceInfo.tags.join(', ')
      : ''
  deviceForm.systemSummary = String(deviceInfo.system_summary || '')
  deviceForm.providerSummary = String(deviceInfo.provider_summary || '')
  deviceMeta.configPath = String(payload?.config_path || '')
  Object.assign(localNode, deviceInfo)

  const enabledProviders = Object.entries(providers)
    .filter(([, value]) => value && typeof value === 'object' && value.enabled !== false)
    .map(([key]) => key)
  schedulerPolicy.schedulableProviders = enabledProviders
  schedulerPolicy.roleAuthorProvider = String(policy.roleAuthorProvider || 'codex')

  providerInstalls.value = payload?.provider_installs && typeof payload.provider_installs === 'object'
    ? payload.provider_installs
    : {}
  providerEntries.value = Object.entries(providers)
    .filter(([key, value]) => key in providerLabels && value && typeof value === 'object')
    .map(([key, value]) => {
      const profile = Array.isArray(deviceInfo.provider_profiles)
        ? deviceInfo.provider_profiles.find((item) => item?.name === key)
        : null
      const install = providerInstalls.value[key] || {}
      return {
        key,
        label: providerLabels[key] || key,
        enabled: value.enabled !== false,
        timeoutSec: Number(value.timeoutSec || 300),
        workdir: String(value.workdir || 'PROJECT'),
        commandTemplate: String(value.commandTemplate || ''),
        output: String(value.output || ''),
        envFromText: Array.isArray(value.envFrom) ? value.envFrom.join(', ') : '',
        requiredEnvText: Array.isArray(value.requiredEnv) ? value.requiredEnv.join(', ') : '',
        available: !!profile?.available || !!install.binary_available,
        detected: !!install.detected,
        homeDir: String(install.home_dir || ''),
        sessionsDir: String(install.sessions_dir || ''),
        binaryAvailable: !!install.binary_available,
        binaryPath: String(install.binary_path || '')
      }
    })
}

const applyWorkbench = (payload) => {
  deviceMeta.configPath = String(payload?.config_path || deviceMeta.configPath || '')
  Object.assign(localNode, payload?.local_device || {})
}

const buildDeviceConfigPayload = () => ({
  device: {
    deviceId: String(deviceForm.nodeId || '').trim(),
    displayName: String(deviceForm.displayName || '').trim(),
    siteName: String(deviceForm.siteName || '').trim(),
    username: String(deviceForm.username || '').trim(),
    description: String(deviceForm.description || '').trim(),
    location: String(deviceForm.location || '').trim(),
    owner: String(deviceForm.owner || '').trim(),
    purpose: String(deviceForm.purpose || 'mixed').trim() || 'mixed',
    tags: normalizeTagsText(deviceForm.tagsText)
  },
  policy: {
    schedulableProviders: providerEntries.value.filter((item) => item.enabled).map((item) => item.key),
    roleAuthorProvider: schedulerPolicy.roleAuthorProvider
  },
  providers: providerEntries.value.reduce((acc, item) => {
    acc[item.key] = {
      enabled: !!item.enabled,
      timeoutSec: Number(item.timeoutSec || 300),
      workdir: String(item.workdir || 'PROJECT').trim() || 'PROJECT',
      commandTemplate: String(item.commandTemplate || '').trim(),
      output: String(item.output || '').trim(),
      envFrom: normalizeCommaList(item.envFromText),
      requiredEnv: normalizeCommaList(item.requiredEnvText)
    }
    return acc
  }, {})
})

const loadDeviceConfig = async () => {
  try {
    const data = await getRemoteDeviceConfig()
    applyDeviceConfig(data)
    deviceNotice.value = '本机配置已加载'
  } catch (error) {
    console.error('load remote device config failed', error)
    deviceNotice.value = '加载本机配置失败'
  }
}

const loadWorkbench = async () => {
  try {
    const data = await getRemoteDeviceWorkbench()
    applyWorkbench(data)
  } catch (error) {
    console.error('load remote device workbench failed', error)
  }
}

const loadHelpers = async () => {
  try {
    const data = await listChildren()
    helperChildren.value = Array.isArray(data?.children) ? data.children : []
    helperDevicesPanelRef.value?.refresh?.()
  } catch (error) {
    helperChildren.value = []
  }
}

const refreshAll = async () => {
  await Promise.all([
    loadDeviceConfig(),
    loadWorkbench(),
    loadChatExpressionConfig(),
    loadHelpers()
  ])
}

const formatJsonText = (value) => JSON.stringify(value, null, 2)

const deepClone = (value) => JSON.parse(JSON.stringify(value || {}))

const normalizeExpressionExamples = (value) => {
  if (!Array.isArray(value) || !value.length) {
    return ['']
  }
  const normalized = value.map((item) => String(item || ''))
  return normalized.length ? normalized : ['']
}

const buildExpressionEditorState = (config) => {
  const payload = deepClone(config || {})
  const moodStates = payload.mood_states && typeof payload.mood_states === 'object' ? payload.mood_states : {}

  for (const moodKey of moodSectionOrder) {
    if (!moodStates[moodKey]) {
      moodStates[moodKey] = { range: [0, 100], states: [{ name: '', prompt: '', examples: [''] }] }
    }
    const current = moodStates[moodKey]
    current.range = Array.isArray(current.range) && current.range.length === 2
      ? [Number(current.range[0] || 0), Number(current.range[1] || 0)]
      : [0, 100]
    current.states = Array.isArray(current.states) && current.states.length
      ? current.states.map((state) => ({
          name: String(state?.name || ''),
          prompt: String(state?.prompt || ''),
          examples: normalizeExpressionExamples(state?.examples)
        }))
      : [{ name: '', prompt: '', examples: [''] }]
  }

  return {
    version: Number(payload.version || 1),
    base_persona: {
      core: String(payload.base_persona?.core || '')
    },
    chat_modes: {
      basic: String(payload.chat_modes?.basic || ''),
      proactive: String(payload.chat_modes?.proactive || '')
    },
    mood_states: moodStates
  }
}

const updateExpressionJsonFromEditor = () => {
  if (syncExpressionJsonPaused.value || !chatExpressionEditor.value) return
  chatExpressionJsonText.value = formatJsonText(chatExpressionEditor.value)
}

const replaceExpressionEditor = (config) => {
  syncExpressionJsonPaused.value = true
  chatExpressionEditor.value = buildExpressionEditorState(config)
  chatExpressionJsonText.value = formatJsonText(chatExpressionEditor.value)
  syncExpressionJsonPaused.value = false
}

const addExample = (target) => {
  if (!Array.isArray(target)) return
  target.push('')
}

const removeExample = (target, index) => {
  if (!Array.isArray(target) || target.length <= 1) return
  target.splice(index, 1)
}

const addMoodState = (category) => {
  if (!category || !Array.isArray(category.states)) return
  category.states.push({
    name: '',
    prompt: '',
    examples: ['']
  })
}

const removeMoodState = (category, index) => {
  if (!category || !Array.isArray(category.states) || category.states.length <= 1) return
  category.states.splice(index, 1)
}

const handleApplyJsonToExpressionEditor = () => {
  let parsed
  try {
    parsed = JSON.parse(String(chatExpressionJsonText.value || '{}'))
  } catch (error) {
    expressionNotice.value = `JSON 解析失败：${error.message}`
    return
  }
  replaceExpressionEditor(parsed)
  expressionNotice.value = '已从 JSON 同步到表单'
}

const loadChatExpressionConfig = async () => {
  expressionLoading.value = true
  try {
    const data = await getChatExpressionConfig()
    chatExpressionDefaultConfig.value = data?.default_config || null
    replaceExpressionEditor(data?.config || {})
    expressionMeta.configPath = String(data?.config_path || '')
    expressionMeta.configExists = !!data?.config_exists
    expressionNotice.value = '聊天表述配置已加载'
  } catch (error) {
    console.error('load chat expression config failed', error)
    expressionNotice.value = '加载聊天表述配置失败'
  } finally {
    expressionLoading.value = false
  }
}

const resetChatExpressionConfig = () => {
  if (!chatExpressionDefaultConfig.value) {
    expressionNotice.value = '当前还没有默认配置可恢复，请先重新加载'
    return
  }
  replaceExpressionEditor(chatExpressionDefaultConfig.value)
  expressionNotice.value = '已恢复为默认结构，保存后才会生效'
}

const handleSaveChatExpressionConfig = async () => {
  let parsed
  try {
    parsed = JSON.parse(String(chatExpressionJsonText.value || '{}'))
  } catch (error) {
    expressionNotice.value = `JSON 解析失败：${error.message}`
    return
  }
  expressionSaving.value = true
  try {
    const data = await saveChatExpressionConfig(parsed)
    chatExpressionDefaultConfig.value = data?.default_config || chatExpressionDefaultConfig.value
    replaceExpressionEditor(data?.config || parsed)
    expressionMeta.configPath = String(data?.config_path || expressionMeta.configPath || '')
    expressionMeta.configExists = !!data?.config_exists
    expressionNotice.value = data?.message || '聊天表述配置已保存'
  } catch (error) {
    console.error('save chat expression config failed', error)
    expressionNotice.value =
      String(error?.response?.data?.message || error?.response?.data?.error || '').trim() ||
      '保存聊天表述配置失败'
  } finally {
    expressionSaving.value = false
  }
}

const handleSaveDeviceConfig = async () => {
  deviceSaving.value = true
  try {
    const data = await saveRemoteDeviceConfig(buildDeviceConfigPayload())
    applyDeviceConfig(data)
    deviceNotice.value = data?.message || '本机配置已保存'
    await loadWorkbench()
  } catch (error) {
    console.error('save remote device config failed', error)
    deviceNotice.value = error?.response?.data?.error || '保存本机配置失败'
  } finally {
    deviceSaving.value = false
  }
}

const openRemoteWorkbench = () => {
  router.push('/remote-devices')
}

watch(
  providerEntries,
  (items) => {
    if (!items.length) {
      selectedProviderKey.value = ''
      return
    }
    if (!items.some((item) => item?.key === selectedProviderKey.value)) {
      selectedProviderKey.value = String(items[0]?.key || '')
    }
  },
  { immediate: true }
)

watch(
  chatExpressionEditor,
  () => {
    updateExpressionJsonFromEditor()
  },
  { deep: true }
)

onMounted(() => {
  refreshAll()
})
</script>

<style lang="less" scoped>
.role-author-setting {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 12px;
  margin-top: 12px;
}

.muted-hint { margin: 8px 0 0; color: #8a8f98; font-size: 12px; }

.remote-device-config-page {
  min-height: 100%;
  padding: 28px;
  display: grid;
  gap: 22px;
  background:
    radial-gradient(circle at top right, rgba(82, 164, 255, 0.14), transparent 28%),
    radial-gradient(circle at left center, rgba(72, 219, 197, 0.08), transparent 24%),
    linear-gradient(180deg, rgba(4, 14, 28, 0.96), rgba(8, 20, 34, 0.99));
  color: rgba(235, 245, 255, 0.96);
}

.hero-card,
.panel-card,
.overview-card {
  border: 1px solid rgba(142, 182, 226, 0.18);
  border-radius: 28px;
  background:
    linear-gradient(165deg, rgba(255, 255, 255, 0.08), rgba(110, 160, 230, 0.06) 32%, rgba(9, 21, 38, 0.92));
  box-shadow:
    0 22px 48px rgba(2, 8, 18, 0.32),
    inset 0 1px 0 rgba(255, 255, 255, 0.08);
  backdrop-filter: blur(16px);
}

.hero-card {
  padding: 28px 30px;
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 24px;
}

.provider-card-grid {
  align-items: stretch;
}

.provider-field-grid {
  margin-top: 14px;
}

.hero-copy {
  max-width: 820px;
}

.hero-kicker,
.panel-kicker {
  font-size: 12px;
  letter-spacing: 0.18em;
  color: rgba(142, 207, 255, 0.72);
}

.hero-copy h1,
.panel-head h2 {
  margin: 10px 0 12px;
  font-size: 30px;
  line-height: 1.08;
  font-weight: 800;
}

.hero-copy p,
.panel-head p,
.overview-card p {
  margin: 0;
  color: rgba(198, 216, 239, 0.82);
  line-height: 1.72;
}

.hero-actions,
.panel-head,
.panel-actions,
.registry-head {
  display: flex;
  align-items: center;
  gap: 12px;
}

.overview-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}

.overview-card {
  padding: 20px;
  display: grid;
  gap: 10px;
}

.overview-card span,
.field-card span,
.meta-line span,
.info-strip span,
.registry-select span,
.quick-add-copy span {
  display: block;
  font-size: 12px;
  color: rgba(180, 205, 235, 0.72);
}

.overview-card strong,
.meta-line strong,
.info-strip strong {
  color: #f7fbff;
  font-size: 16px;
}

.overview-card--action {
  align-content: start;
}

.config-shell {
  display: grid;
  grid-template-columns: 248px minmax(0, 1fr);
  gap: 18px;
  min-height: 0;
}

.config-nav {
  align-self: start;
  position: sticky;
  top: 0;
  display: grid;
  gap: 10px;
  padding: 18px;
  border: 1px solid rgba(127, 173, 226, 0.16);
  border-radius: 24px;
  background:
    linear-gradient(180deg, rgba(255, 255, 255, 0.06), rgba(9, 21, 38, 0.84));
  box-shadow:
    0 18px 36px rgba(2, 8, 18, 0.2),
    inset 0 1px 0 rgba(255, 255, 255, 0.06);
}

.config-nav__kicker {
  font-size: 12px;
  letter-spacing: 0.14em;
  color: rgba(142, 207, 255, 0.72);
  margin-bottom: 4px;
}

.config-nav__item {
  display: grid;
  gap: 6px;
  text-align: left;
  padding: 14px 15px;
  border: 1px solid rgba(127, 173, 226, 0.14);
  border-radius: 16px;
  background: rgba(255, 255, 255, 0.04);
  color: rgba(235, 245, 255, 0.96);
  cursor: pointer;
  transition: transform 0.18s ease, border-color 0.18s ease, background 0.18s ease;
}

.config-nav__item strong {
  font-size: 14px;
}

.config-nav__item span {
  font-size: 12px;
  color: rgba(185, 208, 236, 0.74);
}

.config-nav__item:hover {
  transform: translateY(-1px);
  border-color: rgba(97, 173, 255, 0.26);
}

.config-nav__item.active {
  border-color: rgba(97, 173, 255, 0.36);
  background:
    radial-gradient(circle at right top, rgba(86, 166, 255, 0.12), transparent 36%),
    rgba(255, 255, 255, 0.07);
  box-shadow: 0 12px 24px rgba(10, 44, 92, 0.2);
}

.config-body {
  min-width: 0;
  display: grid;
  gap: 18px;
}

.panel-card {
  padding: 22px;
  display: grid;
  gap: 18px;
}

.panel-card--workspace {
  align-content: start;
}

.panel-head {
  justify-content: space-between;
  align-items: flex-start;
}

.section-stack {
  display: grid;
  gap: 16px;
}

.subpanel-card {
  display: grid;
  gap: 14px;
  padding: 18px;
  border-radius: 22px;
  border: 1px solid rgba(127, 173, 226, 0.14);
  background: rgba(255, 255, 255, 0.04);
}

.subpanel-card__head h3,
.selection-column__head h3,
.detail-panel__head h3 {
  margin: 0;
  font-size: 18px;
}

.subpanel-card__head p,
.selection-column__head p,
.detail-panel__head p {
  margin: 6px 0 0;
  color: rgba(198, 216, 239, 0.78);
  line-height: 1.6;
}

.field-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}

.field-grid--two {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.field-card {
  display: grid;
  gap: 8px;
  padding: 14px;
  border-radius: 18px;
  border: 1px solid rgba(127, 173, 226, 0.16);
  background: rgba(255, 255, 255, 0.04);
}

.field-card--wide {
  grid-column: span 4;
}

.field-card--toggle {
  align-content: space-between;
}

.field-card input[type='text'],
.field-card input[type='number'],
.field-card select,
.field-card textarea,
.quick-add-field input,
.registry-select select {
  width: 100%;
  border: 1px solid rgba(147, 189, 238, 0.18);
  border-radius: 14px;
  background: rgba(7, 18, 34, 0.92);
  color: #edf6ff;
  padding: 11px 12px;
  box-sizing: border-box;
}

.field-card textarea {
  resize: vertical;
}

.field-card input[type='checkbox'] {
  width: 18px;
  height: 18px;
}

.info-strip,
.quick-add-card,
.meta-line,
.empty-state {
  padding: 14px 16px;
  border-radius: 16px;
  background: rgba(255, 255, 255, 0.05);
  border: 1px solid rgba(130, 176, 228, 0.14);
}

.notice-line {
  color: rgba(177, 204, 235, 0.74);
  font-size: 13px;
}

.quick-add-card {
  display: grid;
  gap: 16px;
}

.quick-add-copy strong {
  display: block;
  margin-top: 8px;
  font-size: 18px;
  color: #f6fbff;
}

.quick-add-form {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto auto;
  gap: 12px;
  align-items: end;
}

.quick-add-field {
  display: grid;
  gap: 8px;
}

.quick-add-toggle {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-height: 42px;
  color: rgba(218, 233, 250, 0.86);
  font-size: 13px;
  white-space: nowrap;
}

.quick-add-toggle input {
  width: 16px;
  height: 16px;
}

.registry-head {
  justify-content: space-between;
}

.split-workspace {
  display: grid;
  grid-template-columns: 320px minmax(0, 1fr);
  gap: 16px;
  min-height: 0;
}

.selection-column,
.detail-panel {
  padding: 18px;
  border-radius: 22px;
  border: 1px solid rgba(127, 173, 226, 0.14);
  background: rgba(255, 255, 255, 0.04);
}

.work-profile-skills {
  display: grid;
  gap: 10px;
}

.work-profile-skills__head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.work-profile-skills__head > span {
  font-size: 12px;
  color: rgba(190, 214, 240, 0.92);
}

.work-profile-skills__hint {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: rgba(160, 186, 214, 0.88);
}

.work-profile-skill-row {
  display: grid;
  gap: 8px;
  padding: 10px 12px;
  border-radius: 12px;
  border: 1px dashed rgba(127, 173, 226, 0.2);
  background: rgba(5, 16, 31, 0.35);
}

.work-profile-skill-row__enable {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.work-profile-skill-row__enable em {
  font-style: normal;
  font-size: 11px;
  color: rgba(140, 170, 200, 0.85);
}

.work-profile-skill-row input[type='text'] {
  width: 100%;
}

.selection-column {
  display: grid;
  gap: 14px;
  align-content: start;
}

.selection-column--narrow {
  min-width: 0;
}

.selection-list {
  display: grid;
  gap: 12px;
}

.selection-list--compact {
  gap: 10px;
}

.selection-item,
.selection-card__main {
  width: 100%;
  display: grid;
  gap: 8px;
  text-align: left;
  padding: 14px;
  border: 1px solid rgba(127, 173, 226, 0.14);
  border-radius: 18px;
  background: rgba(5, 16, 31, 0.54);
  color: rgba(235, 245, 255, 0.96);
  cursor: pointer;
  transition: transform 0.18s ease, border-color 0.18s ease, background 0.18s ease;
}

.selection-item:hover,
.selection-card__main:hover {
  transform: translateY(-1px);
  border-color: rgba(97, 173, 255, 0.24);
}

.selection-item.active,
.selection-card.active .selection-card__main {
  border-color: rgba(97, 173, 255, 0.36);
  background:
    radial-gradient(circle at top right, rgba(86, 166, 255, 0.12), transparent 34%),
    rgba(255, 255, 255, 0.06);
}

.selection-item__title-row,
.detail-panel__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.selection-item p,
.selection-card__main p {
  margin: 0;
  color: rgba(185, 208, 236, 0.74);
  line-height: 1.55;
}

.selection-item__meta {
  font-size: 12px;
  color: rgba(162, 196, 229, 0.7);
  word-break: break-all;
}

.selection-card {
  display: grid;
  gap: 10px;
}

.selection-card__actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}

.detail-column {
  display: grid;
  gap: 16px;
  min-width: 0;
}

.detail-panel {
  display: grid;
  gap: 16px;
}

.detail-panel--summary {
  gap: 14px;
}

.workspace-metrics {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

.install-banner {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: 14px 16px;
  border-radius: 16px;
  border: 1px solid rgba(147, 189, 238, 0.18);
  background: rgba(7, 18, 34, 0.72);
}

.install-banner.found {
  border-color: rgba(97, 173, 255, 0.36);
  background: radial-gradient(circle at top right, rgba(86, 166, 255, 0.12), transparent 40%), rgba(7, 18, 34, 0.8);
}

.install-banner strong {
  display: block;
  color: #edf6ff;
}

.install-banner p {
  margin: 6px 0 0;
  font-size: 12px;
  line-height: 1.5;
  color: rgba(198, 216, 239, 0.78);
  word-break: break-all;
}

.registry-select {
  display: grid;
  gap: 8px;
  min-width: 260px;
}

.badge {
  padding: 6px 10px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.07);
  color: rgba(220, 235, 252, 0.88);
  font-size: 12px;
}

.badge.active {
  background: rgba(67, 211, 140, 0.16);
  color: #dff8ea;
}

.meta-line strong {
  display: block;
  margin-top: 6px;
}

.expression-summary-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.tab-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.tab-button {
  border: 1px solid rgba(127, 173, 226, 0.14);
  border-radius: 999px;
  padding: 9px 14px;
  background: rgba(255, 255, 255, 0.04);
  color: rgba(223, 236, 252, 0.9);
  cursor: pointer;
  transition: background 0.18s ease, border-color 0.18s ease, transform 0.18s ease;
}

.tab-button:hover {
  transform: translateY(-1px);
}

.tab-button.active {
  border-color: rgba(97, 173, 255, 0.32);
  background: rgba(86, 166, 255, 0.16);
}

.expression-summary-card {
  border-radius: 18px;
}

.expression-stack {
  display: grid;
  gap: 14px;
}

.expression-editor-grid {
  display: grid;
  gap: 14px;
}

.expression-card {
  padding: 18px;
  border-radius: 20px;
  border: 1px solid rgba(127, 173, 226, 0.16);
  background: rgba(255, 255, 255, 0.04);
  display: grid;
  gap: 14px;
}

.expression-card--wide {
  grid-column: 1 / -1;
}

.expression-card__head h3 {
  margin: 0;
  font-size: 18px;
}

.expression-card__head p {
  margin: 6px 0 0;
  color: rgba(198, 216, 239, 0.78);
  line-height: 1.6;
}

.expression-card__head--inline,
.mood-state-card__toolbar,
.example-editor__head,
.json-editor-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.expression-two-col {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.expression-field,
.expression-inline-field {
  display: grid;
  gap: 8px;
}

.expression-field span,
.expression-inline-field span {
  display: block;
  font-size: 12px;
  color: rgba(180, 205, 235, 0.72);
}

.expression-field input,
.expression-field textarea,
.expression-inline-field input,
.example-line input {
  width: 100%;
  border: 1px solid rgba(147, 189, 238, 0.18);
  border-radius: 14px;
  background: rgba(7, 18, 34, 0.92);
  color: #edf6ff;
  padding: 11px 12px;
  box-sizing: border-box;
}

.expression-field textarea {
  resize: vertical;
}

.range-inline {
  display: flex;
  align-items: end;
  gap: 10px;
  flex-wrap: wrap;
}

.mood-state-list,
.example-editor,
.example-editor__list {
  display: grid;
  gap: 12px;
}

.mood-state-card {
  padding: 14px;
  border-radius: 18px;
  border: 1px solid rgba(127, 173, 226, 0.14);
  background: rgba(6, 16, 31, 0.5);
  display: grid;
  gap: 12px;
}

.mood-state-card__toolbar strong {
  font-size: 14px;
}

.example-line {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 10px;
  align-items: center;
}

.json-editor-actions strong {
  font-size: 14px;
}

.text-danger-button {
  border: none;
  background: transparent;
  color: rgba(247, 153, 153, 0.92);
  cursor: pointer;
}

.json-editor-block {
  display: grid;
  gap: 10px;
}

.json-editor-block span {
  display: block;
  font-size: 12px;
  color: rgba(180, 205, 235, 0.72);
}

.json-editor-block textarea {
  width: 100%;
  min-height: 420px;
  border: 1px solid rgba(147, 189, 238, 0.18);
  border-radius: 18px;
  background: rgba(6, 16, 31, 0.94);
  color: #edf6ff;
  padding: 14px 16px;
  box-sizing: border-box;
  resize: vertical;
  font-family: 'JetBrains Mono', 'Consolas', monospace;
  font-size: 12px;
  line-height: 1.6;
}

.ghost-button,
.primary-button,
.danger-button {
  border: none;
  border-radius: 14px;
  padding: 11px 16px;
  font-weight: 700;
  cursor: pointer;
  transition: transform 0.18s ease, box-shadow 0.18s ease, opacity 0.18s ease;
}

.ghost-button {
  background: rgba(255, 255, 255, 0.08);
  color: rgba(231, 241, 255, 0.92);
}

.primary-button {
  background: linear-gradient(135deg, rgba(91, 156, 238, 0.96), rgba(44, 96, 187, 0.94));
  color: #fff;
  box-shadow: 0 14px 24px rgba(12, 56, 122, 0.22);
}

.danger-button {
  background: linear-gradient(135deg, rgba(176, 62, 62, 0.94), rgba(214, 89, 89, 0.9));
  color: #fff;
}

.ghost-button:hover,
.primary-button:hover,
.danger-button:hover {
  transform: translateY(-1px);
}

.ghost-button:disabled,
.primary-button:disabled,
.danger-button:disabled {
  opacity: 0.55;
  cursor: not-allowed;
  transform: none;
}

@media (max-width: 1440px) {
  .config-shell {
    grid-template-columns: 1fr;
  }

  .config-nav {
    position: static;
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }

  .overview-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .expression-summary-grid {
    grid-template-columns: 1fr;
  }

  .split-workspace {
    grid-template-columns: 1fr;
  }

  .expression-two-col,
  .workspace-metrics {
    grid-template-columns: 1fr;
  }

  .field-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .field-card--wide {
    grid-column: span 2;
  }

}

@media (max-width: 980px) {
  .remote-device-config-page {
    padding: 16px;
  }

  .config-nav {
    grid-template-columns: 1fr;
  }

  .hero-card,
  .panel-head,
  .panel-actions,
  .registry-head,
  .hero-actions,
  .selection-item__title-row,
  .detail-panel__head,
  .expression-card__head--inline,
  .mood-state-card__toolbar,
  .example-editor__head,
  .json-editor-actions {
    flex-direction: column;
    align-items: stretch;
  }

  .overview-grid,
  .field-grid,
  .field-grid--two {
    grid-template-columns: 1fr;
  }

  .field-card--wide {
    grid-column: span 1;
  }

  .selection-card__actions {
    justify-content: stretch;
  }

  .quick-add-form {
    grid-template-columns: 1fr;
  }

  .example-line {
    grid-template-columns: 1fr;
  }
}
@import "../styles/command/pages/remote-device-config.less";
</style>
