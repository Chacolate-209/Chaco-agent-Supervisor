from __future__ import annotations

import json
import re
import threading
from copy import deepcopy
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .data_block import DataBlock

LLMCallable = Callable[[str, str], str]
MEMORY_REVISION_SUMMARY_TAG = "【建议修正】"
MEMORY_REVISION_BLOCK_TAG = "【记忆修正】"


def _to_text(data: Any) -> str:
    if data is None:
        return ""
    if isinstance(data, str):
        return data
    try:
        return json.dumps(data, ensure_ascii=False, indent=2, default=str)
    except Exception:
        return str(data)


def _estimate_size_bytes(data: Any) -> int:
    text = _to_text(data)
    return len(text.encode("utf-8", errors="ignore"))


def _generate_summary_simple(data: Any, data_type: str) -> str:
    if isinstance(data, str):
        data = data.strip()
        return data[:200] if len(data) > 200 else data
    if isinstance(data, list):
        return f"列表数据（{data_type}），包含 {len(data)} 项"
    if isinstance(data, dict):
        keys = list(data.keys())[:5]
        return f"字典数据（{data_type}），字段: {', '.join(map(str, keys))}"
    return str(data)[:200]


def _chunk_text_by_lines(text: str, chunk_size: int) -> List[str]:
    if not text:
        return [""]

    chunk_size = max(1, int(chunk_size or 1))

    lines = text.split("\n")
    chunks: List[str] = []
    current_lines: List[str] = []
    current_size = 0

    for line in lines:
        # A minified JSON document, transcript or generated file can contain a
        # single line larger than the target size.  Flush the current chunk and
        # split that line explicitly instead of silently creating an oversized
        # child block.
        if len(line) + 1 > chunk_size:
            if current_lines:
                chunks.append("\n".join(current_lines))
                current_lines = []
                current_size = 0
            remaining = line
            while len(remaining) > chunk_size:
                chunks.append(remaining[:chunk_size])
                remaining = remaining[chunk_size:]
            if remaining:
                current_lines = [remaining]
                current_size = len(remaining) + 1
            continue

        line_size = len(line) + 1
        if current_lines and current_size + line_size > chunk_size:
            chunks.append("\n".join(current_lines))
            current_lines = []
            current_size = 0

        current_lines.append(line)
        current_size += line_size

    if current_lines:
        chunks.append("\n".join(current_lines))

    return chunks


