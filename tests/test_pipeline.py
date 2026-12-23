from pathlib import Path

import pytest

from medium_podcast import pipeline as pl
from medium_podcast.config import load_config
from medium_podcast.feed import parse_feed
from medium_podcast.youtube import build_metadata

FIXTURE = (Path(__file__).parent / "fixtures" / "feed.xml").read_bytes()
EXAMPLE = Path(__file__).parent.parent / "config.example.toml"


@pytest.fixture
def cfg(tmp_path):
    text = EXAMPLE.read_text("utf-8").replace("YOUR_MEDIUM_USERNAME", "sean")
    text = text.replace('data_dir = "data"', f'data_dir = "{tmp_path / "data"}"')
    text = text.replace("notify = true", "notify = false")
    text = text.replace("[thumbnail]\n# 自動產生", "[thumbnail]\nenabled = false\n# 自動產生").replace("\nenabled = true\n", "\n")
    p = tmp_path / "config.toml"
    p.write_text(text, "utf-8")
    return load_config(p)


def test_config_requires_username(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text(EXAMPLE.read_text("utf-8"), "utf-8")
    with pytest.raises(ValueError):
        load_config(p)


def test_first_run_baseline_then_new(cfg):
    arts = parse_feed(FIXTURE)
    p = pl.Pipeline(cfg)
    assert p.pending_articles(arts[:1]) == []  # baseline records old post
    assert p.state.initialized
    assert p.pending_articles(arts) == [arts[1]]


def test_tag_filter_marks_skipped(cfg):
    cfg.medium.include_tags = ["product"]
    cfg.app.skip_existing_on_first_run = False
    arts = parse_feed(FIXTURE)
    p = pl.Pipeline(cfg)
    assert p.pending_articles(arts) == [arts[1]]
    assert p.state.get(arts[0].guid)["status"] == "skipped"


def test_process_resumes_and_retries(cfg, monkeypatch):
    arts = parse_feed(FIXTURE)
    a = arts[1]
    cfg.video.speed = 1.0  # fake media below is not a real mp4
    cfg.music.enabled = False
    calls = []

    async def fake_create(article):
        calls.append("create")
        return "nb1", "src1"

    async def fake_generate(nb_id, nb_cfg, out, task_id=None, on_task=None):
        calls.append(("gen", task_id))
        if task_id is None:
            on_task("task1")
            raise TimeoutError("still rendering")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"mp4")
        return out

    def fake_upload(video, article, yt_cfg, token, summary=""):
        calls.append(("upload", video.name, summary))
        return "vid123"

    async def fake_summary(nb_id, prompt):
        calls.append("summary")
        return "重點摘要"

    monkeypatch.setattr(pl.notebook, "create_notebook", fake_create)
    monkeypatch.setattr(pl.notebook, "generate_media", fake_generate)
    monkeypatch.setattr(pl.youtube, "upload", fake_upload)
    monkeypatch.setattr(pl.notebook, "write_summary", fake_summary)

    p = pl.Pipeline(cfg)
    assert p.process(a) == 0
    rec = p.state.get(a.guid)
    assert rec["status"] == "pending" and rec["task_id"] == "task1"
    assert p.process(a) == 1  # resumes waiting on task1, no new notebook
    assert calls == ["create", ("gen", None), ("gen", "task1"), "summary",
                     ("upload", "notebooklm.mp4", "重點摘要")]
    assert p.state.get(a.guid)["status"] == "done"
    assert p.state.get(a.guid)["youtube_id"] == "vid123"


def test_gives_up_after_max_attempts(cfg, monkeypatch):
    a = parse_feed(FIXTURE)[1]

    async def boom(article):
        raise RuntimeError("login expired")

    monkeypatch.setattr(pl.notebook, "create_notebook", boom)
    p = pl.Pipeline(cfg)
    for _ in range(pl.MAX_ATTEMPTS):
        p.process(a)
    assert p.state.get(a.guid)["status"] == "failed"
    cfg.app.skip_existing_on_first_run = False
    assert p.pending_articles([a]) == []


def test_youtube_metadata(cfg):
    a = parse_feed(FIXTURE)[1]
    body = build_metadata(a, cfg.youtube, summary="這是摘要")
    assert body["snippet"]["title"] == "新文章：用 RAG 打造產品知識庫｜Podcast"
    desc = body["snippet"]["description"]
    assert desc.startswith("這是摘要") and a.link in desc
    assert "Medium" not in desc
    assert body["status"]["privacyStatus"] == "private"
    assert body["snippet"]["tags"] == ["product", "ai", "podcast"]


def test_audio_mode_builds_video(cfg, tmp_path):
    from medium_podcast import video
    import subprocess
    cover = video.make_cover("測試標題 Test", cfg.video, tmp_path / "c.png", None)
    audio = tmp_path / "a.m4a"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=2",
                    "-c:a", "aac", str(audio)], check=True)
    out = video.audio_to_video(audio, cover, tmp_path / "e.mp4")
    assert out.stat().st_size > 0


