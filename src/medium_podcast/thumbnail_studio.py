"""'Studio' thumbnail: a fictional host beside a two-line headline and a speech bubble.

Layout (1280x720), the channel's own look:
  - two-tone diagonal set with a fine dot grid; colour theme varies per episode
  - host on the left or right (alternating per episode), outlined in the accent colour
  - line 1 in heavy white; line 2 on a slightly tilted accent "marker" block
  - a speech bubble from the host with a short phrase, the key word in accent colour
  - host photos come from a reusable set of cut-outs in host/, one per
    expression or gesture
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


SCENE_LINE = (
    "\nSCENE: 用英文寫一句畫面描述（25 到 45 個英文字）：主持人在做什麼動作、什麼表情、手上或身邊有什麼"
    "能代表本集重點的道具、在什麼場景。要具體、有動感、跟內容直接相關；不要出現任何文字、品牌或真實人物。"
)
MOOD_LINE = "\nMOOD: 主持人照片要用哪一種表情或手勢，從這些選一個最符合內容的詞，原樣輸出：{moods}"


@dataclass
class StudioText:
    line1: str
    line2: str = ""
    card: str = ""
    chip: str = ""
    mood: str = ""
    scene: str = ""


def parse(answer: str, fallback_title: str) -> StudioText:
    fields: dict[str, str] = {}
    for line in (answer or "").splitlines():
        m = re.match(r"\s*\**\s*(LINE1|LINE2|CARD|CHIP|MOOD|SCENE)\s*\**\s*[:：]\s*\**\s*(.+)", line, re.I)
        if m:
            v = re.sub(r"\s*\[\d+(?:[,\s\d-]*)\]", "", m.group(2)).strip().strip("「」\"'*").strip()
            fields[m.group(1).upper()] = v
    if not fields.get("LINE1"):
        # Fall back to splitting the title at its first comma/colon.
        parts = re.split(r"[，：:,、｜|]", fallback_title, maxsplit=1)
        return StudioText(parts[0][:8], parts[1].strip()[:10] if len(parts) > 1 else "")
    return StudioText(fields["LINE1"][:8], fields.get("LINE2", "")[:10],
                      fields.get("CARD", "")[:14], fields.get("CHIP", "")[:6],
                      fields.get("MOOD", "").strip().lower(), fields.get("SCENE", ""))


# ---------------------------------------------------------------- presenter photo
def list_photos(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir()
                  if p.suffix.lower() in PHOTO_EXTS and ".cutout" not in p.name)


def pick_photo(folder: Path, mood: str, seed: str) -> Path | None:
    """Photo whose file name matches the mood (e.g. surprised.jpg), else a stable pick."""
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
    except ImportError:
        # No background removal installed: show the photo in an arched frame instead.
        return framed(img)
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


def framed(img: Image.Image) -> Image.Image:
    """Photo (with its own background) cropped to a portrait arch; works without rembg."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    tw = min(w, int(h * 0.78))
    th = min(h, int(tw / 0.78))
    left = (w - tw) // 2
    top = max(0, min(int((h - th) * 0.25), h - th))  # keep the face, crop mostly from the bottom
    rgb = rgb.crop((left, top, left + tw, top + th))
    mask = Image.new("L", rgb.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, tw - 1, th + tw], radius=tw // 2, fill=255)
    rgb.putalpha(mask)
    return rgb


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


# Our own look: a two-tone diagonal set with a dot grid, a marker-style highlight
# behind the key phrase and a speech bubble from the host. Theme and side vary
# per episode so the channel does not repeat one template.
THEMES = [
    # base, lighter panel, accent (highlight), text on accent
    {"base": (17, 24, 39), "panel": (30, 41, 59), "accent": (255, 122, 89), "on_accent": (17, 24, 39)},
    {"base": (12, 38, 38), "panel": (19, 58, 56), "accent": (190, 242, 100), "on_accent": (12, 38, 38)},
    {"base": (36, 22, 48), "panel": (55, 36, 72), "accent": (251, 191, 36), "on_accent": (36, 22, 48)},
]


