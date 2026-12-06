import os
import time
import hashlib
import random
import threading
import requests
from tkinter import messagebox
from PIL import Image
import numpy as np
from server.app.extend_util.global_params import TEMP_PATH
from server.app.core_tool.services.translation_config import (
    get_baidu_translate_credentials,
    get_translation_service_status,
)
os.makedirs(TEMP_PATH, exist_ok=True)
# 支持的语言列表
SUPPORTED_LANGUAGES = {
    'ch': '中文',
    'en': '英文',
    'fr': '法语',
    'german': '德语',
    'japan': '日语',
    'korean': '韩语',
    'ru': '俄语',
    'it': '意大利语',
    'spanish': '西班牙语',
    'pt': '葡萄牙语',
    'ar': '阿拉伯语',
    'mul': '多语种'
}
# OCR模型缓存
ocr_models = {}
ocr_lock = threading.Lock()
def get_ocr_model(lang='ch'):
    """获取或创建OCR模型，支持多语言"""
    global ocr_models
    # 延迟导入PaddleOCR
    try:
        from paddleocr import PaddleOCR
    except ImportError:
        messagebox.showerror("错误", "请安装PaddleOCR: pip install paddleocr")
        return None
    with ocr_lock:
        if lang not in ocr_models:
            print(f"初始化 {SUPPORTED_LANGUAGES.get(lang, lang)} OCR模型...")
            # 使用PaddleOCR，设置使用CPU，并指定语言
            ocr_models[lang] = PaddleOCR(use_angle_cls=True, lang=lang, use_gpu=False)
            print(f"{SUPPORTED_LANGUAGES.get(lang, lang)} OCR模型初始化完成")
        return ocr_models[lang]
def translate_text(text, from_lang='auto', to_lang='zh'):
    """使用百度翻译API翻译文本"""
    if not text.strip():
        return "无文本内容"

    status = get_translation_service_status()
    if not status.get("configured"):
        missing = ", ".join(status.get("missing_keys") or [])
        raise RuntimeError(f"翻译服务未配置，请在设置页或 server/.env 中填写：{missing}")

    try:
        app_id, secret_key, endpoint = get_baidu_translate_credentials()
        salt = str(random.randint(32768, 65536))
        sign = hashlib.md5((app_id + text + salt + secret_key).encode()).hexdigest()
        headers = {'Content-Type': 'application/x-www-form-urlencoded'}
        payload = {
            'appid': app_id,
            'q': text,
            'from': from_lang,
            'to': to_lang,
            'salt': salt,
            'sign': sign
        }
        response = requests.post(
            endpoint,
            headers=headers,
            data=payload,
            timeout=15,
        )
        response.raise_for_status()
        result = response.json()
        if 'trans_result' in result:
            translated_lines = [
                str(item.get('dst') or '').strip()
                for item in result.get('trans_result') or []
                if str(item.get('dst') or '').strip()
            ]
            return "\n".join(translated_lines)
        raise RuntimeError(result.get('error_msg') or result.get('error_code') or '未知错误')
    except Exception as e:
        raise RuntimeError(str(e)) from e
def process_image_region(image_path, region, ocr_lang='ch', translate_to='zh'):
    """处理图片的指定区域，进行OCR识别和翻译"""
    try:
        # 打开图片
        img = Image.open(image_path)
        # 裁剪区域
        x, y, width, height = region['x'], region['y'], region['width'], region['height']
        cropped_img = img.crop((x, y, x + width, y + height))
        # 保存裁剪区域用于调试
        crop_path = os.path.join(TEMP_PATH, f"crop_{int(time.time())}_{random.randint(1000, 9999)}.png")
        cropped_img.save(crop_path)
        # 获取OCR模型
        ocr = get_ocr_model(ocr_lang)
        if ocr is None:
            return {
                "original": "",
                "translated": "OCR模型加载失败",
                "region": region,
                "crop_path": os.path.basename(crop_path)
            }
        # OCR识别
        result = ocr.ocr(np.array(cropped_img), cls=True)
        # 提取文本
        text = ""
        if result and result[0]:
            for line in result[0]:
                if line[1][0]:  # 文本内容
                    text += line[1][0] + "\n"
        text = text.strip()
        
        if not text:
            return {
                "original": "",
                "translated": "无法识别文字",
                "region": region,
                "crop_path": os.path.basename(crop_path)
            }
        
        translated = ""
        translation_error = ""
        if translate_to:
            try:
                translated = translate_text(text, from_lang='auto', to_lang=translate_to)
            except Exception as exc:
                translation_error = str(exc)
        return {
            "original": text,
            "translated": translated,
            "translation_error": translation_error,
            "region": region,
            "crop_path": os.path.basename(crop_path)
        }
    except Exception as e:
        return {
            "original": "",
            "translated": f"处理出错: {str(e)}",
            "region": region,
            "crop_path": ""
        }

