from __future__ import annotations

import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from quart import Blueprint, jsonify, request

from server.app.core_tool.agent_toolkit.capability_skill.builder import SkillBuilderService
from server.app.core_tool.agent_toolkit.capability_skill.manager import SkillManager


skills_bp = Blueprint("skills", __name__, url_prefix="/api/skills")

skill_manager = SkillManager()
skill_builder = SkillBuilderService(store=skill_manager.store)

_UPLOAD_IGNORED_NAMES = {"__MACOSX", ".DS_Store"}


def _coerce_bool(value: Any, *, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if not text:
        return default
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return default


def _normalize_upload_relative_path(value: Any) -> Path:
    raw = str(value or "").strip().replace("\\", "/").lstrip("/")
    pure = PurePosixPath(raw)
    if any(part == ".." for part in pure.parts):
        raise ValueError("invalid uploaded file path")
    parts = [part for part in pure.parts if part not in {"", ".", ".."}]
    if not parts:
        raise ValueError("invalid uploaded file path")
    return Path(*parts)


def _iter_visible_entries(root: Path) -> list[Path]:
    entries: list[Path] = []
    for child in root.iterdir():
        name = child.name
        if name in _UPLOAD_IGNORED_NAMES or name.startswith("."):
            continue
        entries.append(child)
    return entries


def _resolve_uploaded_source_root(root: Path) -> Path:
    current = root.resolve()
    while True:
        if (current / "SKILL.md").exists() or (current / "capability.json").exists():
            return current
        entries = _iter_visible_entries(current)
        dirs = [item for item in entries if item.is_dir()]
        files = [item for item in entries if item.is_file()]
        if len(dirs) == 1 and not files:
            current = dirs[0].resolve()
            continue
        break
    raise ValueError("uploaded package must contain SKILL.md or capability.json")


async def _save_uploaded_skill_tree(files: Any, target_dir: Path) -> Path:
    file_list = files.getlist("files") if hasattr(files, "getlist") else []
    if not file_list:
        raise ValueError("missing uploaded files")
    saved = 0
    for file_storage in file_list:
        filename = str(getattr(file_storage, "filename", "") or "").strip()
        if not filename:
            continue
        rel_path = _normalize_upload_relative_path(filename)
        destination = (target_dir / rel_path).resolve()
        try:
            destination.relative_to(target_dir.resolve())
        except Exception as exc:
            raise ValueError(f"invalid uploaded path: {filename}") from exc
        destination.parent.mkdir(parents=True, exist_ok=True)
        await file_storage.save(str(destination))
        saved += 1
    if saved <= 0:
        raise ValueError("missing uploaded files")
    return _resolve_uploaded_source_root(target_dir)


def _extract_zip_to_dir(zip_path: Path, target_dir: Path) -> Path:
    with zipfile.ZipFile(zip_path, "r") as archive:
        members = [item for item in archive.infolist() if not item.is_dir()]
        if not members:
            raise ValueError("archive is empty")
        for member in members:
            rel_path = _normalize_upload_relative_path(member.filename)
            destination = (target_dir / rel_path).resolve()
            try:
                destination.relative_to(target_dir.resolve())
            except Exception as exc:
                raise ValueError(f"invalid archive path: {member.filename}") from exc
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member, "r") as src, destination.open("wb") as dst:
                shutil.copyfileobj(src, dst)
    return _resolve_uploaded_source_root(target_dir)


@skills_bp.route("/", methods=["GET"])
async def list_skills():
    return jsonify({"skills": skill_manager.list()})


@skills_bp.route("/scripts", methods=["GET"])
async def list_scripts():
    return jsonify({"scripts": skill_manager.list_scripts()})


@skills_bp.route("/render", methods=["POST"])
async def render_skill():
    payload = await request.get_json() or {}
    spec = payload.get("spec") if isinstance(payload, dict) and "spec" in payload else payload
    if not isinstance(spec, dict):
        return jsonify({"error": "spec must be object"}), 400
    return jsonify(skill_manager.render(spec))


