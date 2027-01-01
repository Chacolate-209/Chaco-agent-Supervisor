"""Mobile routes tested against a temporary warehouse and synthetic conversations."""
import asyncio
import io
import json

from werkzeug.datastructures import FileStorage
from quart import Quart


def test_mobile_upload_stages_files_and_enforces_limit(tmp_path, monkeypatch):
    from server.app.views import workspace

    app = Quart(__name__)
    app.register_blueprint(workspace.workspace_bp)
    monkeypatch.setattr(workspace, "_chaco_root", lambda: tmp_path)
    monkeypatch.setattr(workspace, "record_recent_imports", lambda items: None)
    monkeypatch.setenv("CHACO_UPLOAD_MAX_BYTES", "8")

    async def upload(content, name="note.txt"):
        response = await app.test_client().post(
            "/api/workspace/mobile/upload",
            files={"file": FileStorage(stream=io.BytesIO(content), filename=name)},
            form={"destination": "library"},
        )
        return response.status_code, await response.get_json()

    status, data = asyncio.run(upload(b"test"))
    assert status == 200 and data["success"] and data["uploaded_count"] == 1
    target = tmp_path / data["results"][0]["path"]
    assert target.parent == tmp_path / "temp" / "mobile_uploads"
    assert target.read_bytes() == b"test"
    for content, name in [(b"", "empty.txt"), (b"123456789", "big.txt"), (b"test", "blocked.exe")]:
        status, data = asyncio.run(upload(content, name))
        assert status == 400 and not data["success"]
    assert list(target.parent.iterdir()) == [target]


def test_workbench_conversations_with_history(tmp_path, monkeypatch):
    from server.app.views import agent_workbench as view

    service = view.agent_workbench_service
    monkeypatch.setattr(service, "run_root", tmp_path)
    monkeypatch.setattr(service, "_read_agents", lambda: [])
    monkeypatch.setattr(service, "_read_role_conversations", lambda: [])
    monkeypatch.setattr(service, "_get_profile", lambda key: None)
    run = {"agent_id": "demo", "conversation_id": "topic-" + "a" * 80,
           "created_at": "2026-01-01", "user_message": "a\nb",
           "assistant_message": "x" * 200, "status": "completed"}
    (tmp_path / "sample").mkdir()
    (tmp_path / "sample" / "run.json").write_text(json.dumps(run), encoding="utf-8")
    app = Quart(__name__)
    app.register_blueprint(view.agent_workbench_bp)

    async def check():
        response = await app.test_client().get("/api/agent-workbench/conversations?agent_id=demo")
        assert response.status_code == 200
        item, = (await response.get_json())["conversations"]
        assert item["conversation_id"] == run["conversation_id"]
        assert len(item["title"]) == 64
        assert item["latest_user_message"] == "a b"
        assert len(item["latest_assistant_message"]) == 160

    asyncio.run(check())


