from __future__ import annotations

import argparse
import logging
import shutil
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .config import load_config
from .feed import fetch_feed


def _setup_logging(data_dir: Path, verbose: bool) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    fh = RotatingFileHandler(data_dir / "pipeline.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(sh)
    root.addHandler(fh)
    for noisy in ("googleapiclient.discovery_cache", "httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="medium-podcast", description="Medium → NotebookLM → YouTube")
    p.add_argument("-c", "--config", default="config.toml", help="設定檔路徑（預設 config.toml）")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="檢查新文章並處理（排程用這個）")
    r.add_argument("--dry-run", action="store_true", help="只列出會處理哪些文章")
    r.add_argument("--limit", type=int, help="這次最多處理幾篇")
    pr = sub.add_parser("process", help="手動處理（或重試）RSS 裡的某一篇文章")
    pr.add_argument("link", help="Medium 文章網址")
    pr.add_argument("--force", action="store_true", help="全部重做，包括重新產生與重新上傳")
    pr.add_argument("--reupload", action="store_true",
                    help="沿用已產生的 NotebookLM 影片，重新轉檔（例如調整語速）並上傳成一支新影片")
    pr.add_argument("--title", help="指定影片用的文章標題（文章不在 RSS 裡又讀不到標題時用）")
    pr.add_argument("--dry-run", action="store_true")
    sub.add_parser("list", help="列出 RSS 裡的文章與處理狀態")
    um = sub.add_parser("update-youtube", help="重新產生摘要，並更新已上傳影片的標題與說明")
    um.add_argument("link", help="Medium 文章網址")
    um.add_argument("--keep-summary", action="store_true", help="沿用之前產生的摘要與縮圖文字")
    th = sub.add_parser("thumbnail", help="只產生縮圖並打開預覽（不上傳）")
    th.add_argument("link", help="Medium 文章網址")
    th.add_argument("--new", action="store_true", help="重新請 NotebookLM 想縮圖文字")
    th.add_argument("--gender", choices=["male", "female"], help="手動指定主持人男女（會記住這一集）")
    ya = sub.add_parser("youtube-auth", help="第一次授權 YouTube 上傳（會開瀏覽器）")
    ya.add_argument("--manual", action="store_true",
                    help="印出網址，讓你在其他裝置（例如手機）上授權，再貼回結果")
    sub.add_parser("doctor", help="檢查環境設定")
    args = p.parse_args(argv)

    if getattr(args, "link", None):
        from .feed import clean_link
        args.link = clean_link(args.link)
    cfg = load_config(args.config)
    _setup_logging(cfg.data_dir, args.verbose)
    try:
        return _dispatch(args, cfg)
    except KeyboardInterrupt:
        logging.getLogger("medium_podcast").warning("使用者中斷")
        return 130
    except Exception as e:
        logging.getLogger("medium_podcast").error("執行失敗：%s", e, exc_info=args.verbose)
        return 1


def _dispatch(args, cfg) -> int:
    from .pipeline import Pipeline  # imported late so config errors show first

    logging.getLogger("medium_podcast").info("開始執行：%s", args.cmd)
    if args.cmd == "run":
        Pipeline(cfg, dry_run=args.dry_run).run(limit=args.limit)
        return 0
    if args.cmd == "process":
        return 0 if Pipeline(cfg, dry_run=args.dry_run).process_link(args.link, force=args.force, title=args.title, reupload=args.reupload) or args.dry_run else 1
    if args.cmd == "update-youtube":
        Pipeline(cfg).refresh_youtube(args.link, new_summary=not args.keep_summary)
        return 0
    if args.cmd == "thumbnail":
        out = Pipeline(cfg).preview_thumbnail(args.link, refresh=args.new, gender=args.gender)
        print("縮圖：", out)
        if sys.platform == "darwin":
            import subprocess
            subprocess.run(["open", str(out)], check=False)
        return 0
    if args.cmd == "list":
        pl = Pipeline(cfg, dry_run=True)
        for a in reversed(fetch_feed(cfg.medium.feed_url)):
            rec = pl.state.get(a.guid) or {}
            yt = f" https://youtu.be/{rec['youtube_id']}" if rec.get("youtube_id") else ""
            date = a.published.date() if a.published else "?"
            print(f"[{rec.get('status', 'new'):<11}] {date} {a.title}\n    {a.link}{yt}")
        return 0
    if args.cmd == "youtube-auth":
        from .youtube import authorize
        authorize(cfg.path(cfg.youtube.client_secret_file), cfg.data_dir / "youtube_token.json",
                  manual=args.manual)
        print("YouTube 授權完成，token 存在", cfg.data_dir / "youtube_token.json")
        return 0
    if args.cmd == "doctor":
        return doctor(cfg)
    return 1


def doctor(cfg) -> int:
    ok = True

    def check(name: str, good: bool, hint: str = "") -> None:
        nonlocal ok
        ok &= good
        print(f"{'✅' if good else '❌'} {name}" + ("" if good else f"\n   → {hint}"))

    check("ffmpeg", bool(shutil.which("ffmpeg")) or (cfg.notebooklm.mode == "video" and cfg.video.speed == 1.0), "brew install ffmpeg")
    try:
        n = len(fetch_feed(cfg.medium.feed_url))
        check(f"Medium RSS（{n} 篇）：{cfg.medium.feed_url}", n > 0, "確認 config.toml 的 Medium 帳號")
    except Exception as e:
        check("Medium RSS", False, str(e))
    try:
        import asyncio

        from notebooklm import NotebookLMClient

        async def _probe():
            async with NotebookLMClient.from_storage() as c:
                return await c.notebooks.list()
        asyncio.run(_probe())
        check("NotebookLM 登入", True)
    except Exception as e:
        check("NotebookLM 登入", False, f"執行 uv run notebooklm login（{type(e).__name__}: {e}）")
    secret = cfg.path(cfg.youtube.client_secret_file)
    check(f"YouTube OAuth 用戶端檔案：{secret}", secret.exists(), "依 README 在 Google Cloud 建立並下載")
    token = cfg.data_dir / "youtube_token.json"
    if token.exists():
        try:
            from .youtube import load_credentials
            load_credentials(token)
            check("YouTube 授權", True)
        except Exception as e:
            check("YouTube 授權", False, str(e))
    else:
        check("YouTube 授權", False, "執行 uv run medium-podcast youtube-auth")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
