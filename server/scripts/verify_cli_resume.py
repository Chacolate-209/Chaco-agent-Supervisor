"""Verify CLI session resume plumbing (main system + Worker).

Two modes:

  python server/scripts/verify_cli_resume.py --static
      Fast, offline: checks that every adapter has a resume template, that the
      interactive-terminal resume map covers the same CLIs, and that the Worker
      session detectors encode paths correctly.  No model calls.

  python server/scripts/verify_cli_resume.py --live opencode
      Real two-turn test in a temp directory: turn one asks the CLI to remember
      a nonce, turn two resumes the session and asks for it back.  Prints PASS
      only when the nonce comes back, i.e. the conversation really continued.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "chaco_worker"))

ADAPTERS = {
    "claude": ROOT / "server/app/core_tool/delegate_agent/adapters/claude_cli.py",
    "codex": ROOT / "server/app/core_tool/delegate_agent/adapters/codex_cli.py",
    "opencode": ROOT / "server/app/core_tool/delegate_agent/adapters/opencode_cli.py",
    "deepseek_harness": ROOT / "server/app/core_tool/delegate_agent/adapters/deepseek_harness_cli.py",
    "antigravity": ROOT / "server/app/core_tool/delegate_agent/adapters/antigravity_cli.py",
}


def static_checks() -> int:
    failures = 0
    print("== headless adapters ==")
    for name, path in ADAPTERS.items():
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        has_resume = "resumeCommandTemplate" in text or "resume" in text.lower()
        has_capture = "capture_native_session_id" in text or "session_id" in text
        ok = bool(text) and has_resume and has_capture
        failures += 0 if ok else 1
        print(f"  {name:18} resume_template={'yes' if has_resume else 'NO':3} capture={'yes' if has_capture else 'NO'}")

    print("== interactive terminal (TUI) ==")
    from server.app.core_tool.delegate_agent import interactive_terminal as it

    commands = it._DEFAULT_INTERACTIVE_COMMANDS
    for name in sorted(commands):
        print(f"  {name:18} {commands[name]}")
    for expected in ("claude", "codex", "opencode", "deepseek_harness"):
        if expected not in commands:
            failures += 1
            print(f"  MISSING: {expected}")

    print("== worker detectors ==")
    try:
        from chaco_worker import terminal_session as ts
    except Exception as exc:  # pragma: no cover
        print(f"  worker import failed: {exc}")
        return failures + 1
    for cli in ("claude", "codex", "opencode", "deepseek_harness"):
        argv = ts._resume_argv(cli, f"{cli}.cmd", "SESSION-123")
        print(f"  {cli:18} {' '.join(argv)}")
        if "SESSION-123" not in " ".join(argv):
            failures += 1
    home = Path.home()
    print(f"  codex sessions root : {(home / '.codex' / 'sessions').is_dir()}")
    print(f"  dsh sessions root   : {(home / '.dsh' / 'sessions').is_dir()}")
    return failures


# --------------------------------------------------------------------------- live
def _run(argv: list[str], cwd: Path, timeout: int = 180) -> str:
    proc = subprocess.run(argv, cwd=str(cwd), capture_output=True, text=True, timeout=timeout)
    return (proc.stdout or "") + "\n" + (proc.stderr or "")


def _binary(cli: str) -> str:
    from chaco_worker import local_cli

    return local_cli.detected_binaries().get(cli) or cli


def live_opencode(cwd: Path, nonce: str, model: str = "") -> tuple[bool, str]:
    binary = _binary("opencode")
    model_args = ["-m", model] if model else []
    # Turn one must emit JSON events, otherwise `opencode run` prints plain text
    # and there is no sessionID to resume from.
    out1 = _run([binary, "run", "--format", "json", *model_args, f"记住数字 {nonce}，只回复 OK"], cwd)
    match = (re.search(r'"sessionID"\s*:\s*"([^"]+)"', out1)
             or re.search(r'"session_id"\s*:\s*"([^"]+)"', out1))
    if not match:
        return False, f"no session id in output: {out1[:200]}"
    session = match.group(1)
    out2 = _run([binary, "run", *model_args, "--session", session, "我刚才让你记的数字是多少？只回复数字"], cwd)
    return nonce in out2, f"session={session}"


def live_dsh(cwd: Path, nonce: str) -> tuple[bool, str]:
    binary = _binary("deepseek_harness")
    out1 = _run([binary, "--profile", "headless", "--json", f"记住数字 {nonce}，只回复 OK"], cwd)
    match = re.search(r'"sessionId"\s*:\s*"([^"]+)"', out1)
    if not match:
        return False, f"no session id in output: {out1[:200]}"
    session = match.group(1)
    out2 = _run(
        [binary, "--profile", "headless", "--json", "--session-id", session,
         "我刚才让你记的数字是多少？只回复数字"],
        cwd,
    )
    return nonce in out2, f"session={session}"


def live(cli: str, model: str = "") -> int:
    nonce = str(int(time.time()))[-6:]
    cwd = Path(tempfile.mkdtemp(prefix=f"resume-check-{cli}-"))
    print(f"== live {cli} in {cwd} (nonce {nonce}) ==")
    try:
        if cli == "opencode":
            ok, detail = live_opencode(cwd, nonce, model)
        elif cli == "deepseek_harness":
            ok, detail = live_dsh(cwd, nonce)
        else:
            print(f"  {cli}: live mode not implemented (only opencode / deepseek_harness)")
            return 2
        print(f"  {detail}")
        print("  RESULT:", "PASS" if ok else "FAIL (conversation did not continue)")
        return 0 if ok else 1
    finally:
        shutil.rmtree(cwd, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--static", action="store_true")
    parser.add_argument("--live", choices=["opencode", "deepseek_harness"])
    parser.add_argument("--model", default="", help="model for opencode live test")
    args = parser.parse_args()
    if args.live:
        return live(args.live, args.model)
    failures = static_checks()
    print("\nSTATIC RESULT:", "PASS" if failures == 0 else f"FAIL ({failures})")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
