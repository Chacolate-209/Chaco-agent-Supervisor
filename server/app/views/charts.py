from quart import Blueprint, jsonify, request
from datetime import datetime, timedelta
import json
import os
from server.app.core_tool.core.global_params import DATA_PATH
from server.app.core_tool.delegate_agent.token_usage import token_usage_manager
from server.app.core_tool.core.main_manager.SQLite_manage import (
    get_account_record,
    get_account_statistics,
)

mod = Blueprint('charts', __name__, url_prefix='/api/charts')


@mod.route('/token-usage', methods=['GET'])
def get_token_usage_statistics():
    """Aggregate reported CLI token usage across Intact and Agent Workbench."""
    start_date = str(request.args.get('start_date') or '').strip()
    end_date = str(request.args.get('end_date') or '').strip()
    try:
        start_obj = datetime.strptime(start_date, '%Y-%m-%d') if start_date else None
        end_obj = datetime.strptime(end_date, '%Y-%m-%d') if end_date else None
    except ValueError:
        return jsonify({"status": "error", "message": "日期格式错误，应为YYYY-MM-DD"}), 400
    if start_obj and end_obj and start_obj > end_obj:
        return jsonify({"status": "error", "message": "开始日期不能晚于结束日期"}), 400
    try:
        return jsonify({
            "status": "success",
            **token_usage_manager.statistics(start_date=start_date, end_date=end_date),
        })
    except Exception as exc:
        return jsonify({"status": "error", "message": f"获取 Token 统计失败: {exc}"}), 500


def _get_db_manager():
    from server.app.core_tool.core.tinydb_util import db_manager

    return db_manager


def _daily_report_report_date(report):
    if not isinstance(report, dict):
        return ''
    return str(report.get('report_date') or report.get('date') or '').strip()


def _daily_report_sort_key(report):
    if not isinstance(report, dict):
        return ('', '', '')
    return (
        _daily_report_report_date(report),
        str(report.get('generated_at') or '').strip(),
        str(report.get('date') or '').strip(),
    )

@mod.route('/schedule-timeline', methods=['GET'])
async def get_schedule_timeline():
    """获取今日日程时间轴数据"""
    try:
        from server.app.core_tool.core.main_manager.schedule_manager import schedule_manager
        today_schedules_raw = schedule_manager.list_today()
        today_schedules = []
        for schedule in today_schedules_raw:
            schedule_time = schedule.get('date', '')[11:16]
            today_schedules.append({
                'id': schedule.get('id'),
                'time': schedule_time,
                'affair': schedule.get('affairs', ''),
                'completed': schedule.get('status') == 'completed',
                'status': schedule.get('status', 'pending'),
                'action': schedule.get('action', 'reminder'),
            })
        today_schedules.sort(key=lambda x: x['time'])
        return jsonify({"status": "success", "data": today_schedules})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@mod.route('/daily-reports', methods=['GET'])
async def get_daily_reports():
    """获取日报数据"""
    try:
        reports_file = os.path.join(DATA_PATH, "daily_reports.json")
        if not os.path.exists(reports_file):
            return jsonify([])
        with open(reports_file, 'r', encoding='utf-8') as f:
            reports = json.load(f)
        if not isinstance(reports, list):
            reports = []
        reports.sort(key=_daily_report_sort_key, reverse=True)
        return jsonify(reports)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@mod.route('/account/daily-records', methods=['GET'])
def get_daily_account_records():
    """获取指定日期的账目记录"""
    try:
        date_str = request.args.get('date')
        if not date_str:
            return jsonify({"status": "error", "message": "缺少日期参数"}), 400

        try:
            date_obj = datetime.strptime(date_str, '%Y-%m-%d')
            year = date_obj.year
            month = date_obj.month
            day = date_obj.day
        except ValueError:
            return jsonify({"status": "error", "message": "无效的日期格式"}), 400

        conditions = {
            "year": year,
            "month": month,
            "day": day
        }
        records = get_account_record(conditions)

        category_data = {}
        total_income = 0
        total_expense = 0
        for record in records:
            record_id, name, bz, time, _, _, _, record_type, money = record

            if record_type == 1:  # 收入
                category = f"{name}-收入"
                total_income += money
            else:  # 支出
                category = f"{name}-支出"
                total_expense += money

            if category in category_data:
                category_data[category] += money
            else:
                category_data[category] = money

        pie_data = []
        for category, value in category_data.items():
            color = "#52c41a" if "收入" in category else "#ff4d4f"
            pie_data.append({
                "name": category,
                "value": value,
                "itemStyle": {"color": color}
            })

        return jsonify({
            "status": "success",
            "data": pie_data,
            "summary": {
                "total_income": total_income,
                "total_expense": total_expense,
                "net_amount": total_income - total_expense
            }
        }), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@mod.route('/account/statistics', methods=['GET'])
