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


MUSIC_EXTS = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg"}


def pick_music(folder: Path, seed: str) -> Path | None:
    """Rotate through the user's music files, stable per episode."""
    if not folder.is_dir():
        return None
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in MUSIC_EXTS)
    if not files:
        return None
    return files[sum(map(ord, seed)) % len(files)]


def _atempo(speed: float) -> str:
    return f"atempo={speed:.4f}"


def audio_channels(src: Path) -> int:
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                            "stream=channels", "-of", "csv=p=0", str(src)],
                           capture_output=True, text=True, check=True)
        return int(r.stdout.strip() or 2)
    except Exception:
        return 2


def postprocess_command(src: Path, out: Path, speed: float = 1.0, music: Path | None = None,
                        music_volume: float = 0.18, ducking: bool = True,
                        voice_channels: int = 2) -> list[str]:
    """Re-time the video (pitch kept) and lay a looping music bed under the narration."""
    slow = abs(speed - 1.0) >= 1e-3
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src)]
    graph = []
    graph.append(f"[0:v]setpts=PTS/{speed:.4f}[v]" if slow else "[0:v]null[v]")
    # Mono narration → both channels at full level (a plain upmix would drop it 3 dB).
    to_stereo = "pan=stereo|c0=c0|c1=c0" if voice_channels == 1 else "aformat=channel_layouts=stereo"
    graph.append(f"[0:a]{_atempo(speed) if slow else 'anull'},{to_stereo}[voice]")
    if music:
        cmd += ["-stream_loop", "-1", "-i", str(music)]
        graph.append(f"[1:a]aformat=channel_layouts=stereo,volume={music_volume:.3f},afade=t=in:d=3[bed]")
        if ducking:
            # Music dips further while someone is speaking, comes back in pauses.
            graph.append("[voice]asplit=2[vo][vkey]")
            graph.append("[bed][vkey]sidechaincompress=threshold=0.05:ratio=3:attack=50:release=800[duck]")
            graph.append("[vo][duck]amix=inputs=2:duration=first:normalize=0[a]")
        else:
            graph.append("[voice][bed]amix=inputs=2:duration=first:normalize=0[a]")
    else:
        graph.append("[voice]anull[a]")
    return cmd + [
        "-filter_complex", ";".join(graph),
        "-map", "[v]", "-map", "[a]", "-shortest",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        str(out),
    ]


def postprocess(src: Path, out: Path, speed: float = 1.0, music: Path | None = None,
                music_volume: float = 0.18, ducking: bool = True) -> Path:
    if abs(speed - 1.0) < 1e-3 and not music:
        return src
    if not shutil.which("ffmpeg"):
        raise RuntimeError("調整語速或加背景音樂需要 ffmpeg，請先執行：brew install ffmpeg")
    log.info("後製：速度 %.2f 倍，背景音樂 %s", speed, music.name if music else "無")
    subprocess.run(postprocess_command(src, out, speed, music, music_volume, ducking,
                                       audio_channels(src)), check=True)
    return out


def change_speed(src: Path, out: Path, speed: float) -> Path:
    return postprocess(src, out, speed)
