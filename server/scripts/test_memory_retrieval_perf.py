from __future__ import annotations

import argparse
import statistics
import sys
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.app.core_tool.core.tinydb_util import DatabaseManager
from server.app.core_tool.knowledge_agent.agent import KnowledgeAgent, MemoryQueryPlan


SUBJECTS = ("用户", "项目A", "角色助手", "长期任务", "远程主机")
PREDICATES = ("早餐偏好", "工作节奏", "文档约束", "开发计划", "资料来源", "工具限制")
VALUES = (
    "早餐喝拿铁并避免空腹美式",
    "喜欢先整理资料再拆分任务",
    "文档只保留核心内容",
    "需要按功能模块拆分",
    "优先使用本地资料库",
    "外部智能体负责具体执行",
)
ROLES = ("preference", "routine", "constraint", "plan", "resource")


def build_fact(index: int, now: datetime) -> dict[str, Any]:
    subject = SUBJECTS[index % len(SUBJECTS)]
    predicate = PREDICATES[index % len(PREDICATES)]
    value = VALUES[index % len(VALUES)]
    role = ROLES[index % len(ROLES)]
    observed_at = (now - timedelta(days=index % 45)).isoformat()
    fact_type = "plan" if role == "plan" else "fact"
    return {
        "subject": subject,
        "predicate": f"{predicate}-{index % 200}",
        "value": value,
        "text": f"{subject}的{predicate}是{value}，样例编号{index}",
        "fact_type": fact_type,
        "memory_role": role,
        "stability": "active" if fact_type == "plan" else "stable",
        "state": "proposed",
        "entity_refs": [subject, predicate],
        "observed_at": observed_at,
    }


def percentile(values: list[float], ratio: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(round((len(ordered) - 1) * ratio)))
    return ordered[idx]


def time_call(label: str, func) -> tuple[Any, float]:
    started = time.perf_counter()
    result = func()
    elapsed_ms = (time.perf_counter() - started) * 1000
    print(f"{label}: {elapsed_ms:.2f}ms")
    return result, elapsed_ms


def run_case(rows: int, queries: list[str], rounds: int) -> None:
    temp_db_name = f"test_memory_perf_{uuid.uuid4().hex}.json"
    temp_db = DatabaseManager(db_file=temp_db_name, vector_sync_enabled=False)
    agent = KnowledgeAgent()
    now = datetime.now()
    try:
        _, seed_ms = time_call(
            f"seed semantic facts rows={rows}",
            lambda: [temp_db.upsert_semantic_fact(build_fact(i, now)) for i in range(rows)],
        )

        query_times: list[float] = []
        packet_times: list[float] = []
        last_result: list[dict[str, Any]] = []
        for _ in range(rounds):
            for query in queries:
                result, query_ms = time_call(
                    f"query '{query}'",
                    lambda query=query: temp_db.query_semantic_facts(query, top_k=8),
                )
                query_times.append(query_ms)
                last_result = result
                _, packet_ms = time_call(
                    "build memory_packet",
                    lambda result=result: agent._build_memory_packet(
                        [
                            {
                                "source_layer": "semantic",
                                "item_type": row.get("fact_type") or "fact",
                                "text": row.get("text") or "",
                                "structured_data": row,
                                "score": row.get("score") or 0.0,
                            }
                            for row in result
                        ],
                        plan=MemoryQueryPlan(intent="general_chat"),
                    ),
                )
                packet_times.append(packet_ms)

        print("")
        print("summary:")
        print(f"rows={rows}")
        print(f"seed_ms={seed_ms:.2f}")
        print(f"query_count={len(query_times)}")
        print(f"query_avg_ms={statistics.mean(query_times):.2f}")
        print(f"query_p95_ms={percentile(query_times, 0.95):.2f}")
        print(f"packet_avg_ms={statistics.mean(packet_times):.2f}")
        print(f"last_results={len(last_result)}")
        if last_result:
            top = last_result[0]
            print(f"top_score={float(top.get('score') or 0.0):.4f}")
            print(f"top_text={str(top.get('text') or '')[:120]}")
    finally:
        try:
            temp_db.db.close()
        except Exception:
            pass
        db_path = Path(temp_db.db_file)
        if db_path.exists():
            db_path.unlink()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run synthetic memory retrieval diagnostics without touching real graphbase data."
    )
    parser.add_argument("--rows", type=int, default=300)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument(
        "--query",
        action="append",
        dest="queries",
        default=None,
        help="Query text. Can be passed multiple times.",
    )
    args = parser.parse_args()

    queries = args.queries or [
        "早餐偏好 空腹 美式",
        "文档约束 核心内容",
        "外部智能体 执行 资料",
    ]
    run_case(max(1, args.rows), queries, max(1, args.rounds))


if __name__ == "__main__":
    main()
