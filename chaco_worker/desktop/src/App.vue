<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import type { UnlistenFn } from "@tauri-apps/api/event";
import { Announcer, type AnnouncerEvent } from "./announcer";
import VoiceChatPanel from "./VoiceChatPanel.vue";
import workerPersonaPortrait from "./assets/worker-persona-portrait-v1.png";
import workerPersonaFocused from "./assets/worker-persona-focused-v1.png";
import workerPersonaThinking from "./assets/worker-persona-thinking-v1.png";
import workerPersonaCheerful from "./assets/worker-persona-cheerful-v1.png";
import workerPersonaFocusedTransition from "./assets/worker-persona-focused-transition-v1.png";
import workerPersonaThinkingTransition from "./assets/worker-persona-thinking-transition-v1.png";
import workerPersonaCheerfulTransition from "./assets/worker-persona-cheerful-transition-v1.png";
import workerPersonaIdleBlink from "./assets/worker-persona-idle-blink-v1.png";
import workerPersonaIdleHalfBlink from "./assets/worker-persona-idle-half-blink-v1.png";
import workerPersonaIdleGlance from "./assets/worker-persona-idle-glance-v1.webp";
import workerPersonaFocusedGlance from "./assets/worker-persona-focused-glance-v1.webp";
import workerPersonaThinkingGlance from "./assets/worker-persona-thinking-glance-v1.webp";
import workerPersonaAcknowledgeNod from "./assets/worker-persona-acknowledge-nod-v1.webp";
import workerPersonaSurprised from "./assets/worker-persona-surprised-v1.png";
import workerPersonaWink from "./assets/worker-persona-wink-v1.png";
import workerPersonaPuzzled from "./assets/worker-persona-puzzled-v1.png";
import workerPersonaSmug from "./assets/worker-persona-smug-v1.png";

declare const __PANEL_MODE__: "host" | "worker";

type Tab = "schedule" | "tools" | "files" | "transfer" | "shortcuts" | "agent" | "settings" | "voice";
type ShortcutKind = "application" | "folder" | "file";
type PersonaMood = "idle" | "focused" | "thinking" | "cheerful";
type ExpressionMood = Exclude<PersonaMood, "idle">;
type AmbientExpression = "surprised" | "wink" | "puzzled" | "smug";
type PersonaAction = ExpressionMood | AmbientExpression | "acknowledge" | "scan";
type VisualSignal = "idle" | "wake" | "sync" | "upload" | "download" | "success" | "error" | "agent";
type MotionFrame = "idle-glance" | "focused-glance" | "thinking-glance" | "acknowledge-nod" | AmbientExpression;
type PersonaDisplayFrame = PersonaMood | MotionFrame | `${ExpressionMood}-transition` | "idle-blink-half" | "idle-blink-closed";
type CaptureMode = "ask" | "translate";
type RegionPoint = { x: number; y: number };
type PanelBootstrap = { api_url?: string; token?: string; voice_url?: string; voice_token?: string; voice_open_url?: string; docked?: boolean };
type PanelFile = { path: string; name: string; size?: number; modified_at?: string; category?: string; source_label?: string };
type MasterRole = { id: string; name: string; cli_provider?: string; duties?: string; schedule_enabled?: boolean };
type LocalAgent = { id: string; name: string; kind: "cli"; available: boolean; launchable: boolean; executable: boolean; default: boolean; status: string; binary?: string; local_execution_enabled?: boolean };
type Settings = { workerUrl: string; workerToken: string; masterUrl: string; childId: string; masterToken: string; announcerEnabled: boolean; announcerVolume: number; autoStartWorker: boolean; panelAutostart: boolean };
type Shortcut = { id: string; name: string; path: string; kind: ShortcutKind; category: string; created_at: number; exists: boolean; icon_data?: string | null };
type ShortcutStore = { categories: string[]; shortcuts: Shortcut[] };
type ScratchLine = { id: string; text: string; createdAt: number };

const isCaptureOverlay = new URLSearchParams(window.location.search).get("capture") === "region";
const EXPANDED_MIN_HEIGHT = 800;
const PERSONA_ACTION_INTERVAL = 42_000;
const PERSONA_ACTION_DURATION = 4_000;
const ACTION_TRANSITION_DURATION = 220;
const ACTION_EXPRESSION_HOLD_DURATION = PERSONA_ACTION_DURATION - ACTION_TRANSITION_DURATION * 2;
const AMBIENT_EXPRESSION_HOLD_DURATION = 1_700;
const ACTION_CLOCK_STEP = 100;
const IDLE_BLINK_MIN_DELAY = 2_800;
const IDLE_BLINK_SPREAD = 3_700;
const IDLE_HALF_BLINK_DURATION = 58;
const IDLE_CLOSED_BLINK_DURATION = 72;
const SCRATCHPAD_STORAGE_KEY = "chaco-worker-scratchpad-v1";
const DEFAULT_WORKER_URL = "http://127.0.0.1:7100";
const SCRATCHPAD_MAX_LINES = 160;
const tab = ref<Tab>("schedule");
const bootstrap = ref<PanelBootstrap>({});
const expanded = ref(false);
const edgeHidden = ref(false);
const dockedToHost = ref(false);
const panelRef = ref<HTMLElement | null>(null);
const connected = ref(false);
const busy = ref(false);
const notice = ref("尚未连接 Worker");
const settings = ref<Settings>({ workerUrl: DEFAULT_WORKER_URL, workerToken: "", masterUrl: "", childId: "", masterToken: "", announcerEnabled: true, announcerVolume: .7, autoStartWorker: true, panelAutostart: false });
const master = ref<Record<string, unknown>>({});
const worker = ref<Record<string, unknown>>({});
const warehousePath = ref("");
const warehouseDirs = ref<string[]>([]);
const warehouseFiles = ref<Array<Record<string, unknown>>>([]);
const exchangeDownloading = ref("");
const uploadInput = ref<HTMLInputElement | null>(null);
const shortcuts = ref<ShortcutStore>({ categories: ["应用", "文件夹", "文件"], shortcuts: [] });
const shortcutCategoryDraft = ref("");
const shortcutPathDraft = ref("");
const collapsedShortcutGroups = ref<Record<string, boolean>>({});
const collapsedToolGroups = ref({ capture: false, scratch: true });
const draggingShortcuts = ref(false);
const dropShortcutCategory = ref<string | null>(null);
const draggedShortcut = ref<Shortcut | null>(null);
const showShortcutCategoryDialog = ref(false);
const scratchDraft = ref("");
const scratchLines = ref<ScratchLine[]>([]);
const scratchFeedback = ref("");
const captureImage = ref("");
const captureMode = ref<CaptureMode>("ask");
const captureTargetLanguage = ref("简体中文");
const capturePrompt = ref("");
const captureAnswer = ref("");
const captureSource = ref("");
const panelFiles = ref<PanelFile[]>([]);
const workspaceInfo = ref<Record<string, unknown>>({});
const workspacePath = ref("");
const workspaceDirs = ref<string[]>([]);
const workspaceFiles = ref<PanelFile[]>([]);
const panelFileScope = ref("all");
const panelFilePath = ref("");
const panelFileDirs = ref<string[]>([]);
const agentCli = ref("");
const agentGoal = ref("");
const agentJobOpen = ref<Record<string, boolean>>({});
const agentGroupsOpen = ref({ cli: false, roles: false });
const selectedMasterRoleId = ref("");
const roleMessage = ref("");
const roleSending = ref(false);
let agentPollTimer: number | undefined;
let agentPolling = false;
const pendingCaptureMode = ref<CaptureMode | null>(null);
const regionStart = ref<RegionPoint | null>(null);
const regionCurrent = ref<RegionPoint | null>(null);
const regionBusy = ref(false);
const regionOverlayError = ref("");
let unlistenDrop: UnlistenFn | undefined;
let unlistenRegionCaptured: UnlistenFn | undefined;
let unlistenRegionFailed: UnlistenFn | undefined;
let unlistenRegionCancelled: UnlistenFn | undefined;
let unlistenPanelEdgeState: UnlistenFn | undefined;
let unlistenPanelDockState: UnlistenFn | undefined;
let edgeRevealArmed = true;
let removeRegionKeyListener: (() => void) | undefined;
let actionClockTimer: number | undefined;
let actionReleaseTimer: number | undefined;
let blinkTimer: number | undefined;
let visualSignalTimer: number | undefined;
let motionFrameTimer: number | undefined;
let edgeRevealArmTimer: number | undefined;
let reconnectTimer: number | undefined;
let scratchFeedbackTimer: number | undefined;
let reconnectAttempt = 0;
let workerAutoRecovered = false;
let actionElapsed = 0;
let lastAmbientAction: AmbientExpression | null = null;
let personaActionVersion = 0;
const announcer = new Announcer();
const personaMood = ref<PersonaMood>("idle");
const idleBlinkFrame = ref<"open" | "half" | "closed">("open");
const actionRunning = ref(false);
const currentPersonaAction = ref<PersonaAction | null>(null);
const expressionTransitionMood = ref<ExpressionMood | null>(null);
const motionFrame = ref<MotionFrame | null>(null);
const visualSignal = ref<VisualSignal>("idle");
const personaPointer = ref({ x: 0, y: 0 });
const personaDisplayFrames: Record<PersonaDisplayFrame, { src: string; className: string }> = {
  idle: { src: workerPersonaPortrait, className: "mood-idle" },
  focused: { src: workerPersonaFocused, className: "mood-focused" },
  thinking: { src: workerPersonaThinking, className: "mood-thinking" },
  cheerful: { src: workerPersonaCheerful, className: "mood-cheerful" },
  "focused-transition": { src: workerPersonaFocusedTransition, className: "transition-frame" },
  "thinking-transition": { src: workerPersonaThinkingTransition, className: "transition-frame" },
  "cheerful-transition": { src: workerPersonaCheerfulTransition, className: "transition-frame" },
  "idle-blink-half": { src: workerPersonaIdleHalfBlink, className: "blink-frame" },
  "idle-blink-closed": { src: workerPersonaIdleBlink, className: "blink-frame" },
  "idle-glance": { src: workerPersonaIdleGlance, className: "motion-frame" },
  "focused-glance": { src: workerPersonaFocusedGlance, className: "motion-frame" },
  "thinking-glance": { src: workerPersonaThinkingGlance, className: "motion-frame" },
  "acknowledge-nod": { src: workerPersonaAcknowledgeNod, className: "motion-frame" },
  surprised: { src: workerPersonaSurprised, className: "motion-frame" },
  wink: { src: workerPersonaWink, className: "motion-frame" },
  puzzled: { src: workerPersonaPuzzled, className: "motion-frame" },
  smug: { src: workerPersonaSmug, className: "motion-frame" },
};
const ambientTransitionMood: Record<AmbientExpression, ExpressionMood> = {
  surprised: "focused",
  wink: "cheerful",
  puzzled: "thinking",
  smug: "cheerful",
};
const activePersonaFrame = computed<PersonaDisplayFrame>(() => {
  // Every animation system resolves through this single display slot. Even if
  // two timers change state in the same tick, the DOM can never expose two
  // character frames at once.
  if (motionFrame.value) return motionFrame.value;
  if (expressionTransitionMood.value) return `${expressionTransitionMood.value}-transition`;
  if (idleBlinkFrame.value === "half") return "idle-blink-half";
  if (idleBlinkFrame.value === "closed") return "idle-blink-closed";
  return personaMood.value;
});

