import os
from server import start_server
os.environ["CUDA_VISIBLE_DEVICES"] = "0"
if __name__ == '__main__':
    start_server()
# 解析LLM响应失败