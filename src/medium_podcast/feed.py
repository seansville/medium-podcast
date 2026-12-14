"""Read a Medium RSS feed and turn entries into clean article text."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

import feedparser
from bs4 import BeautifulSoup

USER_AGENT = "medium-podcast/0.1 (+rss reader)"


@dataclass
class Article:
    guid: str
    title: str
    link: str
    published: datetime | None
    tags: list[str] = field(default_factory=list)
    html: str = ""

    @property
    def text(self) -> str:
        return html_to_text(self.html)


def html_to_text(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    # Medium appends tracking pixels and a "was originally published in" footer.
    for img in soup.find_all("img"):
        img.decompose()
    for p in soup.find_all("p"):
        if "was originally published in" in p.get_text():
            p.decompose()
    for br in soup.find_all("br"):
        br.replace_with("\n")
    blocks = []
    for el in soup.find_all(["h1", "h2", "h3", "h4", "p", "li", "pre", "blockquote", "figcaption"]):
        if el.find_parent(["li", "blockquote"]) and el.name == "p":
            continue
        txt = el.get_text("\n" if el.name == "pre" else " ", strip=True)
        if not txt:
            continue
        if el.name in {"h1", "h2", "h3", "h4"}:
            txt = f"## {txt}"
        elif el.name == "li":
            txt = f"- {txt}"
        blocks.append(txt)
    if not blocks:
        return soup.get_text("\n", strip=True)
    return re.sub(r"\n{3,}", "\n\n", "\n\n".join(blocks)).strip()


def _published(entry) -> datetime | None:
    t = entry.get("published_parsed") or entry.get("updated_parsed")
    if not t:
        return None
    return datetime(*t[:6], tzinfo=timezone.utc)


def parse_feed(data: bytes | str) -> list[Article]:
    parsed = feedparser.parse(data)
    if parsed.bozo and not parsed.entries:
        raise RuntimeError(f"RSS 解析失敗：{parsed.bozo_exception}")
    return parse_feed_obj(parsed)


def fetch_feed(url: str) -> list[Article]:
    parsed = feedparser.parse(url, agent=USER_AGENT)
    status = parsed.get("status")
    if status and status >= 400:
        raise RuntimeError(f"讀取 RSS 失敗（HTTP {status}）：{url}")
    if parsed.bozo and not parsed.entries:
        raise RuntimeError(f"讀取 RSS 失敗：{parsed.bozo_exception}")
    return parse_feed_obj(parsed)


def parse_feed_obj(parsed) -> list[Article]:
    articles = []
    for e in parsed.entries:
        html = e.content[0].get("value", "") if e.get("content") else e.get("summary", "")
        link = e.get("link", "").split("?")[0]
        articles.append(
            Article(
                guid=e.get("id") or link,
                title=e.get("title", "").strip(),
                link=link,
                published=_published(e),
                tags=[t.get("term", "") for t in e.get("tags", [])],
                html=html,
            )
        )
    articles.sort(key=lambda a: a.published or datetime.min.replace(tzinfo=timezone.utc))
    return articles


def matches_tags(article: Article, include_tags: list[str]) -> bool:
    if not include_tags:
        return True
    wanted = {t.lower() for t in include_tags}
    return any(t.lower() in wanted for t in article.tags)
