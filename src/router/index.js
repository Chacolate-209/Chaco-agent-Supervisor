import { createRouter, createWebHashHistory, createWebHistory } from 'vue-router'

const isElectronDesktop =
  typeof window !== 'undefined' && Boolean(window.electronAPI?.window)

const HomeView = () => import('../views/HomeView.vue')
const IntactView = () => import('../views/IntactView.vue')
const ScheduleView = () => import('../views/ScheduleView.vue')
const WorkspaceView = () => import('../views/WorkspaceView.vue')
const SourceHubView = () => import('../views/SourceHubView.vue')
const BilibiliAuthView = () => import('../views/BilibiliAuthView.vue')
const ProfileView = () => import('../views/ProfileView.vue')
// Fixed Source Hub channel pages (no dynamic plugin UI)
const HelperWorkbenchView = () => import('../views/HelperWorkbenchView.vue')
const DistributedDevView = () => import('../views/DistributedDevView.vue')
const AgentCreateView = () => import('../views/agent/AgentCreateView.vue')
const AgentConfigView = () => import('../views/agent/AgentConfigView.vue')
const TeamWorkspaceView = () => import('../views/agent/TeamWorkspace.vue')
const WorkbenchFloorView = () => import('../views/agent/WorkbenchFloorView.vue')
const CapabilityCreateView = () => import('../views/agent/CapabilityCreateView.vue')
const CapabilityManageView = () => import('../views/agent/CapabilityManageView.vue')

const router = createRouter({
  history: isElectronDesktop
    ? createWebHashHistory(import.meta.env.BASE_URL)
    : createWebHistory(import.meta.env.BASE_URL),
  routes: [
  {
    path: '/',
    redirect: { name: 'home' }
  },
  {
    path: '/home',
    name: 'home',
    component: HomeView,
    meta: { keepAlive: false }
  },
  {
    path: '/intact',
    name: 'intact',
    component: IntactView,
    meta: { keepAlive: false }
  },
  {
    path: '/schedule',
    name: 'schedule',
    component: ScheduleView,
    meta: { keepAlive: false }
  },
  {
    path: '/multi-agent',
    name: 'multi-agent',
    component: WorkbenchFloorView,
    meta: { keepAlive: false }
  },
  {
    path: '/multi-agent/role/:agentId',
    name: 'multi-agent-role',
    component: TeamWorkspaceView,
    meta: { keepAlive: false }
  },
  // 添加智能体管理路由
  {
      path: '/workspace',
      name: 'workspace',
      component: WorkspaceView,
      meta: { keepAlive: false }
    },
    {
      path: '/source-hub',
      name: 'source-hub',
      component: SourceHubView,
      meta: { keepAlive: false }
    },
    {
      path: '/source-hub/topic-news',
      name: 'source-hub-topic-news',
      component: SourceHubView,
      meta: { keepAlive: false, channelId: 'topic_news' }
    },
    {
      path: '/source-hub/github',
      name: 'source-hub-github',
      component: SourceHubView,
      meta: { keepAlive: false, channelId: 'github' }
    },
    {
      path: '/source-hub/bilibili',
      name: 'source-hub-bilibili',
      component: SourceHubView,
      meta: { keepAlive: false, channelId: 'bilibili' }
    },
    {
      path: '/source-hub/bilibili/auth',
      name: 'bilibili-auth',
      component: BilibiliAuthView,
      meta: { keepAlive: false }
    },
    {
      path: '/source-hub/skills',
      name: 'source-hub-skills',
      component: SourceHubView,
      meta: { keepAlive: false, channelId: 'skills' }
    },
    {
      path: '/source-hub/weekly',
      name: 'source-hub-weekly',
      component: () => import('../views/sourceHub/SourceHubWeeklyView.vue'),
      meta: { keepAlive: false }
    },
    {
      // Warehouse management (must be before legacy :pluginId)
      path: '/source-hub/warehouse',
      name: 'source-hub-warehouse',
      component: () => import('../views/sourceHub/SourceHubWarehouseView.vue'),
      meta: { keepAlive: false }
    },
    {
      // Installed (user zip) plugins use the generic workspace.
      path: '/source-hub/plugin/:pluginId',
      name: 'source-hub-plugin-view',
      component: SourceHubView,
      meta: { keepAlive: false }
    },
    {
      // Legacy plugin-style path → fixed channel routes
      path: '/source-hub/:pluginId',
      name: 'source-hub-plugin',
      redirect: (to) => {
        const id = String(to.params.pluginId || '')
        const map = {
          topic_news: { name: 'source-hub-topic-news' },
          github: { name: 'source-hub-github' },
          bilibili: { name: 'source-hub-bilibili' },
          skills: { name: 'source-hub-skills' },
          warehouse: { name: 'source-hub-warehouse' }
        }
        return map[id] || { name: 'source-hub' }
      }
    },

    {
      path: '/profile',
      name: 'Profile',
      component: ProfileView
    },
    {
      path: '/remote-devices',
      name: 'RemoteDevices',
      component: HelperWorkbenchView,
      meta: { keepAlive: false }
    },
    {
      path: '/remote-devices/settings',
      name: 'RemoteDeviceSettings',
      redirect: { path: '/settings', query: { tab: 'connection' } },
      meta: { keepAlive: false }
    },
    {
      path: '/distributed-dev',
      name: 'DistributedDev',
      component: DistributedDevView,
      meta: { keepAlive: false }
    },
  {
      path: '/agent-management',
    name: 'AgentManagement',
    component: AgentCreateView,
    meta: { keepAlive: false }
  },
  {
    path: '/agent-management/:agentId',
    name: 'AgentConfig',
    component: AgentConfigView,
    meta: { keepAlive: false }
  },
  {
    path: '/capability-create',
    name: 'CapabilityCreate',
    component: CapabilityCreateView,
    meta: { keepAlive: false }
  },
  {
    path: '/capability-manage',
    name: 'CapabilityManage',
    component: CapabilityManageView,
    meta: { keepAlive: false }
  },
  {
    // Old skill_id import page retired: use Intact chat "+" picker → copy to work_dir.
    path: '/skill-import',
    name: 'SkillImport',
    redirect: { name: 'intact' }
  },
  {
    path: '/settings',
    name: 'Settings',
    component: () => import('../views/SettingsView.vue'),
    meta: { keepAlive: false }
  },
  {
    path: '/cli-settings',
    name: 'CliSettings',
    redirect: { path: '/settings', query: { tab: 'cli' } },
    meta: { keepAlive: false }
  }
  ]
})

export default router
