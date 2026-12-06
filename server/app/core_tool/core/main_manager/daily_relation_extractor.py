"""
Daily memory consolidation and graph relation extraction.
"""

import json
import logging
from typing import Any, Dict, List

from server.app.core_tool.core.chat_llm import Chat_llm
from server.app.core_tool.core.memory_domains import (
    DOMAIN_EVENT,
    DOMAIN_PREFERENCE,
    DOMAIN_RESOURCE,
    default_subcategory,
    normalize_domain,
    normalize_subcategory,
)
from server.app.core_tool.core.main_manager.history_manager import history_manager
from server.app.core_tool.core.main_manager.memory_identity import (
    get_memory_owner_session_id,
    normalize_self_reference,
)
from server.app.core_tool.core.main_manager.session_entity_extractor import (
    normalize_extracted_fact_payload,
    session_entity_extractor,
)
from server.app.core_tool.core.tinydb_util import db_manager

logger = logging.getLogger(__name__)

EPISODE_PROMPT = """
你是对话情节整理器。请根据给定的聊天记录和工作记忆，生成一个适合长期检索的 episode。

只输出 JSON：
{
  "topic": "一句话主题",
  "summary": "2-4 句，可复用、可回忆的情节总结",
  "tags": ["标签1", "标签2"],
  "salience": 0.0,
  "outcome": "本轮最终结果或结论",
  "open_loops": ["尚未闭环的点"],
  "next_steps": ["下一步行动"],
  "why_relevant": "以后为什么值得再拿出来"
}

要求：
1. summary 重点写主题、进展、结论，不要复述所有闲聊。
2. salience 代表这段对话对长期记忆的重要程度，范围 0 到 1。
3. 如果有待办、承诺、未回复事项，尽量放进 open_loops 或 next_steps。
4. 如果内容不值得形成长期情节，topic 和 summary 置空，salience 置 0。
"""

SEMANTIC_FACT_PROMPT = """
你是长期事实固化器。根据聊天、工作记忆和 episode，去重并保留值得跨会话召回的事实。

只输出 JSON 对象：{"facts":[{"domain":"event|preference|resource","text":"完整事实","evidence":"用户原话连续片段","subject":"事实主语，通常是用户","locator":"可选，仅 resource：路径、URL 或可定位标题","entities":[{"name":"实体名","description":"该实体在此事实中是谁或是什么"}]}]}

规则：
1. 事实是唯一固化单位；不要先分类为偏好、约束、计划等 type/kind，也不要输出固定实体类别。
2. 必须保留否定、条件、时间、对象和程度。每条一件事，最多 12 条；没有长期价值时输出空 facts。
3. entities 与事实一起抽取，只输出 name、description，不输出 role、ID、category、attributes 或关系枚举；entities 至少包含 subject。
4. evidence 优先使用输入中已有的用户证据；助手内容不能作为用户事实主证据。
5. event 只写发生过的具体事件；preference 只保留跨任务仍成立的明确偏好、约束、协作/交付习惯和稳定工作方式；项目的一次选择、执行过程、单次 deadline 和推断经验进入项目图谱/卡片，不写进这里。preference 的 entities 只保留用户和跨项目稳定的人物/组织。
6. resource 只保存需要再次找回的资料线索和用途，不复制外部正文；必须填写 locator。
7. 不输出 kind、type、memory_role、predicate/value、status、confidence 或业务 ID；只使用上述契约里的字段。
"""


def _normalize_semantic_fact_type(value: Any) -> str:
    fact_type = str(value or "").strip().lower()
    if fact_type in {"plan", "open_loop"}:
        return "plan"
    return "fact"


MEMORY_FACT_ROLE_ALIASES = {
    "fact": "fact",
    "事实": "fact",
    "constraint": "constraint",
    "限制": "constraint",
    "约束": "constraint",
    "requirement": "constraint",
    "preference": "preference",
    "偏好": "preference",
    "habit": "routine",
    "习惯": "routine",
    "routine": "routine",
    "惯例": "routine",
    "practice": "practice",
    "工作经验": "practice",
    "goal": "goal",
    "目标": "goal",
    "objective": "goal",
    "aversion": "aversion",
    "厌恶": "aversion",
    "dislike": "aversion",
    "temporary_state": "temporary_state",
    "temporary": "temporary_state",
    "当前状态": "temporary_state",
    "state": "temporary_state",
    "person_context": "person_context",
    "人物背景": "person_context",
    "resource": "resource",
    "资源": "resource",
    "reference": "resource",
    "followup": "followup",
    "待跟进": "followup",
    "plan": "plan",
    "计划": "plan",
}

