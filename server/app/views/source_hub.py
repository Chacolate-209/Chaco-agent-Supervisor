from __future__ import annotations

import asyncio
import io
import tempfile
from pathlib import Path
from typing import Any, Dict

from quart import Blueprint, Response, jsonify, request, send_file

from server.app.extend_util.source_hub.interest_profile import (
    interest_profile_store,
    resolve_search_profile,
)
from server.app.extend_util.source_hub.materials import MATERIAL_STATUSES, materials_service
from server.app.extend_util.source_hub.service import source_hub_service

source_hub_bp = Blueprint("source_hub", __name__, url_prefix="/api/source-hub")


@source_hub_bp.route("/plugins", methods=["GET"])
@source_hub_bp.route("/channels", methods=["GET"])
async def list_plugins():
    """Built-in channels plus user-installed plugins (source/status included)."""
    include_disabled = _bool_arg("include_disabled", True)
    plugins = source_hub_service.list_channels(include_disabled=include_disabled)
    return jsonify({"success": True, "plugins": plugins, "channels": plugins})


@source_hub_bp.route("/plugins/install", methods=["POST"])
async def install_plugin():
    """Install one local plugin zip (multipart field ``file``)."""
    from server.app.extend_util.source_hub.plugin_installer import install_from_zip

    files = await request.files
    upload = files.get("file")
    if upload is None:
        return jsonify({"success": False, "error": "file is required"}), 400
    suffix = Path(str(upload.filename or "plugin.zip")).suffix.lower()
    if suffix != ".zip":
        return jsonify({"success": False, "error": "只支持 zip 插件包"}), 400
    temp_path = ""
    try:
        with tempfile.NamedTemporaryFile(prefix="chaco-plugin-", suffix=".zip", delete=False) as handle:
            temp_path = handle.name
            while True:
                chunk = await upload.read(1024 * 1024)
                if not chunk:
                    break
                handle.write(chunk)
        result = await asyncio.to_thread(install_from_zip, temp_path)
    finally:
        if temp_path:
            try:
                Path(temp_path).unlink(missing_ok=True)
            except Exception:
                pass
    status = 200 if result.get("ok") else 400
    return jsonify({"success": bool(result.get("ok")), **result}), status


@source_hub_bp.route("/plugins/template.zip", methods=["GET"])
async def download_plugin_template():
    from server.app.extend_util.source_hub.plugin_installer import build_template_zip

    data = build_template_zip()
    return send_file(
        io.BytesIO(data),
        mimetype="application/zip",
        as_attachment=True,
        download_name="source-hub-plugin-template.zip",
    )


@source_hub_bp.route("/plugins/<plugin_id>/status", methods=["GET"])
async def plugin_install_status(plugin_id: str):
    from server.app.extend_util.source_hub.plugin_installer import get_install_status

    return jsonify({"success": True, **get_install_status(plugin_id)})


@source_hub_bp.route("/plugins/<plugin_id>/enable", methods=["POST"])
@source_hub_bp.route("/plugins/<plugin_id>/disable", methods=["POST"])
async def set_plugin_enabled(plugin_id: str):
    enabled = request.path.rstrip("/").endswith("/enable")
    try:
        descriptor = source_hub_service.set_enabled(plugin_id, enabled)
    except KeyError:
        return jsonify({"success": False, "error": "channel not found"}), 404
    return jsonify({"success": True, "plugin": descriptor})


@source_hub_bp.route("/plugins/<plugin_id>", methods=["DELETE"])
async def uninstall_plugin(plugin_id: str):
    from server.app.extend_util.source_hub.plugin_installer import uninstall

    result = await asyncio.to_thread(uninstall, plugin_id)
    status = 200 if result.get("ok") else 400
    return jsonify({"success": bool(result.get("ok")), **result}), status


@source_hub_bp.route("/plugins/<plugin_id>/actions", methods=["GET"])
@source_hub_bp.route("/channels/<plugin_id>/actions", methods=["GET"])
async def list_actions(plugin_id: str):
    try:
        actions = source_hub_service.list_actions(plugin_id)
    except KeyError:
        return jsonify({"success": False, "error": "channel not found"}), 404
    return jsonify({"success": True, "actions": actions})


