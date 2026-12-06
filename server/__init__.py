import atexit
import os
import threading
import time

from dotenv import load_dotenv
from server.app.runtime import (
    ensure_runtime_layout,
    get_env_path,
    is_desktop_mode,
    is_knowledge_base_enabled,
    should_eager_knowledge_init,
    should_eager_vector_warmup,
)

_bootstrap_lock = threading.Lock()
_bootstrap_done = False
_background_start_lock = threading.Lock()
_background_started = False


def _background_services_disabled() -> bool:
    return str(os.getenv("CHACO_DISABLE_BACKGROUND_SERVICES", "")).strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def background_task_runner():
    """Run the daily refresh loop; schedules use their independent manager."""
    from server.app.core_tool.core.main_manager.DailyRefreshManager import daily_refresh_manager
    from server.app.core_tool.core.main_manager.MoodSystem import mood_system
    from server.app.core_tool.core.main_manager.schedule_scheduler import start_schedule_scheduler

    daily_refresh_manager.start()
    start_schedule_scheduler()
    # 创建主要任务处理函数
    def run_main_tasks():
        while True:
            mood_system.start_background_update()
            time.sleep(5)  # 每5秒检查一次
    # 运行主要任务
    run_main_tasks()


def _check_and_organize_chaco_files():
    """检查 Chaco 根目录下的新文件并更新摘要，不做自动归档。"""
    try:
        from server.app.core_tool.file.chaco_file_manager import chaco_manager

        # 获取根目录下的所有文件（不包括子文件夹）。
        # 根目录文件仅做摘要/索引维护，归档必须通过显式的前端提交动作触发。
        all_files = chaco_manager.list_files(".")
        root_files = [f for f in all_files if '/' not in f and '\\' not in f]
        if root_files:
            chaco_manager.generate_file_summaries_for_new_files(root_files)

        # 定期清理不存在文件的概述（每10次检查执行一次）
        if hasattr(_check_and_organize_chaco_files, 'cleanup_counter'):
            _check_and_organize_chaco_files.cleanup_counter += 1
        else:
            _check_and_organize_chaco_files.cleanup_counter = 1
        
        if _check_and_organize_chaco_files.cleanup_counter >= 10:
            chaco_manager.cleanup_file_summaries()
            _check_and_organize_chaco_files.cleanup_counter = 0
            
    except Exception as e:
        print(f"检查和整理 Chaco 文件失败: {e}")

def _initialize_knowledge_system_async():
    """Start optional knowledge services without blocking server startup."""

    if not should_eager_knowledge_init():
        print("Knowledge system eager init disabled for this runtime.")
        return

    def _runner():
        try:
            from server.app.core_tool.core.main_manager.init_system import init_knowledge_system

            if not init_knowledge_system():
                print("Knowledge system init failed; server will continue.")
        except Exception as e:
            print(f"Knowledge system init skipped: {e}")

    threading.Thread(target=_runner, daemon=True).start()


def _start_legacy_chaco_migration_async(delay_seconds: float = 5.0):
    """Migrate legacy Chaco workspace after startup instead of blocking app creation."""

    def _runner():
        if delay_seconds > 0:
            time.sleep(delay_seconds)

        try:
            from server.app.core_tool.file.chaco_paths import start_legacy_chaco_migration_async

            started = start_legacy_chaco_migration_async()
            if started:
                print("Legacy Chaco workspace migration started in background.")
        except Exception as e:
            print(f"Legacy Chaco migration skipped: {e}")

    threading.Thread(target=_runner, daemon=True).start()


def _warm_vector_services_async(delay_seconds: float = 3.0):
    """Warm vector-related services after the app is already responsive."""

    if not should_eager_vector_warmup():
        print("Vector service eager warmup disabled for this runtime.")
        return

    def _runner():
        if delay_seconds > 0:
            time.sleep(delay_seconds)

        try:
            from server.app.core_tool.core.main_manager.vector_store import (
                file_vector_store,
                vector_store,
            )

            def _warm(name, proxy):
                try:
                    result = proxy.warmup()
                    print(f"Vector service '{name}' warmup result: {result}")
                except Exception as warmup_error:
                    print(f"Vector service '{name}' warmup skipped: {warmup_error}")

            warm_targets = [
                ("entity", vector_store),
                ("file", file_vector_store),
            ]
            if is_knowledge_base_enabled():
                from server.app.core_tool.core.main_manager.vector_store import knowledge_base_store

                warm_targets.append(("knowledge", knowledge_base_store))

            for name, proxy in warm_targets:
                threading.Thread(target=_warm, args=(name, proxy), daemon=True).start()
        except Exception as e:
            print(f"Vector services warmup skipped: {e}")

    threading.Thread(target=_runner, daemon=True).start()


def _shutdown_knowledge_system_safe():
    try:
        from server.app.core_tool.core.main_manager.init_system import shutdown_knowledge_system

        shutdown_knowledge_system()
    except Exception as e:
        print(f"Knowledge system shutdown skipped: {e}")


def _start_runtime_background_services():
    global _background_started
    if _background_services_disabled():
        return
    if _background_started:
        return
    with _background_start_lock:
        if _background_started:
            return

        from server.app.core_tool.core.main_manager.vector_task_runner import vector_task_runner

        vector_task_runner.start()
        atexit.register(_shutdown_knowledge_system_safe)
        from server.app.core_tool.core.main_manager.schedule_scheduler import stop_schedule_scheduler

        atexit.register(stop_schedule_scheduler)
        _initialize_knowledge_system_async()
        _start_legacy_chaco_migration_async()
        _warm_vector_services_async()
        threading.Thread(target=background_task_runner, daemon=True).start()
        _background_started = True


def bootstrap_server_runtime():
    """初始化后端运行时资源，确保只执行一次。"""
    global _bootstrap_done
    if _bootstrap_done:
        return
    with _bootstrap_lock:
        if _bootstrap_done:
            return

        ensure_runtime_layout()
        load_dotenv(get_env_path(), override=False)

        _bootstrap_done = True


def create_server_app():
    bootstrap_server_runtime()
    from server.app import create_app

    app = create_app()
    _start_runtime_background_services()
    if not app.secret_key:
        app.secret_key = os.urandom(24)
    return app


def start_server():
    """启动服务器的主函数"""
    print("Starting model...")
    app = create_server_app()
    host = os.getenv("CHACO_SERVER_HOST", "127.0.0.1" if is_desktop_mode() else "0.0.0.0")
    port = int(os.getenv("CHACO_SERVER_PORT", "7000"))
    debug = str(os.getenv("CHACO_SERVER_DEBUG", "")).strip().lower() in {"1", "true", "yes", "on"}
    if not debug:
        debug = not is_desktop_mode()
    # Disable the auto-reloader to avoid running two server processes that can
    # duplicate background threads and lead to hangs/timeouts during heavy tasks.
    app.run(host=host, port=port, debug=debug, threaded=True, use_reloader=False)


# model_provider = "crs"
# preferred_auth_method = "apikey"
# [model_providers.crs]
# name = "crs"
# base_url = "http://142.171.255.245:13999/openai"
# env_key = "CRS_OAI_KEY"