def _theme(seed: str) -> dict:
    return THEMES[sum(map(ord, seed)) % len(THEMES)]


def _host_on_left(seed: str) -> bool:
    return (sum(map(ord, seed)) // len(THEMES)) % 2 == 1


def _font(path: Path, size: int, weight: str) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(path), size)
    try:
        f.set_variation_by_name(weight)
    except Exception:
        pass
    return f


def _backdrop(theme: dict, host_left: bool) -> Image.Image:
    w, h = SIZE
    img = Image.new("RGB", SIZE, theme["base"])
    d = ImageDraw.Draw(img)
    # diagonal lighter panel on the host's side
    if host_left:
        d.polygon([(0, 0), (int(w * 0.48), 0), (int(w * 0.36), h), (0, h)], fill=theme["panel"])
    else:
        d.polygon([(int(w * 0.58), 0), (w, 0), (w, h), (int(w * 0.46), h)], fill=theme["panel"])
    # subtle dot grid
    dot = tuple(min(255, c + 18) for c in theme["base"])
    for y in range(24, h, 36):
        for x in range(24, w, 36):
            d.ellipse([x - 1.5, y - 1.5, x + 1.5, y + 1.5], fill=dot)
    return img


def _fit(text: str, font_path: Path, max_w: int, start: int, stop: int, weight: str = "Black"):
    for size in range(start, stop, -4):
        f = _font(font_path, size, weight)
        if f.getlength(text) <= max_w:
            return f
    return _font(font_path, stop, weight)


def _place_person(canvas: Image.Image, person: Image.Image, theme: dict, host_left: bool) -> tuple[int, int]:
    """Paste the host; returns (x_left, x_right) of the host's box."""
    bbox = person.getchannel("A").getbbox()
    if bbox:
        person = person.crop(bbox)
    if host_left:
        person = person.transpose(Image.FLIP_LEFT_RIGHT)  # face toward the text
    target_h = int(SIZE[1] * 0.94)
    scale = target_h / person.height
    w = int(person.width * scale)
    if w > int(SIZE[0] * 0.46):
        scale = SIZE[0] * 0.46 / person.width
        w, target_h = int(SIZE[0] * 0.46), int(person.height * scale)
    person = person.resize((w, target_h), Image.LANCZOS)
    x = -int(w * 0.04) if host_left else SIZE[0] - w + int(w * 0.04)
    y = SIZE[1] - target_h
    # accent rim: dilated silhouette in the accent colour behind the host
    rim = person.getchannel("A").filter(ImageFilter.MaxFilter(13))
    canvas.paste(Image.new("RGB", person.size, theme["accent"]), (x, y), rim)
    canvas.paste(person, (x, y), person)
    return x, x + w


def _bubble(canvas: Image.Image, text: str, chip: str, font_path: Path, theme: dict,
            host_left: bool, host_box: tuple[int, int]) -> None:
    """Speech bubble near the host with the card phrase; the chip is set in the accent colour."""
    if not text:
        return
    d = ImageDraw.Draw(canvas)
    full = text.replace("____", chip) if chip and "____" in text else (f"{text} {chip}".strip() if chip else text)
    f = _fit(full, font_path, 470, 46, 28, "Bold")
    tw = int(f.getlength(full))
    bw, bh = tw + 56, 92
    y0 = 560
    if host_left:
        x0 = host_box[1] - 10
    else:
        x0 = host_box[0] - bw + 10
    x0 = max(28, min(SIZE[0] - bw - 28, x0))
    x1, y1 = x0 + bw, y0 + bh
    d.rounded_rectangle([x0, y0, x1, y1], 46, fill=(250, 250, 250))
    # tail pointing to the host
    if host_left:
        tail = [(x0 + 10, y0 + 30), (x0 - 26, y0 + 18), (x0 + 10, y0 + 62)]
    else:
        tail = [(x1 - 10, y0 + 30), (x1 + 26, y0 + 18), (x1 - 10, y0 + 62)]
    d.polygon(tail, fill=(250, 250, 250))
    # draw text, colouring the chip part
    x = x0 + 28
    cy = (y0 + y1) // 2
    start = full.find(chip) if chip else -1
    for i, ch in enumerate(full):
        in_chip = start >= 0 and start <= i < start + len(chip)
        color = theme["accent"] if in_chip else (25, 25, 25)
        if in_chip and theme["accent"][1] > 200:  # pale accents (lime/amber) → darker for contrast
            color = tuple(int(c * 0.6) for c in theme["accent"])
        d.text((x, cy), ch, font=f, fill=color, anchor="lm")
        x += f.getlength(ch)