def test_find_article_by_post_id():
    arts = parse_feed(FIXTURE)
    hit = pl.Pipeline.find_article("https://seansville.medium.com/%E6%96%B0-1a2b3c4d5e6f?x=1", arts)
    assert hit is arts[1]
    assert pl.Pipeline.find_article("https://medium.com/@sean/other-999999999999", arts) is None


def test_article_outside_feed_uses_title(monkeypatch):
    import urllib.request
    from medium_podcast.feed import fetch_article_page

    def offline(*a, **k):
        raise OSError("offline")

    monkeypatch.setattr(urllib.request, "urlopen", offline)
    a = fetch_article_page("https://medium.com/@s/x-f44421acca5c?source=y", title="標題")
    assert a.guid == "https://medium.com/p/f44421acca5c"
    assert a.link == "https://medium.com/@s/x-f44421acca5c" and a.text == ""


def test_clean_summary():
    from medium_podcast.notebook import clean_summary
    raw = "核心觀點是 **架構自癒** [1]。\n・重點一 [2, 3]\n\n\n\n・重點二[4-5]"
    assert clean_summary(raw) == "核心觀點是 架構自癒。\n・重點一\n\n・重點二"


def test_refresh_youtube_accepts_smart_quotes_and_other_domain(cfg, monkeypatch):
    arts = parse_feed(FIXTURE)
    a = arts[1]
    p = pl.Pipeline(cfg)
    p.state.update(a.guid, title=a.title, link=a.link, notebook_id="nb1", youtube_id="vid9",
                   summary="舊摘要", status="done")
    monkeypatch.setattr(pl, "fetch_feed", lambda url: arts)
    seen = {}

    def fake_update(vid, article, yt_cfg, token, summary=""):
        seen.update(vid=vid, title=article.title, summary=summary)

    monkeypatch.setattr(pl.youtube, "update_metadata", fake_update)
    p.refresh_youtube("‘https://medium.com/@sean/%E6%96%B0-1a2b3c4d5e6f‘", new_summary=False)
    assert seen == {"vid": "vid9", "title": a.title, "summary": "舊摘要"}


def test_thumbnail_uses_ai_scene_when_key_present(cfg, monkeypatch, tmp_path):
    a = parse_feed(FIXTURE)[1]
    cfg.thumbnail.enabled = True
    cfg.thumbnail.ai_scene = True
    cfg.thumbnail.layout = "simple"
    p = pl.Pipeline(cfg)
    rec = p.state.ensure(a.guid, title=a.title, link=a.link, notebook_id="nb1")

    async def fake_ask(nb, prompt):
        assert "SCENE" in prompt
        return "HOOK: 一句主張\nHIGHLIGHT: 主張\nSUB: 副標\nSCENE: A surprised engineer at a desk"

    made = {}

    def fake_scene(scene, out, key, model, accent):
        made.update(scene=scene, key=key, model=model)
        out.parent.mkdir(parents=True, exist_ok=True)
        from PIL import Image
        Image.new("RGB", (1376, 768), "gray").save(out)
        return out

    rendered = {}
    monkeypatch.setattr(pl.notebook, "ask", fake_ask)
    monkeypatch.setattr(pl.imagegen, "generate_scene", fake_scene)
    monkeypatch.setattr(pl.thumbnail, "ensure_font", lambda fp, d: Path("font.ttf"))
    monkeypatch.setattr(pl.thumbnail, "render",
                        lambda t, out, font, frame, **kw: rendered.update(t=t, **kw) or out)
    (cfg.base_dir / ".env").write_text("GEMINI_API_KEY='k123'\n")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    p.make_thumbnail(a, rec, tmp_path / "ep")
    assert made == {"scene": "A surprised engineer at a desk", "key": "k123", "model": cfg.thumbnail.image_model}
    assert rendered["scene_image"] == tmp_path / "ep" / "scene.png"
    assert rendered["t"].hook == "一句主張"


def test_change_speed_keeps_sync(tmp_path):
    import json
    import subprocess
    from medium_podcast import video
    src = tmp_path / "in.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=blue:s=320x180:d=3",
                    "-f", "lavfi", "-i", "sine=d=3", "-shortest", "-c:v", "libx264", "-c:a", "aac", str(src)],
                   check=True)
    out = video.change_speed(src, tmp_path / "out.mp4", 0.75)
    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration",
                                       "-of", "json", str(out)], capture_output=True, text=True).stdout)
    durs = {s["codec_type"]: float(s["duration"]) for s in probe["streams"]}
    assert abs(durs["video"] - 4.0) < 0.3 and abs(durs["audio"] - 4.0) < 0.3
    assert video.change_speed(src, tmp_path / "x.mp4", 1.0) == src