const tabLabel = computed(() => ({ schedule: "日程", tools: "工具", files: "仓库", transfer: "传输", shortcuts: "快捷", agent: "Agent", settings: "设置", voice: "语音对话" })[tab.value]);
const agenda = computed(() => Array.isArray(master.value.agenda) ? master.value.agenda as Array<Record<string, string>> : []);
const hostFiles = computed(() => Array.isArray(master.value.host_files) ? master.value.host_files as Array<Record<string, unknown>> : []);
const jobs = computed(() => Array.isArray(worker.value.jobs) ? worker.value.jobs as Array<Record<string, unknown>> : []);
const localAgents = computed(() => Array.isArray(worker.value.agents) ? worker.value.agents as LocalAgent[] : []);
const masterRoles = computed<MasterRole[]>(() => Array.isArray(master.value.roles) ? (master.value.roles as MasterRole[]).filter((item) => Boolean(item?.id)) : []);
const activeMasterRole = computed(() => masterRoles.value.find((item) => item.id === selectedMasterRoleId.value) || null);
const executableAgents = computed(() => localAgents.value.filter(agent => agent.executable && agent.available));
const defaultCli = computed(() => String(worker.value.default_cli || ""));
const masterCliAllowed = computed(() => worker.value.allow_master_cli === true);
const masterStatus = computed(() => !connected.value ? "LINK // OFFLINE" : master.value.success === true ? "UPLINK // SYNCED" : "UPLINK // WAITING");
const hostMode = computed(() => __PANEL_MODE__ === "host");
const voiceUrl = computed(() => {
  try {
    const url = new URL(bootstrap.value.voice_url || (hostMode.value ? bootstrap.value.api_url || "" : ""));
    return ["http:", "https:"].includes(url.protocol) && ["localhost", "127.0.0.1"].includes(url.hostname)
      ? url.origin : "";
  } catch {
    return "";
  }
});
const voiceToken = computed(() => bootstrap.value.voice_token || (hostMode.value ? bootstrap.value.token : "") || "");
const voiceAvailable = ref(false);
watch([expanded, voiceUrl, voiceToken], ([open, url, token], _, onCleanup) => {
  if (!open || !url || !token) {
    voiceAvailable.value = false;
    return;
  }
  const controller = new AbortController();
  let checking = false;
  const refreshVoice = async () => {
    if (checking) return;
    checking = true;
    try {
      const response = await fetch(url + "/api/voice-chat/panel/status", {
        headers: { Authorization: "Bearer " + token },
        signal: controller.signal,
      });
      const status = response.ok ? await response.json() : null;
      if (!controller.signal.aborted) voiceAvailable.value = status?.gpu_available === true;
    } catch {
      if (!controller.signal.aborted) voiceAvailable.value = false;
    } finally {
      checking = false;
    }
  };
  void refreshVoice();
  const timer = window.setInterval(refreshVoice, 10000);
  onCleanup(() => {
    controller.abort();
    window.clearInterval(timer);
  });
});
const workerOnlyTabs: Tab[] = ["transfer", "agent", "settings"];
const hostOnlyTabs: Tab[] = ["files"];
const regionSelection = computed(() => {
  if (!regionStart.value || !regionCurrent.value) return null;
  const left = Math.min(regionStart.value.x, regionCurrent.value.x);
  const top = Math.min(regionStart.value.y, regionCurrent.value.y);
  return {
    left,
    top,
    width: Math.abs(regionStart.value.x - regionCurrent.value.x),
    height: Math.abs(regionStart.value.y - regionCurrent.value.y),
  };
});
const callScreenStyle = computed(() => ({
  "--screen-turn-x": `${personaPointer.value.x * 0.42}deg`,
  "--screen-turn-y": `${personaPointer.value.y * -0.3}deg`,
}));
const personaRigStyle = computed(() => ({
  "--persona-look-x": `${personaPointer.value.x * 1.05}px`,
  "--persona-look-y": `${personaPointer.value.y * 0.55}px`,
}));
const shortcutGroups = computed(() => {
  const categories = [...new Set(["应用", "文件夹", "文件", ...shortcuts.value.categories])];
  return categories.map(category => ({ category, items: shortcuts.value.shortcuts.filter(item => item.category === category) }));
});

async function startDragging(event: MouseEvent) {
  const target = event.target instanceof HTMLElement ? event.target : null;
  if (target?.closest("button, input, select, textarea")) return;
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const { getCurrentWindow } = await import("@tauri-apps/api/window");
    await invoke("begin_panel_drag");
    await getCurrentWindow().startDragging();
  } catch {
    // Browser preview has no native window to drag.
  }
}

function authHeaders(): HeadersInit {
  const token = hostMode.value ? String(bootstrap.value.token || "") : settings.value.workerToken;
  return token ? { Authorization: `Bearer ${token}` } : {};
}
function connectionMessage(value: unknown) {
  const error = String(value || "");
  const messages: Record<string, string> = {
    main_unreachable: "无法访问主系统：检查 Tailscale 地址、端口和主系统是否在线。",
    pairing_not_authorized: "配对未获授权：请先在主系统登记此 Worker，并确认配对令牌一致。",
    pairing_rejected: "主系统拒绝了配对请求，请重新在主系统侧连接该 Worker。",
    pairing_identity_missing: "主系统没有返回设备身份，请重新登记该 Worker。",
    invalid_master_response: "主系统返回的数据无效，请确认填写的是 Chaco 主系统地址。",
    master_not_configured: "尚未与主系统配对。",
    master_backoff: "主系统暂时不可达，正在自动重连。",
  };
  return messages[error] || error;
}
async function workerApi(path: string, init: RequestInit = {}) {
  const headers = new Headers(init.headers || {});
  Object.entries(authHeaders()).forEach(([key, value]) => headers.set(key, value));
  const hostRoutes: Record<string, string> = {
    "/v1/panel/snapshot": "/api/workspace/desktop-panel/snapshot",
    "/v1/panel/files": "/api/workspace/desktop-panel/files",
    "/v1/panel/files/delete": "/api/workspace/desktop-panel/files/delete",
    "/v1/panel/files/copy": "/api/workspace/desktop-panel/files/copy",
    "/v1/panel/exchange/promote": "/api/workspace/desktop-panel/exchange/promote",
    "/v1/panel/workspace/files": "/api/workspace/desktop-panel/workspace/files",
    "/v1/panel/workspace/delete": "/api/workspace/desktop-panel/workspace/files/delete",
    "/v1/panel/workspace/open": "/api/workspace/desktop-panel/workspace/files/open",
    "/v1/panel/import-paths": "/api/workspace/desktop-panel/import-paths",
    "/v1/panel/files/open": "/api/workspace/desktop-panel/files/open",
    "/v1/panel/capture/ask": "/api/workspace/desktop-panel/capture/ask",
    "/v1/panel/capture/translate": "/api/workspace/desktop-panel/capture/translate",
  };
  const [pathName, query = ""] = path.split("?", 2);
  const route = hostMode.value ? (hostRoutes[pathName] ? `${hostRoutes[pathName]}${query ? `?${query}` : ""}` : "") : path;
  const base = hostMode.value
    ? String(bootstrap.value.api_url || "").replace(/\/$/, "")
    : (settings.value.workerUrl || DEFAULT_WORKER_URL).replace(/\/$/, "");
  if (!route || !base) throw new Error(hostMode.value ? "主系统桌面面板连接未配置" : "Worker 地址未配置");
  const response = await fetch(`${base}${route}`, { ...init, headers });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(String(body.error || `请求失败 (${response.status})`));
  return body as Record<string, unknown>;
}
async function saveSettings() {
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("save_panel_settings", { settings: settings.value });
    // Remove the legacy plaintext browser copy after a successful migration.
    localStorage.removeItem("chaco-worker-panel-settings-v1");
    return true;
  } catch {
    // A normal browser preview has no native credential store.  Do not fall
    // back to localStorage in the actual desktop app.
    return false;
  }
}
async function ensureWorkerService() {
  if (hostMode.value || isCaptureOverlay || !settings.value.autoStartWorker) return null;
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    return await invoke<Record<string, unknown>>("ensure_worker_service", {
      workerUrl: settings.value.workerUrl || DEFAULT_WORKER_URL,
      token: settings.value.workerToken,
      autoStart: settings.value.autoStartWorker,
    });
  } catch {
    // Browser preview has no local service to supervise.
    return null;
  }
}
const endpointInfo = ref<{ addresses: string[]; last_master_seen_at: string }>({ addresses: [], last_master_seen_at: "" });
const endpointAddresses = computed(() => endpointInfo.value.addresses || []);
const primaryAddress = computed(() => {
  const rows = endpointAddresses.value;
  return rows.find((item) => item.startsWith("100.")) || rows[0] || "";
});
const masterSeen = computed(() => Boolean(endpointInfo.value.last_master_seen_at));
const masterStatusText = computed(() => {
  const at = endpointInfo.value.last_master_seen_at;
  if (!at) return "等待主系统连接";
  const diff = Date.now() - new Date(at).getTime();
  if (!Number.isFinite(diff) || diff < 0) return "已连接";
  const minutes = Math.floor(diff / 60000);
  if (minutes < 1) return "已连接 · 刚刚";
  if (minutes < 60) return `已连接 · ${minutes} 分钟前`;
  return `已连接 · ${Math.floor(minutes / 60)} 小时前`;
});

async function refreshEndpoint() {
  try {
    const result = await workerApi("/v1/panel/endpoint");
    endpointInfo.value = {
      addresses: Array.isArray(result.addresses) ? result.addresses.map(String) : [],
      last_master_seen_at: String(result.last_master_seen_at || ""),
    };
  } catch {
    // The local Worker is not running yet; keep the previous values.
  }
}

async function regenerateToken() {
  if (busy.value) return;
  busy.value = true;
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const bytes = new Uint8Array(18);
    crypto.getRandomValues(bytes);
    const token = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
    settings.value.workerToken = token;
    settings.value.masterToken = token;
    await invoke("save_panel_settings", { settings: settings.value });
    await invoke("set_worker_autostart", { enabled: false });
    await ensureWorkerService();
    notice.value = "已生成新令牌，请复制到主系统";
    triggerInteraction("success", "acknowledge", 1_100);
  } catch (error) {
    notice.value = error instanceof Error ? error.message : "生成令牌失败";
  } finally {
    busy.value = false;
  }
}

async function togglePanelAutostart() {
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("set_panel_autostart", { enabled: settings.value.panelAutostart });
    await invoke("save_panel_settings", { settings: settings.value });
  } catch (error) {
    settings.value.panelAutostart = !settings.value.panelAutostart;
    window.alert(`开机启动设置失败：${String(error)}`);
  }
}

async function toggleAutoStartWorker() {
  try {
    await saveSettings();
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("set_worker_autostart", { enabled: settings.value.autoStartWorker });
  } catch { /* browser preview */ }
  if (settings.value.autoStartWorker) {
    const started = await ensureWorkerService();
    if (started?.status === "started") await new Promise(resolve => setTimeout(resolve, 1_200));
  }
  await refresh();
}
function generateWorkerToken() {
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}
async function ensureWorkerToken() {
  if (hostMode.value) return false;
  if (settings.value.workerToken) return false;
  // A Worker refuses to start without a shared token, so the panel creates one
  // on first launch instead of leaving the user with an empty field.
  settings.value.workerToken = generateWorkerToken();
  settings.value.masterToken = settings.value.workerToken;
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("save_panel_settings", { settings: settings.value });
  } catch { /* browser preview */ }
  return true;
}
const workspaceRoot = computed(() => String(((worker.value.workspace as Record<string, unknown>) || {}).root || ""));
async function openWorkerWorkspace() {
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    if (!workspaceRoot.value) throw new Error("工作区路径还没同步，请先刷新");
    await invoke("open_shortcut_target", { path: workspaceRoot.value });
  } catch (error) {
    notice.value = error instanceof Error ? error.message : String(error);
  }
}

async function diagnoseExecutors() {
  try {
    const raw = (await workerApi("/v1/panel/executors/diagnose")) as Record<string, unknown>;
    const detected = Array.isArray(raw.detected) ? (raw.detected as Array<Record<string, unknown>>) : [];
    const found = detected.map((item) => `${item.id}: ${item.binary}`).join(" | ") || "没有探测到任何 CLI";
    const envMap = (raw.env || {}) as Record<string, string>;
    const envKeys = Object.keys(envMap).filter((key) => envMap[key]).join(", ");
    const extraDirs = Array.isArray(raw.extra_dirs) ? (raw.extra_dirs as string[]) : [];
    const pythonPath = String(raw.python || "");
    notice.value = `${found}｜python=${pythonPath}｜env=${envKeys}`;
    try { console.debug("[chaco-worker] executor diagnose", raw); } catch { /* ignore */ }
    if (!detected.length) {
      window.alert(
        `没有探测到 CLI。\n\npython: ${pythonPath}\n\n搜索目录:\n${extraDirs.join("\n")}\n\n请把这段信息发给维护者。`
      );
    }
  } catch (error) {
    notice.value = `诊断失败：${error instanceof Error ? error.message : String(error)}`;
  }
}

async function regenerateWorkerToken() {
  if (!window.confirm("重新生成令牌后，主系统那边的旧令牌会失效，需要重新填写。继续？")) return;
  settings.value.workerToken = generateWorkerToken();
  settings.value.masterToken = settings.value.workerToken;
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("save_panel_settings", { settings: settings.value });
    await invoke("set_worker_autostart", { enabled: settings.value.autoStartWorker });
  } catch { /* browser preview */ }
  await ensureWorkerService();
  await refresh();
}

