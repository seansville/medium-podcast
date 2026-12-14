"""YouTube thumbnail: one bold hook line on a calm, dark background.

Layout (1280x720): small accent tag, a 1–2 line hook in a heavy sans-serif with
one keyword in the accent color, a short subline, and the video's own frame
blurred and darkened behind it so the image stays relevant but uncluttered.
"""
from __future__ import annotations

import logging
import re
import shutil
import subprocess
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

log = logging.getLogger(__name__)

SIZE = (1280, 720)
FONT_URL = "https://raw.githubusercontent.com/google/fonts/main/ofl/notosanstc/NotoSansTC%5Bwght%5D.ttf"
TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+#&'’-]*|\s+|.", re.S)


@dataclass
class ThumbnailText:
    hook: str
    highlight: str = ""
    sub: str = ""
    scene: str = ""


HOOK_PROMPT = (
    "幫這支影片寫 YouTube 縮圖上的文字。標語要忠實傳達作者在內容中的核心主張或最反直覺的觀點，"
    "讓看到的人立刻明白這支影片在說什麼、又想點進來看；不要浮誇、不要騙點擊、不要空泛口號。"
    "只輸出下面幾行，不要其他文字、不要引用編號：\n"
    "HOOK: 主標語，12 到 22 個字，可以是一句明確的主張或一個尖銳的問題\n"
    "HIGHLIGHT: HOOK 裡最關鍵的 2 到 6 個字（必須原封不動出現在 HOOK 裡）\n"
    "SUB: 副標，10 到 24 個字，點出觀眾看完能得到什麼\n"
    "SCENE: 用英文寫一句畫面描述（25 到 45 個英文字），描述一個能代表本集主題的真實人物與情境："
    "人物是誰、在做什麼、什麼表情（要有明顯情緒，例如驚訝、專注、擔憂、自信），身處什麼場景。"
    "不要出現真實名人、品牌或任何文字。"
)


def parse_hook(answer: str, fallback_title: str) -> ThumbnailText:
    fields = {}
    for line in (answer or "").splitlines():
        m = re.match(r"\s*\**\s*(HOOK|HIGHLIGHT|SUB|SCENE)\s*\**\s*[:：]\s*\**\s*(.+)", line, re.I)
        if m:
            value = re.sub(r"\s*\[\d+(?:[,\s\d-]*)\]", "", m.group(2)).strip().strip("「」\"'*").strip()
            fields[m.group(1).upper()] = value
    hook = fields.get("HOOK") or fallback_title
    highlight = fields.get("HIGHLIGHT", "")
    if highlight not in hook:
        highlight = ""
    return ThumbnailText(hook=hook[:40], highlight=highlight, sub=fields.get("SUB", "")[:36],
                         scene=fields.get("SCENE", ""))


def ensure_font(font_path: str, cache_dir: Path) -> Path:
    if font_path:
        p = Path(font_path).expanduser()
        if p.exists():
            return p
        log.warning("找不到縮圖字型 %s，改用 Noto Sans TC", p)
    cached = cache_dir / "NotoSansTC.ttf"
    if not cached.exists():
        cache_dir.mkdir(parents=True, exist_ok=True)
        log.info("下載 Noto Sans TC 字型（只需一次）")
        tmp = cached.with_suffix(".part")
        urllib.request.urlretrieve(FONT_URL, tmp)
        tmp.replace(cached)
    return cached


def _font(path: Path, size: int, weight: str) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(path), size)
    try:
        f.set_variation_by_name(weight)
    except Exception:  # static font: weight fixed by file
        pass
    return f


def _wrap(text: str, font: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    """Wrap at punctuation first (so phrases stay whole), then word/char-wise."""
    phrases = [p for p in re.split(r"(?<=[，。：、！？；,!?;])\s*", text) if p]
    lines: list[str] = []
    line = ""
    for ph in phrases:
        if font.getlength(line + ph) <= max_w:
            line += ph
            continue
        if line:
            lines.append(line)
            line = ""
        if font.getlength(ph) <= max_w:
            line = ph
            continue
        for tok in TOKEN_RE.findall(ph):  # phrase longer than a line
            if line and font.getlength(line + tok) > max_w:
                lines.append(line.rstrip())
                line = tok.lstrip()
            else:
                line += tok
    if line.strip():
        lines.append(line.rstrip())
    return lines


def _splits_phrase(text: str, lines: list[str]) -> bool:
    """True if any line break falls somewhere other than after punctuation."""
    return any(not re.search(r"[，。：、！？；,!?;]$", ln) for ln in lines[:-1])


def video_frame(video: Path, out: Path, at: float = 0.3) -> Path | None:
    """Grab a frame ~30% into the video to use as a blurred backdrop."""
    if not video or not video.exists() or not shutil.which("ffmpeg"):
        return None
    try:
        dur = float(subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
            capture_output=True, text=True, check=True).stdout.strip() or 0)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{dur * at:.1f}", "-i", str(video),
                        "-frames:v", "1", str(out)], check=True)
        return out if out.exists() else None
    except Exception as e:
        log.warning("擷取影片畫面失敗：%s", e)
        return None


