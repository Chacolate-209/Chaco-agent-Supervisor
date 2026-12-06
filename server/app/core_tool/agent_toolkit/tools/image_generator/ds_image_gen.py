import os
import uuid


class DSImageGenerator:

    def __init__(self, config, temp_dir: str):
        self.config = config
        self.temp_dir = temp_dir
        os.makedirs(self.temp_dir, exist_ok=True)

    async def generate_image(
        self,
        positive_prompt: str,
        negative_prompt: str = None,
        size: str = None,
        ratio: str = None,
        **kwargs,
    ) -> str:
        try:
            import aiohttp
        except ImportError as e:
            raise RuntimeError("Missing dependency: aiohttp") from e

        image_generator = self.config.tools.image_generator
        base_url = (
            getattr(image_generator, "base_url", None)
            or "https://dashscope.aliyuncs.com/compatible-mode"
        ).strip("/")
        api_key = getattr(image_generator, "api_key", None)
        model_id = getattr(image_generator, "model", None)
        if not api_key:
            raise ValueError("tools.image_generator.api_key is required")
        if not model_id:
            raise ValueError("tools.image_generator.model is required")

        task_id = str(uuid.uuid4())[:8]
        output_file = os.path.join(self.temp_dir, f"{task_id}.png")
        request_url = f"{base_url}/v1/chat/completions"

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        request_body = {
            "model": model_id,
            "dashscope_extend_params": {
                "provider": "b",
                "using_native_protocol": True,
            },
            "stream": False,
            "contents": {
                "role": "USER",
                "parts": {"text": positive_prompt},
            },
            "generationConfig": {
                "responseModalities": ["TEXT", "IMAGE"],
                "image_config": {"aspect_ratio": ratio},
            },
        }
        if negative_prompt:
            request_body["negative_prompt"] = negative_prompt
        if size:
            request_body.setdefault("generationConfig", {}).setdefault("image_config", {})[
                "size"
            ] = size

        async with aiohttp.ClientSession() as session:
            async with session.post(request_url, headers=headers, json=request_body) as resp:
                resp.raise_for_status()
                data = await resp.json()

            try:
                image_url = data["candidates"][0]["content"]["parts"][-1]["inlineData"]["data"]
            except Exception as e:
                raise RuntimeError(f"No image data found in provider response: {data}") from e

            async with session.get(image_url) as img_resp:
                img_resp.raise_for_status()
                img_content = await img_resp.read()
                with open(output_file, "wb") as f:
                    f.write(img_content)

        return output_file

