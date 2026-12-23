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


HOST_DESC = {
    "male": (
        "a fictional Taiwanese man in his late 30s, a seasoned, scholarly tech podcast host with the air of "
        "a calm, experienced mentor; short dark slightly tousled hair with a few grey strands at the temples, "
        "light stubble, round black-framed glasses, navy quarter-zip pullover over a light blue Oxford shirt"
    ),
    "female": (
        "a fictional Taiwanese woman in her early 30s, a tech podcast host; shoulder-length straight black "
        "hair, light natural makeup, charcoal blazer over a plain white t-shirt"
    ),
}

HOST_TEMPLATE = (
    "Create a vivid, lively 16:9 YouTube thumbnail photo (no text). "
    "{identity} "
    "Scene for this episode: {scene} "
    "The host is shown waist-up in the {side} 45% of the frame, with an expressive face and a clear, "
    "energetic gesture, interacting with the prop described. The {other} 55% of the frame must stay "
    "uncluttered: a softly blurred, slightly darker continuation of the setting, so a headline can be placed there. "
    "Bright, colourful, cinematic lighting with a {accent_name} accent light, high contrast, sharp focus on the host, "
    "photorealistic. The host is an original character and must not resemble any real actor, celebrity or "
    "public figure. Absolutely no text, letters, numbers, logos, UI or watermarks anywhere in the image."
)


def generate_host_scene(scene: str, gender: str, out: Path, api_key: str, model: str,
                        reference: Path | None = None, host_left: bool = False,
                        accent_name: str = "warm amber") -> Path:
    """One image per episode: the recurring host acting out the episode's idea.

    If a reference photo of the host is given, it is sent along so the model keeps
    the same face, hair, glasses and outfit across episodes.
    """
    from google import genai
    from google.genai import types
    from PIL import Image

    if reference:
        identity = ("Use the attached photo as the identity reference for the host: keep exactly the same "
                    "face, hairstyle, glasses and outfit as in that photo; change only pose, expression and setting.")
    else:
        identity = f"The host is {HOST_DESC.get(gender, HOST_DESC['female'])}."
    prompt = HOST_TEMPLATE.format(
        identity=identity, scene=scene.strip().rstrip(".") + ".",
        side="LEFT" if host_left else "RIGHT", other="RIGHT" if host_left else "LEFT",
        accent_name=accent_name)
    contents: list = [prompt]
    if reference:
        contents.append(Image.open(reference))
    client = genai.Client(api_key=api_key)
    resp = client.models.generate_content(
        model=model, contents=contents,
        config=types.GenerateContentConfig(
            response_modalities=["IMAGE"],
            image_config=types.ImageConfig(aspect_ratio="16:9", image_size="1K"),
        ),
    )
    for part in resp.parts or []:
        if part.inline_data is not None:
            out.parent.mkdir(parents=True, exist_ok=True)
            part.as_image().save(str(out))
            log.info("Gemini 縮圖畫面已產生：%s", out)
            return out
    raise RuntimeError("Gemini 沒有回傳圖片（可能被安全過濾擋下）")
