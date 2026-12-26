"""System settings, backups and the local download password.

The former account/login API was removed: this is a single-user local app and
no endpoint needed a session.  What remains here is configuration and file
maintenance, plus the one local password used to confirm file downloads.
"""

from __future__ import annotations

import io
import os
from datetime import datetime

from dotenv import load_dotenv, set_key
from quart import Blueprint, request, jsonify, send_file

from server.app.runtime import get_env_path
from server.app.runtime.desktop_migration import (
    build_settings_export_payload,
    collect_desktop_readiness,
    sanitize_imported_settings,
)
from server.app.runtime.portable_backup import (
    PortableBackupError,
    portable_backup_service,
)
from server.app.prompt.chat_expression_config import (
    get_chat_expression_config,
    get_chat_expression_config_path,
    get_chat_expression_defaults,
    save_chat_expression_config,
)
from server.app.security.download_auth import verify_login_password_attempt
from server.app.security.local_password import set_download_password, verify_download_password

mod = Blueprint('user', __name__, url_prefix='/api/user')
ENV_PATH = get_env_path()

SETTINGS_SECTIONS = [
    {
        "key": "keys",
        "title": "系统模型",
        "desc": "主管对话、资料整理与系统推理使用的默认模型。",
        "fields": [
            {"name": "SYSTEM_LLM_API_KEY", "label": "系统 API Key", "type": "password"},
            {"name": "SYSTEM_LLM_BASE_URL", "label": "系统 Base URL", "type": "text"},
            {"name": "SYSTEM_LLM_MODEL_NAME", "label": "系统 Model Name", "type": "text"},
        ],
    },
    {
        "key": "tool_llm",
        "title": "工具 LLM",
        "desc": "用于子任务与工具执行的模型配置。",
        "fields": [
            {"name": "TOOL_LLM_API_KEY", "label": "API Key", "type": "password"},
            {"name": "TOOL_LLM_BASE_URL", "label": "Base URL", "type": "text"},
            {"name": "TOOL_LLM_MODEL_NAME", "label": "Model Name", "type": "text"},
        ],
    },
    {
        "key": "vision_llm",
        "title": "视觉 LLM",
        "desc": "用于图像理解与多模态能力。",
        "fields": [
            {"name": "VISION_LLM_API_KEY", "label": "API Key", "type": "password"},
            {"name": "VISION_LLM_BASE_URL", "label": "Base URL", "type": "text"},
            {"name": "VISION_LLM_MODEL_NAME", "label": "Model Name", "type": "text"},
        ],
    },
]
SETTINGS_FIELDS = {
    field["name"]: field
    for section in SETTINGS_SECTIONS
    for field in section.get("fields", [])
    if isinstance(field, dict) and field.get("name")
}


def _normalize_env_value(raw_value, field_type: str) -> str:
    if field_type == "bool":
        if isinstance(raw_value, bool):
            return "true" if raw_value else "false"
        value = str(raw_value or "").strip().lower()
        return "true" if value in {"1", "true", "yes", "on"} else "false"
    if field_type == "number":
        value = str(raw_value or "").strip()
        if not value:
            return ""
        try:
            return str(int(float(value)))
        except Exception:
            return ""
    return str(raw_value or "").strip()


def _load_settings_values() -> dict:
    load_dotenv(ENV_PATH, override=False)
    values = {}
    for key in SETTINGS_FIELDS:
        values[key] = os.getenv(key, "")
    return values


def _apply_settings(values: dict) -> dict:
    if not isinstance(values, dict):
        return {}

    normalized = {}
    for key, raw_value in values.items():
        field = SETTINGS_FIELDS.get(str(key))
        if not field:
            continue
        normalized[str(key)] = _normalize_env_value(raw_value, str(field.get("type") or "text"))

    if not normalized:
        return {}

    ENV_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not ENV_PATH.exists():
        ENV_PATH.write_text("", encoding="utf-8")

    for key, value in normalized.items():
        set_key(str(ENV_PATH), key, value)
        os.environ[key] = value

    return normalized


@mod.route('/settings', methods=['GET'])
async def get_settings():
    values = _load_settings_values()
    return jsonify({
        "success": True,
        "sections": SETTINGS_SECTIONS,
        "values": values,
    })


@mod.route('/settings', methods=['PUT'])
async def save_settings():
    data = await request.get_json() or {}
    values = data.get("values") if isinstance(data.get("values"), dict) else data
    updated = _apply_settings(values if isinstance(values, dict) else {})
    current_values = _load_settings_values()
    return jsonify({
        "success": True,
        "message": "配置已保存到 .env，部分配置需要重启服务后生效",
        "updated_keys": sorted(updated.keys()),
        "values": current_values,
    })


@mod.route('/settings/export', methods=['GET'])
async def export_settings():
    values = _load_settings_values()
    export_payload = build_settings_export_payload(values, SETTINGS_FIELDS.keys())
    return jsonify({
        "success": True,
        "export": export_payload,
        "ignored_keys": export_payload.get("ignored_keys", []),
    })