@source_hub_bp.route("/plugins/<plugin_id>/actions/<action>", methods=["POST"])
@source_hub_bp.route("/channels/<plugin_id>/actions/<action>", methods=["POST"])
async def run_action(plugin_id: str, action: str):
    payload = await _json_payload()
    try:
        # Channel plugins perform synchronous network and filesystem work.  Keeping
        # that work on Quart's event loop makes an in-flight feed refresh block all
        # other Source Hub requests (including materials and warehouse browsing).
        result = await asyncio.to_thread(source_hub_service.run_action, plugin_id, action, payload)
    except KeyError:
        return jsonify({"success": False, "error": "channel not found"}), 404
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, "result": result})


@source_hub_bp.route("/profile", methods=["GET"])
async def get_global_profile():
    interest_profile_store.ensure_defaults()
    profile = interest_profile_store.get_global()
    return jsonify({"success": True, "profile": profile.to_dict()})


@source_hub_bp.route("/profile", methods=["PUT", "POST"])
async def save_global_profile():
    payload = await _json_payload()
    body = payload.get("profile") if isinstance(payload.get("profile"), dict) else payload
    try:
        profile = interest_profile_store.save_global(body)
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, "profile": profile.to_dict()})


@source_hub_bp.route("/profile/channels", methods=["GET"])
async def list_channel_specialties():
    rows = [item.to_dict() for item in interest_profile_store.list_specialties()]
    return jsonify({"success": True, "specialties": rows})


@source_hub_bp.route("/profile/channels/<channel_id>", methods=["GET"])
async def get_channel_specialty(channel_id: str):
    specialty = interest_profile_store.get_specialty(channel_id)
    resolved = resolve_search_profile(channel_id).to_dict()
    return jsonify({"success": True, "specialty": specialty.to_dict(), "resolved": resolved})


@source_hub_bp.route("/profile/channels/<channel_id>", methods=["PUT", "POST"])
async def save_channel_specialty(channel_id: str):
    payload = await _json_payload()
    body = payload.get("specialty") if isinstance(payload.get("specialty"), dict) else payload
    try:
        specialty = interest_profile_store.save_specialty(channel_id, body)
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    resolved = resolve_search_profile(channel_id).to_dict()
    return jsonify({"success": True, "specialty": specialty.to_dict(), "resolved": resolved})


@source_hub_bp.route("/profile/channels/<channel_id>/resolved", methods=["GET"])
async def get_resolved_profile(channel_id: str):
    interest_profile_store.ensure_defaults()
    resolved = resolve_search_profile(channel_id).to_dict()
    return jsonify(
        {
            "success": True,
            "resolved": resolved,
            "global": interest_profile_store.get_global().to_dict(),
            "specialty": interest_profile_store.get_specialty(channel_id).to_dict(),
        }
    )


@source_hub_bp.route("/materials/overview", methods=["GET"])
async def materials_overview():
    return jsonify({"success": True, "overview": materials_service.overview()})


@source_hub_bp.route("/worker-inbox", methods=["GET"])
async def worker_inbox():
    """Dedicated reception lane for arbitrary files sent from paired Workers."""
    from server.app.core_tool.delegate_agent.children import list_worker_upload_inbox

    return jsonify(list_worker_upload_inbox(limit=_int_arg("limit", 100)))


@source_hub_bp.route("/materials/weekly", methods=["GET"])
async def weekly_material_report():
    """One week's collected materials (cache), grouped by channel."""
    try:
        result = materials_service.weekly_report(week=_arg("week"), channel=_arg("channel"))
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, **result})


@source_hub_bp.route("/materials", methods=["GET"])
async def list_materials():
    items = materials_service.list_items(
        channel=_arg("channel"),
        status=_arg("status"),
        media_type=_arg("media_type"),
        collection_id=_arg("collection_id"),
        q=_arg("q"),
        limit=_int_arg("limit", 200),
        include_notes=_bool_arg("include_notes", False),
    )
    return jsonify({"success": True, "items": items, "statuses": list(MATERIAL_STATUSES)})


@source_hub_bp.route("/materials", methods=["POST"])
async def save_material():
    payload = await _json_payload()
    try:
        item = materials_service.save_item(
            payload,
            status=str(payload.get("status") or "") or None,
            action=str(payload.get("action") or ""),
            note=str(payload.get("note") or ""),
            collection_ids=payload.get("collection_ids") if isinstance(payload.get("collection_ids"), list) else None,
        )
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, "item": item})


# Static material subpaths must be registered before /materials/<path:item_id>.
@source_hub_bp.route("/materials/collections", methods=["GET"])
async def list_material_collections():
    return jsonify({"success": True, "collections": materials_service.list_collections()})


