import asyncio
from quart import Blueprint, jsonify, request
from server.app.core_tool.core.execution_lanes import (
    RejectedExecutionError,
    build_rejected_execution_payload,
    run_control_call,
    run_interactive_call,
)
from server.app.core_tool.core.main_manager.vector_store import knowledge_base_store
from server.app.core_tool.core.chat_llm import Chat_llm
from server.app.core_tool.core.main_manager.pending_review import pending_review_manager
import os
from server.app.core_tool.agent_workbench import agent_workbench_service


def _load_agent_profile(agent_id):
    if not agent_id:
        return None
    try:
        agents = agent_workbench_service.list_profiles()
    except Exception:
        return None
    for agent in agents:
        if str((agent or {}).get('id')) == str(agent_id):
            return agent
    return None


def _build_kb_send_response(input_text, agent_id, kb_ids):
    text = str(input_text or '')

    if agent_id:
        agent = _load_agent_profile(agent_id)
        if not agent:
            return {'response': f'Agent not found: {agent_id}'}, 404
        if str(agent.get('role') or '').strip() != "manager":
            return {'error': 'manager_only'}, 403

        knowledge_content = ""
        agent_kbs = agent.get('knowledgeBases', [])
        if isinstance(agent_kbs, list):
            kb_id_list = [kb.get('kb_id') for kb in agent_kbs if isinstance(kb, dict) and kb.get('kb_id')]
            if kb_id_list:
                try:
                    search_results = knowledge_base_store.search_across_knowledge_bases(
                        kb_id_list,
                        text,
                        top_k=5,
                    )
                    if search_results:
                        knowledge_texts = [result.get('text', '') for result in search_results]
                        knowledge_content = '\n'.join(knowledge_texts)
                except Exception:
                    knowledge_content = "无法从知识库获取信息"

        prompt = f"你是{agent.get('name', 'Assistant')}。\n"
        if agent.get('persona'):
            prompt += f"人设：{agent.get('persona')}\n"
        if agent.get('system_prompt'):
            prompt += f"基础提示词：\n{agent.get('system_prompt')}\n"
        if knowledge_content:
            prompt += f"相关信息：\n{knowledge_content}\n"
        prompt += "请根据以上信息回答用户的问题。"
        return {'response': Chat_llm(text, prompt)}, 200

    kb_list = [item.strip() for item in str(kb_ids or '').split(',') if item.strip()]
    if not kb_list:
        return {'response': 'No knowledge base selected'}, 200

    try:
        search_results = knowledge_base_store.search_across_knowledge_bases(
            kb_list,
            text,
            top_k=5,
        )
        if not search_results:
            return {'response': 'No relevant knowledge found'}, 200
        knowledge_texts = [result.get('text', '') for result in search_results]
        knowledge_content = '\n'.join(knowledge_texts)
        prompt = f"相关信息：\n{knowledge_content}\n请根据以上信息回答用户的问题。"
        return {'response': Chat_llm(text, prompt)}, 200
    except Exception:
        return {'response': 'Knowledge base search failed'}, 200


def _ensure_uploaded_kb_exists(kb_id, kb_name, kb_description, category):
    from server.app.core_tool.core.global_params import current_kb_manager

    if any(kb['kb_id'] == kb_id for kb in current_kb_manager.list_knowledge_bases()):
        return True
    return current_kb_manager.create_knowledge_base(kb_name, kb_description, category)


class CategoryManager:
    """
    分类管理器
    """
    @staticmethod
    async def list_categories():
        """获取所有分类列表"""
        try:
            categories = knowledge_base_store.list_categories()
            return jsonify({'categories': categories}), 200
        except Exception as e:
            return jsonify({'error': str(e)}), 500
    
    @staticmethod
    async def add_category():
        """添加新分类"""
        try:
            data = await request.get_json()
            category_name = data.get('category_name')
            
            if not category_name:
                return jsonify({'error': '分类名称不能为空'}), 400
                
            success = knowledge_base_store.add_category(category_name)
            if success:
                return jsonify({'message': f'分类 {category_name} 创建成功'}), 201
            else:
                return jsonify({'error': '分类创建失败（可能已存在）'}), 400
        except Exception as e:
            return jsonify({'error': str(e)}), 500
    
    @staticmethod
    async def delete_category(category_name):
        """删除分类"""
        try:
            success = knowledge_base_store.delete_category(category_name)
            if success:
                return jsonify({'message': f'分类 {category_name} 删除成功'}), 200
            else:
                return jsonify({'error': f'分类 {category_name} 删除失败（可能不存在或非空）'}), 400
        except Exception as e:
            return jsonify({'error': str(e)}), 500

