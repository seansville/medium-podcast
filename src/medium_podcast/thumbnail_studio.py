"""'Studio' thumbnail: host on the right, two bold lines top-left, a prop card bottom-left.

Layout (1280x720), modelled on common Chinese tech-explainer thumbnails:
  - charcoal studio backdrop with a soft light behind the presenter
  - line 1 in yellow, line 2 in white, both very heavy with a thick black outline
  - a fictional host (a reusable set of cut-out photos in host/, one per
    expression or gesture) on the right
  - a white rounded "card" bottom-left with a short phrase, plus an optional
    chip overlapping it that completes/answers the phrase
Host photos are only cut out, scaled and colour-matched per episode, so every
episode costs nothing extra.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

log = logging.getLogger(__name__)
SIZE = (1280, 720)
PHOTO_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".heic"}

PROMPT = (
    "幫這支影片設計 YouTube 縮圖上的文字。要忠實傳達內容的核心觀點，讓人一眼看懂主題又想點進來，"
    "不要浮誇、不要騙點擊。只輸出下面四行，不要其他文字、不要引用編號：\n"
    "LINE1: 第一行大字，2 到 6 個字，點出主題關鍵詞（會用黃色）\n"
    "LINE2: 第二行大字，4 到 8 個字，講出主張或反差（會用白色）\n"
    "CARD: 左下角字卡上的短句，5 到 10 個字，用一個具體例子、問題或填空句呼應重點，可以用「____」當填空\n"
    "CHIP: 2 到 5 個字，疊在字卡旁邊的小卡，是 CARD 的答案或關鍵字"
)


MOOD_LINE = "\nMOOD: 主持人照片要用哪一種表情或手勢，從這些選一個最符合內容的詞，原樣輸出：{moods}"


@dataclass
class StudioText:
    line1: str
    line2: str = ""
    card: str = ""
    chip: str = ""
    mood: str = ""


def parse(answer: str, fallback_title: str) -> StudioText:
    fields: dict[str, str] = {}
    for line in (answer or "").splitlines():
        m = re.match(r"\s*\**\s*(LINE1|LINE2|CARD|CHIP|MOOD)\s*\**\s*[:：]\s*\**\s*(.+)", line, re.I)
        if m:
            v = re.sub(r"\s*\[\d+(?:[,\s\d-]*)\]", "", m.group(2)).strip().strip("「」\"'*").strip()
            fields[m.group(1).upper()] = v
    if not fields.get("LINE1"):
        # Fall back to splitting the title at its first comma/colon.
        parts = re.split(r"[，：:,、｜|]", fallback_title, maxsplit=1)
        return StudioText(parts[0][:8], parts[1].strip()[:10] if len(parts) > 1 else "")
    return StudioText(fields["LINE1"][:8], fields.get("LINE2", "")[:10],
                      fields.get("CARD", "")[:14], fields.get("CHIP", "")[:6],
                      fields.get("MOOD", "").strip().lower())


# ---------------------------------------------------------------- presenter photo
def list_photos(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir()
                  if p.suffix.lower() in PHOTO_EXTS and ".cutout" not in p.name)


def pick_photo(folder: Path, mood: str, seed: str) -> Path | None:
    """Photo whose file name matches the mood (e.g. surprised.png), else a stable pick."""
    photos = list_photos(folder)
    if not photos:
        return None
    for p in photos:
        if mood and p.stem.lower() == mood:
            return p
    return photos[sum(map(ord, seed)) % len(photos)]


def cutout(photo: Path) -> Image.Image:
    """Presenter with a transparent background.

    PNGs that already have transparency (e.g. macOS 'Copy Subject') are used as is.
    Otherwise the optional `rembg` package removes the background; the result is
    cached next to the photo as <name>.cutout.png.
    """
    img = Image.open(photo)
    if img.mode in ("RGBA", "LA", "P"):
        rgba = img.convert("RGBA")
        if rgba.getchannel("A").getextrema()[0] < 250:
            return rgba
    cached = photo.with_name(f"{photo.stem}.cutout.png")
    if cached.exists() and cached.stat().st_mtime >= photo.stat().st_mtime:
        return Image.open(cached).convert("RGBA")
    try:
        from rembg import remove
    except ImportError as e:
        raise RuntimeError(
            "照片需要去背：請執行 uv sync --extra cutout，或先在 Mac 上用「預覽程式／照片」"
            "的「拷貝主體」存成透明背景 PNG 再放進資料夾") from e
    log.info("照片去背中（只做一次）：%s", photo.name)
    out = remove(img.convert("RGB")).convert("RGBA")
    out.save(cached)
    return out


def placeholder_person(height: int = 690) -> Image.Image:
    """Grey head-and-shoulders silhouette used until real photos are provided."""
    w = int(height * 0.8)
    img = Image.new("RGBA", (w, height), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    col = (120, 125, 135, 255)
    head_r = int(height * 0.17)
    cx, cy = w // 2, int(height * 0.3)
    d.ellipse([cx - head_r, cy - int(head_r * 1.15), cx + head_r, cy + int(head_r * 1.15)], fill=col)
    d.rectangle([cx - int(head_r * 0.45), cy + head_r, cx + int(head_r * 0.45), cy + int(head_r * 1.6)], fill=col)
    d.ellipse([int(w * 0.02), int(height * 0.55), int(w * 0.98), int(height * 1.5)], fill=col)
    return img.filter(ImageFilter.GaussianBlur(1.5))


def _grade(person: Image.Image) -> Image.Image:
    """Gentle colour match to the charcoal set: a bit more contrast, slightly cooler."""
    rgb, a = person.convert("RGB"), person.getchannel("A")
    rgb = ImageEnhance.Contrast(rgb).enhance(1.08)
    rgb = ImageEnhance.Color(rgb).enhance(0.95)
    arr = np.asarray(rgb).astype(np.float32)
    arr[..., 2] = np.clip(arr[..., 2] * 1.03, 0, 255)
    out = Image.fromarray(arr.astype(np.uint8))
    out.putalpha(a)
    return out


# ---------------------------------------------------------------- drawing
def _font(path: Path, size: int, weight: str) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(path), size)
    try:
        f.set_variation_by_name(weight)
    except Exception:
        pass
    return f


def _backdrop() -> Image.Image:
    w, h = SIZE
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    # soft key light behind the presenter (right), vignette elsewhere
    d = np.sqrt(((x - w * 0.72) / (w * 0.55)) ** 2 + ((y - h * 0.35) / (h * 0.9)) ** 2)
    lum = 92 - 52 * np.clip(d, 0, 1.4) / 1.4
    noise = np.random.default_rng(7).normal(0, 2.2, (h, w))
    g = np.clip(lum + noise, 0, 255)
    arr = np.stack([g, g, g * 1.02], axis=-1).astype(np.uint8)
    return Image.fromarray(arr, "RGB")


def _fit(text: str, font_path: Path, max_w: int, start: int, stop: int, weight: str = "Black"):
    for size in range(start, stop, -4):
        f = _font(font_path, size, weight)
        if f.getlength(text) <= max_w:
            return f
    return _font(font_path, stop, weight)


def _place_person(canvas: Image.Image, person: Image.Image) -> None:
    bbox = person.getchannel("A").getbbox()
    if bbox:
        person = person.crop(bbox)
    target_h = int(SIZE[1] * 0.97)
    scale = target_h / person.height
    w = int(person.width * scale)
    if w > int(SIZE[0] * 0.55):  # very wide crops (arms out): cap the width
        scale = SIZE[0] * 0.55 / person.width
        w, target_h = int(SIZE[0] * 0.55), int(person.height * scale)
    person = person.resize((w, target_h), Image.LANCZOS)
    x = SIZE[0] - w + int(w * 0.06)
    y = SIZE[1] - target_h
    shadow = Image.new("RGBA", person.size, (0, 0, 0, 0))
    shadow.putalpha(person.getchannel("A").point(lambda v: v * 0.45))
    shadow = shadow.filter(ImageFilter.GaussianBlur(18))
    canvas.paste(shadow, (x - 14, y + 6), shadow)
    canvas.paste(person, (x, y), person)


def _stroke_text(draw, xy, text, font, fill, stroke):
    draw.text(xy, text, font=font, fill=fill, stroke_width=stroke, stroke_fill="black")


def _card(canvas: Image.Image, text: str, chip: str, font_path: Path) -> None:
    if not text:
        return
    d = ImageDraw.Draw(canvas)
    f = _fit(text, font_path, 440, 52, 30, "Bold")
    tw = int(f.getlength(text))
    x0, y0 = 40, 520
    x1, y1 = x0 + tw + 60, y0 + 110
    shadow = Image.new("RGBA", SIZE, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle([x0 + 6, y0 + 10, x1 + 6, y1 + 10], 22, fill=(0, 0, 0, 120))
    shadow = shadow.filter(ImageFilter.GaussianBlur(10))
    canvas.paste(shadow, (0, 0), shadow)
    d.rounded_rectangle([x0, y0, x1, y1], 22, fill=(238, 238, 238))
    d.text((x0 + 30, (y0 + y1) // 2), text, font=f, fill=(20, 20, 20), anchor="lm")
    if chip:
        cf = _fit(chip, font_path, 220, 48, 28, "Black")
        cw = int(cf.getlength(chip))
        cx0 = x1 - 46
        cy0 = (y0 + y1) // 2 - 42 + 14  # overlaps the card's right end, slightly low
        cx1, cy1 = cx0 + cw + 48, cy0 + 84
        sh = Image.new("RGBA", SIZE, (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle([cx0 + 4, cy0 + 8, cx1 + 4, cy1 + 8], 16, fill=(0, 0, 0, 140))
        sh = sh.filter(ImageFilter.GaussianBlur(8))
        canvas.paste(sh, (0, 0), sh)
        d.rounded_rectangle([cx0, cy0, cx1, cy1], 16, fill=(255, 255, 255), outline=(40, 40, 40), width=3)
        d.text(((cx0 + cx1) // 2, (cy0 + cy1) // 2), chip, font=cf, fill=(20, 20, 20), anchor="mm")


def render(text: StudioText, out: Path, font_path: Path, person: Image.Image | None,
           accent: str = "#FFD400") -> Path:
    canvas = _backdrop()
    _place_person(canvas, _grade(person) if person is not None else placeholder_person())
    d = ImageDraw.Draw(canvas)
    max_w = int(SIZE[0] * 0.62)
    f1 = _fit(text.line1, font_path, max_w, 150, 80)
    f2 = _fit(text.line2, font_path, max_w, 120, 64) if text.line2 else None
    x, y = 44, 34
    _stroke_text(d, (x, y), text.line1, f1, accent, 12)
    y += int(f1.size * 1.12)
    if f2:
        _stroke_text(d, (x, y), text.line2, f2, "white", 11)
    _card(canvas, text.card, text.chip, font_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out, "JPEG", quality=90)
    if out.stat().st_size > 2_000_000:
        canvas.save(out, "JPEG", quality=75)
    return out