def _background(frame: Path | None, bg: str) -> Image.Image:
    base = Image.new("RGB", SIZE, bg)
    if frame:
        img = Image.open(frame).convert("RGB")
        # cover-crop to 16:9
        scale = max(SIZE[0] / img.width, SIZE[1] / img.height)
        img = img.resize((int(img.width * scale) + 1, int(img.height * scale) + 1))
        left, top = (img.width - SIZE[0]) // 2, (img.height - SIZE[1]) // 2
        img = img.crop((left, top, left + SIZE[0], top + SIZE[1]))
        small = img.resize((SIZE[0] // 4, SIZE[1] // 4)).filter(ImageFilter.GaussianBlur(4))
        img = small.resize(SIZE)
        base = Image.blend(base, img, 0.35)
    # left-to-right shade so text side stays dark and readable
    shade = Image.linear_gradient("L").rotate(90).resize(SIZE)
    dark = Image.new("RGB", SIZE, bg)
    return Image.composite(base, dark, shade.point(lambda v: int(v * 0.85)))


def _scene_background(scene: Path, bg: str) -> Image.Image:
    """AI scene (person on the right) with a dark fade on the left for the text."""
    img = Image.open(scene).convert("RGB")
    scale = max(SIZE[0] / img.width, SIZE[1] / img.height)
    img = img.resize((int(img.width * scale) + 1, int(img.height * scale) + 1), Image.LANCZOS)
    left, top = (img.width - SIZE[0]) // 2, (img.height - SIZE[1]) // 2
    img = img.crop((left, top, left + SIZE[0], top + SIZE[1]))
    # alpha 0 (keep photo) on the right → ~0.85 dark on the far left
    w = SIZE[0]
    ramp = [int(min(1.0, max(0.0, (0.68 - i / w) / 0.5)) * 215) for i in range(w)]
    mask = Image.new("L", (w, 1))
    mask.putdata(ramp)
    mask = mask.resize(SIZE)
    return Image.composite(Image.new("RGB", SIZE, bg), img, mask)


def _rgba(hex_color: str, alpha: int) -> tuple[int, int, int, int]:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)


def render(text: ThumbnailText, out: Path, font_path: Path, frame: Path | None = None,
           tag: str = "PODCAST", bg: str = "#0B1220", accent: str = "#FACC15",
           fg: str = "#FFFFFF", sub_color: str = "#CBD5E1",
           scene_image: Path | None = None) -> Path:
    margin = 64
    if scene_image and scene_image.exists():
        img = _scene_background(scene_image, bg)
        text_right = int(SIZE[0] * 0.58)
    else:
        img = _background(frame, bg)
        text_right = SIZE[0] - margin
    draw = ImageDraw.Draw(img)
    max_w = text_right - margin

    # Hook: largest size (capped so the message stays readable) that fits in 3 lines,
    # preferring a size where no phrase has to be split mid-way.
    best = None
    for size in range(80, 48, -4):
        hook_font = _font(font_path, size, "Black")
        lines = _wrap(text.hook, hook_font, max_w)
        if len(lines) > 3:
            continue
        if best is None:
            best = (size, hook_font, lines)  # largest size that fits
        if not _splits_phrase(text.hook, lines):
            best = (size, hook_font, lines)  # largest size with whole phrases
            break
    size, hook_font, lines = best or (size, hook_font, lines[:3])
    line_h = int(size * 1.25)
    sub_font = _font(font_path, 38, "Medium")
    sub_lines = _wrap(text.sub, sub_font, max_w - 24)[:2] if text.sub else []
    tag_font = _font(font_path, 26, "Bold")
    block_h = 46 + 34 + line_h * len(lines) + (28 + 52 * len(sub_lines) if sub_lines else 0)
    y = (SIZE[1] - block_h) // 2

    # Tag pill
    tw = int(tag_font.getlength(tag))
    draw.rounded_rectangle([margin, y, margin + tw + 32, y + 46], radius=23, fill=accent)
    draw.text((margin + 16, y + 23), tag, font=tag_font, fill=bg, anchor="lm")
    y += 46 + 34

    # Hook with highlighted keyword (drawn on a dark underlay so it reads over any backdrop)
    hl_start = text.hook.find(text.highlight) if text.highlight else -1
    hl_range = range(hl_start, hl_start + len(text.highlight)) if hl_start >= 0 else range(0)
    pos = 0
    for line in lines:
        x = margin
        while pos < len(text.hook) and text.hook[pos] != line[0]:
            pos += 1
        for ch in line:
            color = accent if pos in hl_range else fg
            draw.text((x, y), ch, font=hook_font, fill=color, stroke_width=3, stroke_fill=bg)
            x += hook_font.getlength(ch)
            pos += 1
        y += line_h

    if sub_lines:
        y += 28
        draw.rectangle([margin, y + 6, margin + 7, y + 52 * len(sub_lines) - 8], fill=accent)
        for sl in sub_lines:
            draw.text((margin + 24, y), sl, font=sub_font, fill=sub_color)
            y += 52

    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, "JPEG", quality=90)
    if out.stat().st_size > 2_000_000:  # YouTube limit is 2 MB
        img.save(out, "JPEG", quality=75)
    return out
