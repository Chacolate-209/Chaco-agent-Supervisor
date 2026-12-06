#!/usr/bin/env python3
"""Generate the Worker panel's local announcer pack with ElevenLabs.

The API key is intentionally read only from ELEVENLABS_API_KEY.  It is never
stored in the source tree, the generated manifest, or the desktop application.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import quote

try:
    import requests
except ImportError as exc:  # pragma: no cover - depends on the user's environment
    raise SystemExit("requests is required; install the Worker Python dependencies first.") from exc

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - environment variables still work without dotenv
    load_dotenv = None


ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = ROOT / "chaco_worker" / "desktop" / "src" / "announcer-script.json"
DEFAULT_OUTPUT_DIR = ROOT / "chaco_worker" / "desktop" / "public" / "announcer"
DEFAULT_VOICE_ID = "ZTuTLNnqUHlAyq6KhIiH"  # Chaco Officer 02, selected by the user.
DEFAULT_MODEL_ID = "eleven_multilingual_v2"
DEFAULT_OUTPUT_FORMAT = "mp3_44100_128"
API_BASE_URL = "https://api.elevenlabs.io/v1/text-to-speech"


def load_local_environment() -> None:
    """Optionally load the ignored Worker .env without overriding real env vars."""
    if load_dotenv is not None:
        load_dotenv(ROOT / "chaco_worker" / ".env", override=False)


def load_script(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Cannot read announcer script {path}: {exc}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("cues"), dict):
        raise SystemExit(f"Announcer script {path} has no cues object.")
    return payload


def cue_items(script: dict[str, Any]) -> Iterator[tuple[str, int, str]]:
    for event, cue in script["cues"].items():
        if not isinstance(event, str) or not isinstance(cue, dict):
            raise SystemExit("Every announcer cue must have a string event id and object value.")
        lines = cue.get("lines")
        if not isinstance(lines, list) or not lines:
            raise SystemExit(f"Cue {event!r} must contain at least one line.")
        for index, text in enumerate(lines, start=1):
            if not isinstance(text, str) or not text.strip():
                raise SystemExit(f"Cue {event!r} line {index} is empty.")
            yield event, index, text.strip()


def filename_for(event: str, index: int) -> str:
    return f"{event.replace('.', '-')}-{index:02d}.mp3"


def api_error(response: requests.Response) -> str:
    try:
        body = response.json()
        if isinstance(body, dict):
            detail = body.get("detail") or body.get("message") or body.get("error")
            if isinstance(detail, dict):
                detail = detail.get("message") or detail.get("status")
            if detail:
                return str(detail)
    except ValueError:
        pass
    return response.text.strip()[:400] or f"HTTP {response.status_code}"


def synthesize(
    *,
    api_key: str,
    voice_id: str,
    model_id: str,
    output_format: str,
    text: str,
    timeout_seconds: int,
) -> bytes:
    response = requests.post(
        f"{API_BASE_URL}/{quote(voice_id, safe='')}",
        params={"output_format": output_format},
        headers={"xi-api-key": api_key, "Accept": "audio/mpeg", "Content-Type": "application/json"},
        json={"text": text, "model_id": model_id},
        timeout=(15, timeout_seconds),
    )
    if not response.ok:
        raise RuntimeError(api_error(response))
    if not response.content:
        raise RuntimeError("The service returned an empty audio response.")
    return response.content


def write_manifest(
    *,
    destination: Path,
    version: int,
    items: list[tuple[str, int, str]],
    voice_id: str,
    model_id: str,
    output_format: str,
) -> None:
    cues: dict[str, list[str]] = {}
    for event, index, _text in items:
        cues.setdefault(event, []).append(f"/announcer/{filename_for(event, index)}")
    payload = {
        "version": version,
        "provider": "elevenlabs",
        "voice": {"id": voice_id, "model_id": model_id, "output_format": output_format},
        "cues": cues,
    }
    temporary = destination / "manifest.json.part"
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(destination / "manifest.json")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate the Chaco Worker announcer audio pack.")
    parser.add_argument("--dry-run", action="store_true", help="Print the final file plan without reading an API key or calling ElevenLabs.")
    parser.add_argument("--voice-id", default=os.getenv("ELEVENLABS_VOICE_ID") or DEFAULT_VOICE_ID, help="ElevenLabs voice ID; defaults to selected Chaco Officer 02.")
    parser.add_argument("--model-id", default=os.getenv("ELEVENLABS_MODEL_ID") or DEFAULT_MODEL_ID, help=f"TTS model ID (default: {DEFAULT_MODEL_ID}).")
    parser.add_argument("--output-format", default=DEFAULT_OUTPUT_FORMAT, help=f"ElevenLabs output format (default: {DEFAULT_OUTPUT_FORMAT}).")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="Directory published into the Tauri app.")
    parser.add_argument("--overwrite", action="store_true", help="Regenerate clips that already exist.")
    parser.add_argument(
        "--events",
        help="Comma-separated event IDs to generate. Omit to generate the complete pack; useful for isolated voice reviews.",
    )
    parser.add_argument("--timeout", type=int, default=120, help="Per-request read timeout in seconds.")
    return parser.parse_args()


def main() -> int:
    load_local_environment()
    args = parse_args()
    script = load_script(SCRIPT_PATH)
    items = list(cue_items(script))
    if args.events:
        requested_events = {value.strip() for value in args.events.split(",") if value.strip()}
        known_events = set(script["cues"])
        unknown_events = requested_events - known_events
        if unknown_events:
            raise SystemExit(f"Unknown announcer events: {', '.join(sorted(unknown_events))}")
        items = [item for item in items if item[0] in requested_events]
        if not items:
            raise SystemExit("--events did not select any announcer clips.")
    print(f"Announcer script: {len(items)} clips across {len({event for event, _index, _text in items})} events.")
    print(f"Voice ID: {args.voice_id}")
    print(f"Model: {args.model_id}; format: {args.output_format}")

    if args.dry_run:
        for event, index, text in items:
            print(f"{filename_for(event, index):42}  {text}")
        return 0

    api_key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("ELEVENLABS_API_KEY is not set. Set it in your local shell; never add it to source control.")
    if not args.voice_id.strip():
        raise SystemExit("A non-empty --voice-id is required.")

    destination = args.output_dir.resolve()
    destination.mkdir(parents=True, exist_ok=True)
    for position, (event, index, text) in enumerate(items, start=1):
        filename = filename_for(event, index)
        target = destination / filename
        if target.exists() and not args.overwrite:
            print(f"[{position:02}/{len(items):02}] Keeping {filename}")
            continue
        print(f"[{position:02}/{len(items):02}] Generating {filename}: {text}")
        try:
            audio = synthesize(
                api_key=api_key,
                voice_id=args.voice_id,
                model_id=args.model_id,
                output_format=args.output_format,
                text=text,
                timeout_seconds=max(30, args.timeout),
            )
        except requests.RequestException as exc:
            raise SystemExit(f"Generation failed for {filename}: {exc}") from exc
        except RuntimeError as exc:
            raise SystemExit(f"Generation failed for {filename}: {exc}") from exc
        temporary = target.with_suffix(".mp3.part")
        temporary.write_bytes(audio)
        temporary.replace(target)

    write_manifest(
        destination=destination,
        version=int(script.get("version") or 1),
        items=items,
        voice_id=args.voice_id,
        model_id=args.model_id,
        output_format=args.output_format,
    )
    print(f"Generated announcer pack at {destination}")
    print("Review the clips, then run `npm run build` in chaco_worker/desktop.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
