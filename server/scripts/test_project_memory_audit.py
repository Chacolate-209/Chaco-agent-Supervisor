from __future__ import annotations

import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import server.app.core_tool.project_memory.service as service_module
from server.app.core_tool.project_memory.service import ProjectMemoryService


def main() -> None:
    service_module._project_capture_enabled = lambda _cid: True
    with tempfile.TemporaryDirectory() as folder:
        service = ProjectMemoryService(Path(folder) / "project-memory.db")
        target = {
            "title": "交付验收报告",
            "functional_scope": "客户交付",
            "user_goal": "周五前交付验收报告",
            "requirements": ["报告需包含验收项"],
            "success_criteria": ["目录页码一致"],
            "constraints": [],
            "artifacts": ["report.pdf"],
            "task_dir": folder,
        }
        failing = {
            "status": "needs_fix",
            "summary": "目录页码不一致",
            "audit_id": "audit-1",
            "checklist": [{"criterion": "目录页码一致", "result": "fail", "evidence": "report.pdf:3"}],
            "issues": [{
                "severity": "high",
                "problem": "目录页码与正文不一致",
                "fix": "导出后重建目录并核对页码",
                "evidence": "report.pdf:3",
            }],
        }
        recorded = service.record_audit_result(
            conversation_id="conv-audit",
            package_id="pkg-1",
            audit=failing,
            target=target,
        )
        assert recorded["recorded"] is True

        graph = service.graph("conv-audit")
        assert len(graph["nodes"]) == 1
        node = graph["nodes"][0]
        assert node["node_type"] == "risk"
        assert node["review_status"] == "candidate"
        assert node["metadata"]["source"] == "audit"
        assert node["metadata"]["recommended_practice"] == "导出后重建目录并核对页码"
        assert service.functional_index()["domains"][0]["card_count"] == 0

        passing = {
            "status": "pass",
            "summary": "已修复",
            "audit_id": "audit-2",
            "checklist": [{"criterion": "目录页码一致", "result": "pass", "evidence": "report.pdf:3"}],
            "issues": [],
        }
        service.record_audit_result(
            conversation_id="conv-audit",
            package_id="pkg-1",
            audit=passing,
            target=target,
        )
        graph = service.graph("conv-audit")
        assert graph["nodes"][0]["review_status"] == "kept"
        assert graph["nodes"][0]["metadata"]["verification_status"] == "verified_fixed"
        assert service.functional_index()["domains"][0]["card_count"] == 1
        related = service.retrieve_related_task_experience("目录页码", exclude_task_id="new-task")
        assert related and related[0]["experience_card"]["recommended_practice"] == "导出后重建目录并核对页码"

        low = {
            "status": "needs_fix",
            "summary": "轻微格式问题",
            "audit_id": "audit-3",
            "checklist": [{"criterion": "字体统一", "result": "fail", "evidence": "report.pdf:1"}],
            "issues": [{"severity": "low", "problem": "某页字体不统一", "fix": "统一字体", "evidence": "report.pdf:1"}],
        }
        service.record_audit_result(
            conversation_id="conv-audit",
            package_id="pkg-1",
            audit=low,
            target=target,
        )
        assert len(service.graph("conv-audit")["nodes"]) == 1

        second = dict(failing)
        second["audit_id"] = "audit-4"
        service.record_audit_result(
            conversation_id="conv-audit",
            package_id="pkg-2",
            audit=second,
            target=target,
        )
        graph = service.graph("conv-audit")
        assert len(graph["nodes"]) == 2
        assert all(node["review_status"] == "kept" for node in graph["nodes"])
        assert service.functional_index()["domains"][0]["card_count"] == 2

    print("project memory audit node tests passed")


if __name__ == "__main__":
    main()
