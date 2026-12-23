"""Orchestrates one run: new articles → NotebookLM media → mp4 → YouTube."""
from __future__ import annotations

import asyncio
import fcntl
import logging
import re
from contextlib import contextmanager
from pathlib import Path

from . import imagegen, music_synth, voice, notebook, thumbnail, thumbnail_studio, video, youtube
from .config import Config
from .feed import Article, clean_link, fetch_article_page, fetch_feed, matches_tags, post_id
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

    def process_link(self, link: str, force: bool = False, title: str | None = None,
                     reupload: bool = False) -> int:
        with run_lock(self.cfg.data_dir):
            log.info("讀取 RSS：%s", self.cfg.medium.feed_url)
            a = self.find_article(link, fetch_feed(self.cfg.medium.feed_url))
            if a is None:
                log.info("RSS 裡沒有這篇，改讓 NotebookLM 直接讀網址")
                a = fetch_article_page(link, title)
            elif title:
                a.title = title
            rec = self.state.ensure(a.guid, title=a.title, link=a.link)
            if reupload:
                for k in ("video_path", "youtube_id", "thumbnail_set"):
                    rec.pop(k, None)
            if force or reupload or rec.get("status") in {"failed", "skipped"}:
                rec.update(status="pending", attempts=0, error=None)
                if force:
                    for k in ("notebook_id", "task_id", "media_path", "video_path", "youtube_id", "thumbnail_set"):
                        rec.pop(k, None)
            self.state.save()
            if self.dry_run:
                log.info("[dry-run] 會處理：%s", a.title)
                return 0
            return self.process(a)

    @staticmethod
    def find_article(link: str, articles: list[Article]) -> Article | None:
        pid = post_id(link)
        clean = clean_link(link).split("?")[0].rstrip("/")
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
                video_path = video.audio_to_video(media_path, cover, work / "raw.mp4")
            mcfg = self.cfg.music
            music = None
            if mcfg.enabled:
                music = video.pick_music(self.cfg.path(mcfg.folder), a.guid)
                if music is None:
                    bed = self.cfg.data_dir / "music" / f"{mcfg.style}.m4a"
                    music = bed if bed.exists() else music_synth.write(mcfg.style, bed)
            video_path = video.postprocess(video_path, work / "episode.mp4", self.cfg.video.speed,
                                           music, mcfg.volume, mcfg.ducking)
            self.state.update(a.guid, video_path=str(video_path))

        summary = self._summary(a, rec)
        if not rec.get("youtube_id"):
            vid = youtube.upload(Path(rec["video_path"]), a, self.cfg.youtube, self.token_path,
                                 summary=summary)
            self.state.update(a.guid, youtube_id=vid)

        if self.cfg.thumbnail.enabled and not rec.get("thumbnail_set"):
            try:
                img = self.make_thumbnail(a, rec, work)
                if youtube.set_thumbnail(rec["youtube_id"], img, self.token_path):
                    self.state.update(a.guid, thumbnail_set=True)
            except Exception as e:  # a thumbnail must never fail the episode
                log.warning("縮圖處理失敗（影片已上傳）：%s", e)

    def make_thumbnail(self, a: Article, rec: dict, work: Path, refresh: bool = False,
                       gender: str | None = None) -> Path:
        if self.cfg.thumbnail.layout == "studio":
            return self._studio_thumbnail(a, rec, work, refresh, gender)
        tcfg = self.cfg.thumbnail
        if refresh or not rec.get("thumbnail_text"):
            try:
                answer = asyncio.run(notebook.ask(rec["notebook_id"], tcfg.hook_prompt or thumbnail.HOOK_PROMPT))
            except Exception as e:
                log.warning("產生縮圖文字失敗，改用標題：%s", e)
                answer = ""
            t = thumbnail.parse_hook(answer, a.title)
            self.state.update(a.guid, thumbnail_text={"hook": t.hook, "highlight": t.highlight,
                                                      "sub": t.sub, "scene": t.scene})
            (work / "scene.png").unlink(missing_ok=True)
        t = thumbnail.ThumbnailText(**rec["thumbnail_text"])
        scene_img = self._scene_image(t, work)
        frame = None
        if not scene_img and tcfg.use_video_frame and rec.get("video_path"):
            frame = thumbnail.video_frame(Path(rec["video_path"]), work / "frame.png")
        font = thumbnail.ensure_font(tcfg.font_path, self.cfg.data_dir / "fonts")
        out = thumbnail.render(t, work / "thumbnail.jpg", font, frame, tag=tcfg.tag,
                               bg=tcfg.background_color, accent=tcfg.accent_color,
                               scene_image=scene_img)
        log.info("縮圖：%s（%s）", out, t.hook)
        return out

    def _host_gender(self, a: Article, rec: dict, override: str | None = None) -> str:
        choice = override or self.cfg.thumbnail.host_gender
        if choice in {"male", "female"}:
            return choice
        if rec.get("host_gender"):
            return rec["host_gender"]
        src = rec.get("media_path") or rec.get("video_path")
        try:
            g = voice.guess_gender(Path(src)).gender if src and Path(src).exists() else "female"
        except Exception as e:
            log.warning("判斷旁白男女失敗，預設用女性主持人：%s", e)
            g = "female"
        self.state.update(a.guid, host_gender=g)
        return g

    def _studio_thumbnail(self, a: Article, rec: dict, work: Path, refresh: bool,
                          gender: str | None = None) -> Path:
        tcfg = self.cfg.thumbnail
        gender = self._host_gender(a, rec, gender)
        host_dir = self.cfg.path(tcfg.host_folder) / gender
        photos = thumbnail_studio.list_photos(host_dir)
        if refresh or not rec.get("studio_text"):
            prompt = tcfg.hook_prompt or thumbnail_studio.PROMPT
            if tcfg.ai_scene:
                prompt += thumbnail_studio.SCENE_LINE
            elif photos:
                prompt += thumbnail_studio.MOOD_LINE.format(moods="、".join(p.stem for p in photos))
            try:
                answer = asyncio.run(notebook.ask(rec["notebook_id"], prompt))
            except Exception as e:
                log.warning("產生縮圖文字失敗，改用標題：%s", e)
                answer = ""
            t = thumbnail_studio.parse(answer, a.title)
            self.state.update(a.guid, studio_text=vars(t))
            (work / "scene.png").unlink(missing_ok=True)
        t = thumbnail_studio.StudioText(**rec["studio_text"])
        scene = self._host_scene(t, gender, photos, a.guid, work) if tcfg.ai_scene else None
        person = None
        photo = None if scene else thumbnail_studio.pick_photo(host_dir, t.mood, a.guid)
        if photo:
            try:
                person = thumbnail_studio.cutout(photo)
            except Exception as e:
                log.warning("主持人照片處理失敗，先用剪影：%s", e)
        font = thumbnail.ensure_font(tcfg.font_path, self.cfg.data_dir / "fonts")
        out = thumbnail_studio.render(t, work / "thumbnail.jpg", font, person, seed=a.guid, scene=scene)
        log.info("縮圖：%s（%s / %s，%s主持人：%s）", out, t.line1, t.line2,
                 "男" if gender == "male" else "女",
                 "Gemini 生成" if scene else ("免費版，照片 " + photo.name if person is not None
                                              else "免費版，灰色剪影"))
        return out

    def _host_scene(self, t, gender: str, photos: list[Path], seed: str, work: Path) -> Path | None:
        """Per-episode Gemini image of the host; None (→ free layout) without a key or on failure."""
        tcfg = self.cfg.thumbnail
        out = work / "scene.png"
        if out.exists():
            return out
        key = imagegen.load_api_key(self.cfg.base_dir / ".env")
        if not key:
            log.warning("⚠️ 這次封面沒有用到 Gemini，改用免費版。原因：找不到 GEMINI_API_KEY"
                        "（請在 %s 加一行 GEMINI_API_KEY=…，見 README 6b）", self.cfg.base_dir / ".env")
            return None
        ref = next((p for p in photos if p.stem.lower() in {"ref", "reference", "smile"}),
                   photos[0] if photos else None)
        scene = t.scene or f"The host reacts expressively to the idea: {t.line1} {t.line2}"
        try:
            return imagegen.generate_host_scene(
                scene, gender, out, key, tcfg.image_model, reference=ref,
                host_left=thumbnail_studio.host_on_left(seed), accent_name=tcfg.accent_name)
        except Exception as e:
            log.warning("⚠️ 這次封面沒有用到 Gemini，改用免費版（剪影/照片）。原因：%s", _gemini_reason(e))
            log.debug("Gemini 原始錯誤：%s", e)
            return None

    def _scene_image(self, t, work: Path) -> Path | None:
        tcfg = self.cfg.thumbnail
        out = work / "scene.png"
        if not tcfg.ai_scene:
            return None
        if out.exists():
            return out
        key = imagegen.load_api_key(self.cfg.base_dir / ".env")
        if not key:
            log.warning("沒有 GEMINI_API_KEY，縮圖改用影片畫面當背景（設定方式見 README）")
            return None
        scene = t.scene or f"A thoughtful tech professional reacting to: {t.hook}"
        try:
            return imagegen.generate_scene(scene, out, key, tcfg.image_model, tcfg.accent_name)
        except Exception as e:
            log.warning("AI 情境圖產生失敗，改用影片畫面：%s", e)
            return None

    def _summary(self, a: Article, rec: dict, refresh: bool = False) -> str:
        if "{summary}" not in self.cfg.youtube.description_template:
            return ""
        if rec.get("summary") and not refresh:
            return rec["summary"]
        try:
            log.info("請 NotebookLM 寫影片說明摘要")
            summary = asyncio.run(notebook.write_summary(rec["notebook_id"],
                                                         self.cfg.youtube.summary_prompt))
        except Exception as e:
            # A missing summary should not block the upload.
            log.warning("產生摘要失敗，改用文章開頭：%s", e)
            summary = a.text[:300].strip()
        self.state.update(a.guid, summary=summary)
        return summary

    def refresh_youtube(self, link: str, new_summary: bool = True) -> None:
        """Regenerate the summary and rewrite an uploaded video's title/description."""
        pid = post_id(link)
        found = [(g, r) for g, r in self.state.data["articles"].items()
                 if r.get("youtube_id") and pid and pid in {post_id(g), post_id(r.get("link", ""))}]
        if not found:
            raise RuntimeError("找不到這篇文章已上傳的影片紀錄")
        guid, rec = found[0]
        a = self.find_article(link, fetch_feed(self.cfg.medium.feed_url)) or Article(
            guid=guid, title=rec["title"], link=rec["link"], published=None)
        summary = self._summary(a, rec, refresh=new_summary)
        youtube.update_metadata(rec["youtube_id"], a, self.cfg.youtube, self.token_path, summary)
        if self.cfg.thumbnail.enabled:
            img = self.make_thumbnail(a, rec, self._workdir(a, guid), refresh=new_summary)
            if youtube.set_thumbnail(rec["youtube_id"], img, self.token_path):
                self.state.update(guid, thumbnail_set=True)

    def _workdir(self, a: Article, guid: str) -> Path:
        return self.cfg.data_dir / "episodes" / slug(a)

    def preview_thumbnail(self, link: str, refresh: bool = False, gender: str | None = None) -> Path:
        pid = post_id(link)
        found = [(g, r) for g, r in self.state.data["articles"].items()
                 if r.get("notebook_id") and pid and pid in {post_id(g), post_id(r.get("link", ""))}]
        if not found:
            raise RuntimeError("這篇還沒建立過 NotebookLM 筆記本，請先用 process 處理")
        guid, rec = found[0]
        a = Article(guid=guid, title=rec["title"], link=rec["link"], published=None)
        if gender:
            self.state.update(guid, host_gender=gender)
        return self.make_thumbnail(a, rec, self._workdir(a, guid), refresh=refresh, gender=gender)


def _gemini_reason(e: Exception) -> str:
    """Short, actionable explanation of a Gemini image error."""
    msg = str(e)
    if "free_tier" in msg or ("429" in msg and "limit: 0" in msg):
        return ("這個金鑰所屬的 Google 專案還沒開通付款，生圖模型沒有免費額度。"
                "請到 https://aistudio.google.com/apikey 對該專案按「Set up billing」，"
                "開通後幾分鐘再跑一次 thumbnail --new")
    if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
        return "超過 Gemini 用量上限，請稍後再試，或到 https://aistudio.google.com/rate-limit 查看"
    if "API_KEY_INVALID" in msg or "API key not valid" in msg:
        return "GEMINI_API_KEY 無效，請到 https://aistudio.google.com/apikey 重新複製金鑰到 .env"
    if "403" in msg or "PERMISSION_DENIED" in msg:
        return "金鑰沒有權限使用這個模型，請確認專案已開通 Gemini API 與付款"
    return msg.splitlines()[0][:300]

