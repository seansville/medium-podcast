"""Audio mode only: turn an audio file + cover image into an mp4 for YouTube."""
from __future__ import annotations

import logging
import shutil
import subprocess
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .config import VideoConfig

log = logging.getLogger(__name__)
SIZE = (1920, 1080)


def _wrap(title: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    # CJK text has no spaces, so wrap character by character.
    lines, line = [], ""
    for ch in title:
        if font.getlength(line + ch) > max_width and line:
            lines.append(line)
            line = ch
        else:
            line += ch
    if line:
        lines.append(line)
    return lines


def make_cover(title: str, cfg: VideoConfig, out: Path, cover_path: Path | None) -> Path:
    if cover_path and cover_path.exists():
        img = Image.open(cover_path).convert("RGB")
        img = img.resize(SIZE)
    else:
        img = Image.new("RGB", SIZE, cfg.background_color)
    if cfg.overlay_title and title:
        try:
            font = ImageFont.truetype(cfg.font_path, 84)
        except OSError:
            log.warning("找不到字型 %s，封面不加標題", cfg.font_path)
            font = None
        if font:
            draw = ImageDraw.Draw(img, "RGBA")
            lines = _wrap(title, font, SIZE[0] - 300)[:4]
            line_h = 120
            top = (SIZE[1] - line_h * len(lines)) // 2
            draw.rectangle([(100, top - 60), (SIZE[0] - 100, top + line_h * len(lines) + 40)],
                           fill=(0, 0, 0, 110))
            for i, line in enumerate(lines):
                w = font.getlength(line)
                draw.text(((SIZE[0] - w) / 2, top + i * line_h), line, font=font, fill=cfg.text_color)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return out


def ffmpeg_command(cover: Path, audio: Path, out: Path) -> list[str]:
    return [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-loop", "1", "-framerate", "1", "-i", str(cover),
        "-i", str(audio),
        "-c:v", "libx264", "-tune", "stillimage", "-preset", "veryfast",
        "-pix_fmt", "yuv420p", "-r", "1",
        "-c:a", "aac", "-b:a", "192k",
        "-shortest", "-movflags", "+faststart",
        str(out),
    ]


def audio_to_video(audio: Path, cover: Path, out: Path) -> Path:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("找不到 ffmpeg，請先執行：brew install ffmpeg")
    subprocess.run(ffmpeg_command(cover, audio, out), check=True)
    return out


def _atempo(speed: float) -> str:
    # atempo accepts 0.5–100 per filter; chain for anything below 0.5 (not expected).
    return f"atempo={speed:.4f}"


def speed_command(src: Path, out: Path, speed: float) -> list[str]:
    """Slow down / speed up a video without changing voice pitch, keeping A/V in sync."""
    return [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
        "-filter_complex", f"[0:v]setpts=PTS/{speed:.4f}[v];[0:a]{_atempo(speed)}[a]",
        "-map", "[v]", "-map", "[a]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        str(out),
    ]


def change_speed(src: Path, out: Path, speed: float) -> Path:
    if abs(speed - 1.0) < 1e-3:
        return src
    if not shutil.which("ffmpeg"):
        raise RuntimeError("調整語速需要 ffmpeg，請先執行：brew install ffmpeg")
    log.info("調整播放速度為 %.2f 倍", speed)
    subprocess.run(speed_command(src, out, speed), check=True)
    return out
