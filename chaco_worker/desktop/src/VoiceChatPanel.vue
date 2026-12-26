<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";

type Turn = { id: number; user: string; assistant: string };
type Status = { enabled: boolean; input_enabled: boolean; auto_read: boolean; gpu_reason: string };
const props = defineProps<{ url: string; token: string; openUrl?: string }>();
const emit = defineEmits<{ silence: [] }>();
const history = ref<Turn[]>([]);
const status = ref<Status>();
const draft = ref("");
const error = ref("");
const pending = ref("");
const pendingText = ref("");
const recording = ref(false);
const transcribing = ref(false);
const playing = ref(false);
const starting = ref(false);
const scroll = ref<HTMLElement>();
let stream: MediaStream | undefined;
let recorder: MediaRecorder | undefined;
let recordingLimit: number | undefined;
let playback: AbortController | undefined;
let player: HTMLAudioElement | undefined;
let timer: number | undefined;
let active = true;
let polling = false;
let pendingSince = 0;
let unlistenHidden: UnlistenFn | undefined;
let automaticPlayback = false;
let hidden = document.hidden;
let recordGeneration = 0;
const pendingKey = "chaco-panel-voice-queued";
const lifetime = new AbortController();

async function request(path: string, init: RequestInit = {}) {
  const headers = new Headers(init.headers);
  headers.set("Authorization", "Bearer " + props.token);
  const response = await fetch(props.url.replace(/\/+$/, "") + "/api/voice-chat/panel/" + path, {
    ...init,
    signal: AbortSignal.any([lifetime.signal, ...(init.signal ? [init.signal] : []), AbortSignal.timeout(85000)]),
    headers,
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.error || (response.status === 401 ? "主系统面板凭据已失效，请重开主程序。" : "语音请求失败"));
  }
  return response;
}

function stopPlayback() {
  playback?.abort();
  playback = undefined;
  player?.pause();
  player = undefined;
  automaticPlayback = false;
  playing.value = false;
}

function stopRecording(discard = false) {
  window.clearTimeout(recordingLimit);
  const current = recorder;
  recorder = undefined;
  if (current && current.state !== "inactive") {
    if (discard) current.onstop = null;
    current.stop();
  }
  stream?.getTracks().forEach(track => track.stop());
  stream = undefined;
  recording.value = false;
  if (discard) recordGeneration++;
}

function clearPending() {
  pending.value = "";
  pendingText.value = "";
  try { sessionStorage.removeItem(pendingKey); } catch { /* Storage can be disabled. */ }
}

async function refresh() {
  if (polling || !active || hidden) return;
  polling = true;
  try {
    status.value = await (await request("status")).json();
    if (!status.value?.enabled) {
      stopRecording(true);
      stopPlayback();
      clearPending();
      history.value = [];
      return;
    }
    if (!status.value.input_enabled || status.value.gpu_reason) stopRecording(true);
    if (!status.value.auto_read && automaticPlayback) stopPlayback();
    if (pending.value) {
      const id = pending.value;
      const result = await (await request("reply/" + id)).json();
      if (result.done || Date.now() - pendingSince > 15 * 60_000) {
        clearPending();
        if (result.failed || !result.done) {
          error.value = result.text || "未收到本轮回复，可在主页会话查看执行结果。";
        } else if (status.value.auto_read && !hidden && !recording.value && !starting.value) {
          void speak(result.text, true);
        }
      }
    }
    const latest = history.value[history.value.length - 1]?.id;
    const response = await request(latest ? "history?latest=" + latest : "history");
    if (response.status === 204) return;
    const newHistory = (await response.json()).history as Turn[];
    const pin = !scroll.value || scroll.value.scrollHeight - scroll.value.scrollTop - scroll.value.clientHeight < 40;
    if (history.value[history.value.length - 1]?.id !== newHistory[newHistory.length - 1]?.id
        || history.value.length !== newHistory.length) {
      history.value = newHistory;
      if (pin) {
        await nextTick();
        if (scroll.value) scroll.value.scrollTop = scroll.value.scrollHeight;
      }
    }
  } catch (failure) {
    if (active) {
      error.value = (failure as Error).message;
      stopRecording(true);
      stopPlayback();
    }
  } finally {
    polling = false;
  }
}

