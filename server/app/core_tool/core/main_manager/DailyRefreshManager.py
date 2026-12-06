import time
from datetime import datetime, timedelta, date
from threading import Event, Lock
from pytz import timezone
import pickle
from server.app.core_tool.core.daily_report import fresh_call
from server.app.core_tool.core.global_params import DATA_PATH
from server.app.extend_util.global_params import FILE_AUTO_ORGANIZE_INTERVAL_MINUTES
import json
import os

class Refresh_send_Manager:
    def __init__(self, refresh_callback, tz='Asia/Shanghai'):
        self.refresh_callback = refresh_callback
        self.tz = timezone(tz)
        self.lock = Lock()
        self.stop_event = Event()
        self.state_file = os.path.join(DATA_PATH, 'refresh_state.pkl')
        self.last_refresh_date = self._load_state()  # 这里现在存储的是date类型

        # 使用普通列表和锁来替代异步队列
        self.connected_clients = set()  # 存储客户端ID
        self.message_history = []  # 存储最近的消息历史
        self.history_limit = 10  # 保留最近10条消息

        # 消息队列改为普通列表
        self.web_messages = []
        self.mobile_messages = []
        # Desktop schedule notices: a dedicated queue so the global notice bar
        # can render reminders on every page without competing with the chat
        # SSE stream, and without polluting chat-only clients.
        self.schedule_notices = []
        self.client_types = {}
        self.messages_lock = Lock()  # 用于同步访问消息列表

        # 客户端ID计数器
        self.client_counter = 0
        self.client_messages = {}  # 客户端ID -> 消息列表的映射

        # 初始化固定的两个客户端
        with self.messages_lock:
            self.connected_clients.add("web_client")
            self.connected_clients.add("mobile_client")
            self.client_messages["web_client"] = []
            self.client_messages["mobile_client"] = []
            self.client_types["web_client"] = "web"
            self.client_types["mobile_client"] = "mobile"

        # 添加阈值配置
        self.thresholds = self._load_thresholds()
        self.file_organize_interval_minutes = max(FILE_AUTO_ORGANIZE_INTERVAL_MINUTES, 0)

    def _load_thresholds(self):
        """加载阈值配置"""
        threshold_file = os.path.join(DATA_PATH, 'thresholds.json')
        default_thresholds = {
            'daily_expense': 200.0,  # 每日消费阈值
            'weather_alerts': ['雨', '雪', '雷', '暴', '台风', '大风'],  # 需要提醒的天气关键词
        }
        
        try:
            if os.path.exists(threshold_file):
                with open(threshold_file, 'r', encoding='utf-8') as f:
                    return json.load(f)
            else:
                # 如果文件不存在，创建默认配置
                with open(threshold_file, 'w', encoding='utf-8') as f:
                    json.dump(default_thresholds, f, ensure_ascii=False, indent=2)
                return default_thresholds
        except Exception as e:
            print(f"加载阈值配置失败: {e}")
            return default_thresholds
    def save_thresholds(self, new_thresholds):
        """保存新的阈值配置"""
        threshold_file = os.path.join(DATA_PATH, 'thresholds.json')
        try:
            with open(threshold_file, 'w', encoding='utf-8') as f:
                json.dump(new_thresholds, f, ensure_ascii=False, indent=2)
            self.thresholds = new_thresholds
            return True
        except Exception as e:
            print(f"保存阈值配置失败: {e}")
            return False
    def _load_state(self):
        """加载上次刷新日期（确保返回date类型）"""
        try:
            if os.path.exists(self.state_file):
                with open(self.state_file, 'rb') as f:
                    state = pickle.load(f)
                    if isinstance(state, dict):
                        return state['date'].date() if isinstance(state['date'], datetime) else state['date']
                    elif isinstance(state, datetime):
                        return state.date()
                    return state
        except Exception as e:
            print(f"加载刷新状态失败: {e}")
        return date.min

    def _save_state(self):
        """保存当前刷新日期和时间戳"""
        try:
            current_time = datetime.now(self.tz)
            state = {
                'date': current_time.date(),
                'timestamp': current_time.timestamp(),
                'refresh_success': True
            }
            with open(self.state_file, 'wb') as f:
                pickle.dump(state, f)
        except Exception as e:
            print(f"保存刷新状态失败: {e}")

    def _should_refresh(self):
        """判断是否需要刷新（统一使用date类型比较）"""
        current_date = datetime.now(self.tz).date()
        return current_date > self.last_refresh_date

    def _get_next_refresh_delay(self):
        """计算到下一个刷新点的延迟秒数（带时区计算）"""
        now = datetime.now(self.tz)
        next_refresh = (now + timedelta(days=1)).replace(
            hour=7, minute=0, second=0, microsecond=0
        )
        return (next_refresh - now).total_seconds()

    def put_message(self, message, type=0):
        """同步方式放入消息并广播给客户端
        
        参数:
            message: 要发送的消息
            type: 消息类型，0=所有客户端，1=仅Web客户端，2=仅移动端客户端
        """
        try:
            # 添加到历史记录
            with self.messages_lock:
                self.message_history.append(message)
                if len(self.message_history) > self.history_limit:
                    self.message_history.pop(0)  # 保持历史记录在限制范围内

                # 根据type参数决定将消息添加到哪个队列
                if type == 0:  # 所有客户端
                    self.web_messages.append(message)
                    self.mobile_messages.append(message)
                    for client_id, client_type in list(self.client_types.items()):
                        if client_type in {"web", "mobile"}:
                            self.client_messages.setdefault(client_id, []).append(message)
                    self._trim_queues_locked()
                    print(f"消息已同步发送给所有客户端")
                elif type == 1:  # 仅Web客户端
                    self.web_messages.append(message)
                    for client_id, client_type in list(self.client_types.items()):
                        if client_type == "web":
                            self.client_messages.setdefault(client_id, []).append(message)
                    self._trim_queues_locked()
                    print(f"消息已同步发送给Web客户端")
                elif type == 2:  # 仅移动端客户端
                    self.mobile_messages.append(message)
                    for client_id, client_type in list(self.client_types.items()):
                        if client_type == "mobile":
                            self.client_messages.setdefault(client_id, []).append(message)
                    self._trim_queues_locked()
                    print(f"消息已同步发送给移动端客户端")
                else:
                    print(f"未知的消息类型: {type}")
                    return False
            
            return True
        except Exception as e:
            print(f"发送消息错误: {e}")
            import traceback
            traceback.print_exc()
            return False

    def _trim_queues_locked(self):
        """Bound queued pushes so an offline client cannot grow memory forever."""
        limit = 200
        if len(self.web_messages) > limit:
            self.web_messages = self.web_messages[-limit:]
        if len(self.mobile_messages) > limit:
            self.mobile_messages = self.mobile_messages[-limit:]
        for client_id, messages in list(self.client_messages.items()):
            if len(messages) > limit:
                self.client_messages[client_id] = messages[-limit:]

    def put_schedule_notice(self, message):
        """Queue one schedule event for the desktop notice bar (cap 20)."""
        try:
            with self.messages_lock:
                self.schedule_notices.append(message)
                if len(self.schedule_notices) > 20:
                    self.schedule_notices = self.schedule_notices[-20:]
            return True
        except Exception as e:
            print(f"日程通知入队失败: {e}")
            return False

    def get_schedule_notice(self):
        """Pop one schedule notice for the desktop notice SSE stream."""
        with self.messages_lock:
            if self.schedule_notices:
                return self.schedule_notices.pop(0)
            return None

    def get_client_message(self, client_id):
        """获取指定客户端的消息，如果没有则返回None"""
        with self.messages_lock:
            if client_id in self.client_messages and self.client_messages[client_id]:
                return self.client_messages[client_id].pop(0)
            return None

    def register_client(self, client_id, client_type):
        normalized_client_id = str(client_id or "").strip()
        normalized_type = "mobile" if str(client_type or "").strip().lower() == "mobile" else "web"
        if not normalized_client_id:
            normalized_client_id = f"{normalized_type}_client_{int(time.time() * 1000)}"

        with self.messages_lock:
            self.connected_clients.add(normalized_client_id)
            self.client_messages.setdefault(normalized_client_id, [])
            self.client_types[normalized_client_id] = normalized_type

        return normalized_client_id

    def unregister_client(self, client_id):
        normalized_client_id = str(client_id or "").strip()
        if not normalized_client_id or normalized_client_id in {"web_client", "mobile_client"}:
            return

        with self.messages_lock:
            self.connected_clients.discard(normalized_client_id)
            self.client_messages.pop(normalized_client_id, None)
            self.client_types.pop(normalized_client_id, None)

    def get_web_message(self):
        """获取Web客户端的消息"""
        with self.messages_lock:
            if self.web_messages:
                return self.web_messages.pop(0)
            return None

    def get_mobile_message(self):
        """获取移动端客户端的消息"""
        with self.messages_lock:
            if self.mobile_messages:
                return self.mobile_messages.pop(0)
            return None

    def _refresh_task(self):
        """同步刷新任务"""
        with self.lock:
            try:
                # Life day structure runs on its own scheduler (not bound to daily report).
                report = self.refresh_callback()
                message = {
                    "timestamp": datetime.now(self.tz).isoformat(),
                    "type": "daily_report",
                    "data": report
                }
                # 日报仅推送到移动端，Web 端改为在 Home 页面按日期查询展示
                self.put_message(json.dumps(message), type=2)
                self.last_refresh_date = datetime.now(self.tz).date()
                self._save_state()
                print(f"每日刷新已执行 - 时间: {datetime.now(self.tz).strftime('%Y-%m-%d %H:%M:%S')}")
                print(
                    f"下次刷新时间: {(datetime.now(self.tz) + timedelta(days=1)).replace(hour=7, minute=0, second=0).strftime('%Y-%m-%d %H:%M:%S')}")

                # 周一自动生成周报
                now = datetime.now(self.tz)
                if now.weekday() == 0:
                    try:
                        from server.app.core_tool.core.periodic_report import generate_weekly_report
                        generate_weekly_report()
                        print("周报已自动生成")
                    except Exception as we:
                        print(f"周报生成失败: {we}")

                # 每月1号自动生成月报
                if now.day == 1:
                    try:
                        from server.app.core_tool.core.periodic_report import generate_monthly_report
                        generate_monthly_report()
                        print("月报已自动生成")
                    except Exception as me:
                        print(f"月报生成失败: {me}")
            except Exception as e:
                print(f"刷新任务执行失败: {e}")

    def _file_organize_task(self):
        try:
            from server.app.core_tool.file.chaco_file_manager import chaco_manager
            from server.app.core_tool.file.file_summary_manager import file_summary_manager

            # Periodic maintenance: refresh indexes only (no extension-based folder moves).
            # Physical layout is semantic: library / notes / source_hub / current_work.
            result = chaco_manager.auto_organize_library_folders(
                dry_run=False,
                exclude_dirs=["agent", "teamwork", "projects", "current_work"],
            )
            if result.get("success"):
                # Extra pass: drop summaries for paths that vanished since last tick.
                all_files = chaco_manager.list_files(".")
                all_files = [
                    p
                    for p in all_files
                    if isinstance(p, str)
                    and not p.startswith("agent/")
                    and not p.startswith("current_work/")
                    and not p.startswith("teamwork/")
                    and not p.startswith("projects/")
                    and not p.startswith("_internal/")
                ]
                removed_count = file_summary_manager.cleanup_missing_files(all_files)
                if removed_count:
                    try:
                        from server.app.core_tool.file.file_agent.tools.file_tools import clear_search_doc_cache

                        clear_search_doc_cache()
                    except Exception:
                        pass
        except Exception as e:
            print(f"File organize task failed: {e}")


    def start(self):
        """启动管理器"""
        # 启动每日刷新任务
        def daily_scheduler():
            # 启动时再检查日报是否需要刷新
            if self._should_refresh():
                self._refresh_task()
            # 然后开始常规的定时检查
            while not self.stop_event.is_set():
                delay = self._get_next_refresh_delay()
                time.sleep(delay)
                self._refresh_task()
        # 日程由独立 ScheduleScheduler 管理；本类只保留日报、推送队列和文件维护。
        def file_organize_scheduler():
            interval_minutes = self.file_organize_interval_minutes
            if interval_minutes <= 0:
                return
            interval_seconds = interval_minutes * 60
            while not self.stop_event.is_set():
                self._file_organize_task()
                if self.stop_event.wait(interval_seconds):
                    break

        import threading
        daily_thread = threading.Thread(target=daily_scheduler, daemon=True)
        file_thread = threading.Thread(target=file_organize_scheduler, daemon=True)
        daily_thread.start()
        file_thread.start()
    def stop(self):
        """停止管理器"""
        self.stop_event.set()


    def check_daily_alerts(self):
        """检查并发送每日提醒"""
        try:
            # 1. 检查账目提醒
            self._check_expense_alerts()
            
            # 2. 检查天气提醒
            self._check_weather_alerts()
            
        except Exception as e:
            print(f"检查每日提醒时出错: {e}")
    
    def _check_expense_alerts(self):
        """检查每日消费是否接近阈值"""
        from server.app.core_tool.core.main_manager.SQLite_manage import get_account_statistics
        
        today = datetime.now(self.tz).strftime('%Y-%m-%d')
        
        try:
            # 获取今日账目统计
            stats = get_account_statistics(today, today)
            
            if not stats or 'daily_data' not in stats or not stats['daily_data']:
                return
            
            daily_data = stats['daily_data'][0]
            expense = float(daily_data.get('expense', 0))
            threshold = float(self.thresholds.get('daily_expense', 200.0))
            
            # 如果消费达到阈值的80%，发送提醒
            if expense >= threshold * 0.8:
                percentage = int((expense / threshold) * 100)
                present_data='已消费{expense}元，达到了设定阈值({threshold}元)的{percentage}%'
                # content=chat_llm(,present_data)
                message = {
                    "type": "alert",
                    "data": f"您今日已消费{expense}元，达到了设定阈值({threshold}元)的{percentage}%。请注意控制支出！",
                }

                self.put_message(json.dumps(message), type=2)
        except Exception as e:
            print(f"检查消费提醒时出错: {e}")
    
    def _check_weather_alerts(self):
        """检查天气预警"""
        from server.app.core_tool.services.weather_util import get_today_forecast
        try:
            # 获取今日天气预报
            forecast = get_today_forecast()
            
            if not forecast or not isinstance(forecast, list):
                return
            
            # 获取当前时间
            now = datetime.now(self.tz)
            
            # 检查是否包含需要提醒的天气关键词
            alert_keywords = self.thresholds.get('weather_alerts', [])
            
            # 遍历天气预报
            for entry in forecast:
                # 解析预报时间
                try:
                    forecast_time = datetime.strptime(entry['时间'], '%Y-%m-%d %H:%M:%S')
                except ValueError:
                    # 尝试其他可能的日期格式
                    try:
                        forecast_time = datetime.strptime(entry['时间'], '%Y-%m-%d %H:%M')
                    except ValueError:
                        continue  # 如果无法解析时间，跳过此条预报
                
                # 计算时间差（小时）
                time_diff = (forecast_time - now).total_seconds() / 3600
                
                # 只关注未来3小时内的天气
                if 0 <= time_diff <= 3:
                    weather_desc = entry.get('天气', '')
                    # 检查是否包含需要提醒的关键词
                    for keyword in alert_keywords:
                        if keyword in weather_desc:
                            # 构建提醒消息
                            message = {
                                "type": "alert",
                                "data": f"未来天气提醒: {entry.get('时间')}将有{weather_desc}，温度: {entry.get('温度')}°C，湿度: {entry.get('湿度')}%，风速: {entry.get('风速')}m/s。请做好准备！",
                            }

                            # 发送提醒到移动端客户端
                            self.put_message(json.dumps(message), type=2)
                            return  # 只发送一次预警
        except Exception as e:
            print(f"检查天气提醒时出错: {e}")
            import traceback
            traceback.print_exc()
    
    def daily_refresh(self):
        """执行每日刷新任务"""
        with self.lock:
            current_date = datetime.now(self.tz).date()
            
            # 如果今天已经刷新过，则跳过
            if self.last_refresh_date == current_date:
                return False
                
            # 执行刷新任务
            try:
                # 执行原有的刷新回调
                self.refresh_callback()
                
                # 执行新增的每日提醒检查
                self.check_daily_alerts()
                
                # 保存时间触发开关状态
                self.save_mood_trigger_state()
                
                # 更新刷新日期
                self.last_refresh_date = current_date
                self._save_state()
                return True
            except Exception as e:
                print(f"每日刷新任务失败: {e}")

    def save_mood_trigger_state(self, time_trigger_enabled=True):
        """保存时间触发开关状态到mood_state.json"""
        try:
            mood_state_file = os.path.join(DATA_PATH, 'mood_state.json')
            # 读取现有状态
            if os.path.exists(mood_state_file):
                with open(mood_state_file, 'r', encoding='utf-8') as f:
                    mood_state = json.load(f)
            else:
                mood_state = {}
            
            # 更新时间触发开关状态
            mood_state['time_trigger_enabled'] = time_trigger_enabled
            mood_state['last_update_time'] = datetime.now(self.tz).isoformat()
            
            # 保存回文件
            with open(mood_state_file, 'w', encoding='utf-8') as f:
                json.dump(mood_state, f, ensure_ascii=False, indent=2)
            print(f"已保存时间触发开关状态到: {mood_state_file}")
            return True
        except Exception as e:
            print(f"保存mood_state状态失败: {e}")
            return False


daily_refresh_manager = Refresh_send_Manager(fresh_call)