async function loadSettings() {
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const saved = await invoke<Partial<Settings>>("load_panel_settings");
    settings.value = { ...settings.value, ...saved };
    const hasNativeValue = Boolean(saved.workerUrl || saved.workerToken || saved.masterUrl || saved.childId || saved.masterToken);
    if (hasNativeValue) {
      // A saved Worker endpoint is respected: a node may run the service on
      // another port (or host several Workers) and the panel must still find it.
      settings.value.workerUrl = String(saved.workerUrl || "").trim() || DEFAULT_WORKER_URL;
      settings.value.workerToken = settings.value.workerToken || settings.value.masterToken;
      settings.value.masterToken = settings.value.workerToken;
      return;
    }
    // A saved empty endpoint would leave the panel unable to reach its own
    // service (and the master system unable to probe it), so fall back to the
    // standard local endpoint instead of trusting the blank value.
    settings.value.workerUrl = String(settings.value.workerUrl || "").trim() || DEFAULT_WORKER_URL;

    // One-time migration from versions that stored tokens in WebView storage.
    const legacy = JSON.parse(localStorage.getItem("chaco-worker-panel-settings-v1") || "{}");
    if (legacy && typeof legacy === "object" && Object.keys(legacy).length) {
      settings.value = { ...settings.value, ...legacy };
      settings.value.workerUrl = String(legacy.workerUrl || "").trim() || DEFAULT_WORKER_URL;
      settings.value.workerToken = settings.value.workerToken || settings.value.masterToken;
      settings.value.masterToken = settings.value.workerToken;
      await saveSettings();
    }
  } catch {
    // Browser preview may keep its own temporary settings, but this branch is
    // never used by the native Worker desktop shell.
    try {
      const legacy = JSON.parse(localStorage.getItem("chaco-worker-panel-settings-v1") || "{}");
      if (legacy && typeof legacy === "object") settings.value = { ...settings.value, ...legacy };
    } catch { /* use defaults */ }
  }
  await ensureWorkerToken();
}
function configureAnnouncer() {
  announcer.configure({ enabled: settings.value.announcerEnabled, volume: settings.value.announcerVolume });
}
function announce(event: AnnouncerEvent) {
  if (tab.value === "voice") return;
  announcer.play(event);
}
async function saveAnnouncerPreferences() {
  configureAnnouncer();
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("save_panel_announcer_settings", { enabled: settings.value.announcerEnabled, volume: settings.value.announcerVolume });
  } catch {
    // Browser preview keeps the preference only for the current preview.
  }
}
function toggleAnnouncer() {
  settings.value.announcerEnabled = !settings.value.announcerEnabled;
  void saveAnnouncerPreferences();
  if (settings.value.announcerEnabled) announce("panel.open");
}
function formatSize(value: unknown) { const size = Number(value || 0); return size < 1024 ? `${size} B` : size < 1024 * 1024 ? `${(size / 1024).toFixed(1)} KB` : `${(size / 1024 / 1024).toFixed(1)} MB`; }
function displayTime(value: unknown) { const text = String(value || ""); return text.length >= 16 ? text.slice(5, 16) : text || "全天"; }
function shortcutKindLabel(kind: ShortcutKind) { return ({ application: "APP", folder: "DIR", file: "FILE" })[kind]; }
function toggleShortcutGroup(category: string) { collapsedShortcutGroups.value[category] = !collapsedShortcutGroups.value[category]; }
function toggleToolGroup(group: "capture" | "scratch") { collapsedToolGroups.value[group] = !collapsedToolGroups.value[group]; }
function loadScratchpad() {
  try {
    const saved = JSON.parse(localStorage.getItem(SCRATCHPAD_STORAGE_KEY) || "[]");
    if (!Array.isArray(saved)) return;
    scratchLines.value = saved
      .filter(item => item && typeof item.text === "string" && item.text.trim())
      .slice(-SCRATCHPAD_MAX_LINES)
      .map((item, index) => ({
        id: String(item.id || `legacy-${index}`),
        text: String(item.text).trim(),
        createdAt: Number(item.createdAt || Date.now()),
      }));
  } catch {
    scratchLines.value = [];
  }
}
function persistScratchpad() {
  localStorage.setItem(SCRATCHPAD_STORAGE_KEY, JSON.stringify(scratchLines.value.slice(-SCRATCHPAD_MAX_LINES)));
}
function showScratchFeedback(message: string) {
  window.clearTimeout(scratchFeedbackTimer);
  scratchFeedback.value = message;
  scratchFeedbackTimer = window.setTimeout(() => { scratchFeedback.value = ""; }, 1_100);
}
function addScratchLines() {
  const lines = scratchDraft.value
    .split(/\r?\n/)
    .map(line => line.trim())
    .filter(Boolean)
    .map((text, index) => ({ id: `${Date.now()}-${index}-${Math.random().toString(16).slice(2)}`, text: text.slice(0, 2_000), createdAt: Date.now() }));
  if (!lines.length) return;
  scratchLines.value = [...scratchLines.value, ...lines].slice(-SCRATCHPAD_MAX_LINES);
  scratchDraft.value = "";
  persistScratchpad();
  showScratchFeedback(`已暂存 ${lines.length} 行`);
}
function removeScratchLine(id: string) {
  scratchLines.value = scratchLines.value.filter(line => line.id !== id);
  persistScratchpad();
}
function clearScratchpad() {
  scratchLines.value = [];
  persistScratchpad();
  showScratchFeedback("已清空");
}
async function writeClipboard(text: string) {
  if (!text) return;
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("copy_to_clipboard", { text });
    showScratchFeedback("已复制");
    return;
  } catch { /* fall back to the WebView clipboard */ }
  try {
    await navigator.clipboard.writeText(text);
    showScratchFeedback("已复制");
  } catch {
    showScratchFeedback("复制失败，请手动选中");
  }
}
const showWorkerToken = ref(false);
const tokenCopied = ref(false);
function copyWorkerToken() {
  if (!settings.value.workerToken) return;
  void writeClipboard(settings.value.workerToken);
  tokenCopied.value = true;
  window.setTimeout(() => { tokenCopied.value = false; }, 1600);
}
function copyAllScratchLines() {
  void writeClipboard(scratchLines.value.map(line => line.text).join("\n"));
}
function setVisualSignal(signal: VisualSignal, duration = 0) {
  window.clearTimeout(visualSignalTimer);
  visualSignal.value = signal;
  if (duration > 0) visualSignalTimer = window.setTimeout(() => { visualSignal.value = "idle"; }, duration);
}
function triggerInteraction(signal: VisualSignal, action?: PersonaAction, duration = 1_500) {
  actionElapsed = 0;
  setVisualSignal(signal, duration);
  if (action) playPersonaAction(action);
}
function isTabAllowed(next: Tab) {
  if (next === "voice") return voiceAvailable.value;
  if (hostMode.value) return !workerOnlyTabs.includes(next);
  return !hostOnlyTabs.includes(next);
}
function setTab(next: Exclude<Tab, "settings">) {
  // The local main-system companion is deliberately not a Worker: it must
  // never grow a transfer, paired-Agent, or Worker-settings entry point.
  if (!isTabAllowed(next)) {
    tab.value = "schedule";
    return;
  }
  tab.value = next;
  const feedback: Record<Exclude<Tab, "settings">, [VisualSignal, PersonaAction]> = {
    schedule: ["sync", "focused"],
    tools: ["wake", "acknowledge"],
    files: ["sync", "focused"],
    transfer: ["download", "scan"],
    shortcuts: ["wake", "acknowledge"],
    agent: ["agent", "thinking"],
    voice: ["wake", "acknowledge"],
  };
  const [signal, action] = feedback[next];
  triggerInteraction(signal, action, 1_050);
  if (next === "files" && hostMode.value) void loadPanelFiles();
  if (next === "transfer") void loadWarehouse("temp/exchange");
  if (next === "agent") {
    syncAgentCliSelection();
    syncMasterRoleSelection();
    scheduleAgentPolling();
  } else {
    stopAgentPolling();
  }
}
function toggleSettings() {
  if (!isTabAllowed("settings")) return;
  if (tab.value === "settings") setTab("schedule");
  else {
    tab.value = "settings";
    triggerInteraction("wake", "focused", 900);
    void refreshEndpoint();
    window.setTimeout(() => { if (tab.value === "settings") void refreshEndpoint(); }, 2_500);
  }
}
function setCaptureMode(mode: CaptureMode) {
  captureMode.value = mode;
  captureAnswer.value = "";
  captureSource.value = "";
}
function isExpressionAction(action: PersonaAction): action is ExpressionMood {
  return action === "focused" || action === "thinking" || action === "cheerful";
}
function isAmbientExpression(action: PersonaAction): action is AmbientExpression {
  return action === "surprised" || action === "wink" || action === "puzzled" || action === "smug";
}
function nextAmbientExpression(): AmbientExpression {
  const choices: AmbientExpression[] = ["surprised", "wink", "puzzled", "smug"];
  const available = lastAmbientAction ? choices.filter(action => action !== lastAmbientAction) : choices;
  const action = available[Math.floor(Math.random() * available.length)];
  lastAmbientAction = action;
  return action;
}
function clearMotionFrame() {
  window.clearTimeout(motionFrameTimer);
  motionFrame.value = null;
}
function showMotionFrame(frame: MotionFrame, duration: number, version = personaActionVersion) {
  window.clearTimeout(motionFrameTimer);
  motionFrame.value = frame;
  if (duration <= 0) return;
  motionFrameTimer = window.setTimeout(() => {
    if (version === personaActionVersion) motionFrame.value = null;
  }, duration);
}
function finishPersonaAction(version = personaActionVersion) {
  if (version !== personaActionVersion) return;
  personaMood.value = "idle";
  expressionTransitionMood.value = null;
  clearMotionFrame();
  currentPersonaAction.value = null;
  actionRunning.value = false;
  if (!busy.value) scheduleIdleBlink();
}
function playPersonaAction(requestedAction?: PersonaAction) {
  if (actionRunning.value) return;
  const action = requestedAction || nextAmbientExpression();
  const version = ++personaActionVersion;
  window.clearTimeout(actionReleaseTimer);
  window.clearTimeout(blinkTimer);
  clearMotionFrame();
  personaMood.value = "idle";
  expressionTransitionMood.value = null;
  idleBlinkFrame.value = "open";
  actionRunning.value = true;
  currentPersonaAction.value = action;

  if (isAmbientExpression(action)) {
    const transitionMood = ambientTransitionMood[action];
    expressionTransitionMood.value = transitionMood;
    actionReleaseTimer = window.setTimeout(() => {
      if (version !== personaActionVersion) return;
      expressionTransitionMood.value = null;
      // The enclosing action timer owns the exit so the base frame cannot flash
      // between two timers scheduled for the same millisecond.
      showMotionFrame(action, 0, version);
      actionReleaseTimer = window.setTimeout(() => {
        if (version !== personaActionVersion) return;
        clearMotionFrame();
        expressionTransitionMood.value = transitionMood;
        actionReleaseTimer = window.setTimeout(() => finishPersonaAction(version), ACTION_TRANSITION_DURATION);
      }, AMBIENT_EXPRESSION_HOLD_DURATION);
    }, ACTION_TRANSITION_DURATION);
    return;
  }

  if (!isExpressionAction(action)) {
    if (action === "acknowledge") {
      window.setTimeout(() => {
        if (version === personaActionVersion && actionRunning.value && currentPersonaAction.value === "acknowledge") {
          showMotionFrame("acknowledge-nod", 820, version);
        }
      }, 170);
    }
    actionReleaseTimer = window.setTimeout(() => finishPersonaAction(version), PERSONA_ACTION_DURATION);
    return;
  }

  // The expression is never swapped in abruptly: neutral -> transition -> expression -> transition -> neutral.
  expressionTransitionMood.value = action;
  actionReleaseTimer = window.setTimeout(() => {
    if (version !== personaActionVersion) return;
    expressionTransitionMood.value = null;
    personaMood.value = action;
    const frame: Record<ExpressionMood, MotionFrame> = {
      focused: "focused-glance",
      thinking: "thinking-glance",
      cheerful: "acknowledge-nod",
    };
    window.setTimeout(() => {
      if (version === personaActionVersion && actionRunning.value && personaMood.value === action) {
        showMotionFrame(frame[action], 760, version);
      }
    }, 150);
    actionReleaseTimer = window.setTimeout(() => {
      if (version !== personaActionVersion) return;
      personaMood.value = "idle";
      expressionTransitionMood.value = action;
      actionReleaseTimer = window.setTimeout(() => finishPersonaAction(version), ACTION_TRANSITION_DURATION);
    }, ACTION_EXPRESSION_HOLD_DURATION);
  }, ACTION_TRANSITION_DURATION);
}
function startPersonaActionClock() {
  window.clearInterval(actionClockTimer);
  actionClockTimer = window.setInterval(() => {
    // Only the quiet open-eye idle state advances the shared action timer.
    // Blink frames and active expressions never compete for the same moment.
    if (busy.value || actionRunning.value || motionFrame.value || personaMood.value !== "idle" || idleBlinkFrame.value !== "open") return;
    actionElapsed += ACTION_CLOCK_STEP;
    if (actionElapsed < PERSONA_ACTION_INTERVAL) return;
    actionElapsed = 0;
    playPersonaAction();
  }, ACTION_CLOCK_STEP);
}
function scheduleIdleBlink() {
  window.clearTimeout(blinkTimer);
  const delay = IDLE_BLINK_MIN_DELAY + Math.round(Math.random() * IDLE_BLINK_SPREAD);
  blinkTimer = window.setTimeout(() => {
    if (busy.value || actionRunning.value || personaMood.value !== "idle") { scheduleIdleBlink(); return; }
    if (Math.random() < .34) {
      showMotionFrame("idle-glance", 760);
      blinkTimer = window.setTimeout(scheduleIdleBlink, 1_120);
      return;
    }
    idleBlinkFrame.value = "half";
    blinkTimer = window.setTimeout(() => {
      idleBlinkFrame.value = "closed";
      blinkTimer = window.setTimeout(() => {
        idleBlinkFrame.value = "half";
        blinkTimer = window.setTimeout(() => {
          idleBlinkFrame.value = "open";
          scheduleIdleBlink();
        }, IDLE_HALF_BLINK_DURATION);
      }, IDLE_CLOSED_BLINK_DURATION);
    }, IDLE_HALF_BLINK_DURATION);
  }, delay);
}