async function send() {
  const text = draft.value.trim();
  if (!text || !status.value?.enabled || pending.value || recording.value) return;
  stopPlayback();
  const id = "voice-" + crypto.randomUUID();
  pending.value = id;
  pendingText.value = text;
  pendingSince = Date.now();
  error.value = "";
  try {
    await request("send", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id, text }),
    });
    if (pending.value === id) {
      try {
        sessionStorage.setItem(pendingKey, JSON.stringify({ id, text, since: pendingSince }));
      } catch { /* Storage can be disabled. */ }
    }
    if (draft.value.trim() === text) draft.value = "";
  } catch (failure) {
    clearPending();
    error.value = (failure as Error).message;
  }
}

async function transcribe(blob: Blob, generation: number) {
  if (!active || !blob.size || generation !== recordGeneration) return;
  transcribing.value = true;
  let context: AudioContext | undefined;
  try {
    context = new AudioContext();
    const decoded = await context.decodeAudioData(await blob.arrayBuffer());
    const frames = Math.min(960000, Math.ceil(decoded.duration * 16000));
    const offline = new OfflineAudioContext(1, frames, 16000);
    const source = offline.createBufferSource();
    source.buffer = decoded;
    source.connect(offline.destination);
    source.start();
    const mono = (await offline.startRendering()).getChannelData(0);
    const pcm = new Int16Array(mono.length);
    mono.forEach((sample, index) => { pcm[index] = Math.max(-1, Math.min(1, sample)) * 32767; });
    if (pcm.length < 4000) throw new Error("录音太短");
    if (!active || generation !== recordGeneration || !status.value?.enabled || !status.value.input_enabled) return;
    const response = await request("transcribe", {
      method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: pcm.buffer,
    });
    const result = await response.json();
    if (!active || generation !== recordGeneration || !status.value?.enabled || !status.value.input_enabled) return;
    if (result.text) draft.value = [draft.value.trim(), result.text].filter(Boolean).join(" ").slice(0, 2000);
    else error.value = "这段录音中没有识别到语音。";
  } catch (failure) {
    if (active && status.value?.enabled) error.value = (failure as Error).message;
  } finally {
    await context?.close().catch(() => {});
    transcribing.value = false;
  }
}

async function toggleRecording() {
  if (recording.value) {
    stopRecording();
    return;
  }
  if (starting.value || transcribing.value || !status.value?.input_enabled || status.value.gpu_reason) return;
  error.value = "";
  stopPlayback();
  emit("silence");
  starting.value = true;
  const generation = ++recordGeneration;
  try {
    if (!navigator.mediaDevices || !window.MediaRecorder) throw new Error("当前面板无法访问麦克风。");
    const input = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true },
    });
    if (!active || generation !== recordGeneration || !status.value?.enabled || !status.value.input_enabled) {
      input.getTracks().forEach(track => track.stop());
      return;
    }
    stream = input;
    const current = recorder = new MediaRecorder(stream, { mimeType: "audio/webm;codecs=opus" });
    const chunks: Blob[] = [];
    current.ondataavailable = event => { if (event.data.size) chunks.push(event.data); };
    current.onstop = () => { void transcribe(new Blob(chunks, { type: current.mimeType }), generation); };
    current.start();
    recording.value = true;
    recordingLimit = window.setTimeout(() => stopRecording(), 60000);
  } catch (failure) {
    stopRecording(true);
    error.value = (failure as Error).name === "NotAllowedError"
      ? "请在 Windows 麦克风隐私设置中允许桌面应用访问麦克风。"
      : (failure as Error).message;
  } finally {
    starting.value = false;
  }
}

