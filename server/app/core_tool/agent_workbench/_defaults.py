from __future__ import annotations

class WorkbenchDefaults:
    # "*" = host-wide lookup / read / copy-source; writes stay in agent work dirs.
    DEFAULT_FILE_READ_PATHS = ["*"]
    DEFAULT_FILE_WRITE_PATHS = ["work", "results"]
    # Workbench extras beyond toolkit core (core = file_system + shell only).
    # Empty allowed_tool_keys at toolkit entry expands to core; these are role defaults.
    # Core file/shell always unioned by normalize; these are optional toggles.
    # Function-package tools are injected separately via function_package_id.
    DEFAULT_WORKBENCH_TOOL_KEYS = [
        "file_system---*",
        "shell---execute_single",
        "py---run",
        "cli---search",
    ]
    WORKBENCH_TOGGLEABLE_TOOL_KEYS = [
        "py---run",
        "cli---search",
        "chart_generator---*",
        "downloader---download",
    ]
    DEFAULT_INBOX_RETENTION_DAYS = 7
    DEFAULT_INBOX_CLEANUP_INTERVAL_SECONDS = 6 * 60 * 60
    DEFAULT_RECENT_CONTEXT_LIMIT = 12
    DEFAULT_CONVERSATION_LIST_LIMIT = 60
    AVATAR_UPLOAD_MAX_BYTES = 2 * 1024 * 1024
    AVATAR_ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
    BUILTIN_AVATAR_SPECS = (
        {"id": "aurora", "label": "晨光", "colors": ("#2f78e8", "#76d0ff", "#ffffff")},
        {"id": "mint", "label": "薄荷", "colors": ("#0f9f7a", "#a7f3d0", "#ecfeff")},
        {"id": "amber", "label": "琥珀", "colors": ("#d97706", "#fcd34d", "#fff7ed")},
        {"id": "violet", "label": "紫藤", "colors": ("#7c3aed", "#c4b5fd", "#faf5ff")},
        {"id": "slate", "label": "曜石", "colors": ("#334155", "#94a3b8", "#f8fafc")},
        {"id": "rose", "label": "玫瑰", "colors": ("#e11d48", "#fda4af", "#fff1f2")},
    )
