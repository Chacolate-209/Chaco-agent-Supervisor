"""Normalized token-usage ledger shared by Intact and Agent Workbench CLI runs."""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List

from server.app.core_tool.core.global_params import DATA_PATH


_INPUT_KEYS = ("input_tokens", "inputTokens", "prompt_tokens", "promptTokens")
_OUTPUT_KEYS = ("output_tokens", "outputTokens", "completion_tokens", "completionTokens")
_CACHE_KEYS = ("cached_input_tokens", "cache_read_input_tokens", "cache_read_tokens", "cacheReadTokens", "cachedTokens")
_TOTAL_KEYS = ("total_tokens", "totalTokens")
_MODEL_KEYS = ("model", "model_name", "modelName")


def _int_value(value: Any) -> int:
    try:
        return max(0, int(float(str(value).replace(",", "").strip())))
    except (TypeError, ValueError):
        return 0


def _walk_dicts(value: Any, *, depth: int = 0) -> Iterable[Dict[str, Any]]:
    if depth > 8:
        return
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _walk_dicts(item, depth=depth + 1)
    elif isinstance(value, list):
        for item in value:
            yield from _walk_dicts(item, depth=depth + 1)


def _first_value(items: Iterable[Dict[str, Any]], keys: tuple[str, ...]) -> Any:
    for item in items:
        for key in keys:
            if key in item and item.get(key) not in (None, ""):
                return item.get(key)
    return None


def extract_token_usage(result: Dict[str, Any] | None) -> Dict[str, Any]:
    """Best-effort extraction from provider JSON; never estimates missing usage."""
    payload = result if isinstance(result, dict) else {}
    dicts = list(_walk_dicts(payload))
    raw_values = [
        str(item.get(key) or "").strip()
        for item in dicts
        for key in ("stdout", "stderr")
        if item.get(key)
    ]
    # Some CLI adapters intentionally preserve the provider envelope as stdout.
    # Parse JSON-looking output before falling back to human-readable counters.
    for raw_value in raw_values:
        try:
            decoded = json.loads(raw_value)
        except (TypeError, ValueError):
            continue
        dicts.extend(_walk_dicts(decoded))
    input_tokens = _int_value(_first_value(dicts, _INPUT_KEYS))
    output_tokens = _int_value(_first_value(dicts, _OUTPUT_KEYS))
    cached_tokens = _int_value(_first_value(dicts, _CACHE_KEYS))
    total_tokens = _int_value(_first_value(dicts, _TOTAL_KEYS))
    model = str(_first_value(dicts, _MODEL_KEYS) or "").strip()

    raw_text = "\n".join(raw_values)
    patterns = {
        "input": r"(?i)(?:input|prompt)[ _-]?tokens?\D{0,12}([0-9][0-9,]*)",
        "output": r"(?i)(?:output|completion)[ _-]?tokens?\D{0,12}([0-9][0-9,]*)",
        "cached": r"(?i)(?:cached input|cache read)[ _-]?tokens?\D{0,12}([0-9][0-9,]*)",
        "total": r"(?i)total[ _-]?tokens?\D{0,12}([0-9][0-9,]*)",
        "codex_total": r"(?i)tokens used\s*[:\r\n ]+([0-9][0-9,]*)",
    }
    if not input_tokens and (match := re.search(patterns["input"], raw_text)):
        input_tokens = _int_value(match.group(1))
    if not output_tokens and (match := re.search(patterns["output"], raw_text)):
        output_tokens = _int_value(match.group(1))
    if not cached_tokens and (match := re.search(patterns["cached"], raw_text)):
        cached_tokens = _int_value(match.group(1))
    if not total_tokens:
        match = re.search(patterns["total"], raw_text) or re.search(patterns["codex_total"], raw_text)
        if match:
            total_tokens = _int_value(match.group(1))
    if not total_tokens and (input_tokens or output_tokens):
        total_tokens = input_tokens + output_tokens
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cached_input_tokens": cached_tokens,
        "total_tokens": total_tokens,
        "model": model,
        "reported": bool(input_tokens or output_tokens or total_tokens),
    }


