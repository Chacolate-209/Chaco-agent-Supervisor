"""
数据上下文管理（Data Context）

该包提供统一的数据块（DataBlock）与数据管理器（DataManager），用于 TaskProcessor / Agent
之间以「编号 + 摘要」方式传递上下文，避免重复传输大文本与重复 LLM 提取。
"""

from .data_block import DataBlock
from .data_manager import DataManager

__all__ = ["DataBlock", "DataManager"]

