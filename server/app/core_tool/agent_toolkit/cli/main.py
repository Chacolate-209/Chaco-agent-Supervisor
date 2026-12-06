import argparse
import importlib
import inspect
import json
import os
import subprocess
from pathlib import Path
from typing import Any, Iterable, Optional

from server.app.core_tool.agent_toolkit.api import run_task_sync


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2, default=str))


def _load_json_object(value: Optional[str]) -> Optional[dict]:
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    p = Path(text)
    if p.exists() and p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    return json.loads(text)


def _fallback_search(pattern: str, path: str) -> int:
    root = Path(path)
    if not root.exists():
        print(f"Path not found: {path}")
        return 2

    matched = 0
    for file in root.rglob("*"):
        if not file.is_file():
            continue
        try:
            text = file.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for idx, line in enumerate(text.splitlines(), start=1):
            if pattern in line:
                print(f"{file}:{idx}:{line}")
                matched += 1
    return 0 if matched else 1


def cmd_search(args: argparse.Namespace) -> int:
    cmd = ["rg", "-n", args.pattern, args.path]
    if args.glob:
        cmd.extend(["-g", args.glob])

    try:
        result = subprocess.run(
            cmd,
            text=True,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
        if result.stdout:
            print(result.stdout, end="")
        if result.stderr and result.returncode not in (0, 1):
            print(result.stderr, end="")
        return result.returncode
    except FileNotFoundError:
        return _fallback_search(args.pattern, args.path)


def cmd_read(args: argparse.Namespace) -> int:
    p = Path(args.path)
    if not p.exists() or not p.is_file():
        print(f"File not found: {args.path}")
        return 2

    lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    start = max(args.start, 1)
    end = args.end if args.end and args.end >= start else len(lines)
    end = min(end, len(lines))

    for idx in range(start, end + 1):
        print(f"{idx:>6} | {lines[idx - 1]}")
    return 0


def cmd_shell(args: argparse.Namespace) -> int:
    result = subprocess.run(
        args.command,
        shell=True,
        cwd=args.work_dir,
        text=True,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.stdout:
        print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="")
    return result.returncode


def _load_adapter(path: str) -> Any:
    module_name, attr_name = path.split(":", 1)
    module = importlib.import_module(module_name)
    adapter = getattr(module, attr_name)
    if inspect.isclass(adapter):
        return adapter()
    if callable(adapter) and not hasattr(adapter, "generate"):
        return adapter()
    return adapter


def cmd_agent_run(args: argparse.Namespace) -> int:
    llm = _load_adapter(args.llm_adapter)
    rollback_to: Any = args.rollback_to
    if isinstance(rollback_to, str) and rollback_to.lstrip("-").isdigit():
        rollback_to = int(rollback_to)
    chart_cfg = _load_json_object(args.chart_generator_config)
    image_cfg = _load_json_object(args.image_generator_config)
    video_cfg = _load_json_object(args.video_generator_config)
    allowed_tool_keys = ["file_system---*", "shell---execute_single"]
    if not args.disable_cli:
        allowed_tool_keys.append("cli---*")
    if args.enable_chart_generator_tool:
        allowed_tool_keys.append("chart_generator---*")
    if args.enable_image_generator_tool:
        allowed_tool_keys.append("image_generator---*")
    if args.enable_video_generator_tool:
        allowed_tool_keys.append("video_generator---*")
    data = run_task_sync(
        task=args.query,
        llm=llm,
        context={
            "skills": args.skills,
            "work_dir": args.work_dir,
            "use_sandbox": args.use_sandbox,
            "mcp_config": {"mcpServers": {}},
            "task_id": args.task_id,
            "resume": args.resume,
            "rollback_to": rollback_to,
            "max_chat_round": args.max_round,
            "allowed_tool_keys": allowed_tool_keys,
            "chart_generator_config": chart_cfg,
            "image_generator_config": image_cfg,
            "video_generator_config": video_cfg,
            "task_state_dir": args.state_dir,
        },
    )
    _print_json(data)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent-toolkit",
        description="Standalone toolkit module (skill + cli utils).",
    )
    sub = parser.add_subparsers(dest="command")

    p_search = sub.add_parser("search", help="Text search via rg (fallback builtin search)")
    p_search.add_argument("pattern", type=str)
    p_search.add_argument("path", nargs="?", default=".")
    p_search.add_argument("--glob", dest="glob", default=None)
    p_search.set_defaults(func=cmd_search)

    p_read = sub.add_parser("read", help="Read file with line numbers")
    p_read.add_argument("path", type=str)
    p_read.add_argument("--start", type=int, default=1)
    p_read.add_argument("--end", type=int, default=0)
    p_read.set_defaults(func=cmd_read)

    p_shell = sub.add_parser("shell", help="Execute shell command")
    p_shell.add_argument("command", type=str)
    p_shell.add_argument("--work-dir", default=os.getcwd())
    p_shell.set_defaults(func=cmd_shell)

    p_agent_run = sub.add_parser("agent-run", help="Run llm main loop with cli/skill tools")
    p_agent_run.add_argument("--llm-adapter", required=True, help="module:object providing generate(messages=..., tools=...)")
    p_agent_run.add_argument("--query", required=True)
    p_agent_run.add_argument("--skills", nargs="*", default=[])
    p_agent_run.add_argument("--work-dir", default=None)
    p_agent_run.add_argument("--use-sandbox", action="store_true")
    p_agent_run.add_argument("--task-id", default=None)
    p_agent_run.add_argument("--resume", action="store_true")
    p_agent_run.add_argument("--rollback-to", default=None, help="checkpoint id or index")
    p_agent_run.add_argument("--max-round", type=int, default=20)
    p_agent_run.add_argument("--state-dir", default=None)
    p_agent_run.add_argument("--disable-cli", action="store_true")
    p_agent_run.add_argument("--enable-chart-generator-tool", action="store_true")
    p_agent_run.add_argument("--enable-image-generator-tool", action="store_true")
    p_agent_run.add_argument("--enable-video-generator-tool", action="store_true")
    p_agent_run.add_argument(
        "--chart-generator-config",
        default=None,
        help="JSON string or JSON file path for chart generator config",
    )
    p_agent_run.add_argument(
        "--image-generator-config",
        default=None,
        help="JSON string or JSON file path for image generator config",
    )
    p_agent_run.add_argument(
        "--video-generator-config",
        default=None,
        help="JSON string or JSON file path for video generator config",
    )
    p_agent_run.set_defaults(func=cmd_agent_run)

    return parser


def run_cli(argv: Optional[Iterable[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if not hasattr(args, "func"):
        parser.print_help()
        return 1
    return int(args.func(args))
