import asyncio
import os
from quart import request, Blueprint, jsonify
from server.app.core_tool.core.execution_lanes import (
    RejectedExecutionError,
    build_rejected_execution_payload,
    run_control_call,
)
from server.app.core_tool.core.main_manager.vector_store import knowledge_base_store

mod = Blueprint('kb_manage', __name__, url_prefix='/api/kb')
@mod.route('/list', methods=['GET'])
async def list_knowledge_bases():
    """
    获取知识库列表
    """
    try:
        kb_list = knowledge_base_store.list_knowledge_bases()
        return jsonify({
            "status": "success",
            "data": kb_list
        })
    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500
    
@mod.route('/create', methods=['POST'])
async def create_knowledge_base():
    """
    创建新的知识库
    """
    try:
        data = await request.get_json()
        kb_id = data.get('kb_id')
        collection_name = data.get('collection_name')
        
        if not kb_id:
            return jsonify({
                "status": "error",
                "message": "知识库ID不能为空"
            }), 400
        
        result = await run_control_call(
            knowledge_base_store.create_knowledge_base,
            kb_id,
            collection_name,
        )
        if result:
            return jsonify({
                "status": "success",
                "message": "知识库创建成功"
            })
        else:
            return jsonify({
                "status": "error",
                "message": "知识库创建失败"
            }), 500
    except RejectedExecutionError as exc:
        return jsonify(
            build_rejected_execution_payload(
                exc,
                message="当前知识库创建请求较多，请稍后再试。",
            )
        ), 503
    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500

@mod.route('/delete/<kb_id>', methods=['DELETE'])
async def delete_knowledge_base(kb_id):
    """
    删除知识库（逻辑删除）
    """
    try:
        result = knowledge_base_store.delete_knowledge_base(kb_id)
        if result:
            return jsonify({
                "status": "success",
                "message": "知识库删除成功"
            })
        else:
            return jsonify({
                "status": "error",
                "message": "知识库删除失败"
            }), 500
    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500

@mod.route('/update_weight', methods=['POST'])
async def update_knowledge_base_weight():
    """
    更新知识库权重
    """
    try:
        data = await request.get_json()
        kb_id = data.get('kb_id')
        weight = data.get('weight')
        
        if not kb_id or weight is None:
            return jsonify({
                "status": "error",
                "message": "知识库ID和权重不能为空"
            }), 400
        
        result = knowledge_base_store.update_knowledge_base_weight(kb_id, weight)
        if result:
            return jsonify({
                "status": "success",
                "message": "权重更新成功"
            })
        else:
            return jsonify({
                "status": "error",
                "message": "权重更新失败"
            }), 500
    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500
@mod.route('/upload_document', methods=['POST'])
async def upload_document():
    """
    向知识库添加文档
    """
    try:
        # 获取表单数据
        form = await request.form
        kb_id = form.get('kb_id')
        source = form.get('source', 'unknown')
        chunk_id = form.get('chunk_id', '0')
        text = form.get('text')
        extra_tags = form.get('extra_tags', '')
        
        if not kb_id or not text:
            return jsonify({
                "status": "error",
                "message": "知识库ID和文本内容不能为空"
            }), 400
        
        # 构造文档对象
        document = {
            "source": source,
            "chunk_id": chunk_id,
            "text": text,
            "extra_tags": extra_tags
        }
        
        # 添加文档到知识库
        result = knowledge_base_store.enqueue_documents(kb_id, [document])
        if result and result.get("accepted"):
            return jsonify({
                "status": "success",
                "message": "文档添加成功"
            })
        else:
            return jsonify({
                "status": "error",
                "message": "文档添加失败"
            }), 500
    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500
