"""
知识库注册表模块
用于管理知识库的元数据信息
"""
import os
import json
import threading
from typing import Any, Dict, List, Optional
from server.app.core_tool.core.global_params import DATA_PATH
from server.app.core_tool.core.Chaco_Kbase.kb_scope import merge_boundary_metadata

__all__ = ['KnowledgeBaseRegistry', 'kb_registry']


class KnowledgeBaseRegistry:
    """
    知识库注册表，用于管理知识库的元数据
    """
    def __init__(self):
        self.registry_file = os.path.join(DATA_PATH, "kb_registry.json")
        self.lock = threading.RLock()
        self.kb_metadata: Dict[str, List[Dict]] = self._load_registry()  # 按分类存储
    
    def _load_registry(self) -> Dict[str, List[Dict]]:
        """加载注册表"""
        if os.path.exists(self.registry_file):
            with open(self.registry_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
                # 如果是旧格式，转换为新格式
                if isinstance(data, list):
                    new_data = {"未分类": data}
                    return new_data
                return data
        return {"未分类": []}
    
    def _save_registry(self):
        """保存注册表"""
        with self.lock:
            with open(self.registry_file, 'w', encoding='utf-8') as f:
                json.dump(self.kb_metadata, f, ensure_ascii=False, indent=2)
    
    def register_knowledge_base(
        self,
        kb_name: str,
        kb_description: str = '',
        category: str = "未分类",
        collection_name: str = None,
        embedding_dim: int = 512,
        model_name: str = "BAAI/bge-small-zh-v1.5",
        weight: float = 1.0,
        status: str = "active",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """
        注册一个新的知识库
        
        Args:
            kb_name: 知识库名称
            kb_description: 知识库描述
            category: 分类名称
            collection_name: 历史集合标识（仅用于旧专题资料元数据）
            embedding_dim: 嵌入维度
            model_name: 使用的嵌入模型
            weight: 知识库权重
            status: 状态 (active/inactive)
            
        Returns:
            bool: 是否注册成功
        """
        with self.lock:
            # 自动生成ID
            kb_id = f"{category}_{kb_name}".replace(' ', '_').lower()
            
            # 如果未提供集合名称，则使用生成的ID
            if not collection_name:
                collection_name = f"kb_{kb_id}"
            
            # 创建新的知识库元数据
            kb_info = {
                "kb_id": kb_id,
                "kb_name": kb_name,
                "kb_description": kb_description,
                "collection_name": collection_name,
                "embedding_dim": embedding_dim,
                "model_name": model_name,
                "weight": weight,
                "status": status,
                "category": category
            }
            kb_info["metadata"] = merge_boundary_metadata(kb_info, metadata)
            
            # 添加到指定分类中
            if category not in self.kb_metadata:
                self.kb_metadata[category] = []
            
            # 检查是否已存在同名知识库
            for existing_kb in self.kb_metadata[category]:
                if existing_kb["kb_name"] == kb_name and existing_kb["status"] == "active":
                    return False  # 已存在同名知识库
            
            self.kb_metadata[category].append(kb_info)
            self._save_registry()
            return True
    
    def unregister_knowledge_base(self, kb_id: str) -> bool:
        """
        注销一个知识库（逻辑删除）
        Args:
            kb_id: 知识库ID
            
        Returns:
            bool: 是否注销成功
        """
        with self.lock:
            # 遍历所有分类查找要删除的知识库
            for category, kbs in self.kb_metadata.items():
                for kb in kbs:
                    if kb["kb_id"] == kb_id:
                        kb["status"] = "inactive"
                        self._save_registry()
                        return True
            return False
    
    def update_weight(self, kb_id: str, weight: float) -> bool:
        """
        更新知识库权重
        
        Args:
            kb_id: 知识库ID
            weight: 新权重
            
        Returns:
            bool: 是否更新成功
        """
        with self.lock:
            # 遍历所有分类查找要更新的知识库
            for category, kbs in self.kb_metadata.items():
                for kb in kbs:
                    if kb["kb_id"] == kb_id and kb["status"] == "active":
                        kb["weight"] = weight
                        self._save_registry()
                        return True
            return False

    def update_metadata(
        self,
        kb_id: str,
        *,
        kb_name: Optional[str] = None,
        kb_description: Optional[str] = None,
        category: Optional[str] = None,
        weight: Optional[float] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """
        更新知识库元数据（名称/描述/分类/权重）。
        注意：为避免破坏存量索引，kb_id 与 collection_name 不会被修改。
        """
        with self.lock:
            target = None
            target_category = None
            for cat, kbs in self.kb_metadata.items():
                for kb in kbs:
                    if kb.get("kb_id") == kb_id and kb.get("status") == "active":
                        target = kb
                        target_category = cat
                        break
                if target:
                    break

            if not target or not target_category:
                return False

            new_name = kb_name if kb_name is not None and str(kb_name).strip() else target.get("kb_name")
            new_desc = kb_description if kb_description is not None else target.get("kb_description", "")
            new_category = category if category is not None and str(category).strip() else target_category

            if new_category != target_category:
                if new_category not in self.kb_metadata:
                    self.kb_metadata[new_category] = []
                for existing in self.kb_metadata[new_category]:
                    if existing.get("status") == "active" and existing.get("kb_name") == new_name and existing.get("kb_id") != kb_id:
                        return False
                try:
                    self.kb_metadata[target_category].remove(target)
                except ValueError:
                    pass
                self.kb_metadata[new_category].append(target)
                target_category = new_category

            target["kb_name"] = new_name
            target["kb_description"] = new_desc
            target["category"] = target_category
            if weight is not None:
                try:
                    target["weight"] = float(weight)
                except Exception:
                    pass
            if metadata is not None:
                existing_metadata = target.get("metadata") if isinstance(target.get("metadata"), dict) else {}
                target["metadata"] = merge_boundary_metadata(target, {**existing_metadata, **metadata})

            self._save_registry()
            return True
    
    def get_knowledge_base(self, kb_id: str) -> Optional[Dict]:
        """
        获取知识库元数据
        
        Args:
            kb_id: 知识库ID
            
        Returns:
            Dict: 知识库元数据，如果不存在或已禁用则返回None
        """
        # 遍历所有分类查找知识库
        for category, kbs in self.kb_metadata.items():
            for kb in kbs:
                if kb["kb_id"] == kb_id and kb["status"] == "active":
                    row = {**kb}
                    row["metadata"] = merge_boundary_metadata(row, row.get("metadata") if isinstance(row.get("metadata"), dict) else None)
                    return row
        return None
    
    def list_knowledge_bases(self) -> List[Dict]:
        """
        列出所有活跃的知识库
        
        Returns:
            List[Dict]: 活跃知识库列表
        """
        result = []
        for category, kbs in self.kb_metadata.items():
            for kb in kbs:
                if kb.get("status") == "active":
                    row = {**kb}
                    row["metadata"] = merge_boundary_metadata(row, row.get("metadata") if isinstance(row.get("metadata"), dict) else None)
                    result.append(row)
        return result
    
    def list_categories(self) -> List[str]:
        """
        列出所有知识库分类
        
        Returns:
            List[str]: 分类列表
        """
        return [cat for cat in self.kb_metadata.keys() if cat != "__categories__"]
    
    def get_knowledge_bases_by_category(self, category: str) -> List[Dict]:
        """
        根据分类获取知识库列表
        
        Args:
            category: 分类名称
            
        Returns:
            List[Dict]: 指定分类下的知识库列表
        """
        if category in self.kb_metadata:
            result = []
            for kb in self.kb_metadata[category]:
                if kb.get("status") == "active":
                    row = {**kb}
                    row["metadata"] = merge_boundary_metadata(row, row.get("metadata") if isinstance(row.get("metadata"), dict) else None)
                    result.append(row)
            return result
        return []
        
    def add_category(self, category: str) -> bool:
        """
        添加新的分类
        
        Args:
            category: 分类名称
            
        Returns:
            bool: 是否添加成功
        """
        with self.lock:
            if category not in self.kb_metadata:
                self.kb_metadata[category] = []
                self._save_registry()
                return True
            return False
    
    def delete_category(self, category: str) -> bool:
        """
        删除分类（仅当分类为空时）
        
        Args:
            category: 分类名称
            
        Returns:
            bool: 是否删除成功
        """
        with self.lock:
            if category in self.kb_metadata:
                # 检查分类是否为空（只包含已删除的知识库）
                active_kbs = [kb for kb in self.kb_metadata[category] if kb.get("status") == "active"]
                if len(active_kbs) == 0:
                    del self.kb_metadata[category]
                    self._save_registry()
                    return True
            return False

# 全局实例
kb_registry = KnowledgeBaseRegistry()
