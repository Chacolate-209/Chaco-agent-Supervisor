import uuid
import time
from threading import Lock
from tinydb import TinyDB, Query
import os
from server.app.core_tool.core.global_params import DATABASE_DIR

class IDManager:
    """统一的ID管理器，确保所有ID唯一且不冲突"""
    
    def __init__(self):
        self.lock = Lock()
        self.db_file = os.path.join(DATABASE_DIR, "id_counter.json")
        # 确保目录存在
        os.makedirs(os.path.dirname(self.db_file), exist_ok=True)
        self.db = TinyDB(self.db_file)
        self.counters = self.db.table("counters")

    def reload_from_disk(self):
        """Refresh counter handles after the memory database is restored."""
        with self.lock:
            try:
                self.db.close()
            except Exception:
                pass
            self.db = TinyDB(self.db_file)
            self.counters = self.db.table("counters")

    def get_next_id(self, prefix: str) -> str:
        """获取下一个ID，使用前缀+递增数字的方式"""
        with self.lock:
            CounterQuery = Query()
            counter_record = self.counters.get(CounterQuery.prefix == prefix)
            
            if counter_record:
                next_num = counter_record['current'] + 1
                self.counters.update({'current': next_num}, CounterQuery.prefix == prefix)
            else:
                next_num = 1
                self.counters.insert({'prefix': prefix, 'current': next_num})
                
            return f"{prefix}_{next_num}"
    
    def get_uuid_id(self, prefix: str = "") -> str:
        """生成基于UUID的唯一ID"""
        unique_id = str(uuid.uuid4()).replace('-', '')[:12]
        return f"{prefix}_{unique_id}" if prefix else unique_id
    def get_timestamp_id(self, prefix: str = "") -> str:
        """生成基于时间戳的唯一ID"""
        timestamp = str(int(time.time() * 1000))  # 毫秒级时间戳
        return f"{prefix}_{timestamp}" if prefix else timestamp
    def reset_counter(self, prefix: str):
        """重置指定前缀的计数器"""
        with self.lock:
            CounterQuery = Query()
            self.counters.update({'current': 0}, CounterQuery.prefix == prefix)
    def get_current_count(self, prefix: str) -> int:
        """获取指定前缀的当前计数"""
        CounterQuery = Query()
        counter_record = self.counters.get(CounterQuery.prefix == prefix)
        return counter_record['current'] if counter_record else 0
# 创建全局ID管理器实例
id_manager = IDManager()
