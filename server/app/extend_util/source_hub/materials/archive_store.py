from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.app.extend_util.source_hub.paths import (
    materials_archive_channel_dir,
    materials_archives_dir,
)

from .io_utils import read_json, safe_id, write_json
from .models import ArchiveRecord


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class MaterialsArchiveStore:
    """
    Channel bulk archives registry.

    Single on-disk root:
      data/source_hub/materials/archives/<channel>/...
    """

    def __init__(self) -> None:
        self.root = materials_archives_dir()
        self.catalog_path = self.root / "catalog.json"

    def channel_dir(self, channel_id: str) -> Path:
        return materials_archive_channel_dir(channel_id)

    def topic_news_exports_dir(self) -> Path:
        path = self.channel_dir("topic_news")
        path.mkdir(parents=True, exist_ok=True)
        return path

    def github_runs_dir(self) -> Path:
        path = self.channel_dir("github") / "runs"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def register(self, record: ArchiveRecord | Dict[str, Any]) -> ArchiveRecord:
        row = record if isinstance(record, ArchiveRecord) else ArchiveRecord.from_dict(record)
        if not row.archive_id:
            raise ValueError("archive_id is required")
        if not row.created_at:
            row.created_at = _now()
        rows = [r for r in self._load_catalog() if r.archive_id != row.archive_id]
        rows.insert(0, row)
        write_json(self.catalog_path, [item.to_dict() for item in rows])
        return row

    def get(self, archive_id: str) -> Optional[ArchiveRecord]:
        key = str(archive_id or "").strip()
        for row in self.list_archives(limit=5000):
            if row.archive_id == key:
                return row
        return None

    def list_archives(
        self,
        *,
        channel: str = "",
        limit: int = 200,
        rescan: bool = True,
    ) -> List[ArchiveRecord]:
        rows = self._load_catalog()
        if rescan:
            known = {row.archive_id for row in rows}
            for discovered in self.discover_archives():
                if discovered.archive_id not in known:
                    rows.append(discovered)
                    known.add(discovered.archive_id)
        if channel:
            rows = [row for row in rows if row.channel == channel]
        rows.sort(key=lambda r: r.created_at or r.date, reverse=True)
        return rows[: max(1, int(limit or 200))]

    def rebuild_catalog_from_disk(self) -> List[ArchiveRecord]:
        """Rewrite catalog solely from the unified archives tree."""
        rows = self.discover_archives()
        write_json(self.catalog_path, [item.to_dict() for item in rows])
        return rows

    def discover_archives(self) -> List[ArchiveRecord]:
        """Scan the single materials archives tree only."""
        found: List[ArchiveRecord] = []
        found.extend(self._scan_topic_news_tree(self.topic_news_exports_dir(), channel="topic_news"))
        gh_runs = self.github_runs_dir()
        if gh_runs.exists():
            for run_dir in sorted(gh_runs.iterdir(), reverse=True):
                if not run_dir.is_dir():
                    continue
                manifest = read_json(run_dir / "manifest.json", default={})
                if not isinstance(manifest, dict):
                    manifest = {}
                archive_id = str(manifest.get("archive_id") or f"github-run:{run_dir.name}")
                found.append(
                    ArchiveRecord(
                        archive_id=archive_id,
                        channel="github",
                        title=str(manifest.get("title") or f"GitHub run {run_dir.name}"),
                        archive_type="search_run",
                        path=str(run_dir),
                        date=str(manifest.get("date") or ""),
                        item_count=int(manifest.get("item_count") or 0),
                        meta=manifest,
                        created_at=str(manifest.get("created_at") or ""),
                    )
                )
        return found

    def register_topic_news_export(
        self,
        *,
        export_path: str | Path,
        profile_id: str = "",
        report_date: str = "",
        export_id: str = "",
        article_count: int = 0,
        meta: Dict[str, Any] | None = None,
    ) -> ArchiveRecord:
        path = Path(export_path)
        manifest = read_json(path / "manifest.json", default={})
        if not isinstance(manifest, dict):
            manifest = {}
        archive_id = str(export_id or manifest.get("export_id") or f"topic-news:{path.parent.name}:{path.name}")
        record = ArchiveRecord(
            archive_id=archive_id,
            channel="topic_news",
            title=f"专题新闻 · {profile_id or path.parent.name} · {report_date or path.name}",
            archive_type="daily_export",
            path=str(path),
            date=str(report_date or manifest.get("date") or path.name),
            item_count=int(article_count or manifest.get("article_count") or 0),
            meta={
                "profile_id": profile_id or manifest.get("profile_id") or path.parent.name,
                "export_id": archive_id,
                **dict(meta or {}),
                **{k: manifest.get(k) for k in ("files", "schema_version", "source_run_ids") if k in manifest},
            },
            created_at=str(manifest.get("created_at") or _now()),
        )
        return self.register(record)

    def register_github_run(
        self,
        *,
        run_dir: str | Path,
        items: List[Dict[str, Any]],
        queries: List[str] | None = None,
        meta: Dict[str, Any] | None = None,
    ) -> ArchiveRecord:
        path = Path(run_dir)
        path.mkdir(parents=True, exist_ok=True)
        archive_id = f"github-run:{path.name}"
        created_at = _now()
        manifest = {
            "archive_id": archive_id,
            "channel": "github",
            "title": f"GitHub search {path.name}",
            "created_at": created_at,
            "item_count": len(items),
            "queries": list(queries or []),
            **dict(meta or {}),
        }
        write_json(path / "manifest.json", manifest)
        write_json(path / "items.json", items)
        return self.register(
            ArchiveRecord(
                archive_id=archive_id,
                channel="github",
                title=manifest["title"],
                archive_type="search_run",
                path=str(path),
                date=created_at[:10],
                item_count=len(items),
                meta=manifest,
                created_at=created_at,
            )
        )

    def _scan_topic_news_tree(self, root: Path, *, channel: str) -> List[ArchiveRecord]:
        rows: List[ArchiveRecord] = []
        if not root.exists():
            return rows
        for profile_dir in sorted(root.iterdir()):
            if not profile_dir.is_dir():
                continue
            for day_dir in sorted(profile_dir.iterdir(), reverse=True):
                if not day_dir.is_dir():
                    continue
                manifest = read_json(day_dir / "manifest.json", default={})
                if not isinstance(manifest, dict):
                    manifest = {}
                # Prefer directories that look like exports.
                if not manifest and not (day_dir / "articles.jsonl").exists() and not (day_dir / "report.md").exists():
                    continue
                archive_id = str(manifest.get("export_id") or f"topic-news:{profile_dir.name}:{day_dir.name}")
                article_count = 0
                articles_path = day_dir / "articles.jsonl"
                if articles_path.exists():
                    try:
                        article_count = sum(1 for line in articles_path.read_text(encoding="utf-8").splitlines() if line.strip())
                    except Exception:
                        article_count = 0
                rows.append(
                    ArchiveRecord(
                        archive_id=archive_id,
                        channel=channel,
                        title=f"专题新闻 · {profile_dir.name} · {day_dir.name}",
                        archive_type="daily_export",
                        path=str(day_dir),
                        date=str(manifest.get("date") or day_dir.name),
                        item_count=article_count,
                        meta={
                            "profile_id": profile_dir.name,
                            **manifest,
                        },
                        created_at=str(manifest.get("created_at") or ""),
                    )
                )
        return rows

    def _load_catalog(self) -> List[ArchiveRecord]:
        data = read_json(self.catalog_path, default=[])
        if not isinstance(data, list):
            return []
        return [ArchiveRecord.from_dict(row) for row in data if isinstance(row, dict)]


materials_archive_store = MaterialsArchiveStore()
