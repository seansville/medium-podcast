from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class MediumConfig:
    username: str
    include_tags: list[str] = field(default_factory=list)

    @property
    def feed_url(self) -> str:
        name = self.username.lstrip("@")
        return f"https://medium.com/feed/@{name}"


@dataclass
class NotebookConfig:
    mode: str = "video"
    language: str = "zh_Hant"
    instructions: str = ""
    video_format: str = "explainer"
    video_style: str = "auto"
    style_prompt: str = ""
    audio_format: str = "deep_dive"
    audio_length: str = "default"
    timeout_seconds: int = 3600


@dataclass
class VideoConfig:
    speed: float = 1.0
    cover_image: str = ""
    overlay_title: bool = True
    font_path: str = "/System/Library/Fonts/Hiragino Sans GB.ttc"
    background_color: str = "#1f2937"
    text_color: str = "#ffffff"


@dataclass
class YouTubeConfig:
    client_secret_file: str = "client_secret.json"
    privacy_status: str = "private"
    category_id: str = "28"
    default_language: str = "zh-Hant"
    extra_tags: list[str] = field(default_factory=list)
    description_template: str = "{summary}\n\n{link}"
    summary_prompt: str = (
        "請用繁體中文寫一段 YouTube 影片說明，直接摘要內容重點，150 到 300 字，"
        "不要提到文章、作者或 Medium，不要加引用編號。"
    )
    title_template: str = "{title}"
    playlist_id: str = ""


@dataclass
class MusicConfig:
    enabled: bool = True
    style: str = "lofi"
    folder: str = "music"
    volume: float = 0.18
    ducking: bool = True


@dataclass
class ThumbnailConfig:
    enabled: bool = True
    layout: str = "studio"
    host_folder: str = "host"
    host_gender: str = "auto"
    tag: str = "PODCAST"
    font_path: str = ""
    background_color: str = "#0B1220"
    accent_color: str = "#FACC15"
    use_video_frame: bool = True
    hook_prompt: str = ""
    ai_scene: bool = False
    image_model: str = "gemini-3.1-flash-image"
    accent_name: str = "warm amber"


@dataclass
class AppConfig:
    data_dir: str = "data"
    skip_existing_on_first_run: bool = True
    notify: bool = True


@dataclass
class Config:
    medium: MediumConfig
    notebooklm: NotebookConfig
    video: VideoConfig
    youtube: YouTubeConfig
    app: AppConfig
    base_dir: Path
    thumbnail: ThumbnailConfig = field(default_factory=ThumbnailConfig)
    music: MusicConfig = field(default_factory=MusicConfig)

    def path(self, value: str) -> Path:
        """Resolve a config path relative to the config file's folder."""
        p = Path(value).expanduser()
        return p if p.is_absolute() else (self.base_dir / p)

    @property
    def data_dir(self) -> Path:
        return self.path(self.app.data_dir)


def load_config(path: str | Path) -> Config:
    path = Path(path).expanduser().resolve()
    with path.open("rb") as f:
        raw = tomllib.load(f)
    medium = raw.get("medium", {})
    if not medium.get("username") or medium["username"] == "YOUR_MEDIUM_USERNAME":
        raise ValueError("請在 config.toml 的 [medium] username 填入你的 Medium 帳號")
    yt = YouTubeConfig(**raw.get("youtube", {}))
    if yt.privacy_status not in {"private", "unlisted", "public"}:
        raise ValueError("youtube.privacy_status 只能是 private、unlisted 或 public")
    vcfg = VideoConfig(**raw.get("video", {}))
    if not 0.5 <= vcfg.speed <= 2.0:
        raise ValueError("video.speed 要介於 0.5 到 2.0 之間")
    music_raw = raw.get("music", {})
    if music_raw.get("style", "lofi") not in {"ambient", "lofi", "tech"}:
        raise ValueError("music.style 只能是 ambient、lofi 或 tech")
    nb = NotebookConfig(**raw.get("notebooklm", {}))
    if nb.mode not in {"video", "audio"}:
        raise ValueError("notebooklm.mode 只能是 video 或 audio")
    return Config(
        medium=MediumConfig(**medium),
        notebooklm=nb,
        video=vcfg,
        youtube=yt,
        app=AppConfig(**raw.get("app", {})),
        thumbnail=ThumbnailConfig(**raw.get("thumbnail", {})),
        music=MusicConfig(**raw.get("music", {})),
        base_dir=path.parent,
    )
