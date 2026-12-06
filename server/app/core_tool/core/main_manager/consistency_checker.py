"""Consistency checks between TinyDB and the entity vector store."""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from tinydb import Query

from server.app.core_tool.core.main_manager.transaction_log import transaction_log
from server.app.core_tool.core.main_manager.vector_store import vector_store
from server.app.core_tool.core.tinydb_util import db_manager

logger = logging.getLogger(__name__)


class ConsistencyChecker:
    """Validate and optionally repair cross-store consistency."""

    def __init__(self) -> None:
        self.db_manager = db_manager
        self.vector_store = vector_store
        self._schedule_lock = threading.Lock()
        self._schedule_thread: Optional[threading.Thread] = None

    @staticmethod
    def _normalize_entity_id(entity: Dict[str, Any]) -> str:
        entity_id = entity.get("id")
        if entity_id is None or str(entity_id).strip() == "":
            entity_id = getattr(entity, "doc_id", "")
        return str(entity_id)

    def _get_vector_store_instance(self):
        get_instance = getattr(self.vector_store, "_get_instance", None)
        if callable(get_instance):
            return get_instance()
        return self.vector_store

    def _is_vector_store_available(self, store: Any) -> bool:
        get_collection = getattr(store, "_get_collection", None)
        if callable(get_collection):
            return get_collection(force=True) is not None
        return True

    def check_consistency(self) -> Dict[str, List]:
        """Check pending transactions and entity/vector alignment."""
        logger.info("Starting data consistency check...")

        result: Dict[str, List] = {
            "missing_in_vector": [],
            "missing_in_tinydb": [],
            "pending_transactions": [],
        }

        result["pending_transactions"] = transaction_log.get_pending_transactions()

        tinydb_entities = self.db_manager.entities.all()
        logger.info("TinyDB contains %s entities", len(tinydb_entities))

        tinydb_entity_map: Dict[str, Dict[str, Any]] = {}
        for entity in tinydb_entities:
            entity_id = self._normalize_entity_id(entity)
            if not entity_id:
                continue
            tinydb_entity_map[entity_id] = entity

        store = self._get_vector_store_instance()
        if not self._is_vector_store_available(store):
            logger.warning("Skip vector consistency diff because the vector store is unavailable")
            logger.info("Pending transactions: %s", len(result["pending_transactions"]))
            return result

        try:
            vector_entity_ids = {
                str(entity_id).strip()
                for entity_id in store.get_all_entity_ids()
                if str(entity_id).strip()
            }
        except Exception as exc:
            logger.error("Failed to read entity ids from vector store: %s", exc)
            logger.info("Pending transactions: %s", len(result["pending_transactions"]))
            return result

        for entity in tinydb_entities:
            entity_id = self._normalize_entity_id(entity)
            if not entity_id or entity_id in vector_entity_ids:
                continue
            result["missing_in_vector"].append(
                {
                    "id": entity_id,
                    "name": entity.get("name"),
                    "category": entity.get("category"),
                    "doc_id": getattr(entity, "doc_id", None),
                }
            )

        for entity_id in sorted(vector_entity_ids):
            if entity_id in tinydb_entity_map:
                continue
            result["missing_in_tinydb"].append({"id": entity_id})

        logger.info(
            "Consistency check finished: missing vectors=%s, orphan vectors=%s, pending transactions=%s",
            len(result["missing_in_vector"]),
            len(result["missing_in_tinydb"]),
            len(result["pending_transactions"]),
        )
        return result

    def auto_repair(self, check_result: Optional[Dict[str, List]] = None) -> Dict[str, int]:
        """Repair missing vectors and stale pending transactions."""
        if check_result is None:
            check_result = self.check_consistency()

        logger.info("Starting automatic consistency repair...")

        repaired = 0
        failed = 0

        for entity_info in check_result["missing_in_vector"]:
            try:
                entity_id = entity_info["id"]
                entity_doc_id = entity_info.get("doc_id")

                entity_query = Query()
                entity = self.db_manager.entities.get(entity_query.id == entity_id)
                if not entity and entity_doc_id is not None:
                    entity = self.db_manager.entities.get(doc_id=entity_doc_id)

                if not entity:
                    logger.warning("Entity %s no longer exists in TinyDB, skip repair", entity_id)
                    failed += 1
                    continue

                attributes = self.db_manager.find_attributes_by_entity(entity.doc_id)
                attrs_dict = {attr["name"]: attr["value"] for attr in attributes}

                self.vector_store.add_entities([(entity_id, entity["name"], attrs_dict)])
                logger.info("Rebuilt entity vector: %s", entity["name"])
                repaired += 1
            except Exception as exc:
                logger.error("Repair entity %s failed: %s", entity_info.get("name"), exc)
                failed += 1

        timeout = timedelta(hours=1)
        for trans in check_result["pending_transactions"]:
            try:
                timestamp = datetime.fromisoformat(trans["timestamp"])
                if datetime.now() - timestamp <= timeout:
                    continue
                transaction_log.mark_failed(trans["transaction_id"], "Transaction timeout")
                logger.warning("Marked timed-out transaction as failed: %s", trans["transaction_id"])
                failed += 1
            except Exception as exc:
                logger.error("Process pending transaction %s failed: %s", trans.get("transaction_id"), exc)
                failed += 1

        logger.info("Automatic repair finished: repaired=%s failed=%s", repaired, failed)
        return {"repaired": repaired, "failed": failed}

    def schedule_check(self, interval_hours: int = 24) -> bool:
        """Start the background consistency checker once per process."""
        interval_seconds = max(1, int(interval_hours * 3600))

        with self._schedule_lock:
            if self._schedule_thread is not None and self._schedule_thread.is_alive():
                logger.info("Consistency checker already scheduled")
                return False

            def check_loop() -> None:
                while True:
                    time.sleep(interval_seconds)
                    try:
                        result = self.check_consistency()
                        if result["missing_in_vector"] or result["pending_transactions"]:
                            logger.warning("Detected inconsistency during scheduled check, starting repair")
                            self.auto_repair(result)
                    except Exception as exc:
                        logger.error("Scheduled consistency check failed: %s", exc)

            self._schedule_thread = threading.Thread(
                target=check_loop,
                name="consistency-checker",
                daemon=True,
            )
            self._schedule_thread.start()

        logger.info("Started scheduled consistency checks, interval=%s hours", interval_hours)
        return True


consistency_checker = ConsistencyChecker()