class DataManager:
    """统一的数据上下文管理器（KISS 版本）。"""

    def __init__(
        self,
        llm: Optional[LLMCallable] = None,
        *,
        max_inline_size: int = 5000,
        chunk_size: int = 5000,
    ):
        self._id_counter = 0
        self._blocks: Dict[int, DataBlock] = {}
        self._index_by_type: Dict[str, List[int]] = {}
        self._index_by_source: Dict[str, List[int]] = {}
        # Memory and library retrieval may run in parallel.  Keep block IDs
        # and indexes consistent when both agents publish their artifacts.
        self._write_lock = threading.RLock()

        self.max_inline_size = max_inline_size
        self.chunk_size = chunk_size
        self.llm = llm

    def clear(self) -> None:
        with self._write_lock:
            self._id_counter = 0
            self._blocks.clear()
            self._index_by_type.clear()
            self._index_by_source.clear()

    def discard_turn_results(self, source: str = "") -> set[int]:
        """Drop ephemeral tool evidence from both lookup indexes and storage."""
        with self._write_lock:
            expired = {bid for bid, block in self._blocks.items()
                       if block.metadata.get("turn_only") and (not source or block.source == source)}
            for bid in expired:
                block = self._blocks.pop(bid)
                for index, key in ((self._index_by_type, block.type), (self._index_by_source, block.source)):
                    index[key].remove(bid)
                    if not index[key]:
                        del index[key]
            return expired

    def snapshot_state(self) -> Dict[str, Any]:
        """Capture Blocks, including source data, for conversation-scoped reuse."""
        with self._write_lock:
            return {
                "id_counter": self._id_counter,
                "blocks": [
                    deepcopy(self._blocks[block_id].to_snapshot_dict())
                    for block_id in sorted(self._blocks)
                ],
            }

    def restore_state(self, state: Optional[Dict[str, Any]]) -> List[int]:
        """Replace current Blocks with a previously captured conversation state."""
        self.clear()
        if not isinstance(state, dict):
            return []
        restored: List[int] = []
        with self._write_lock:
            for raw in state.get("blocks") or []:
                if not isinstance(raw, dict):
                    continue
                try:
                    block = DataBlock.from_snapshot_dict(deepcopy(raw))
                except Exception:
                    continue
                if block.id <= 0 or block.id in self._blocks:
                    continue
                self._store_block(block)
                restored.append(block.id)
            self._id_counter = max(
                [int(state.get("id_counter") or 0), *restored],
                default=0,
            )
        return restored

    def _next_id(self) -> int:
        self._id_counter += 1
        return self._id_counter

    def _index_block(self, block: DataBlock) -> None:
        self._index_by_type.setdefault(block.type, []).append(block.id)
        self._index_by_source.setdefault(block.source, []).append(block.id)

    def _store_block(self, block: DataBlock) -> None:
        self._blocks[block.id] = block
        self._index_block(block)

    def _generate_summary(self, *, data: Any, data_type: str, source: str) -> str:
        text = _to_text(data)
        if len(text) <= 500 or self.llm is None:
            return _generate_summary_simple(data, data_type)

        prompt = f"""
请为以下数据生成一个 100-200 字符的摘要，要求：
1. 说明数据的主要内容和关键信息
2. 帮助其他智能体快速判断是否需要此数据
3. 不要包含具体的细节数据（不要列出原始条目）
数据类型：{data_type}
数据来源：{source}
数据内容（前 2000 字符）：
{text[:2000]}
摘要：
""".strip()
        try:
            summary = self.llm("生成数据摘要", prompt).strip()
            return summary or _generate_summary_simple(data, data_type)
        except Exception:
            return _generate_summary_simple(data, data_type)
    def add_data(
        self,
        data: Any,
        *,
        data_type: str,
        source: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> int:
        """
        添加数据并返回 DataBlock ID（大数据自动分块）。
        返回值默认是「父块 ID」（如果发生分块）。
        """
        with self._write_lock:
            metadata = dict(metadata or {})
            skip_llm_summary = bool(metadata.get("skip_llm_summary"))
            summary_override = str(metadata.get("summary_override") or "").strip()

            def block_summary(value: Any) -> str:
                if summary_override:
                    return summary_override
                if skip_llm_summary:
                    return _generate_summary_simple(value, data_type)
                return self._generate_summary(data=value, data_type=data_type, source=source)
            timestamp = datetime.now().isoformat()
            text = _to_text(data)
            size_chars = len(text)
            size_bytes = _estimate_size_bytes(data)
            if size_chars <= self.max_inline_size:
                block_id = self._next_id()
                block = DataBlock(
                    id=block_id,
                    type=data_type,
                    source=source,
                    summary=block_summary(data),
                    timestamp=timestamp,
                    data=data,
                    data_size=size_bytes,
                    is_chunked=False,
                    metadata=metadata,
                    storage_location="memory",
                )
                self._store_block(block)
                return block_id
            parent_id = self._next_id()
            parent_summary = block_summary(text[:2000])
            parent_block = DataBlock(
                id=parent_id,
                type=data_type,
                source=source,
                summary=parent_summary,
                timestamp=timestamp,
                data=None,
                data_size=size_bytes,
                is_chunked=True,
                metadata=metadata,
                storage_location="memory",
            )
            self._store_block(parent_block)

            chunks = _chunk_text_by_lines(text, self.chunk_size)
            chunk_ids: List[int] = []
            for idx, chunk_text in enumerate(chunks):
                chunk_id = self._next_id()
                chunk_block = DataBlock(
                    id=chunk_id,
                    type=data_type,
                    source=source,
                    summary=f"第 {idx + 1}/{len(chunks)} 部分：{chunk_text[:120].replace(chr(10), ' ').strip()}...",
                    timestamp=timestamp,
                    data=chunk_text,
                    data_size=len(chunk_text.encode("utf-8", errors="ignore")),
                    is_chunked=False,
                    parent_id=parent_id,
                    metadata={
                        **metadata,
                        "chunk_index": idx,
                        "chunk_count": len(chunks),
                    },
                    storage_location="memory",
                )
                self._store_block(chunk_block)
                chunk_ids.append(chunk_id)

            parent_block.chunk_ids = chunk_ids
            return parent_id

    def get_block(self, block_id: int) -> Optional[DataBlock]:
        return self._blocks.get(block_id)

    def upsert_text_block(
        self,
        block_id: Optional[int],
        text: str,
        *,
        data_type: str,
        source: str,
        summary: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> int:
        """Create or update one non-chunked text block in place.

        Used for the supervisor's pinned per-turn operation log, which has to
        stay at the same block id while it is updated after every tool step.
        """
        value = str(text or "")
        now = datetime.now().isoformat()
        size_bytes = len(value.encode("utf-8", errors="ignore"))
        with self._write_lock:
            existing = self._blocks.get(int(block_id)) if block_id else None
            if existing is not None:
                # The operation log is never chunked, but if an older block
                # under this id was, detach its children before replacing it.
                for chunk_id in list(existing.chunk_ids or []):
                    chunk = self._blocks.pop(int(chunk_id), None)
                    if chunk is not None:
                        for index in (self._index_by_type, self._index_by_source):
                            for ids in index.values():
                                if int(chunk_id) in ids:
                                    ids.remove(int(chunk_id))
                existing.type = data_type
                existing.source = source
                existing.summary = str(summary or "")
                existing.timestamp = now
                existing.data = value
                existing.data_size = size_bytes
                existing.is_chunked = False
                existing.chunk_ids = []
                existing.parent_id = None
                existing.metadata = dict(metadata or {})
                existing.storage_location = "memory"
                return existing.id
            new_id = self._next_id()
            block = DataBlock(
                id=new_id,
                type=data_type,
                source=source,
                summary=str(summary or ""),
                timestamp=now,
                data=value,
                data_size=size_bytes,
                is_chunked=False,
                metadata=dict(metadata or {}),
                storage_location="memory",
            )
            self._store_block(block)
            return new_id

    def set_memory_corrections(
        self,
        block_id: int,
        corrections: Sequence[Dict[str, Any]],
    ) -> bool:
        """Attach fact corrections to the block that originally used them.

        Provenance stays in metadata for exact matching.  The rendered text is
        intentionally free of internal fact IDs and revision numbers.
        """
        with self._write_lock:
            block = self._blocks.get(int(block_id))
            if block is None:
                return False
            clean: List[Dict[str, Any]] = []
            for raw in corrections or []:
                if not isinstance(raw, dict):
                    continue
                previous_text = " ".join(str(raw.get("previous_text") or "").split()).strip()[:600]
                current_text = " ".join(str(raw.get("current_text") or "").split()).strip()[:600]
                state = str(raw.get("state") or "updated").strip().lower()
                if not previous_text and not current_text:
                    continue
                clean.append({
                    **dict(raw),
                    "previous_text": previous_text,
                    "current_text": current_text,
                    "state": state,
                })
                if len(clean) >= 6:
                    break

            base_summary = str(
                block.metadata.get("_memory_summary_base") or block.summary or ""
            ).strip()
            if base_summary.startswith(MEMORY_REVISION_SUMMARY_TAG):
                base_summary = base_summary[len(MEMORY_REVISION_SUMMARY_TAG):].lstrip()
            block.metadata["_memory_summary_base"] = base_summary
            if clean:
                block.metadata["_memory_corrections"] = clean
                block.summary = f"{MEMORY_REVISION_SUMMARY_TAG} {base_summary}".strip()
            else:
                block.metadata.pop("_memory_corrections", None)
                block.summary = base_summary
            return True

    @staticmethod
    def _render_memory_corrections(block: DataBlock) -> str:
        corrections = block.metadata.get("_memory_corrections") or []
        if not isinstance(corrections, list) or not corrections:
            return ""
        lines = [MEMORY_REVISION_BLOCK_TAG]
        for item in corrections[:6]:
            if not isinstance(item, dict):
                continue
            previous_text = str(item.get("previous_text") or "").strip()
            current_text = str(item.get("current_text") or "").strip()
            state = str(item.get("state") or "updated").strip().lower()
            if previous_text:
                lines.append(f"- 原内容：{previous_text}")
            if state in {"ignored", "expired", "resolved", "removed"}:
                lines.append("  修正：该条内容已失效，不再作为事实依据。")
            elif current_text:
                lines.append(f"  修正为：{current_text}")
        lines.append("使用规则：以上修正只替换本块中与其冲突的内容；本块其他内容仍可使用，并以修正后的表述为准。")
        return "\n".join(lines).strip()

    def get_all_blocks(self) -> List[DataBlock]:
        return list(self._blocks.values())

    def get_all_ids(self) -> List[int]:
        return sorted(self._blocks.keys())

    def get_selectable_ids(self) -> List[int]:
        """
        返回更适合给 LLM 选择的 ID：
        - 只提供顶层块，避免一个大块的子块挤占整个候选窗口；
        - 需要正文时由 get_block_text/check 在父块内部展开子块。
        """
        selectable: List[int] = []
        for block_id in sorted(self._blocks.keys(), reverse=True):
            block = self._blocks[block_id]
            if block.parent_id is not None:
                continue
            selectable.append(block_id)
        return selectable[:96]

    def get_block_text(self, block_id: int, *, max_chars: int = 2000) -> str:
        block = self._blocks.get(block_id)
        if not block or max_chars <= 0:
            return ""

        correction_text = self._render_memory_corrections(block)
        if correction_text and len(correction_text) >= max_chars:
            return correction_text[:max_chars]
        body_max_chars = max_chars - (len(correction_text) + 2 if correction_text else 0)

        parts: List[str] = []
        used = 0

        def _append_piece(raw: Any) -> bool:
            nonlocal used
            text = _to_text(raw).strip()
            if not text:
                return False
            remaining = body_max_chars - used
            if remaining <= 0:
                return True
            if len(text) > remaining:
                parts.append(text[:remaining] + "...[truncated]")
                used = body_max_chars
                return True
            parts.append(text)
            used += len(text)
            return used >= body_max_chars

        if block.data is not None:
            _append_piece(block.data)

        if block.is_chunked and block.chunk_ids:
            for chunk_id in block.chunk_ids:
                chunk = self._blocks.get(chunk_id)
                if not chunk or chunk.data is None:
                    continue
                if _append_piece(chunk.data):
                    break

        body = "\n".join(parts).strip()
        if correction_text:
            return f"{body}\n\n{correction_text}".strip()
        return body

    def get_summary(self, block_id: int) -> str:
        block = self._blocks.get(block_id)
        return block.summary if block else ""

    def get_multiple_summaries(
        self,
        block_ids: Sequence[int],
        *,
        max_chars: int = 3000,
    ) -> str:
        lines: List[str] = []
        used = 0
        for block_id in block_ids:
            block = self._blocks.get(block_id)
            if not block:
                continue
            line = block.get_brief()
            remaining = max(0, int(max_chars) - used)
            if remaining <= 0:
                break
            if len(line) > remaining:
                lines.append(line[:remaining] + "...")
                break
            lines.append(line)
            used += len(line) + 1
        return "\n".join(lines).strip()

    def render_blocks(
        self,
        block_ids: Sequence[int],
        *,
        include_data: bool = True,
        max_chars: int = 8000,
    ) -> str:
        """
        将指定块渲染为可直接放入 prompt 的文本（按需截断）。
        """
        valid_ids = [
            int(block_id)
            for block_id in block_ids
            if self._blocks.get(int(block_id)) is not None
        ]
        chunks: List[str] = []
        used = 0

        for index, block_id in enumerate(valid_ids):
            block = self._blocks.get(block_id)
            if not block:
                continue

            header = f"[{block.id}] {block.type} | {block.source}\n摘要：{block.summary}\n"
            body = ""
            if include_data:
                remaining_blocks = max(1, len(valid_ids) - index)
                remaining_budget = max(0, max_chars - used)
                fair_share = remaining_budget // remaining_blocks
                body_budget = max(
                    0,
                    fair_share - len(header) - len("内容：\n\n\n")
                )
                body_text = self.get_block_text(block_id, max_chars=body_budget)
                if body_text:
                    body = f"内容：\n{body_text}\n"

            entry = header + body + "\n"
            if used + len(entry) > max_chars:
                remaining = max(0, max_chars - used)
                if remaining <= 0:
                    break
                chunks.append(entry[:remaining] + "\n...[已截断]")
                used = max_chars
                break
            chunks.append(entry)
            used += len(entry)
        return "".join(chunks).strip()

    def select_blocks_by_llm(self, task_description: str, available_ids: Sequence[int]) -> List[int]:
        if not available_ids:
            return []

        if self.llm is None:
            return list(available_ids)

        summaries = self.get_multiple_summaries(available_ids)
        prompt = f"""
你是一个数据选择器。请根据任务描述，从候选数据块中选出最相关的若干个数据块 ID。

任务描述：
{task_description}

候选数据块（每行一个）：
{summaries}

要求：
1) 只返回 JSON 数组，例如：[1, 3, 5]
2) 如果没有任何相关内容，返回 []
3) 不要返回不存在的 ID
""".strip()

        raw = ""
        try:
            raw = self.llm(task_description, prompt)
        except Exception:
            return []

        match = re.search(r"\[[\s\S]*\]", raw)
        if match:
            try:
                parsed = json.loads(match.group(0))
                if isinstance(parsed, list):
                    selected: List[int] = []
                    for item in parsed:
                        try:
                            value = int(item)
                        except Exception:
                            continue
                        if value in self._blocks and value in set(available_ids):
                            selected.append(value)
                    return selected
            except Exception:
                pass

        # 兜底：从文本中提取数字
        numbers = [int(x) for x in re.findall(r"\b\d+\b", raw)]
        available_set = set(int(x) for x in available_ids)
        return [n for n in numbers if n in available_set and n in self._blocks]

    def export_blocks(self, block_ids: Sequence[int]) -> Dict[str, Any]:
        exported = []
        for block_id in block_ids:
            block = self._blocks.get(block_id)
            if block:
                exported.append(block.to_dict())
        return {
            "blocks": exported,
            "summary": self.get_multiple_summaries(block_ids),
        }
