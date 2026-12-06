"""Non-blocking warmup for the embedded long-term-memory search index."""

from __future__ import annotations

import logging
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Optional


logger = logging.getLogger(__name__)


def _env_enabled(name: str, default: bool = True) -> bool:
    value = str(os.getenv(name, "") or "").strip().lower()
    if not value:
        return default
    return value not in {"0", "false", "no", "off"}


class MemoryVectorWarmupService:
    """Load the embedding model and local memory index off the request path."""

    def __init__(self, warmup: Optional[Callable[[], bool]] = None):
        self._warmup = warmup or self._default_warmup
        self._lock = threading.RLock()
        self._thread: Optional[threading.Thread] = None
        self._rerun_requested = False
        self._status: Dict[str, Any] = {
            "state": "idle",
            "started_at": "",
            "finished_at": "",
            "duration_ms": None,
            "error": "",
        }

    @staticmethod
    def _default_warmup() -> bool:
        from server.app.core_tool.core.main_manager.vector_store import (
            local_search_index,
            memory_fact_vector_store,
            vector_store,
        )
        from server.app.core_tool.core.global_params import DATA_PATH
        from server.app.core_tool.core.tinydb_util import db_manager

        marker = Path(DATA_PATH) / "memory" / "local_search_rebuild_required.json"
        active_facts_exist = any(
            db_manager._semantic_fact_vector_is_active(
                db_manager._normalize_semantic_fact_row(row)
            )
            for row in db_manager.memory_facts.all()
        )
        entities_exist = any(
            str(entity.get("name") or "").strip()
            for entity in db_manager.entities.all()
        )
        facts_missing = active_facts_exist and not local_search_index.ids("memory_facts", limit=1)
        entities_missing = entities_exist and not local_search_index.ids("entity_names", limit=1)
        if marker.exists() or facts_missing or entities_missing:
            if not memory_fact_vector_store.recreate_collection() or not vector_store.recreate_collection():
                return False

            result = db_manager.rebuild_memory_fact_vectors(batch_size=64, include_inactive=False)
            if result.get("errors"):
                logger.warning("Imported memory vector rebuild failed: %s", result.get("errors"))
                return False
            entity_batch = []
            for entity in db_manager.entities.all():
                entity_id = str(entity.get("id") or getattr(entity, "doc_id", "") or "").strip()
                name = str(entity.get("name") or "").strip()
                if not entity_id or not name:
                    continue
                attributes = db_manager.find_attributes_by_entity(entity.doc_id)
                entity_batch.append(
                    (entity_id, name, {item.get("name"): item.get("value") for item in attributes})
                )
            if entity_batch:
                vector_store.add_entities(entity_batch)
            try:
                marker.unlink()
            except OSError:
                pass
            return True
        return bool(memory_fact_vector_store.warmup())

    def start(self, *, force: bool = False) -> bool:
        """Start once and return immediately; False means disabled/already running."""
        if not _env_enabled("CHACO_MEMORY_VECTOR_WARMUP", default=True):
            with self._lock:
                self._status["state"] = "disabled"
            return False

        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                if force:
                    self._rerun_requested = True
                    return True
                return False
            if self._status.get("state") == "ready" and not force:
                return False
            self._status = {
                "state": "running",
                "started_at": datetime.now().isoformat(),
                "finished_at": "",
                "duration_ms": None,
                "error": "",
            }
            self._thread = threading.Thread(
                target=self._run,
                name="chaco-memory-vector-warmup",
                daemon=True,
            )
            self._thread.start()
            return True

    def _run(self) -> None:
        started = time.perf_counter()
        state = "degraded"
        error = ""
        try:
            if self._warmup():
                state = "ready"
            else:
                error = "embedding model or local search index is unavailable"
        except Exception as exc:  # pragma: no cover - defensive boundary
            error = str(exc)
            logger.warning("Memory vector warmup failed: %s", exc)

        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        with self._lock:
            self._status.update(
                {
                    "state": state,
                    "finished_at": datetime.now().isoformat(),
                    "duration_ms": duration_ms,
                    "error": error,
                }
            )
            rerun_requested = self._rerun_requested
            self._rerun_requested = False
            if rerun_requested:
                self._thread = None
        logger.info("Memory vector warmup finished: state=%s duration_ms=%s", state, duration_ms)
        if rerun_requested:
            self.start(force=True)

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._status)


memory_vector_warmup_service = MemoryVectorWarmupService()
