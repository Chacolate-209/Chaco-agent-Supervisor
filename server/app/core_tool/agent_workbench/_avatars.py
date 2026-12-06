from __future__ import annotations

import logging
import struct
import time
import zlib
from pathlib import Path
from typing import Any, Dict, List, Tuple

logger = logging.getLogger("AgentWorkbenchService")

class AvatarMixin:
    def list_avatar_catalog(self) -> Dict[str, Any]:
        self._ensure_builtin_avatar_files()
        return {
            "success": True,
            "avatars": [
                {
                    "type": "builtin",
                    "value": str(spec["id"]),
                    "id": str(spec["id"]),
                    "label": str(spec.get("label") or spec["id"]),
                    "url": self._avatar_url("builtin", str(spec["id"])),
                }
                for spec in self.BUILTIN_AVATAR_SPECS
            ],
        }

    def upload_profile_avatar(self, agent_id: str, files: Any) -> Dict[str, Any]:
        key = str(agent_id or "").strip()
        if not key:
            raise ValueError("agent_id 不能为空")
        with self._lock:
            agents = self._read_agents()
            if not any(isinstance(item, dict) and str(item.get("id")) == key for item in agents):
                raise ValueError("智能体不存在")

        file_storage = self._first_file_storage(files, preferred_names=("file", "avatar", "image"))
        if file_storage is None:
            raise ValueError("missing avatar file")
        raw_name = str(getattr(file_storage, "filename", "") or "").strip()
        suffix = Path(raw_name).suffix.lower()
        if suffix == ".jpeg":
            suffix = ".jpg"
        if suffix not in self.AVATAR_ALLOWED_EXTENSIONS:
            raise ValueError("仅支持 png、jpg、jpeg、webp 头像")
        data = file_storage.read()
        if not isinstance(data, (bytes, bytearray)) or not data:
            raise ValueError("头像文件为空")
        if len(data) > self.AVATAR_UPLOAD_MAX_BYTES:
            raise ValueError("头像文件不能超过 2MB")
        if not self._looks_like_image_bytes(bytes(data), suffix):
            raise ValueError("头像文件格式不正确")

        safe_agent_id = self._safe_agent_id(key)
        filename = f"{safe_agent_id}_{int(time.time() * 1000)}{suffix}"
        target = (self.upload_avatar_root / filename).resolve()
        upload_root = self.upload_avatar_root.resolve()
        try:
            target.relative_to(upload_root)
        except Exception:
            raise ValueError("invalid avatar file name")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(bytes(data))

        with self._lock:
            agents = self._read_agents()
            index = next(
                (i for i, item in enumerate(agents) if isinstance(item, dict) and str(item.get("id")) == key),
                -1,
            )
            if index < 0:
                try:
                    target.unlink()
                except OSError:
                    pass
                raise ValueError("智能体不存在")
            current = dict(agents[index])
            current["avatar_type"] = "upload"
            current["avatar_value"] = filename
            agents[index] = current
            self._write_agents(agents)
            profile = self._format_profile(current)
        self._cleanup_agent_avatar_uploads(safe_agent_id, keep_filename=filename)
        return {"success": True, "avatar": profile.get("avatar") or {}, "profile": profile}

    def resolve_avatar_file(self, avatar_type: str, filename: str) -> Path:
        kind = str(avatar_type or "").strip().lower()
        if kind in {"built-in", "built_in"}:
            kind = "builtin"
        safe_name = self._safe_filename(filename, fallback="")
        if not safe_name:
            raise ValueError("avatar file not found")
        if kind == "builtin":
            avatar_id = Path(safe_name).stem
            if avatar_id not in self._builtin_avatar_ids():
                raise ValueError("avatar file not found")
            self._ensure_builtin_avatar_files()
            target = (self.builtin_avatar_root / f"{avatar_id}.png").resolve()
            root = self.builtin_avatar_root.resolve()
        elif kind == "uploads":
            target = (self.upload_avatar_root / safe_name).resolve()
            root = self.upload_avatar_root.resolve()
        else:
            raise ValueError("avatar file not found")
        try:
            target.relative_to(root)
        except Exception:
            raise ValueError("avatar file not found")
        if not target.exists() or not target.is_file():
            raise ValueError("avatar file not found")
        return target

    @staticmethod
    def _payload_has_avatar(payload: Dict[str, Any]) -> bool:
        return any(
            field in payload
            for field in (
                "avatar_type",
                "avatar_kind",
                "avatar_value",
                "avatar_id",
                "avatar_path",
            )
        )

    def _format_avatar(self, profile: Dict[str, Any]) -> Dict[str, str]:
        avatar_type = str(profile.get("avatar_type") or profile.get("avatar_kind") or "").strip().lower()
        avatar_value = str(
            profile.get("avatar_value")
            or profile.get("avatar_id")
            or profile.get("avatar_path")
            or ""
        ).strip()
        try:
            avatar_type, avatar_value = self._normalize_avatar_selection(
                avatar_type,
                avatar_value,
                agent_id=str(profile.get("id") or profile.get("name") or ""),
                strict=False,
            )
        except Exception:
            avatar_type = "builtin"
            avatar_value = self._default_builtin_avatar_id(str(profile.get("id") or profile.get("name") or ""))
        return {
            "type": avatar_type,
            "value": avatar_value,
            "url": self._avatar_url(avatar_type, avatar_value),
            "label": self._avatar_label(avatar_type, avatar_value),
        }

    def _normalize_avatar_selection(
        self,
        avatar_type: Any,
        avatar_value: Any,
        *,
        agent_id: str = "",
        strict: bool = True,
    ) -> Tuple[str, str]:
        kind = str(avatar_type or "").strip().lower()
        value = str(avatar_value or "").strip()
        if kind in {"built-in", "built_in"}:
            kind = "builtin"
        if kind in {"uploaded", "file"}:
            kind = "upload"
        if not kind and value:
            kind = "builtin" if value in self._builtin_avatar_ids() else "upload"
        if not kind and not value:
            return "builtin", self._default_builtin_avatar_id(agent_id)
        if kind == "builtin":
            if not value:
                value = self._default_builtin_avatar_id(agent_id)
            if value not in self._builtin_avatar_ids():
                if strict:
                    raise ValueError("内置头像不存在")
                return "builtin", self._default_builtin_avatar_id(agent_id)
            return "builtin", value
        if kind == "upload":
            safe_value = self._safe_filename(value, fallback="")
            suffix = Path(safe_value).suffix.lower()
            if suffix == ".jpeg":
                suffix = ".jpg"
            if not safe_value or suffix not in self.AVATAR_ALLOWED_EXTENSIONS:
                if strict:
                    raise ValueError("上传头像不存在")
                return "builtin", self._default_builtin_avatar_id(agent_id)
            target = (self.upload_avatar_root / safe_value).resolve()
            try:
                target.relative_to(self.upload_avatar_root.resolve())
            except Exception:
                if strict:
                    raise ValueError("上传头像不存在")
                return "builtin", self._default_builtin_avatar_id(agent_id)
            if strict and not target.exists():
                raise ValueError("上传头像不存在")
            if not target.exists():
                return "builtin", self._default_builtin_avatar_id(agent_id)
            return "upload", safe_value
        if strict:
            raise ValueError("头像类型不支持")
        return "builtin", self._default_builtin_avatar_id(agent_id)

    def _avatar_url(self, avatar_type: str, avatar_value: str) -> str:
        kind = str(avatar_type or "").strip().lower()
        value = str(avatar_value or "").strip()
        if not value:
            return ""
        if kind == "builtin":
            return f"/api/agent-workbench/avatars/builtin/{value}.png"
        if kind == "upload":
            return f"/api/agent-workbench/avatars/uploads/{value}"
        return ""

    def _avatar_label(self, avatar_type: str, avatar_value: str) -> str:
        if str(avatar_type or "").strip().lower() != "builtin":
            return "上传头像" if avatar_value else ""
        for spec in self.BUILTIN_AVATAR_SPECS:
            if str(spec.get("id") or "") == str(avatar_value or ""):
                return str(spec.get("label") or avatar_value)
        return str(avatar_value or "")

    def _builtin_avatar_ids(self) -> set[str]:
        return {str(spec["id"]) for spec in self.BUILTIN_AVATAR_SPECS}

    def _default_builtin_avatar_id(self, seed: str) -> str:
        specs = list(self.BUILTIN_AVATAR_SPECS)
        if not specs:
            return ""
        text = str(seed or "")
        total = sum(ord(ch) for ch in text) if text else 0
        return str(specs[total % len(specs)]["id"])

    def _ensure_builtin_avatar_files(self) -> None:
        self.builtin_avatar_root.mkdir(parents=True, exist_ok=True)
        for index, spec in enumerate(self.BUILTIN_AVATAR_SPECS):
            avatar_id = str(spec["id"])
            target = self.builtin_avatar_root / f"{avatar_id}.png"
            if target.exists():
                continue
            colors = spec.get("colors") or ("#2f78e8", "#76d0ff", "#ffffff")
            self._write_builtin_avatar_png(target, colors, index=index)

    def _write_builtin_avatar_png(self, target: Path, colors: Any, *, index: int = 0) -> None:
        width = 96
        height = 96
        c1 = self._hex_to_rgb(colors[0] if len(colors) > 0 else "#2f78e8")
        c2 = self._hex_to_rgb(colors[1] if len(colors) > 1 else "#76d0ff")
        accent = self._hex_to_rgb(colors[2] if len(colors) > 2 else "#ffffff")
        rows: List[bytes] = []
        for y in range(height):
            row = bytearray()
            for x in range(width):
                t = (x + y) / float(width + height - 2)
                base = self._mix_rgb(c1, c2, t)
                dx = x - 48
                dy = y - 38
                body_dx = (x - 48) / 36.0
                body_dy = (y - 78) / 22.0
                ring_dx = x - (24 + (index % 3) * 24)
                ring_dy = y - (22 + (index % 2) * 10)
                color = base
                if ring_dx * ring_dx + ring_dy * ring_dy < 15 * 15:
                    color = self._mix_rgb(color, accent, 0.20)
                if body_dx * body_dx + body_dy * body_dy < 1.0:
                    color = self._mix_rgb(color, accent, 0.45)
                if dx * dx + dy * dy < 23 * 23:
                    color = self._mix_rgb(color, accent, 0.72)
                if 31 <= x <= 65 and 34 <= y <= 42:
                    color = self._mix_rgb(color, c1, 0.24)
                if 35 <= x <= 61 and 72 <= y <= 78:
                    color = self._mix_rgb(color, c2, 0.20)
                row.extend(color)
            rows.append(bytes(row))
        self._write_png_rgb(target, width, height, rows)

    @staticmethod
    def _hex_to_rgb(value: Any) -> Tuple[int, int, int]:
        text = str(value or "").strip().lstrip("#")
        if len(text) == 3:
            text = "".join(ch * 2 for ch in text)
        if len(text) != 6:
            return (47, 120, 232)
        try:
            return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
        except ValueError:
            return (47, 120, 232)

    @staticmethod
    def _mix_rgb(a: Tuple[int, int, int], b: Tuple[int, int, int], ratio: float) -> Tuple[int, int, int]:
        t = min(max(float(ratio), 0.0), 1.0)
        return (
            int(round(a[0] * (1.0 - t) + b[0] * t)),
            int(round(a[1] * (1.0 - t) + b[1] * t)),
            int(round(a[2] * (1.0 - t) + b[2] * t)),
        )

    @staticmethod
    def _write_png_rgb(target: Path, width: int, height: int, rows: List[bytes]) -> None:
        def chunk(kind: bytes, data: bytes) -> bytes:
            return (
                struct.pack(">I", len(data))
                + kind
                + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
            )

        raw = b"".join(b"\x00" + row for row in rows)
        payload = (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, level=9))
            + chunk(b"IEND", b"")
        )
        target.write_bytes(payload)

    @staticmethod
    def _looks_like_image_bytes(data: bytes, suffix: str) -> bool:
        if suffix == ".png":
            return data.startswith(b"\x89PNG\r\n\x1a\n")
        if suffix in {".jpg", ".jpeg"}:
            return data.startswith(b"\xff\xd8")
        if suffix == ".webp":
            return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
        return False

    @staticmethod
    def _avatar_mimetype(path: Path) -> str:
        suffix = path.suffix.lower()
        if suffix == ".png":
            return "image/png"
        if suffix in {".jpg", ".jpeg"}:
            return "image/jpeg"
        if suffix == ".webp":
            return "image/webp"
        return "application/octet-stream"

    @staticmethod
    def _first_file_storage(files: Any, *, preferred_names: Tuple[str, ...]) -> Any:
        if files is None:
            return None
        for name in preferred_names:
            try:
                if hasattr(files, "getlist"):
                    items = files.getlist(name)
                    if items:
                        return items[0]
                if hasattr(files, "get"):
                    item = files.get(name)
                    if item is not None:
                        return item
            except Exception:
                continue
        if hasattr(files, "items"):
            try:
                for _, item in files.items(multi=True):
                    if item is not None:
                        return item
            except TypeError:
                for _, item in files.items():
                    if item is not None:
                        return item
        if isinstance(files, dict):
            for item in files.values():
                if item is not None:
                    return item
        return None

    def _cleanup_agent_avatar_uploads(self, safe_agent_id: str, *, keep_filename: str) -> None:
        if not self.upload_avatar_root.exists():
            return
        prefix = f"{safe_agent_id}_"
        for path in self.upload_avatar_root.glob(f"{prefix}*"):
            if path.name == keep_filename or not path.is_file():
                continue
            try:
                path.unlink()
            except OSError:
                pass
