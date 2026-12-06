from __future__ import annotations

import asyncio
from typing import Any, Dict, Optional

from server.app.core_tool.core.task_io import (
    BlockArtifact,
    TaskArtifacts,
    TaskLineage,
    TaskOut,
    build_task_in,
    ensure_task_in,
    record_task_out,
    render_context_items,
    task_out_to_response,
)
from server.app.extend_util.browser.Browser_use import BrowserUse


class BrowserUseAgent:
    def __init__(
        self,
        *,
        headless: bool = False,
        browser_type: str = "chromium",
        max_steps: int = 10,
    ) -> None:
        self.headless = headless
        self.browser_type = browser_type
        self.max_steps = max_steps

    def run(
        self,
        task: Dict[str, Any],
        data_manager: Optional[Any] = None,
        data_lock: Optional[Any] = None,
    ) -> Dict[str, Any]:
        prepared = self._prepare_task(task, data_manager=data_manager)
        if isinstance(prepared.get("error"), str) and prepared["error"]:
            return {"status": "error", "message": prepared["error"]}
        result = self._run_async(
            instruction=str(prepared["instruction"]),
            headless=bool(prepared["headless"]),
            browser_type=str(prepared["browser_type"]),
            max_steps=int(prepared["max_steps"]),
            browser_options=prepared["browser_options"],
            llm_provider=prepared["llm_provider"],
            llm_model=prepared["llm_model"],
            llm_extra=prepared["llm_extra"],
        )
        return self._finalize_result(
            result=result,
            packet=prepared["packet"],
            data_manager=data_manager,
            data_lock=data_lock,
        )

    async def arun(
        self,
        task: Dict[str, Any],
        data_manager: Optional[Any] = None,
        data_lock: Optional[Any] = None,
    ) -> Dict[str, Any]:
        prepared = self._prepare_task(task, data_manager=data_manager)
        if isinstance(prepared.get("error"), str) and prepared["error"]:
            return {"status": "error", "message": prepared["error"]}

        result = await self._run_coroutine(
            instruction=str(prepared["instruction"]),
            headless=bool(prepared["headless"]),
            browser_type=str(prepared["browser_type"]),
            max_steps=int(prepared["max_steps"]),
            browser_options=prepared["browser_options"],
            llm_provider=prepared["llm_provider"],
            llm_model=prepared["llm_model"],
            llm_extra=prepared["llm_extra"],
        )
        return self._finalize_result(
            result=result,
            packet=prepared["packet"],
            data_manager=data_manager,
            data_lock=data_lock,
        )

    def _prepare_task(self, task: Dict[str, Any], *, data_manager: Optional[Any]) -> Dict[str, Any]:
        raw_packet = task.get("task_input")
        if raw_packet is not None:
            packet = ensure_task_in(raw_packet)
        elif any(key in task for key in ("route", "context", "capability", "constraints", "runtime_context")):
            packet = ensure_task_in(task)
        else:
            packet = build_task_in(
                route="web_use",
                query=(
                    task.get("task")
                    or task.get("instruction")
                    or task.get("query")
                    or task.get("message")
                    or ""
                ),
                data_manager=data_manager,
                source_block_ids=task.get("source_block_ids") or [],
                block_consumption="full",
                file_names=task.get("file_names"),
                module_args={
                    "headless": task.get("headless"),
                    "browser_type": task.get("browser_type"),
                    "browser_options": task.get("browser_options"),
                    "llm_provider": task.get("llm_provider"),
                    "llm_model": task.get("llm_model"),
                    "llm_extra": task.get("llm_extra"),
                },
                constraints={
                    "max_steps": task.get("max_steps"),
                    "network_enabled": True,
                },
                meta={"route": "web_use"},
            )

        instruction = str(packet.query or "").strip()
        if not instruction:
            return {"error": "Missing task instruction."}

        context_text = render_context_items(
            packet.context.items,
            file_names=packet.context.file_names,
            max_chars=2500,
            include_content=True,
        )
        if context_text:
            instruction = f"{instruction}\n\nContext:\n{context_text}"

        module_args = dict(packet.module_args or {})
        max_steps = packet.constraints.max_steps
        if max_steps is None:
            try:
                max_steps = int(module_args.get("max_steps") or self.max_steps)
            except Exception:
                max_steps = self.max_steps

        return {
            "error": "",
            "packet": packet,
            "instruction": instruction,
            "headless": bool(module_args.get("headless", self.headless)),
            "browser_type": module_args.get("browser_type", self.browser_type),
            "max_steps": int(max_steps or self.max_steps),
            "browser_options": module_args.get("browser_options") if isinstance(module_args.get("browser_options"), dict) else {},
            "llm_provider": module_args.get("llm_provider"),
            "llm_model": module_args.get("llm_model"),
            "llm_extra": module_args.get("llm_extra") if isinstance(module_args.get("llm_extra"), dict) else {},
        }

    def _finalize_result(
        self,
        *,
        result: Dict[str, Any],
        packet: Any,
        data_manager: Optional[Any],
        data_lock: Optional[Any],
    ) -> Dict[str, Any]:
        result_text = ""
        if isinstance(result, dict):
            result_text = str(result.get("content") or "").strip()
        success = bool(result.get("success")) if isinstance(result, dict) else False
        task_out = TaskOut(
            success=success,
            summary=result_text or ("Browser automation completed." if success else "Browser automation failed."),
            output_text=result_text or ("Browser automation completed." if success else "Browser automation failed."),
            source="web_use",
            steps=[],
            artifacts=TaskArtifacts(
                structured_data={
                    "task_id": packet.task_id,
                    "task_status": "success" if success else "error",
                    "browser_result": result,
                },
                block_payloads=[
                    BlockArtifact(
                        data=result,
                        data_type="browser_use.result",
                        source="browser_use.agent",
                        metadata={
                            "task_id": packet.task_id,
                            "instruction": packet.query,
                        },
                    )
                ]
                + (
                    [
                        BlockArtifact(
                            data=result.get("think_cache"),
                            data_type="browser_use.steps",
                            source="browser_use.agent",
                            metadata={
                                "task_id": packet.task_id,
                                "instruction": packet.query,
                            },
                        )
                    ]
                    if isinstance(result, dict) and result.get("think_cache")
                    else []
                ),
            ),
            lineage=TaskLineage(
                input_block_ids=list(packet.context.source_block_ids),
                consumed_block_ids=list(packet.context.source_block_ids),
                derived_from_block_ids=list(packet.context.source_block_ids),
            ),
            meta={"route": packet.route or "web_use"},
        )
        task_out = record_task_out(task_out, data_manager=data_manager, data_lock=data_lock)
        response = task_out_to_response(task_out)
        return {
            "success": task_out.success,
            "source": "web_use",
            "steps": [],
            "status": "success" if task_out.success else "error",
            "task_id": packet.task_id,
            "message": response.get("message"),
            "result": response.get("result"),
            "task_out": task_out.to_dict(),
        }

    def _run_async(
        self,
        instruction: str,
        headless: bool,
        browser_type: str,
        max_steps: int,
        browser_options: Optional[Dict[str, Any]] = None,
        llm_provider: Optional[str] = None,
        llm_model: Optional[str] = None,
        llm_extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return asyncio.run(
            self._run_coroutine(
                instruction=instruction,
                headless=headless,
                browser_type=browser_type,
                max_steps=max_steps,
                browser_options=browser_options,
                llm_provider=llm_provider,
                llm_model=llm_model,
                llm_extra=llm_extra,
            )
        )

    async def _run_coroutine(
        self,
        instruction: str,
        headless: bool,
        browser_type: str,
        max_steps: int,
        browser_options: Optional[Dict[str, Any]] = None,
        llm_provider: Optional[str] = None,
        llm_model: Optional[str] = None,
        llm_extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        options = dict(browser_options or {})
        options.setdefault("headless", headless)
        options.setdefault("browser_type", browser_type)

        browser_use = BrowserUse(
            headless=headless,
            browser_type=browser_type,
            browser_options=options,
            llm_provider=str(llm_provider or "").strip() or None,
            llm_model=str(llm_model or "").strip() or None,
            llm_extra=dict(llm_extra or {}),
        )
        started = await browser_use.start_browser()
        if not started:
            return {
                "success": False,
                "content": browser_use.last_error or "Failed to start browser.",
                "think_cache": browser_use.think_cache,
            }
        try:
            return await browser_use.automate_task(instruction, max_steps=max_steps)
        finally:
            await browser_use.close_browser()

    @staticmethod
    def _add_block(
        data_manager: Optional[Any],
        data_lock: Optional[Any],
        *,
        data: Any,
        data_type: str,
        source: str,
        metadata: Dict[str, Any],
    ) -> Optional[int]:
        if data_manager is None:
            return None
        if data_lock is not None:
            with data_lock:
                return data_manager.add_data(
                    data=data,
                    data_type=data_type,
                    source=source,
                    metadata=metadata,
                )
        return data_manager.add_data(
            data=data,
            data_type=data_type,
            source=source,
            metadata=metadata,
        )
