import base64
import io
import os
import requests
import threading
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI
from PIL import Image

from server.app.core_tool.core.llm_error_handling import (
    format_llm_exception,
    resolve_retry_attempts,
    resolve_retry_delay_seconds,
    run_llm_request,
)


_OPENAI_CLIENTS: dict[tuple[str, str], OpenAI] = {}
_OPENAI_CLIENTS_LOCK = threading.Lock()


def _get_openai_client(*, base_url: str, api_key: str) -> OpenAI:
    """Reuse HTTP clients so each LLM call does not pay SDK/proxy setup again."""
    cache_key = (str(base_url), str(api_key))
    with _OPENAI_CLIENTS_LOCK:
        client = _OPENAI_CLIENTS.get(cache_key)
        if client is None:
            client = OpenAI(base_url=base_url, api_key=api_key)
            _OPENAI_CLIENTS[cache_key] = client
        return client


def _extract_json_object(text: str) -> str:
    if not text:
        return text
    start = text.find("{")
    if start == -1:
        return text
    in_string = False
    escape = False
    depth = 0
    for idx in range(start, len(text)):
        ch = text[idx]
        if in_string:
            if escape:
                escape = False
                continue
            if ch == "\\":
                escape = True
                continue
            if ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : idx + 1]
    return text
def _load_project_env() -> None:
    candidate_files = []
    current = Path(__file__).resolve()
    for parent in [current.parent, *current.parents]:
        candidate_files.append(parent / ".env")
        candidate_files.append(parent / "server" / ".env")
    seen: set[str] = set()
    for path in candidate_files:
        key = str(path.resolve())
        if key in seen:
            continue
        seen.add(key)
        if path.exists():
            load_dotenv(dotenv_path=str(path), override=False)
_load_project_env()
ollama_client = None
def _resolve_chat_timeout_seconds() -> float:
    raw = str(
        os.getenv("AGENT_TOOLKIT_LLM_TIMEOUT_SECONDS")
        or os.getenv("SYSTEM_LLM_TIMEOUT_SECONDS")
        or os.getenv("LLM_TIMEOUT_SECONDS")
        or "180"
    ).strip()
    try:
        value = float(raw)
    except Exception:
        value = 180.0
    return max(10.0, value)
def _resolve_chat_retry_attempts(flag: int) -> int:
    if flag == 0:
        return resolve_retry_attempts(
            "TOOL_LLM_RETRY_ATTEMPTS",
            "LLM_RETRY_ATTEMPTS",
            default=2,
        )
    return resolve_retry_attempts(
        "SYSTEM_LLM_RETRY_ATTEMPTS",
        "LLM_RETRY_ATTEMPTS",
        default=2,
    )
def _resolve_chat_retry_delay_seconds(flag: int) -> float:
    if flag == 0:
        return resolve_retry_delay_seconds(
            "TOOL_LLM_RETRY_DELAY_SECONDS",
            "LLM_RETRY_DELAY_SECONDS",
            default=1.5,
        )
    return resolve_retry_delay_seconds(
        "SYSTEM_LLM_RETRY_DELAY_SECONDS",
        "LLM_RETRY_DELAY_SECONDS",
        default=1.5,
    )
def Chat_llm_raw(
    message,
    prompt,
    history=None,
    flag=1,
    api_key=None,
    base_url=None,
    model_name=None,
    json_mode=False,
    temperature=None,
):
    """
    Raw LLM call (no JSON extraction).
    Use this for pure-text generations such as reports and plans.
    Optional api_key/base_url/model_name override env vars (for per-agent model config).
    ``temperature`` is optional; when omitted the provider default is used.
    """
    try:
        use_ollama = os.getenv("USE_OLLAMA", "false").lower() == "true"
        if use_ollama:
            return call_local_ollama(
                message,
                prompt,
                history,
                flag,
                model_name=model_name,
                json_mode=json_mode,
            )

        if flag == 0:
            api_key = api_key or os.getenv("TOOL_LLM_API_KEY", os.getenv("LLM_API_KEY"))
            base_url = base_url or os.getenv("TOOL_LLM_BASE_URL", os.getenv("LLM_BASE_URL", "https://api.siliconflow.cn/v1"))
            model_name = model_name or os.getenv("TOOL_LLM_MODEL_NAME", "THUDM/GLM-4-9B-0414")
            scope = "core.chat_llm_raw.tool"
        else:
            api_key = api_key or os.getenv("SYSTEM_LLM_API_KEY", os.getenv("LLM_API_KEY"))
            base_url = base_url or os.getenv(
                "SYSTEM_LLM_BASE_URL",
                os.getenv("LLM_BASE_URL", "https://api.siliconflow.cn/v1"),
            )
            model_name = model_name or os.getenv("SYSTEM_LLM_MODEL_NAME", "THUDM/GLM-4-9B-0414")
            scope = "core.chat_llm_raw.system"
        if not api_key:
            return "LLM API密钥未配置，请在配置界面中设置"

        messages = [{"role": "system", "content": prompt}]
        if history:
            messages[0]["content"] += f"\n\n历史对话：\n{history}"
        messages.append({"role": "user", "content": message})

        client = _get_openai_client(base_url=base_url, api_key=api_key)
        extra = {}
        model_l = str(model_name or "").lower()
        if "qwen3" in model_l:
            extra["extra_body"] = {"enable_thinking": False}
        elif "deepseek" in model_l:
            # DeepSeek V4 thinking defaults ON; disable for simple chat/json paths.
            extra["extra_body"] = {"thinking": {"type": "disabled"}}
        if json_mode:
            # API-level syntax guarantee for routing/planning calls.  The
            # prompt still owns the semantic schema and tool choice.
            extra["response_format"] = {"type": "json_object"}
            extra["max_tokens"] = 4096
        if temperature is not None:
            try:
                extra["temperature"] = float(temperature)
            except (TypeError, ValueError):
                pass

        completion = run_llm_request(
            lambda: client.chat.completions.create(
                model=model_name,
                messages=messages,
                timeout=_resolve_chat_timeout_seconds(),
                **extra,
            ),
            scope=scope,
            provider=base_url,
            model=model_name,
            attempts=_resolve_chat_retry_attempts(flag),
            delay_seconds=_resolve_chat_retry_delay_seconds(flag),
        )
        return completion.choices[0].message.content or ""
    except Exception as e:
        return f"LLM服务调用失败: {format_llm_exception(e)}"


