
def llm_translate(user_input='', lang_code='ch'):
    """
    翻译功能实现
    :param user_input: 用户输入的文本
    :param lang_code: 识别语言代码 'ch'(中文), 'en'(英文), 'japan'(日文)
    :return: 翻译后的文本
    """
    if not user_input:
        return ""
    try:
        # 导入翻译模块
        from server.app.extend_util.standalone_ocr_translator import translate_text
        # 根据识别语言设置源语言
        from_lang = 'auto'  # 默认自动检测
        if lang_code == 'ch':
            from_lang = 'zh'
        elif lang_code == 'en':
            from_lang = 'en'
        elif lang_code == 'japan':
            from_lang = 'jp'
        
        # 设置目标语言 - 如果源语言是中文则翻译为英文，否则翻译为中文
        to_lang = 'en' if from_lang == 'zh' else 'zh'
        
        # 调用翻译API
        translated = translate_text(user_input, from_lang=from_lang, to_lang=to_lang)
        
        # 返回翻译结果
        return translated
    except Exception as e:
        print(f"翻译出错: {str(e)}")
        return f"翻译失败: {str(e)}"
