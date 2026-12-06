import os
import pickle
from datetime import datetime, timedelta
import sys
# 添加项目根目录到系统路径
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
# 导入DATA_PATH
from server.app.core_tool.core.global_params import DATA_PATH
def reset_refresh_date():
    """将刷新状态文件中的日期推前一天"""
    state_file = os.path.join(DATA_PATH, 'refresh_state.pkl')
    if not os.path.exists(state_file):
        print(f"刷新状态文件不存在: {state_file}")
        return False
    try:
        # 读取当前状态
        with open(state_file, 'rb') as f:
            state = pickle.load(f)
        print(f"当前刷新日期: {state['date']}")
        # 修改日期（推前一天）
        if isinstance(state, dict):
            if isinstance(state['date'], datetime):
                state['date'] = state['date'] - timedelta(days=1)
            else:
                state['date'] = datetime.combine(state['date'], datetime.min.time()) - timedelta(days=1)
            
            # 更新时间戳
            state['timestamp'] = (datetime.now() - timedelta(days=1)).timestamp()
        
        # 保存修改后的状态
        with open(state_file, 'wb') as f:
            pickle.dump(state, f)
        
        print(f"刷新日期已成功推前一天，新日期: {state['date']}")
        return True
    
    except Exception as e:
        print(f"修改刷新日期失败: {e}")
        return False

if __name__ == "__main__":
    reset_refresh_date()
