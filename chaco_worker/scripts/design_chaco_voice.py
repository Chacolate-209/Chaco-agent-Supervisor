#!/usr/bin/env python3
"""Design and keep reviewable ElevenLabs voice previews for Chaco.

The command creates three non-destructive previews in ``voice-candidates``.
After listening, use ``--save-index`` to add one selected preview to the
ElevenLabs voice library.  It never prints API credentials.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from pathlib import Path
from typing import Any

import requests

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - environment variables still work without dotenv
    load_dotenv = None


ROOT = Path(__file__).resolve().parents[2]
OUTPUT_DIR = ROOT / "chaco_worker" / "voice-candidates" / "chaco-v2"
DESIGN_URL = "https://api.elevenlabs.io/v1/text-to-voice/design"
CREATE_URL = "https://api.elevenlabs.io/v1/text-to-voice"
VOICE_NAME = "Chaco V2 - calm operator"
VOICE_DESCRIPTION = (
    "A young adult Chinese woman speaking clear English as a capable personal operations assistant. "
    "Her Mandarin-influenced accent is subtle and natural, never exaggerated. Her voice is warm-low, "
    "dryly confident, and lightly playful; she sounds focused rather than military. She delivers concise "
    "status updates with a tiny hint of teasing competence, but remains calm, helpful, and human. "
    "Avoid a polished British or American broadcast-announcer delivery."
)
PREVIEW_TEXT = (
    "All right, I have the connection. Don't make me do the hard part twice. "
    "Your file is on its way now. Analysis is complete, and yes, I checked it properly. "
    "The console is ready when you are. Just try not to give me another impossible request before lunch."
)


def load_local_environment() -> None:
    if load_dotenv is not None:
        load_dotenv(ROOT / "chaco_worker" / ".env", override=False)


def api_error(response: requests.Response) -> str:
    try:
        payload = response.json()
        if isinstance(payload, dict):
            detail = payload.get("detail") or payload.get("message") or payload.get("error")
            if isinstance(detail, dict):
                detail = detail.get("message") or detail.get("status")
            if detail:
                return str(detail)
    except ValueError:
        pass
    return response.text.strip()[:400] or f"HTTP {response.status_code}"


def request_headers(api_key: str) -> dict[str, str]:
    return {"xi-api-key": api_key, "Accept": "application/json", "Content-Type": "application/json"}


def api_key_or_exit() -> str:
    api_key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("ELEVENLABS_API_KEY is not set in the local environment.")
    return api_key


def design_previews(api_key: str, destination: Path) -> int:
    response = requests.post(
        DESIGN_URL,
        headers=request_headers(api_key),
        json={
            "model_id": "eleven_multilingual_ttv_v2",
            "voice_description": VOICE_DESCRIPTION,
            "text": PREVIEW_TEXT,
            "guidance_scale": 5,
            "quality": 0.85,
        },
        timeout=(15, 120),
    )
    if not response.ok:
        raise SystemExit(f"Voice design failed: {api_error(response)}")
    try:
        payload = response.json()
        previews = payload["previews"]
    except (ValueError, KeyError, TypeError) as exc:
        raise SystemExit(f"Voice design returned an unexpected response: {exc}") from exc
    if not isinstance(previews, list) or not previews:
        raise SystemExit("Voice design returned no previews.")

    destination.mkdir(parents=True, exist_ok=True)
    result_previews: list[dict[str, Any]] = []
    for index, preview in enumerate(previews, start=1):
        if not isinstance(preview, dict):
            raise SystemExit("Voice design returned an invalid preview.")
        voice_id = str(preview.get("generated_voice_id") or "").strip()
        encoded_audio = str(preview.get("audio_base_64") or "").strip()
        if not voice_id or not encoded_audio:
            raise SystemExit("Voice design preview is missing its ID or audio.")
        try:
            audio = base64.b64decode(encoded_audio, validate=True)
        except ValueError as exc:
            raise SystemExit(f"Preview {index} has invalid audio data: {exc}") from exc
        filename = f"chaco-v2-preview-{index:02}.mp3"
        (destination / filename).write_bytes(audio)
        result_previews.append(
            {
                "index": index,
                "generated_voice_id": voice_id,
                "file": filename,
                "duration_secs": preview.get("duration_secs"),
                "language": preview.get("language"),
            }
        )
        print(f"Created {filename}")

    metadata = {
        "voice_name": VOICE_NAME,
        "voice_description": VOICE_DESCRIPTION,
        "preview_text": str(payload.get("text") or PREVIEW_TEXT),
        "previews": result_previews,
    }
    (destination / "voice-design.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Review {len(result_previews)} previews in {destination}")
    return 0


def save_preview(api_key: str, destination: Path, index: int) -> int:
    metadata_path = destination / "voice-design.json"
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        previews = metadata["previews"]
        selected = next(item for item in previews if int(item["index"]) == index)
    except (OSError, ValueError, KeyError, StopIteration) as exc:
        raise SystemExit(f"Cannot load preview {index} from {metadata_path}: {exc}") from exc
    response = requests.post(
        CREATE_URL,
        headers=request_headers(api_key),
        json={
            "voice_name": str(metadata.get("voice_name") or VOICE_NAME),
            "voice_description": str(metadata.get("voice_description") or VOICE_DESCRIPTION),
            "generated_voice_id": str(selected["generated_voice_id"]),
            "labels": {"project": "chaco", "purpose": "worker_announcer", "version": "v2"},
        },
        timeout=(15, 120),
    )
    if not response.ok:
        raise SystemExit(f"Saving voice failed: {api_error(response)}")
    try:
        voice_id = str(response.json()["voice_id"])
    except (ValueError, KeyError, TypeError) as exc:
        raise SystemExit(f"Voice save returned an unexpected response: {exc}") from exc
    (destination / "saved-voice.json").write_text(
        json.dumps({"voice_id": voice_id, "selected_preview": index}, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Saved Chaco V2 voice. Voice ID: {voice_id}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Create or save Chaco V2 ElevenLabs voice previews.")
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    parser.add_argument("--save-index", type=int, help="Save a previously generated 1-based preview to ElevenLabs.")
    args = parser.parse_args()
    load_local_environment()
    api_key = api_key_or_exit()
    destination = args.output_dir.resolve()
    if args.save_index is not None:
        return save_preview(api_key, destination, args.save_index)
    return design_previews(api_key, destination)


if __name__ == "__main__":
    sys.exit(main())
