from pathlib import Path

from medium_podcast.feed import matches_tags, parse_feed

FIXTURE = (Path(__file__).parent / "fixtures" / "feed.xml").read_bytes()


def test_parse_orders_oldest_first_and_strips_query():
    arts = parse_feed(FIXTURE)
    assert [a.title for a in arts] == ["舊文章", "新文章：用 RAG 打造產品知識庫"]
    assert arts[1].link == "https://medium.com/@sean/rag-product-kb-1a2b3c4d5e6f"
    assert arts[1].guid == "https://medium.com/p/1a2b3c4d5e6f"
    assert arts[1].tags == ["product", "ai"]


def test_text_cleanup():
    text = parse_feed(FIXTURE)[1].text
    assert "## 為什麼需要知識庫" in text
    assert "- 收集文件" in text
    assert "pip install foo\nrun foo" in text
    assert "架構圖" in text
    assert "originally published" not in text


def test_tag_filter():
    arts = parse_feed(FIXTURE)
    assert matches_tags(arts[1], [])
    assert matches_tags(arts[1], ["Product"])
    assert not matches_tags(arts[0], ["product"])
