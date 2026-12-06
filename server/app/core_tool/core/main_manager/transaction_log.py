"""
Transaction log for keeping TinyDB and its derived local index consistent.
"""
import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List
from server.app.core_tool.core.global_params import DATABASE_DIR
import logging

logger = logging.getLogger(__name__)

class TransactionLog:
    """事务日志管理器"""

    def __init__(self, log_file: str = "transaction_log.jsonl"):
        self.log_path = Path(DATABASE_DIR) / log_file
        self.lock = threading.Lock()
        self._ensure_log_file()

    def _ensure_log_file(self):
        """确保日志文件存在"""
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.log_path.exists():
            self.log_path.touch()

    def log_operation(
        self,
        operation: str,
        entity_id: str,
        data: Dict[str, Any] = None
    ) -> str:
        """
        记录操作日志

        Args:
            operation: 操作类型 (insert_entity/update_entity/delete_entity/update_attribute)
            entity_id: 实体ID
            data: 操作数据

        Returns:
            transaction_id: 事务ID
        """
        with self.lock:
            import uuid
            transaction_id = str(uuid.uuid4())

            log_entry = {
                "transaction_id": transaction_id,
                "operation": operation,
                "entity_id": entity_id,
                "data": data,
                "timestamp": datetime.now().isoformat(),
                "status": "pending"  # pending/completed/failed
            }

            # 追加写入日志
            with open(self.log_path, 'a', encoding='utf-8') as f:
                f.write(json.dumps(log_entry, ensure_ascii=False) + '\n')

            logger.debug(f"记录事务日志: {transaction_id} - {operation}")
            return transaction_id

    def mark_completed(self, transaction_id: str):
        """标记事务完成"""
        self._update_status(transaction_id, "completed")

    def mark_failed(self, transaction_id: str, error: str = None):
        """标记事务失败"""
        self._update_status(transaction_id, "failed", {"error": error})

    def _update_status(self, transaction_id: str, status: str, extra_data: Dict = None):
        """更新事务状态"""
        with self.lock:
            # 读取所有日志
            lines = []
            if self.log_path.exists():
                with open(self.log_path, 'r', encoding='utf-8') as f:
                    lines = f.readlines()

            # 更新对应事务的状态
            updated_lines = []
            for line in lines:
                try:
                    entry = json.loads(line.strip())
                    if entry.get("transaction_id") == transaction_id:
                        entry["status"] = status
                        entry["updated_at"] = datetime.now().isoformat()
                        if extra_data:
                            entry.update(extra_data)
                    updated_lines.append(json.dumps(entry, ensure_ascii=False) + '\n')
                except:
                    updated_lines.append(line)

            # 写回文件
            with open(self.log_path, 'w', encoding='utf-8') as f:
                f.writelines(updated_lines)

    def get_pending_transactions(self) -> List[Dict[str, Any]]:
        """获取所有待处理的事务"""
        with self.lock:
            pending = []
            if not self.log_path.exists():
                return pending

            with open(self.log_path, 'r', encoding='utf-8') as f:
                for line in f:
                    try:
                        entry = json.loads(line.strip())
                        if entry.get("status") == "pending":
                            pending.append(entry)
                    except:
                        continue

            return pending

    def cleanup_old_logs(self, days: int = 30):
        """清理旧日志（保留最近N天）"""
        from datetime import timedelta

        with self.lock:
            if not self.log_path.exists():
                return

            cutoff_date = datetime.now() - timedelta(days=days)
            lines = []

            with open(self.log_path, 'r', encoding='utf-8') as f:
                for line in f:
                    try:
                        entry = json.loads(line.strip())
                        timestamp = datetime.fromisoformat(entry.get("timestamp", ""))
                        if timestamp >= cutoff_date or entry.get("status") == "pending":
                            lines.append(line)
                    except:
                        continue

            # 写回清理后的日志
            with open(self.log_path, 'w', encoding='utf-8') as f:
                f.writelines(lines)

            logger.info(f"已清理 {days} 天前的日志")

# 全局实例
transaction_log = TransactionLog()
