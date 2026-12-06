import json
import os
import random
import threading
import time
from datetime import datetime, timedelta
from typing import Dict

from server.app.prompt.mood_prompts import get_mood_state
from server.app.core_tool.core.global_params import DATA_PATH

class MoodSystem:
    def __init__(self):
        # 心情系统状态
        self.mood_value = 50  # 心情值 (0-100)
        self.variation_value = 0  # 变动值 (用于选择具体心理状态)
        # 配置参数
        self.mood_decay_rate = 3.5  # 心情每小时下降的基础值（日常使用中更快衰减）
        # 时间记录
        self.last_update_time = datetime.now()
        self.last_complaint_time = datetime.now() - timedelta(hours=2)  # 初始化为2小时前
        # 线程锁
        self.lock = threading.Lock()
        # 加载保存的状态
        self.load_state()
        # 启动后台更新线程
        self.start_background_update()
    def load_state(self):
        """加载保存的心情状态"""
        try:
            state_file = os.path.join(DATA_PATH, 'mood_state.json')
            if os.path.exists(state_file):
                with open(state_file, 'r', encoding='utf-8') as f:
                    state = json.load(f)
                    self.mood_value = state.get('mood_value', 50)
                    self.variation_value = state.get('variation_value', 0)
                    self.last_update_time = datetime.fromisoformat(state.get('last_update_time', datetime.now().isoformat()))
        except Exception as e:
            print(f"加载心情状态失败: {e}")
    def save_state(self):
        """保存心情状态"""
        try:
            state_file = os.path.join(DATA_PATH, 'mood_state.json')
            state = {
                'mood_value': self.mood_value,
                'variation_value': self.variation_value,
                'last_update_time': self.last_update_time.isoformat()
            }
            with open(state_file, 'w', encoding='utf-8') as f:
                json.dump(state, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"保存心情状态失败: {e}")
    def get_current_state(self) -> Dict:
        """获取当前心理状态"""
        with self.lock:
            category, state_info = get_mood_state(self.mood_value, self.variation_value)
            
            return {
                'mood_value': self.mood_value,
                'variation_value': self.variation_value,
                'mood_category': category,
                'mood_state': state_info,
                'should_complain': False
            }
    def start_background_update(self):
        """启动后台更新线程"""
        self._update_values_over_time()
        self.save_state()
    def boost_mood(self, amount: float = 5):
        """外部互动加分（前端触发）"""
        with self.lock:
            old_mood = self.mood_value
            self.mood_value = min(100, self.mood_value + amount)
            if old_mood != self.mood_value:
                self.variation_value = random.randint(0, 99)
            self.save_state()

    def _update_values_over_time(self):
        """随时间更新心情值"""
        with self.lock:
            now = datetime.now()
            time_diff_hours = (now - self.last_update_time).total_seconds() / 3600

            if time_diff_hours <= 0:
                return

            # ---- 确定目标心情 ----
            if time_diff_hours >= 8:
                # 长时间休息（如过夜），精力充沛 → excited 区间
                target_mood = 80
            elif time_diff_hours >= 4:
                # 中等休息，恢复不错 → happy 区间
                target_mood = 65
            elif time_diff_hours >= 2:
                # 短暂休息 → happy 低区
                target_mood = 55
            else:
                # 正常使用中 → 基准 45（略低于50，让日常自然偏calm）
                target_mood = 45

            # ---- 心情值更新 ----
            recovery_rate = 4
            diff = target_mood - self.mood_value

            if time_diff_hours >= 4 and target_mood > 50:
                # 休息回来：直接跳到目标附近（±5随机）
                self.mood_value = target_mood + random.uniform(-5, 5)
            elif abs(diff) < 3:
                # 接近目标，小幅随机波动
                self.mood_value += random.uniform(-2, 2)
            elif diff > 0:
                # 低于目标，恢复
                speed = recovery_rate * 2 if self.mood_value < 25 else recovery_rate * 0.5
                self.mood_value += min(speed * time_diff_hours, diff)
            else:
                # 高于目标，自然衰减
                self.mood_value += max(-recovery_rate * time_diff_hours, diff)

            # 边界限制 + 随机变动值
            old_mood = self.mood_value
            self.mood_value = max(0, min(100, self.mood_value))
            # 每次更新都刷新 variation_value，保持表达多样性
            self.variation_value = random.randint(0, 99)
            self.last_update_time = now

# 创建全局实例
mood_system = MoodSystem()
