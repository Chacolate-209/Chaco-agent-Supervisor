#!/usr/bin/env python3
"""Drive the local Intact TUI page through an existing Edge CDP target.

This is a local UI smoke helper.  It does not launch or install a browser and
reads the login password only from ``CHACO_UI_TEST_PASSWORD``.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import time
from pathlib import Path
from typing import Any

import requests
import websocket


class CdpPage:
    def __init__(self, websocket_url: str):
        self._next_id = 1
        self._socket = websocket.create_connection(
            websocket_url,
            origin="http://localhost",
            timeout=15,
            http_proxy_host=None,
        )

    def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        call_id = self._next_id
        self._next_id += 1
        self._socket.send(
            json.dumps({"id": call_id, "method": method, "params": params or {}})
        )
        while True:
            message = json.loads(self._socket.recv())
            if message.get("id") == call_id:
                if message.get("error"):
                    raise RuntimeError(str(message["error"]))
                return message.get("result") or {}

    def evaluate(self, expression: str) -> Any:
        result = self.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
            },
        )
        remote = result.get("result") or {}
        if remote.get("subtype") == "error":
            raise RuntimeError(str(remote.get("description") or "JavaScript failed"))
        return remote.get("value")

    def wait_for(self, expression: str, *, timeout: float = 15.0) -> Any:
        deadline = time.monotonic() + timeout
        last_value: Any = None
        while time.monotonic() < deadline:
            try:
                last_value = self.evaluate(expression)
                if last_value:
                    return last_value
            except Exception:
                pass
            time.sleep(0.25)
        raise TimeoutError(f"condition timed out: {expression}; last={last_value!r}")

    def screenshot(self, path: Path) -> None:
        result = self.call("Page.captureScreenshot", {"format": "png", "fromSurface": True})
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(result["data"]))


def _find_chaco_target(port: int) -> dict[str, Any]:
    session = requests.Session()
    session.trust_env = False
    targets = session.get(f"http://127.0.0.1:{port}/json/list", timeout=5).json()
    matches = [
        item
        for item in targets
        if item.get("type") == "page"
        and str(item.get("url") or "").startswith("http://127.0.0.1:5090")
    ]
    if len(matches) != 1:
        raise RuntimeError(f"expected one Chaco page, found {len(matches)}")
    return matches[0]


def _login_if_needed(page: CdpPage, password: str) -> None:
    state = page.evaluate(
        "JSON.stringify({url:location.href, inputs:document.querySelectorAll('input').length})"
    )
    parsed = json.loads(state or "{}")
    if "/login" not in str(parsed.get("url") or "") and int(parsed.get("inputs") or 0) == 0:
        return
    if not password:
        raise RuntimeError("CHACO_UI_TEST_PASSWORD is required for the login page")
    page.evaluate(
        """
        (() => {
          const input = document.querySelector('input[type="password"], input');
          if (!input) return false;
          const setter = Object.getOwnPropertyDescriptor(
            HTMLInputElement.prototype, 'value'
          ).set;
          setter.call(input, %s);
          input.dispatchEvent(new Event('input', { bubbles: true }));
          input.dispatchEvent(new Event('change', { bubbles: true }));
          const button = [...document.querySelectorAll('button')].find((node) =>
            /登录|进入/.test(node.innerText || '')
          );
          if (!button) return false;
          button.click();
          return true;
        })()
        """
        % json.dumps(password)
    )
    page.wait_for("!location.pathname.includes('/login')", timeout=20)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cdp-port", type=int, default=9223)
    parser.add_argument("--output", type=Path, default=Path(".tmp/intact-tui-ui"))
    parser.add_argument("--open-terminal", action="store_true")
    parser.add_argument("--capture-current", action="store_true")
    parser.add_argument("--label", default="terminal-current")
    parser.add_argument("--type-text", default="")
    parser.add_argument("--press-enter", action="store_true")
    parser.add_argument("--viewport", default="")
    args = parser.parse_args()

    target = _find_chaco_target(args.cdp_port)
    page = CdpPage(str(target["webSocketDebuggerUrl"]))
    page.call("Page.enable")
    page.call("Runtime.enable")
    if args.viewport:
        width_text, height_text = args.viewport.lower().split("x", 1)
        page.call(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": int(width_text),
                "height": int(height_text),
                "deviceScaleFactor": 1,
                "mobile": False,
            },
        )
    page.call("Page.bringToFront")
    _login_if_needed(page, os.getenv("CHACO_UI_TEST_PASSWORD", ""))
    if args.capture_current:
        if args.type_text or args.press_enter:
            focused = page.evaluate(
                """
                (() => {
                  const node = document.querySelector('.xterm-helper-textarea');
                  if (!node) return false;
                  node.focus();
                  return true;
                })()
                """
            )
            if not focused:
                raise RuntimeError("terminal helper textarea was not found")
            if args.type_text:
                for character in args.type_text:
                    page.call(
                        "Input.dispatchKeyEvent",
                        {
                            "type": "char",
                            "text": character,
                            "unmodifiedText": character,
                        },
                    )
            if args.press_enter:
                page.call(
                    "Input.dispatchKeyEvent",
                    {
                        "type": "keyDown",
                        "key": "Enter",
                        "code": "Enter",
                        "text": "\r",
                        "unmodifiedText": "\r",
                        "windowsVirtualKeyCode": 13,
                        "nativeVirtualKeyCode": 13,
                    },
                )
                page.call(
                    "Input.dispatchKeyEvent",
                    {
                        "type": "keyUp",
                        "key": "Enter",
                        "code": "Enter",
                        "windowsVirtualKeyCode": 13,
                        "nativeVirtualKeyCode": 13,
                    },
                )
            time.sleep(1)
        args.output.mkdir(parents=True, exist_ok=True)
        current_snapshot = page.evaluate(
            """
            JSON.stringify({
              url: location.href,
              text: document.body.innerText,
              toolbar: document.querySelector('.thread-toolbar')?.innerText || '',
              overlay: document.querySelector('.terminal-overlay')?.innerText || '',
              terminalText: document.querySelector('.xterm-rows')?.innerText || '',
              helperTextarea: (() => {
                const node = document.querySelector('.xterm-helper-textarea');
                return node ? {
                  disabled: node.disabled,
                  readonly: node.readOnly,
                  ariaLabel: node.getAttribute('aria-label') || '',
                  tabIndex: node.tabIndex
                } : null;
              })(),
              viewport: {width: innerWidth, height: innerHeight},
              horizontalOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
              verticalOverflow: document.documentElement.scrollHeight - document.documentElement.clientHeight
            })
            """
        )
        dom_path = args.output / f"{args.label}-dom.json"
        image_path = args.output / f"{args.label}.png"
        dom_path.write_text(current_snapshot or "{}", encoding="utf-8")
        page.screenshot(image_path)
        print(json.dumps({
            "snapshot": json.loads(current_snapshot or "{}"),
            "dom": str(dom_path.resolve()),
            "screenshot": str(image_path.resolve()),
        }, ensure_ascii=False, indent=2))
        return
    page.evaluate("location.href='http://127.0.0.1:5090/intact'")
    page.wait_for("location.pathname === '/intact' && document.body.innerText.length > 20")
    time.sleep(1)

    snapshot = page.evaluate(
        """
        JSON.stringify({
          url: location.href,
          title: document.title,
          text: document.body.innerText,
          buttons: [...document.querySelectorAll('button')].map((node, index) => ({
            index,
            text: (node.innerText || '').trim(),
            title: node.getAttribute('title') || '',
            disabled: node.disabled,
            classes: node.className
          })),
          inputs: [...document.querySelectorAll('input, textarea')].map((node, index) => ({
            index,
            tag: node.tagName,
            placeholder: node.getAttribute('placeholder') || '',
            disabled: node.disabled,
            readonly: node.readOnly,
            classes: node.className
          }))
        })
        """
    )
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "intact-dom.json").write_text(snapshot or "{}", encoding="utf-8")
    page.screenshot(args.output / "intact-page.png")
    parsed = json.loads(snapshot or "{}")
    schedule_clicked = page.evaluate(
        """
        (() => {
          const button = [...document.querySelectorAll('button')].find((node) =>
            (node.innerText || '').trim() === '调度'
          );
          if (!button) return false;
          button.click();
          return true;
        })()
        """
    )
    if not schedule_clicked:
        raise RuntimeError("schedule tab button was not found")
    page.wait_for("document.body.innerText.includes('调度对象')", timeout=10)
    time.sleep(0.5)
    schedule_snapshot = page.evaluate(
        """
        JSON.stringify({
          text: document.body.innerText,
          conversationId: localStorage.getItem('intact-view-active-conversation-id') || '',
          storageKeys: Object.keys(localStorage).sort(),
          buttons: [...document.querySelectorAll('button')].map((node, index) => ({
            index,
            text: (node.innerText || '').trim(),
            title: node.getAttribute('title') || '',
            disabled: node.disabled,
            classes: node.className
          }))
        })
        """
    )
    (args.output / "schedule-dom.json").write_text(
        schedule_snapshot or "{}", encoding="utf-8"
    )
    page.screenshot(args.output / "schedule-panel.png")
    schedule_parsed = json.loads(schedule_snapshot or "{}")
    terminal_parsed: dict[str, Any] = {}
    if args.open_terminal:
        opened = page.evaluate(
            """
            (() => {
              const card = document.querySelector('.agent-card');
              if (!card) return false;
              card.click();
              return true;
            })()
            """
        )
        if not opened:
            raise RuntimeError("scheduled agent card was not found")
        page.wait_for("!!document.querySelector('.native-cli-terminal')", timeout=10)
        page.wait_for(
            """
            (() => {
              const overlay = document.querySelector('.terminal-overlay');
              return !overlay || /失败|绑定|后台调度/.test(overlay.innerText || '');
            })()
            """,
            timeout=25,
        )
        time.sleep(1)
        terminal_snapshot = page.evaluate(
            """
            JSON.stringify({
              text: document.body.innerText,
              toolbar: document.querySelector('.thread-toolbar')?.innerText || '',
              overlay: document.querySelector('.terminal-overlay')?.innerText || '',
              terminalText: document.querySelector('.xterm-rows')?.innerText || '',
              helperTextarea: (() => {
                const node = document.querySelector('.xterm-helper-textarea');
                return node ? {
                  disabled: node.disabled,
                  readonly: node.readOnly,
                  ariaLabel: node.getAttribute('aria-label') || '',
                  tabIndex: node.tabIndex
                } : null;
              })(),
              terminalRect: (() => {
                const node = document.querySelector('.native-cli-terminal');
                if (!node) return null;
                const rect = node.getBoundingClientRect();
                return {x: rect.x, y: rect.y, width: rect.width, height: rect.height};
              })(),
              hostRect: (() => {
                const node = document.querySelector('.terminal-host');
                if (!node) return null;
                const rect = node.getBoundingClientRect();
                return {x: rect.x, y: rect.y, width: rect.width, height: rect.height};
              })(),
              viewport: {width: innerWidth, height: innerHeight},
              horizontalOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
              verticalOverflow: document.documentElement.scrollHeight - document.documentElement.clientHeight
            })
            """
        )
        (args.output / "terminal-dom.json").write_text(
            terminal_snapshot or "{}", encoding="utf-8"
        )
        page.screenshot(args.output / "terminal-open.png")
        terminal_parsed = json.loads(terminal_snapshot or "{}")
    print(json.dumps({
        "url": parsed.get("url"),
        "text_preview": str(parsed.get("text") or "")[:2000],
        "buttons": parsed.get("buttons"),
        "inputs": parsed.get("inputs"),
        "screenshot": str((args.output / "intact-page.png").resolve()),
        "schedule_text_preview": str(schedule_parsed.get("text") or "")[:3000],
        "schedule_buttons": schedule_parsed.get("buttons"),
        "conversation_id": schedule_parsed.get("conversationId"),
        "storage_keys": schedule_parsed.get("storageKeys"),
        "schedule_screenshot": str((args.output / "schedule-panel.png").resolve()),
        "terminal": terminal_parsed,
        "terminal_screenshot": str((args.output / "terminal-open.png").resolve())
        if args.open_terminal else "",
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