def Chat_llm(message, prompt, history=None, flag=1, api_key=None, base_url=None, model_name=None):
    """LLM 对话函数，支持工具 LLM 与系统 LLM 两种模式。可选参数可覆盖环境变量（用于每个智能体独立模型配置）。"""
    try:
        return _extract_json_object(Chat_llm_raw(message, prompt, history, flag, api_key=api_key, base_url=base_url, model_name=model_name))
    except Exception as e:
        return _extract_json_object(f"LLM服务调用失败: {format_llm_exception(e)}")


def Chat_llm_json(message, prompt, history=None, flag=1, api_key=None, base_url=None, model_name=None):
    """Structured call using the provider's native JSON output mode."""
    try:
        raw = Chat_llm_raw(
            message, prompt, history, flag=flag, api_key=api_key, base_url=base_url,
            model_name=model_name, json_mode=True,
        )
        # Never turn an array of actions into its first executable object.
        if "[" in raw.partition("{")[0]:
            return raw
        return _extract_json_object(raw)
    except Exception as e:
        return _extract_json_object(f"LLM服务调用失败: {format_llm_exception(e)}")


def call_local_ollama(
    message,
    prompt,
    history=None,
    flag=0,
    host="http://localhost:11434",
    model_name=None,
    json_mode=False,
):
    """调用本地 Ollama 服务。"""
    try:
        try:
            response = requests.get(f"{host}/api/tags", timeout=5)
            if response.status_code != 200:
                return "本地Ollama服务未启动，请先启动Ollama服务"
        except requests.exceptions.RequestException:
            return "无法连接到本地Ollama服务，请检查服务是否启动"

        if model_name:
            pass
        elif flag == 0:
            model_name = os.getenv("OLLAMA_TOOL_MODEL", "glm4")
        else:
            model_name = os.getenv("OLLAMA_SYSTEM_MODEL", "glm4")

        full_message = prompt
        if history:
            full_message += f"\n\n历史对话：\n{history}"
        full_message += f"\n\n用户：{message}"

        api_url = f"{host}/api/generate"
        payload = {
            "model": model_name,
            "prompt": full_message,
            "stream": False,
        }
        if json_mode:
            payload["format"] = "json"

        response = requests.post(api_url, json=payload, timeout=60)
        if response.status_code == 200:
            result = response.json()
            return result.get("response", "模型返回为空")
        return f"Ollama API调用失败，状态码：{response.status_code}"
    except requests.exceptions.Timeout:
        return "Ollama服务响应超时，请稍后重试"
    except requests.exceptions.RequestException as e:
        return f"网络请求错误：{str(e)}"
    except Exception as e:
        return f"本地Ollama调用失败：{str(e)}"
def Chat_vision(image_path, message, prompt="", model_name=None):
    """与视觉模型对话。"""
    try:
        def convert_image_to_base64(img_path):
            try:
                with Image.open(img_path) as img:
                    byte_arr = io.BytesIO()
                    if img.mode == "RGBA":
                        img = img.convert("RGB")
                    img.save(byte_arr, format="JPEG")
                    return base64.b64encode(byte_arr.getvalue()).decode("utf-8")
            except Exception as e:
                print(f"图片转换错误: {str(e)}")
                return None
    
        base64_image = convert_image_to_base64(image_path)
        if not base64_image:
            return "图片转换失败，请检查图片格式"

        api_key = os.getenv("VISION_LLM_API_KEY", os.getenv("LLM_API_KEY"))
        base_url = os.getenv("VISION_LLM_BASE_URL", os.getenv("LLM_BASE_URL", "https://api.siliconflow.cn/v1"))
        if model_name is None:
            model_name = os.getenv("VISION_LLM_MODEL_NAME", "Qwen/Qwen3-VL-8B-Instruct")

        if not api_key:
            return "视觉LLM API密钥未配置，请在配置界面中设置"

        client = _get_openai_client(base_url=base_url, api_key=api_key)

        messages = []
        if prompt:
            messages.append({"role": "system", "content": prompt})
        messages.append(
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/jpeg;base64,{base64_image}",
                            "detail": "high",
                        },
                    },
                    {
                        "type": "text",
                        "text": message,
                    },
                ],
            }
        )

        response = run_llm_request(
            lambda: client.chat.completions.create(model=model_name, messages=messages),
            scope="core.chat_vision",
            provider=base_url,
            model=model_name,
            attempts=resolve_retry_attempts("VISION_LLM_RETRY_ATTEMPTS", "LLM_RETRY_ATTEMPTS", default=2),
            delay_seconds=resolve_retry_delay_seconds(
                "VISION_LLM_RETRY_DELAY_SECONDS",
                "LLM_RETRY_DELAY_SECONDS",
                default=1.5,
            ),
        )
        return response.choices[0].message.content
    except Exception as e:
        return f"视觉模型对话失败: {format_llm_exception(e)}"