def process_full_image(image_path, ocr_lang='ch', translate_to='zh'):
    """处理完整图片，进行OCR识别和翻译"""
    # 定义完整图片的区域
    img = Image.open(image_path)
    width, height = img.size
    region = {
        'x': 0,
        'y': 0,
        'width': width,
        'height': height
    }
    return process_image_region(image_path, region, ocr_lang, translate_to)

#
# class OCRTranslatorApp:
#     """OCR翻译器窗口应用"""
#
#     def __init__(self, root):
#         self.root = root
#         self.root.title("OCR翻译工具")
#         self.root.geometry("1200x800")
#         self.root.minsize(800, 600)
#
#         # 设置窗口图标
#         try:
#             icon_path = os.path.join(os.path.dirname(__file__), "../..", "..", "static", "favicon.ico")
#             if os.path.exists(icon_path):
#                 self.root.iconbitmap(icon_path)
#         except Exception:
#             pass
#
#         # 创建主框架
#         self.main_frame = ttk.Frame(self.root)
#         self.main_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
#
#         # 创建左侧面板（图片显示和选择）
#         self.left_frame = ttk.Frame(self.main_frame)
#         self.left_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
#
#         # 创建右侧面板（翻译结果）
#         self.right_frame = ttk.Frame(self.main_frame, width=400)  # 将width设置为Frame的属性
#         self.right_frame.pack(side=tk.RIGHT, fill=tk.BOTH, expand=False, padx=(10, 0))
#         self.right_frame.pack_propagate(False)  # 防止子组件影响Frame的大小
#
#         # 创建顶部工具栏
#         self.toolbar = ttk.Frame(self.left_frame)
#         self.toolbar.pack(fill=tk.X, pady=(0, 10))
#
#         # 添加图片选择按钮
#         self.btn_open = ttk.Button(self.toolbar, text="打开图片", command=self.open_image)
#         self.btn_open.pack(side=tk.LEFT, padx=(0, 5))
#
#         # 添加语言选择下拉框
#         ttk.Label(self.toolbar, text="OCR语言:").pack(side=tk.LEFT, padx=(10, 5))
#         self.ocr_lang_var = tk.StringVar(value="ch")
#         self.ocr_lang_combo = ttk.Combobox(self.toolbar, textvariable=self.ocr_lang_var, width=10)
#         self.ocr_lang_combo['values'] = list(SUPPORTED_LANGUAGES.keys())
#         self.ocr_lang_combo.pack(side=tk.LEFT, padx=(0, 10))
#
#         ttk.Label(self.toolbar, text="翻译到:").pack(side=tk.LEFT, padx=(10, 5))
#         self.translate_to_var = tk.StringVar(value="zh")
#         self.translate_to_combo = ttk.Combobox(self.toolbar, textvariable=self.translate_to_var, width=10)
#         self.translate_to_combo['values'] = ["zh", "en", "jp", "kor", "fra", "spa", "ru", "de"]
#         self.translate_to_combo.pack(side=tk.LEFT, padx=(0, 10))
#
#         # 添加保存结果按钮
#         self.btn_save = ttk.Button(self.toolbar, text="保存结果", command=self.save_results)
#         self.btn_save.pack(side=tk.RIGHT)
#
#         # 创建图片显示区域
#         self.canvas_frame = ttk.Frame(self.left_frame)
#         self.canvas_frame.pack(fill=tk.BOTH, expand=True)
#
#         # 创建滚动条
#         self.h_scrollbar = ttk.Scrollbar(self.canvas_frame, orient=tk.HORIZONTAL)
#         self.h_scrollbar.pack(side=tk.BOTTOM, fill=tk.X)
#
#         self.v_scrollbar = ttk.Scrollbar(self.canvas_frame)
#         self.v_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
#
#         # 创建画布
#         self.canvas = tk.Canvas(
#             self.canvas_frame,
#             xscrollcommand=self.h_scrollbar.set,
#             yscrollcommand=self.v_scrollbar.set,
#             bg="lightgray"
#         )
#         self.canvas.pack(fill=tk.BOTH, expand=True)
#
#         # 配置滚动条
#         self.h_scrollbar.config(command=self.canvas.xview)
#         self.v_scrollbar.config(command=self.canvas.yview)
#
#         # 创建右侧翻译结果区域
#         result_header = ttk.Frame(self.right_frame)
#         result_header.pack(fill=tk.X, pady=(0, 10))
#
#         ttk.Label(result_header, text="翻译结果", font=("Arial", 12, "bold")).pack(side=tk.LEFT)
#
#         # 添加删除所有结果按钮
#         ttk.Button(result_header, text="删除所有", command=self.clear_all).pack(side=tk.RIGHT)
#
#         # 创建翻译结果滚动区域
#         self.result_frame = ttk.Frame(self.right_frame)
#         self.result_frame.pack(fill=tk.BOTH, expand=True)
#
#         self.result_canvas = tk.Canvas(self.result_frame, bg="white")
#         self.result_scrollbar = ttk.Scrollbar(self.result_frame, orient=tk.VERTICAL, command=self.result_canvas.yview)
#         self.result_canvas.configure(yscrollcommand=self.result_scrollbar.set)
#
#         self.result_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
#         self.result_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
#
#         self.results_container = ttk.Frame(self.result_canvas)
#         self.result_canvas.create_window((0, 0), window=self.results_container, anchor="nw", tags="results_container")
#
#         self.results_container.bind("<Configure>", lambda e: self.result_canvas.configure(
#             scrollregion=self.result_canvas.bbox("all")
#         ))
#
#         # 初始化变量
#         self.image = None
#         self.photo = None
#         self.image_path = None
#         self.image_filename = None
#         self.current_rect = None
#         self.start_x = None
#         self.start_y = None
#         self.selected_regions = []
#         self.translation_results = []
#         self.rect_objects = []
#
#         # 绑定画布事件
#         self.canvas.bind("<ButtonPress-1>", self.on_mouse_down)
#         self.canvas.bind("<B1-Motion>", self.on_mouse_drag)
#         self.canvas.bind("<ButtonRelease-1>", self.on_mouse_up)
#
#         # 状态栏
#         self.status_var = tk.StringVar(value="就绪")
#         self.status_bar = ttk.Label(self.root, textvariable=self.status_var, relief=tk.SUNKEN, anchor=tk.W)
#         self.status_bar.pack(side=tk.BOTTOM, fill=tk.X)
#
#         # 设置窗口关闭事件
#         self.root.protocol("WM_DELETE_WINDOW", self.on_close)
#
#         # 添加窗口大小变化事件处理
#         self.root.bind("<Configure>", self.on_window_resize)
#
#     def on_window_resize(self, event):
#         """处理窗口大小变化事件"""
#         # 仅处理主窗口的大小变化，忽略子组件的变化
#         if event.widget == self.root and self.image:
#             # 延迟执行以避免频繁刷新
#             self.root.after(100, self.resize_image)
#
#     def resize_image(self):
#         """根据窗口大小调整图片显示"""
#         if not self.image:
#             return
#
#         # 获取画布和图片尺寸
#         canvas_width = self.canvas_frame.winfo_width()
#         canvas_height = self.canvas_frame.winfo_height()
#         img_width, img_height = self.image.size
#
#         # 如果画布尚未完全初始化，不进行处理
#         if canvas_width <= 1 or canvas_height <= 1:
#             return
#
#         # 调整画布大小以适应图片
#         self.canvas.config(scrollregion=(0, 0, img_width, img_height))
#
#         # 确保图片可见
#         self.canvas.xview_moveto(0)
#         self.canvas.yview_moveto(0)
#
#     def open_image(self):
#         """打开图片文件"""
#         file_path = filedialog.askopenfilename(
#             title="选择图片",
#             filetypes=[("图片文件", "*.png *.jpg *.jpeg *.bmp *.gif")]
#         )
#
#         if not file_path:
#             return
#
#         try:
#             # 清除当前选择和结果
#             self.clear_selections()
#             self.clear_results()
#
#             # 加载图片
#             self.image_path = file_path
#             self.image_filename = os.path.basename(file_path)
#             self.image = Image.open(file_path)
#
#             # 获取画布和图片尺寸
#             canvas_width = self.canvas_frame.winfo_width()
#             canvas_height = self.canvas_frame.winfo_height()
#             img_width, img_height = self.image.size
#
#             # 调整画布大小以适应图片
#             self.canvas.config(scrollregion=(0, 0, img_width, img_height))
#
#             # 计算缩放比例，确保图片完整显示
#             scale_width = canvas_width / img_width if canvas_width > 0 else 1
#             scale_height = canvas_height / img_height if canvas_height > 0 else 1
#             scale = min(scale_width, scale_height, 1.0)  # 不放大图片，只缩小
#
#             # 如果画布尚未完全初始化，使用默认值
#             if canvas_width <= 1 or canvas_height <= 1:
#                 # 获取主窗口大小的一半作为参考
#                 canvas_width = self.root.winfo_width() * 0.6
#                 canvas_height = self.root.winfo_height() * 0.8
#                 scale_width = canvas_width / img_width if canvas_width > 0 else 1
#                 scale_height = canvas_height / img_height if canvas_height > 0 else 1
#                 scale = min(scale_width, scale_height, 1.0)
#
#             # 显示图片
#             self.photo = ImageTk.PhotoImage(self.image)
#             self.canvas.create_image(0, 0, anchor=tk.NW, image=self.photo, tags="image")
#
#             # 居中显示图片
#             self.canvas.xview_moveto((img_width - canvas_width/scale) / (2 * img_width)) if img_width > canvas_width/scale else None
#             self.canvas.yview_moveto((img_height - canvas_height/scale) / (2 * img_height)) if img_height > canvas_height/scale else None
#
#             self.status_var.set(f"已加载图片: {self.image_filename}")
#         except Exception as e:
#             messagebox.showerror("错误", f"无法打开图片: {str(e)}")
#
#     def on_mouse_down(self, event):
#         """鼠标按下事件"""
#         if not self.image:
#             return
#
#         # 获取画布上的坐标
#         canvas_x = self.canvas.canvasx(event.x)
#         canvas_y = self.canvas.canvasy(event.y)
#
#         self.start_x = canvas_x
#         self.start_y = canvas_y
#
#         # 创建新矩形
#         self.current_rect = self.canvas.create_rectangle(
#             canvas_x, canvas_y, canvas_x, canvas_y,
#             outline="red", width=2, tags="selection"
#         )
#
#     def on_mouse_drag(self, event):
#         """鼠标拖动事件"""
#         if not self.current_rect:
#             return
#
#         # 获取画布上的坐标
#         canvas_x = self.canvas.canvasx(event.x)
#         canvas_y = self.canvas.canvasy(event.y)
#
#         # 更新矩形
#         self.canvas.coords(self.current_rect, self.start_x, self.start_y, canvas_x, canvas_y)
#
#     def on_mouse_up(self, event):
#         """鼠标释放事件"""
#         if not self.current_rect:
#             return
#
#         # 获取画布上的坐标
#         canvas_x = self.canvas.canvasx(event.x)
#         canvas_y = self.canvas.canvasy(event.y)
#
#         # 获取矩形坐标
#         x1, y1, x2, y2 = self.canvas.coords(self.current_rect)
#
#         # 确保坐标正确（左上角和右下角）
#         x1, x2 = min(x1, x2), max(x1, x2)
#         y1, y2 = min(y1, y2), max(y1, y2)
#
#         # 如果选择区域太小，则忽略
#         if abs(x2 - x1) < 10 or abs(y2 - y1) < 10:
#             self.canvas.delete(self.current_rect)
#             self.current_rect = None
#             return
#
#         # 更新矩形坐标
#         self.canvas.coords(self.current_rect, x1, y1, x2, y2)
#
#         # 添加到选择区域列表
#         region_id = len(self.selected_regions)
#         region = {
#             'id': region_id,
#             'x': int(x1),
#             'y': int(y1),
#             'width': int(x2 - x1),
#             'height': int(y2 - y1)
#         }
#         self.selected_regions.append(region)
#         self.rect_objects.append(self.current_rect)
#
#         # 添加区域编号
#         self.canvas.create_text(
#             x1 + 5, y1 + 5,
#             text=str(region_id),
#             fill="red",
#             font=("Arial", 12, "bold"),
#             anchor=tk.NW,
#             tags=f"text_{region_id}"
#         )
#
#         # 开始OCR和翻译
#         self.process_region(region)
#
#         # 重置当前矩形
#         self.current_rect = None
#
#     def process_region(self, region):
#         """处理选定区域的OCR和翻译"""
#         if not self.image_path:
#             return
#
#         self.status_var.set(f"正在处理区域 {region['id']}...")
#
#         # 创建处理线程
#         def process_thread():
#             try:
#                 result = process_image_region(
#                     self.image_path,
#                     region,
#                     ocr_lang=self.ocr_lang_var.get(),
#                     translate_to=self.translate_to_var.get()
#                 )
#
#                 # 在主线程中更新UI
#                 self.root.after(0, lambda: self.add_result(result))
#             except Exception as e:
#                 self.root.after(0, lambda: messagebox.showerror("处理错误", str(e)))
#                 self.root.after(0, lambda: self.status_var.set("处理出错"))
#
#         # 启动线程
#         thread = threading.Thread(target=process_thread)
#         thread.daemon = True
#         thread.start()
#
#     def add_result(self, result):
#         """添加翻译结果到右侧面板"""
#         region_id = result.get('region', {}).get('id', len(self.translation_results))
#
#         # 创建结果框架
#         result_frame = ttk.Frame(self.results_container, relief=tk.RAISED, borderwidth=1)
#         result_frame.pack(fill=tk.X, expand=True, pady=(0, 10), padx=5)
#
#         # 添加标题和删除按钮
#         header_frame = ttk.Frame(result_frame)
#         header_frame.pack(fill=tk.X, padx=5, pady=5)
#
#         # 添加区域标题
#         ttk.Label(header_frame, text=f"区域 {region_id}", font=("Arial", 10, "bold")).pack(side=tk.LEFT)
#
#         # 创建删除按钮 - 修改这部分确保按钮显示
#         delete_btn = ttk.Button(
#             header_frame,
#             text="删除",
#             command=lambda r=region_id, f=result_frame: self.delete_result(r, f)
#         )
#         delete_btn.pack(side=tk.RIGHT, padx=5)
#
#         # 添加原文
#         ttk.Label(result_frame, text="原文:").pack(anchor=tk.W, padx=5)
#         original_text = tk.Text(result_frame, height=4, wrap=tk.WORD)
#         original_text.insert(tk.END, result.get('original', ''))
#         original_text.config(state=tk.DISABLED)
#         original_text.pack(fill=tk.X, padx=5, pady=(0, 5))
#
#         # 添加翻译
#         ttk.Label(result_frame, text="翻译:").pack(anchor=tk.W, padx=5)
#         translated_text = tk.Text(result_frame, height=4, wrap=tk.WORD)
#         translated_text.insert(tk.END, result.get('translated', ''))
#         translated_text.config(state=tk.DISABLED)
#         translated_text.pack(fill=tk.X, padx=5, pady=(0, 5))
#
#         # 保存结果
#         self.translation_results.append({
#             'id': region_id,
#             'result': result,
#             'frame': result_frame
#         })
#
#         # 更新状态
#         self.status_var.set(f"区域 {region_id} 处理完成")
#
#         # 更新滚动区域
#         self.results_container.update_idletasks()
#         self.result_canvas.configure(scrollregion=self.result_canvas.bbox("all"))
#
#     def delete_result(self, region_id, frame):
#         """删除翻译结果"""
#         # 删除结果框架
#         frame.destroy()
#
#         # 删除画布上的选择框和文本
#         for i, region in enumerate(self.selected_regions):
#             if region['id'] == region_id:
#                 if i < len(self.rect_objects):
#                     self.canvas.delete(self.rect_objects[i])
#                     self.rect_objects.pop(i)
#                 self.canvas.delete(f"text_{region_id}")
#                 self.selected_regions.pop(i)
#                 break
#
#         # 从结果列表中删除
#         for i, result in enumerate(self.translation_results):
#             if result['id'] == region_id:
#                 self.translation_results.pop(i)
#                 break
#
#         # 更新状态
#         self.status_var.set(f"已删除区域 {region_id}")
#
#     def clear_selections(self):
#         """清除所有选择区域"""
#         self.canvas.delete("selection")
#         for i in range(len(self.selected_regions)):
#             self.canvas.delete(f"text_{i}")
#         self.selected_regions = []
#         self.rect_objects = []
#
#     def clear_results(self):
#         """清除所有翻译结果"""
#         for widget in self.results_container.winfo_children():
#             widget.destroy()
#         self.translation_results = []
#
#     def clear_all(self):
#         """删除所有翻译结果和选择区域"""
#         if not self.translation_results and not self.selected_regions:
#             messagebox.showinfo("提示", "没有可删除的翻译结果")
#             return
#
#         if messagebox.askyesno("确认", "确定要删除所有翻译结果和选择区域吗?"):
#             # 清除所有选择区域
#             self.clear_selections()
#             # 清除所有翻译结果
#             self.clear_results()
#             self.status_var.set("已删除所有翻译结果和选择区域")
#
#     def save_results(self):
#         """保存翻译结果"""
#         if not self.translation_results:
#             messagebox.showinfo("提示", "没有可保存的翻译结果")
#             return
#
#         try:
#             # 创建保存目录
#             save_dir = os.path.join(TEMP_PATH, "translations")
#             os.makedirs(save_dir, exist_ok=True)
#
#             # 生成文件名
#             timestamp = time.strftime("%Y%m%d%H%M%S")
#             filename = f"translation_{timestamp}.json"
#             file_path = os.path.join(save_dir, filename)
#
#             # 准备保存数据
#             save_data = {
#                 "image": self.image_filename,
#                 "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
#                 "translations": []
#             }
#
#             for result in self.translation_results:
#                 save_data["translations"].append({
#                     "id": result["id"],
#                     "region": result["result"]["region"],
#                     "original": result["result"]["original"],
#                     "translated": result["result"]["translated"]
#                 })
#
#             # 保存到文件
#             with open(file_path, "w", encoding="utf-8") as f:
#                 json.dump(save_data, f, ensure_ascii=False, indent=2)
#
#             messagebox.showinfo("成功", f"翻译结果已保存到:\n{file_path}")
#             self.status_var.set(f"已保存翻译结果到 {filename}")
#         except Exception as e:
#             messagebox.showerror("保存失败", str(e))
#
#     def on_close(self):
#         """窗口关闭事件"""
#         if messagebox.askokcancel("退出", "确定要关闭OCR翻译工具吗?"):
#             self.root.destroy()
#
# def show_ocr_translator_app():
#     """直接显示OCR翻译器应用（用于测试）"""
#     try:
#         root = tk.Tk()
#         app = OCRTranslatorApp(root)
#         root.mainloop()
#         return True
#     except Exception as e:
#         print(f"OCR翻译器应用启动失败: {e}")
#         return False
#
# def launch_ocr_translator():
#     """启动OCR翻译器窗口"""
#     # 检查是否已有实例在运行
#     for thread in threading.enumerate():
#         if thread.name == "OCRTranslatorWindow":
#             print("OCR翻译器窗口已在运行")
#             return False
#
#     # 创建新线程运行窗口
#     def run_app():
#         try:
#             root = tk.Tk()
#             app = OCRTranslatorApp(root)
#             root.mainloop()
#         except Exception as e:
#             print(f"OCR翻译器窗口运行出错: {e}")
#
#     thread = threading.Thread(target=run_app, name="OCRTranslatorWindow")
#     thread.daemon = True
#     thread.start()
#     return True
#
# # 直接运行时启动应用
# if __name__ == "__main__":
#     show_ocr_translator_app()