async def get_account():
    """获取账目统计数据"""
    try:
        start_date = request.args.get('start_date')
        end_date = request.args.get('end_date')

        if not start_date or not end_date:
            return jsonify({"status": "error", "message": "开始日期或结束日期参数缺失"}), 400

        try:
            start_date_obj = datetime.strptime(start_date, '%Y-%m-%d')
            end_date_obj = datetime.strptime(end_date, '%Y-%m-%d')
        except ValueError:
            return jsonify({"status": "error", "message": "日期格式错误，应为YYYY-MM-DD"}), 400

        if start_date_obj > end_date_obj:
            return jsonify({"status": "error", "message": "开始日期不能晚于结束日期"}), 400

        stats = get_account_statistics(start_date, end_date)

        daily_data = []
        if 'daily_stats' in stats:
            daily_totals = {}

            for date, values in stats['daily_stats'].items():
                if date not in daily_totals:
                    daily_totals[date] = {'income': 0, 'expense': 0}

                daily_totals[date]['income'] += values.get('income', 0)
                daily_totals[date]['expense'] += values.get('expense', 0)

            for date, values in daily_totals.items():
                daily_data.append({
                    "date": date,
                    "income": values['income'],
                    "expense": values['expense']
                })

        daily_data.sort(key=lambda x: x['date'])
        print(daily_data)
        return jsonify({
            "status": "success",
            "daily_data": daily_data
        })
    except Exception as e:
        print(f"获取账目统计数据出错: {str(e)}")
        return jsonify({"status": "error", "message": f"获取账目统计数据失败: {str(e)}"}), 500

@mod.route('/file-statistics', methods=['GET'])
async def get_file_statistics():
    """获取文件分类统计信息"""
    try:
        from server.app.core_tool.file.chaco_file_manager import chaco_manager
        
        # 获取文件统计信息
        stats = chaco_manager.get_chaco_stats()
        
        # 提取文件类型统计
        file_types = stats.get('file_types', {})
        
        # 转换为适合图表展示的格式
        chart_data = []
        for category, count in file_types.items():
            chart_data.append({
                'name': category,
                'value': count
            })
        
        return jsonify({"status": "success", "data": chart_data})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@mod.route('/periodic-reports', methods=['GET'])
async def get_periodic_reports():
    """获取周报/月报列表"""
    try:
        from server.app.core_tool.core.periodic_report import list_reports
        report_type = request.args.get('type', 'weekly')
        limit = int(request.args.get('limit', 10))
        reports = list_reports(report_type=report_type, limit=limit)
        return jsonify({"status": "success", "data": reports})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@mod.route('/periodic-reports/generate', methods=['POST'])
async def generate_periodic_report():
    """生成周报或月报"""
    try:
        from server.app.core_tool.core.periodic_report import generate_weekly_report, generate_monthly_report
        data = await request.get_json()
        report_type = data.get('type', 'weekly')
        if report_type == 'weekly':
            report = generate_weekly_report()
        elif report_type == 'monthly':
            report = generate_monthly_report()
        else:
            return jsonify({"status": "error", "message": "类型必须是 weekly 或 monthly"}), 400
        return jsonify({"status": "success", "data": report})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@mod.route('/kg-stats', methods=['GET'])
async def get_kg_stats():
    """获取知识图谱检索可观测性统计"""
    try:
        from server.app.core_tool.knowledge_agent.agent import KnowledgeAgent
        db_manager = _get_db_manager()
        stats = KnowledgeAgent.stats.snapshot()
        entity_count = len(db_manager.entities.all())
        relation_count = len(db_manager.relationships.all())
        stats["entity_count"] = entity_count
        stats["relation_count"] = relation_count
        return jsonify({"status": "success", "data": stats})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@mod.route('/schedule-timeline-v2', methods=['GET'])
async def get_schedule_timeline_v2():
    try:
        from server.app.core_tool.core.main_manager.schedule_manager import schedule_manager

        today = datetime.now().strftime('%Y-%m-%d')
        merged = {}

        for schedule in schedule_manager.list_today():
            schedule_id = str(schedule.get('id') or '').strip()
            if schedule_id:
                merged[schedule_id] = dict(schedule)

        for schedule in schedule_manager.list_history(limit=200):
            schedule_id = str(schedule.get('id') or '').strip()
            schedule_date = str(schedule.get('date') or '').strip()
            if schedule_id and schedule_date.startswith(today):
                merged[schedule_id] = dict(schedule)

        today_schedules = []
        for schedule in merged.values():
            schedule_date = str(schedule.get('date') or '').strip()
            if not schedule_date.startswith(today):
                continue
            schedule_time = schedule_date[11:16] if len(schedule_date) >= 16 else ''
            status = str(schedule.get('status') or 'pending').strip().lower()
            today_schedules.append({
                'id': schedule.get('id'),
                'time': schedule_time,
                'affair': schedule.get('affairs', ''),
                'completed': status in {'completed', 'cancelled', 'expired'},
                'status': status or 'pending',
                'action': schedule.get('action', 'reminder'),
            })

        today_schedules.sort(key=lambda item: item.get('time') or '')
        return jsonify({"status": "success", "data": today_schedules})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@mod.route('/stickers/registry', methods=['GET'])
async def sticker_registry():
    """返回贴纸注册表"""
    try:
        registry_path = os.path.join(DATA_PATH, "sticker_registry.json")
        if os.path.isfile(registry_path):
            with open(registry_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return jsonify(data)
        return jsonify({"version": 1, "categories": {}})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500
