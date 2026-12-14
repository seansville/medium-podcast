"""Upload a video with the official YouTube Data API v3."""
from __future__ import annotations

import logging
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

from .config import YouTubeConfig
from .feed import Article

log = logging.getLogger(__name__)
SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube"]


def authorize(client_secret: Path, token_path: Path) -> Credentials:
    """One-time browser login; stores a refresh token for later unattended runs."""
    if not client_secret.exists():
        raise FileNotFoundError(f"找不到 OAuth 用戶端檔案：{client_secret}")
    flow = InstalledAppFlow.from_client_secrets_file(str(client_secret), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(creds.to_json(), "utf-8")
    token_path.chmod(0o600)
    return creds


def load_credentials(token_path: Path) -> Credentials:
    if not token_path.exists():
        raise RuntimeError("尚未授權 YouTube，請先執行：medium-podcast youtube-auth")
    creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as e:  # refresh token revoked or expired
                raise RuntimeError(
                    "YouTube 授權已失效，請重新執行：medium-podcast youtube-auth"
                ) from e
            token_path.write_text(creds.to_json(), "utf-8")
        else:
            raise RuntimeError("YouTube 授權無效，請重新執行：medium-podcast youtube-auth")
    return creds


def build_metadata(article: Article, cfg: YouTubeConfig) -> dict:
    title = cfg.title_template.format(title=article.title)
    # YouTube limits: title 100 chars, no angle brackets; description 5000 bytes.
    title = title.replace("<", "").replace(">", "")[:100]
    description = cfg.description_template.format(title=article.title, link=article.link)
    description = description.replace("<", "").replace(">", "")
    while len(description.encode("utf-8")) > 5000:
        description = description[:-50]
    tags, total = [], 0
    for t in [*article.tags, *cfg.extra_tags]:
        t = t.strip()
        if t and t not in tags and total + len(t) + 2 <= 480:
            tags.append(t)
            total += len(t) + 2
    snippet = {
        "title": title,
        "description": description,
        "tags": tags,
        "categoryId": cfg.category_id,
    }
    if cfg.default_language:
        snippet["defaultLanguage"] = cfg.default_language
        snippet["defaultAudioLanguage"] = cfg.default_language
    return {
        "snippet": snippet,
        "status": {"privacyStatus": cfg.privacy_status, "selfDeclaredMadeForKids": False},
    }


def upload(video: Path, article: Article, cfg: YouTubeConfig, token_path: Path) -> str:
    creds = load_credentials(token_path)
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    body = build_metadata(article, cfg)
    media = MediaFileUpload(str(video), mimetype="video/mp4", chunksize=16 * 1024 * 1024, resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        status, response = req.next_chunk(num_retries=5)
        if status:
            log.info("YouTube 上傳中 %d%%", int(status.progress() * 100))
    video_id = response["id"]
    log.info("YouTube 上傳完成：https://youtu.be/%s", video_id)
    if cfg.playlist_id:
        try:
            yt.playlistItems().insert(
                part="snippet",
                body={"snippet": {"playlistId": cfg.playlist_id,
                                  "resourceId": {"kind": "youtube#video", "videoId": video_id}}},
            ).execute()
        except HttpError as e:
            log.warning("加入播放清單失敗（影片已上傳）：%s", e)
    return video_id
