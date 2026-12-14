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


HOOK_PROMPT = (
    "幫這支影片想 YouTube 縮圖上的文字，要讓人一眼就想點進來，但不能浮誇或騙點擊。"
    "只輸出下面三行，不要其他文字、不要引用編號：\n"
    "HOOK: 主標語，6 到 14 個字，製造好奇、反差或直接點出痛點\n"
    "HIGHLIGHT: HOOK 裡最關鍵的 2 到 4 個字（必須原封不動出現在 HOOK 裡）\n"
    "SUB: 副標，8 到 18 個字，補充這支影片能帶給觀眾什麼"
)


def parse_hook(answer: str, fallback_title: str) -> ThumbnailText:
    fields = {}
    for line in (answer or "").splitlines():
        m = re.match(r"\s*\**\s*(HOOK|HIGHLIGHT|SUB)\s*\**\s*[:：]\s*\**\s*(.+)", line, re.I)
        if m:
            value = re.sub(r"\s*\[\d+(?:[,\s\d-]*)\]", "", m.group(2)).strip().strip("「」\"'*").strip()
            fields[m.group(1).upper()] = value
    hook = fields.get("HOOK") or fallback_title
    highlight = fields.get("HIGHLIGHT", "")
    if highlight not in hook:
        highlight = ""
    return ThumbnailText(hook=hook[:28], highlight=highlight, sub=fields.get("SUB", "")[:30])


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
    # Prefer breaking at a comma when both halves fit on their own line.
    for sep in ("，", "：", "、", ", "):
        if sep in text:
            head, tail = text.split(sep, 1)
            head += sep.strip()
            if font.getlength(head) <= max_w and font.getlength(tail) <= max_w and tail:
                return [head, tail.strip()]
    lines, line = [], ""
    for tok in TOKEN_RE.findall(text):
        if line and font.getlength(line + tok) > max_w:
            lines.append(line.rstrip())
            line = tok.lstrip()
        else:
            line += tok
    if line.strip():
        lines.append(line.rstrip())
    return lines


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


def render(text: ThumbnailText, out: Path, font_path: Path, frame: Path | None = None,
           tag: str = "PODCAST", bg: str = "#0B1220", accent: str = "#FACC15",
           fg: str = "#FFFFFF", sub_color: str = "#CBD5E1") -> Path:
    img = _background(frame, bg)
    draw = ImageDraw.Draw(img)
    margin, max_w = 80, SIZE[0] - 160

    # Hook: largest size that fits in at most 2 lines.
    for size in range(168, 70, -6):
        hook_font = _font(font_path, size, "Black")
        lines = _wrap(text.hook, hook_font, max_w)
        if len(lines) <= 2:
            break
    line_h = int(size * 1.18)
    sub_font = _font(font_path, 46, "Medium")
    tag_font = _font(font_path, 30, "Bold")
    block_h = 56 + 40 + line_h * len(lines) + (30 + 60 if text.sub else 0)
    y = (SIZE[1] - block_h) // 2

    # Tag pill
    tw = int(tag_font.getlength(tag))
    draw.rounded_rectangle([margin, y, margin + tw + 36, y + 52], radius=26, fill=accent)
    draw.text((margin + 18, y + 26), tag, font=tag_font, fill=bg, anchor="lm")
    y += 56 + 40

    # Hook with highlighted keyword
    hl_start = text.hook.find(text.highlight) if text.highlight else -1
    hl_range = range(hl_start, hl_start + len(text.highlight)) if hl_start >= 0 else range(0)
    pos = 0
    for line in lines:
        x = margin
        # account for whitespace dropped at wraps
        while pos < len(text.hook) and text.hook[pos] != line[0]:
            pos += 1
        for ch in line:
            color = accent if pos in hl_range else fg
            draw.text((x, y), ch, font=hook_font, fill=color)
            x += hook_font.getlength(ch)
            pos += 1
        y += line_h

    if text.sub:
        y += 30
        draw.rectangle([margin, y + 8, margin + 8, y + 52], fill=accent)
        draw.text((margin + 28, y), text.sub, font=sub_font, fill=sub_color)

    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, "JPEG", quality=90)
    # YouTube limit is 2 MB
    if out.stat().st_size > 2_000_000:
        img.save(out, "JPEG", quality=75)
    return out
