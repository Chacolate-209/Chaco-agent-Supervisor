import asyncio
import json
import os
import uuid


class MSImageGenerator:

    def __init__(self, config, temp_dir: str):
        self.config = config
        self.temp_dir = temp_dir
        os.makedirs(self.temp_dir, exist_ok=True)

    async def generate_image(
        self,
        positive_prompt: str,
        negative_prompt: str = None,
        size: str = None,
        **kwargs,
    ) -> str:
        try:
            import aiohttp
        except ImportError as e:
            raise RuntimeError("Missing dependency: aiohttp") from e

        image_generator = self.config.tools.image_generator
        base_url = (
            getattr(image_generator, "base_url", None) or "https://api-inference.modelscope.cn"
        ).strip("/")
        api_key = getattr(image_generator, "api_key", None)
        model_id = getattr(image_generator, "model", None)
        if not api_key:
            raise ValueError("tools.image_generator.api_key is required")
        if not model_id:
            raise ValueError("tools.image_generator.model is required")

        output_file = os.path.join(self.temp_dir, f"{str(uuid.uuid4())[:8]}.png")

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{base_url}/v1/images/generations",
                headers={**headers, "X-ModelScope-Async-Mode": "true"},
                data=json.dumps(
                    {
                        "model": model_id,
                        "prompt": positive_prompt,
                        "negative_prompt": negative_prompt or "",
                        "size": size or "",
                    },
                    ensure_ascii=False,
                ),
            ) as resp:
                resp.raise_for_status()
                task_id = (await resp.json())["task_id"]

            max_wait_time = 600
            poll_interval = 2
            max_poll_interval = 10
            elapsed_time = 0

            while elapsed_time < max_wait_time:
                await asyncio.sleep(poll_interval)
                elapsed_time += poll_interval

                async with session.get(
                    f"{base_url}/v1/tasks/{task_id}",
                    headers={**headers, "X-ModelScope-Task-Type": "image_generation"},
                ) as result:
                    result.raise_for_status()
                    data = await result.json()

                if data.get("task_status") == "SUCCEED":
                    img_url = data["output_images"][0]
                    async with session.get(img_url) as img_resp:
                        img_resp.raise_for_status()
                        img_content = await img_resp.read()
                        with open(output_file, "wb") as f:
                            f.write(img_content)
                    return output_file

                if data.get("task_status") == "FAILED":
                    raise RuntimeError(f"Provider task failed: {data}")

                poll_interval = min(poll_interval * 1.5, max_poll_interval)

        raise TimeoutError(
            f"Image generation polling timeout ({max_wait_time}s), task may still be running"
        )