async function fitNativeWindow() {
  if (!expanded.value || !panelRef.value) return;
  await nextTick();
  await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
  // Expansion may have been cancelled while the DOM/layout task was queued
  // (for example when the window is dragged into the edge pocket).
  if (!expanded.value || edgeHidden.value || !panelRef.value) return;
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("set_panel_height", { height: Math.max(EXPANDED_MIN_HEIGHT, Math.ceil(panelRef.value.getBoundingClientRect().height)) });
  } catch {
    // Browser preview keeps its natural document height.
  }
}
async function resizeNativeWindow(value: boolean) {
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("set_panel_expanded", { expanded: value });
  } catch {
    // Browser preview intentionally keeps CSS-only expansion.
  }
}
async function toggleExpanded() {
  if (dockedToHost.value) return;
  expanded.value = !expanded.value;
  if (expanded.value && tab.value === "settings") tab.value = "schedule";
  triggerInteraction("wake", "acknowledge", 900);
  announce(expanded.value ? "panel.open" : "panel.close");
  await resizeNativeWindow(expanded.value);
  if (expanded.value) await fitNativeWindow();
}

async function setPanelEdgeHidden(hidden: boolean) {
  try {
    if (hidden && expanded.value) {
      expanded.value = false;
      await resizeNativeWindow(false);
    }
    if (hidden) edgeRevealArmed = false;
    else window.clearTimeout(edgeRevealArmTimer);
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("set_panel_edge_hidden", { hidden });
    edgeHidden.value = hidden;
  } catch {
    // Browser preview has no native screen edge. Keep the panel visible there.
    edgeHidden.value = false;
  }
}

function handlePanelPointerEnter() {
  if (edgeHidden.value && edgeRevealArmed) void setPanelEdgeHidden(false);
}

function handlePanelPointerLeave() {
  if (edgeHidden.value) edgeRevealArmed = true;
}

async function bindPanelEdgeEvents() {
  try {
    const { listen } = await import("@tauri-apps/api/event");
    unlistenPanelEdgeState = await listen<boolean>("panel-edge-state", async (event) => {
      const hidden = event.payload === true;
      edgeHidden.value = hidden;
      if (hidden) {
        edgeRevealArmed = false;
        window.clearTimeout(edgeRevealArmTimer);
        edgeRevealArmTimer = window.setTimeout(() => {
          if (edgeHidden.value) edgeRevealArmed = true;
        }, 380);
        if (expanded.value) {
          expanded.value = false;
          await resizeNativeWindow(false);
        }
      }
    });
  } catch {
    // Browser preview has no native window event bridge.
  }
}

async function bindPanelDockEvents() {
  try {
    const { listen } = await import("@tauri-apps/api/event");
    unlistenPanelDockState = await listen<boolean>("panel-dock-state", async (event) => {
      dockedToHost.value = event.payload === true;
      if (dockedToHost.value && expanded.value) {
        expanded.value = false;
        await resizeNativeWindow(false);
      }
    });
  } catch {
    // Browser preview is never attached to the Chaco host window.
  }
}

function trackPersonaPointer(event: PointerEvent) {
  const target = event.currentTarget as HTMLElement | null;
  if (!target) return;
  const rect = target.getBoundingClientRect();
  const x = Math.max(-1, Math.min(1, ((event.clientX - rect.left) / Math.max(rect.width, 1) - 0.5) * 2));
  const y = Math.max(-1, Math.min(1, ((event.clientY - rect.top) / Math.max(rect.height, 1) - 0.5) * 2));
  personaPointer.value = { x, y };
}
function resetPersonaPointer() { personaPointer.value = { x: 0, y: 0 }; }
function preloadPersonaFrames() {
  for (const { src: source } of Object.values(personaDisplayFrames)) {
    const image = new Image();
    image.decoding = "async";
    image.src = source;
    void image.decode().catch(() => undefined);
  }
}

function scheduleReconnect(delay?: number) {
  window.clearTimeout(reconnectTimer);
  if (hostMode.value || isCaptureOverlay) return;
  const retryDelay = delay ?? Math.min(60_000, 2_000 * (2 ** Math.min(reconnectAttempt, 5)));
  reconnectTimer = window.setTimeout(() => { void refresh(); }, retryDelay);
}
async function applyWorkerPairing() {
  if (!settings.value.masterUrl || !settings.value.workerToken) return null;
  settings.value.masterToken = settings.value.workerToken;
  const result = await workerApi("/v1/panel/auto-pair", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      master_base_url: settings.value.masterUrl,
      pairing_token: settings.value.workerToken,
    }),
  });
  return (result.master || {}) as Record<string, unknown>;
}
async function refresh(withFeedback = false) {
  if (!hostMode.value && !settings.value.workerUrl.trim()) { connected.value = false; notice.value = "未配置 Worker 地址"; return; }
  if (withFeedback) { triggerInteraction("sync", "scan", 1_700); announce("sync.start"); }
  busy.value = true;
  try {
    const snapshot = await workerApi("/v1/panel/snapshot");
    worker.value = (snapshot.worker || {}) as Record<string, unknown>;
    master.value = (snapshot.master || {}) as Record<string, unknown>;
    if (hostMode.value) void loadWorkspaceFiles();
    syncAgentCliSelection();
    scheduleAgentPolling();
    connected.value = true;
    workerAutoRecovered = false;
    // A Worker service may restart independently of the desktop shell.  The
    // desktop keeps the pairing secret in the OS vault and reapplies it once
    // it sees an unpaired fresh service.
    if (!hostMode.value && master.value.error === "master_not_configured" && settings.value.masterUrl && settings.value.workerToken) {
      try { master.value = (await applyWorkerPairing()) || master.value; }
      catch { /* refresh below reports the current link state */ }
    }
    notice.value = master.value.success === true ? "主系统数据已同步" : connectionMessage(master.value.error || "主系统等待连接");
    if (withFeedback) announce(master.value.success === true ? "sync.success" : "sync.failure");
    reconnectAttempt = master.value.success === true ? 0 : Math.min(reconnectAttempt + 1, 6);
    const link = master.value.link as Record<string, unknown> | undefined;
    scheduleReconnect(master.value.success === true ? 20_000 : Math.max(2_000, Number(link?.next_retry_in_sec || 0) * 1_000));
  } catch (error) {
    connected.value = false;
    // The panel may be the only thing running after a reboot: bring the local
    // service up once and retry instead of waiting for the backoff timer.
    if (!workerAutoRecovered && !hostMode.value && settings.value.autoStartWorker) {
      workerAutoRecovered = true;
      const started = await ensureWorkerService();
      if (started && started.status === "started") {
        await new Promise(resolve => setTimeout(resolve, 1_500));
        return refresh(withFeedback);
      }
    }
    reconnectAttempt = Math.min(reconnectAttempt + 1, 6);
    notice.value = connectionMessage(error instanceof Error ? error.message : "无法连接 Worker");
    scheduleReconnect();
    if (withFeedback) { triggerInteraction("error", "focused", 1_600); announce("sync.failure"); }
  } finally { busy.value = false; }
}
async function loadWorkspaceFiles(path = workspacePath.value) {
  try {
    const query = path ? `?path=${encodeURIComponent(path)}` : "";
    const result = await workerApi(`/v1/panel/workspace/files${query}`);
    workspaceInfo.value = result;
    workspacePath.value = String(result.path || "");
    workspaceDirs.value = Array.isArray(result.directories) ? result.directories.map(String) : [];
    workspaceFiles.value = Array.isArray(result.files) ? result.files as PanelFile[] : [];
  } catch (error) {
    workspaceDirs.value = [];
    workspaceFiles.value = [];
  }
}

function joinWorkspacePath(name: string) {
  return workspacePath.value ? `${workspacePath.value}/${name}` : name;
}

async function workspaceUp() {
  if (!workspacePath.value) return;
  const parent = workspacePath.value.includes("/") ? workspacePath.value.slice(0, workspacePath.value.lastIndexOf("/")) : "";
  await loadWorkspaceFiles(parent);
}

async function openWarehouseFile(file: PanelFile) {
  try {
    await workerApi("/v1/panel/files/open", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: file.path }) });
  } catch (error) { notice.value = error instanceof Error ? error.message : "打开失败"; }
}

async function deleteWarehouseFile(file: PanelFile) {
  if (!window.confirm(`删除 ${file.name}？会进入回收站。`)) return;
  try {
    await workerApi("/v1/panel/files/delete", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ paths: [file.path] }) });
    notice.value = `已删除：${file.name}`;
    await loadPanelFiles();
  } catch (error) { notice.value = error instanceof Error ? error.message : "删除失败"; }
}

async function copyPanelFile(file: PanelFile, target: "exchange" | "workspace") {
  try {
    const result = await workerApi("/v1/panel/files/copy", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: file.path, target }) });
    notice.value = target === "exchange" ? `已复制到交换区：${String(result.path || file.name)}` : `已复制到工作区：${String(result.name || file.name)}`;
    if (target === "workspace") await loadWorkspaceFiles();
  } catch (error) { notice.value = error instanceof Error ? error.message : "复制失败"; }
}

async function promoteExchangeFile(file: PanelFile) {
  try {
    const result = await workerApi("/v1/panel/exchange/promote", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: file.path }),
    });
    notice.value = `已入库：${String(result.to || result.name || file.name)}`;
    await loadPanelFiles(panelFilePath.value);
  } catch (error) {
    notice.value = error instanceof Error ? error.message : "入库失败";
  }
}

async function openWorkspaceFile(file: PanelFile) {
  try {
    await workerApi("/v1/panel/workspace/open", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: file.path }) });
  } catch (error) { notice.value = error instanceof Error ? error.message : "打开失败"; }
}

async function deleteWorkspaceFile(file: PanelFile) {
  if (!window.confirm(`删除 ${file.name}？会移入工作区 .chaco-trash。`)) return;
  try {
    await workerApi("/v1/panel/workspace/delete", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ paths: [file.path] }) });
    notice.value = `已删除：${file.name}`;
    await loadWorkspaceFiles();
  } catch (error) { notice.value = error instanceof Error ? error.message : "删除失败"; }
}

