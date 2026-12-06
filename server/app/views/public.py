import mimetypes
from quart import Blueprint, jsonify, send_file, request
from server.app.core_tool.file.chaco_file_manager import chaco_manager
from server.app.security.download_auth import (
    issue_download_ticket,
    verify_download_ticket,
    verify_login_password_attempt,
)
mod = Blueprint('public', __name__, url_prefix='/api/public')


@mod.route('/download', methods=['GET'])
async def download_public_file():
    """下载当前公开的文件（检查5分钟时间限制）"""
    try:
        # 获取公开文件路径（自动检查时间限制）
        public_file = chaco_manager.get_public_file()
        
        if not public_file:
            # 检查是否是因为过期
            remaining_time = chaco_manager.get_public_file_remaining_time()
            if remaining_time is not None and remaining_time == 0:
                return jsonify({
                    "success": False,
                    "error": "公开文件下载时间已过期（5分钟限制）",
                    "expired": True
                }), 410  # 410 Gone - 资源已过期
            else:
                return jsonify({
                    "success": False,
                    "error": "当前没有公开的文件可供下载"
                }), 404
        
        # 检查文件是否存在
        if not chaco_manager.file_exists(public_file):
            return jsonify({
                "success": False,
                "error": "公开文件不存在"
            }), 404
        
        # 获取文件的绝对路径
        abs_path, _ = chaco_manager.normalize_path(public_file)
        if not verify_download_ticket(str(request.args.get("ticket") or ""), public_file):
            return jsonify({"success": False, "error": "下载验证已失效，请重新输入登录密码"}), 401
        
        # 获取 MIME 类型
        mime_type, _ = mimetypes.guess_type(str(abs_path))
        if mime_type is None:
            mime_type = 'application/octet-stream'
        
        # 发送文件
        return await send_file(
            str(abs_path),
            mimetype=mime_type,
            as_attachment=True,
            attachment_filename=abs_path.name
        )
        
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


@mod.route('/download/file', methods=['GET'])
async def download_file_by_path():
    """按相对路径下载 Chaco 文件夹中的文件"""
    try:
        rel_path = request.args.get('path', '').strip()
        if not rel_path:
            return jsonify({"success": False, "error": "缺少 path 参数"}), 400

        # 安全校验：禁止路径穿越
        if '..' in rel_path:
            return jsonify({"success": False, "error": "非法路径"}), 403

        if not chaco_manager.file_exists(rel_path):
            return jsonify({"success": False, "error": "文件不存在"}), 404

        abs_path, _ = chaco_manager.normalize_path(rel_path)

        # 二次校验：确保解析后的绝对路径仍在 chaco_folder 内
        try:
            abs_path.resolve().relative_to(chaco_manager.chaco_folder.resolve())
        except ValueError:
            return jsonify({"success": False, "error": "非法路径"}), 403
        if not verify_download_ticket(str(request.args.get("ticket") or ""), rel_path):
            return jsonify({"success": False, "error": "下载验证已失效，请重新输入登录密码"}), 401

        mime_type, _ = mimetypes.guess_type(str(abs_path))
        if mime_type is None:
            mime_type = 'application/octet-stream'

        return await send_file(
            str(abs_path),
            mimetype=mime_type,
            as_attachment=True,
            attachment_filename=abs_path.name
        )
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@mod.route('/download/authorize', methods=['POST'])
async def authorize_public_download():
    """Password confirmation for legacy/public download surfaces."""
    payload = await request.get_json(silent=True) or {}
    rel_path = str(payload.get("path") or chaco_manager.get_public_file() or "").strip()
    if ".." in rel_path.replace("\\", "/"):
        return jsonify({"success": False, "error": "非法路径"}), 403
    if not rel_path or not chaco_manager.file_exists(rel_path):
        return jsonify({"success": False, "error": "文件不存在"}), 404
    abs_path, _ = chaco_manager.normalize_path(rel_path)
    try:
        abs_path.resolve().relative_to(chaco_manager.chaco_folder.resolve())
    except ValueError:
        return jsonify({"success": False, "error": "非法路径"}), 403
    valid, retry_after = verify_login_password_attempt(
        str(payload.get("password") or ""),
        f"public:{request.remote_addr or 'unknown'}",
    )
    if retry_after:
        response = jsonify({"success": False, "error": "尝试次数过多，请稍后再试", "retry_after": retry_after})
        response.headers["Retry-After"] = str(retry_after)
        return response, 429
    if not valid:
        return jsonify({"success": False, "error": "登录密码错误"}), 401
    response = jsonify(
        {"success": True, "path": rel_path, "ticket": issue_download_ticket(rel_path), "expires_in": 180}
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@mod.route('/info', methods=['GET'])
async def get_public_info():
    """获取公开文件信息（包含剩余下载时间）"""
    try:
        public_file = chaco_manager.get_public_file()
        remaining_time = chaco_manager.get_public_file_remaining_time()
        
        if not public_file:
            return jsonify({
                "success": False,
                "message": "当前没有公开的文件",
                "public_file": None,
                "remaining_seconds": 0,
                "expired": True
            })
        
        # 获取文件信息
        file_info = chaco_manager.get_file_info(public_file)
        
        if not file_info.get('exists', False):
            return jsonify({
                "success": False,
                "error": "公开文件不存在",
                "public_file": public_file
            }), 404
        
        return jsonify({
            "success": True,
            "public_file": public_file,
            "file_info": file_info,
            "remaining_seconds": remaining_time,
            "expired": remaining_time == 0 if remaining_time is not None else True,
            "download_url": "/api/public/download",
            "download_authorize_url": "/api/public/download/authorize"
        })
        
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500
