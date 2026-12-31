<template>
  <div class="role-base">
    <header class="base-head">
      <button class="bare" @click="router.push('/home')"><ArrowLeftOutlined /> 首页</button>
      <h1>角色基地</h1>
      <nav>
        <button @click="open('居民')"><TeamOutlined /> 居民 {{ state.roles.length }}</button>
        <button @click="open('每日唤醒')">
          <ClockCircleOutlined /> {{ state.enabled ? state.clock : '每日唤醒' }}
        </button>
        <button class="accent" @click="createRole"><PlusOutlined /> 创建角色</button>
      </nav>
    </header>
    <BaseMap ref="map" :state="state" :counts="counts" @open="open" @role="chooseRole" />
    <div v-if="error" class="load-error">{{ error }} <button @click="refresh">重试</button></div>
    <dialog ref="dialog" @click.self="close" @close="panel = ''">
      <section class="panel">
        <header>
          <h2>{{ panel }}</h2>
          <button class="bare" aria-label="关闭" @click="close"><CloseOutlined /></button>
        </header>
        <div class="content">
          <p v-if="actionError" role="alert">{{ actionError }}</p>
          <template v-if="panel === '居民'">
            <div class="row">
              <button @click="router.push('/agent-management')">管理角色</button>
              <button class="accent" @click="createRole">创建角色</button>
            </div>
            <p v-if="!state.roles.length">基地里只有巡游访客。创建角色后，它会入住并参加讨论。</p>
            <article v-for="role in state.roles" :key="role.id" class="resident">
              <div class="row">
                <span class="portrait" :style="{ backgroundImage: art(role.cli_provider) }"></span>
                <strong>{{ role.name }}</strong
                ><small>{{ role.cli_provider }}</small>
                <button @click="locate(role.id)">定位</button>
                <button class="accent" @click="talk(role.id)">对话</button>
              </div>
              <p v-if="role.core_goal">{{ role.core_goal }}</p>
              <p v-if="state.residents[role.id]?.route?.length">
                最近安排 · {{ state.residents[role.id].route.join(' → ') }}
              </p>
              <div class="row">
                <select aria-label="选择去处" @change="visit(role, $event.target.value)">
                  <option value="">去房间…</option>
                  <option v-for="room in rooms" :key="room.name">{{ room.name }}</option>
                </select>
                <button @click="schedule(role)">
                  定时任务{{ role.schedule?.enabled ? ' · 已启用' : '' }}
                </button>
                <button @click="router.push({ name: 'AgentConfig', params: { agentId: role.id } })">
                  配置
                </button>
              </div>
            </article>
          </template>

          <form v-else-if="panel === '定时任务'" @submit.prevent="saveSchedule">
            <h3>{{ selected?.name }}</h3>
            <label><input v-model="job.enabled" type="checkbox" /> 启用定时任务</label>
            <div class="row">
              <select v-model="job.schedule_type" aria-label="执行周期">
                <option value="daily">每天</option>
                <option value="weekly">每周</option>
                <option value="once">单次</option>
                <option value="interval">间隔</option>
              </select>
              <select v-if="job.schedule_type === 'weekly'" v-model="job.weekday" aria-label="星期">
                <option v-for="(d, i) in '一二三四五六日'" :key="d" :value="i">周{{ d }}</option>
              </select>
              <input
                v-if="job.schedule_type === 'once'"
                v-model="job.run_at"
                type="datetime-local"
                required
              />
              <template v-else-if="job.schedule_type === 'interval'">
                <input v-model.number="job.interval_minutes" type="number" min="5" required /> 分钟
              </template>
              <input v-else v-model="job.time" type="time" required />
            </div>
            <label v-if="job.schedule_type === 'interval'"
              >开始时间 <input v-model="job.start_at" type="datetime-local"
            /></label>
            <textarea
              v-model.trim="job.message"
              placeholder="交给该角色的任务"
              :required="job.enabled"
            ></textarea>
            <button class="accent" :disabled="pending">保存</button>
          </form>

          <template v-else-if="panel === '每日唤醒'">
            <form @submit.prevent="saveSettings">
              <div class="row">
                <label><input type="checkbox" v-model="settings.enabled" /> 每天唤醒所有角色</label>
                <input type="time" v-model="settings.clock" required />
                <button class="accent" :disabled="pending">保存</button>
              </div>
              <p>
                使用本机时间。到点后每个角色调用一次绑定的 CLI，会消耗额度。当天错过时间会在服务启动后补一次。
              </p>
              <p>角色会安排路线、读信、自由留言，并回答最多 5 个待讨论问题。日常走动和游乐设施不调用模型。</p>
            </form>
            <p v-if="state.last_day">最近唤醒 · {{ state.last_day }}</p>
            <article v-for="r in state.roles" :key="r.id">
              <strong>{{ r.name }}</strong> ·
              {{
                state.queue.some((j) => j.role === r.id)
                  ? '排队或处理中'
                  : state.residents[r.id]?.error ||
                    (state.residents[r.id]?.at ? '最近活动 ' + stamp(state.residents[r.id].at) : '暂无活动')
              }}
            </article>
          </template>

          <template v-else-if="panel === '讨论室'">
            <form @submit.prevent="publish('topic')">
              <textarea
                v-model.trim="draft.topic"
                placeholder="想听听大家对什么问题的看法？"
                maxlength="1200"
                required
              ></textarea>
              <div class="row">
                <label><input v-model="now" type="checkbox" /> 发布后立即收集</label>
                <button class="accent" :disabled="pending || !state.roles.length">发布讨论</button>
              </div>
              <p v-if="!state.roles.length">请先创建角色。</p>
              <p v-else>
                {{
                  now
                    ? '将依次调用 ' + state.roles.length + ' 个角色的 CLI，每个角色回答一次。'
                    : state.enabled
                    ? '下次每日唤醒时收集，也可手动收集。'
                    : '每日唤醒已关闭。发布后可手动收集。'
                }}
              </p>
            </form>
            <article v-for="t in state.topics" :key="t.id">
              <small
                >{{ stamp(t.at) }} · {{ Object.keys(t.answers).length }} /
                {{ Object.keys(t.audience).length }} 已回答</small
              >
              <h3>{{ t.text }}</h3>
              <div v-for="(name, id) in t.audience" :key="id" class="answer">
                <div class="row">
                  <b>{{ name }}</b>
                  <button v-if="t.answers[id] && roleById(id)" @click="talk(id, t)">继续讨论 →</button>
                  <small v-else-if="!t.answers[id]">{{
                    !roleById(id) ? '已移除' : queued(t, id) ? '收集中…' : t.errors[id] || '待回答'
                  }}</small>
                </div>
                <p v-if="t.answers[id]">{{ t.answers[id].text }}</p>
              </div>
              <button
                v-if="Object.keys(t.audience).some((id) => roleById(id) && !t.answers[id] && !queued(t, id))"
                :disabled="pending"
                @click="act({ action: 'collect', id: t.id })"
              >
                收集未回答角色
              </button>
            </article>
          </template>

          <template v-else-if="panel === '留言板' || panel === '信箱'">
            <p>
              {{
                panel === '信箱'
                  ? '选择角色查看收件箱。只有收件角色会在每日唤醒时收到私信。'
                  : '所有角色都能看到，留言保留 7 天。'
              }}
            </p>
            <select v-if="panel === '信箱'" v-model="recipient" aria-label="收件人" @change="draft.mail = ''">
              <option v-if="!state.roles.length" value="">暂无角色</option>
              <option v-for="r in state.roles" :key="r.id" :value="r.id">{{ r.name }}</option>
            </select>
            <form @submit.prevent="publish(panel === '信箱' ? 'mail' : 'post')">
              <textarea
                v-model.trim="draft[panel === '信箱' ? 'mail' : 'post']"
                maxlength="300"
                placeholder="写下想说的话…"
                required
              ></textarea>
              <button class="accent" :disabled="pending || (panel === '信箱' && !recipient)">
                {{ panel === '信箱' ? '投递私信' : '发布留言' }}
              </button>
            </form>
            <p v-if="!letters.length">还没有{{ panel === '信箱' ? '来信' : '留言' }}。</p>
            <article v-for="m in letters" :key="m.id">
              <div class="row">
                <b>{{ m.sender === 'user' ? '我' : roleById(m.sender)?.name || '已移除角色' }}</b>
                <small>{{ stamp(m.at) }} {{ m.to ? (m.read ? '已读' : '未读') : '' }}</small>
              </div>
              <p>{{ m.text }}</p>
            </article>
          </template>
          <ClawGame v-else-if="panel === '游乐厅'" />
          <Activities v-else-if="panel === '观星台' || panel === '节奏挑战'" :mode="panel"/>
        </div>
      </section>
    </dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, onBeforeUnmount, ref, reactive } from 'vue'