@source_hub_bp.route("/materials/collections", methods=["POST"])
async def save_material_collection():
    payload = await _json_payload()
    try:
        coll = materials_service.save_collection(payload)
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, "collection": coll})


@source_hub_bp.route("/materials/collections/<collection_id>/items", methods=["POST"])
async def add_material_to_collection(collection_id: str):
    payload = await _json_payload()
    item_id = str(payload.get("item_id") or "").strip()
    try:
        coll = materials_service.add_to_collection(collection_id, item_id)
    except KeyError as exc:
        return jsonify({"success": False, "error": str(exc)}), 404
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, "collection": coll})


@source_hub_bp.route("/materials/archives", methods=["GET"])
async def list_material_archives():
    rows = materials_service.list_archives(
        channel=_arg("channel"),
        limit=_int_arg("limit", 200),
    )
    return jsonify({"success": True, "archives": rows})


@source_hub_bp.route("/materials/migrate-legacy", methods=["POST"])
async def migrate_legacy_materials():
    """Consolidate dual-path leftovers into materials only (idempotent)."""
    force = _bool_payload(await _json_payload(), "force", True)
    result = materials_service.consolidate(force=force)
    return jsonify({"success": bool(result.get("ok")), "result": result})


@source_hub_bp.route("/materials/publish-chaco", methods=["POST"])
async def publish_materials_to_chaco():
    """
    Copy selected materials into system file warehouse (data/chaco)
    so chat / file tools can use them.
    """
    payload = await _json_payload()
    item_ids = payload.get("item_ids") if isinstance(payload.get("item_ids"), list) else []
    if not item_ids:
        return jsonify({"success": False, "error": "item_ids is required"}), 400
    try:
        result = materials_service.publish_to_chaco(
            [str(x) for x in item_ids],
            destination=str(payload.get("destination") or "source_hub"),
            include_stub=_bool_payload(payload, "include_stub", True),
            organize=_bool_payload(payload, "organize", False),
            as_digest=True,
        )
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, **result})


@source_hub_bp.route("/materials/warehouse-recent", methods=["GET"])
async def materials_warehouse_recent():
    """Recent Source Hub → system warehouse (data/chaco) publish records for Home overview."""
    result = materials_service.list_warehouse_recent(
        limit=_int_arg("limit", 30),
        days=_int_arg("days", 14),
        channel=_arg("channel"),
    )
    return jsonify({"success": True, **result})


@source_hub_bp.route("/materials/warehouse-item", methods=["GET"])
async def materials_warehouse_item():
    """Metadata for one warehouse publish (right panel)."""
    try:
        result = materials_service.get_warehouse_item(
            item_id=_arg("item_id"),
            path=_arg("path"),
            channel=_arg("channel"),
        )
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, **result})


@source_hub_bp.route("/materials/warehouse-tree", methods=["GET"])
async def materials_warehouse_tree():
    """File tree under one warehouse publish directory."""
    try:
        result = materials_service.get_warehouse_tree(
            item_id=_arg("item_id"),
            path=_arg("path"),
            channel=_arg("channel"),
        )
    except FileNotFoundError as exc:
        return jsonify({"success": False, "error": str(exc)}), 404
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, **result})


@source_hub_bp.route("/materials/warehouse-file", methods=["GET"])
async def materials_warehouse_file():
    """Text preview for a file under source_hub/."""
    path = _arg("path")
    if not path:
        return jsonify({"success": False, "error": "path is required"}), 400
    try:
        result = materials_service.get_warehouse_file(
            path=path,
            max_chars=_int_arg("max_chars", 80000),
        )
    except FileNotFoundError as exc:
        return jsonify({"success": False, "error": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, **result})


@source_hub_bp.route("/materials/archives/<path:archive_id>/publish-chaco", methods=["POST"])
async def publish_archive_to_chaco(archive_id: str):
    payload = await _json_payload()
    try:
        result = materials_service.publish_archive_to_chaco(
            archive_id,
            destination=str(payload.get("destination") or "source_hub/archives"),
        )
    except KeyError:
        return jsonify({"success": False, "error": "archive not found"}), 404
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, **result})


@source_hub_bp.route("/materials/<path:item_id>/status", methods=["PUT", "POST"])
async def update_material_status(item_id: str):
    payload = await _json_payload()
    status = str(payload.get("status") or "").strip()
    try:
        item = materials_service.update_status(item_id, status)
    except KeyError:
        return jsonify({"success": False, "error": "material not found"}), 404
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, "item": item})


