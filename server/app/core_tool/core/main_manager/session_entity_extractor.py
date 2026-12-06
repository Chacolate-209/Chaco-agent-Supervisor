"""
Unified working-memory manager.

The module name is kept only to avoid changing all import sites at once.
The data model is no longer entity-only; it now stores provisional memory items
that can later be consolidated into episodic and semantic memory.
"""

import atexit
import json
import logging
import os
import re
import threading
import time
import unicodedata
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

from server.app.core_tool.core.global_params import DATA_PATH
from server.app.core_tool.core.memory_domains import (
    DOMAIN_EVENT,
    DOMAIN_PREFERENCE,
    DOMAIN_RESOURCE,
    VALID_DOMAINS,
    default_subcategory,
    normalize_domain,
    normalize_subcategory,
)
from server.app.core_tool.core.main_manager.memory_identity import (
    normalize_self_reference,
    normalize_conversation_id,
)

logger = logging.getLogger(__name__)

WORKING_MEMORY_PROMPT = """
你是事实型会话记忆抽取器。请理解对话和会话短期记忆，把值得跨会话复用的信息拆成独立事实。

只输出 JSON 对象，不要输出 Markdown 或说明：
{"facts":[
  {
    "domain":"event|preference|resource",
    "subcategory":"event|plan|temporary_state|person_context|project_event|preference|constraint|routine|aversion|goal|practice|resource",
    "text":"一句完整、自足、可独立理解的事实",
    "evidence":"支持该事实的来源原文连续片段",
    "subject":"事实主语，通常是用户",
    "source":"user_dialogue|conversation_memory",
    "memory_id":"可选，仅 source=conversation_memory 时填写输入中的 M-编号",
    "conversation":"可选，仅多会话批次时填会话标识",
    "locator":"可选，仅 resource：路径、URL 或可定位标题",
    "entities":[
      {"name":"事实中的实体称呼","description":"用于区分该实体是谁或是什么的简短说明","aliases":["事实明确给出的别名"]}
    ]
  }
]}

规则：
1. 事实是唯一抽取单位。事件、偏好、约束、计划、关系、状态也都写成完整事实，不先分类成 type/kind。
2. domain 必填，只有三种：event 是发生过的事件；preference 是跨任务稳定的用户偏好、约束或工作方式；resource 是以后需要找回的文件、网页、论文或资料线索。subcategory 必填，必须与 domain 对应：event 用 event/plan/temporary_state/person_context/project_event；preference 用 preference/constraint/routine/aversion/goal/practice；resource 用 resource。
3. 每条只写一件事，但必须保留否定、条件、时间、对象和程度等关键语义；同一段有多个独立事实时全部列出，最多 12 条。
4. subject 是事实主要在说谁，通常是“用户”；entities 只写 name、description 和 aliases，不写 role、类别、属性、ID 或关系。entities 至少包含 subject。
5. “用户/我”统一写为实体名“用户”。事件中的命名人物、地点、组织、产品可以列出；时间、数量、情绪和颜色不单独建实体。
6. name 保留事实里的称呼，不自行扩写成所谓标准全称；description 应帮助区分同名实体，不要只写“用户提到的人/地点”。aliases 只有原文明确表达“又名、简称、也叫”时才填写，否则输出空数组。
7. source=user_dialogue 时，evidence 必须是抽取范围内用户原话的连续片段。助手对话只用于理解上下文，不能作为用户事实证据。
8. 输入可能含有 [AI 维护的会话短期记忆]。只有确实值得长期复用的内容才可抽取；此时 source 必须写 conversation_memory，memory_id 必须照抄对应 M-编号，evidence 必须来自该条短期记忆。它表示 AI 认为有意义的候选判断，不等于用户确认；涉及用户偏好时只能作为弱候选事实。
9. preference 只保留跨任务仍成立的明确偏好、约束、沟通/交付习惯和稳定工作方式。必须能从原话中找到“以后、每次、统一、默认、规范、标准、模板要求、长期偏好”等稳定性依据，或用户明确表达喜欢、讨厌、习惯。不要因为一句命令用了“必须、要求、需要”就推断它是长期规范。
10. resource 只记“以后要找回什么、在哪里、为何要找回”，不复制资料正文；resource 必须填写 locator。
11. 不保存寒暄、普通问答、界面点击、临时调试指令、聊天摘要、完整执行日志或一次任务里的执行参数。像“这次把第三页字号改成18号”“先把按钮换成蓝色”属于当前任务指令，即使模型能理解其局部目的也不进入长期事实。只有用户明确说明这是规范、模板要求或跨任务偏好时，才记录抽象后的规范本身；不得猜测修改原因或从一次成功结果反推规范。
12. 同一批 facts 内先去重；同一主体、同一关系、同一对象只保留一条更完整的表达。
13. 不要输出 kind、type、memory_role、role、category、attributes、predicate/value、status、confidence 或其他业务 ID；只使用上述契约里的字段（domain、subcategory、text、evidence、subject、source、memory_id、conversation、locator、entities）和 memory_id。
14. [上下文] 只用于理解指代和语气；事实只能来自 [抽取范围] 内的用户消息或明确列出的会话短期记忆。
15. 多会话批次中，每条 fact 必须填写 conversation，且只能使用输入中出现的会话标识；单会话批次可省略。
16. 输入会给出当前时间和每条消息时间。相对时间应尽量换算；消息时间不是来源原文，不能写进 evidence。

示例：
{"facts":[
  {"domain":"event","subcategory":"event","text":"用户去了市图书馆，借了两本历史书。","evidence":"去了市图书馆，借了两本历史书","subject":"用户","source":"user_dialogue","entities":[{"name":"用户","description":"当前系统使用者","aliases":[]},{"name":"市图书馆","description":"用户本次借阅历史书的市级图书馆","aliases":[]}]},
  {"domain":"preference","subcategory":"constraint","text":"用户要求以后的工作报告都用中文写，并在交付前给出验证命令。","evidence":"以后报告都用中文，交付前把验证命令给我","subject":"用户","source":"user_dialogue","entities":[{"name":"用户","description":"当前系统使用者","aliases":[]}]}
]}

反例与正例：
- 输入“这次为了放下内容，把第三页字号改成18号。” -> {"facts":[]}，局部理由不等于长期规范。
- 输入“学校模板规定课程论文正文统一用18号，以后都按这个规范。” -> 提取 domain=preference、subcategory=constraint：“用户要求课程论文正文遵循学校模板统一使用18号。”；不要记录“这次改了第三页”。

输入片段：
{text}
"""


COMPACT_MEMORY_KIND_MAP: Dict[str, Dict[str, str]] = {
    "entity": {"type": "entity", "role": "entity", "predicate": "实体"},
    "fact": {"type": "fact", "role": "fact", "predicate": "事实"},
    "constraint": {"type": "fact", "role": "constraint", "predicate": "约束"},
    "preference": {"type": "preference", "role": "preference", "predicate": "偏好"},
    "routine": {"type": "preference", "role": "routine", "predicate": "惯例"},
    "aversion": {"type": "preference", "role": "aversion", "predicate": "厌恶"},
    "goal": {"type": "plan", "role": "goal", "predicate": "目标"},
    "plan": {"type": "plan", "role": "plan", "predicate": "计划"},
    "followup": {"type": "open_loop", "role": "followup", "predicate": "待跟进"},
    "temporary_state": {"type": "fact", "role": "temporary_state", "predicate": "当前状态"},
    "person_context": {"type": "fact", "role": "person_context", "predicate": "人物背景"},
    "resource": {"type": "fact", "role": "resource", "predicate": "资料"},
    "topic": {"type": "topic", "role": "topic", "predicate": "主题"},
}