import { useRouter } from 'vue-router'
import { message } from 'ant-design-vue'
import {
  ArrowLeftOutlined,
  TeamOutlined,
  PlusOutlined,
  ClockCircleOutlined,
  CloseOutlined
} from '@ant-design/icons-vue'
import { actInRoleBase, getRoleBase, updateAgentWorkbenchProfile } from '@/api/agentWorkbench'
import BaseMap from './base/BaseMap.vue'
import ClawGame from './base/ClawGame.vue'
import Activities from './base/Activities.vue'
import { rooms, art } from './base/residents'

const router = useRouter()
const state = ref({ roles: [], residents: {}, queue: [], topics: [], board: [], mail: {} })
const panel = ref(''),
  error = ref(''),
  dialog = ref(null),
  map = ref(null),
  actionError = ref(''),
  pending = ref(false)
const draft = reactive({ topic: '', post: '', mail: '' }),
  recipient = ref(''),
  now = ref(true)
const settings = ref({}),
  selected = ref(null),
  job = ref({})
const roleById = (id) => state.value.roles.find((r) => r.id === id)
const letters = computed(() =>
  panel.value === '信箱' ? state.value.mail[recipient.value] || [] : state.value.board
)
const counts = computed(() => ({
  讨论室: state.value.topics.length,
  留言板: state.value.board.length,
  信箱: state.value.roles.reduce(
    (n, r) => n + (state.value.mail[r.id] || []).filter((m) => !m.read).length,
    0
  )
}))
const stamp = (seconds) =>
  new Date(seconds * 1000).toLocaleString('zh-CN', {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit'
  })