@skills_bp.route("/builder/session", methods=["POST"])
async def create_builder_session():
    payload = await request.get_json() or {}
    if not isinstance(payload, dict):
        payload = {}
    initial_spec = payload.get("initial_spec") if isinstance(payload.get("initial_spec"), dict) else payload.get("spec")
    seed_messages = payload.get("messages") if isinstance(payload.get("messages"), list) else None
    session = skill_builder.create_session(
        initial_spec=initial_spec if isinstance(initial_spec, dict) else None,
        seed_messages=seed_messages,
    )
    return jsonify({"session": session}), 201


@skills_bp.route("/builder/session/<session_id>", methods=["GET"])
async def get_builder_session(session_id: str):
    try:
        session = skill_builder.get_session(session_id=session_id)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 404
    return jsonify({"session": session})


@skills_bp.route("/builder/session/<session_id>/propose", methods=["POST"])
async def propose_builder_session(session_id: str):
    payload = await request.get_json() or {}
    if not isinstance(payload, dict):
        payload = {}
    user_input = str(payload.get("user_input") or payload.get("message") or "").strip()
    current_spec = payload.get("current_spec") if isinstance(payload.get("current_spec"), dict) else None
    try:
        session = skill_builder.propose(session_id=session_id, user_input=user_input, current_spec=current_spec)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"session": session})


@skills_bp.route("/builder/session/<session_id>/apply", methods=["POST"])
async def apply_builder_session(session_id: str):
    try:
        session = skill_builder.apply_proposal(session_id=session_id)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"session": session})


@skills_bp.route("/builder/session/<session_id>/commit", methods=["POST"])
async def commit_builder_session(session_id: str):
    payload = await request.get_json() or {}
    if not isinstance(payload, dict):
        payload = {}
    try:
        result = skill_builder.commit(session_id=session_id)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(result), 201


@skills_bp.route("/builder/session/<session_id>", methods=["DELETE"])
async def delete_builder_session(session_id: str):
    ok = skill_builder.delete_session(session_id=session_id)
    if not ok:
        return jsonify({"error": "session not found"}), 404
    return jsonify({"success": True})


@skills_bp.route("/<skill_id>", methods=["GET"])
async def get_skill(skill_id: str):
    item = skill_manager.get(skill_id)
    if not item:
        return jsonify({"error": "skill not found"}), 404
    return jsonify({"skill": item})


@skills_bp.route("/", methods=["POST"])
async def create_skill():
    payload = await request.get_json() or {}
    if not isinstance(payload, dict):
        return jsonify({"error": "payload must be object"}), 400
    spec = payload.get("spec") if "spec" in payload else payload
    if not isinstance(spec, dict):
        return jsonify({"error": "spec must be object"}), 400
    try:
        saved = skill_manager.upsert(spec)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    return jsonify({"skill": saved}), 201


@skills_bp.route("/<skill_id>", methods=["PUT"])
async def update_skill(skill_id: str):
    payload = await request.get_json() or {}
    if not isinstance(payload, dict):
        return jsonify({"error": "payload must be object"}), 400
    spec = payload.get("spec") if "spec" in payload else payload
    if not isinstance(spec, dict):
        return jsonify({"error": "spec must be object"}), 400

    # Ensure identity is stable.
    spec["skill_id"] = skill_id
    try:
        saved = skill_manager.upsert(spec)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    return jsonify({"skill": saved})


@skills_bp.route("/<skill_id>", methods=["DELETE"])
async def delete_skill(skill_id: str):
    ok = skill_manager.delete(skill_id)
    if not ok:
        return jsonify({"error": "skill not found"}), 404
    return jsonify({"success": True})