@source_hub_bp.route("/materials/<path:item_id>/notes", methods=["GET"])
async def list_material_notes(item_id: str):
    if materials_service.get_item(item_id) is None:
        return jsonify({"success": False, "error": "material not found"}), 404
    notes = materials_service.list_notes(item_id, limit=_int_arg("limit", 100))
    return jsonify({"success": True, "notes": notes, "count": len(notes)})


@source_hub_bp.route("/materials/<path:item_id>/notes", methods=["POST"])
async def add_material_note(item_id: str):
    payload = await _json_payload()
    try:
        note = materials_service.add_note(
            item_id,
            str(payload.get("content") or payload.get("note") or ""),
            note_type=str(payload.get("note_type") or "note"),
            author=str(payload.get("author") or "user"),
        )
    except KeyError:
        return jsonify({"success": False, "error": "material not found"}), 404
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    return jsonify({"success": True, "note": note})


@source_hub_bp.route("/materials/<path:item_id>", methods=["GET"])
async def get_material(item_id: str):
    item = materials_service.get_item(item_id)
    if item is None:
        return jsonify({"success": False, "error": "material not found"}), 404
    return jsonify({"success": True, "item": item})


@source_hub_bp.route("/materials/<path:item_id>", methods=["DELETE"])
async def delete_material(item_id: str):
    ok = materials_service.delete_item(item_id)
    if not ok:
        return jsonify({"success": False, "error": "material not found"}), 404
    return jsonify({"success": True})


@source_hub_bp.route("/kb/ingest", methods=["POST"])
async def kb_ingest():
    """
    Unified host channel for knowledge-base related flow.
    Current topic_news routes remain unchanged; this is an aggregation wrapper.
    """
    payload = await _json_payload()
    channel = str(payload.get("channel") or payload.get("plugin_id") or "").strip()
    mode = str(payload.get("mode") or "passthrough").strip() or "passthrough"
    body = payload.get("payload") if isinstance(payload.get("payload"), dict) else payload
    result = source_hub_service.kb_ingest(channel, mode=mode, payload=body)
    status = 200 if result.get("ok") else 400
    return jsonify({"success": bool(result.get("ok")), **result}), status


@source_hub_bp.route("/plugins/bilibili/qrcode.png", methods=["GET"])
async def bilibili_qrcode_image():
    """Serve current Bilibili QR login image from materials data dir."""
    try:
        from server.app.extend_util.source_hub.plugins.bilibili.auth_session import qr_path

        path = qr_path()
        if not path.is_file():
            return jsonify({"success": False, "error": "qrcode not ready"}), 404
        try:
            return await send_file(path, mimetype="image/png")
        except Exception:
            return Response(path.read_bytes(), mimetype="image/png")
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@source_hub_bp.route("/plugins/bilibili/transcripts/<bvid>.txt", methods=["GET"])
async def bilibili_transcript_download(bvid: str):
    """Download the retained original transcript as UTF-8 text."""
    try:
        from server.app.extend_util.source_hub.plugins.bilibili.service import read_video_study

        study = read_video_study(bvid)
        transcript = dict(study.get("transcript") or {})
        text = str(transcript.get("text") or "")
        if not text:
            return jsonify({"success": False, "error": "transcript not found"}), 404
        response = Response(text, mimetype="text/plain; charset=utf-8")
        response.headers["Content-Disposition"] = f'attachment; filename="{study["bvid"]}-transcript.txt"'
        return response
    except ValueError:
        return jsonify({"success": False, "error": "invalid bvid"}), 400
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


async def _json_payload() -> Dict[str, Any]:
    try:
        data = await request.get_json(force=True, silent=True)
    except Exception:
        data = None
    return dict(data or {})


def _arg(name: str, default: str = "") -> str:
    value = request.args.get(name)
    if value is None:
        return default
    return str(value)


def _bool_arg(name: str, default: bool = False) -> bool:
    raw = request.args.get(name)
    if raw is None:
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "y", "on"}


def _bool_payload(payload: Dict[str, Any], name: str, default: bool = False) -> bool:
    if name not in payload:
        return default
    value = payload.get(name)
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _int_arg(name: str, default: int = 0) -> int:
    raw = request.args.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return int(raw)
    except Exception:
        return default
