"""Orchestrates one run: new articles → NotebookLM media → mp4 → YouTube."""
from __future__ import annotations

import asyncio
import fcntl
import logging
import re
from contextlib import contextmanager
from pathlib import Path

from . import notebook, video, youtube
from .config import Config
from .feed import Article, fetch_article_page, fetch_feed, matches_tags, post_id
from .notify import notify
from .state import State

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 3


def slug(article: Article) -> str:
    # Medium links end in "-<12 hex id>"; fall back to a cleaned title.
    m = re.search(r"([0-9a-f]{10,12})$", article.link)
    return m.group(1) if m else re.sub(r"\W+", "-", article.title)[:40] or "article"


@contextmanager
def run_lock(data_dir: Path):
    data_dir.mkdir(parents=True, exist_ok=True)
    with open(data_dir / ".lock", "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("另一個執行還在進行中，這次先跳過") from None
        yield


class Pipeline:
    def __init__(self, cfg: Config, dry_run: bool = False):
        self.cfg = cfg
        self.dry_run = dry_run
        self.state = State(cfg.data_dir / "state.json")
        self.token_path = cfg.data_dir / "youtube_token.json"

    # ---- selection -------------------------------------------------------
    def pending_articles(self, articles: list[Article]) -> list[Article]:
        if not self.state.initialized and self.cfg.app.skip_existing_on_first_run:
            for a in articles:
                if not self.state.get(a.guid):
                    self.state.ensure(a.guid, status="skipped", title=a.title, link=a.link,
                                      reason="first run baseline")
            if not self.dry_run:
                self.state.mark_initialized()
            log.info("第一次執行：記錄 %d 篇既有文章為已看過，之後只處理新文章", len(articles))
            return []
        if not self.state.initialized and not self.dry_run:
            self.state.mark_initialized()
        out = []
        for a in articles:
            rec = self.state.get(a.guid)
            if rec and rec.get("status") in {"done", "skipped"}:
                continue
            if rec and rec.get("status") == "failed":
                continue  # needs `medium-podcast process <url>` to retry
            if not matches_tags(a, self.cfg.medium.include_tags):
                if not self.dry_run:
                    self.state.update(a.guid, status="skipped", title=a.title, link=a.link,
                                      reason="tag filter")
                continue
            out.append(a)
        return out

    # ---- processing ------------------------------------------------------
    def run(self, limit: int | None = None) -> int:
        with run_lock(self.cfg.data_dir):
            articles = fetch_feed(self.cfg.medium.feed_url)
            todo = self.pending_articles(articles)
            if limit:
                todo = todo[:limit]
            if not todo:
                log.info("沒有新文章")
                return 0
            ok = 0
            for a in todo:
                if self.dry_run:
                    log.info("[dry-run] 會處理：%s %s", a.title, a.link)
                    continue
                ok += self.process(a)
            return ok

    def process_link(self, link: str, force: bool = False, title: str | None = None) -> int:
        with run_lock(self.cfg.data_dir):
            log.info("讀取 RSS：%s", self.cfg.medium.feed_url)
            a = self.find_article(link, fetch_feed(self.cfg.medium.feed_url))
            if a is None:
                log.info("RSS 裡沒有這篇，改讓 NotebookLM 直接讀網址")
                a = fetch_article_page(link, title)
            elif title:
                a.title = title
            rec = self.state.ensure(a.guid, title=a.title, link=a.link)
            if force or rec.get("status") in {"failed", "skipped"}:
                rec.update(status="pending", attempts=0, error=None)
                if force:
                    for k in ("notebook_id", "task_id", "media_path", "video_path", "youtube_id"):
                        rec.pop(k, None)
            self.state.save()
            if self.dry_run:
                log.info("[dry-run] 會處理：%s", a.title)
                return 0
            return self.process(a)

    @staticmethod
    def find_article(link: str, articles: list[Article]) -> Article | None:
        pid = post_id(link)
        clean = link.split("?")[0].rstrip("/")
        for a in articles:
            if pid and pid in {post_id(a.link), post_id(a.guid)}:
                return a
            if a.link.rstrip("/") == clean or a.guid == clean:
                return a
        return None

    def process(self, a: Article) -> int:
        rec = self.state.ensure(a.guid, title=a.title, link=a.link)
        if rec.get("status") == "done":
            log.info("已完成過：%s https://youtu.be/%s", a.title, rec.get("youtube_id"))
            return 0
        log.info("開始處理：%s（%s）", a.title, a.link)
        rec["attempts"] = rec.get("attempts", 0) + 1
        self.state.update(a.guid, status="in_progress")
        work = self.cfg.data_dir / "episodes" / slug(a)
        try:
            self._steps(a, rec, work)
        except Exception as e:
            log.exception("處理失敗：%s", a.title)
            failed = rec["attempts"] >= MAX_ATTEMPTS
            self.state.update(a.guid, status="failed" if failed else "pending", error=str(e)[:500])
            notify("Podcast 自動化失敗" if failed else "Podcast 自動化出錯，下次會重試",
                   f"{a.title}：{e}", self.cfg.app.notify)
            return 0
        self.state.update(a.guid, status="done", error=None)
        notify("Podcast 已上傳 YouTube", f"{a.title}（{self.cfg.youtube.privacy_status}）",
               self.cfg.app.notify)
        return 1

    def _steps(self, a: Article, rec: dict, work: Path) -> None:
        nb_cfg = self.cfg.notebooklm
        if not rec.get("notebook_id"):
            log.info("建立 NotebookLM 筆記本：%s", a.title)
            nb_id, src_id = asyncio.run(notebook.create_notebook(a))
            self.state.update(a.guid, notebook_id=nb_id, source_id=src_id)

        media_ext = "mp4" if nb_cfg.mode == "video" else "m4a"
        media_path = work / f"notebooklm.{media_ext}"
        if not rec.get("media_path") or not Path(rec["media_path"]).exists():
            def remember(task_id: str) -> None:
                self.state.update(a.guid, task_id=task_id, mode=nb_cfg.mode)
            task_id = rec.get("task_id") if rec.get("mode") == nb_cfg.mode else None
            asyncio.run(notebook.generate_media(rec["notebook_id"], nb_cfg, media_path,
                                                task_id=task_id, on_task=remember))
            self.state.update(a.guid, media_path=str(media_path))

        if not rec.get("video_path") or not Path(rec["video_path"]).exists():
            if nb_cfg.mode == "video":
                video_path = media_path
            else:
                cover_src = self.cfg.path(self.cfg.video.cover_image) if self.cfg.video.cover_image else None
                cover = video.make_cover(a.title, self.cfg.video, work / "cover.png", cover_src)
                video_path = video.audio_to_video(media_path, cover, work / "episode.mp4")
            self.state.update(a.guid, video_path=str(video_path))

        if not rec.get("youtube_id"):
            vid = youtube.upload(Path(rec["video_path"]), a, self.cfg.youtube, self.token_path)
            self.state.update(a.guid, youtube_id=vid)