class TokenUsageManager:
    def __init__(self, root: Path | None = None) -> None:
        self.root = (root or (Path(DATA_PATH) / "token_usage")).resolve()
        self.path = self.root / "usage.jsonl"
        self._lock = threading.RLock()

    def record_result(
        self,
        *,
        result: Dict[str, Any] | None,
        run_id: str,
        source: str,
        provider: str,
        model: str = "",
        agent_id: str = "",
        conversation_id: str = "",
    ) -> Dict[str, Any]:
        usage = extract_token_usage(result)
        record = {
            "usage_id": uuid.uuid4().hex,
            "run_id": str(run_id or "").strip(),
            "source": str(source or "unknown").strip().lower(),
            "provider": str(provider or "unknown").strip().lower(),
            "model": str(usage.get("model") or model or "unknown").strip(),
            "agent_id": str(agent_id or "").strip(),
            "conversation_id": str(conversation_id or "").strip(),
            "input_tokens": int(usage["input_tokens"]),
            "output_tokens": int(usage["output_tokens"]),
            "cached_input_tokens": int(usage["cached_input_tokens"]),
            "total_tokens": int(usage["total_tokens"]),
            "reported": bool(usage["reported"]),
            "captured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "captured_ts": time.time(),
        }
        with self._lock:
            existing = self._read_all()
            if record["run_id"]:
                previous = next((item for item in reversed(existing) if item.get("run_id") == record["run_id"]), None)
                if previous:
                    return previous
            self.root.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
        return record

    def statistics(self, *, start_date: str = "", end_date: str = "") -> Dict[str, Any]:
        rows = self._read_all()
        if start_date:
            rows = [item for item in rows if str(item.get("captured_at") or "")[:10] >= start_date[:10]]
        if end_date:
            rows = [item for item in rows if str(item.get("captured_at") or "")[:10] <= end_date[:10]]
        daily: Dict[str, Dict[str, int]] = {}
        providers: Dict[str, int] = {}
        models: Dict[str, int] = {}
        sources: Dict[str, int] = {}
        # provider -> model -> counters: the UI needs "per CLI, per model".
        provider_models: Dict[str, Dict[str, Dict[str, int]]] = {}
        for item in rows:
            total = _int_value(item.get("total_tokens"))
            day = str(item.get("captured_at") or "")[:10]
            bucket = daily.setdefault(day, {"input_tokens": 0, "output_tokens": 0, "cached_input_tokens": 0, "total_tokens": 0, "runs": 0})
            for key in ("input_tokens", "output_tokens", "cached_input_tokens", "total_tokens"):
                bucket[key] += _int_value(item.get(key))
            bucket["runs"] += 1
            provider = str(item.get("provider") or "unknown")
            model = str(item.get("model") or "unknown")
            source = str(item.get("source") or "unknown")
            providers[provider] = providers.get(provider, 0) + total
            models[model] = models.get(model, 0) + total
            sources[source] = sources.get(source, 0) + total
            model_bucket = provider_models.setdefault(provider, {}).setdefault(
                model,
                {"input_tokens": 0, "output_tokens": 0, "cached_input_tokens": 0, "total_tokens": 0, "runs": 0},
            )
            for key in ("input_tokens", "output_tokens", "cached_input_tokens", "total_tokens"):
                model_bucket[key] += _int_value(item.get(key))
            model_bucket["runs"] += 1
        return {
            "summary": {
                "total_tokens": sum(_int_value(item.get("total_tokens")) for item in rows),
                "input_tokens": sum(_int_value(item.get("input_tokens")) for item in rows),
                "output_tokens": sum(_int_value(item.get("output_tokens")) for item in rows),
                "cached_input_tokens": sum(_int_value(item.get("cached_input_tokens")) for item in rows),
                "runs": len(rows),
                "reported_runs": sum(1 for item in rows if item.get("reported")),
                "unknown_runs": sum(1 for item in rows if not item.get("reported")),
            },
            "daily": [{"date": day, **daily[day]} for day in sorted(daily)],
            "providers": [{"name": key, "tokens": value} for key, value in sorted(providers.items(), key=lambda pair: pair[1], reverse=True)],
            "models": [{"name": key, "tokens": value} for key, value in sorted(models.items(), key=lambda pair: pair[1], reverse=True)],
            "sources": [{"name": key, "tokens": value} for key, value in sorted(sources.items(), key=lambda pair: pair[1], reverse=True)],
            "provider_models": [
                {
                    "provider": provider,
                    "model": model,
                    "total_tokens": counters["total_tokens"],
                    "input_tokens": counters["input_tokens"],
                    "output_tokens": counters["output_tokens"],
                    "cached_input_tokens": counters["cached_input_tokens"],
                    "runs": counters["runs"],
                }
                for provider, models_by_name in provider_models.items()
                for model, counters in sorted(
                    models_by_name.items(),
                    key=lambda pair: pair[1]["total_tokens"],
                    reverse=True,
                )
            ],
        }

    def _read_all(self) -> List[Dict[str, Any]]:
        if not self.path.exists():
            return []
        rows: List[Dict[str, Any]] = []
        try:
            for line in self.path.read_text(encoding="utf-8").splitlines():
                try:
                    item = json.loads(line)
                except (TypeError, ValueError):
                    continue
                if isinstance(item, dict):
                    rows.append(item)
        except OSError:
            return []
        return rows


token_usage_manager = TokenUsageManager()