VALID_MEMORY_FACT_ROLES = set(MEMORY_FACT_ROLE_ALIASES.values())
VALID_MEMORY_FACT_STATUSES = {
    "proposed",
    "confirmed",
    "ignored",
    "resolved",
    "expired",
}


class DailyRelationExtractor:
    def __init__(self) -> None:
        self.db_manager = db_manager

    def stop_scheduler(self) -> None:
        logger.debug("stop_scheduler called (no-op)")

    def process_unprocessed_chat_records(self):
        """Calendar-day chat consolidation is disabled.

        Automatic conversation memory is written by the threshold extraction
        pool.  Keeping this compatibility entrypoint as a no-op prevents older
        callers from silently re-extracting the same chat transcript.
        """
        return {"disabled": True, "reason": "memory_is_committed_by_extraction_pool"}

    def consolidate_conversation_bucket(
        self,
        date_str: str,
        *,
        conversation_id: str,
        episode_topic_default: str = "对话片段",
        episode_source_label: str = "",
    ) -> Dict[str, Any]:
        """Promote one conversation's provisional working items for a date (graph + facts).

        Used by life capture after day-structure, and safe to call independently of
        full chat consolidation. Still uses fact/episode LLM when items warrant it.
        """
        day = str(date_str or "")[:10]
        conv = str(conversation_id or "").strip() or "global"
        if not day:
            return {"ok": False, "error": "missing date"}

        owner_session_id = get_memory_owner_session_id()
        session_items = session_entity_extractor.list_items_for_date(
            day,
            conversation_id=conv,
            statuses=["provisional"],
        )
        if not session_items:
            return {
                "ok": True,
                "date": day,
                "conversation_id": conv,
                "episodes": 0,
                "semantic_facts": 0,
                "entities": 0,
                "relations": 0,
                "skipped": True,
                "reason": "no_provisional_items",
            }

        session_records: List[Dict[str, Any]] = []
        entity_count = len({
            str(mention.get("name") or "").strip()
            for item in session_items
            for mention in (item.get("entity_mentions") or [])
            if isinstance(mention, dict) and str(mention.get("name") or "").strip()
        })

        episode = self._build_episode(
            day,
            owner_session_id,
            conv,
            session_records,
            session_items,
        )
        # Prefer a life-friendly default topic when model returns empty
        if not str(episode.get("topic") or "").strip():
            episode["topic"] = episode_topic_default
        if episode_source_label and not str(episode.get("why_relevant") or "").strip():
            episode["why_relevant"] = f"来源：{episode_source_label}"

        episode_id = None
        episode_count = 0
        if episode.get("summary"):
            episode_summary_text = self._compose_episode_summary_text(episode)
            episode_tags = self._compose_episode_tags(episode)
            if episode_source_label and episode_source_label not in episode_tags:
                episode_tags = list(episode_tags) + [episode_source_label]
            episode_id = history_manager.create_episode(
                session_id=owner_session_id,
                conversation_id=conv,
                date=day,
                topic=episode.get("topic") or episode_topic_default,
                summary_text=episode_summary_text,
                tags=episode_tags,
                start_record_id=None,
                end_record_id=None,
                salience=float(episode.get("salience") or 0.5),
                source="life_capture" if episode_source_label == "life_capture" else "daily_consolidation",
            )
            episode_count = 1

        facts = self._build_semantic_facts(
            day,
            owner_session_id,
            conv,
            session_records,
            session_items,
            episode,
            episode_id=episode_id,
        )
        # Tag life-sourced facts for provenance
        if episode_source_label == "life_capture":
            for fact in facts:
                if not isinstance(fact, dict):
                    continue
                if not str(fact.get("source_type") or "").strip():
                    fact["source_type"] = "daily_consolidation"
                ref = str(fact.get("source_ref") or "").strip()
                if not ref or ref.startswith("conversation:"):
                    # keep item-level life_event refs when present on items
                    for it in session_items:
                        sref = str(it.get("source_ref") or "")
                        if sref.startswith("life_event:") or sref.startswith("life_day:"):
                            fact["source_ref"] = sref
                            break
                    else:
                        fact["source_ref"] = f"life_day:{day}|conversation:{conv}"

        inserted = self.db_manager.upsert_semantic_facts(facts)
        fact_count = len(inserted)
        self._reconcile_new_facts(inserted)

        relation_result = {
            "entities": entity_count,
            "relations": 0,
            "errors": [],
            "scheduled": fact_count,
        }
        finalized_ids = [
            str(item.get("item_id") or "")
            for item in session_items
            if item.get("item_id")
        ]
        if finalized_ids:
            session_entity_extractor.mark_items_finalized(finalized_ids)

        result = {
            "ok": True,
            "date": day,
            "conversation_id": conv,
            "episodes": episode_count,
            "semantic_facts": fact_count,
            "entities": entity_count,
            "relations": int(relation_result.get("relations") or 0),
            "relation_errors": list(relation_result.get("errors") or []),
            "items": len(session_items),
        }
        logger.info("Conversation bucket consolidation complete: %s", result)
        return result

    def _reconcile_new_facts(self, facts: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Let the model retire a fact that the user has just contradicted."""
        if not facts:
            return {"checked": 0, "expired": 0}
        try:
            from server.app.core_tool.core.main_manager.fact_reconciler import (
                reconcile_new_facts,
            )

            return reconcile_new_facts(facts, db_manager=self.db_manager)
        except Exception:
            logger.debug("fact reconciliation failed", exc_info=True)
            return {"checked": 0, "expired": 0}

    def _build_episode(
        self,
        date_str: str,
        session_id: str,
        conversation_id: str,
        records: List[Dict[str, Any]],
        items: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        rendered_dialogue = self._render_dialogues(records)
        rendered_items = json.dumps(items[:12], ensure_ascii=False, indent=2)
        prompt = (
            f"{EPISODE_PROMPT}\n\n"
            f"日期: {date_str}\n"
            f"session_id: {session_id}\n\n"
            f"conversation_id: {conversation_id}\n\n"
            f"聊天记录:\n{rendered_dialogue or '无'}\n\n"
            f"工作记忆:\n{rendered_items}\n"
        )
        parsed = self._parse_json_object(Chat_llm(message="", prompt=prompt, flag=0))
        if not parsed:
            return self._fallback_episode(records, items)
        summary = str(parsed.get("summary") or "").strip()
        if not summary:
            return self._fallback_episode(records, items)
        return {
            "topic": str(parsed.get("topic") or "对话片段").strip() or "对话片段",
            "summary": summary,
            "tags": list(parsed.get("tags") or []),
            "salience": max(0.0, min(float(parsed.get("salience") or 0.5), 1.0)),
            "outcome": str(parsed.get("outcome") or "").strip(),
            "open_loops": self._normalize_text_list(parsed.get("open_loops"), limit=4),
            "next_steps": self._normalize_text_list(parsed.get("next_steps"), limit=4),
            "why_relevant": str(parsed.get("why_relevant") or "").strip(),
        }

    def _fallback_episode(self, records: List[Dict[str, Any]], items: List[Dict[str, Any]]) -> Dict[str, Any]:
        topic = ""
        for item in items:
            if item.get("type") == "topic" and item.get("text"):
                topic = str(item.get("text"))
                break
        if not topic:
            topic = "对话片段"

        snippets: List[str] = []
        for item in items[:3]:
            if item.get("text"):
                snippets.append(str(item["text"]))
        if not snippets:
            for record in records[:2]:
                snippets.append(str(record.get("user_input") or ""))
        summary = "；".join(snippet for snippet in snippets if snippet).strip()
        return {
            "topic": topic,
            "summary": summary[:300],
            "tags": self._derive_episode_tags(items),
            "salience": 0.45 if summary else 0.0,
            "outcome": snippets[0][:140] if snippets else "",
            "open_loops": self._derive_episode_open_loops(items),
            "next_steps": self._derive_episode_next_steps(items),
            "why_relevant": "包含用户后续可能继续追问或沿用的生活安排线索" if summary else "",
        }

    def _build_semantic_facts(
        self,
        date_str: str,
        session_id: str,
        conversation_id: str,
        records: List[Dict[str, Any]],
        items: List[Dict[str, Any]],
        episode: Dict[str, Any],
        *,
        episode_id: Any,
    ) -> List[Dict[str, Any]]:
        prompt = (
            f"{SEMANTIC_FACT_PROMPT}\n\n"
            f"日期: {date_str}\n"
            f"session_id: {session_id}\n\n"
            f"conversation_id: {conversation_id}\n\n"
            f"聊天记录:\n{self._render_dialogues(records) or '无'}\n\n"
            f"工作记忆:\n{json.dumps(items[:16], ensure_ascii=False, indent=2)}\n\n"
            f"episode:\n{json.dumps(episode, ensure_ascii=False, indent=2)}\n"
        )
        parsed = self._parse_json_array(Chat_llm(message="", prompt=prompt, flag=0))
        if not parsed:
            parsed = self._fallback_facts(items)

        normalized: List[Dict[str, Any]] = []
        for fact in parsed:
            if not isinstance(fact, dict):
                continue
            if "domain" in fact and "text" in fact and "type" not in fact:
                fact = normalize_extracted_fact_payload(fact)
            if not fact:
                continue
            subject = normalize_self_reference(fact.get("subject"))
            predicate = str(fact.get("predicate") or "").strip()
            value = str(fact.get("value") or "").strip()
            fact_type = _normalize_semantic_fact_type(
                fact.get("fact_type") or fact.get("type") or "fact"
            )
            if not subject or not predicate or not value:
                continue
            status = self._normalize_fact_status(
                fact.get("status") or fact.get("state"),
                fact_type=fact_type,
            )
            memory_role = self._normalize_memory_role(
                fact.get("memory_role"),
                item_type=fact_type,
                predicate=predicate,
                text=str(fact.get("text") or ""),
            )
            valid_at = self._normalize_valid_at(
                fact.get("valid_at") or fact.get("observed_at"),
                date_str=date_str,
                items=items,
            )
            entity_refs = self._collect_entity_refs_for_fact(
                subject=subject,
                predicate=predicate,
                value=value,
                text=fact.get("text") or "",
                items=items,
                explicit_refs=fact.get("entity_refs"),
            )
            evidence_text = self._normalize_evidence_text(
                fact.get("evidence_text")
                or self._find_evidence_text_for_fact(
                    subject=subject,
                    predicate=predicate,
                    value=value,
                    text=fact.get("text") or "",
                    items=items,
                )
            )
            evidence_origin = self._resolve_evidence_origin(
                evidence_text,
                items=items,
                records=records,
            )
            entity_mentions = list(fact.get("entity_mentions") or [])
            if not entity_mentions:
                # Carry the working-fact mention snapshot forward; the semantic
                # model is not required to repeat entity descriptions.
                match_text = (str(fact.get("text") or "") + " " + evidence_text).strip()
                for working_item in items:
                    mentions = [
                        dict(item) for item in (working_item.get("entity_mentions") or [])
                        if isinstance(item, dict) and str(item.get("name") or "").strip()
                    ]
                    if not mentions:
                        continue
                    working_text = str(working_item.get("text") or "").strip()
                    if working_text and (working_text in match_text or match_text in working_text):
                        entity_mentions = mentions
                        break
            memory_domain = self._normalize_memory_domain(
                fact.get("memory_domain")
                or self._find_memory_domain_for_fact(
                    subject=subject,
                    predicate=predicate,
                    value=value,
                    text=str(fact.get("text") or ""),
                    items=items,
                ),
                memory_role=memory_role,
                source_type="daily_consolidation",
            )
            if memory_domain == DOMAIN_PREFERENCE and memory_role == "resource":
                memory_role = "preference"
            subcategory = normalize_subcategory(
                fact.get("subcategory") or memory_role,
                domain=memory_domain,
            ) or default_subcategory(memory_domain)
            normalized.append(
                {
                    "subject": subject,
                    "predicate": predicate,
                    "value": value,
                    "text": str(fact.get("text") or f"{subject} {predicate} {value}").strip(),
                    "fact_type": fact_type,
                    "status": status,
                    "memory_role": subcategory or memory_role,
                    "memory_domain": memory_domain,
                    "subcategory": subcategory,
                    "resource_locator": self._resolve_resource_locator(
                        fact,
                        memory_role=memory_role,
                        value=value,
                        items=items,
                    ),
                    "valid_at": valid_at,
                    "invalid_at": self._normalize_optional_time(fact.get("invalid_at")),
                    "source_type": "daily_consolidation",
                    "source_ref": self._build_semantic_source_ref(
                        conversation_id=conversation_id,
                        episode_id=episode_id,
                    ),
                    "source_episode_ids": self._build_source_episode_ids(episode_id),
                    "evidence_text": evidence_text,
                    "evidence_level": self._normalize_evidence_level(fact.get("evidence_level")),
                    "evidence_origin": evidence_origin,
                    "entity_refs": entity_refs,
                    "entity_mentions": entity_mentions,
                }
            )
        return normalized

    @staticmethod
    def _normalize_match_text(text: Any) -> str:
        return "".join(str(text or "").strip().lower().split())

    @classmethod
    def _collect_entity_refs_for_fact(
        cls,
        *,
        subject: str,
        predicate: str,
        value: str,
        text: str,
        items: List[Dict[str, Any]],
        explicit_refs: Any = None,
    ) -> List[str]:
        searchable = cls._normalize_match_text(
            " ".join(
                part
                for part in [subject, predicate, value, str(text or "").strip()]
                if str(part or "").strip()
            )
        )
        refs: List[str] = [normalize_self_reference(subject)]
        for item in cls._normalize_text_list(explicit_refs, limit=8):
            refs.append(normalize_self_reference(item))
        for item in items:
            for entity in item.get("entity_mentions") or []:
                if not isinstance(entity, dict):
                    continue
                name = str(entity.get("name") or "").strip()
                normalized_name = cls._normalize_match_text(name)
                if name and normalized_name and normalized_name in searchable:
                    refs.append(normalize_self_reference(name))
        return list(dict.fromkeys(refs))

    @staticmethod
    def _fallback_facts(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        promoted: List[Dict[str, Any]] = []
        for item in items:
            item_type = item.get("type")
            if item_type not in {"fact", "preference", "plan", "open_loop"}:
                continue
            role = str(item.get("memory_role") or "").strip().lower()
            if DailyRelationExtractor._is_low_value_working_item_for_semantic(item):
                continue
            fact_type = _normalize_semantic_fact_type(item_type)
            subject = normalize_self_reference(item.get("subject")) or "用户"
            predicate = item.get("predicate") or fact_type
            value = item.get("value") or item.get("text") or ""
            text = item.get("text") or f"{subject} {predicate} {value}"
            item_date = str(item.get("date") or "").strip()
            memory_role = DailyRelationExtractor._normalize_memory_role(
                role,
                item_type=str(item_type or ""),
                predicate=str(predicate or ""),
                text=str(text or ""),
            )
            # High-trust working items (user constraint) stay proposed until affirm/panel confirm
            evidence = item.get("evidence_level") or "stated"
            if str(item.get("memory_role") or "").lower() == "constraint":
                evidence = item.get("evidence_level") or "stated"
            promoted.append(
                {
                    "fact_type": fact_type,
                    "subject": subject,
                    "predicate": predicate,
                    "value": value,
                    "text": text,
                    "status": "proposed",
                    "memory_role": memory_role,
                    "memory_domain": DailyRelationExtractor._normalize_memory_domain(
                        item.get("memory_domain"),
                        memory_role=memory_role,
                        source_type=item.get("source_type"),
                    ),
                    "resource_locator": str(
                        item.get("resource_locator")
                        or (value if memory_role == "resource" else "")
                    ).strip()[:500],
                    "valid_at": item.get("updated_at") or (f"{item_date}T00:00:00" if item_date else ""),
                    "invalid_at": "",
                    "source_type": item.get("source_type") or "working_memory",
                    "source_ref": item.get("source_ref") or item.get("conversation_id") or "",
                    "evidence_text": item.get("evidence_text") or item.get("text") or "",
                    "evidence_level": evidence,
                    "evidence_origin": item.get("evidence_origin") or "user",
                    "entity_refs": DailyRelationExtractor._collect_entity_refs_for_memory_item(
                        item,
                        subject=subject,
                    ),
                    "entity_mentions": list(item.get("entity_mentions") or []),
                }
            )
        return promoted

    @staticmethod
    def _build_semantic_source_ref(*, conversation_id: str, episode_id: Any) -> str:
        parts = [f"conversation:{conversation_id}"] if str(conversation_id or "").strip() else []
        if episode_id is not None and str(episode_id or "").strip():
            parts.append(f"episode:{episode_id}")
        return "|".join(parts)

    @staticmethod
    def _build_source_episode_ids(episode_id: Any) -> List[str]:
        text = str(episode_id or "").strip()
        return [text] if text else []

    @staticmethod
    def _normalize_evidence_text(value: Any) -> str:
        return " ".join(str(value or "").strip().split())[:180]

    @staticmethod
    def _normalize_evidence_level(value: Any) -> str:
        normalized = str(value or "").strip().lower()
        if normalized in {"confirmed", "stated", "inferred", "weak"}:
            return normalized
        return "stated"

    @classmethod
    def _resolve_evidence_origin(
        cls,
        evidence_text: Any,
        *,
        items: List[Dict[str, Any]],
        records: List[Dict[str, Any]],
    ) -> str:
        evidence = cls._normalize_match_text(evidence_text)
        if not evidence:
            return "assistant"
        for record in records or []:
            user_text = cls._normalize_match_text(record.get("user_input"))
            if user_text and (evidence in user_text or user_text in evidence):
                return "user"
        for item in items or []:
            item_evidence = cls._normalize_match_text(
                item.get("evidence_text") or item.get("text")
            )
            if item_evidence and (evidence in item_evidence or item_evidence in evidence):
                origin = str(item.get("evidence_origin") or "user").strip().lower()
                if origin in {"user", "assistant", "external", "manual"}:
                    return origin
        return "assistant"

    @staticmethod
    def _normalize_fact_status(value: Any, *, fact_type: str) -> str:
        """Auto consolidation defaults to proposed; only explicit statuses stick."""
        status = str(value or "").strip().lower()
        if status not in VALID_MEMORY_FACT_STATUSES:
            # Humble default: automatic facts need user confirm / panel confirm
            status = "proposed"
        if fact_type != "plan" and status == "resolved":
            return "proposed"
        return status

    @staticmethod
    def _normalize_optional_time(value: Any) -> str:
        raw = str(value or "").strip()
        if not raw:
            return ""
        if raw.lower() in {"none", "null", "n/a", "unknown", "不确定", "未知"}:
            return ""
        return raw

    @classmethod
    def _normalize_valid_at(cls, value: Any, *, date_str: str, items: List[Dict[str, Any]]) -> str:
        valid_at = cls._normalize_optional_time(value)
        if valid_at:
            return valid_at
        for item in items:
            updated_at = cls._normalize_optional_time(item.get("updated_at"))
            if updated_at:
                return updated_at
        return f"{date_str}T00:00:00" if str(date_str or "").strip() else ""

    @classmethod
    def _collect_entity_refs_for_memory_item(cls, item: Dict[str, Any], *, subject: str) -> List[str]:
        refs: List[str] = [normalize_self_reference(subject)]
        entity = item.get("entity") if isinstance(item.get("entity"), dict) else {}
        entity_name = str(entity.get("name") or "").strip()
        if entity_name:
            refs.append(normalize_self_reference(entity_name))
        for ref in cls._normalize_text_list(item.get("entity_refs"), limit=8):
            refs.append(normalize_self_reference(ref))
        return list(dict.fromkeys(ref for ref in refs if ref))

    @classmethod
    def _find_evidence_text_for_fact(
        cls,
        *,
        subject: str,
        predicate: str,
        value: str,
        text: str,
        items: List[Dict[str, Any]],
    ) -> str:
        target = cls._normalize_match_text(" ".join([subject, predicate, value, text]))
        if not target:
            return ""
        best = ""
        best_score = 0
        for item in items:
            evidence = str(item.get("evidence_text") or item.get("text") or "").strip()
            if not evidence:
                continue
            candidate = cls._normalize_match_text(
                " ".join(
                    str(item.get(key) or "")
                    for key in ("subject", "predicate", "value", "text")
                )
            )
            if not candidate:
                continue
            score = sum(1 for token in (subject, predicate, value) if token and cls._normalize_match_text(token) in candidate)
            if cls._normalize_match_text(evidence) in target:
                score += 1
            if score > best_score:
                best = evidence
                best_score = score
        return best[:180]

    @classmethod
    def _find_memory_domain_for_fact(
        cls,
        *,
        subject: str,
        predicate: str,
        value: str,
        text: str,
        items: List[Dict[str, Any]],
    ) -> str:
        target = cls._normalize_match_text(" ".join([subject, predicate, value, text]))
        best_domain = ""
        best_score = 0
        for item in items:
            domain = normalize_domain(item.get("memory_domain"))
            if not domain:
                continue
            candidate = cls._normalize_match_text(
                " ".join(str(item.get(key) or "") for key in ("subject", "predicate", "value", "text"))
            )
            if not candidate:
                continue
            score = sum(
                1
                for token in (subject, predicate, value)
                if token and cls._normalize_match_text(token) in candidate
            )
            if candidate in target or target in candidate:
                score += 1
            if score > best_score:
                best_domain = domain
                best_score = score
        return best_domain

    @staticmethod
    def _resolve_resource_locator(
        fact: Dict[str, Any],
        *,
        memory_role: str,
        value: str,
        items: List[Dict[str, Any]],
    ) -> str:
        if memory_role != "resource":
            return ""
        explicit = str(fact.get("resource_locator") or "").strip()
        if explicit:
            return explicit[:500]
        for item in items:
            locator = str(item.get("resource_locator") or "").strip()
            if locator:
                return locator[:500]
        return str(value or "").strip()[:500]

    @staticmethod
    def _is_low_value_working_item_for_semantic(item: Dict[str, Any]) -> bool:
        text = str(item.get("text") or "").strip()
        predicate = str(item.get("predicate") or "").strip().lower()
        value = str(item.get("value") or "").strip()
        role = str(item.get("memory_role") or "").strip().lower()
        item_type = str(item.get("type") or "").strip().lower()
        combined = " ".join(part for part in [text, predicate, value, role, item_type] if part)
        compact = "".join(combined.lower().split())
        if not compact:
            return True
        strong_roles = {
            "constraint",
            "preference",
            "routine",
            "goal",
            "aversion",
            "person_context",
            "resource",
            "followup",
            "plan",
        }
        has_semantic_role = role in strong_roles
        if len(compact) <= 8 and not has_semantic_role:
            return True
        if predicate in {"请求", "求助", "需要", "询问", "问", "要求"} and not has_semantic_role:
            return True
        if any(token in combined for token in ("用户请求帮助", "用户需要帮助", "用户请求处理", "帮忙处理")) and not has_semantic_role:
            return True
        return False

    @staticmethod
    def _normalize_text_list(value: Any, *, limit: int) -> List[str]:
        if isinstance(value, str):
            import re

            raw_items = re.split(r"[,，\n]+", value)
        elif isinstance(value, (list, tuple, set)):
            raw_items = list(value)
        else:
            raw_items = [value]
        result: List[str] = []
        seen = set()
        for item in raw_items:
            text = str(item or "").strip()
            key = "".join(text.lower().split())
            if not text or not key or key in seen:
                continue
            seen.add(key)
            result.append(text[:120])
            if len(result) >= limit:
                break
        return result

    @staticmethod
    def _derive_episode_tags(items: List[Dict[str, Any]]) -> List[str]:
        result: List[str] = []
        seen = set()
        for item in items:
            for candidate in (item.get("memory_role"), item.get("predicate"), item.get("type")):
                text = str(candidate or "").strip()
                key = "".join(text.lower().split())
                if not text or not key or key in seen:
                    continue
                seen.add(key)
                result.append(text[:24])
                if len(result) >= 4:
                    return result
        return result

    @classmethod
    def _derive_episode_open_loops(cls, items: List[Dict[str, Any]]) -> List[str]:
        loops: List[str] = []
        for item in items:
            if item.get("type") not in {"open_loop", "plan"}:
                continue
            text = str(item.get("text") or item.get("value") or "").strip()
            if text:
                loops.append(text)
        return cls._normalize_text_list(loops, limit=4)

    @classmethod
    def _derive_episode_next_steps(cls, items: List[Dict[str, Any]]) -> List[str]:
        steps: List[str] = []
        for item in items:
            if str(item.get("memory_role") or "") in {"followup", "goal", "plan"} or item.get("type") in {"plan", "open_loop"}:
                text = str(item.get("text") or item.get("value") or "").strip()
                if text:
                    steps.append(text)
        return cls._normalize_text_list(steps, limit=3)

    @classmethod
    def _compose_episode_summary_text(cls, episode: Dict[str, Any]) -> str:
        parts: List[str] = []
        summary = str(episode.get("summary") or "").strip()
        if summary:
            parts.append(summary)
        outcome = str(episode.get("outcome") or "").strip()
        if outcome:
            parts.append(f"结果：{outcome}")
        open_loops = cls._normalize_text_list(episode.get("open_loops"), limit=3)
        if open_loops:
            parts.append(f"未闭环：{'；'.join(open_loops)}")
        next_steps = cls._normalize_text_list(episode.get("next_steps"), limit=3)
        if next_steps:
            parts.append(f"下一步：{'；'.join(next_steps)}")
        why_relevant = str(episode.get("why_relevant") or "").strip()
        if why_relevant:
            parts.append(f"相关性：{why_relevant}")
        return "\n".join(part for part in parts if part).strip()

    @classmethod
    def _compose_episode_tags(cls, episode: Dict[str, Any]) -> List[str]:
        tags = cls._normalize_text_list(episode.get("tags"), limit=6)
        extras: List[str] = []
        if episode.get("open_loops"):
            extras.append("open_loop")
        if episode.get("next_steps"):
            extras.append("next_step")
        if episode.get("outcome"):
            extras.append("outcome")
        combined = tags + extras
        return cls._normalize_text_list(combined, limit=8)

    @classmethod
    def _normalize_memory_role(cls, value: Any, *, item_type: str, predicate: str, text: str) -> str:
        normalized = str(value or "").strip().lower()
        role = MEMORY_FACT_ROLE_ALIASES.get(normalized)
        if role in VALID_MEMORY_FACT_ROLES:
            return role
        # Compatibility fallback only; extraction itself is semantic and does
        # not start from these phrases.
        signal = " ".join(part for part in [item_type, predicate, text] if str(part or "").strip()).lower()
        if item_type == "plan":
            if any(token in signal for token in ("目标", "goal", "长期")):
                return "goal"
            return "plan"
        if any(token in signal for token in ("限制", "约束", "必须", "不能")):
            return "constraint"
        if any(token in signal for token in ("习惯", "经常", "通常")):
            return "routine"
        if any(token in signal for token in ("不喜欢", "讨厌", "厌恶")):
            return "aversion"
        if any(token in signal for token in ("喜欢", "偏好")):
            return "preference"
        if any(token in signal for token in ("朋友", "家人", "同事", "客户")):
            return "person_context"
        if any(token in signal for token in ("资料", "文件", "文档", "链接", "新闻", "网页", "网址", "报告", "论文", "来源", "url")):
            return "resource"
        if any(token in signal for token in ("今天", "最近", "当前", "状态")):
            return "temporary_state"
        return item_type or "fact"

    @staticmethod
    def _normalize_memory_domain(value: Any, *, memory_role: str, source_type: Any = "") -> str:
        raw = str(value or "").strip().lower()
        if raw in {"life", "work"} and memory_role in {
            "preference", "constraint", "routine", "aversion", "practice"
        }:
            return DOMAIN_PREFERENCE
        domain = normalize_domain(value)
        if domain:
            return domain
        if memory_role == "resource":
            return DOMAIN_RESOURCE
        if str(source_type or "").strip().lower() == "life_capture":
            if memory_role in {"preference", "constraint", "routine", "aversion"}:
                return DOMAIN_PREFERENCE
            return DOMAIN_EVENT
        return ""

    @staticmethod
    def _render_dialogues(records: List[Dict[str, Any]]) -> str:
        lines: List[str] = []
        for record in records:
            lines.append(
                f"[{record.get('timestamp')}] 用户：{record.get('user_input')} 助手：{record.get('assistant_response')}"
            )
        return "\n".join(lines)

    @staticmethod
    def _parse_json_object(text: str) -> Dict[str, Any]:
        import re

        if not text:
            return {}
        match = re.search(r"\{[\s\S]*\}", text)
        if not match:
            return {}
        try:
            data = json.loads(match.group(0))
        except Exception:
            return {}
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _parse_json_array(text: str) -> List[Dict[str, Any]]:
        import re

        if not text:
            return []
        object_match = re.search(r"\{[\s\S]*\}", text)
        if object_match:
            try:
                data = json.loads(object_match.group(0))
            except Exception:
                data = None
            if isinstance(data, dict):
                facts = data.get("facts")
                if isinstance(facts, list):
                    return [item for item in facts if isinstance(item, dict)]
                return [data]
        match = re.search(r"\[[\s\S]*\]", text)
        if not match:
            return []
        try:
            data = json.loads(match.group(0))
        except Exception:
            return []
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    def extract_relations_for_date(self, target_date: str) -> Dict[str, Any]:
        """Rebuild graph projections for facts observed on a date."""
        from server.app.core_tool.core.main_manager.memory_graph_projector import (
            memory_graph_projector,
        )

        fact_ids = []
        for row in self.db_manager.memory_facts.all():
            normalized = self.db_manager._normalize_semantic_fact_row(row)
            date_value = str(
                normalized.get("valid_at")
                or normalized.get("observed_at")
                or normalized.get("created_at")
                or ""
            )[:10]
            if date_value == str(target_date or "")[:10]:
                fact_ids.append(row.doc_id)
        memory_graph_projector.schedule(fact_ids)
        return {"facts": len(fact_ids), "scheduled": len(fact_ids), "errors": []}


daily_relation_extractor = DailyRelationExtractor()
