import time
from contextlib import contextmanager
from contextvars import ContextVar
import threading
import asyncio
from typing import Dict, List, Any, Optional, Tuple


_chat_scope = ContextVar("chat_message_scope", default=None)


@contextmanager
def chat_message_scope(cache_key, conversation_id, request_id):
    token = _chat_scope.set((cache_key, conversation_id, request_id))
    try:
        yield
    finally:
        _chat_scope.reset(token)


class MessageCacheManager:
    """消息缓存管理器，用于管理对话过程中的中间消息"""
    _instance = None
    _lock = threading.Lock()
    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(MessageCacheManager, cls).__new__(cls)
                cls._instance._initialized = False
            return cls._instance
    def __init__(self):
        if self._initialized:
            return
        # 消息缓存，格式: {client_id: [messages]}
        self._message_cache: Dict[str, List[Dict[str, Any]]] = {}
        # 客户端连接，格式: {client_id: [connections]}
        self._connections: Dict[str, List[Any]] = {}
        # 悬浮窗连接
        self._floating_window_connections: List[Any] = []
        # 锁，用于线程安全
        self._cache_lock = threading.Lock()
        self._conn_lock = threading.Lock()
        # 过期时间（秒）
        self._expiry_time = 3600  # 1小时
        # 清理线程
        self._cleanup_thread = threading.Thread(target=self._cleanup_expired_caches, daemon=True)
        self._cleanup_thread.start()
        
        self._initialized = True
    
    def add_message(self, client_id: str, message: Dict[str, Any]) -> None:
        """添加消息到缓存"""
        scope = _chat_scope.get()
        if scope and scope[0] == client_id:
            message = {**message, "conversation_id": scope[1], "request_id": scope[2]}
        with self._cache_lock:
            if client_id not in self._message_cache:
                self._message_cache[client_id] = []

            # The recovery endpoint uses a strict "after" cursor, including on Windows.
            messages = self._message_cache[client_id]
            now = time.time()
            message['timestamp'] = max(now, messages[-1]['timestamp'] + 1e-6) if messages else now
            messages.append(message)

        # 用户消息只入缓存，不推送到 SSE（客户端已在本地显示过）
        if message.get('role') == 'user':
            return

        # 发送消息给连接的客户端
        self._send_message_to_clients(client_id, message)
    
    def add_connection(self, client_id: str, connection: Any) -> None:
        """添加客户端连接"""
        loop = self._get_running_loop()
        entry = {'queue': connection, 'loop': loop}
        with self._conn_lock:
            if client_id not in self._connections:
                self._connections[client_id] = []
            self._connections[client_id].append(entry)
        # 连接建立后补发缓存中的消息，避免错过SSE推送（跳过用户消息）
        cached_messages = self.get_messages(client_id)
        if cached_messages:
            data_items = [
                f"data: {json.dumps(message, ensure_ascii=False)}\n\n"
                for message in cached_messages
                if message.get('role') != 'user'
            ]
            for data in data_items:
                try:
                    self._enqueue_message(entry, data, client_id=client_id)
                except Exception as e:
                    print(f"补发缓存消息失败: {e}")
                    self.remove_connection(client_id, self._entry_queue(entry))
                    break
    
    def add_floating_window_connection(self, connection: Any) -> None:
        """添加悬浮窗连接"""
        loop = self._get_running_loop()
        entry = {'queue': connection, 'loop': loop}
        with self._conn_lock:
            self._floating_window_connections.append(entry)
    
    def remove_floating_window_connection(self, connection: Any) -> None:
        """移除悬浮窗连接"""
        with self._conn_lock:
            self._floating_window_connections = [
                entry for entry in self._floating_window_connections
                if self._entry_queue(entry) is not connection
            ]
    
    def remove_connection(self, client_id: str, connection: Any) -> None:
        """移除客户端连接"""
        with self._conn_lock:
            if client_id in self._connections:
                self._connections[client_id] = [
                    entry for entry in self._connections[client_id]
                    if self._entry_queue(entry) is not connection
                ]
                # 保留消息缓存，便于 SSE 短暂断线后重连补发。
                if not self._connections[client_id]:
                    self._connections.pop(client_id, None)
    
    def get_messages(self, client_id: str) -> List[Dict[str, Any]]:
        """获取指定客户端的所有消息"""
        with self._cache_lock:
            return list(self._message_cache.get(client_id, []))
    
    def clear_messages(self, client_id: str) -> None:
        """清除指定客户端的所有消息"""
        with self._cache_lock:
            if client_id in self._message_cache:
                self._message_cache[client_id] = []
    
    def _send_message_to_clients(self, client_id: str, message: Dict[str, Any]) -> None:
        """发送消息给指定client_id的所有连接的客户端"""
        with self._conn_lock:
            if client_id not in self._connections:
                return
            connections = self._connections[client_id].copy()
        # 特殊处理：如果消息来自悬浮窗（client_id包含'0'），也发送到悬浮窗连接
        if '0' in client_id and 'floating_window' in client_id:
            self._send_message_to_floating_windows(message)
            return
        # 在锁外发送消息，避免死锁
        data = f"data: {json.dumps(message, ensure_ascii=False)}\n\n"
        for connection in connections:
            try:
                self._enqueue_message(connection, data, client_id=client_id)
            except Exception as e:
                print(f"发送消息失败: {e}")
                # 连接可能已断开，移除它
                self.remove_connection(client_id, self._entry_queue(connection))
        
        
    
    def _send_message_to_floating_windows(self, message: Dict[str, Any]) -> None:
        """发送消息给所有悬浮窗连接"""
        with self._conn_lock:
            floating_connections = self._floating_window_connections.copy()

        # 在锁外发送消息，避免死锁
        data = f"data: {json.dumps(message, ensure_ascii=False)}\n\n"
        for connection in floating_connections:
            try:
                self._enqueue_message(connection, data, is_floating=True)
            except Exception as e:
                print(f"发送消息到悬浮窗失败: {e}")
                # 连接可能已断开，移除它
                self.remove_floating_window_connection(self._entry_queue(connection))

    def _enqueue_message(self, entry: Any, data: str, client_id: Optional[str] = None, is_floating: bool = False) -> None:
        queue, loop = self._entry_details(entry)
        if loop and loop.is_running():
            if self._is_current_loop(loop):
                queue.put_nowait(data)
            else:
                asyncio.run_coroutine_threadsafe(queue.put(data), loop)
        else:
            queue.put_nowait(data)

    def _entry_queue(self, entry: Any) -> Any:
        if isinstance(entry, dict):
            return entry.get('queue')
        return entry

    def _entry_details(self, entry: Any) -> Tuple[Any, Optional[asyncio.AbstractEventLoop]]:
        if isinstance(entry, dict):
            return entry.get('queue'), entry.get('loop')
        return entry, None

    def _get_running_loop(self) -> Optional[asyncio.AbstractEventLoop]:
        try:
            return asyncio.get_running_loop()
        except RuntimeError:
            return None

    def _is_current_loop(self, loop: asyncio.AbstractEventLoop) -> bool:
        try:
            return asyncio.get_running_loop() is loop
        except RuntimeError:
            return False
    
    def broadcast_system_state(self, state: str) -> None:
        """广播系统状态给所有已连接的客户端"""
        message = {
            'type': 'system_state',
            'state': state,
            'timestamp': time.time(),
        }
        data = f"data: {json.dumps(message, ensure_ascii=False)}\n\n"
        with self._conn_lock:
            all_connections = []
            for client_id, connections in self._connections.items():
                for conn in connections:
                    all_connections.append((client_id, conn))
        for client_id, conn in all_connections:
            try:
                self._enqueue_message(conn, data, client_id=client_id)
            except Exception:
                pass

    def _cleanup_expired_caches(self) -> None:
        """清理过期的缓存"""
        while True:
            time.sleep(300)  # 每5分钟检查一次
            current_time = time.time()
            
            with self._cache_lock:
                for client_id in list(self._message_cache.keys()):
                    # 检查最后一条消息的时间戳
                    messages = self._message_cache[client_id]
                    if not messages:
                        continue
                        
                    last_message_time = messages[-1].get('timestamp', 0)
                    if current_time - last_message_time > self._expiry_time:
                        # 过期了，清理缓存
                        self._message_cache.pop(client_id, None)
                        # Live SSE connections are released by their own disconnect handlers.

# 单例实例
message_cache_manager = MessageCacheManager()