mod = Blueprint('kb', __name__, url_prefix='/api/kb')
pending_mod = Blueprint('kb_pending', __name__, url_prefix='/api/knowledge/pending')

# 用于存储启用的知识库列表
enabled_kbs = []

@mod.route('/', methods=['GET'])
async def list_knowledge_bases():
    """获取所有知识库列表"""
    try:
        kbs = knowledge_base_store.list_knowledge_bases()
        return jsonify({'knowledge_bases': kbs})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@mod.route('/categories', methods=['GET'])
async def list_categories():
    """获取所有分类列表"""
    try:
        categories = knowledge_base_store.list_categories()
        return jsonify({'categories': categories}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@mod.route('/categories', methods=['POST'])
async def create_category():
    """创建新分类"""
    try:
        data = await request.get_json()
        category_name = data.get('category_name')
        
        if not category_name:
            return jsonify({'error': '分类名称不能为空'}), 400
            
        success = knowledge_base_store.add_category(category_name)
        if success:
            return jsonify({'message': f'分类 {category_name} 创建成功'}), 201
        else:
            return jsonify({'error': '分类创建失败（可能已存在）'}), 400
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@mod.route('/categories/<category_name>', methods=['DELETE'])
async def delete_category(category_name):
    """删除分类"""
    try:
        success = knowledge_base_store.delete_category(category_name)
        if success:
            return jsonify({'message': f'分类 {category_name} 删除成功'}), 200
        else:
            return jsonify({'error': f'分类 {category_name} 删除失败（可能不存在或非空）'}), 400
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@mod.route('/', methods=['POST'])
async def create_knowledge_base():
    """创建新的知识库"""
    try:
        data = await request.get_json()
        kb_name = data.get('kb_name')
        kb_description = data.get('kb_description', '')  # 新增描述字段
        category = data.get('category', '未分类')
        collection_name = kb_name+'_'+category
        
        if not kb_name:
            return jsonify({'error': '知识库名称不能为空'}), 400
            
        # 传递信息到知识库管理器
        success = await run_control_call(
            knowledge_base_store.create_knowledge_base,
            kb_name,
            kb_description,
            category,
            collection_name,
        )
        if success:
            return jsonify({'message': f'知识库 {kb_name} 创建成功'}), 201
        else:
            return jsonify({'error': '知识库创建失败'}), 500
    except RejectedExecutionError as exc:
        return jsonify(
            build_rejected_execution_payload(
                exc,
                message="当前知识库创建请求较多，请稍后再试。",
            )
        ), 503
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@mod.route('/<kb_id>', methods=['DELETE'])
async def delete_knowledge_base(kb_id):
    """删除知识库"""
    try:
        success = knowledge_base_store.delete_knowledge_base(kb_id)
        if success:
            return jsonify({'message': f'知识库 {kb_id} 删除成功'}), 200
        else:
            return jsonify({'error': f'知识库 {kb_id} 删除失败'}), 500
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@mod.route('/<kb_id>/weight', methods=['PUT'])
async def update_knowledge_base_weight(kb_id):
    """更新知识库权重"""
    try:
        data = await request.get_json()
        weight = data.get('weight')
        
        if weight is None:
            return jsonify({'error': '权重值不能为空'}), 400
            
        success = knowledge_base_store.update_knowledge_base_weight(kb_id, weight)
        if success:
            return jsonify({'message': f'知识库 {kb_id} 权重更新成功'}), 200
        else:
            return jsonify({'error': f'知识库 {kb_id} 权重更新失败'}), 500
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@mod.route('/<kb_id>', methods=['PUT'])
async def update_knowledge_base(kb_id):
    """更新知识库元数据（名称/描述/分类/权重）"""
    try:
        data = await request.get_json()
        if not isinstance(data, dict):
            data = {}
        kb_name = data.get('kb_name')
        kb_description = data.get('kb_description')
        category = data.get('category')
        weight = data.get('weight')

        if kb_name is None and kb_description is None and category is None and weight is None:
            return jsonify({'error': '未提供更新字段'}), 400

        success = knowledge_base_store.update_knowledge_base(
            kb_id,
            kb_name=kb_name,
            kb_description=kb_description,
            category=category,
            weight=weight,
        )
        if success:
            return jsonify({'message': f'知识库 {kb_id} 更新成功'}), 200
        return jsonify({'error': f'知识库 {kb_id} 更新失败'}), 500
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@mod.route('/send', methods=['GET'])
async def send_message():
    """发送消息接口"""
    try:
        input_text = request.args.get('input', '')
        agent_id = request.args.get('agent_id')
        kb_ids = request.args.get('kb_ids', '')
        payload, status_code = await run_interactive_call(
            _build_kb_send_response,
            input_text,
            agent_id,
            kb_ids,
        )
        return jsonify(payload), status_code
    except RejectedExecutionError as exc:
        return jsonify(
            build_rejected_execution_payload(
                exc,
                message="当前知识库查询请求较多，请稍后再试。",
            )
        ), 503
    except Exception as e:
        print(f"处理消息时出错: {e}")
        return jsonify({'error': str(e)}), 500

@mod.route('/upload', methods=['POST'])
async def upload_files():
    """文件上传接口"""
    try:
        # 获取表单数据
        form = await request.form
        kb_id = form.get('kb_id')
        kb_name = form.get('kb_name')
        kb_description = form.get('kb_description', '')  # 新增描述字段
        category = form.get('category', '未分类')
        
        if not kb_id and not kb_name:
            return jsonify({'error': '知识库ID或名称不能为空'}), 400
            
        # 使用kb_name和category生成kb_id（如果kb_id未提供）
        if not kb_id:
            kb_id = f"{category}_{kb_name}".replace(' ', '_').lower()
        
        # 获取上传的文件
        files = await request.files
        file_list = files.getlist('files')
        
        if not file_list:
            return jsonify({'error': '未选择文件'}), 400
            
        # 创建知识库目录（如果不存在）
        kb_dir = os.path.join(os.path.dirname(__file__), '..', '..', 'data', 'knowledge_bases', kb_id)
        os.makedirs(kb_dir, exist_ok=True)
        
        # 保存上传的文件
        saved_files = []
        for file in file_list:
            if file.filename:
                # 保留原始文件名
                file_path = os.path.join(kb_dir, file.filename)
                await file.save(file_path)
                saved_files.append(file.filename)

        success = await run_control_call(
            _ensure_uploaded_kb_exists,
            kb_id,
            kb_name,
            kb_description,
            category,
        )
        if not success:
            return jsonify({'error': '知识库创建失败'}), 500

        return jsonify({
            'message': f'文件上传成功 ({len(saved_files)} 个文件)',
            'kb_id': kb_id,
            'kb_name': kb_name,
            'kb_description': kb_description,
            'category': category,
            'files': saved_files
        }), 201
    except RejectedExecutionError as exc:
        return jsonify(
            build_rejected_execution_payload(
                exc,
                message="当前知识库初始化请求较多，请稍后再试。",
            )
        ), 503
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@mod.route('/enabled', methods=['POST'])
async def set_enabled_kbs():
    """设置启用的知识库列表"""
    try:
        global enabled_kbs
        data = await request.get_json()
        enabled_kbs = data.get('enabled_kbs', [])
        return jsonify({'message': '启用的知识库列表已更新'}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@mod.route('/enabled', methods=['GET'])
async def get_enabled_kbs():
    """获取启用的知识库列表"""
    try:
        return jsonify({'enabled_kbs': enabled_kbs}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@pending_mod.route('/merges', methods=['GET'])
async def get_pending_merges():
    try:
        limit = request.args.get('limit', 50, type=int)
        merges = pending_review_manager.get_pending_merges(limit)
        return jsonify({"success": True, "data": merges})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@pending_mod.route('/merge/<int:merge_id>/approve', methods=['POST'])
async def approve_merge(merge_id):
    try:
        data = await request.get_json() or {}
        reviewed_by = data.get('reviewed_by', 'user')
        success = pending_review_manager.approve_merge(merge_id, reviewed_by)
        return jsonify({"success": success})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@pending_mod.route('/merge/<int:merge_id>/reject', methods=['POST'])
async def reject_merge(merge_id):
    try:
        data = await request.get_json() or {}
        reviewed_by = data.get('reviewed_by', 'user')
        success = pending_review_manager.reject_merge(merge_id, reviewed_by)
        return jsonify({"success": success})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@pending_mod.route('/statistics', methods=['GET'])
async def get_pending_statistics():
    try:
        stats = pending_review_manager.get_review_statistics()
        return jsonify({"success": True, "data": stats})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@pending_mod.route('/batch/approve', methods=['POST'])
async def batch_approve():
    try:
        data = await request.get_json() or {}
        type_ = data.get('type')
        ids = data.get('ids', [])
        reviewed_by = data.get('reviewed_by', 'user')

        results = []
        for id_ in ids:
            if type_ == 'merge':
                success = pending_review_manager.approve_merge(id_, reviewed_by)
            else:
                success = False
            results.append({"id": id_, "success": success})

        return jsonify({"success": True, "results": results})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500