async function loadPanelFiles(path = panelFilePath.value) {
  if (!hostMode.value || busy.value) return;
  busy.value = true;
  try {
    const query = path ? `?path=${encodeURIComponent(path)}` : "?scope=all";
    const result = await workerApi(`/v1/panel/files${query}`);
    panelFilePath.value = String(result.path || path || "");
    panelFileDirs.value = Array.isArray(result.directories) ? result.directories as string[] : [];
    panelFiles.value = Array.isArray(result.files) ? result.files as PanelFile[] : [];
    notice.value = `${panelFilePath.value || "仓库根"} · ${panelFileDirs.value.length} 个文件夹 · ${panelFiles.value.length} 个文件`;
  } catch (error) {
    notice.value = error instanceof Error ? error.message : "无法读取文件仓库";
    triggerInteraction("error", "focused", 1_500);
  } finally { busy.value = false; }
}
function joinPanelPath(name: string) {
  const base = String(panelFilePath.value || "").replace(/\/+$/, "");
  return base ? `${base}/${name}` : name;
}
function goPanelParent() {
  const base = String(panelFilePath.value || "").replace(/\/+$/, "");
  if (!base) return;
  const parent = base.includes("/") ? base.slice(0, base.lastIndexOf("/")) : "";
  loadPanelFiles(parent);
}
function panelFileGlyph(file: PanelFile) {
  const name = String(file?.name || "").toLowerCase();
  const ext = name.includes(".") ? name.slice(name.lastIndexOf(".") + 1) : "";
  if (["png", "jpg", "jpeg", "webp", "bmp", "gif", "tif", "tiff", "svg"].includes(ext)) return "🖼";
  if (["pdf"].includes(ext)) return "📕";
  if (["doc", "docx", "rtf"].includes(ext)) return "📄";
  if (["xls", "xlsx", "csv"].includes(ext)) return "📊";
  if (["ppt", "pptx"].includes(ext)) return "📽";
  if (["md", "markdown", "txt"].includes(ext)) return "📝";
  if (["zip", "rar", "7z"].includes(ext)) return "🗜";
  if (["py", "js", "ts", "vue", "json", "yaml", "yml", "html", "css", "java", "go", "rs", "sh"].includes(ext)) return "⌘";
  return "📄";
}
async function openPanelFile(file: PanelFile) {
  if (!hostMode.value || busy.value) return;
  announce("file.open");
  busy.value = true;
  try {
    const result = await workerApi("/v1/panel/files/open", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: file.path }) });
    notice.value = result.success === true ? `已打开：${file.name}` : String(result.error || "无法打开文件");
    triggerInteraction(result.success === true ? "success" : "error", result.success === true ? "acknowledge" : "focused", 1_100);
  } catch (error) {
    notice.value = error instanceof Error ? error.message : "无法打开文件";
    triggerInteraction("error", "focused", 1_500);
  } finally { busy.value = false; }
}
async function openWorkspaceManager() {
  if (!hostMode.value) return;
  try {
    const base = String(bootstrap.value.api_url || "").replace(/\/$/, "");
    const url = new URL("/workspace", `${base}/`);
    url.searchParams.set("scope", panelFileScope.value);
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("open_web_url", { url: url.toString() });
  } catch (error) {
    notice.value = error instanceof Error ? error.message : "无法打开文件管理器";
  }
}
async function connect() {
  triggerInteraction("sync", "scan", 1_700);
  announce("pairing.start");
  if (!await saveSettings()) {
    notice.value = "无法写入系统凭据存储，连接配置未保存";
    triggerInteraction("error", "focused", 1_600);
    return;
  }
  busy.value = true;
  try {
    master.value = (await applyWorkerPairing()) || {};
    tab.value = "schedule";
  } catch (error) { notice.value = connectionMessage(error instanceof Error ? error.message : "保存连接配置失败"); triggerInteraction("error", "focused", 1_600); }
  finally { busy.value = false; }
  await refresh();
  if (connected.value) { triggerInteraction("success", "acknowledge", 1_100); announce("pairing.success"); }
}
async function uploadToMaster(event: Event) {
  const file = (event.target as HTMLInputElement)?.files?.[0]; if (!file) return;
  triggerInteraction("upload", "scan", 2_400);
  announce("transfer.upload.start");
  busy.value = true;
  try { const form = new FormData(); form.append("file", file); const result = await workerApi("/v1/panel/upload", { method: "POST", body: form }); notice.value = `已提交主系统仓库审核：${String(result.host_temp_rel || file.name)}`; triggerInteraction("success", "acknowledge", 1_100); announce("transfer.upload.success"); }
  catch (error) { notice.value = error instanceof Error ? error.message : "上传失败"; triggerInteraction("error", "focused", 1_600); announce("operation.failed"); }
  finally { if (uploadInput.value) uploadInput.value.value = ""; busy.value = false; }
}
async function loadWarehouse(path = "") {
  try {
    const query = path ? `?path=${encodeURIComponent(path)}` : "";
    const result = await workerApi(`/v1/panel/files${query}`);
    warehousePath.value = String(result.path || "");
    warehouseDirs.value = Array.isArray(result.directories) ? result.directories.map(String) : [];
    warehouseFiles.value = Array.isArray(result.files) ? result.files as Array<Record<string, unknown>> : [];
  } catch (error) {
    notice.value = error instanceof Error ? error.message : "读取文件仓库失败";
    announce("operation.failed");
  }
}

function joinWarehousePath(name: string) {
  return warehousePath.value ? `${warehousePath.value}/${name}` : name;
}

function isExchangePath(path: unknown) {
  return String(path || "").startsWith("temp/exchange/");
}

async function warehouseUp() {
  if (!warehousePath.value || warehousePath.value === "temp/exchange") return;
  const parent = warehousePath.value.includes("/") ? warehousePath.value.slice(0, warehousePath.value.lastIndexOf("/")) : "";
  await loadWarehouse(parent.startsWith("temp/exchange") ? parent : "temp/exchange");
}

async function downloadExchangeFile(file: Record<string, unknown>) {
  const path = String(file.path || "");
  if (!path || exchangeDownloading.value) return;
  const password = window.prompt("请输入主系统登录密码以下载此文件") || "";
  if (!password) {
    notice.value = "已取消下载";
    return;
  }
  exchangeDownloading.value = path;
  triggerInteraction("download", "scan", 2_400);
  announce("transfer.download.start");
  try {
    const result = await workerApi("/v1/panel/exchange/download", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path, password }),
    });
    notice.value = `已下载到存储区：${String(result.path || result.name || "")}`;
    triggerInteraction("success", "acknowledge", 1_100);
    announce("transfer.download.success");
  } catch (error) {
    notice.value = error instanceof Error ? error.message : "下载交换区文件失败";
    triggerInteraction("error", "focused", 1_600);
    announce("operation.failed");
  } finally {
    exchangeDownloading.value = "";
  }
}

function executorLabel(job: Record<string, unknown>) {
  const meta = job.meta && typeof job.meta === "object" ? job.meta as Record<string, unknown> : {};
  const cli = String(meta.cli_id || "").trim();
  const origin = String(meta.origin || "").trim();
  if (cli) return origin === "master_job" ? `${cli} · 主系统签发` : `${cli} · 本机`;
  return origin === "master_job" ? "主系统签发" : "本机";
}
function jobStatusText(status: unknown) {
  return ({ queued: "排队", running: "执行中", succeeded: "完成", failed: "失败", cancelled: "已取消" } as Record<string, string>)[String(status || "")] || String(status || "");
}
function toggleAgentJob(runId: string) {
  agentJobOpen.value[runId] = !agentJobOpen.value[runId];
}
function runningJobs() {
  return jobs.value.filter(job => job.status === "running" || job.status === "queued");
}
function toggleAgentGroup(group: "cli" | "roles") {
  agentGroupsOpen.value[group] = !agentGroupsOpen.value[group];
}

function syncMasterRoleSelection() {
  if (!masterRoles.value.some((item) => item.id === selectedMasterRoleId.value)) {
    selectedMasterRoleId.value = masterRoles.value[0]?.id || "";
  }
}

async function sendMasterRoleMessage() {
  const roleId = String(selectedMasterRoleId.value || "").trim();
  const message = roleMessage.value.trim();
  if (!roleId || !message || roleSending.value) return;
  roleSending.value = true;
  try {
    const result = await workerApi(`/v1/panel/master/roles/${encodeURIComponent(roleId)}/messages`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message }),
    });
    const run = result.run as Record<string, unknown> | undefined;
    notice.value = `已发给 ${activeMasterRole.value?.name || roleId}${run?.run_id ? ` · ${String(run.run_id)}` : ""}`;
    roleMessage.value = "";
    announce("agent.terminal");
  } catch (error) {
    notice.value = error instanceof Error ? error.message : "发送给角色失败";
    announce("operation.failed");
  } finally {
    roleSending.value = false;
  }
}

watch(masterRoles, syncMasterRoleSelection, { immediate: true });

function syncAgentCliSelection() {
  // Keep the run box on a CLI that still exists on this device.
  const ids = executableAgents.value.map(agent => agent.id);
  if (!ids.length) { agentCli.value = ""; return; }
  if (!ids.includes(agentCli.value)) {
    agentCli.value = ids.includes(defaultCli.value) ? defaultCli.value : ids[0];
  }
}
function stopAgentPolling() {
  window.clearTimeout(agentPollTimer);
  agentPollTimer = undefined;
}
function scheduleAgentPolling() {
  stopAgentPolling();
  if (!expanded.value || tab.value !== "agent") return;
  if (!runningJobs().length) return;
  agentPollTimer = window.setTimeout(async () => {
    if (agentPolling) return;
    agentPolling = true;
    try { await refresh(); } finally { agentPolling = false; }
    scheduleAgentPolling();
  }, 2_500);
}
async function setDefaultExecutor(agent: LocalAgent) {
  if (agent.default) return;
  try {
    const result = await workerApi("/v1/panel/executors/default", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cli_id: agent.id }),
    });
    worker.value = { ...worker.value, agents: result.agents || worker.value.agents, default_cli: result.default_cli || agent.id };
    agentCli.value = agent.id;
    notice.value = `默认执行器：${agent.name}`;
    triggerInteraction("success", "acknowledge", 1_000);
  } catch (error) {
    notice.value = error instanceof Error ? error.message : "无法保存默认执行器";
    triggerInteraction("error", "focused", 1_500);
  }
}
async function openExecutorTerminal(agent: LocalAgent) {
  triggerInteraction("agent", "thinking", 1_500);
  announce("agent.terminal");
  try {
    await workerApi("/v1/panel/executors/terminal", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cli_id: agent.id }),
    });
    notice.value = `已打开 ${agent.name} 终端`;
    triggerInteraction("success", "acknowledge", 1_000);
  } catch (error) {
    notice.value = error instanceof Error ? error.message : "无法打开终端";
    triggerInteraction("error", "focused", 1_500);
  }
}
async function toggleMasterCli() {
  const enabled = !masterCliAllowed.value;
  try {
    const result = await workerApi("/v1/panel/executors/master-cli", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled }),
    });
    worker.value = { ...worker.value, allow_master_cli: result.allow_master_cli === true };
    notice.value = enabled ? "已允许主系统签发任务调用本机 CLI" : "已关闭主系统调用本机 CLI";
    announce(enabled ? "sync.success" : "sync.failure");
  } catch (error) {
    notice.value = error instanceof Error ? error.message : "无法更新授权";
    triggerInteraction("error", "focused", 1_500);
  }
}
async function runLocalAgent() {
  const goal = agentGoal.value.trim();
  if (!goal || !agentCli.value || busy.value) return;
  triggerInteraction("agent", "thinking", 1_700);
  announce("agent.terminal");
  busy.value = true;
  try {
    const result = await workerApi("/v1/panel/agents/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cli_id: agentCli.value, goal }),
    });
    agentGoal.value = "";
    const run = (result.run || {}) as Record<string, unknown>;
    notice.value = `已在 ${agentCli.value} 上派发：${String(run.run_id || "")}`;
    triggerInteraction("success", "acknowledge", 1_000);
    await refresh();
  } catch (error) {
    notice.value = error instanceof Error ? error.message : "无法派发本机任务";
    triggerInteraction("error", "focused", 1_600);
    announce("operation.failed");
  } finally {
    busy.value = false;
  }
}
async function captureDesktop() {
  triggerInteraction("sync", "scan", 1_400);
  announce("capture.start");
  busy.value = true;
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    pendingCaptureMode.value = captureMode.value;
    capturePrompt.value = "";
    captureAnswer.value = "";
    captureSource.value = "";
    notice.value = "拖拽框选区域，按 Esc 取消";
    await invoke("begin_region_capture");
  } catch (error) {
    pendingCaptureMode.value = null;
    notice.value = error instanceof Error ? error.message : "无法截取桌面";
    triggerInteraction("error", "focused", 1_600);
  } finally { busy.value = false; }
}

async function bindRegionCaptureEvents() {
  try {
    const { listen } = await import("@tauri-apps/api/event");
    unlistenRegionCaptured = await listen<{ image?: string }>("desktop-region-captured", async (event) => {
      if (isCaptureOverlay) return;
      const image = String(event.payload?.image || "");
      const mode = pendingCaptureMode.value;
      pendingCaptureMode.value = null;
      if (!image || !mode) return;
      captureImage.value = image;
      captureMode.value = mode;
      notice.value = mode === "ask" ? "已截取框选区域，输入问题后发送" : "框选区域已提交 OCR 与翻译";
      if (mode === "translate") await translateCapture();
    });
    unlistenRegionFailed = await listen<{ error?: string }>("desktop-region-capture-failed", (event) => {
      if (isCaptureOverlay) return;
      pendingCaptureMode.value = null;
      notice.value = String(event.payload?.error || "框选截图失败");
      triggerInteraction("error", "focused", 1_600);
    });
    unlistenRegionCancelled = await listen("desktop-region-capture-cancelled", () => {
      if (isCaptureOverlay) return;
      pendingCaptureMode.value = null;
      notice.value = "已取消框选截图";
    });
  } catch {
    // Browser preview has no native cross-window event bridge.
  }
}