def test_postprocess_with_music_and_speed(tmp_path):
    import json
    import subprocess
    from medium_podcast import video
    src = tmp_path / "in.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=blue:s=320x180:d=4",
                    "-f", "lavfi", "-i", "sine=frequency=300:d=4", "-shortest", "-c:v", "libx264",
                    "-c:a", "aac", str(src)], check=True)
    from medium_podcast import music_synth
    pad = music_synth.write("lofi", tmp_path / "pad.m4a")
    assert pad.stat().st_size > 10_000
    out = video.postprocess(src, tmp_path / "out.mp4", 0.8, pad, 0.12, True)
    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration",
                                       "-of", "json", str(out)], capture_output=True, text=True).stdout)
    durs = {s["codec_type"]: float(s["duration"]) for s in probe["streams"]}
    assert abs(durs["video"] - 5.0) < 0.3 and abs(durs["audio"] - 5.0) < 0.3


def test_pick_music_rotates(tmp_path):
    from medium_podcast import video
    assert video.pick_music(tmp_path / "none", "x") is None
    (tmp_path / "a.mp3").write_bytes(b"")
    (tmp_path / "b.m4a").write_bytes(b"")
    (tmp_path / "notes.txt").write_text("")
    picks = {video.pick_music(tmp_path, s).name for s in ("g1", "g2", "g3", "g4")}
    assert picks <= {"a.mp3", "b.m4a"}


def test_voice_gender_from_pitch(tmp_path):
    import subprocess
    from medium_podcast import voice
    for hz, want in ((120, "male"), (220, "female")):
        f = tmp_path / f"{hz}.wav"
        # buzzy harmonic tone, like voiced speech
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        f"aevalsrc='0.3*sin(2*PI*{hz}*t)+0.2*sin(4*PI*{hz}*t)+0.1*sin(6*PI*{hz}*t)':d=3:s=16000",
                        str(f)], check=True)
        assert voice.guess_gender(f).gender == want


def test_studio_thumbnail_picks_host_by_gender_and_mood(cfg, monkeypatch, tmp_path):
    from PIL import Image
    a = parse_feed(FIXTURE)[1]
    cfg.thumbnail.host_gender = "male"
    cfg.thumbnail.ai_scene = False
    host = cfg.path(cfg.thumbnail.host_folder) / "male"
    host.mkdir(parents=True)
    for mood in ("smile", "surprised"):
        im = Image.new("RGBA", (400, 600), (0, 0, 0, 0))
        im.paste((200, 150, 120, 255), (100, 100, 300, 600))
        im.save(host / f"{mood}.png")
    p = pl.Pipeline(cfg)
    rec = p.state.ensure(a.guid, title=a.title, link=a.link, notebook_id="nb1")
    prompts = []

    async def fake_ask(nb, prompt):
        prompts.append(prompt)
        return "LINE1: 主題\nLINE2: 主張句\nCARD: 例子____\nCHIP: 答案\nMOOD: surprised"

    seen = {}
    monkeypatch.setattr(pl.notebook, "ask", fake_ask)
    monkeypatch.setattr(pl.thumbnail, "ensure_font", lambda fp, d: Path("font.ttf"))
    monkeypatch.setattr(pl.thumbnail_studio, "render",
                        lambda t, out, font, person, seed='', scene=None: seen.update(t=t, person=person) or out)
    p.make_thumbnail(a, rec, tmp_path / "ep")
    assert "smile、surprised" in prompts[0]
    assert seen["t"].mood == "surprised" and seen["person"] is not None


def test_studio_ai_scene_uses_reference_and_falls_back(cfg, monkeypatch, tmp_path):
    from PIL import Image
    a = parse_feed(FIXTURE)[1]
    cfg.thumbnail.host_gender = "male"
    host = cfg.path(cfg.thumbnail.host_folder) / "male"
    host.mkdir(parents=True)
    Image.new("RGB", (40, 50)).save(host / "Ref.JPG", "JPEG")
    p = pl.Pipeline(cfg)
    rec = p.state.ensure(a.guid, title=a.title, link=a.link, notebook_id="nb1")

    async def fake_ask(nb, prompt):
        assert "SCENE" in prompt
        return "LINE1: 主題\nLINE2: 主張句\nCARD: 例子\nCHIP: 答\nSCENE: The host juggles glowing task cards"

    calls, seen = {}, {}

    def fake_gen(scene, gender, out, key, model, reference=None, host_left=False, accent_name=""):
        calls.update(scene=scene, gender=gender, reference=reference.name)
        out.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (1376, 768)).save(out)
        return out

    monkeypatch.setattr(pl.notebook, "ask", fake_ask)
    monkeypatch.setattr(pl.imagegen, "generate_host_scene", fake_gen)
    monkeypatch.setattr(pl.thumbnail, "ensure_font", lambda fp, d: Path("font.ttf"))
    monkeypatch.setattr(pl.thumbnail_studio, "render",
                        lambda t, out, font, person, seed="", scene=None: seen.update(scene=scene) or out)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    # no key → free layout, no generation
    p.make_thumbnail(a, rec, tmp_path / "ep")
    assert seen["scene"] is None and not calls
    (cfg.base_dir / ".env").write_text("GEMINI_API_KEY=k\n")
    p.make_thumbnail(a, rec, tmp_path / "ep")
    assert calls == {"scene": "The host juggles glowing task cards", "gender": "male", "reference": "Ref.JPG"}
    assert seen["scene"] == tmp_path / "ep" / "scene.png"