def test_chat_and_workspace_request_shapes(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from server.app.views import chat, agent
    from server.app.core_tool.delegate_agent.agent_threads import conversation_agent_store

    async def submit(fn, **kwargs):
        assert fn == chat.give_chat
        assert kwargs == {"say_text": "test", "client_id": "phone", "client_type": "mobile",
                          "conversation_id": "topic-test"}
        return {"task_status": "queued", "conversation_id": "topic-test"}

    monkeypatch.setattr(chat, "run_interactive_call", submit)
    monkeypatch.setattr(chat.task_processor_dispatch_queue, "reserve_idle", lambda cid: nullcontext(False))
    monkeypatch.setattr(conversation_agent_store, "set_conversation_workspace",
                        lambda cid, path: {"workspace_dir": path})
    app = Quart(__name__)
    app.register_blueprint(chat.mod)
    app.register_blueprint(agent.agent_bp)

    async def check():
        client = app.test_client()
        sent = await client.post("/api/chat/sendMessage", json={
            "message": "test", "client_id": "phone", "conversation_id": "topic-test"})
        assert (await sent.get_json())["task_status"] == "queued"
        busy = await client.post("/api/chat/conversation/topic-test/clear")
        assert busy.status_code == 409
        saved = await client.put("/api/agent/conversations/topic-test/workspace/",
                                 json={"workspace_dir": str(tmp_path)})
        assert (await saved.get_json())["workspace_dir"] == str(tmp_path)

    asyncio.run(check())


def test_workbench_run_and_stop_requests(monkeypatch):
    from server.app.views import agent_workbench as view
    from server.app.core_tool.delegate_agent.run_controller import cli_run_controller

    service = view.agent_workbench_service
    app = Quart(__name__)
    app.register_blueprint(view.agent_workbench_bp)
    payload = {"agent_id": "demo", "conversation_id": "manual:demo:123", "message": "test"}

    def start(data, *, synchronous):
        assert synchronous is False and data == payload
        return {"run_id": "demo"}

    monkeypatch.setattr(service, "start_run", start)
    monkeypatch.setattr(service, "get_compact_run", lambda key: {"run_id": key, "status": "queued"})
    monkeypatch.setattr(cli_run_controller, "request_cancel", lambda key, reason: {"run_id": key, "reason": reason})

    async def check():
        client = app.test_client()
        path = "/api/agent-workbench/runs"
        result = await client.post(path, json={**payload, "synchronous": False})
        assert result.status_code == 202
        assert (await result.get_json())["run"]["run_id"] == "demo"
        stop = await client.post(path + "/demo/stop", json={"reason": "user_requested"})
        assert (await stop.get_json())["run"]["reason"] == "user_requested"

    asyncio.run(check())


def test_mobile_download_with_synthetic_login(tmp_path, monkeypatch):
    from server.app.views import workspace
    from server.app.security import download_auth

    app = Quart(__name__)
    app.register_blueprint(workspace.workspace_bp)
    path = "temp/mobile_uploads/note.txt"
    target = tmp_path / path
    target.parent.mkdir(parents=True)
    target.write_bytes(b"sample")
    monkeypatch.setattr(workspace, "_chaco_root", lambda: tmp_path)
    monkeypatch.setattr(workspace.chaco_manager, "normalize_path", lambda name: (tmp_path / name, name))
    monkeypatch.setattr(workspace, "_ensure_workspace_summary_entry", lambda *args: None)
    monkeypatch.setattr(workspace.file_summary_manager, "record_usage", lambda *args: None)
    monkeypatch.setattr(download_auth, "verify_login_password_attempt",
                        lambda password, client: (password == "test-only", 0))

    async def check():
        client = app.test_client()
        prefix = "/api/workspace/mobile/download"
        auth = await client.post(prefix + "-authorize", json={"path": path, "password": "test-only"})
        assert auth.status_code == 200
        ticket = (await auth.get_json())["ticket"]
        response = await client.get(prefix, query_string={"path": path, "ticket": ticket})
        assert response.status_code == 200 and (await response.get_data()) == b"sample"

    asyncio.run(check())


def test_quick_notes_and_album(tmp_path, monkeypatch):
    from server.app.views import life
    from server.app.core_tool.services.life_events import store, service

    for key, folder in (("MEDIA_ROOT", "media"), ("EVENTS_ROOT", "events"), ("STATE_PATH", "state.json")):
        monkeypatch.setattr(store, key, tmp_path / folder)
    monkeypatch.setenv("CHACO_LIFE_INGEST_TOKEN", "")
    monkeypatch.setattr(service, "_spawn_ocr_for_day", lambda *args, **kwargs: None)
    app = Quart(__name__)
    app.register_blueprint(life.life_bp)

    async def check():
        client = app.test_client()
        url = "/api/life/ingest"
        day = "2026-09-16"
        result = await client.post(url, json={"source": "mobile_quick", "text": "test",
                                  "event_date": day, "time_start": "12:00", "time_end": "12:30"})
        assert (await result.get_json())["accepted"] == 1
        result = await client.post(url, files={"files": FileStorage(
            stream=io.BytesIO(b"sample"), filename="sample.png", content_type="image/png")},
            form={"event_date": day, "source": "mobile_album", "client_batch_id": "test"})
        assert (await result.get_json())["accepted"] == 1
        status = await client.get("/api/life/status?date=" + day)
        assert "counts" in await status.get_json()

    asyncio.run(check())


def test_mobile_schedule_tracking_and_reminder(tmp_path, monkeypatch):
    from datetime import timedelta
    from server.app.views.connect import food, session, _common
    from server.app.core_tool.core.main_manager import schedule_service, schedule_runs
    from server.app.core_tool.core.main_manager.schedule_manager import ScheduleManager, schedule_now
    from server.app.core_tool.services.life_events import store, schedule_bridge

    manager = ScheduleManager(str(tmp_path))
    for module in (food, session, schedule_service, schedule_bridge):
        monkeypatch.setattr(module, "schedule_manager", manager)
    monkeypatch.setattr(schedule_runs, "list_runs", lambda **kwargs: [])
    monkeypatch.setattr(_common, "DATA_PATH", str(tmp_path))
    monkeypatch.setattr(store, "EVENTS_ROOT", tmp_path / "events")
    monkeypatch.setattr(store, "MEDIA_ROOT", tmp_path / "media")
    app = Quart(__name__)
    app.register_blueprint(food.mod)

    async def check():
        client = app.test_client()
        prefix = "/api/connect/"
        date = (schedule_now() + timedelta(days=1)).strftime("%Y-%m-%d 09:30:00")
        body = {"affairs": "review", "text": "review", "date": date, "kind": "schedule",
                "action": "reminder", "source": "mobile_timeline"}

        async def create():
            response = await client.post(prefix + "receive_data", json=body)
            assert response.status_code == 200, await response.get_json()
            return (await response.get_json())["data"]["id"]

        key = await create()
        result = await client.get(prefix + "schedules/overview")
        assert (await result.get_json())["data"]["upcoming"][0]["id"] == key
        assert any(item.get("schedule_id") == key for item in store.load_day_events(date[:10]))
        response = await client.post(prefix + "save_schedule_tracking", json={
            "affair": "review", "duration_seconds": 120, "source": "android",
            "schedule_id": key, "complete_schedule": True})
        assert (await response.get_json())["data"]["schedule_completed"]
        for action in ["cancel", "complete"]:
            item = await create()
            assert (await client.post(prefix + "schedule/" + item + "/" + action)).status_code == 200
        item = await create()
        assert (await client.post(prefix + "schedule/" + item + "/retry")).status_code == 409

    asyncio.run(check())


def test_threshold_round_trip(monkeypatch):
    from server.app.views.connect import session

    class FakeManager:
        thresholds = {"daily_expense": 200, "weather_alerts": ["rain"]}

        def save_mood_trigger_state(self, enabled):
            self.trigger = enabled
            return True

        def save_thresholds(self, data):
            self.thresholds = data
            return True

    manager = FakeManager()
    monkeypatch.setattr(session, "_get_daily_refresh_manager", lambda: manager)
    app = Quart(__name__)
    app.register_blueprint(session.mod)

    async def check():
        client = app.test_client()
        path = "/api/connect/thresholds"
        response = await client.post(path, json={"time_trigger_enabled": False})
        assert response.status_code == 200 and manager.trigger is False
        assert (await client.post(path, json={"daily_expense": 90})).status_code == 200
        data = (await (await client.get(path)).get_json())["data"]
        assert data["time_trigger_enabled"] is False
        assert data["daily_expense"] == 90 and data["weather_alerts"] == ["rain"]
        assert (await client.post(path, json={"daily_expense": -5})).status_code == 400

    asyncio.run(check())


def test_timeline_contract(tmp_path, monkeypatch):
    from server.app.views import life
    from server.app.core_tool.services.life_events import store

    for key, folder in (("MEDIA_ROOT", "media"), ("EVENTS_ROOT", "events"), ("STATE_PATH", "state.json")):
        monkeypatch.setattr(store, key, tmp_path / folder)
    monkeypatch.setenv("CHACO_LIFE_INGEST_TOKEN", "test-only")
    app = Quart(__name__)
    app.register_blueprint(life.life_bp)

    async def check():
        client = app.test_client()
        path = "/api/life/timeline"
        day = "2026-09-16"
        body = {"event_date": day, "time_start": "10:00", "time_end": "10:30",
                "color_index": 2, "source": "mobile_timeline", "text": "test"}
        headers = {"Authorization": "Bearer test-only"}
        assert (await client.post(path, json=body)).status_code == 401
        response = await client.post(path, headers=headers, json=body)
        assert response.status_code == 200 and (await response.get_json())["ok"]
        node, = (await (await client.get(path + "?date=" + day)).get_json())["nodes"]
        assert node["start_minutes"] == 600 and node["end_minutes"] == 630
        detail = path + "/" + node["id"]
        for method in [client.patch, client.put]:
            body["text"] += "!"
            assert (await method(detail, json=body, headers=headers)).status_code == 200
            result = await (await client.get(detail + "?date=" + day)).get_json()
            assert result["node"]["text"] == body["text"]
        assert (await client.delete(detail + "?date=" + day, headers=headers)).status_code == 200
        assert (await (await client.get(path + "?date=" + day)).get_json())["nodes"] == []

    asyncio.run(check())