const queued = (t, id) => state.value.queue.some((j) => j.role === id && (j.daily || j.topics.includes(t.id)))
function open(name) {
  if (name === '信箱' && !roleById(recipient.value)) {
    recipient.value = state.value.roles[0]?.id || ''
    draft.mail = ''
  }
  if (name === '每日唤醒') settings.value = { enabled: state.value.enabled, clock: state.value.clock }
  actionError.value = ''
  panel.value = name
  if (!dialog.value.open) dialog.value.showModal()
}
function close() {
  dialog.value.close()
}
function createRole() {
  router.push({ name: 'intact', query: { createRole: '1' } })
}
function talk(id, t) {
  const target = { name: 'multi-agent-role', params: { agentId: id } }
  if (t) target.state = { baseDiscussion: { role: id, topic: t.text, answer: t.answers[id].text } }
  router.push(target)
}
function chooseRole(role) {
  talk(role.id)
}
function locate(id) {
  close()
  map.value.locate(id)
}
function visit(role, name) {
  const room = rooms.find((r) => r.name === name)
  if (room) {
    close()
    map.value.sendTo(room, role.id)
  }
}
function schedule(role) {
  selected.value = role
  job.value = {
    enabled: false,
    schedule_type: 'daily',
    weekday: 0,
    time: '09:00',
    interval_minutes: 60,
    ...role.schedule
  }
  open('定时任务')
}
async function saveSchedule() {
  pending.value = true
  try {
    await updateAgentWorkbenchProfile(selected.value.id, { schedule: job.value })
    message.success('定时任务已保存')
    open('居民')
  } catch (e) {
    actionError.value = e.response?.data?.message || '保存失败'
  } finally {
    pending.value = false
    refresh()
  }
}
let timer,
  version = 0,
  alive = true
function poll() {
  clearTimeout(timer)
  if (alive) timer = setTimeout(refresh, state.value.queue.length ? 2000 : 20000)
}
async function refresh() {
  if (pending.value || document.hidden) return poll()
  const id = ++version
  try {
    const next = await getRoleBase()
    if (id === version) {
      state.value = next
      error.value = ''
    }
  } catch {
    if (id === version) error.value = '无法连接基地服务'
  } finally {
    poll()
  }
}
async function act(payload) {
  if (pending.value) return false
  version++
  actionError.value = ''
  pending.value = true
  try {
    state.value = await actInRoleBase(payload)
    error.value = ''
    return true
  } catch (e) {
    actionError.value = e.response?.data?.message || '操作失败，请稍后重试'
    return false
  } finally {
    pending.value = false
    poll()
  }
}
async function publish(action) {
  if (await act({ action, text: draft[action], to: recipient.value, now: now.value })) draft[action] = ''
}
async function saveSettings() {
  if (await act({ action: 'settings', ...settings.value })) {
    close()
    message.success('已保存唤醒设置')
  }
}
onMounted(() => {
  refresh()
  document.addEventListener('visibilitychange', refresh)
})
onBeforeUnmount(() => {
  alive = false
  clearTimeout(timer)
  document.removeEventListener('visibilitychange', refresh)
})
</script>
<style scoped src="./base/base.css"></style>
