"""Lightweight meal records. Calories are intentionally not recorded or aggregated."""

import json
import os
from datetime import datetime

from server.app.core_tool.core.global_params import DIET_PATH

def get_diet_records(date_str=None):
    """
    获取指定日期的所有饮食记录
    
    参数:
        date_str: 日期字符串，格式为'YYYY-MM-DD'，如果为None则使用当前日期
        
    返回:
        list: 饮食记录列表，如果没有数据则返回空列表
    """
    try:
        # 如果没有提供日期，使用当前日期
        if date_str is None:
            date_str = datetime.now().strftime('%Y-%m-%d')
            
        # 构建文件路径
        file_path = os.path.join(DIET_PATH, f"{date_str}.json")
        
        # 检查文件是否存在
        if not os.path.exists(file_path):
            return []
            
        # 读取JSON文件
        with open(file_path, 'r', encoding='utf-8') as f:
            diet_records = json.load(f)
            
        return diet_records
        
    except Exception as e:
        print(f"获取饮食记录时出错: {e}")
        return []

def add_diet_record(name, date_str=None, time_str=None, *, meal_type="unknown", source=""):
    """Append a meal record without nutritional estimates."""
    try:
        # 如果没有提供日期和时间，使用当前日期和时间
        now = datetime.now()
        if date_str is None:
            date_str = now.strftime('%Y-%m-%d')
        if time_str is None:
            time_str = now.strftime('%H:%M:%S')
            
        # 构建文件路径
        file_path = os.path.join(DIET_PATH, f"{date_str}.json")
        
        # 准备新记录
        new_record = {
            "name": name,
            "time": time_str,
            "meal_type": str(meal_type or "unknown"),
        }
        if source:
            new_record["source"] = str(source)
        
        # 读取现有记录或创建新列表
        if os.path.exists(file_path):
            with open(file_path, 'r', encoding='utf-8') as f:
                diet_records = json.load(f)
        else:
            # 确保目录存在
            os.makedirs(DIET_PATH, exist_ok=True)
            diet_records = []
            
        # 添加新记录
        diet_records.append(new_record)
        
        # 保存回文件
        with open(file_path, 'w', encoding='utf-8') as f:
            json.dump(diet_records, f, ensure_ascii=False, indent=2)
            
        return True
        
    except Exception as e:
        print(f"添加饮食记录时出错: {e}")
        import traceback
        traceback.print_exc()
        return False
