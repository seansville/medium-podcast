"""Generate the thumbnail's scene (a person in context) with Gemini image models."""
from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

SCENE_TEMPLATE = (
    "Photorealistic YouTube thumbnail background, 16:9, cinematic editorial photography. "
    "Scene: {scene} "
    "Exactly one person, shown from the chest up, placed in the RIGHT third of the frame, face clearly "
    "visible with a strong, readable emotion, looking toward the camera or toward the left. "
    "The LEFT 55% of the frame must be calm, dark, out-of-focus negative space with no objects, "
    "so text can be placed there later. Moody low-key lighting with a subtle {accent_name} accent rim light, "
    "high contrast, shallow depth of field, clean and uncluttered. "
    "Absolutely no text, letters, numbers, logos, UI, or watermarks anywhere in the image."
)


def load_api_key(env_file: Path) -> str | None:
    """GEMINI_API_KEY from the environment, or from a local .env file (never committed)."""
    key = os.environ.get("GEMINI_API_KEY")
    if key:
        return key.strip()
    if env_file.exists():
        for line in env_file.read_text("utf-8").splitlines():
            if line.strip().startswith("GEMINI_API_KEY="):
                return line.split("=", 1)[1].strip().strip("'\"") or None
    return None


def generate_scene(scene: str, out: Path, api_key: str, model: str,
                   accent_name: str = "warm amber") -> Path:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    prompt = SCENE_TEMPLATE.format(scene=scene.strip().rstrip(".") + ".", accent_name=accent_name)
    resp = client.models.generate_content(
        model=model,
        contents=[prompt],
        config=types.GenerateContentConfig(
            response_modalities=["IMAGE"],
            image_config=types.ImageConfig(aspect_ratio="16:9", image_size="1K"),
        ),
    )
    for part in resp.parts or []:
        if part.inline_data is not None:
            out.parent.mkdir(parents=True, exist_ok=True)
            part.as_image().save(str(out))
            log.info("AI 情境圖已產生：%s", out)
            return out
    raise RuntimeError("Gemini 沒有回傳圖片（可能被安全過濾擋下）")
