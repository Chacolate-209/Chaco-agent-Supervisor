"""
系统状态管理器 —— 统一维护全局运行状态，通过 SSE 推送给前端驱动能量球变色。

状态优先级（高→低）：
  output > running > listening > idle

任何高优先级状态激活时，低优先级状态被遮盖但不丢失。
"""

import threading
import time
from typing import Optional

# 状态定义及优先级（数字越大优先级越高）
STATE_PRIORITY = {
    'idle': 0,
    'listening': 1,
    'running': 2,
    'output': 3,
}


class SystemStateManager:
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self):
        if self._initialized:
            return
        # 每个状态层是否激活
        self._active = {k: False for k in STATE_PRIORITY}
        self._active['idle'] = True  # idle 永远兜底
        self._state_lock = threading.Lock()
        self._listeners = []  # [(callback, )]  callback(new_state: str)
        self._initialized = True

    # ── 状态查询 ──

    @property
    def current(self) -> str:
        """返回当前最高优先级的激活状态"""
        with self._state_lock:
            return self._resolve()

    def _resolve(self) -> str:
        best = 'idle'
        best_p = -1
        for state, active in self._active.items():
            if active and STATE_PRIORITY.get(state, 0) > best_p:
                best = state
                best_p = STATE_PRIORITY[state]
        return best

    # ── 状态变更 ──

    def set(self, state: str, active: bool = True) -> None:
        """设置某个状态层的激活/关闭"""
        if state not in STATE_PRIORITY or state == 'idle':
            return
        with self._state_lock:
            prev = self._resolve()
            self._active[state] = active
            now = self._resolve()
        if prev != now:
            self._notify(now)

    def activate(self, state: str) -> None:
        self.set(state, True)

    def deactivate(self, state: str) -> None:
        self.set(state, False)

    # ── SSE 推送 ──

    def on_change(self, callback) -> None:
        """注册状态变更回调，callback(new_state: str)"""
        self._listeners.append(callback)

    def _notify(self, new_state: str) -> None:
        for cb in self._listeners:
            try:
                cb(new_state)
            except Exception:
                pass

    def push_via_sse(self) -> None:
        """主动将当前状态推送给所有 SSE 客户端"""
        try:
            from server.app.core_tool.core.message_cache import message_cache_manager
            state = self.current
            message_cache_manager.broadcast_system_state(state)
        except Exception:
            pass


# 全局单例
system_state = SystemStateManager()
# 状态变更时自动广播 SSE
system_state.on_change(lambda new_state: system_state.push_via_sse())
