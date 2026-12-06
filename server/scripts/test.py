"""Small manual smoke check for the location service."""

from server.app.core_tool.core.main_manager import LocationManager


if __name__ == "__main__":
    print(LocationManager().get_today_forecast())
