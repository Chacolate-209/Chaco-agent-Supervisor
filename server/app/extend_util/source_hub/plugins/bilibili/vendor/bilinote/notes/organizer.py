"""AI 笔记整理：SpaceXAI / xAI，无 Key 时规则模板降级."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Optional

from bilinote.config import AppConfig
from bilinote.models import NoteDoc, Transcript, utcnow
from bilinote.warehouse.store import Warehouse

STYLES = {
    "structured": "结构化笔记：含摘要、大纲、要点、术语、行动项",
    "summary": "短摘要 + 3-5 条要点",
    "qa": "复习问答对（问题/答案）",
    "mindmap": "缩进大纲（兼容 markmap）",
}


class NoteOrganizer:
    def __init__(self, config: AppConfig, warehouse: Optional[Warehouse] = None):
        self.config = config
        self.warehouse = warehouse or Warehouse(config.warehouse_db)
        self.notes_dir = config.notes_dir
        self.notes_dir.mkdir(parents=True, exist_ok=True)

    def _load_transcript(self, bvid: str) -> Transcript:
        meta = self.warehouse.get(bvid)
        path = None
        if meta and meta.transcript_path:
            path = Path(meta.transcript_path)
        if not path or not path.is_file():
            path = self.config.transcript_dir / f"{bvid}.json"
        if not path.is_file():
            raise FileNotFoundError(f"未找到文稿，请先 transcribe: {bvid}")
        data = json.loads(path.read_text(encoding="utf-8"))
        return Transcript.model_validate(data)

    @staticmethod
    def _extract_message_text(message) -> str:
        """兼容 DeepSeek 普通/推理模型：content 为空时回退 reasoning_content。"""
        content = getattr(message, "content", None) or ""
        if isinstance(content, list):
            # 部分 SDK 返回 content parts
            parts = []
            for p in content:
                if isinstance(p, dict):
                    parts.append(p.get("text") or "")
                else:
                    parts.append(getattr(p, "text", None) or str(p))
            content = "".join(parts)
        content = (content or "").strip()
        if content:
            return content
        reasoning = getattr(message, "reasoning_content", None) or ""
        if isinstance(reasoning, str) and reasoning.strip():
            # 推理模型有时把最终答案放在 reasoning 末尾；尽量原样返回
            return reasoning.strip()
        return ""

    def _chunk(self, text: str, max_chars: int = 12000) -> list[str]:
        if len(text) <= max_chars:
            return [text]
        chunks = []
        start = 0
        while start < len(text):
            end = min(len(text), start + max_chars)
            if end < len(text):
                # 尽量在换行处切
                nl = text.rfind("\n", start, end)
                if nl > start + max_chars // 2:
                    end = nl
            chunks.append(text[start:end])
            start = end
        return chunks

    def _rule_based(self, title: str, tr: Transcript, style: str) -> NoteDoc:
        lines = [ln.strip() for ln in tr.full_text.splitlines() if ln.strip()]
        # 取前几句作摘要
        summary = " ".join(lines[:3])[:300]
        key_points = lines[3:8] if len(lines) > 3 else lines[:5]
        if style == "qa":
            content = f"# {title}\n\n## 复习问答\n\n"
            for i, p in enumerate(key_points[:8], 1):
                content += f"**Q{i}**: 这段在讲什么？\n**A{i}**: {p}\n\n"
        elif style == "mindmap":
            content = f"# {title}\n\n## 大纲\n\n- 摘要\n  - {summary}\n- 要点\n"
            for p in key_points:
                content += f"  - {p[:120]}\n"
        elif style == "summary":
            content = f"# {title}\n\n## 摘要\n\n{summary}\n\n## 要点\n\n"
            for p in key_points:
                content += f"- {p}\n"
        else:
            content = (
                f"# {title}\n\n"
                f"> 引擎: {tr.engine or 'unknown'} | 来源: {tr.source}\n\n"
                f"## 摘要\n\n{summary}\n\n"
                f"## 大纲要点\n\n"
            )
            for p in key_points:
                content += f"- {p}\n"
            content += "\n## 全文摘录（节选）\n\n"
            content += "\n".join(lines[:40])
            content += "\n\n---\n*由规则模板生成（未配置 XAI_API_KEY）*\n"
        return NoteDoc(
            bvid=tr.bvid,
            title=title,
            style=style,
            content_md=content,
            key_points=key_points[:10],
            created_at=utcnow(),
        )

    def _llm(self, title: str, tr: Transcript, style: str) -> NoteDoc:
        from openai import OpenAI

        from bilinote.config import resolve_llm_api_key

        api_key = resolve_llm_api_key(self.config)
        if not api_key:
            raise RuntimeError("no key")

        base_url = self.config.notes.base_url
        model = self.config.notes.model
        client = OpenAI(api_key=api_key, base_url=base_url)
        style_desc = STYLES.get(style, STYLES["structured"])

        chunks = self._chunk(tr.full_text)
        partials: list[str] = []
        for i, ch in enumerate(chunks):
            prompt = (
                f"你是学习笔记助手。根据视频文稿整理笔记。\n"
                f"风格: {style_desc}\n"
                f"要求: 只根据文稿，不编造；中文输出；保留关键术语。\n"
                f"视频标题: {title}\n"
                f"文稿分段 ({i+1}/{len(chunks)}):\n{ch}\n"
            )
            if len(chunks) > 1:
                prompt += "\n请先输出本段的要点摘要。"
            else:
                prompt += "\n请输出完整 Markdown 笔记。"

            resp = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": "你是严谨的中文学习笔记助手。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.3,
                max_tokens=4096,
            )
            text = self._extract_message_text(resp.choices[0].message)
            if not text.strip():
                raise RuntimeError("LLM 返回空内容")
            partials.append(text)

        if len(partials) == 1:
            content = partials[0]
        else:
            merge_prompt = (
                f"将以下分段笔记合并为一篇完整 Markdown（风格: {style_desc}）。\n"
                f"标题: {title}\n\n" + "\n\n---\n\n".join(partials)
            )
            resp = client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": merge_prompt}],
                temperature=0.2,
                max_tokens=4096,
            )
            content = self._extract_message_text(resp.choices[0].message) or "\n\n".join(
                partials
            )

        key_points = re.findall(r"^[-*]\s+(.+)$", content, re.M)[:10]
        return NoteDoc(
            bvid=tr.bvid,
            title=title,
            style=style,
            content_md=content,
            key_points=key_points,
            created_at=utcnow(),
        )

    def organize(self, bvid: str, style: Optional[str] = None) -> NoteDoc:
        style = style or self.config.notes.default_style
        tr = self._load_transcript(bvid)
        meta = self.warehouse.get(bvid)
        title = (meta.title if meta else "") or bvid

        try:
            note = self._llm(title, tr, style)
        except Exception:
            note = self._rule_based(title, tr, style)

        path = self.notes_dir / f"{bvid}.md"
        path.write_text(note.content_md, encoding="utf-8")
        summary = note.key_points[0] if note.key_points else note.content_md[:120]
        self.warehouse.set_note(bvid, str(path), summary=summary)
        return note
