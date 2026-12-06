"""Import route modules so they register their distinct connect endpoints."""
from server.app.views.connect import display as _display  # noqa: F401
from server.app.views.connect import food as _food  # noqa: F401
from server.app.views.connect import session as _session  # noqa: F401
