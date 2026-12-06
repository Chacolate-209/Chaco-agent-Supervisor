from __future__ import annotations

"""
Scenario dialogue → AI JSON → bilingual keyword panel.

AI never runs website search. It only maintains planned keywords.

Each turn the model sees:
  - continuous user messages + prior assistant `response` texts
  - the current panel keyword list (so it can edit/replace as a whole)

JSON output (full replacement of the panel):
  {
    "response": "给用户看的中文回复",
    "keywords": [
      {"zh": "周报PPT", "en": "weekly report pptx"},
      {"zh": "演示文稿", "en": "presentation slides"}
    ]
  }

Panel UI shows `zh` only. Website search APIs use `en` (CN often ranks poorly).
After user-triggered search, session context + panel are cleared.
"""

import json
import re
import uuid
from datetime import datetime, timezone
from threading import RLock
from typing import Any, Dict, List, Optional

_SESSIONS: Dict[str, Dict[str, Any]] = {}
_LOCK = RLock()
_MAX_TURNS = 12


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _extract_json(text: str) -> Dict[str, Any]:
    raw = str(text or "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        pass
    fence = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", raw)
    if fence:
        try:
            data = json.loads(fence.group(1))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}
    brace = re.search(r"\{[\s\S]*\}", raw)
    if brace:
        try:
            data = json.loads(brace.group(0))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}
    return {}


def _llm_generate(messages: List[Dict[str, str]]) -> str:
    try:
        from server.app.core_tool.agent_toolkit.api import ProjectPreferredLLMAdapter
        import concurrent.futures

        adapter = ProjectPreferredLLMAdapter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(adapter.generate, messages=messages, tools=[])
            response = future.result(timeout=60)
        if isinstance(response, dict):
            content = response.get("content") or response.get("text") or ""
            if isinstance(content, list):
                parts = []
                for block in content:
                    if isinstance(block, dict) and block.get("text"):
                        parts.append(str(block["text"]))
                    else:
                        parts.append(str(block))
                return "\n".join(parts)
            return str(content or "")
        return str(response or "")
    except Exception as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def normalize_keywords(raw: Any, *, previous: Optional[List[Dict[str, str]]] = None) -> List[Dict[str, str]]:
    """
    Normalize to [{zh, en}, ...].
    Accepts list of objects, or legacy string lists paired loosely.
    Full replacement semantics: `raw` is the new full list (not a delta).
    """
    out: List[Dict[str, str]] = []
    seen = set()

    def _add(zh: str, en: str) -> None:
        zh_t = str(zh or "").strip()
        en_t = str(en or "").strip()
        if not zh_t and not en_t:
            return
        if not zh_t:
            zh_t = en_t
        if not en_t:
            # keep zh as fallback query; sites may still miss it
            en_t = zh_t
        key = f"{zh_t.lower()}::{en_t.lower()}"
        if key in seen:
            return
        seen.add(key)
        out.append({"zh": zh_t, "en": en_t})

    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                _add(
                    str(item.get("zh") or item.get("label") or item.get("cn") or ""),
                    str(item.get("en") or item.get("query") or item.get("search") or ""),
                )
            elif isinstance(item, str):
                text = item.strip()
                if not text:
                    continue
                # If looks Latin-heavy, treat as en; else zh
                if re.search(r"[A-Za-z]", text) and not re.search(r"[\u4e00-\u9fff]", text):
                    _add(text, text)
                else:
                    _add(text, text)
    elif isinstance(raw, dict):
        # {zh:[], en:[]} style
        zh_list = raw.get("zh") or raw.get("keywords_zh") or []
        en_list = raw.get("en") or raw.get("keywords_en") or []
        if isinstance(zh_list, list) or isinstance(en_list, list):
            zhs = [str(x).strip() for x in (zh_list or []) if str(x).strip()]
            ens = [str(x).strip() for x in (en_list or []) if str(x).strip()]
            n = max(len(zhs), len(ens))
            for i in range(n):
                _add(zhs[i] if i < len(zhs) else "", ens[i] if i < len(ens) else "")

    if out:
        return out[:10]
    # If model returned empty, keep previous rather than wiping accidentally
    if previous:
        return list(previous)[:10]
    return []