@mod.route('/settings/import', methods=['POST'])
async def import_settings():
    data = await request.get_json() or {}
    imported = sanitize_imported_settings(data, SETTINGS_FIELDS.keys())
    values = imported.get("settings") or {}
    if not values:
        return jsonify({
            "success": False,
            "message": "No importable settings found in payload",
            "ignored_keys": imported.get("ignored_keys", []),
            "unknown_keys": imported.get("unknown_keys", []),
        }), 400

    updated = _apply_settings(values)
    current_values = _load_settings_values()
    return jsonify({
        "success": True,
        "message": "Settings imported into desktop env",
        "updated_keys": sorted(updated.keys()),
        "ignored_keys": imported.get("ignored_keys", []),
        "unknown_keys": imported.get("unknown_keys", []),
        "values": current_values,
    })


@mod.route('/download-password', methods=['POST'])
async def change_download_password():
    """Change the local password used to confirm file downloads.

    There is no account session any more; the current password itself is the
    confirmation, and the same attempt limiter protects it from brute force.
    """
    data = await request.get_json() or {}
    current_password = str(data.get('current_password') or '')
    new_password = str(data.get('new_password') or '')
    if not current_password:
        return jsonify({"success": False, "message": "请输入当前密码"}), 400
    if not new_password.strip():
        return jsonify({"success": False, "message": "新密码不能为空"}), 400

    client_key = f"download-password-change:{request.remote_addr or 'unknown'}"
    valid, retry_after = verify_login_password_attempt(current_password, client_key)
    if retry_after:
        response = jsonify({"success": False, "message": "尝试次数过多，请稍后再试", "retry_after": retry_after})
        response.headers["Retry-After"] = str(retry_after)
        return response, 429
    if not valid:
        return jsonify({"success": False, "message": "当前密码错误"}), 401

    set_download_password(new_password)
    return jsonify({"success": True, "message": "下载密码已更新"})


@mod.route('/data-backup/status', methods=['GET'])
async def get_data_backup_status():
    try:
        return jsonify({
            "success": True,
            "backup": portable_backup_service.status(),
        })
    except Exception as exc:
        return jsonify({"success": False, "message": str(exc)}), 500


@mod.route('/data-backup/export', methods=['GET'])
async def export_data_backup():
    try:
        payload, manifest = portable_backup_service.export_archive()
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
        filename = f'chaco-memory-roles-{stamp}.chaco-backup'
        response = await send_file(
            io.BytesIO(payload),
            mimetype='application/zip',
            as_attachment=True,
            attachment_filename=filename,
        )
        response.headers['X-Chaco-Backup-Version'] = str(manifest.get('format_version') or 1)
        response.headers['Cache-Control'] = 'no-store'
        return response
    except PortableBackupError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        return jsonify({"success": False, "message": f"导出失败：{exc}"}), 500


@mod.route('/data-backup/import', methods=['POST'])
async def import_data_backup():
    try:
        files = await request.files
        uploaded = files.get('file') if files else None
        if uploaded is None:
            return jsonify({"success": False, "message": "请选择 Chaco 备份文件"}), 400
        payload = uploaded.read()
        result = portable_backup_service.import_archive(payload)
        return jsonify(result)
    except PortableBackupError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    except Exception as exc:
        return jsonify({"success": False, "message": f"导入失败：{exc}"}), 500


@mod.route('/chat-expression-config', methods=['GET'])
async def get_chat_expression_prompt_config():
    config_path = get_chat_expression_config_path()
    return jsonify({
        "success": True,
        "config": get_chat_expression_config(),
        "default_config": get_chat_expression_defaults(),
        "config_path": str(config_path),
        "config_exists": config_path.exists(),
    })


@mod.route('/chat-expression-config', methods=['PUT'])
async def update_chat_expression_prompt_config():
    data = await request.get_json() or {}
    payload = data.get("config") if isinstance(data.get("config"), dict) else data
    try:
        saved = save_chat_expression_config(payload)
    except ValueError as exc:
        return jsonify({
            "success": False,
            "message": str(exc),
        }), 400
    return jsonify({
        "success": True,
        "message": "聊天表述提示词已保存，新的聊天会立即使用。",
        "config": saved,
        "default_config": get_chat_expression_defaults(),
        "config_path": str(get_chat_expression_config_path()),
        "config_exists": True,
    })


@mod.route('/desktop-readiness', methods=['GET'])
async def get_desktop_readiness():
    return jsonify({
        "success": True,
        "readiness": collect_desktop_readiness(),
    })


@mod.route('/llm-vendors', methods=['GET'])
async def list_llm_vendors_route():
    """Vendor presets for the model settings (Base URL + model discovery)."""
    from server.app.core_tool.core.llm_vendors import list_llm_vendors

    return jsonify({"success": True, "vendors": list_llm_vendors()})


@mod.route('/llm-vendors/models', methods=['POST'])
async def llm_vendor_models_route():
    """Proxy a vendor's /models call so the settings page never hits CORS."""
    import asyncio

    from server.app.core_tool.core.llm_vendors import fetch_vendor_models

    payload = await request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        payload = {}
    result = await asyncio.to_thread(
        fetch_vendor_models,
        str(payload.get("vendor") or "").strip(),
        api_key=str(payload.get("apiKey") or "").strip(),
        base_url=str(payload.get("baseUrl") or "").strip(),
    )
    return jsonify(result), (200 if result.get("success") else 400)
