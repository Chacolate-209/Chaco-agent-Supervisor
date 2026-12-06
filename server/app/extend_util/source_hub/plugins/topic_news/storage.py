from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable


from server.app.extend_util.source_hub.paths import materials_archive_channel_dir, project_root

ROOT_DIR = project_root()
# Operational workspace (profiles/runs/jobs/cache/indexes) under data/topic_news.
DEFAULT_TOPIC_NEWS_DIR = ROOT_DIR / "data" / "topic_news"
# Single materials archive root for daily exports (no dual path).
DEFAULT_TOPIC_NEWS_EXPORTS_DIR = materials_archive_channel_dir("topic_news")


class TopicNewsStorage:
    def __init__(
        self,
        data_dir: str | Path | None = None,
        *,
        exports_dir: str | Path | None = None,
    ) -> None:
        self.data_dir = Path(data_dir) if data_dir is not None else DEFAULT_TOPIC_NEWS_DIR
        self._exports_dir = (
            Path(exports_dir) if exports_dir is not None else DEFAULT_TOPIC_NEWS_EXPORTS_DIR
        )

    @property
    def runs_dir(self) -> Path:
        return self.data_dir / "runs"

    @property
    def exports_dir(self) -> Path:
        """Canonical news archive path under source_hub materials only."""
        return self._exports_dir

    @property
    def indexes_dir(self) -> Path:
        return self.data_dir / "indexes"

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    def run_dir(self, run_id: str) -> Path:
        return self.runs_dir / _safe_path_part(run_id)

    def export_dir(self, profile_id: str, report_date: str) -> Path:
        return self.exports_dir / _safe_path_part(profile_id) / _safe_path_part(report_date)

    def resolve_export_dir(self, profile_id: str, report_date: str) -> Path:
        return self.export_dir(profile_id, report_date)

    def iter_export_dirs(self, *, profile_id: str = "", report_date: str = "") -> list[Path]:
        root = self.exports_dir
        if not root.exists():
            return []
        out: list[Path] = []
        profile_dirs = (
            [root / _safe_path_part(profile_id)]
            if profile_id
            else sorted(p for p in root.iterdir() if p.is_dir())
        )
        for profile_dir in profile_dirs:
            if not profile_dir.exists() or not profile_dir.is_dir():
                continue
            if report_date:
                day = profile_dir / _safe_path_part(report_date)
                if _is_export_dir(day):
                    out.append(day)
                continue
            out.extend(sorted((p for p in profile_dir.iterdir() if _is_export_dir(p)), reverse=True))
        return out

    def ensure_base_dirs(self) -> None:
        # One-time: move dual-path leftovers into materials before any export IO.
        try:
            from server.app.extend_util.source_hub.materials.migrate import (
                ensure_materials_consolidated,
            )

            ensure_materials_consolidated()
        except Exception:
            pass
        for path in (self.runs_dir, self.exports_dir, self.indexes_dir, self.jobs_dir, self.cache_dir):
            path.mkdir(parents=True, exist_ok=True)


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(path)


def write_jsonl(path: Path, rows: Iterable[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False))
            handle.write("\n")
    tmp_path.replace(path)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(text, encoding="utf-8")
    tmp_path.replace(path)


def _safe_path_part(value: str) -> str:
    import re

    raw = str(value or "").strip()
    raw = re.sub(r"[^A-Za-z0-9_.-]+", "-", raw).strip("-._")
    return raw[:120] or "default"


def _is_export_dir(path: Path) -> bool:
    """Ignore empty directories left by a cleared or interrupted export."""
    return bool(
        path.exists()
        and path.is_dir()
        and any((path / name).exists() for name in ("manifest.json", "articles.jsonl", "report.md"))
    )