def host_on_left(seed: str) -> bool:
    return _host_on_left(seed)


def _ai_canvas(scene: Path, theme: dict, host_left: bool) -> tuple[Image.Image, tuple[int, int]]:
    """Generated scene as the full background, darkened toward the text side."""
    img = Image.open(scene).convert("RGB")
    scale = max(SIZE[0] / img.width, SIZE[1] / img.height)
    img = img.resize((int(img.width * scale) + 1, int(img.height * scale) + 1), Image.LANCZOS)
    left, top = (img.width - SIZE[0]) // 2, (img.height - SIZE[1]) // 2
    img = img.crop((left, top, left + SIZE[0], top + SIZE[1]))
    w = SIZE[0]
    xs = np.arange(w) / w
    if host_left:
        xs = 1 - xs
    ramp = np.clip((0.62 - xs) / 0.45, 0, 1) * 0.72  # strongest at the text edge
    mask = Image.fromarray((np.tile(ramp, (SIZE[1], 1)) * 255).astype(np.uint8), "L")
    img = Image.composite(Image.new("RGB", SIZE, theme["base"]), img, mask)
    host_box = (0, int(w * 0.45)) if host_left else (int(w * 0.55), w)
    return img, host_box


def render(text: StudioText, out: Path, font_path: Path, person: Image.Image | None,
           accent: str = "", seed: str = "", scene: Path | None = None) -> Path:
    theme = _theme(seed or text.line1)
    host_left = _host_on_left(seed or text.line1)
    if scene is not None and scene.exists():
        canvas, host_box = _ai_canvas(scene, theme, host_left)
    else:
        canvas = _backdrop(theme, host_left)
        host_box = _place_person(canvas, _grade(person) if person is not None else placeholder_person(),
                                 theme, host_left)
    d = ImageDraw.Draw(canvas)
    text_x0 = host_box[1] + 36 if host_left else 56
    text_x1 = SIZE[0] - 48 if host_left else host_box[0] - 24
    max_w = text_x1 - text_x0

    # Line 1: white, heavy. Line 2: dark text on an accent marker block (slightly tilted).
    f1 = _fit(text.line1, font_path, max_w, 120, 64)
    y = 70
    d.text((text_x0, y), text.line1, font=f1, fill=(255, 255, 255),
           stroke_width=3, stroke_fill=theme["base"])
    # Next line starts below the real glyph bottom (incl. stroke) plus a gap,
    # so the tilted accent block never covers the first line.
    y = d.textbbox((text_x0, y), text.line1, font=f1, stroke_width=3)[3] + 28
    if text.line2:
        f2 = _fit(text.line2, font_path, max_w - 40, 96, 52)
        tw = int(f2.getlength(text.line2))
        block = Image.new("RGBA", (tw + 44, int(f2.size * 1.35)), (0, 0, 0, 0))
        bd = ImageDraw.Draw(block)
        bd.rounded_rectangle([0, 0, block.width - 1, block.height - 1], 10, fill=theme["accent"] + (255,))
        bd.text((22, block.height // 2), text.line2, font=f2, fill=theme["on_accent"], anchor="lm")
        block = block.rotate(-2 if host_left else 2, expand=True, resample=Image.BICUBIC)
        canvas.paste(block, (text_x0 - 8, y), block)
    _bubble(canvas, text.card, text.chip, font_path, theme, host_left, host_box)
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out, "JPEG", quality=90)
    if out.stat().st_size > 2_000_000:
        canvas.save(out, "JPEG", quality=75)
    return out
