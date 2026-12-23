"""Create a NotebookLM notebook from an article and download the generated media.

Uses the unofficial notebooklm-py library (cookie-based login on Sean's own
account). Google has no official API for generating overviews on personal
accounts yet; swap this module out once it does.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

from notebooklm import (
    AudioFormat,
    AudioLength,
    NotebookLMClient,
    VideoFormat,
    VideoStyle,
)

from .config import NotebookConfig
from .feed import Article

log = logging.getLogger(__name__)

VIDEO_FORMATS = {"explainer": VideoFormat.EXPLAINER, "brief": VideoFormat.BRIEF}
VIDEO_STYLES = {
    "auto": VideoStyle.AUTO_SELECT,
    "custom": VideoStyle.CUSTOM,
    "classic": VideoStyle.CLASSIC,
    "whiteboard": VideoStyle.WHITEBOARD,
    "kawaii": VideoStyle.KAWAII,
    "anime": VideoStyle.ANIME,
    "watercolor": VideoStyle.WATERCOLOR,
    "retro_print": VideoStyle.RETRO_PRINT,
    "heritage": VideoStyle.HERITAGE,
    "paper_craft": VideoStyle.PAPER_CRAFT,
}
AUDIO_FORMATS = {
    "deep_dive": AudioFormat.DEEP_DIVE,
    "brief": AudioFormat.BRIEF,
    "critique": AudioFormat.CRITIQUE,
    "debate": AudioFormat.DEBATE,
}
AUDIO_LENGTHS = {
    "short": AudioLength.SHORT,
    "default": AudioLength.DEFAULT,
    "long": AudioLength.LONG,
}


def _pick(table: dict, key: str, field: str):
    try:
        return table[key.lower()]
    except KeyError:
        raise ValueError(f"notebooklm.{field} 不支援 {key!r}，可用：{', '.join(table)}") from None


# Always appended to the generation instructions (even if config.toml has older ones),
# so narration stays on the ideas instead of where they were published.
CONTENT_ONLY_RULE = (
    "重要：只講內容本身的觀點、論述與例子。不要提到 Medium、部落格、平台、網站、網址，"
    "不要提到這是一篇文章或「作者說」，也不要提到讀者反應、熱烈討論、拍手、按讚、留言或人氣。"
)


def full_instructions(instructions: str) -> str:
    return f"{instructions.strip()}\n\n{CONTENT_ONLY_RULE}".strip()


def article_source_text(article: Article) -> str:
    # Title and body only: no URL or platform name for NotebookLM to pick up.
    return f"# {article.title}\n\n{article.text}"


async def create_notebook(article: Article) -> tuple[str, str]:
    """Create a notebook holding the article. Returns (notebook_id, source_id)."""
    async with NotebookLMClient.from_storage() as client:
        nb = await client.notebooks.create(article.title[:100] or "Medium article")
        text = article.text
        if len(text) >= 200:
            # Use the RSS body: Medium pages often block crawlers, so adding the
            # URL can yield an empty source.
            src = await client.sources.add_text(
                nb.id, article.title, article_source_text(article), wait=True
            )
        else:
            # Last resort: NotebookLM reads the live page, which also carries Medium's
            # chrome (claps, responses); CONTENT_ONLY_RULE keeps that out of the narration.
            log.info("拿不到文章內文，改用網址加入來源：%s", article.link)
            src = await client.sources.add_url(nb.id, article.link, wait=True, wait_timeout=300)
        return nb.id, src.id


async def generate_media(notebook_id: str, cfg: NotebookConfig, out_path: Path, task_id: str | None = None,
                         on_task=None) -> Path:
    """Generate a Video or Audio Overview and download it to out_path.

    If task_id is given (a previous run started generation), resume waiting on it
    instead of starting a new generation.
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    async with NotebookLMClient.from_storage() as client:
        arts = client.artifacts
        if not task_id:
            if cfg.mode == "video":
                status = await arts.generate_video(
                    notebook_id,
                    language=cfg.language,
                    instructions=full_instructions(cfg.instructions),
                    video_format=_pick(VIDEO_FORMATS, cfg.video_format, "video_format"),
                    video_style=_pick(VIDEO_STYLES, cfg.video_style, "video_style"),
                    style_prompt=cfg.style_prompt or None,
                )
            else:
                status = await arts.generate_audio(
                    notebook_id,
                    language=cfg.language,
                    instructions=full_instructions(cfg.instructions),
                    audio_format=_pick(AUDIO_FORMATS, cfg.audio_format, "audio_format"),
                    audio_length=_pick(AUDIO_LENGTHS, cfg.audio_length, "audio_length"),
                )
            if status.is_failed:
                raise RuntimeError(f"NotebookLM 拒絕產生內容：{status.error or status.error_code}")
            task_id = status.task_id
            if on_task:
                on_task(task_id)
            log.info("NotebookLM 開始產生 %s（task %s）", cfg.mode, task_id)

        final = await arts.wait_for_completion(
            notebook_id, task_id, initial_interval=15, max_interval=60, timeout=cfg.timeout_seconds
        )
        if not final.is_complete:
            raise RuntimeError(f"NotebookLM 產生失敗或逾時：{final.status} {final.error or ''}")
        if cfg.mode == "video":
            await arts.download_video(notebook_id, str(out_path), artifact_id=task_id)
        else:
            await arts.download_audio(notebook_id, str(out_path), artifact_id=task_id)
    return out_path


_CITATION_RE = re.compile(r"\s*\[\d+(?:\s*[-,–]\s*\d+)*\]")


def clean_summary(text: str) -> str:
    """Drop NotebookLM citation markers like [1] or [2, 3] and markdown bold."""
    text = _CITATION_RE.sub("", text or "")
    text = text.replace("**", "")
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


async def write_summary(notebook_id: str, prompt: str) -> str:
    async with NotebookLMClient.from_storage() as client:
        result = await client.chat.ask(notebook_id, prompt)
    summary = clean_summary(result.answer)
    if not summary:
        raise RuntimeError("NotebookLM 沒有回傳摘要內容")
    return summary


async def ask(notebook_id: str, prompt: str) -> str:
    async with NotebookLMClient.from_storage() as client:
        result = await client.chat.ask(notebook_id, prompt)
    return result.answer or ""
