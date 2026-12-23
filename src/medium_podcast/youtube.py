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


def authorize(client_secret: Path, token_path: Path, manual: bool = False) -> Credentials:
    """One-time browser login; stores a refresh token for later unattended runs.

    manual=True: print the URL so it can be opened on any device (e.g. a phone),
    then paste back the address the browser lands on after consent.
    """
    if not client_secret.exists():
        raise FileNotFoundError(f"找不到 OAuth 用戶端檔案：{client_secret}")
    flow = InstalledAppFlow.from_client_secrets_file(str(client_secret), SCOPES)
    if manual:
        creds = _manual_flow(flow)
    else:
        creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(creds.to_json(), "utf-8")
    token_path.chmod(0o600)
    return creds


def _manual_flow(flow: InstalledAppFlow) -> Credentials:
    import os

    # The redirect target is plain-http localhost, which oauthlib rejects by default.
    os.environ.setdefault("OAUTHLIB_INSECURE_TRANSPORT", "1")
    flow.redirect_uri = "http://localhost:8765/"
    url, _ = flow.authorization_url(prompt="consent", access_type="offline")
    print("\n1. 用任何裝置的瀏覽器（例如手機）打開這個網址並完成授權：\n")
    print(url)
    print("\n2. 授權完成後瀏覽器會跳到一個打不開的 localhost 頁面，這是正常的。")
    print("   把那一頁網址列的完整網址（http://localhost:8765/?state=...&code=...）貼到這裡：\n")
    response = input("> ").strip()
    if "code=" not in response:
        raise RuntimeError("貼上的網址裡沒有 code=，請重新執行一次")
    flow.fetch_token(authorization_response=response)
    return flow.credentials


def load_credentials(token_path: Path) -> Credentials:
    if not token_path.exists():
        raise RuntimeError("尚未授權 YouTube，請先執行：uv run medium-podcast youtube-auth --manual")
    creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as e:  # refresh token revoked or expired
                raise RuntimeError(
                    "YouTube 授權已失效，請重新執行：uv run medium-podcast youtube-auth --manual"
                ) from e
            token_path.write_text(creds.to_json(), "utf-8")
        else:
            raise RuntimeError("YouTube 授權無效，請重新執行：uv run medium-podcast youtube-auth --manual")
    return creds


def build_metadata(article: Article, cfg: YouTubeConfig, summary: str = "") -> dict:
    title = cfg.title_template.format(title=article.title)
    # YouTube limits: title 100 chars, no angle brackets; description 5000 bytes.
    title = title.replace("<", "").replace(">", "")[:100]
    description = cfg.description_template.format(
        title=article.title, link=article.link, summary=summary
    ).strip()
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


def upload(video: Path, article: Article, cfg: YouTubeConfig, token_path: Path,
           summary: str = "") -> str:
    creds = load_credentials(token_path)
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    body = build_metadata(article, cfg, summary)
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


def update_metadata(video_id: str, article: Article, cfg: YouTubeConfig, token_path: Path,
                    summary: str = "") -> None:
    """Rewrite title, description and tags of an already uploaded video."""
    creds = load_credentials(token_path)
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    snippet = build_metadata(article, cfg, summary)["snippet"]
    yt.videos().update(part="snippet", body={"id": video_id, "snippet": snippet}).execute()
    log.info("已更新 YouTube 影片資訊：https://youtu.be/%s", video_id)


def set_thumbnail(video_id: str, image: Path, token_path: Path) -> bool:
    """Upload a custom thumbnail. Returns False (with a log hint) if YouTube refuses."""
    creds = load_credentials(token_path)
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    try:
        yt.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(str(image), mimetype="image/jpeg")).execute()
    except HttpError as e:
        if e.resp.status == 403:
            log.warning("YouTube 拒絕自訂縮圖：頻道需先完成電話驗證（https://www.youtube.com/verify）。縮圖檔在 %s", image)
            return False
        raise
    log.info("已上傳縮圖")
    return True
