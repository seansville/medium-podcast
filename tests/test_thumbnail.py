import os
from pathlib import Path

import pytest
from PIL import ImageFont

from medium_podcast import thumbnail as th


def test_parse_hook_strips_citations_and_checks_highlight():
    t = th.parse_hook("**HOOK:** 再半年，人類出局？[1]\nHIGHLIGHT: 機器人\nSUB：看懂新規則 [2, 3]", "標題")
    assert t.hook == "再半年，人類出局？"
    assert t.highlight == ""  # not inside hook
    assert t.sub == "看懂新規則"


def test_parse_hook_fallback_to_title():
    assert th.parse_hook("", "文章標題").hook == "文章標題"


def test_wrap_prefers_comma_and_keeps_latin_words():
    font = ImageFont.load_default(40)
    assert th._wrap("abc，defg", font, 10_000) == ["abc，defg"]
    assert th._wrap("abc，defg", font, max(font.getlength("abc，"), font.getlength("defg"))) == ["abc，", "defg"]
    lines = th._wrap("hello world again", font, font.getlength("hello world"))
    assert lines[0] == "hello world"


@pytest.mark.skipif(not os.environ.get("THUMB_FONT"), reason="set THUMB_FONT to a CJK font to render")
def test_render(tmp_path):
    t = th.ThumbnailText("再半年，人類就要被 AI 代理人踢出局？", "AI 代理人", "看懂新規則")
    out = th.render(t, tmp_path / "t.jpg", Path(os.environ["THUMB_FONT"]))
    assert out.stat().st_size > 10_000
