from __future__ import annotations

from quart import Blueprint, jsonify, request

from server.app.core_tool.core.tinydb_util import (
    SemanticFactConflictError,
    SemanticFactPatchError,
    db_manager,
)


semantic_memory_bp = Blueprint(
    "semantic_memory",
    __name__,
    url_prefix="/api/semantic-memory",
)


def _split_csv_param(value: str | None) -> list[str]:
    return [part.strip() for part in str(value or "").split(",") if part.strip()]


def _split_int_csv_param(value: str | None) -> list[int]:
    result: list[int] = []
    seen: set[int] = set()
    for part in _split_csv_param(value):
        try:
            item = int(part)
        except (TypeError, ValueError):
            continue
        if item <= 0 or item in seen:
            continue
        seen.add(item)
        result.append(item)
    return result


@semantic_memory_bp.route("/facts", methods=["GET"])
async def list_semantic_facts():
    try:
        limit_raw = request.args.get("limit", "120")
        try:
            limit = max(1, min(int(limit_raw), 500))
        except Exception:
            limit = 120

        raw_fact_ids = request.args.get("ids")
        fact_types = _split_csv_param(request.args.get("types"))
        states = _split_csv_param(request.args.get("states"))
        fact_ids = _split_int_csv_param(raw_fact_ids)
        if raw_fact_ids is not None and not fact_ids:
            return jsonify({"facts": [], "count": 0})
        created_from = str(request.args.get("created_from") or request.args.get("from") or "").strip()
        created_to = str(request.args.get("created_to") or request.args.get("to") or "").strip()
        time_scope = str(request.args.get("time_scope") or request.args.get("scope") or "").strip()
        sort_by = str(request.args.get("sort_by") or "created_at").strip() or "created_at"
        include_expired = str(request.args.get("include_expired") or "").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        facts = db_manager.list_semantic_facts(
            limit=limit,
            fact_types=fact_types or None,
            states=states or None,
            fact_ids=fact_ids or None,
            created_from=created_from or None,
            created_to=created_to or None,
            time_scope=time_scope or None,
            sort_by=sort_by,
            include_expired=include_expired,
        )
        return jsonify({"facts": facts, "count": len(facts)})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@semantic_memory_bp.route("/facts/<int:fact_id>", methods=["PATCH"])
async def update_semantic_fact(fact_id: int):
    try:
        body = await request.get_json(silent=True) or {}
        updated = db_manager.update_semantic_fact(fact_id, body)
        if not updated:
            return jsonify({"error": "Semantic fact not found"}), 404
        return jsonify({"fact": updated})
    except SemanticFactConflictError as exc:
        return jsonify({"error": str(exc)}), 409
    except SemanticFactPatchError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@semantic_memory_bp.route("/facts/rebuild-vector-index", methods=["POST"])
async def rebuild_semantic_fact_vectors():
    try:
        body = await request.get_json(silent=True) or {}
        batch_size_raw = body.get("batch_size", 64) if isinstance(body, dict) else 64
        try:
            batch_size = max(1, min(int(batch_size_raw), 512))
        except Exception:
            batch_size = 64
        include_inactive = bool(body.get("include_inactive")) if isinstance(body, dict) else False
        result = db_manager.rebuild_memory_fact_vectors(
            batch_size=batch_size,
            include_inactive=include_inactive,
        )
        return jsonify({"result": result})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
