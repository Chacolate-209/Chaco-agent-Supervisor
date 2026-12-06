from __future__ import annotations

import json
import sys
import contextlib
import io
import logging
from pathlib import Path
from typing import Any, Dict, List


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.chat_llm import Chat_llm
from server.app.core_tool.core.task_processor import TaskProcessor
from server.app.prompt.task_prompts import task_processing_prompt


def _pick_fields(plan: Dict[str, Any]) -> Dict[str, Any]:
    params = plan.get("params") if isinstance(plan.get("params"), dict) else {}
    return {
        "tool": plan.get("tool"),
        "mode": plan.get("mode"),
        "delivery_mode": plan.get("delivery_mode"),
        "ui_event": plan.get("ui_event"),
        "query": plan.get("query"),
        "think": plan.get("think"),
        "params": {
            "query": params.get("query"),
            "query_mode": params.get("query_mode"),
            "delivery_mode": params.get("delivery_mode"),
            "ui_event": params.get("ui_event"),
        },
        "direct_reply": plan.get("direct_reply"),
    }


def _compact_items(items: Any, limit: int = 3) -> List[Dict[str, Any]]:
    if not isinstance(items, list):
        return []
    compact: List[Dict[str, Any]] = []
    for item in items[:limit]:
        if not isinstance(item, dict):
            continue
        compact.append(
            {
                "file_name": item.get("file_name"),
                "file_path": item.get("file_path"),
                "use_case": item.get("use_case"),
            }
        )
    return compact


def _compact_message(value: Any, limit: int = 240) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit] + "..."


def run_case(processor: TaskProcessor, user_input: str) -> Dict[str, Any]:
    processor.think_pool = []
    processor.data_manager.clear()
    processor._context_block_ids = []
    processor._context_file_names = []
    processor.current_user_input = user_input
    processor.current_selected_skill_ids = []
    processor.current_session_id = ""
    processor.current_conversation_id = "actual_llm_file_lookup_test"
    processor.current_client_type = "desktop"

    prompt = processor._build_current_prompt(user_input, task_processing_prompt)
    captured_stdout = io.StringIO()
    captured_stderr = io.StringIO()
    with contextlib.redirect_stdout(captured_stdout), contextlib.redirect_stderr(captured_stderr):
        raw = Chat_llm(prompt=prompt, message=user_input)
        parsed = processor._parse_llm_response(raw, user_input)

    execution_result: Dict[str, Any] | None = None
    actual_emit = False
    if parsed.get("tool") == "file_manage":
        with contextlib.redirect_stdout(captured_stdout), contextlib.redirect_stderr(captured_stderr):
            execution_result = processor._execute_task_plan(parsed, user_input)
        actual_emit = processor._is_user_visible_file_lookup(parsed, execution_result or {})

    payload = processor._extract_file_agent_payload(execution_result or {}) if execution_result else {}
    file_items = payload.get("file_items") if isinstance(payload.get("file_items"), list) else []
    references = payload.get("references") if isinstance(payload.get("references"), list) else []
    return {
        "user_input": user_input,
        "raw": raw,
        "parsed": _pick_fields(parsed),
        "execution": {
            "success": execution_result.get("success") if isinstance(execution_result, dict) else None,
            "message_preview": _compact_message(
                execution_result.get("message") if isinstance(execution_result, dict) else "",
            ),
            "mode": payload.get("mode"),
            "count": payload.get("count") or len(file_items) or len(references),
            "file_items": _compact_items(file_items),
            "references": _compact_items(references),
            "actual_emit_file_cards": actual_emit,
        },
        "captured_stdout_chars": len(captured_stdout.getvalue()),
        "captured_stderr_chars": len(captured_stderr.getvalue()),
        "would_emit_file_cards_with_success_items": processor._is_user_visible_file_lookup(
            parsed,
            {
                "success": True,
                "result": {
                    "mode": "file_name",
                    "query": user_input,
                    "file_items": [
                        {
                            "file_name": "paper_candidates-20260407-103202.md",
                            "file_path": "documents/paper_candidates-20260407-103202.md",
                            "use_case": "论文候选清单",
                        }
                    ],
                },
            },
        ),
    }


def main() -> int:
    logging.disable(logging.CRITICAL)
    processor = TaskProcessor()
    cases: List[str] = [
        "找一下机器人论文 PDF 文件",
        "帮我找文件，机器人论文 PDF",
        "查一下资料库里有没有机器人论文 PDF",
        "定位一下 paper_candidates 这个文件",
        "根据归档的销售数据写一份分析报告",
        "读取行业分析报告内容并总结给我",
    ]
    results = [run_case(processor, item) for item in cases]
    print(json.dumps({"ok": True, "cases": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