def expand_compact_memory_payload(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Expand the small legacy model contract into the internal shape.

    The current fact prompt no longer emits ``kind``; this remains for imports,
    older transcripts, and compatibility tests.
    """
    incoming = dict(raw or {})
    kind = str(incoming.get("kind") or "").strip().lower()
    if not kind:
        return incoming
    spec = COMPACT_MEMORY_KIND_MAP.get(kind)
    if not spec:
        return {"kind": kind, "type": ""}
    payload = {
        key: incoming[key]
        for key in ("kind", "content", "domain", "evidence", "subject", "locator", "entity", "evidence_origin")
        if key in incoming
    }
    content = str(payload.get("content") or "").strip()
    entity = payload.get("entity") if isinstance(payload.get("entity"), dict) else {}
    subject = str(payload.get("subject") or "").strip()
    if not subject:
        subject = str(entity.get("name") or "").strip() if kind == "entity" else "用户"
    locator = str(payload.get("locator") or "").strip()
    predicate = spec["predicate"]
    if kind in {"constraint", "preference", "routine", "aversion", "goal", "temporary_state", "person_context", "resource"}:
        predicate_basis = locator if kind == "resource" else content
        if predicate_basis:
            predicate = f"{predicate}：{predicate_basis[:60]}"
    payload.update({
        "type": spec["type"],
        "fact_type": "plan" if spec["type"] in {"plan", "open_loop"} else "fact",
        "memory_role": spec["role"],
        "predicate": predicate,
        "subject": subject,
        "text": content,
        "memory_domain": payload.get("domain"),
        "evidence_text": payload.get("evidence"),
        "evidence_level": incoming.get("evidence_level") or "stated",
        "status": "proposed",
    })
    if kind == "resource":
        payload["resource_locator"] = locator
        payload["value"] = locator or content
    elif kind == "entity":
        payload["value"] = str(entity.get("name") or content).strip()
    else:
        payload["value"] = content
    return payload


def normalize_extracted_fact_payload(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Convert the model's fact-only contract into the internal fact row."""
    incoming = dict(raw or {})
    text = str(incoming.get("text") or "").strip()
    domain = normalize_domain(incoming.get("domain"))
    if not text or domain not in VALID_DOMAINS:
        return {}
    mentions = []
    for raw_entity in incoming.get("entities") or []:
        if not isinstance(raw_entity, dict):
            continue
        name = normalize_self_reference(raw_entity.get("name"))
        description = str(raw_entity.get("description") or "").strip()[:180]
        if not name:
            continue
        aliases = []
        for raw_alias in raw_entity.get("aliases") or []:
            alias = normalize_self_reference(raw_alias)
            if alias and alias != name and alias not in aliases:
                aliases.append(alias)
        mentions.append({"name": name, "description": description, "aliases": aliases[:6]})
    mentions = list({item["name"]: item for item in mentions}.values())
    subject = normalize_self_reference(incoming.get("subject")) or "用户"
    if mentions and subject not in {item["name"] for item in mentions}:
        mentions.insert(0, {"name": subject, "description": "", "aliases": []})
    subcategory = normalize_subcategory(incoming.get("subcategory"), domain=domain) or default_subcategory(domain)
    return {
        "type": "fact",
        "fact_type": "fact",
        "subject": subject,
        "predicate": f"事实：{text[:60]}",
        "value": text,
        "text": text,
        "memory_role": subcategory,
        "memory_domain": domain,
        "subcategory": subcategory,
        "resource_locator": str(incoming.get("locator") or "").strip()[:500],
        "requires_explicit_resource_locator": domain == DOMAIN_RESOURCE,
        "entity_mentions": mentions,
        "entity_refs": [item["name"] for item in mentions],
        "evidence_text": str(incoming.get("evidence") or "").strip(),
        "evidence_level": "stated",
        "status": "proposed",
        "evidence_origin": incoming.get("evidence_origin"),
        "source_type": incoming.get("source_type"),
        "source_ref": incoming.get("source_ref"),
        "source_message_refs": list(incoming.get("source_message_refs") or []),
        "evidence_snapshot": list(incoming.get("evidence_snapshot") or []),
        "memory_id": incoming.get("memory_id"),
    }

VALID_ITEM_TYPES = {"entity", "fact", "preference", "plan", "open_loop", "topic"}
MEMORY_ROLE_ALIASES = {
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
    "topic": "topic",
    "主题": "topic",
}
LOW_VALUE_MEMORY_TEXTS = {
    "好",
    "好的",
    "可以",
    "可以了",
    "收到",
    "明白",
    "谢谢",
    "继续",
    "下一步",
    "帮我",
    "看一下",
    "处理一下",
}
LOW_VALUE_MEMORY_PATTERNS = (
    "用户请求帮助",
    "用户需要帮助",
    "用户请求处理",
    "用户要求处理",
    "帮我处理",
    "帮忙处理",
    "看看这个",
    "看一下这个",
)
VALID_MEMORY_DOMAINS = {"", *VALID_DOMAINS}


_STICKER_TOKEN_RE = re.compile(r"\[:.*?:\]")
_WHITESPACE_RE = re.compile(r"\s+")
_RESOURCE_LOCATOR_RE = re.compile(
    r"(?:[A-Za-z]:[\\/][^\s，。；;]+|https?://[^\s，。；;]+|(?:\.\.?[\\/]|/)[^\s，。；;]+)"
)
_EXPLICIT_LOCATION_RE = re.compile(
    r"(?:去(?:了|到)?|到(?:了)?|在)"
    r"([\u4e00-\u9fffA-Za-z0-9·]{1,24}(?:图书馆|医院|学校|公司|公园|机场|车站|博物馆))"
)
_EXPLICIT_NORM_SOURCE_RE = re.compile(
    r"([\u4e00-\u9fffA-Za-z0-9·]{2,24}(?:模板|规范|标准))\s*(?:规定|要求)"
)
_ONE_OFF_SCOPE_RE = re.compile(
    r"(?:这一次|这次|本次|当前|这版|这一版|这份|这页|这一页|先|临时|"
    r"第\s*[一二三四五六七八九十百零〇两\d]+\s*(?:页|段|章|行|列))"
)
_TASK_OPERATION_RE = re.compile(
    r"(?:改成|改为|修改|调整|删掉|删除|添加|加上|换成|替换|设置|设为|移动|"
    r"重命名|字号|字体|颜色|按钮|排版)"
)
_TASK_ARTIFACT_RE = re.compile(
    r"(?:ppt|幻灯片|文档|文件|页面|网页|表格|图表|代码|按钮|字号|字体|排版|第\s*"
    r"[一二三四五六七八九十百零〇两\d]+\s*(?:页|段|章|行|列))",
    re.IGNORECASE,
)
_IMPERATIVE_RE = re.compile(r"^(?:请|把|将|先|帮我|麻烦|需要你|你先|用户要求)")
_DURABLE_NORM_RE = re.compile(
    r"(?:以后|今后|每次|始终|一律|默认|统一|固定|长期|所有|任何|凡是|通用规则|"
    r"长期规则|规范|标准|模板要求|格式要求|课程要求|学校要求|团队约定|喜欢|偏好|"
    r"习惯|讨厌|经常|通常)"
)
_ALIAS_ONLY_FACT_RE = re.compile(r"(?:称为|也称为|又名|也叫|简称为?|是.+(?:别名|简称))")
ASSISTANT_CONTEXT_LIMIT = 120
DEFAULT_PER_CONVERSATION_MESSAGES = 5
DEFAULT_PER_CONVERSATION_CHARS = 300
DEFAULT_GLOBAL_MESSAGES = 10
DEFAULT_GLOBAL_CHARS = 600
DEFAULT_BATCH_TARGET_MESSAGES = 5
DEFAULT_CONTEXT_TURNS = 2
POOL_HISTORY_LIMIT = 80


class WorkingMemoryManager:
    def __init__(
        self,
        message_threshold: int = DEFAULT_PER_CONVERSATION_MESSAGES,
        char_threshold: int = DEFAULT_PER_CONVERSATION_CHARS,
        *,
        global_message_threshold: int = DEFAULT_GLOBAL_MESSAGES,
        global_char_threshold: int = DEFAULT_GLOBAL_CHARS,
        batch_target_messages: int = DEFAULT_BATCH_TARGET_MESSAGES,
        context_turns: int = DEFAULT_CONTEXT_TURNS,
        storage_dir: Optional[str] = None,
    ) -> None:
        self.message_threshold = max(1, int(message_threshold))
        self.char_threshold = max(1, int(char_threshold))
        self.global_message_threshold = max(1, int(global_message_threshold))
        self.global_char_threshold = max(1, int(global_char_threshold))
        self.batch_target_messages = max(1, int(batch_target_messages))
        self.context_turns = max(0, int(context_turns))

        self._lock = threading.RLock()
        self._storage_lock = threading.RLock()
        self._conversations: Dict[str, Dict[str, Any]] = {}
        self._flush_timers: Dict[str, threading.Timer] = {}
        self._worker_lock = threading.Lock()
        self._worker_running = False
        self._draining_global = False

        memory_dir = str(storage_dir or os.path.join(DATA_PATH, "memory"))
        self._items_file = os.path.join(memory_dir, "working_memory.json")
        self._pool_file = os.path.join(memory_dir, "extraction_pool.json")
        # Keep the old attribute name to avoid import-site assumptions.
        self._entities_file = self._items_file
        self._load_extraction_pool()

    def _load_extraction_pool(self) -> None:
        # Tests/imports instantiate alternate managers; only the process-global
        # manager owns the on-disk extraction pool.
        if globals().get("session_entity_extractor") is not self:
            return
        try:
            if not os.path.isfile(self._pool_file):
                return
            with open(self._pool_file, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
            conversations = payload.get("conversations") if isinstance(payload, dict) else None
            if not isinstance(conversations, dict):
                return
            with self._lock:
                for raw_id, raw_conversation in conversations.items():
                    if not isinstance(raw_conversation, dict):
                        continue
                    conversation_id = self._normalize_conversation_id(raw_id)
                    messages = [
                        dict(item) for item in (raw_conversation.get("messages") or [])
                        if isinstance(item, dict) and str(item.get("text") or "").strip()
                    ]
                    pending_ids = [
                        str(item) for item in (raw_conversation.get("pending_user_ids") or [])
                        if str(item).strip()
                    ]
                    known_ids = {str(item.get("id") or "") for item in messages}
                    self._conversations[conversation_id] = {
                        "messages": messages,
                        "pending_user_ids": [item for item in pending_ids if item in known_ids],
                        "items": [],
                        "extracting": False,
                    }
            with self._lock:
                should_resume = self._should_trigger_locked()
            if should_resume:
                self._start_extraction_worker()
        except Exception:
            logger.exception("Failed to load extraction pool")

    def _persist_extraction_pool(self) -> None:
        if globals().get("session_entity_extractor") is not self:
            return
        with self._lock:
            payload = {"conversations": {}}
            for conversation_id, conversation in self._conversations.items():
                payload["conversations"][conversation_id] = {
                    "messages": [
                        dict(item) for item in conversation.get("messages") or []
                    ],
                    "pending_user_ids": list(conversation.get("pending_user_ids") or []),
                }
        try:
            os.makedirs(os.path.dirname(self._pool_file), exist_ok=True)
            temp_file = self._pool_file + ".tmp"
            with open(temp_file, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_file, self._pool_file)
        except Exception:
            logger.exception("Failed to persist extraction pool")

    @staticmethod
    def _normalize_conversation_id(conversation_id: object) -> str:
        return normalize_conversation_id(conversation_id)

    def _item_conversation_id(self, item: Dict[str, Any]) -> str:
        return self._normalize_conversation_id(
            item.get("conversation_id") or item.get("session_id")
        )

    def _normalize_item_scope(self, item: Dict[str, Any]) -> Dict[str, Any]:
        normalized = dict(item)
        normalized["conversation_id"] = self._item_conversation_id(item)
        normalized["evidence_origin"] = self._normalize_evidence_origin(
            item.get("evidence_origin"),
            source_type=item.get("source_type"),
        )
        normalized.pop("session_id", None)
        return normalized

    def add_message(self, conversation_id: str, user_text: str) -> None:
        self.add_user_message(conversation_id, user_text)

    def add_user_message(self, conversation_id: str, user_text: str) -> None:
        self._append_message(conversation_id, role="user", text=user_text)
        # Explicit affirm/deny can correct long-term facts without waiting for day-end
        content = str(user_text or "").strip()
        if content and self._looks_like_fact_feedback(content):
            try:
                from server.app.core_tool.core.main_manager.fact_user_feedback import (
                    apply_user_fact_feedback,
                )

                apply_user_fact_feedback(content)
            except Exception:
                logger.debug("inline user fact feedback failed", exc_info=True)

    @staticmethod
    def _looks_like_fact_feedback(text: str) -> bool:
        from server.app.core_tool.core.main_manager.fact_user_feedback import (
            classify_user_feedback,
        )

        return classify_user_feedback(text) != "none"

    def add_assistant_message(self, conversation_id: str, assistant_text: str) -> None:
        self._append_message(conversation_id, role="assistant", text=assistant_text)

    def _append_message(self, conversation_id: str, *, role: str, text: str) -> None:
        normalized_conversation = self._normalize_conversation_id(conversation_id)
        content = str(text or "").strip()
        if not content:
            return

        with self._lock:
            conversation = self._conversations.setdefault(
                normalized_conversation,
                {
                    "messages": [],
                    "pending_user_ids": [],
                    "items": [],
                    "extracting": False,
                },
            )
            message_id = str(uuid.uuid4())
            conversation["messages"].append(
                {
                    "id": message_id,
                    "role": role,
                    "text": content,
                    "timestamp": datetime.now().isoformat(),
                }
            )
            if role == "user":
                conversation["pending_user_ids"].append(message_id)
            self._trim_pool_locked(conversation)
            should_extract = self._should_trigger_locked()
            self._persist_extraction_pool()

        if should_extract:
            self._start_extraction_worker()

    def persist_extraction_pool(self) -> None:
        """Persist pending user messages without calling the extraction model."""
        self._persist_extraction_pool()

    def resolve_source_messages(self, refs: Iterable[Dict[str, Any]]) -> List[Dict[str, str]]:
        """Resolve bounded extraction-pool message references for re-projection."""
        resolved: List[Dict[str, str]] = []
        with self._lock:
            for raw in refs or []:
                if not isinstance(raw, dict):
                    continue
                conversation_id = self._normalize_conversation_id(
                    raw.get("conversation_id")
                )
                message_id = str(raw.get("message_id") or "").strip()
                if not message_id:
                    continue
                conversation = self._conversations.get(conversation_id) or {}
                message = next(
                    (
                        item for item in (conversation.get("messages") or [])
                        if str(item.get("id") or "") == message_id
                    ),
                    None,
                )
                if not message:
                    continue
                resolved.append({
                    "message_id": message_id,
                    "role": str(message.get("role") or raw.get("role") or "user"),
                    "text": str(message.get("text") or "").strip()[:1200],
                })
                if len(resolved) >= 8:
                    break
        return resolved

    def _trim_pool_locked(self, conversation: Dict[str, Any]) -> None:
        messages = list(conversation.get("messages") or [])
        if len(messages) <= POOL_HISTORY_LIMIT:
            return
        pending_ids = set(conversation.get("pending_user_ids") or [])
        keep = messages[-POOL_HISTORY_LIMIT:]
        # Never trim a message that is still pending extraction.
        if pending_ids:
            keep_ids = {str(item.get("id") or "") for item in keep}
            missing = [
                item for item in messages
                if str(item.get("id") or "") in pending_ids
                and str(item.get("id") or "") not in keep_ids
            ]
            keep = missing + keep
        conversation["messages"] = keep

    def _pending_messages_locked(self, conversation: Dict[str, Any]) -> List[Dict[str, Any]]:
        by_id = {
            str(item.get("id") or ""): item
            for item in conversation.get("messages") or []
            if str(item.get("id") or "")
        }
        return [
            by_id[message_id]
            for message_id in conversation.get("pending_user_ids") or []
            if message_id in by_id
        ]

    def _conversation_eligible_locked(
        self,
        conversation_id: str,
        conversation: Dict[str, Any],
    ) -> bool:
        pending = self._pending_messages_locked(conversation)
        if len(pending) < self.message_threshold:
            return False
        return sum(len(str(item.get("text") or "")) for item in pending) >= self.char_threshold

    def _global_pending_locked(self) -> Tuple[int, int]:
        count = 0
        chars = 0
        for conversation in self._conversations.values():
            for item in self._pending_messages_locked(conversation):
                count += 1
                chars += len(str(item.get("text") or ""))
        return count, chars

    def _should_trigger_locked(self) -> bool:
        if any(
            self._conversation_eligible_locked(conversation_id, conversation)
            for conversation_id, conversation in self._conversations.items()
        ):
            return True
        count, chars = self._global_pending_locked()
        return count >= self.global_message_threshold and chars >= self.global_char_threshold

    def _start_extraction_worker(self) -> None:
        with self._worker_lock:
            if self._worker_running:
                return
            self._worker_running = True
        threading.Thread(
            target=self._run_extraction_worker,
            name="working-memory-extractor",
            daemon=True,
        ).start()

    def _make_unit_locked(
        self,
        conversation_id: str,
        message_ids: List[str],
    ) -> Optional[Dict[str, Any]]:
        conversation = self._conversations.get(conversation_id)
        if not conversation:
            return None
        by_id = {
            str(item.get("id") or ""): item
            for item in conversation.get("messages") or []
        }
        selected = [by_id[item] for item in message_ids if item in by_id]
        if not selected:
            return None
        first_index = next(
            (
                index for index, item in enumerate(conversation.get("messages") or [])
                if str(item.get("id") or "") == str(selected[0].get("id") or "")
            ),
            0,
        )
        context = list(conversation.get("messages") or [])[:first_index]
        context = context[-(self.context_turns * 2):] if self.context_turns else []
        try:
            from server.app.core_tool.core.main_manager.conversation_memory import (
                conversation_memory_store,
            )

            memory_entries = conversation_memory_store.pending_for_extraction(conversation_id)
        except Exception:
            memory_entries = []
        return {
            "conversation_id": conversation_id,
            "messages": selected,
            "context": context,
            "conversation_memory": memory_entries,
        }

    def _select_batch_locked(self) -> Optional[List[Dict[str, Any]]]:
        eligible = [
            (str(self._pending_messages_locked(conv)[0].get("timestamp") or ""), conv_id, conv)
            for conv_id, conv in self._conversations.items()
            if not conv.get("extracting")
            and self._conversation_eligible_locked(conv_id, conv)
        ]
        if eligible:
            eligible.sort(key=lambda item: (item[0], item[1]))
            _, conversation_id, conversation = eligible[0]
            pending = self._pending_messages_locked(conversation)
            selected = pending[: self.batch_target_messages]
            unit = self._make_unit_locked(
                conversation_id,
                [str(item.get("id") or "") for item in selected],
            )
            return [unit] if unit else None

        count, chars = self._global_pending_locked()
        if not self._draining_global:
            if count < self.global_message_threshold or chars < self.global_char_threshold:
                return None
            self._draining_global = True
        elif count < self.batch_target_messages:
            self._draining_global = False
            return None

        ordered = []
        for conversation_id, conversation in self._conversations.items():
            if conversation.get("extracting"):
                continue
            pending = self._pending_messages_locked(conversation)
            if not pending:
                continue
            ordered.append((str(pending[0].get("timestamp") or ""), conversation_id, conversation, pending))
        ordered.sort(key=lambda item: (item[0], item[1]))

        units: List[Dict[str, Any]] = []
        total = 0
        for _, conversation_id, conversation, pending in ordered:
            remaining = self.batch_target_messages - total
            if remaining <= 0:
                break
            take = pending[: max(1, remaining)]
            unit = self._make_unit_locked(
                conversation_id,
                [str(item.get("id") or "") for item in take],
            )
            if not unit:
                continue
            units.append(unit)
            total += len(unit["messages"])
            if total >= self.batch_target_messages:
                break
        return units if total >= self.batch_target_messages else None

    def _run_extraction_worker(self) -> None:
        failed = False
        try:
            while True:
                with self._lock:
                    units = self._select_batch_locked()
                    if not units:
                        self._draining_global = False
                        break
                    for unit in units:
                        conversation = self._conversations.get(unit["conversation_id"])
                        if conversation is not None:
                            conversation["extracting"] = True
                    self._persist_extraction_pool()
                try:
                    extracted = self._extract_units(units)
                    self._commit_extracted_facts(extracted)
                    try:
                        from server.app.core_tool.core.main_manager.conversation_memory import (
                            conversation_memory_store,
                        )

                        for unit in units:
                            conversation_memory_store.mark_extracted(
                                unit.get("conversation_id"),
                                list(unit.get("conversation_memory") or []),
                            )
                    except Exception:
                        logger.debug("conversation memory extraction watermark failed", exc_info=True)
                except Exception:
                    failed = True
                    logger.exception("Batch working-memory extraction failed")
                    with self._lock:
                        self._draining_global = False
                        for unit in units:
                            conversation = self._conversations.get(unit["conversation_id"])
                            if conversation is not None:
                                conversation["extracting"] = False
                        self._persist_extraction_pool()
                    break
                with self._lock:
                    for unit in units:
                        conversation = self._conversations.get(unit["conversation_id"])
                        if conversation is None:
                            continue
                        selected_ids = {
                            str(item.get("id") or "") for item in unit.get("messages") or []
                        }
                        conversation["pending_user_ids"] = [
                            item for item in conversation.get("pending_user_ids") or []
                            if item not in selected_ids
                        ]
                        conversation["extracting"] = False
                        if extracted:
                            conversation["items"] = self._merge_items(
                                conversation.get("items") or [],
                                [
                                    item for item in extracted
                                    if self._item_conversation_id(item) == unit["conversation_id"]
                                ],
                            )
                    self._trim_pool_locked_all()
                    self._persist_extraction_pool()
                if extracted:
                    self._persist_items(extracted)
        finally:
            with self._worker_lock:
                self._worker_running = False
            if failed:
                return
            with self._lock:
                should_retry = self._should_trigger_locked()
            if should_retry:
                self._start_extraction_worker()

    def _trim_pool_locked_all(self) -> None:
        for conversation in self._conversations.values():
            self._trim_pool_locked(conversation)

    def flush_conversation(self, conversation_id: str) -> List[Dict[str, Any]]:
        """Synchronous/manual flush; production extraction is threshold-driven."""
        normalized_conversation = self._normalize_conversation_id(conversation_id)
        with self._lock:
            timer = self._flush_timers.pop(normalized_conversation, None)
        if timer is not None and timer is not threading.current_thread():
            timer.cancel()

        with self._lock:
            conversation = self._conversations.get(normalized_conversation)
            if not conversation:
                return []
            pending = self._pending_messages_locked(conversation)
            pending_ids = [
                str(item.get("id") or "")
                for item in pending
                if str(item.get("id") or "")
            ]
            if not pending_ids:
                return list(conversation.get("items") or [])
            conversation["extracting"] = True
            self._persist_extraction_pool()

        try:
            try:
                from server.app.core_tool.core.main_manager.conversation_memory import (
                    conversation_memory_store,
                )

                memory_snapshot = conversation_memory_store.pending_for_extraction(
                    normalized_conversation
                )
            except Exception:
                memory_snapshot = []
            if memory_snapshot:
                extracted = self._extract_items(
                    pending,
                    normalized_conversation,
                    conversation_memory=memory_snapshot,
                )
            else:
                # Preserve the long-standing two-argument hook for extensions
                # and tests when there is no short-term memory to contribute.
                extracted = self._extract_items(pending, normalized_conversation)
            self._commit_extracted_facts(extracted)
            try:
                conversation_memory_store.mark_extracted(
                    normalized_conversation,
                    memory_snapshot,
                )
            except Exception:
                logger.debug("conversation memory extraction watermark failed", exc_info=True)
        except Exception:
            logger.exception("Working-memory flush failed: %s", normalized_conversation)
            with self._lock:
                conversation = self._conversations.get(normalized_conversation)
                if conversation is not None:
                    conversation["extracting"] = False
                self._persist_extraction_pool()
            return []

        with self._lock:
            conversation = self._conversations.get(normalized_conversation)
            if conversation is None:
                return extracted
            conversation["pending_user_ids"] = [
                item for item in conversation.get("pending_user_ids") or []
                if item not in set(pending_ids)
            ]
            conversation["items"] = self._merge_items(
                conversation.get("items") or [],
                extracted,
            )
            conversation["extracting"] = False
            finalized_items = list(conversation.get("items") or [])
            self._trim_pool_locked(conversation)
            self._persist_extraction_pool()
        if extracted:
            self._persist_items(extracted)
        return finalized_items

    def schedule_conversation_flush(
        self,
        conversation_id: str,
        *,
        delay_seconds: float = 0.35,
    ) -> None:
        """Legacy/manual debounce entrypoint.

        Production chat paths no longer call this after every turn; extraction
        is triggered by the user-message pool.  Kept for explicit/manual flush
        and existing integrations.
        """
        normalized_conversation = self._normalize_conversation_id(conversation_id)
        delay = max(0.05, float(delay_seconds or 0.35))

        def _run() -> None:
            with self._lock:
                current = self._flush_timers.get(normalized_conversation)
                if current is timer:
                    self._flush_timers.pop(normalized_conversation, None)
            try:
                self.flush_conversation(normalized_conversation)
            except Exception:
                logger.exception(
                    "Scheduled working-memory flush failed: conversation_id=%s",
                    normalized_conversation,
                )

        timer = threading.Timer(delay, _run)
        timer.daemon = True
        with self._lock:
            previous = self._flush_timers.get(normalized_conversation)
            if previous is not None:
                previous.cancel()
            self._flush_timers[normalized_conversation] = timer
        timer.start()

    def flush_all_conversations(self) -> None:
        with self._lock:
            timers = list(self._flush_timers.values())
            self._flush_timers.clear()
        for timer in timers:
            timer.cancel()
        deadline = time.time() + 12.0
        while True:
            with self._lock:
                conversation_ids = [
                    conversation_id
                    for conversation_id, conversation in self._conversations.items()
                    if conversation.get("pending_user_ids")
                ]
            if not conversation_ids or time.time() >= deadline:
                return
            for conversation_id in conversation_ids:
                self.flush_conversation(conversation_id)

    def list_conversation_items(
        self,
        conversation_id: str,
        *,
        item_types: Optional[Iterable[str]] = None,
        statuses: Optional[Iterable[str]] = None,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        normalized_conversation = str(conversation_id or "default").strip() or "default"
        normalized_conversation = self._normalize_conversation_id(normalized_conversation)
        allowed_types = {str(item).strip() for item in (item_types or []) if str(item).strip()}
        allowed_status = {str(item).strip() for item in (statuses or []) if str(item).strip()}

        persisted = [
            item
            for item in self._load_items()
            if self._item_conversation_id(item) == normalized_conversation
        ]
        with self._lock:
            live_items = list(self._conversations.get(normalized_conversation, {}).get("items") or [])

        combined = self._merge_items(persisted, live_items)
        filtered: List[Dict[str, Any]] = []
        for item in combined:
            if allowed_types and item.get("type") not in allowed_types:
                continue
            if allowed_status and item.get("status") not in allowed_status:
                continue
            filtered.append(self._normalize_item_scope(item))

        filtered.sort(key=lambda item: item.get("updated_at", ""), reverse=True)
        if limit is not None:
            return filtered[: max(1, int(limit))]
        return filtered

    def list_items_for_date(
        self,
        date_str: str,
        *,
        conversation_id: Optional[str] = None,
        statuses: Optional[Iterable[str]] = None,
    ) -> List[Dict[str, Any]]:
        allowed_status = {str(item).strip() for item in (statuses or []) if str(item).strip()}
        normalized_conversation = str(conversation_id or "").strip()
        normalized_conversation = (
            self._normalize_conversation_id(normalized_conversation)
            if normalized_conversation
            else ""
        )

        result: List[Dict[str, Any]] = []
        for item in self._load_items():
            if item.get("date") != date_str:
                continue
            if normalized_conversation and self._item_conversation_id(item) != normalized_conversation:
                continue
            if allowed_status and item.get("status") not in allowed_status:
                continue
            result.append(self._normalize_item_scope(item))
        result.sort(key=lambda item: item.get("updated_at", ""))
        return result

    def inject_external_items(
        self,
        raw_items: Iterable[Dict[str, Any]],
        *,
        conversation_id: str,
        date_str: str,
        default_source_type: str = "life_capture",
    ) -> List[Dict[str, Any]]:
        """Inject pre-structured provisional items (e.g. life day-structure) into working memory.

        These join the same day bucket as chat extractions and can be promoted by
        DailyRelationExtractor (graph entities / semantic facts).
        """
        date_key = str(date_str or "").strip()[:10]
        if not date_key:
            return []
        conv = self._normalize_conversation_id(conversation_id)
        now = datetime.now().isoformat()
        normalized: List[Dict[str, Any]] = []
        for raw in raw_items or []:
            if not isinstance(raw, dict):
                continue
            item = self._normalize_item(
                raw,
                conversation_id=conv,
                date_str=date_key,
                updated_at=now,
            )
            if not item:
                continue
            # Preserve external provenance (life_event:…); default type for life bridge
            src_type = str(raw.get("source_type") or default_source_type or "").strip()
            if src_type:
                item["source_type"] = src_type
            item["memory_domain"] = self._normalize_memory_domain(
                raw.get("memory_domain") or item.get("memory_domain"),
                item_type=str(item.get("type") or ""),
                memory_role=str(item.get("memory_role") or ""),
                source_type=src_type,
            )
            item["evidence_origin"] = self._normalize_evidence_origin(
                raw.get("evidence_origin") or "manual",
                source_type=src_type,
            )
            src_ref = str(raw.get("source_ref") or "").strip()
            if src_ref:
                item["source_ref"] = src_ref[:240]
            item["status"] = "provisional"
            if raw.get("item_id"):
                item["item_id"] = str(raw.get("item_id"))
            normalized.append(item)
        if normalized:
            self._persist_items(normalized)
        return normalized

    def mark_items_finalized(self, item_ids: Iterable[str], *, status: str = "finalized") -> None:
        target_ids = {str(item).strip() for item in item_ids if str(item).strip()}
        if not target_ids:
            return

        with self._storage_lock:
            items = self._load_items()
            changed = False
            now = datetime.now().isoformat()
            for item in items:
                if item.get("item_id") in target_ids:
                    item["status"] = status
                    item["updated_at"] = now
                    changed = True

            if changed:
                self._write_items(items)

    def get_conversation_entities(self, conversation_id: str) -> List[Dict[str, Any]]:
        fact_items = self.list_conversation_items(
            conversation_id,
            item_types=["fact", "preference", "plan", "open_loop"],
            statuses=["provisional", "finalized"],
        )
        result: List[Dict[str, Any]] = []
        seen = set()
        for item in fact_items:
            for entity in item.get("entity_mentions") or []:
                if not isinstance(entity, dict):
                    continue
                name = str(entity.get("name") or "").strip()
                key = self._normalize_item_key_part(name)
                if not name or not key or key in seen:
                    continue
                seen.add(key)
                result.append({
                    "name": name,
                    "description": str(entity.get("description") or "").strip(),
                    "extracted_at": item.get("updated_at"),
                })
        return result

    def _trigger_extraction(self, conversation_id: str) -> None:
        """Backward-compatible trigger entrypoint."""
        self._start_extraction_worker()

    @classmethod
    def _complete_extracted_fact_payload(
        cls,
        raw: Dict[str, Any],
        *,
        source_context: str = "",
    ) -> Dict[str, Any]:
        """Fill only fields that are explicit and mechanically recoverable.

        This is intentionally not a second semantic extraction pass. It repairs
        locators and explicit aliases that the model kept in prose but omitted
        from the small JSON schema.
        """
        payload = dict(raw or {})
        domain = normalize_domain(payload.get("domain"))
        evidence = str(payload.get("evidence") or payload.get("evidence_text") or "").strip()
        text = str(payload.get("text") or "").strip()
        source_text = str(source_context or "").strip() or evidence or text
        entities = [
            dict(item) for item in (payload.get("entities") or [])
            if isinstance(item, dict) and str(item.get("name") or "").strip()
        ]

        def add_entity(name: str, description: str = "", aliases: Optional[List[str]] = None) -> None:
            clean_name = normalize_self_reference(name)
            if not clean_name:
                return
            clean_aliases = [
                normalize_self_reference(alias) for alias in (aliases or [])
                if normalize_self_reference(alias) and normalize_self_reference(alias) != clean_name
            ]
            for entity in entities:
                if normalize_self_reference(entity.get("name")) != clean_name:
                    continue
                merged_aliases = list(entity.get("aliases") or [])
                for alias in clean_aliases:
                    if alias not in merged_aliases:
                        merged_aliases.append(alias)
                entity["aliases"] = merged_aliases[:6]
                if description and not str(entity.get("description") or "").strip():
                    entity["description"] = description[:180]
                return
            entities.append({
                "name": clean_name,
                "description": description[:180],
                "aliases": clean_aliases[:6],
            })

        if domain == DOMAIN_RESOURCE:
            locator = str(payload.get("locator") or payload.get("resource_locator") or "").strip()
            locator_match = _RESOURCE_LOCATOR_RE.search(source_text or text)
            if not locator and locator_match:
                locator = locator_match.group(0).rstrip(".,，。")
                payload["locator"] = locator
            if locator:
                prefix = (source_text or text).split(locator, 1)[0].strip(" ，,：:；;。")
                name_match = re.search(
                    r"([\u4e00-\u9fffA-Za-z0-9_.·-]{2,48})(?:在|位于|的?路径(?:是|为)?|地址(?:是|为)?)\s*$",
                    prefix,
                )
                if name_match:
                    resource_name = re.sub(r"^(?:请)?记住", "", name_match.group(1)).strip()
                    if resource_name:
                        payload["subject"] = resource_name
                        add_entity(resource_name, "可通过所记录位置找回的资源")

        alias_match = re.search(
            r"([^，,。；;]{2,32})[，,]\s*(?:也就是|又名|也叫|简称为?|简称)[：:\s]*"
            r"([^\s，,。；;]{1,20})",
            source_text,
        )
        if alias_match:
            entity_name = alias_match.group(1).strip()
            for marker in ("使用", "经常在", "通常在", "在", "叫做", "叫", "是"):
                if marker in entity_name:
                    entity_name = entity_name.rsplit(marker, 1)[-1].strip()
            alias = alias_match.group(2).strip("（）()\"'“”‘’")
            if entity_name and alias and not alias.startswith(("我的", "用户的")):
                add_entity(entity_name, "事实中明确给出别名的实体", [alias])

        for location_match in _EXPLICIT_LOCATION_RE.finditer(source_text):
            add_entity(location_match.group(1), "事实原文明确提到的地点")

        for norm_match in _EXPLICIT_NORM_SOURCE_RE.finditer(source_text):
            add_entity(norm_match.group(1), "事实原文明确提到的规范来源")

        payload["entities"] = entities
        return payload

    @staticmethod
    def _is_transient_task_instruction(raw: Dict[str, Any]) -> bool:
        """Reject task execution detail unless the evidence states a reusable norm."""
        domain = normalize_domain(raw.get("domain"))
        if domain == DOMAIN_RESOURCE:
            return False
        evidence = str(raw.get("evidence") or raw.get("evidence_text") or "").strip()
        text = str(raw.get("text") or "").strip()
        combined = f"{evidence} {text}".strip()
        evidence_basis = evidence or text
        # Durability is an evidence claim. A model paraphrase is not allowed to
        # turn “this time” into “from now on” and thereby bypass this guard.
        if not combined or _DURABLE_NORM_RE.search(evidence_basis):
            return False
        if not _TASK_OPERATION_RE.search(combined):
            return False
        evidence_compact = _WHITESPACE_RE.sub("", evidence)
        is_scoped_command = bool(
            _ONE_OFF_SCOPE_RE.search(combined)
            or _TASK_ARTIFACT_RE.search(combined)
            or _IMPERATIVE_RE.search(evidence_compact)
        )
        return is_scoped_command

    @staticmethod
    def _is_alias_only_fact(raw: Dict[str, Any]) -> bool:
        text = str(raw.get("text") or "").strip()
        return bool(text and _ALIAS_ONLY_FACT_RE.search(text))

    def _extract_units(self, units: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not units:
            return []

        from server.app.core_tool.core.chat_llm import Chat_llm

        now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
        rendered_parts: List[str] = [f"[当前时间] {now_iso}"]
        user_evidence_by_conversation: Dict[str, List[str]] = {}
        source_messages_by_conversation: Dict[str, List[Dict[str, str]]] = {}
        memory_evidence_by_conversation: Dict[str, Dict[str, Dict[str, str]]] = {}
        observed_at_by_conversation: Dict[str, str] = {}
        unit_ids: List[str] = []
        for unit in units:
            conversation_id = self._normalize_conversation_id(unit.get("conversation_id"))
            if not conversation_id:
                continue
            unit_ids.append(conversation_id)
            unit_evidence = user_evidence_by_conversation.setdefault(conversation_id, [])
            source_messages = source_messages_by_conversation.setdefault(conversation_id, [])
            context = list(unit.get("context") or [])
            if context:
                rendered_parts.append("[上下文，仅供理解，不参与抽取]")
                rendered_parts.append(f"[会话 {conversation_id}]")
                for item in context:
                    role = str(item.get("role") or "user").strip().lower() or "user"
                    text = str(item.get("text") or "").strip()
                    if not text:
                        continue
                    if role == "assistant":
                        text = self._compress_assistant_context(text)
                        if text:
                            rendered_parts.append(f"assistant_summary: {text}")
                    else:
                        rendered_parts.append(f"user: {text}")
            rendered_parts.append("[抽取范围]")
            rendered_parts.append(f"[会话 {conversation_id}]")
            for item in unit.get("messages") or []:
                role = str(item.get("role") or "user").strip().lower() or "user"
                text = str(item.get("text") or "").strip()
                if not text:
                    continue
                if role == "assistant":
                    # Assistant output is context only; it must not become a
                    # fact and is not counted toward any threshold.
                    continue
                observed_at = str(item.get("timestamp") or "").strip()
                if observed_at and conversation_id not in observed_at_by_conversation:
                    observed_at_by_conversation[conversation_id] = observed_at
                rendered_parts.append(
                    f"user [{observed_at or '时间未知'}]: {text}"
                )
                unit_evidence.append(text)
                source_messages.append({
                    "message_id": str(item.get("id") or "").strip(),
                    "conversation_id": conversation_id,
                    "role": "user",
                    "text": text,
                })
            memory_entries: Dict[str, Dict[str, str]] = {}
            for item in unit.get("conversation_memory") or []:
                if not isinstance(item, dict):
                    continue
                memory_id = str(item.get("memory_id") or "").strip()
                text = str(item.get("text") or "").strip()
                if memory_id and text:
                    memory_entries[memory_id] = {
                        "memory_id": memory_id,
                        "text": text,
                        "content_hash": str(item.get("content_hash") or ""),
                    }
            if memory_entries:
                memory_evidence_by_conversation[conversation_id] = memory_entries
                rendered_parts.append("[AI 维护的会话短期记忆，仅作候选来源，不代表用户确认]")
                rendered_parts.append(f"[会话 {conversation_id}]")
                for item in memory_entries.values():
                    rendered_parts.append(f"memory [{item['memory_id']}]: {item['text']}")

        rendered = "\n".join(rendered_parts)
        prompt = WORKING_MEMORY_PROMPT.replace("{text}", rendered)
        try:
            response = Chat_llm(message="", prompt=prompt, flag=0)
        except Exception as exc:
            logger.error("Working-memory LLM call failed: %s", exc)
            raise

        parsed = self._parse_json_array(response, strict=True)
        now = datetime.now().isoformat()
        fallback_conversation = unit_ids[0] if unit_ids else ""

        completed_rows = [self._complete_extracted_fact_payload(dict(raw)) for raw in parsed]
        normalized_items: List[Dict[str, Any]] = []
        policy_rejections = 0
        for row_index, raw in enumerate(completed_rows):
            if (
                normalize_domain(raw.get("domain")) == DOMAIN_RESOURCE
                and not str(raw.get("locator") or raw.get("resource_locator") or "").strip()
            ):
                policy_rejections += 1
                continue
            if self._is_transient_task_instruction(raw):
                policy_rejections += 1
                continue
            if self._is_alias_only_fact(raw):
                evidence_key = self._normalize_item_key_part(
                    raw.get("evidence") or raw.get("evidence_text")
                )
                has_primary_peer = any(
                    peer_index != row_index
                    and not self._is_alias_only_fact(peer)
                    and self._normalize_item_key_part(
                        peer.get("evidence") or peer.get("evidence_text")
                    ) == evidence_key
                    for peer_index, peer in enumerate(completed_rows)
                )
                if evidence_key and has_primary_peer:
                    policy_rejections += 1
                    continue
            requested_raw = str(
                raw.get("conversation") or raw.get("conversation_id") or ""
            ).strip()
            # Do not call _normalize_conversation_id with an empty value: it
            # falls back to the memory-owner conversation and would misattribute
            # a single-unit fact instead of using this unit's conversation.
            requested_conversation = (
                self._normalize_conversation_id(requested_raw) if requested_raw else ""
            )
            if len(unit_ids) > 1:
                conversation_id = requested_conversation
                if conversation_id not in unit_ids:
                    # Do not silently attribute a multi-conversation fact to
                    # the wrong session; skip unlabeled/invalid output.
                    continue
            else:
                # A single-unit batch has exactly one valid owner. Ignore a
                # model-invented conversation label instead of misattributing
                # or discarding otherwise grounded evidence.
                conversation_id = fallback_conversation
            evidence = raw.get("evidence") or raw.get("evidence_text")
            evidence_origin = self._infer_extracted_evidence_origin(
                evidence,
                user_evidence_by_conversation.get(conversation_id) or [],
            )
            requested_source = str(raw.get("source") or "").strip().lower()
            memory_id = str(raw.get("memory_id") or "").strip()
            memory_entries = memory_evidence_by_conversation.get(conversation_id) or {}
            memory_entry = memory_entries.get(memory_id)
            if evidence_origin == "user" and requested_source != "conversation_memory":
                raw["evidence_origin"] = "user"
                raw["evidence_level"] = "stated"
                raw["source_type"] = "user_message"
                raw["source_ref"] = conversation_id
                normalized_evidence = self._normalize_item_key_part(evidence)
                matching_messages = []
                for message in source_messages_by_conversation.get(conversation_id) or []:
                    normalized_message = self._normalize_item_key_part(message.get("text"))
                    if normalized_evidence and normalized_message and (
                        normalized_evidence in normalized_message
                        or normalized_message in normalized_evidence
                    ):
                        matching_messages.append(message)
                if matching_messages:
                    raw = self._complete_extracted_fact_payload(
                        raw,
                        source_context=str(matching_messages[0].get("text") or ""),
                    )
                raw["source_message_refs"] = [
                    {
                        "conversation_id": item.get("conversation_id") or conversation_id,
                        "message_id": item.get("message_id") or "",
                        "role": "user",
                    }
                    for item in matching_messages[:4]
                ]
                raw["evidence_snapshot"] = [
                    {
                        "message_id": item.get("message_id") or "",
                        "role": "user",
                        "text": item.get("text") or "",
                    }
                    for item in matching_messages[:4]
                ]
            else:
                if memory_entry is None:
                    normalized_evidence = self._normalize_item_key_part(evidence)
                    matches = [
                        item for item in memory_entries.values()
                        if normalized_evidence
                        and normalized_evidence in self._normalize_item_key_part(item.get("text"))
                    ]
                    memory_entry = matches[0] if len(matches) == 1 else None
                    if memory_entry is not None:
                        memory_id = memory_entry["memory_id"]
                if memory_entry is None:
                    continue
                normalized_evidence = self._normalize_item_key_part(evidence)
                normalized_memory = self._normalize_item_key_part(memory_entry.get("text"))
                if not normalized_evidence or normalized_evidence not in normalized_memory:
                    continue
                raw["memory_id"] = memory_id
                raw["evidence_origin"] = "assistant"
                raw["evidence_level"] = "weak"
                raw["source_type"] = "conversation_memory"
                raw["source_ref"] = f"conversation:{conversation_id}|memory_entry:{memory_id}"
                raw["source_message_refs"] = [{
                    "conversation_id": conversation_id,
                    "memory_id": memory_id,
                    "role": "assistant_memory",
                }]
                raw["evidence_snapshot"] = [{
                    "memory_id": memory_id,
                    "role": "assistant_memory",
                    "text": memory_entry.get("text") or "",
                }]
            observed_at = observed_at_by_conversation.get(conversation_id) or now
            item_date = str(observed_at)[:10] if str(observed_at)[:10].count("-") == 2 else now[:10]
            item = self._normalize_item(
                raw,
                conversation_id=conversation_id,
                date_str=item_date,
                updated_at=now,
            )
            if item and str(item.get("evidence_origin") or "").strip().lower() in {"user", "assistant"}:
                item["observed_at"] = observed_at
                normalized_items.append(item)
        # A single malformed fact must not throw away an otherwise valid batch.
        # Fail only when the model returned facts but none survived grounding.
        if parsed and not normalized_items and policy_rejections != len(parsed):
            raise ValueError("working-memory response contained invalid or ungrounded facts")
        return normalized_items[:24]

    @staticmethod
    def _commit_extracted_facts(
        items: List[Dict[str, Any]],
        *,
        fact_store: Any = None,
    ) -> List[int]:
        """Commit source-grounded dialogue and conversation-memory facts.

        The extraction pool is now the only automatic conversation-to-fact
        path.  A database failure is intentionally propagated so the caller
        keeps every selected source pending for a later retry.
        """
        facts: List[Dict[str, Any]] = []
        for item in items or []:
            if not isinstance(item, dict) or item.get("type") != "fact":
                continue
            evidence_origin = str(item.get("evidence_origin") or "").strip().lower()
            source_type = str(item.get("source_type") or "user_message").strip().lower()
            if evidence_origin not in {"user", "assistant"}:
                continue
            if source_type not in {"user_message", "conversation_memory"}:
                continue
            facts.append(
                {
                    "subject": item.get("subject") or "用户",
                    "predicate": item.get("predicate") or "事实",
                    "value": item.get("value") or item.get("text") or "",
                    "text": item.get("text") or "",
                    "fact_type": "fact",
                    "status": "proposed",
                    "memory_domain": item.get("memory_domain") or "",
                    "subcategory": item.get("subcategory") or item.get("memory_role") or "",
                    "memory_role": item.get("memory_role") or item.get("subcategory") or "",
                    "resource_locator": item.get("resource_locator") or "",
                    "observed_at": item.get("observed_at") or item.get("updated_at") or "",
                    "valid_at": item.get("observed_at") or item.get("updated_at") or "",
                    "source_type": source_type,
                    "source_ref": item.get("source_ref") or item.get("conversation_id") or "",
                    "source_message_refs": list(item.get("source_message_refs") or []),
                    "evidence_snapshot": list(item.get("evidence_snapshot") or []),
                    "evidence_text": item.get("evidence_text") or "",
                    "evidence_level": "stated" if evidence_origin == "user" else "weak",
                    "evidence_origin": evidence_origin,
                    "entity_refs": list(item.get("entity_refs") or []),
                    "entity_mentions": list(item.get("entity_mentions") or []),
                }
            )
        if not facts:
            return []
        if fact_store is None:
            from server.app.core_tool.core.tinydb_util import db_manager

            fact_store = db_manager

        return list(fact_store.upsert_semantic_facts(facts) or [])

    def _extract_items(
        self,
        messages: List[Dict[str, Any]],
        conversation_id: str,
        *,
        conversation_memory: Optional[List[Dict[str, str]]] = None,
    ) -> List[Dict[str, Any]]:
        """Compatibility wrapper for manual/synchronous extraction."""
        memory_entries = conversation_memory
        if memory_entries is None:
            try:
                from server.app.core_tool.core.main_manager.conversation_memory import (
                    conversation_memory_store,
                )

                memory_entries = conversation_memory_store.pending_for_extraction(conversation_id)
            except Exception:
                memory_entries = []
        return self._extract_units([
            {
                "conversation_id": conversation_id,
                "messages": list(messages or []),
                "context": [],
                "conversation_memory": memory_entries,
            }
        ])

    @staticmethod
    def _compress_assistant_context(text: str) -> str:
        cleaned = _STICKER_TOKEN_RE.sub(" ", str(text or ""))
        cleaned = cleaned.replace("**Memory Brief**", " ")
        cleaned = cleaned.replace("**", " ")
        cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
        if not cleaned:
            return ""
        if len(cleaned) <= ASSISTANT_CONTEXT_LIMIT:
            return cleaned
        truncated = cleaned[:ASSISTANT_CONTEXT_LIMIT].rstrip(" ,，。；;:：")
        return f"{truncated} 后略"

    @staticmethod
    def _parse_json_array(text: str, *, strict: bool = False) -> List[Dict[str, Any]]:
        import re

        if not text:
            if strict:
                raise ValueError("empty working-memory response")
            return []
        # The fact contract is an object: {"facts":[...]}.  Object-first
        # parsing is required; taking the first '[' would accidentally parse
        # the nested entities array and discard every fact.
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
                if not data:
                    return []
                if strict:
                    raise ValueError("working-memory response is missing the facts array")
                for key in ("items", "data", "results"):
                    values = data.get(key)
                    if isinstance(values, list):
                        return [item for item in values if isinstance(item, dict)]
                return [data]
        match = re.search(r"\[[\s\S]*\]", text)
        payload = match.group(0) if match else text
        try:
            data = json.loads(payload)
        except Exception as exc:
            if strict:
                raise ValueError("invalid working-memory JSON") from exc
            return []
        if isinstance(data, dict):
            return [data]
        if not isinstance(data, list):
            if strict:
                raise ValueError("working-memory response must be a facts object")
            return []
        return [item for item in data if isinstance(item, dict)]

    def _normalize_item(
        self,
        raw: Dict[str, Any],
        *,
        conversation_id: str,
        date_str: str,
        updated_at: str,
    ) -> Optional[Dict[str, Any]]:
        raw = expand_compact_memory_payload(raw)
        if "domain" in raw and "text" in raw and "type" not in raw:
            raw = normalize_extracted_fact_payload(raw)
            if not raw:
                return None
        item_type = str(raw.get("type") or "").strip().lower()
        # Some models express the semantic role as the top-level type despite
        # the schema. Accept the useful resource variant without widening the
        # stored item-type surface.
        if item_type in {"resource", "reference"}:
            item_type = "fact"
            raw = dict(raw)
            raw.setdefault("memory_role", "resource")
            raw.setdefault("memory_domain", "resource")
        if item_type not in VALID_ITEM_TYPES:
            return None

        subject = normalize_self_reference(raw.get("subject"))
        predicate = str(raw.get("predicate") or "").strip()
        value = str(raw.get("value") or "").strip()
        text = str(raw.get("text") or "").strip()

        if item_type == "entity":
            entity = raw.get("entity") if isinstance(raw.get("entity"), dict) else {}
            name = normalize_self_reference(entity.get("name") or raw.get("name"))
            description = str(
                entity.get("description") or raw.get("description") or text
            ).strip()[:180]
            if not name:
                return None
            if not text:
                category = str(entity.get("category") or "").strip()
                text = description or (f"{name}（{category}）" if category else name)
            subject = subject or name
            predicate = predicate or "entity"
            value = value or name
            entity_payload = {
                "name": name,
                "description": description,
                "attributes": (
                    entity.get("attributes")
                    if isinstance(entity.get("attributes"), dict)
                    else {}
                ),
            }
        else:
            if not text:
                text = " ".join(part for part in [subject, predicate, value] if part).strip()
            if not text:
                return None
            entity_payload = None

        confidence = self._clamp_score(raw.get("confidence"), default=0.72)
        salience = self._clamp_score(raw.get("salience"), default=0.65)
        memory_role = self._normalize_memory_role(
            raw.get("memory_role"),
            item_type=item_type,
            predicate=predicate,
            text=text,
        )
        stability = self._normalize_item_stability(
            raw.get("stability"),
            item_type=item_type,
            memory_role=memory_role,
            predicate=predicate,
            text=text,
        )
        text = self._normalize_memory_text(text)
        memory_domain = self._normalize_memory_domain(
            raw.get("memory_domain"),
            item_type=item_type,
            memory_role=memory_role,
            source_type=raw.get("source_type") or "user_message",
        )
        if memory_domain == DOMAIN_PREFERENCE and memory_role == "resource":
            # Explicit domain wins over the "报告/文件" keyword heuristic.
            memory_role = "preference"
            raw["resource_locator"] = ""
        subcategory = normalize_subcategory(
            raw.get("subcategory") or memory_role,
            domain=memory_domain,
        ) or default_subcategory(memory_domain)
        if subcategory:
            memory_role = subcategory
        resource_locator = str(raw.get("resource_locator") or "").strip()[:500]
        if memory_role == "resource" and not resource_locator:
            if raw.get("requires_explicit_resource_locator"):
                return None
            resource_locator = value[:500]
        if self._is_low_value_memory_item(
            item_type=item_type,
            subject=subject,
            predicate=predicate,
            value=value,
            text=text,
            memory_role=memory_role,
        ):
            return None
        time_hint = str(raw.get("time_hint") or "").strip()[:48]
        evidence_text = self._normalize_evidence_text(raw.get("evidence_text") or text)
        evidence_level = self._normalize_evidence_level(raw.get("evidence_level"))
        evidence_origin = self._normalize_evidence_origin(
            raw.get("evidence_origin"),
            source_type=raw.get("source_type") or "user_message",
        )
        # Direct conversation extraction may only create a work memory from
        # user-grounded evidence. Reusable project practices are created by the
        # project-graph review flow, never inferred here from an agent summary.
        if memory_role == "practice":
            return None
        if memory_domain == DOMAIN_PREFERENCE and (
            evidence_origin not in {"user", "manual"}
            or evidence_level not in {"stated", "confirmed"}
        ):
            if str(raw.get("source_type") or "").strip().lower() != "conversation_memory":
                return None
            evidence_level = "weak"
        source_type = str(raw.get("source_type") or "user_message").strip().lower()
        if source_type not in {"user_message", "conversation_memory"}:
            source_type = "user_message"
        source_ref = str(raw.get("source_ref") or "").strip()
        if not source_ref:
            source_ref = self._normalize_conversation_id(conversation_id)
        return {
            "item_id": str(raw.get("item_id") or uuid.uuid4()),
            "conversation_id": self._normalize_conversation_id(conversation_id),
            "date": date_str,
            "type": item_type,
            "subject": subject,
            "predicate": predicate,
            "value": value,
            "text": text,
            "confidence": confidence,
            "salience": salience,
            "status": "provisional",
            "entity": entity_payload,
            "entity_mentions": list(raw.get("entity_mentions") or []),
            "entity_refs": list(raw.get("entity_refs") or []),
            "memory_role": memory_role,
            "memory_domain": memory_domain,
            "subcategory": subcategory,
            "resource_locator": resource_locator,
            "stability": stability,
            "time_hint": time_hint,
            "source_type": source_type,
            "source_ref": source_ref,
            "source_message_refs": list(raw.get("source_message_refs") or []),
            "evidence_snapshot": list(raw.get("evidence_snapshot") or []),
            "evidence_text": evidence_text,
            "evidence_level": evidence_level,
            "evidence_origin": evidence_origin,
            "observed_at": updated_at,
            "updated_at": updated_at,
        }

    @staticmethod
    def _clamp_score(value: Any, *, default: float) -> float:
        try:
            parsed = float(value)
        except Exception:
            parsed = default
        return max(0.0, min(parsed, 1.0))

    @staticmethod
    def _normalize_memory_text(text: Any) -> str:
        cleaned = _WHITESPACE_RE.sub(" ", str(text or "")).strip()
        return cleaned[:180]

    @staticmethod
    def _normalize_evidence_text(text: Any) -> str:
        cleaned = _WHITESPACE_RE.sub(" ", str(text or "")).strip()
        return cleaned[:180]

    @staticmethod
    def _normalize_evidence_origin(value: Any, *, source_type: Any = "") -> str:
        normalized = str(value or "").strip().lower()
        if normalized in {"user", "assistant", "external", "manual"}:
            return normalized
        source = str(source_type or "").strip().lower()
        if source in {"assistant", "assistant_summary", "conversation_memory"}:
            return "assistant"
        if source in {"file", "web", "external", "import", "ocr"}:
            return "external"
        if source in {"manual", "user_confirmed", "life_capture"}:
            return "manual"
        return "user"

    @classmethod
    def _infer_extracted_evidence_origin(
        cls,
        evidence_text: Any,
        user_messages: Iterable[str],
    ) -> str:
        evidence = cls._normalize_item_key_part(evidence_text)
        if not evidence:
            return "assistant"
        for message in user_messages or []:
            normalized_message = cls._normalize_item_key_part(message)
            if evidence and normalized_message and (
                evidence in normalized_message or normalized_message in evidence
            ):
                return "user"
        return "assistant"

    @staticmethod
    def _normalize_evidence_level(value: Any) -> str:
        normalized = str(value or "").strip().lower()
        if normalized in {"confirmed", "stated", "inferred", "weak"}:
            return normalized
        return "stated"

    @classmethod
    def _is_low_value_memory_item(
        cls,
        *,
        item_type: str,
        subject: str,
        predicate: str,
        value: str,
        text: str,
        memory_role: str,
    ) -> bool:
        combined = " ".join(
            part
            for part in [subject, predicate, value, text, memory_role, item_type]
            if str(part or "").strip()
        )
        compact_text = "".join(str(text or "").lower().split())
        compact_combined = "".join(combined.lower().split())
        if not compact_combined:
            return True
        if compact_text in LOW_VALUE_MEMORY_TEXTS or compact_combined in LOW_VALUE_MEMORY_TEXTS:
            return True

        durable_roles = {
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
        has_semantic_role = memory_role in durable_roles
        if len(compact_text or compact_combined) <= 6 and not has_semantic_role:
            return True
        if any(pattern in combined for pattern in LOW_VALUE_MEMORY_PATTERNS) and not has_semantic_role:
            return True

        predicate_key = str(predicate or "").strip().lower()
        if item_type in {"fact", "topic"} and predicate_key in {"请求", "求助", "需要", "询问", "问", "要求"} and not has_semantic_role:
            return True
        if item_type == "topic" and not has_semantic_role and len(compact_text) < 12:
            return True
        return False

    def _persist_items(self, items: List[Dict[str, Any]]) -> None:
        if not items:
            return
        with self._storage_lock:
            existing = self._load_items()
            merged = self._merge_items(existing, items)
            self._write_items(merged)

    def _load_items(self) -> List[Dict[str, Any]]:
        with self._storage_lock:
            if not os.path.exists(self._items_file):
                return []
            try:
                with open(self._items_file, "r", encoding="utf-8") as handle:
                    data = json.load(handle)
                if not isinstance(data, list):
                    return []
                return [
                    self._normalize_item_scope(item)
                    for item in data
                    if isinstance(item, dict)
                ]
            except Exception as exc:
                logger.warning("Failed to load working-memory items: %s", exc)
                return []

    def _write_items(self, items: List[Dict[str, Any]]) -> None:
        with self._storage_lock:
            try:
                os.makedirs(os.path.dirname(self._items_file), exist_ok=True)
                cutoff_date = (datetime.now() - timedelta(days=14)).strftime("%Y-%m-%d")
                kept = [
                    self._normalize_item_scope(item)
                    for item in items
                    if str(item.get("date") or "") >= cutoff_date
                ]
                tmp_file = self._items_file + ".tmp"
                with open(tmp_file, "w", encoding="utf-8") as handle:
                    json.dump(kept, handle, ensure_ascii=False, indent=2)
                os.replace(tmp_file, self._items_file)
            except Exception as exc:
                logger.error("Failed to persist working-memory items: %s", exc)

    @staticmethod
    def _normalize_item_key_part(value: Any) -> str:
        normalized = unicodedata.normalize("NFKC", str(value or "")).strip().lower()
        normalized = "".join(normalized.split())
        return re.sub(r"[。.!！?？]+$", "", normalized)

    @classmethod
    def _item_key(cls, item: Dict[str, Any]) -> str:
        normalized_conversation_id = normalize_conversation_id(
            item.get("conversation_id") or item.get("session_id")
        )
        if item.get("type") == "entity":
            entity = item.get("entity") or {}
            return "|".join(
                [
                    normalized_conversation_id,
                    "entity",
                    cls._normalize_item_key_part(entity.get("name")),
                    cls._normalize_item_key_part(entity.get("description")),
                ]
            )
        return "|".join(
            [
                normalized_conversation_id,
                cls._normalize_item_key_part(item.get("type")),
                cls._normalize_item_key_part(normalize_self_reference(item.get("subject"))),
                cls._normalize_item_key_part(item.get("predicate")),
                cls._normalize_item_key_part(item.get("value")),
            ]
        )

    def _merge_items(
        self,
        base_items: List[Dict[str, Any]],
        new_items: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        merged: Dict[str, Dict[str, Any]] = {}
        for item in list(base_items) + list(new_items):
            key = self._item_key(item)
            existing = merged.get(key)
            if not existing:
                merged[key] = dict(item)
                continue

            if float(item.get("confidence") or 0.0) > float(existing.get("confidence") or 0.0):
                existing["confidence"] = item.get("confidence")
            if float(item.get("salience") or 0.0) > float(existing.get("salience") or 0.0):
                existing["salience"] = item.get("salience")
            if len(str(item.get("text") or "")) > len(str(existing.get("text") or "")):
                existing["text"] = item.get("text")
            if item.get("entity") and not existing.get("entity"):
                existing["entity"] = item.get("entity")
            if item.get("memory_role") and not existing.get("memory_role"):
                existing["memory_role"] = item.get("memory_role")
            if item.get("memory_domain") and not existing.get("memory_domain"):
                existing["memory_domain"] = item.get("memory_domain")
            if item.get("resource_locator") and not existing.get("resource_locator"):
                existing["resource_locator"] = item.get("resource_locator")
            if item.get("stability") and (
                not existing.get("stability")
                or existing.get("stability") == "temporary"
            ):
                existing["stability"] = item.get("stability")
            if item.get("time_hint") and len(str(item.get("time_hint") or "")) > len(str(existing.get("time_hint") or "")):
                existing["time_hint"] = item.get("time_hint")
            if str(item.get("updated_at") or "") > str(existing.get("updated_at") or ""):
                existing["updated_at"] = item.get("updated_at")
                existing["status"] = item.get("status", existing.get("status"))

        result = list(merged.values())
        result.sort(key=lambda item: item.get("updated_at", ""))
        return result

    @classmethod
    def _normalize_memory_role(
        cls,
        value: Any,
        *,
        item_type: str,
        predicate: str,
        text: str,
    ) -> str:
        normalized = str(value or "").strip().lower()
        alias = MEMORY_ROLE_ALIASES.get(normalized)
        if alias:
            return alias

        # Compatibility fallback for legacy/imported rows.  This does not
        # trigger extraction; the semantic model has already chosen the item.
        signal = " ".join(
            part for part in [item_type, predicate, text] if str(part or "").strip()
        ).lower()
        if item_type == "preference":
            if any(token in signal for token in ("不喜欢", "讨厌", "avoid", "dislike", "厌恶")):
                return "aversion"
            if any(token in signal for token in ("习惯", "经常", "通常", "routine", "habit")):
                return "routine"
            return "preference"
        if item_type == "plan":
            if any(token in signal for token in ("目标", "goal", "长期")):
                return "goal"
            return "plan"
        if item_type == "open_loop":
            return "followup"
        if item_type == "topic":
            return "topic"
        if item_type == "fact":
            if any(token in signal for token in ("不能", "不要", "必须", "限制", "约束", "constraint")):
                return "constraint"
            if any(token in signal for token in ("今天", "这周", "状态", "最近", "temporary", "当前")):
                return "temporary_state"
            if any(token in signal for token in ("朋友", "家人", "同事", "客户", "person")):
                return "person_context"
            if any(token in signal for token in ("资料", "文档", "文件", "resource", "链接")):
                return "resource"
            return "fact"
        if item_type == "entity":
            return "entity"
        return item_type or "fact"

    @staticmethod
    def _normalize_memory_domain(
        value: Any,
        *,
        item_type: str,
        memory_role: str,
        source_type: Any = "",
    ) -> str:
        raw = str(value or "").strip().lower()
        # Old life-domain preference rows belong to the new preference domain;
        # old life events stay events.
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
    def _normalize_item_stability(
        value: Any,
        *,
        item_type: str,
        memory_role: str,
        predicate: str,
        text: str,
    ) -> str:
        normalized = str(value or "").strip().lower()
        if normalized in {"stable", "temporary", "active"}:
            return normalized

        if memory_role in {"preference", "routine", "constraint", "aversion", "person_context", "resource"}:
            return "stable"
        if memory_role in {"plan", "goal", "followup", "temporary_state", "topic"}:
            return "active"
        signal = " ".join(
            part for part in [item_type, memory_role, predicate, text] if str(part or "").strip()
        )
        if any(token in signal for token in ("今天", "这周", "暂时", "最近", "当前")):
            return "temporary"
        return "stable" if item_type in {"entity", "fact", "preference"} else "active"


session_entity_extractor = WorkingMemoryManager()
session_entity_extractor._load_extraction_pool()
working_memory_manager = session_entity_extractor
atexit.register(session_entity_extractor.persist_extraction_pool)
