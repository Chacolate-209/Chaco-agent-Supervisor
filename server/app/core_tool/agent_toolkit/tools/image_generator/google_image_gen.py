import os
import uuid


class GoogleImageGenerator:

    def __init__(self, config, temp_dir: str):
        self.config = config
        self.temp_dir = temp_dir
        os.makedirs(self.temp_dir, exist_ok=True)

    async def generate_image(
        self,
        positive_prompt: str,
        negative_prompt: str = None,
        **kwargs,
    ) -> str:
        try:
            from google import genai
        except ImportError as e:
            raise RuntimeError("Missing dependency: google-genai") from e

        image_generator = self.config.tools.image_generator
        api_key = getattr(image_generator, "api_key", None)
        model_id = getattr(image_generator, "model", None)
        if not api_key:
            raise ValueError("tools.image_generator.api_key is required")
        if not model_id:
            raise ValueError("tools.image_generator.model is required")

        task_id = str(uuid.uuid4())[:8]
        output_file = os.path.join(self.temp_dir, f"{task_id}.png")
        client = genai.Client(api_key=api_key)

        prompt = positive_prompt
        if negative_prompt:
            prompt = f"{positive_prompt}\n\nNegative prompt: {negative_prompt}"

        response = client.models.generate_content(model=model_id, contents=[prompt])
        for part in response.parts:
            if part.inline_data is not None:
                image = part.as_image()
                image.save(output_file)
                return output_file

        raise RuntimeError(f"No image returned by provider, parts={response.parts}")

