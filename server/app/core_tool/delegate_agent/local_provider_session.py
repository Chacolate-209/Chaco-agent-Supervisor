from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

from server.app.core_tool.core.global_params import DATA_PATH
from .providers import LOCAL_CLI_PROVIDERS


SESSION_STATUS_ACTIVE = "active"
SESSION_STATUS_CLOSED = "closed"
MAX_SESSION_HISTORY_MESSAGES = 12


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def resolve_provider_session_strategy(provider_name: str, provider_cfg: Dict[str, Any] | None = None) -> str:
    cfg = provider_cfg if isinstance(provider_cfg, dict) else {}
    configured = str(cfg.get("sessionStrategy") or "").strip().lower()
    if configured in {"history_backfill", "native_resume"}:
        return configured
    defaults = {name: "native_resume" for name in LOCAL_CLI_PROVIDERS}
    return defaults.get(str(provider_name or "").strip().lower(), "native_resume")


def session_messages_to_entries(session: Dict[str, Any]) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    for item in list(session.get("messages") or []):
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "").strip()
        text = str(item.get("text") or "").strip()
        if role not in {"user", "assistant"} or not text:
            continue
        entries.append(
            {
                "id": str(item.get("id") or ""),
                "kind": role,
                "text": text,
                "timestamp": str(item.get("timestamp") or ""),
            }
        )
    return entries


class LocalProviderSessionStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = (root or (Path(DATA_PATH).resolve() / "external_agents" / "sessions")).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def get(self, session_id: str) -> Dict[str, Any] | None:
        normalized = str(session_id or "").strip()
        if not normalized:
            return None
        path = self.root / f"{normalized}.json"
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None
        return payload if isinstance(payload, dict) else None

    def open_session(
        self,
        *,
        target_id: str,
        provider_name: str,
        strategy: str,
        workdir: str,
        title: str = "",
        reuse_existing: bool = True,
    ) -> Tuple[Dict[str, Any], bool]:
        normalized_target = str(target_id or "").strip()
        normalized_provider = str(provider_name or "").strip().lower()
        normalized_workdir = str(workdir or "PROJECT").strip() or "PROJECT"
        normalized_strategy = str(strategy or "native_resume").strip() or "native_resume"

        with self._lock:
            if reuse_existing:
                existing = self._find_latest_active_locked(
                    target_id=normalized_target,
                    provider_name=normalized_provider,
                    workdir=normalized_workdir,
                )
                if existing is not None:
                    existing["updated_at"] = _utc_now_iso()
                    self._write_locked(existing)
                    return existing, False

            session = {
                "session_id": f"local-session-{uuid.uuid4().hex[:16]}",
                "target_id": normalized_target,
                "provider_name": normalized_provider,
                "strategy": normalized_strategy,
                "workdir": normalized_workdir,
                "title": str(title or "").strip(),
                "status": SESSION_STATUS_ACTIVE,
                "native_session_id": "",
                "created_at": _utc_now_iso(),
                "updated_at": _utc_now_iso(),
                "messages": [],
            }
            self._write_locked(session)
            return session, True

    def append_message(self, session_id: str, *, role: str, text: str, metadata: Dict[str, Any] | None = None) -> Dict[str, Any] | None:
        normalized_role = str(role or "").strip()
        normalized_text = str(text or "").strip()
        if normalized_role not in {"user", "assistant"} or not normalized_text:
            return self.get(session_id)
        with self._lock:
            session = self.get(session_id)
            if session is None:
                return None
            messages = session.get("messages") if isinstance(session.get("messages"), list) else []
            messages.append(
                {
                    "id": f"msg-{uuid.uuid4().hex[:12]}",
                    "role": normalized_role,
                    "text": normalized_text,
                    "timestamp": _utc_now_iso(),
                    "metadata": dict(metadata or {}),
                }
            )
            session["messages"] = messages
            session["updated_at"] = _utc_now_iso()
            self._write_locked(session)
            return session

    def update_native_session_id(self, session_id: str, native_session_id: str) -> Dict[str, Any] | None:
        normalized_native = str(native_session_id or "").strip()
        if not normalized_native:
            return self.get(session_id)
        with self._lock:
            session = self.get(session_id)
            if session is None:
                return None
            session["native_session_id"] = normalized_native
            session["updated_at"] = _utc_now_iso()
            self._write_locked(session)
            return session

    def close_session(self, session_id: str) -> Dict[str, Any] | None:
        with self._lock:
            session = self.get(session_id)
            if session is None:
                return None
            session["status"] = SESSION_STATUS_CLOSED
            session["updated_at"] = _utc_now_iso()
            self._write_locked(session)
            return session

    def list_sessions(self, *, target_id: str = "", provider_name: str = "", active_only: bool = False) -> List[Dict[str, Any]]:
        normalized_target = str(target_id or "").strip()
        normalized_provider = str(provider_name or "").strip().lower()
        items: List[Dict[str, Any]] = []
        for path in sorted(self.root.glob("*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(payload, dict):
                continue
            if normalized_target and str(payload.get("target_id") or "").strip() != normalized_target:
                continue
            if normalized_provider and str(payload.get("provider_name") or "").strip().lower() != normalized_provider:
                continue
            if active_only and str(payload.get("status") or "").strip() != SESSION_STATUS_ACTIVE:
                continue
            items.append(payload)
        items.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
        return items

    def _find_latest_active_locked(self, *, target_id: str, provider_name: str, workdir: str) -> Dict[str, Any] | None:
        candidates = self.list_sessions(target_id=target_id, provider_name=provider_name, active_only=True)
        for item in candidates:
            if str(item.get("workdir") or "").strip() == workdir:
                return item
        return candidates[0] if candidates else None

    def resolve_cli_session(
        self,
        *,
        provider_name: str,
        workdir: str = "PROJECT",
        strategy: str = "",
        title: str = "",
        task_fingerprint: str = "",
        explicit_session_id: str = "",
        force_new: bool = False,
        recent_limit: int = 8,
        match_threshold: int = 6,
    ) -> Tuple[Dict[str, Any], str]:
        """Pick a CLI session for scheduler handoff.

        Decision order:
          1. explicit_session_id (if loadable)
          2. force_new → create
          3. latest active for same provider+workdir (continue last)
          4. soft-match recent sessions by task fingerprint (title/messages)
          5. create new

        Returns (session, decision) where decision is one of:
          explicit | reuse_active | match_recent | created
        """
        provider = str(provider_name or "").strip().lower()
        work = str(workdir or "PROJECT").strip() or "PROJECT"
        strat = str(strategy or "").strip() or resolve_provider_session_strategy(provider, None)
        target_id = f"local-{provider}" if provider else "local-auto"
        fingerprint = str(task_fingerprint or "").strip()

        explicit = str(explicit_session_id or "").strip()
        if explicit and not force_new:
            existing = self.get(explicit)
            if existing is not None:
                existing["updated_at"] = _utc_now_iso()
                self._write_locked(existing)
                return existing, "explicit"

        if force_new:
            session, _ = self.open_session(
                target_id=target_id,
                provider_name=provider,
                strategy=strat,
                workdir=work,
                title=title or provider,
                reuse_existing=False,
            )
            return session, "created"

        # Continue last active session for this provider/workdir.
        session, created = self.open_session(
            target_id=target_id,
            provider_name=provider,
            strategy=strat,
            workdir=work,
            title=title or provider,
            reuse_existing=True,
        )
        if not created:
            # If fingerprint present and active session is empty / unrelated, try soft match.
            if fingerprint and self._session_fit_score(session, fingerprint) < match_threshold:
                matched = self._soft_match_recent(
                    provider_name=provider,
                    workdir=work,
                    fingerprint=fingerprint,
                    recent_limit=recent_limit,
                    match_threshold=match_threshold,
                    exclude_session_id=str(session.get("session_id") or ""),
                )
                if matched is not None:
                    matched["updated_at"] = _utc_now_iso()
                    self._write_locked(matched)
                    return matched, "match_recent"
            return session, "reuse_active"

        # Newly created — still try soft match against recent (incl. closed) before using empty.
        if fingerprint:
            matched = self._soft_match_recent(
                provider_name=provider,
                workdir=work,
                fingerprint=fingerprint,
                recent_limit=recent_limit,
                match_threshold=match_threshold,
                exclude_session_id="",
                active_only=False,
            )
            if matched is not None:
                # Reactivate matched session for continuation.
                matched["status"] = SESSION_STATUS_ACTIVE
                matched["updated_at"] = _utc_now_iso()
                if title:
                    matched["title"] = str(title).strip() or matched.get("title") or provider
                self._write_locked(matched)
                return matched, "match_recent"

        return session, "created"

    def _soft_match_recent(
        self,
        *,
        provider_name: str,
        workdir: str,
        fingerprint: str,
        recent_limit: int,
        match_threshold: int,
        exclude_session_id: str = "",
        active_only: bool = True,
    ) -> Dict[str, Any] | None:
        items = self.list_sessions(provider_name=provider_name, active_only=active_only)
        best: Dict[str, Any] | None = None
        best_score = 0
        exclude = str(exclude_session_id or "").strip()
        work = str(workdir or "").strip()
        for item in items[: max(1, int(recent_limit or 8))]:
            sid = str(item.get("session_id") or "").strip()
            if exclude and sid == exclude:
                continue
            if work and str(item.get("workdir") or "").strip() not in {"", work, "PROJECT"}:
                # Prefer same workdir but still allow PROJECT alias.
                if str(item.get("workdir") or "").strip() != work:
                    continue
            score = self._session_fit_score(item, fingerprint)
            if score > best_score:
                best_score = score
                best = item
        if best is not None and best_score >= int(match_threshold or 6):
            return best
        return None

    @staticmethod
    def _session_fit_score(session: Dict[str, Any], fingerprint: str) -> int:
        fp = str(fingerprint or "").strip().lower()
        if not fp or not isinstance(session, dict):
            return 0
        chunks: List[str] = [str(session.get("title") or "")]
        for msg in list(session.get("messages") or [])[-6:]:
            if isinstance(msg, dict):
                chunks.append(str(msg.get("text") or ""))
            else:
                chunks.append(str(msg or ""))
        hay = " ".join(chunks).lower()
        if not hay:
            return 0
        # Simple token overlap: CJK bigrams + space-split words.
        tokens: List[str] = []
        for part in fp.replace("\n", " ").split():
            part = part.strip()
            if len(part) >= 2:
                tokens.append(part)
        # CJK consecutive chars as bigrams
        compact = "".join(ch for ch in fp if "\u4e00" <= ch <= "\u9fff")
        for i in range(max(0, len(compact) - 1)):
            tokens.append(compact[i : i + 2])
        score = 0
        seen: set[str] = set()
        for tok in tokens:
            if tok in seen or len(tok) < 2:
                continue
            seen.add(tok)
            if tok in hay:
                score += 3 if len(tok) >= 4 else 2
        return score

    def inject_history_into_prompt(self, session: Dict[str, Any], base_prompt: str) -> str:
        """For history_backfill strategy, prepend recent turns before the task prompt."""
        strategy = str(session.get("strategy") or "history_backfill").strip().lower()
        base = str(base_prompt or "").strip()
        if strategy not in {"history_backfill", ""}:
            return base
        messages = session.get("messages") if isinstance(session.get("messages"), list) else []
        recent = [
            item
            for item in messages
            if isinstance(item, dict) and str(item.get("role") or "") in {"user", "assistant"}
        ][-MAX_SESSION_HISTORY_MESSAGES:]
        if not recent:
            return base
        lines = [
            "## Prior CLI session turns (same Chaco session)",
            f"session_id: {str(session.get('session_id') or '').strip()}",
            f"provider: {str(session.get('provider_name') or '').strip()}",
            "",
        ]
        for item in recent:
            role = "User" if str(item.get("role")) == "user" else "Assistant"
            text = str(item.get("text") or "").strip()
            if text:
                lines.append(f"{role}: {text[:1500]}")
        lines.extend(["", "## Current task", base])
        return "\n".join(lines).strip()

    def _write_locked(self, payload: Dict[str, Any]) -> None:
        session_id = str(payload.get("session_id") or "").strip()
        if not session_id:
            raise ValueError("session_id is required")
        path = self.root / f"{session_id}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


local_provider_session_store = LocalProviderSessionStore()