def panel_labels_zh(keywords: List[Dict[str, str]]) -> List[str]:
    return [str(k.get("zh") or k.get("en") or "").strip() for k in keywords if str(k.get("zh") or k.get("en") or "").strip()]


def search_queries_en(keywords: List[Dict[str, str]]) -> List[str]:
    """English (or latin) queries only — CN labels are for panel display."""
    out: List[str] = []
    seen = set()
    for k in keywords or []:
        en = str(k.get("en") or "").strip()
        zh = str(k.get("zh") or "").strip()
        cand = en or zh
        if not cand:
            continue
        # If en missing and zh has no latin, still pass through as last resort
        key = cand.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(cand)
    return out[:8]


def _heuristic_turn(
    user_text: str,
    history: List[Dict[str, str]],
    current_keywords: List[Dict[str, str]],
) -> Dict[str, Any]:
    text = str(user_text or "").strip()
    user_msgs = [str(m.get("content") or "") for m in history if m.get("role") == "user"]
    corpus = " ".join(user_msgs + [text])
    items: List[Dict[str, str]] = list(current_keywords or [])

    def upsert(zh: str, en: str) -> None:
        zh_t, en_t = zh.strip(), en.strip()
        for row in items:
            if row.get("zh") == zh_t or row.get("en") == en_t:
                row["zh"] = zh_t or row.get("zh") or en_t
                row["en"] = en_t or row.get("en") or zh_t
                return
        items.append({"zh": zh_t or en_t, "en": en_t or zh_t})

    if re.search(r"ppt|pptx|演示|周报|幻灯", corpus, re.I):
        upsert("周报PPT", "weekly report pptx")
        upsert("演示文稿", "presentation slides")
    if re.search(r"pdf|文档", corpus, re.I):
        upsert("PDF文档", "pdf document")
    if re.search(r"react|前端", corpus, re.I):
        upsert("React前端", "react frontend")
        upsert("网页设计", "web design")

    keywords = normalize_keywords(items)
    if not keywords:
        keywords = [{"zh": text[:20] or "技能", "en": "agent skill"}]
    return {
        "response": "已根据情景更新计划关键词（本地回退）。面板显示中文；真正搜索会优先用英文词。确认无误后请点「按参考词搜索」。",
        "keywords": keywords,
        "llm": False,
    }


def _llm_turn(
    user_text: str,
    history: List[Dict[str, str]],
    current_keywords: List[Dict[str, str]],
) -> Dict[str, Any]:
    panel_json = json.dumps(current_keywords or [], ensure_ascii=False)
    system = (
        "你在帮助用户规划去 Agent Skills 市场（skills.sh / SkillsMP 等）搜索时用的关键词。\n"
        "不要调用工具，不要自己执行搜索，不要编造搜索结果。\n"
        "只输出一段 JSON 文本：\n"
        "{\n"
        '  "response": "给用户看的中文回复",\n'
        '  "keywords": [\n'
        '    {"zh": "面板显示用的中文", "en": "website search English query"}\n'
        "  ]\n"
        "}\n"
        "规则：\n"
        "1) keywords 必须是【完整列表】，会整表替换当前面板（不是增量）。若要保留旧词，请在新列表里原样带上；要删改也直接在新列表里体现。\n"
        "2) 必须双语：zh 给面板显示；en 给网站搜索（英文/技术词优先，因为中文在海外 skills 站经常搜不到）。\n"
        "3) 3~8 条为宜。\n"
        "4) response 只写自然语言，不要再嵌套 JSON。\n"
        f"5) 当前面板关键词（请基于它修改并完整输出）: {panel_json}\n"
    )
    msgs: List[Dict[str, str]] = [{"role": "system", "content": system}]
    for m in history[-16:]:
        role = "assistant" if m.get("role") == "assistant" else "user"
        msgs.append({"role": role, "content": str(m.get("content") or "")})
    msgs.append({"role": "user", "content": str(user_text or "")})

    raw = _llm_generate(msgs)
    data = _extract_json(raw)
    if not data or data.get("error"):
        return _heuristic_turn(user_text, history, current_keywords)

    keywords = normalize_keywords(data.get("keywords"), previous=current_keywords)
    # Also accept legacy shapes
    if not keywords:
        keywords = normalize_keywords(
            {
                "zh": data.get("keywords_zh") or data.get("search_refs"),
                "en": data.get("keywords_en") or data.get("search_queries"),
            },
            previous=current_keywords,
        )
    response = str(data.get("response") or "").strip()
    if not response:
        response = "已更新计划关键词。确认面板无误后，请手动点击搜索。"
    if not keywords:
        return _heuristic_turn(user_text, history, current_keywords)
    return {"response": response, "keywords": keywords, "llm": True}


