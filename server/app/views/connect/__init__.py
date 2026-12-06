"""Connect API package — URL prefix /api/connect.

Physical split:
- _common.py  blueprint + helpers
- routes.py   all /api/connect routes (schedule / display / food / session)

Life material write path is NOT here: use /api/life/*
"""
from server.app.views.connect._common import chat_messages, mod, record_api_call
from server.app.views.connect import routes as _routes  # noqa: F401  register routes

__all__ = ["mod", "chat_messages", "record_api_call"]
