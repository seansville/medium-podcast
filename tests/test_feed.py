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


def test_post_id_matches_encoded_and_guid():
    from medium_podcast.feed import post_id
    enc = "https://medium.com/@seansville/%E7%94%A8-rag-%E6%89%93%E9%80%A0-f44421acca5c?source=user"
    assert post_id(enc) == "f44421acca5c"
    assert post_id("https://medium.com/p/f44421acca5c") == "f44421acca5c"
    assert post_id("https://seansville.medium.com/用-rag-f44421acca5c/") == "f44421acca5c"
    assert post_id("https://medium.com/@seansville") is None


def test_source_text_has_no_url_or_platform():
    from medium_podcast.notebook import article_source_text, full_instructions
    a = parse_feed(FIXTURE)[1]
    src = article_source_text(a)
    assert "medium.com" not in src and "Medium" not in src
    assert src.startswith("# 新文章")
    ins = full_instructions("講重點")
    assert ins.startswith("講重點") and "不要提到 Medium" in ins


def test_article_body_strips_page_chrome():
    from bs4 import BeautifulSoup
    from medium_podcast.feed import article_body_html, html_to_text
    page = """<html><article><h1>標題</h1><div><span>Sean</span><span>Follow</span>
    <span>5 min read</span></div><button>👏 1.2K</button><p>第一段重點內容。</p>
    <h2>小節</h2><p>第二段。</p><footer>42 responses</footer></article></html>"""
    text = html_to_text(article_body_html(BeautifulSoup(page, "html.parser")))
    assert "第一段重點內容。" in text and "## 小節" in text
    for junk in ("Follow", "min read", "1.2K", "responses", "標題"):
        assert junk not in text