def _public_session(session: Dict[str, Any]) -> Dict[str, Any]:
    keywords = list(session.get("keywords") or [])
    return {
        "session_id": session.get("session_id"),
        "created_at": session.get("created_at"),
        "updated_at": session.get("updated_at"),
        "messages": list(session.get("messages") or []),
        "keywords": keywords,
        "panel_labels_zh": panel_labels_zh(keywords),
        "search_queries": search_queries_en(keywords),
        # backward-compatible alias for older UI
        "search_refs": panel_labels_zh(keywords),
        "last_response": session.get("last_response") or "",
    }


def start_session(*, opening: str = "") -> Dict[str, Any]:
    sid = f"skills-dlg-{uuid.uuid4().hex[:12]}"
    welcome = opening.strip() or (
        "先描述情景：希望 Agent 用什么样的 Skill。"
        "我会维护右侧中文关键词面板（内部同时准备英文搜索词）。"
        "你确认参考词合理后，再手动点「按参考词搜索」；我不会自动搜索。"
    )
    session = {
        "session_id": sid,
        "created_at": _now(),
        "updated_at": _now(),
        "messages": [{"role": "assistant", "content": welcome, "at": _now()}],
        "keywords": [],
        "last_response": welcome,
    }
    with _LOCK:
        _SESSIONS[sid] = session
    return _public_session(session)


def get_session(session_id: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        row = _SESSIONS.get(str(session_id or "").strip())
        return _public_session(row) if row else None


def turn(session_id: str, user_text: str, *, use_llm: bool = True) -> Dict[str, Any]:
    sid = str(session_id or "").strip()
    text = str(user_text or "").strip()
    if not sid:
        raise ValueError("session_id is required")
    if not text:
        raise ValueError("user message is required")

    with _LOCK:
        session = _SESSIONS.get(sid)
        if session is None:
            raise KeyError(f"session not found: {sid}")
        history = list(session.get("messages") or [])
        current_keywords = list(session.get("keywords") or [])
        user_count = len([m for m in history if m.get("role") == "user"])
        if user_count >= _MAX_TURNS:
            raise ValueError("dialogue turn limit reached; start a new session")

    result = (
        _llm_turn(text, history, current_keywords)
        if use_llm
        else _heuristic_turn(text, history, current_keywords)
    )

    with _LOCK:
        session = _SESSIONS[sid]
        session["messages"].append({"role": "user", "content": text, "at": _now()})
        session["messages"].append(
            {"role": "assistant", "content": result["response"], "at": _now()}
        )
        # Full replacement (not merge)
        session["keywords"] = list(result.get("keywords") or [])
        session["last_response"] = result["response"]
        session["updated_at"] = _now()
        out = _public_session(session)
        out["turn"] = {
            "response": result["response"],
            "keywords": list(result.get("keywords") or []),
            "panel_labels_zh": out["panel_labels_zh"],
            "search_queries": out["search_queries"],
            "llm": bool(result.get("llm")),
        }
    return out


def clear_after_search(session_id: str) -> Dict[str, Any]:
    """Clear dialogue context and keyword panel after user-triggered search."""
    sid = str(session_id or "").strip()
    with _LOCK:
        session = _SESSIONS.get(sid)
        if session is None:
            # recreate empty shell
            return start_session()
        note = "已发起搜索。对话与关键词面板已清空，可以开始下一段情景。"
        session["messages"] = [{"role": "assistant", "content": note, "at": _now()}]
        session["keywords"] = []
        session["last_response"] = note
        session["updated_at"] = _now()
        return _public_session(session)