function speechChunks(text: string): string[] {
  const plain = text.replace(/`{3}[\s\S]*?`{3}/g, " ")
    .replace(/\[:[^\]]+\]/g, "")
    .replace(/!?\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/https?:\/\/\S+/g, "")
    .replace(/^[\s#>*|_-]+/gm, "")
    .replace(/[*_|`]/g, "")
    .replace(/\s+/g, " ").trim();
  const sentences = plain.match(/[^。！？!?；;]+[。！？!?；;]?/g) || [];
  return sentences.flatMap(sentence => sentence.trim().match(/.{1,120}/gu) || []).slice(0, 20);
}

async function speak(text: string, automatic = false) {
  if (!status.value?.enabled || status.value.gpu_reason || recording.value || starting.value) return;
  stopPlayback();
  emit("silence");
  const controller = playback = new AbortController();
  automaticPlayback = automatic;
  playing.value = true;
  try {
    for (const part of speechChunks(text)) {
      if (controller.signal.aborted) break;
      const response = await request("speak", {
        signal: controller.signal, method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: part }),
      });
      const audioUrl = URL.createObjectURL(await response.blob());
      try {
        if (controller.signal.aborted) break;
        const audio = player = new Audio(audioUrl);
        await new Promise<void>((resolve, reject) => {
          const stop = () => { audio.pause(); resolve(); };
          controller.signal.addEventListener("abort", stop, { once: true });
          audio.onended = () => { controller.signal.removeEventListener("abort", stop); resolve(); };
          audio.onerror = () => reject(new Error("语音播放失败"));
          audio.play().catch(reject);
        });
      } finally {
        URL.revokeObjectURL(audioUrl);
      }
    }
  } catch (failure) {
    if (!controller.signal.aborted && active) error.value = (failure as Error).message;
  } finally {
    if (playback === controller) stopPlayback();
  }
}

onMounted(() => {
  try {
    const saved = JSON.parse(sessionStorage.getItem(pendingKey) || "null");
    if (typeof saved?.id === "string" && Date.now() - saved.since < 15 * 60_000) {
      pending.value = saved.id;
      pendingText.value = saved.text;
      pendingSince = saved.since;
    }
  } catch { /* A stale draft must not stop the panel from opening. */ }
  void refresh();
  timer = window.setInterval(refresh, 1500);
  document.addEventListener("visibilitychange", hideAudio);
  window.addEventListener("focus", showAudio);
  void listen("panel-hidden", releaseAudio).then(unlisten => {
    if (active) unlistenHidden = unlisten;
    else unlisten();
  }).catch(() => {});
});
function releaseAudio() {
  hidden = true;
  stopRecording(true);
  stopPlayback();
}
function hideAudio() {
  if (document.hidden) releaseAudio();
  else showAudio();
}
function showAudio() {
  hidden = false;
  void refresh();
}
onBeforeUnmount(() => {
  active = false;
  lifetime.abort();
  window.clearInterval(timer);
  document.removeEventListener("visibilitychange", hideAudio);
  window.removeEventListener("focus", showAudio);
  unlistenHidden?.();
  stopRecording(true);
  stopPlayback();
});
</script>

<template>
  <section class="voice-chat">
    <header>
      <strong>主页会话</strong>
      <button v-if="openUrl" type="button" @click="invoke('open_web_url', { url: openUrl })">完整对话 ↗</button>
    </header>
    <p v-if="!status?.enabled" role="status">{{ status?.gpu_reason || "在主系统「设置 → 语音对话」下载并启用 GPU 语音插件。" }}</p>
    <template v-else>
      <div ref="scroll" class="history" aria-label="最近对话">
        <p v-if="!history.length">还没有对话</p>
        <article v-for="turn in history" :key="turn.id">
          <p v-if="turn.user" class="question">{{ turn.user }}</p>
          <p v-if="turn.assistant">{{ turn.assistant }}</p>
          <button v-if="turn.assistant" type="button" :disabled="recording || starting || playing || Boolean(status.gpu_reason)"
            @click="speak(turn.assistant)">朗读</button>
        </article>
        <article v-if="pendingText"><p class="question">{{ pendingText }}</p></article>
      </div>
      <textarea v-model="draft" rows="3" maxlength="2000" placeholder="输入消息或录音转写" aria-label="消息草稿" />
      <div class="actions">
        <button v-if="status.input_enabled" type="button" :disabled="starting || transcribing || Boolean(status.gpu_reason)"
          :aria-pressed="recording" @click="toggleRecording">{{ recording ? "结束录音" : "录音" }}</button>
        <button type="button" :disabled="!draft.trim() || Boolean(pending) || recording || transcribing"
          @click="send">发送</button>
        <button v-if="playing" type="button" @click="stopPlayback">停播</button>
      </div>
      <p v-if="transcribing || pending" role="status">{{ transcribing ? "正在转写…" : "等待主管回复…" }}</p>
      <p v-if="status.gpu_reason" role="status">{{ status.gpu_reason }}</p>
    </template>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
  </section>
</template>

<style scoped>
.voice-chat { display: grid; gap: 8px; min-width: 0; font-size: 12px; color: #d8f4f3; }
header, .actions { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.actions { justify-content: flex-start; flex-wrap: wrap; }
.history { overflow: auto; max-height: 320px; display: grid; gap: 6px; }
article, textarea { padding: 8px; border: 1px solid #37636a; background: #0c252b; border-radius: 5px; }
p { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
article p { margin-bottom: 6px; }
.question { color: #a9dad8; border-bottom: 1px solid #37636a; padding-bottom: 6px; }
textarea { width: 100%; resize: vertical; color: inherit; font: inherit; }
button { background: #153d42; color: inherit; border: 1px solid #47787e; border-radius: 4px; padding: 4px 7px; }
button:disabled { opacity: .53; }
button[aria-pressed="true"], .error { color: #ffd291; }
</style>