@skills_bp.route("/install", methods=["POST"])
async def install_skill():
    """Install a skill from GitHub (best-effort)."""
    payload = await request.get_json() or {}
    if not isinstance(payload, dict):
        return jsonify({"error": "payload must be object"}), 400
    repo = payload.get("repo") or ""
    path = payload.get("path") or ""
    ref = payload.get("ref") or "main"
    skill_id = payload.get("skill_id") or payload.get("name")
    display_name = payload.get("display_name")
    description = payload.get("description")
    method = payload.get("method") or "git"
    force_generate = _coerce_bool(payload.get("force_generate"), default=True)
    normalized_skill_id = str(skill_id).strip() if skill_id is not None else ""
    normalized_display_name = str(display_name).strip() if display_name is not None else ""
    normalized_description = str(description).strip() if description is not None else ""
    try:
        result = skill_manager.install_from_github(
            repo=str(repo),
            path=str(path),
            ref=str(ref),
            skill_id=normalized_skill_id or None,
            display_name=normalized_display_name or None,
            description=normalized_description or None,
            method=str(method),
            force_generate=force_generate,
        )
    except FileExistsError as exc:
        return jsonify({"error": str(exc)}), 409
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    return jsonify(result), 201


@skills_bp.route("/import", methods=["POST"])
async def import_skill():
    """Import a local skill folder into the shared store."""
    payload = await request.get_json() or {}
    if not isinstance(payload, dict):
        return jsonify({"error": "payload must be object"}), 400
    src_dir = payload.get("src_dir") or payload.get("path") or ""
    skill_id = payload.get("skill_id") or payload.get("name")
    display_name = payload.get("display_name")
    description = payload.get("description")
    force_generate = _coerce_bool(payload.get("force_generate"), default=True)
    normalized_skill_id = str(skill_id).strip() if skill_id is not None else ""
    normalized_display_name = str(display_name).strip() if display_name is not None else ""
    normalized_description = str(description).strip() if description is not None else ""
    if not src_dir:
        return jsonify({"error": "missing src_dir"}), 400
    try:
        result = skill_manager.import_from_local_path(
            src_dir=str(src_dir),
            skill_id=normalized_skill_id or None,
            display_name=normalized_display_name or None,
            description=normalized_description or None,
            force_generate=force_generate,
        )
    except FileNotFoundError as exc:
        return jsonify({"error": str(exc)}), 404
    except FileExistsError as exc:
        return jsonify({"error": str(exc)}), 409
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    return jsonify(result), 201


@skills_bp.route("/upload", methods=["POST"])
async def upload_skill_package():
    files = await request.files
    form = await request.form
    if not files:
        return jsonify({"error": "missing uploaded package"}), 400

    skill_id = str(form.get("skill_id") or "").strip() or None
    display_name = str(form.get("display_name") or "").strip() or None
    description = str(form.get("description") or "").strip() or None
    force_generate = _coerce_bool(form.get("force_generate"), default=True)

    try:
        with tempfile.TemporaryDirectory(prefix="skill_upload_") as tmp:
            upload_root = Path(tmp) / "pkg"
            upload_root.mkdir(parents=True, exist_ok=True)

            if "archive" in files and getattr(files["archive"], "filename", None):
                archive = files["archive"]
                archive_name = str(archive.filename or "").strip()
                if not archive_name.lower().endswith(".zip"):
                    return jsonify({"error": "only .zip archive is supported"}), 400
                archive_path = upload_root / "package.zip"
                await archive.save(archive_path)
                source_dir = _extract_zip_to_dir(archive_path, upload_root / "unzipped")
            else:
                source_dir = await _save_uploaded_skill_tree(files, upload_root / "uploaded")

            result = skill_manager.import_from_local_path(
                src_dir=str(source_dir),
                skill_id=skill_id,
                display_name=display_name,
                description=description,
                force_generate=force_generate,
            )
    except FileExistsError as exc:
        return jsonify({"error": str(exc)}), 409
    except FileNotFoundError as exc:
        return jsonify({"error": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except zipfile.BadZipFile:
        return jsonify({"error": "invalid zip archive"}), 400
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500

    return jsonify(result), 201


@skills_bp.route("/<skill_id>/generate", methods=["POST"])
async def generate_skill_capability(skill_id: str):
    payload = await request.get_json() or {}
    if not isinstance(payload, dict):
        payload = {}
    force = bool(payload.get("force", True))
    try:
        result = skill_manager.auto_generate_spec(skill_id=skill_id, force=force)
    except FileNotFoundError as exc:
        return jsonify({"error": str(exc)}), 404
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    return jsonify(result)
