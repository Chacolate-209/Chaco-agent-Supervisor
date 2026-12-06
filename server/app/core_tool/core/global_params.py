import os
from server.app.runtime import (
    get_data_path,
    get_project_root,
)

# 储存所有资源路径
USER_UNDERSTANDING = []
CURRENT_DIR = os.path.dirname(__file__)
PROJECT_ROOT = str(get_project_root())
DATA_PATH = str(get_data_path())
LEGACY_CHACO_DATA_PATH = os.path.join(os.path.expanduser("~"), "Desktop", "Chaco")
CHACO_DATA_PATH = os.path.join(DATA_PATH, 'chaco')
CHACO_INTERNAL_DIR = os.path.join(CHACO_DATA_PATH, '_internal')
# Warehouse staging zone (canonical: temp/).  This is not the supervisor's
# workspace: it is used by uploads, delivery caches and pending-review flows.
CHACO_TEMP_DIR = os.path.join(CHACO_DATA_PATH, 'temp')
# Fixed supervisor data root. Toolkit is further confined to its materials/
# child; delegated CLIs use the workspace selected for each conversation.
CHACO_SUPERVISOR_DIR = os.path.join(CHACO_DATA_PATH, 'supervisor')
CHACO_AGENT_DIR = os.path.join(CHACO_DATA_PATH, 'agent')
CURRENT_DIR = os.path.dirname(__file__)
# 构建config.db文件的路径
CONFIG_PATH = os.path.join(DATA_PATH, 'config.db')
DIET_PATH = os.path.join(DATA_PATH, 'diet')
# 更新所有路径使用新的DATA_PATH
DATABASE_DIR = os.path.join(DATA_PATH, 'graphbase')
BOOK_DIR = os.path.join(DATA_PATH, 'book')
WORKING_DIR = os.path.join(DATA_PATH, 'graphbase')
SKILLS_PATH = os.path.join(DATA_PATH, 'skills')
CAPABILITIES_PATH = os.path.join(DATA_PATH, 'capabilities')
MCP_PATH = os.path.join(DATA_PATH, 'mcp')
MCP_REGISTRY_PATH = os.path.join(MCP_PATH, 'registry.json')
GRAPH_PATH = os.path.join(DATA_PATH, 'cache')
EMBEDDING_PATH = os.path.join(DATA_PATH, 'model_embedding')
TEMP_PATH = os.path.join(DATA_PATH, 'temp')
IMG_PATH = os.path.join(DATA_PATH, "icon.png")
AGENT_LOG_DIR = os.path.join(DATA_PATH, "agent")
