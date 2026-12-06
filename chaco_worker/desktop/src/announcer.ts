/**
 * Local RTS-style operation announcer for the floating panel.
 *
 * The panel intentionally ships its clips with the desktop app instead of
 * requesting TTS for every click.
 */

import script from "./announcer-script.json";

export type AnnouncerEvent = keyof typeof script.cues;

type AnnouncerCue = {
  lines: readonly string[];
  cooldownMs?: number;
};

export type AnnouncerPreferences = { enabled: boolean; volume: number };
export type AnnouncerPlayback = { event: AnnouncerEvent; line: string };

const CUES: Record<AnnouncerEvent, AnnouncerCue> = script.cues;

type AudioManifest = {
  version?: number;
  cues?: Partial<Record<AnnouncerEvent, string[]>>;
};

export class Announcer {
  private preferences: AnnouncerPreferences = { enabled: true, volume: 0.7 };
  private lastLine = new Map<AnnouncerEvent, number>();
  private lastPlayedAt = new Map<AnnouncerEvent, number>();
  private audioByEvent = new Map<AnnouncerEvent, readonly string[]>();
  private activeAudio: HTMLAudioElement | undefined;

  configure(preferences: Partial<AnnouncerPreferences>) {
    this.preferences = {
      enabled: preferences.enabled ?? this.preferences.enabled,
      volume: Math.max(0, Math.min(1, Number(preferences.volume ?? this.preferences.volume))),
    };
    if (!this.preferences.enabled) this.stop();
  }

  play(event: AnnouncerEvent): AnnouncerPlayback | null {
    const cue = CUES[event];
    const now = performance.now();
    const cooldown = cue.cooldownMs ?? 1_000;
    if (now - (this.lastPlayedAt.get(event) ?? -Infinity) < cooldown) return null;
    this.lastPlayedAt.set(event, now);

    const index = this.nextIndex(event, cue.lines.length);
    const line = cue.lines[index];
    const source = this.audioByEvent.get(event)?.[index];
    if (this.preferences.enabled && source) {
      this.stop();
      const audio = new Audio(source);
      audio.volume = this.preferences.volume;
      this.activeAudio = audio;
      void audio.play().catch(() => undefined);
      audio.addEventListener("ended", () => {
        if (this.activeAudio === audio) this.activeAudio = undefined;
      }, { once: true });
    }
    return { event, line };
  }

  async loadAudioManifest(url = "/announcer/manifest.json") {
    try {
      const response = await fetch(url, { cache: "no-store" });
      if (!response.ok) return;
      const manifest = await response.json() as AudioManifest;
      for (const [event, sources] of Object.entries(manifest.cues || {})) {
        if (!(event in CUES) || !Array.isArray(sources)) continue;
        const cue = CUES[event as AnnouncerEvent];
        const validSources = sources.filter(source => typeof source === "string" && source.startsWith("/announcer/"));
        if (validSources.length === cue.lines.length) this.audioByEvent.set(event as AnnouncerEvent, validSources);
      }
    } catch {
      // Audio remains unavailable until a local audio pack is generated.
    }
  }

  preload() {
    for (const sources of this.audioByEvent.values()) {
      for (const source of sources) {
        const audio = new Audio();
        audio.preload = "auto";
        audio.src = source;
      }
    }
  }

  stop() {
    if (!this.activeAudio) return;
    this.activeAudio.pause();
    this.activeAudio.currentTime = 0;
    this.activeAudio = undefined;
  }

  private nextIndex(event: AnnouncerEvent, count: number) {
    if (count < 2) return 0;
    const previous = this.lastLine.get(event) ?? -1;
    const offset = Math.floor(Math.random() * (count - 1));
    const next = offset >= previous ? offset + 1 : offset;
    this.lastLine.set(event, next);
    return next;
  }
}