function regionPoint(event: PointerEvent): RegionPoint {
  const root = event.currentTarget as HTMLElement;
  const bounds = root.getBoundingClientRect();
  return { x: event.clientX - bounds.left, y: event.clientY - bounds.top };
}
function beginRegionSelection(event: PointerEvent) {
  if (regionBusy.value) return;
  regionOverlayError.value = "";
  regionStart.value = regionPoint(event);
  regionCurrent.value = regionStart.value;
  (event.currentTarget as HTMLElement).setPointerCapture?.(event.pointerId);
}
function updateRegionSelection(event: PointerEvent) {
  if (regionStart.value && !regionBusy.value) regionCurrent.value = regionPoint(event);
}
async function finishRegionSelection(event: PointerEvent) {
  if (!regionStart.value || regionBusy.value) return;
  regionCurrent.value = regionPoint(event);
  const selection = regionSelection.value;
  if (!selection || selection.width < 8 || selection.height < 8) {
    regionOverlayError.value = "请拖拽出一个有效区域";
    regionStart.value = null;
    regionCurrent.value = null;
    return;
  }
  regionBusy.value = true;
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const image = await invoke<string>("capture_selected_region_png", {
      x: selection.left,
      y: selection.top,
      width: selection.width,
      height: selection.height,
      scale: window.devicePixelRatio || 1,
    });
    const { emit } = await import("@tauri-apps/api/event");
    await emit("desktop-region-captured", { image });
    await invoke("finish_region_capture");
  } catch (error) {
    const message = error instanceof Error ? error.message : "框选截图失败";
    try {
      const { emit } = await import("@tauri-apps/api/event");
      await emit("desktop-region-capture-failed", { error: message });
      const { invoke } = await import("@tauri-apps/api/core");
      await invoke("finish_region_capture");
    } catch { regionOverlayError.value = message; }
  } finally { regionBusy.value = false; }
}
async function cancelRegionCapture() {
  try {
    const { emit } = await import("@tauri-apps/api/event");
    await emit("desktop-region-capture-cancelled");
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("finish_region_capture");
  } catch { /* no native window to restore in browser preview */ }
}
function prepareRegionCaptureOverlay() {
  const handleKey = (event: KeyboardEvent) => { if (event.key === "Escape") void cancelRegionCapture(); };
  window.addEventListener("keydown", handleKey);
  removeRegionKeyListener = () => window.removeEventListener("keydown", handleKey);
}
async function captureForm() {
  if (!captureImage.value) throw new Error("没有可用截图");
  const response = await fetch(captureImage.value);
  const image = await response.blob();
  const form = new FormData();
  form.append("image", image, "desktop-capture.png");
  return form;
}
async function askCapture() {
  if (!captureImage.value || busy.value) return;
  triggerInteraction("agent", "thinking", 1_900);
  announce("capture.ask");
  busy.value = true;
  try {
    const form = await captureForm();
    form.append("prompt", capturePrompt.value.trim());
    const result = await workerApi("/v1/panel/capture/ask", { method: "POST", body: form });
    captureAnswer.value = String(result.answer || result.error || "没有收到回答");
    notice.value = result.success === true ? "问图完成" : captureAnswer.value;
    triggerInteraction(result.success === true ? "success" : "error", result.success === true ? "acknowledge" : "focused", 1_200);
    announce(result.success === true ? "capture.success" : "operation.failed");
  } catch (error) {
    captureAnswer.value = error instanceof Error ? error.message : "截图问图失败";
    notice.value = captureAnswer.value;
    triggerInteraction("error", "focused", 1_600);
  } finally { busy.value = false; }
}
async function translateCapture() {
  if (!captureImage.value || busy.value) return;
  triggerInteraction("agent", "thinking", 2_200);
  announce("capture.translate");
  busy.value = true;
  try {
    const form = await captureForm();
    form.append("target_language", captureTargetLanguage.value);
    const result = await workerApi("/v1/panel/capture/translate", { method: "POST", body: form });
    captureSource.value = String(result.source || "");
    captureAnswer.value = String(result.translation || result.error || "没有收到译文");
    notice.value = result.success === true ? "图片翻译完成" : captureAnswer.value;
    triggerInteraction(result.success === true ? "success" : "error", result.success === true ? "acknowledge" : "focused", 1_200);
    announce(result.success === true ? "capture.success" : "operation.failed");
  } catch (error) {
    captureAnswer.value = error instanceof Error ? error.message : "图片翻译失败";
    notice.value = captureAnswer.value;
    triggerInteraction("error", "focused", 1_600);
  } finally { busy.value = false; }
}

async function loadShortcuts() {
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    shortcuts.value = await invoke<ShortcutStore>("list_shortcuts");
  } catch {
    // The browser preview has no native filesystem shortcut bridge.
  }
}
async function addShortcutPaths(paths: string[], category?: string) {
  if (!paths.length) return;
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    shortcuts.value = await invoke<ShortcutStore>("add_shortcut_paths", { paths, category: category || null });
    notice.value = category ? `已加入「${category}」：${paths.length} 个快捷入口` : `已绑定 ${paths.length} 个快捷入口`;
    announce("shortcut.add");
  } catch (error) { notice.value = error instanceof Error ? error.message : "无法记录快捷入口"; announce("operation.failed"); }
}
async function addShortcutPath() {
  const path = shortcutPathDraft.value.trim();
  if (path) {
    await addShortcutPaths([path]);
    shortcutPathDraft.value = "";
    return;
  }
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const paths = await invoke<string[] | null>("choose_shortcut_paths");
    if (paths?.length) await addShortcutPaths(paths);
  } catch (error) { notice.value = error instanceof Error ? error.message : "无法打开文件选择器"; }
}
async function createShortcutCategory() {
  const category = shortcutCategoryDraft.value.trim();
  if (!category) return;
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    shortcuts.value = await invoke<ShortcutStore>("create_shortcut_category", { category });
    shortcutCategoryDraft.value = "";
    showShortcutCategoryDialog.value = false;
    notice.value = `已新建分类：${category}`;
  } catch (error) { notice.value = error instanceof Error ? error.message : "无法创建分类"; }
}
async function setShortcutCategory(item: Shortcut, category: string) {
  if (item.category === category) return;
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    shortcuts.value = await invoke<ShortcutStore>("set_shortcut_category", { shortcutId: item.id, category });
    notice.value = `已移动「${item.name}」至「${category}」`;
  } catch (error) { notice.value = error instanceof Error ? error.message : "无法调整分类"; }
}
async function removeShortcut(item: Shortcut) {
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    shortcuts.value = await invoke<ShortcutStore>("remove_shortcut", { shortcutId: item.id });
    notice.value = `已移除：${item.name}`;
    announce("shortcut.remove");
  } catch (error) { notice.value = error instanceof Error ? error.message : "无法移除快捷入口"; announce("operation.failed"); }
}
async function openShortcut(item: Shortcut) {
  if (!item.exists) { notice.value = "目标已不存在或已移动，请移除后重新添加。"; return; }
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    await invoke("open_shortcut_target", { path: item.path });
    announce("shortcut.open");
  } catch (error) { notice.value = error instanceof Error ? error.message : "无法打开目标位置"; announce("operation.failed"); }
}
function categoryAtDropPosition(position: { x: number; y: number }) {
  const scale = window.devicePixelRatio || 1;
  const elements = document.elementsFromPoint(position.x / scale, position.y / scale);
  const categoryElement = elements.find((element): element is HTMLElement => element instanceof HTMLElement && Boolean(element.dataset.shortcutCategory));
  return categoryElement?.dataset.shortcutCategory;
}
function handleBrowserDrop(event: DragEvent, category?: string) {
  draggingShortcuts.value = false;
  dropShortcutCategory.value = null;
  if (event.dataTransfer?.files.length) notice.value = category ? `浏览器预览不读取本机路径；请在桌面版中拖入「${category}」。` : "浏览器预览不读取本机路径；请在桌面版中直接拖入图标。";
}
function startShortcutDrag(event: DragEvent, item: Shortcut) {
  draggedShortcut.value = item;
  dropShortcutCategory.value = item.category;
  event.dataTransfer?.setData("text/plain", item.id);
  if (event.dataTransfer) event.dataTransfer.effectAllowed = "move";
}
function endShortcutDrag() {
  draggedShortcut.value = null;
  dropShortcutCategory.value = null;
}
function markShortcutDropTarget(category: string) {
  if (draggedShortcut.value) dropShortcutCategory.value = category;
  else draggingShortcuts.value = true;
}
async function handleShortcutGroupDrop(event: DragEvent, category: string) {
  event.preventDefault();
  const item = draggedShortcut.value;
  endShortcutDrag();
  if (item) { await setShortcutCategory(item, category); return; }
  handleBrowserDrop(event, category);
}
async function importDroppedToSupervisor(paths: string[]) {
  if (!paths.length || busy.value) return;
  triggerInteraction("upload", "scan", 2_400);
  announce("transfer.upload.start");
  busy.value = true;
  try {
    const result = await workerApi("/v1/panel/import-paths", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ paths }),
    });
    const copied = Array.isArray(result.copied) ? result.copied as Array<Record<string, unknown>> : [];
    const skipped = Array.isArray(result.skipped) ? result.skipped as Array<Record<string, unknown>> : [];
    notice.value = copied.length
      ? `已收到 ${copied.length} 个文件 → 主管目录${skipped.length ? `（${skipped.length} 个跳过）` : ""}`
      : "没有可导入的文件";
    triggerInteraction(copied.length ? "success" : "error", copied.length ? "acknowledge" : "focused", 1_600);
    announce(copied.length ? "transfer.upload.success" : "operation.failed");
    if (copied.length) {
      tab.value = "files";
      if (!expanded.value) await toggleExpanded();
      await loadPanelFiles(String(result.browse_path || "supervisor/materials/inbox/panel"));
    }
  } catch (error) {
    notice.value = error instanceof Error ? error.message : "导入文件失败";
    triggerInteraction("error", "focused", 1_600);
    announce("operation.failed");
  } finally {
    busy.value = false;
  }
}

async function bindNativeDrops() {
  try {
    const { getCurrentWindow } = await import("@tauri-apps/api/window");
    unlistenDrop = await getCurrentWindow().onDragDropEvent(async (event) => {
      if (event.payload.type === "enter" || event.payload.type === "over") {
        draggingShortcuts.value = true;
        dropShortcutCategory.value = categoryAtDropPosition(event.payload.position) || null;
      }
      if (event.payload.type === "leave") {
        draggingShortcuts.value = false;
        dropShortcutCategory.value = null;
      }
      if (event.payload.type === "drop") {
        if (hostMode.value) {
          // Main-system mode: a drop is a file hand-off to the supervisor
          // workspace (the only writable drop target in this mode).
          draggingShortcuts.value = false;
          dropShortcutCategory.value = null;
          await importDroppedToSupervisor(event.payload.paths);
          return;
        }
        const category = categoryAtDropPosition(event.payload.position);
        draggingShortcuts.value = false;
        dropShortcutCategory.value = null;
        tab.value = "shortcuts";
        if (!expanded.value) await toggleExpanded();
        await addShortcutPaths(event.payload.paths, category);
      }
    });
  } catch {
    // Expected when the panel is rendered by a normal browser.
  }
}

async function initializePanel() {
  try {
    const { invoke } = await import("@tauri-apps/api/core");
    const result = await invoke<PanelBootstrap>("panel_bootstrap");
    bootstrap.value = result || {};
    dockedToHost.value = result?.docked === true;
  } catch {
    // Browser preview has no native bootstrap bridge and behaves as Worker UI.
  }
  await loadSettings();
  configureAnnouncer();
  void announcer.loadAudioManifest().then(() => announcer.preload());
  if (hostMode.value) {
    notice.value = "主系统面板准备中";
    await refresh();
    void loadWorkspaceFiles();
    return;
  }
  // Start the local service when the panel is the only thing running, then
  // reconnect.  A service the owner started manually is detected and reused.
  const started = await ensureWorkerService();
  if (started && started.status === "started") await new Promise(resolve => setTimeout(resolve, 1_200));
  // A Worker service can restart independently of its floating shell. Reapply
  // paired values (never a model profile) before the first refresh.  An empty
  // Worker token is valid only for an explicitly opted-in local development
  // Worker; production Workers reject it themselves.
  if (settings.value.masterUrl && settings.value.workerToken) void connect();
  else void refresh();
}
onMounted(() => {
  document.title = hostMode.value ? "Chaco 主系统面板" : "Chaco Worker";
  if (isCaptureOverlay) {
    prepareRegionCaptureOverlay();
    return;
  }
  void initializePanel();
  void bindRegionCaptureEvents();
  void bindPanelEdgeEvents();
  void bindPanelDockEvents();
  void loadShortcuts();
  void bindNativeDrops();
  loadScratchpad();
  preloadPersonaFrames();
  startPersonaActionClock();
  scheduleIdleBlink();
});
onBeforeUnmount(() => { stopAgentPolling(); unlistenDrop?.(); unlistenRegionCaptured?.(); unlistenRegionFailed?.(); unlistenRegionCancelled?.(); unlistenPanelEdgeState?.(); unlistenPanelDockState?.(); removeRegionKeyListener?.(); window.clearInterval(actionClockTimer); window.clearTimeout(actionReleaseTimer); window.clearTimeout(blinkTimer); window.clearTimeout(visualSignalTimer); window.clearTimeout(motionFrameTimer); window.clearTimeout(edgeRevealArmTimer); window.clearTimeout(reconnectTimer); window.clearTimeout(scratchFeedbackTimer); announcer.stop(); });
watch([tab, notice], () => { if (!isCaptureOverlay) void fitNativeWindow(); }, { flush: "post" });
</script>

