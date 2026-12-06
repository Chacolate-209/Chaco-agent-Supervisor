"""Review facade for entity identity candidates stored with the memory graph."""

from collections import Counter
from datetime import datetime


class PendingReviewManager:
    """Expose the graph's single candidate table through the existing API."""

    def __init__(self, db_manager=None):
        self._db_manager = db_manager

    @property
    def db_manager(self):
        if self._db_manager is not None:
            return self._db_manager
        from server.app.core_tool.core.tinydb_util import db_manager

        return db_manager

    def _entity_name(self, entity_id):
        try:
            entity = self.db_manager.entities.get(doc_id=int(entity_id))
        except (TypeError, ValueError):
            entity = None
        return str(entity.get("name") or "") if entity else ""

    def _project_record(self, row):
        primary_id = row.get("candidate_entity_id")
        secondary_id = row.get("new_entity_id")
        return {
            "id": row.doc_id,
            "primary_entity_id": str(primary_id or ""),
            "primary_entity_name": self._entity_name(primary_id),
            "secondary_entity_id": str(secondary_id or ""),
            "secondary_entity_name": self._entity_name(secondary_id),
            "similarity": max(
                float(row.get("name_score") or 0.0),
                float(row.get("description_score") or 0.0),
            ),
            "name_score": float(row.get("name_score") or 0.0),
            "description_score": float(row.get("description_score") or 0.0),
            "reason": str(row.get("reason") or "possible_same_as"),
            "status": (
                "pending"
                if str(row.get("status") or "pending") == "possible_same_as"
                else str(row.get("status") or "pending")
            ),
            "created_at": str(row.get("created_at") or ""),
            "reviewed_at": str(row.get("reviewed_at") or ""),
            "reviewed_by": str(row.get("reviewed_by") or ""),
        }

    def add_pending_merge(
        self,
        primary_entity_id,
        primary_entity_name,
        secondary_entity_id,
        secondary_entity_name,
        similarity,
        reason,
    ):
        del primary_entity_name, secondary_entity_name
        return self.db_manager._record_entity_merge_candidate(
            secondary_entity_id,
            primary_entity_id,
            reason=reason,
            name_score=similarity,
        )

    def get_pending_merges(self, limit=50):
        rows = [
            row for row in self.db_manager.entity_merge_candidates.all()
            if str(row.get("status") or "pending") in {"pending", "possible_same_as"}
        ]
        rows.sort(
            key=lambda row: str(row.get("last_seen_at") or row.get("created_at") or ""),
            reverse=True,
        )
        return [self._project_record(row) for row in rows[: max(0, int(limit))]]

    def approve_merge(self, merge_id, reviewed_by="user"):
        record = self.db_manager.entity_merge_candidates.get(doc_id=int(merge_id))
        if not record or str(record.get("status") or "pending") not in {"pending", "possible_same_as"}:
            return False
        success = self.db_manager.merge_memory_entities(
            record.get("candidate_entity_id"),
            record.get("new_entity_id"),
        )
        if success:
            self.db_manager.entity_merge_candidates.update(
                {
                    "status": "merged",
                    "reviewed_at": datetime.now().isoformat(),
                    "reviewed_by": str(reviewed_by or "user"),
                },
                doc_ids=[int(merge_id)],
            )
        return success

    def reject_merge(self, merge_id, reviewed_by="user"):
        record = self.db_manager.entity_merge_candidates.get(doc_id=int(merge_id))
        if not record or str(record.get("status") or "pending") not in {"pending", "possible_same_as"}:
            return False
        self.db_manager.entity_merge_candidates.update(
            {
                "status": "rejected",
                "reviewed_at": datetime.now().isoformat(),
                "reviewed_by": str(reviewed_by or "user"),
            },
            doc_ids=[int(merge_id)],
        )
        return True

    def get_review_statistics(self):
        counts = Counter()
        for row in self.db_manager.entity_merge_candidates.all():
            status = str(row.get("status") or "pending")
            counts["pending" if status == "possible_same_as" else status] += 1
        return {"merges": dict(counts)}


pending_review_manager = PendingReviewManager()
