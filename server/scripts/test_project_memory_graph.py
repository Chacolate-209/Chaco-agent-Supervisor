from __future__ import annotations

import sys
import tempfile
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.project_memory.service import ProjectMemoryService, _domain_similarity


def main() -> None:
    markdown_report = ProjectMemoryService._parse_report_text(
        "## Key Decisions\n- 统一由任务包记录交付\n\n## Reusable Lessons\n- 结束前核对实际文件"
    )
    assert markdown_report["key_decisions"] == ["统一由任务包记录交付"]
    assert markdown_report["reusable_lessons"] == ["结束前核对实际文件"]
    chinese_report = ProjectMemoryService._parse_report_text(
        "## 关键决策\n- 采用稳定任务包，因为续接时必须保留完整目标，影响是增量轮次不再覆盖合同"
        "\n\n## 风险修正\n- 当 CLI 会话失效时会阻断续接；应清除失效会话并重新绑定"
    )
    assert len(chinese_report["key_decisions"]) == 1
    assert len(chinese_report["risks_or_unresolved_issues"]) == 1
    assert _domain_similarity(
        "基于真实代码、文档与测试数据的学术汇报材料制作（英文 PPT 与配套演讲稿）",
        "基于真实代码与测试数据的英文学术汇报材料制作（幻灯片、讲稿、来源说明）",
    ) >= 0.62
    assert _domain_similarity(
        "项目交付与验收管理",
        "医疗 AI 需求理解、咨询与分工",
    ) < 0.62
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        notes = root / "work_notes.md"
        notes.write_text(
            "# 项目节点候选\n\n"
            "## 关键决策\n- 采用稳定任务包，因为续接时必须保留完整目标，影响是增量轮次不再覆盖合同\n\n"
            "## 已验证做法\n- 每轮结束保存结果；专项测试已验证恢复后仍可读取；适用于多轮任务\n\n"
            "## 用户反馈\n- 用户明确要求项目任务续接时沿用原任务包；适用于同一主管会话\n\n"
            "## 工作心得\n- 已完成\n\n"
            "## 风险修正\n- CLI 会话失效会阻断续接；应清除旧会话并重新绑定\n\n"
            "## 后续事项\n- 补做真实 CLI 端到端验证；环境凭据可用后执行\n\n"
            "## 重要交付\n- C:/result/report.md：后续验收使用的结果报告\n",
            encoding="utf-8",
        )
        service = ProjectMemoryService(root / "project-memory.db")
        record = {
            "conversation_id": "conv-project-test",
            "task_id": "task-1",
            "title": "整理项目交付",
            "user_goal": "完成可验收交付",
            "status": "completed",
            "agent_slot_id": "codex",
            "thread_id": "thread-1",
            "created_at": "2026-10-28T08:00:00Z",
            "updated_at": "2026-10-28T09:00:00Z",
            "confirmed_task_package": {
                "title": "整理项目交付",
                "user_goal": "完成可验收交付",
                "functional_scope": "项目交付与验收管理",
            },
            "disk": {"work_notes_path": str(notes)},
            "artifacts": {},
        }
        result = {
            "success": True,
            "result": {
                "report": {
                    "task_summary": "已完成",
                    "key_decisions": ["代码与说明文档使用同一交付批次"],
                    "effective_practices": ["构建后渲染检查确认最终版式"],
                    "innovations": ["把验收证据与交付物建立直接索引"],
                    "user_preference_signals": ["用户明确要求后续项目同步维护文档"],
                    "reusable_lessons": ["最终答复前统一核对链接与路径"],
                },
                "execution_digest": {
                    "schema_version": 1,
                    "dispatch": {"selection_basis": "任务需要可验证交付"},
                    "outcome": {"success": True, "summary": "已完成并通过渲染检查"},
                },
            },
        }
        service.sync_task_record(record, result=result)
        service.sync_task_record(record, result=result)
        graph = service.graph("conv-project-test")
        assert len(graph["tasks"]) == 1, graph
        assert len(graph["nodes"]) == 11, graph
        assert {item["node_type"] for item in graph["nodes"]} == {
            "decision", "effective_practice", "innovation", "user_preference", "work_lesson",
            "risk", "followup", "artifact",
        }
        assert not any(item["content"] == "已完成" for item in graph["nodes"])
        assert all(item["review_status"] == "kept" for item in graph["nodes"])
        assert graph["tasks"][0]["report"]["execution_digest"]["outcome"]["success"] is True
        assert graph["tasks"][0]["functional_domains"][0]["label"] == "项目交付与验收管理"
        assert graph["functional_domains"][0]["task_id"] == "task-1"
        index_before_review = service.functional_index()
        assert index_before_review["count"] == 1
        assert index_before_review["domains"][0]["label"] == "项目交付与验收管理"
        assert index_before_review["domains"][0]["card_count"] > 0
        target = next(item for item in graph["nodes"] if "代码与说明文档" in item["content"])
        related = service.retrieve_related_task_experience("代码与说明文档", exclude_task_id="new-task")
        assert related and related[0]["node_id"] == target["node_id"]
        card = related[0]["experience_card"]
        assert card["domain_label"] == "项目交付与验收管理"
        assert len(card["title"]) <= 40
        assert len(card["applicable_when"]) <= 80
        assert len(card["recommended_practice"]) <= 180
        assert len(card["risk_boundary"]) <= 80
        assert len(card["evidence"]) <= 120
        domain_detail = service.functional_domain(card["domain_id"])
        assert len(domain_detail["tasks"]) == 1
        assert len(domain_detail["cards"]) >= 1
        other_record = {
            **record,
            "conversation_id": "conv-other-project",
            "task_id": "task-2",
            "title": "其他项目的交付整理",
            "user_goal": "完成另一份可验收交付",
            "confirmed_task_package": {
                "title": "其他项目的交付整理",
                "user_goal": "完成另一份可验收交付",
                "functional_scope": "项目交付与验收管理",
                "constraints": ["使用另一套项目资料"],
            },
        }
        other_result = {
            "success": True,
            "result": {"report": {"key_decisions": ["代码与说明文档使用同一交付批次"]}},
        }
        service.sync_task_record(other_record, result=other_result)
        other_target = next(item for item in service.graph("conv-other-project")["nodes"] if "代码与说明文档" in item["content"])
        with service._connection() as conn:  # type: ignore[attr-defined]
            support_rows = conn.execute(
                "SELECT support_count FROM experience_cards WHERE task_id IN ('task-1','task-2') AND card_kind='decision'"
            ).fetchall()
        assert support_rows and all(row["support_count"] == 2 for row in support_rows), support_rows
        ranked = service.retrieve_related_task_experience(
            "代码与说明文档",
            exclude_task_id="new-task",
            project_id="conv-project-test",
            project_profile=record["confirmed_task_package"],
        )
        # Cross-project/other-task cards are preferred over current-project
        # history; current-project decisions/risks are delivered as guardrails.
        assert ranked[0]["experience_scope"] == "cross_project"
        assert ranked[0]["project_id"] == "conv-other-project"
        # The current project's decision is already a guardrail, so its card
        # must not be repeated as experience.
        assert all(item["node_id"] != target["node_id"] for item in ranked)
        excluded = service.retrieve_related_task_experience("代码与说明文档", exclude_task_id="task-1")
        assert excluded and all(item["task_id"] != "task-1" for item in excluded)
        promoted = []
        expired = []
        service._promote_memory = lambda node: promoted.append(node["node_id"]) or "123"  # type: ignore[method-assign]
        service._expire_memory = lambda memory_id: expired.append(memory_id)  # type: ignore[method-assign]
        reviewed = service.review_node(target["node_id"], {"action": "promote"})
        assert reviewed and reviewed["review_status"] == "kept" and reviewed["promoted_to_work"] == 1
        assert promoted == [target["node_id"]]
        reviewed = service.review_node(target["node_id"], {"action": "unpromote"})
        assert reviewed and reviewed["promoted_to_work"] == 0
        assert expired == ["123"]
        with service._connection() as conn:  # type: ignore[attr-defined]
            conn.execute(
                "INSERT INTO nodes(node_id,source_key,project_id,task_id,node_type,title,content,review_status,promoted_to_work,promoted_memory_id,evidence,metadata_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("node-followup", "followup", "conv-project-test", "task-1", "followup", "继续验证", "继续验证", "candidate", 0, "", "", "{}", "2026-10-28T09:00:00Z", "2026-10-28T09:00:00Z"),
            )
        try:
            service.review_node("node-followup", {"action": "promote"})
            raise AssertionError("followup should not be promotable")
        except ValueError:
            pass
        original_sync = service.sync_task_record
        service.sync_task_record = lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("temporary index outage"))  # type: ignore[method-assign]
        queued = service.sync_task_record_or_queue(record, result=result)
        assert queued["queued"] is True
        assert service.pending_sync_status(project_id="conv-project-test")["pending_count"] == 1
        service.sync_task_record = original_sync  # type: ignore[method-assign]
        retried = service.retry_pending_sync(project_id="conv-project-test")
        assert retried["synced"] == 1
        assert service.pending_sync_status(project_id="conv-project-test")["pending_count"] == 0
    print("project memory graph tests passed")


if __name__ == "__main__":
    main()