<template>
  <main v-if="isCaptureOverlay" class="region-capture-overlay" @pointerdown.left="beginRegionSelection" @pointermove="updateRegionSelection" @pointerup.left="finishRegionSelection">
    <p class="region-capture-hint">拖拽框选截图区域 <kbd>Esc</kbd> 取消</p>
    <div v-if="regionSelection" class="region-capture-selection" :style="{ left: `${regionSelection.left}px`, top: `${regionSelection.top}px`, width: `${regionSelection.width}px`, height: `${regionSelection.height}px` }">
      <span>{{ Math.round(regionSelection.width) }} × {{ Math.round(regionSelection.height) }}</span>
    </div>
    <p v-if="regionOverlayError" class="region-capture-error">{{ regionOverlayError }}</p>
  </main>
  <main v-else ref="panelRef" class="panel" :class="{ expanded, 'edge-hidden': edgeHidden }" @pointerenter="handlePanelPointerEnter" @pointerleave="handlePanelPointerLeave">
    <button v-if="edgeHidden" class="edge-reveal-rail" title="展开 Worker 面板" aria-label="展开 Worker 面板" @click="setPanelEdgeHidden(false)"><span></span></button>
    <section class="ornament">
      <div class="live2d-stage" aria-label="未来 Live2D 角色展示区" @mousedown.left="startDragging" @pointermove="trackPersonaPointer" @pointerleave="resetPersonaPointer">
        <div class="call-screen" :class="[`mood-${personaMood}`, `signal-${visualSignal}`, currentPersonaAction ? `action-${currentPersonaAction}` : '', { busy }]" :style="callScreenStyle" aria-hidden="true">
          <div class="scan-ring ring-one"></div><div class="scan-ring ring-two"></div>
          <span class="screen-pulse"></span><span class="data-stream stream-one"></span><span class="data-stream stream-two"></span><span class="signal-wave"><i></i><i></i><i></i><i></i></span>
          <div class="persona-viewport">
            <div class="persona-rig" :style="personaRigStyle">
              <img
                v-for="(frame, frameId) in personaDisplayFrames"
                :key="frameId"
                class="worker-persona unified-frame"
                :class="[frame.className, { active: activePersonaFrame === frameId }]"
                :src="frame.src"
                alt=""
                aria-hidden="true"
                draggable="false"
              />
            </div>
          </div>
          <span class="scan-sweep"></span>
          <span class="call-indicator" :class="[`mood-${personaMood}`, currentPersonaAction ? `action-${currentPersonaAction}` : '']"></span>
        </div>
      </div>
      <button v-if="!dockedToHost" class="orb-toggle expand-toggle" :class="{ active: expanded }" :aria-expanded="expanded" :title="expanded ? '收起选项' : '展开选项'" :aria-label="expanded ? '收起选项' : '展开选项'" @click="toggleExpanded">
        <i>{{ expanded ? "⌃" : "⌄" }}</i>
      </button>
    </section>

      <section v-if="expanded" class="info-console">
        <div class="console-head">
          <span>OPTIONS // {{ tabLabel }}</span>
          <div class="console-actions">
            <button class="icon-button" :disabled="busy" title="同步" aria-label="同步" @click="refresh(true)">↻</button>
             <button class="icon-button announcer-toggle" :class="{ active: settings.announcerEnabled }" :title="settings.announcerEnabled ? '关闭操作播报' : '开启操作播报'" :aria-label="settings.announcerEnabled ? '关闭操作播报' : '开启操作播报'" @click="toggleAnnouncer">◖</button>
            <button v-if="!hostMode" class="icon-button" :class="{ active: tab === 'settings' }" title="设置" aria-label="设置" @click="toggleSettings">⚙</button>
          </div>
        </div>
        <div v-if="tab === 'settings'" class="settings">
          <div class="settings-row">
            <span class="settings-label">访问令牌</span>
            <code class="settings-token" :title="settings.workerToken || '尚未生成'">{{ settings.workerToken || "尚未生成" }}</code>
            <button class="icon-button" type="button" :disabled="busy" title="生成新令牌" aria-label="生成新令牌" @click="regenerateToken">⟳</button>
            <button class="icon-button" type="button" :disabled="!settings.workerToken" title="复制令牌" aria-label="复制令牌" @click="copyWorkerToken">{{ tokenCopied ? '✓' : '⧉' }}</button>
          </div>
          <div class="settings-row">
            <span class="settings-label">主系统</span>
            <span class="settings-value" :class="{ connected: masterSeen }">{{ masterStatusText }}</span>
          </div>
          <div class="announcer-settings">
            <label><input v-model="settings.announcerEnabled" type="checkbox" @change="saveAnnouncerPreferences" /> OPERATION ANNOUNCER</label>
            <input v-model.number="settings.announcerVolume" type="range" min="0" max="1" step="0.05" :disabled="!settings.announcerEnabled" aria-label="播报音量" @change="saveAnnouncerPreferences" />
          </div>
          <div class="token-row">
            <button class="icon-button" type="button" title="在资源管理器中打开工作区" aria-label="打开工作区" @click="openWorkerWorkspace">▤</button>
            <span class="ws-path" :title="workspaceRoot">{{ workspaceRoot || '工作区路径未同步' }}</span>
          </div>
          <label class="service-settings"><input v-model="settings.autoStartWorker" type="checkbox" @change="toggleAutoStartWorker" /> 自动启动本机 Worker</label>
          <label class="service-settings"><input v-model="settings.panelAutostart" type="checkbox" @change="togglePanelAutostart" /> 开机启动面板</label>
        </div>

        <div v-else class="option-body">
          <nav aria-label="桌面面板选项">
            <button :class="{ active: tab === 'schedule' }" title="日程" aria-label="日程" @click="setTab('schedule')">◷</button>
            <button v-if="hostMode" :class="{ active: tab === 'files' }" title="文件仓库" aria-label="文件仓库" @click="setTab('files')">▤</button>
            <button v-if="!hostMode" :class="{ active: tab === 'transfer' }" title="传输" aria-label="传输" @click="setTab('transfer')">⇄</button>
            <button :class="{ active: tab === 'shortcuts' }" title="快捷入口" aria-label="快捷入口" @click="setTab('shortcuts')">⌘</button>
            <button v-if="!hostMode" :class="{ active: tab === 'agent' }" title="Agent" aria-label="Agent" @click="setTab('agent')">✦</button>
            <button v-if="voiceAvailable" :class="{ active: tab === 'voice' }" title="语音对话" aria-label="语音对话" @click="setTab('voice')">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true">
                <rect x="9" y="2" width="6" height="13" rx="3" />
                <path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3m-4 0h8" />
              </svg>
            </button>
            <button :class="{ active: tab === 'tools' }" title="工具" aria-label="工具" @click="setTab('tools')">◈</button>
          </nav>
          <div class="card-list" :class="{ 'shortcut-scroll': tab === 'shortcuts' }">
            <VoiceChatPanel v-if="tab === 'voice' && voiceUrl && voiceToken && !dockedToHost"
              :url="voiceUrl" :token="voiceToken" :open-url="bootstrap.voice_open_url" @silence="announcer.stop()" />
            <template v-else-if="tab === 'schedule'">
              <article v-for="item in agenda" :key="item.id || item.time" class="status-card schedule-card"><time>{{ displayTime(item.time) }}</time><div><strong>{{ item.title }}</strong><small>{{ item.priority || "normal" }} · {{ item.action || "reminder" }}</small></div><span class="card-mark">◆</span></article>
              <p v-if="!agenda.length" class="empty-card">暂无日程</p>
            </template>
            <template v-else-if="tab === 'tools'">
              <section class="tool-workspace">

                <section class="tool-fold-group">
                  <button class="group-heading" :aria-expanded="!collapsedToolGroups.capture" @click="toggleToolGroup('capture')"><span class="fold-mark">{{ collapsedToolGroups.capture ? "＋" : "－" }}</span><strong>图像识别</strong><em>{{ captureMode === "ask" ? "问图" : "翻译" }}</em></button>
                  <div v-if="!collapsedToolGroups.capture" class="tool-fold-body">
                    <div class="tool-command-row">
                      <div class="capture-mode-switch" aria-label="截图模式"><button :class="{ active: captureMode === 'ask' }" :disabled="busy" title="识图提问" aria-label="识图提问" @click="setCaptureMode('ask')">⌕</button><button :class="{ active: captureMode === 'translate' }" :disabled="busy" title="图片翻译" aria-label="图片翻译" @click="setCaptureMode('translate')">文</button></div>
                      <button class="icon-button capture-button" :disabled="busy" title="框选截图" aria-label="框选截图" @click="captureDesktop">▣</button>
                    </div>
                    <img v-if="captureImage" :src="captureImage" class="capture-preview" alt="最近一次框选截图" />
                    <div v-if="captureMode === 'ask'" class="capture-question"><input v-model.trim="capturePrompt" :disabled="busy || !captureImage" placeholder="输入问题" @keyup.enter="askCapture" /><button class="icon-button" :disabled="busy || !captureImage" title="发送" aria-label="发送" @click="askCapture">↑</button></div>
                    <div v-else class="capture-translate-row"><select v-model="captureTargetLanguage" :disabled="busy || !captureImage" aria-label="目标语言"><option>简体中文</option><option>English</option><option>日本語</option><option>한국어</option></select><button class="icon-button" :disabled="busy || !captureImage" title="翻译" aria-label="翻译" @click="translateCapture">→</button></div>
                    <p v-if="captureSource" class="capture-source">{{ captureSource }}</p>
                    <p v-if="captureAnswer" class="capture-answer">{{ captureAnswer }}</p>
                  </div>
                </section>

                <section class="tool-fold-group">
                  <button class="group-heading" :aria-expanded="!collapsedToolGroups.scratch" @click="toggleToolGroup('scratch')"><span class="fold-mark">{{ collapsedToolGroups.scratch ? "＋" : "－" }}</span><strong>临时记事</strong><em>{{ scratchLines.length }}</em></button>
                  <div v-if="!collapsedToolGroups.scratch" class="tool-fold-body tool-scratchpad">
                    <header class="scratchpad-head">
                      <span><b></b>LOCAL BUFFER</span>
                      <div><button :disabled="!scratchLines.length" title="复制全部" aria-label="复制全部" @click="copyAllScratchLines">⧉</button><button :disabled="!scratchLines.length" title="清空记事" aria-label="清空记事" @click="clearScratchpad">×</button></div>
                    </header>
                    <ol class="scratchpad-lines">
                      <li v-for="line in scratchLines" :key="line.id"><button class="scratch-line-copy" :title="`复制：${line.text}`" @click="writeClipboard(line.text)">{{ line.text }}</button><button class="scratch-line-remove" title="移除此行" aria-label="移除此行" @click="removeScratchLine(line.id)">×</button></li>
                      <li v-if="!scratchLines.length" class="scratchpad-empty">等待临时信息</li>
                    </ol>
                    <form class="scratchpad-entry" @submit.prevent="addScratchLines"><textarea v-model="scratchDraft" rows="1" maxlength="8000" placeholder="粘贴或输入…" aria-label="临时记录内容" @keydown.enter.exact.prevent="addScratchLines"></textarea><button type="submit" :disabled="!scratchDraft.trim()" title="按行暂存" aria-label="按行暂存">＋</button></form>
                    <small v-if="scratchFeedback" class="scratchpad-feedback">{{ scratchFeedback }}</small>
                  </div>
                </section>
              </section>
            </template>
            <template v-else-if="tab === 'files'">
              <section class="workspace-panel">
                <div class="agent-section-head"><span>当前会话工作区</span><em>{{ workspaceInfo.workspace || '未选择会话' }}</em></div>
                <div class="panel-path-bar">
                  <button class="micro-button" :disabled="busy || !workspacePath" title="上一级" @click="workspaceUp">↑</button>
                  <span class="panel-path-text">{{ workspacePath || '工作区根' }}</span>
                </div>
                <article v-for="dir in workspaceDirs" :key="`wsdir-${dir}`" class="status-card panel-file-card panel-dir-card" title="进入文件夹" @click="loadWorkspaceFiles(joinWorkspacePath(dir))">
                  <span class="panel-file-mark">📁</span><div><strong>{{ dir }}</strong><small>文件夹</small></div>
                </article>
                <article v-for="file in workspaceFiles" :key="`ws-${file.path}`" class="status-card panel-file-card">
                  <span class="panel-file-mark">{{ panelFileGlyph(file) }}</span><div><strong>{{ file.name }}</strong><small>{{ file.path }} · {{ formatSize(file.size) }}</small></div>
                  <button class="icon-button" :disabled="busy" title="打开文件" @click="openWorkspaceFile(file)">↗</button>
                  <button class="icon-button" :disabled="busy" title="复制到交换区" @click="copyPanelFile(file, 'exchange')">交</button>
                  <button class="icon-button" :disabled="busy" title="删除" @click="deleteWorkspaceFile(file)">×</button>
                </article>
                <p v-if="!workspaceDirs.length && !workspaceFiles.length" class="empty-card">当前工作区为空</p>
              </section>

              <div class="file-scope-tabs">
                <button v-for="scope in [{ id: 'all', label: '全部', path: '' }, { id: 'library', label: '资料', path: 'library' }, { id: 'notes', label: '笔记', path: 'notes' }, { id: 'source_hub', label: '信源', path: 'source_hub' }, { id: 'temp', label: '临时', path: 'temp' }, { id: 'exchange', label: '交换', path: 'temp/exchange' }]" :key="scope.id" class="micro-button" :class="{ active: panelFilePath === scope.path }" :disabled="busy" @click="loadPanelFiles(scope.path)">{{ scope.label }}</button>
              </div>
              <div class="panel-path-bar">
                <button class="micro-button" :disabled="busy || !panelFilePath" title="上一级" aria-label="上一级" @click="goPanelParent">↑</button>
                <span class="panel-path-text">{{ panelFilePath || '仓库根' }}</span>
              </div>
              <article v-for="dir in panelFileDirs" :key="`dir-${dir}`" class="status-card panel-file-card panel-dir-card" title="进入文件夹" @click="loadPanelFiles(joinPanelPath(dir))">
                <span class="panel-file-mark">📁</span><div><strong>{{ dir }}</strong><small>文件夹</small></div>
              </article>
              <article v-for="file in panelFiles" :key="file.path" class="status-card panel-file-card">
                <span class="panel-file-mark">{{ panelFileGlyph(file) }}</span><div><strong>{{ file.name }}</strong><small>{{ file.path }} · {{ formatSize(file.size) }}</small></div>
                <button class="icon-button" :disabled="busy" title="打开文件" @click="openWarehouseFile(file)">↗</button>
                <button v-if="isExchangePath(file.path)" class="icon-button" :disabled="busy" title="放入仓库（交换区审核）" @click="promoteExchangeFile(file)">入</button>
                <button v-else class="icon-button" :disabled="busy" title="复制到交换区" @click="copyPanelFile(file, 'exchange')">交</button>
                <button v-if="!isExchangePath(file.path)" class="icon-button" :disabled="busy" title="复制到工作区" @click="copyPanelFile(file, 'workspace')">工</button>
                <button class="icon-button" :disabled="busy" title="删除" @click="deleteWarehouseFile(file)">×</button>
              </article>
              <p v-if="!panelFiles.length" class="empty-card">当前范围没有可见文件</p>
              <button class="command-button open-workspace-button" :disabled="busy" @click="openWorkspaceManager">进入完整文件管理器 ↗</button>
            </template>
            <template v-else-if="tab === 'transfer'">
              <div class="transfer-actions">
                <label class="micro-button upload-button" title="主动上传到主系统仓库审核">↑<input ref="uploadInput" type="file" :disabled="busy" @change="uploadToMaster" /></label>
                <button class="micro-button" type="button" :disabled="busy" title="刷新交换区" @click="loadWarehouse('temp/exchange')">↻</button>
                <button class="micro-button" type="button" :disabled="warehousePath === 'temp/exchange'" title="上一级" @click="warehouseUp">←</button>
                <span class="panel-path-text">交换区{{ warehousePath && warehousePath !== 'temp/exchange' ? ` / ${warehousePath.slice('temp/exchange/'.length)}` : '' }}</span>
              </div>
              <article v-for="dir in warehouseDirs" :key="`wd-${dir}`" class="status-card file-card" title="进入文件夹" @click="loadWarehouse(joinWarehousePath(dir))">
                <div><strong>📁 {{ dir }}</strong><small>文件夹</small></div>
              </article>
              <article v-for="file in warehouseFiles" :key="String(file.path)" class="status-card file-card">
                <div><strong>{{ file.name }}</strong><small>{{ file.path }} · {{ formatSize(file.size) }}</small></div>
                <button class="icon-button" :disabled="Boolean(exchangeDownloading)" title="输入密码并下载到存储区" aria-label="输入密码并下载到存储区" @click="downloadExchangeFile(file)">↓</button>
              </article>
              <p v-if="!warehouseDirs.length && !warehouseFiles.length" class="empty-card">交换区暂无文件</p>
            </template>
            <template v-else-if="tab === 'shortcuts'">
              <div class="shortcut-drop" :class="{ dragging: draggingShortcuts }" @dragover.prevent="draggingShortcuts = true" @dragleave="draggingShortcuts = false" @drop.prevent="handleBrowserDrop">
                <span>＋</span><strong>拖入</strong>
              </div>
              <div class="shortcut-path-entry"><input v-model.trim="shortcutPathDraft" placeholder="输入位置或点击＋选择" @keyup.enter="addShortcutPath" /><button class="icon-button" :title="shortcutPathDraft ? '添加输入的位置' : '从文件系统选择'" :aria-label="shortcutPathDraft ? '添加输入的位置' : '从文件系统选择'" @click="addShortcutPath">＋</button></div>
              <section v-for="group in shortcutGroups" :key="group.category" class="shortcut-group" :class="{ 'drop-target': dropShortcutCategory === group.category && (draggingShortcuts || draggedShortcut) }" :data-shortcut-category="group.category" @dragenter.prevent="markShortcutDropTarget(group.category)" @dragover.prevent="markShortcutDropTarget(group.category)" @dragleave="dropShortcutCategory = null" @drop="handleShortcutGroupDrop($event, group.category)">
                <button class="group-heading" :aria-expanded="!collapsedShortcutGroups[group.category]" @click="toggleShortcutGroup(group.category)"><span class="fold-mark">{{ collapsedShortcutGroups[group.category] ? "＋" : "－" }}</span><strong>{{ group.category }}</strong><em>{{ group.items.length }}</em></button>
                <div v-if="!collapsedShortcutGroups[group.category]" class="shortcut-list">
                  <p v-if="!group.items.length" class="group-empty">—</p>
                  <article v-for="item in group.items" :key="item.id" class="status-card shortcut-card" :class="{ missing: !item.exists }" draggable="true" title="拖到分类可移动；双击打开" @dragstart="startShortcutDrag($event, item)" @dragend="endShortcutDrag" @dblclick="openShortcut(item)">
                    <img v-if="item.icon_data" class="shortcut-icon" :src="item.icon_data" alt="" /><span v-else class="shortcut-kind">{{ shortcutKindLabel(item.kind) }}</span><div><strong>{{ item.name }}</strong><small>{{ item.path }}</small></div>
                    <button class="remove-shortcut" title="移除此快捷入口" @click.stop="removeShortcut(item)">×</button>
                  </article>
                </div>
              </section>
              <button class="add-category-tail" title="添加分类" aria-label="添加分类" @click="showShortcutCategoryDialog = true">＋</button>
            </template>
            <template v-else>
              <section class="agent-group">
                <button class="group-heading" :aria-expanded="agentGroupsOpen.cli" @click="toggleAgentGroup('cli')">
                  <span class="fold-mark">{{ agentGroupsOpen.cli ? "－" : "＋" }}</span>
                  <strong>本机 CLI</strong>
                  <em>{{ defaultCli || "未选择" }}</em>
                </button>
                <div v-if="agentGroupsOpen.cli" class="agent-group-body">
                  <section class="agent-section">
                    <div class="agent-section-head">
                      <span>本机执行器</span>
                      <em>{{ defaultCli ? `默认 ${defaultCli}` : "未选择" }}</em>
                      <button class="micro-button" type="button" title="在资源管理器中打开工作区" @click="openWorkerWorkspace">打开工作区</button>
                      <button class="micro-button" type="button" title="检查 CLI 探测结果" @click="diagnoseExecutors">诊断</button>
                    </div>
                    <article v-for="agent in localAgents" :key="agent.id" class="status-card agent-card" :class="{ unavailable: !agent.available }">
                      <div><strong>{{ agent.name || agent.id }}</strong><small :title="agent.binary">{{ agent.status }}</small></div>
                      <div class="agent-actions">
                        <button v-if="agent.executable" class="micro-button" :class="{ active: agent.default }" :disabled="busy" :title="agent.default ? '当前默认执行器' : `把 ${agent.name || agent.id} 设为默认执行器`" @click="setDefaultExecutor(agent)">{{ agent.default ? "默认" : "设为默认" }}</button>
                        <span v-else class="job-state">仅终端</span>
                        <button v-if="agent.launchable" class="icon-button" :disabled="busy" :title="`打开 ${agent.name || agent.id} 终端`" :aria-label="`打开 ${agent.name || agent.id} 终端`" @click="openExecutorTerminal(agent)">▣</button>
                      </div>
                    </article>
                    <p v-if="!localAgents.length" class="agent-empty">本机未发现可用的 CLI</p>
                    <label class="agent-consent">
                      <input type="checkbox" :checked="masterCliAllowed" :disabled="busy" @change="toggleMasterCli" />
                      允许主系统签发的任务调用本机 CLI
                    </label>
                  </section>

                  <section class="agent-section">
                    <div class="agent-section-head"><span>唤起 CLI</span><em>{{ agentCli || "无执行器" }}</em></div>
                    <div class="agent-run-row">
                      <select v-model="agentCli" :disabled="busy || !executableAgents.length" aria-label="执行器">
                        <option v-for="agent in executableAgents" :key="agent.id" :value="agent.id">{{ agent.name }}</option>
                      </select>
                      <button class="command-button" :disabled="busy || !agentGoal.trim() || !agentCli" @click="runLocalAgent">▷ 运行</button>
                    </div>
                    <textarea v-model="agentGoal" class="agent-goal" rows="2" :disabled="busy || !executableAgents.length" placeholder="让这台设备做什么…（Ctrl+Enter 运行）" @keydown.ctrl.enter.prevent="runLocalAgent"></textarea>
                  </section>

                  <section class="agent-section">
                    <div class="agent-section-head"><span>协同任务</span><em>{{ runningJobs().length ? `${runningJobs().length} 个运行中` : "最近 12 条" }}</em></div>
                    <article v-for="job in jobs" :key="String(job.run_id)" class="status-card job-card" @click="toggleAgentJob(String(job.run_id))">
                      <div>
                        <strong>{{ job.goal || "未命名任务" }}</strong>
                        <small>{{ job.run_id }} · {{ executorLabel(job) }}</small>
                        <p v-if="agentJobOpen[String(job.run_id)]" class="job-result">{{ job.result_text || job.error || "没有输出" }}</p>
                      </div>
                      <span class="job-state">{{ jobStatusText(job.status) }}</span>
                    </article>
                    <p v-if="!jobs.length" class="agent-empty">暂无任务</p>
                  </section>
                </div>
              </section>

              <section class="agent-group">
                <button class="group-heading" :aria-expanded="agentGroupsOpen.roles" @click="toggleAgentGroup('roles')">
                  <span class="fold-mark">{{ agentGroupsOpen.roles ? "－" : "＋" }}</span>
                  <strong>主节点角色</strong>
                  <em>{{ masterRoles.length ? `${masterRoles.length} 个` : "未连接" }}</em>
                </button>
                <div v-if="agentGroupsOpen.roles" class="agent-group-body">
                  <p v-if="!masterRoles.length" class="agent-empty">主系统还没有创建角色，或当前 Worker 尚未配对主节点。</p>
                  <template v-else>
                    <label class="agent-role-select">
                      <span>角色</span>
                      <select v-model="selectedMasterRoleId" :disabled="roleSending">
                        <option v-for="role in masterRoles" :key="role.id" :value="role.id">{{ role.name }}{{ role.cli_provider ? ` · ${role.cli_provider}` : "" }}</option>
                      </select>
                    </label>
                    <p v-if="activeMasterRole?.duties" class="agent-role-duties">{{ activeMasterRole.duties }}</p>
                    <textarea v-model="roleMessage" class="agent-goal" rows="3" :disabled="roleSending" placeholder="向这个角色发送消息…（Ctrl+Enter 发送）" @keydown.ctrl.enter.prevent="sendMasterRoleMessage"></textarea>
                    <button class="command-button" :disabled="roleSending || !roleMessage.trim() || !selectedMasterRoleId" @click="sendMasterRoleMessage">{{ roleSending ? "发送中…" : "发送给角色" }}</button>
                    <p class="agent-role-hint">消息进入主系统该角色的固定会话，由角色绑定的 CLI 执行；本机只负责转发。</p>
                  </template>
                </div>
              </section>
            </template>
          </div>
        </div>
        <p v-if="notice" class="console-notice">{{ notice }}</p>
      </section>
    <div v-if="showShortcutCategoryDialog" class="shortcut-modal-backdrop" @click.self="showShortcutCategoryDialog = false">
      <section class="shortcut-category-dialog" role="dialog" aria-modal="true" aria-label="添加快捷分类">
        <strong>新增分类</strong>
        <input v-model.trim="shortcutCategoryDraft" maxlength="32" placeholder="输入分类名称" @keyup.enter="createShortcutCategory" />
        <div><button class="micro-button" @click="showShortcutCategoryDialog = false">取消</button><button class="command-button" @click="createShortcutCategory">确认添加</button></div>
      </section>
    </div>
  </main>
</template>
