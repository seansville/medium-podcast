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


POST_ID_RE = re.compile(r"(?:^|[-/])([0-9a-f]{10,12})/?$")


_QUOTES = " \t\r\n'\"‘’“”「」<>"


def clean_link(url: str) -> str:
    """Strip stray quotes (macOS smart quotes included) and whitespace around a pasted URL."""
    return (url or "").strip(_QUOTES)


def post_id(url: str) -> str | None:
    """Medium's post id: the trailing hex in /p/<id> or <slug>-<id>."""
    from urllib.parse import unquote, urlsplit

    path = unquote(urlsplit(clean_link(url)).path).rstrip("/")
    m = POST_ID_RE.search(path)
    return m.group(1) if m else None


def fetch_article_page(url: str, title: str | None = None) -> Article:
    """Build an Article for a post that is no longer in the RSS feed.

    The body is left empty so NotebookLM reads the URL itself. The title comes
    from the page's og:title when Medium serves it, else from the caller.
    """
    import urllib.request

    url = clean_link(url).split("?")[0].split("#")[0]
    body_html = ""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            soup = BeautifulSoup(r.read(), "html.parser")
        if not title:
            meta = soup.find("meta", property="og:title")
            title = (meta.get("content") if meta else None) or (soup.title.string if soup.title else None)
            if title:
                title = re.sub(r"\s*[|｜]\s*(by .+?\s*[|｜]\s*)?Medium\s*$", "", title).strip()
        body_html = article_body_html(soup)
    except Exception:
        pass
    if not title:
        raise RuntimeError("這篇不在 RSS 裡，也讀不到網頁標題，請加上 --title \"文章標題\" 再試一次")
    pid = post_id(url)
    return Article(guid=f"https://medium.com/p/{pid}" if pid else url, title=title, link=url,
                   published=None, html=body_html)


_CHROME_RE = re.compile(r"^(Follow|Listen|Share|Sign up|Sign in|Member-only story|\d+\s*min read|·)$", re.I)


def article_body_html(soup: BeautifulSoup) -> str:
    """The post body from a Medium page, without byline, claps or responses."""
    art = soup.find("article")
    if not art:
        return ""
    for el in art.find_all(["header", "footer", "button", "nav", "svg", "img"]):
        el.decompose()
    for el in art.find_all(["p", "span", "div"]):
        if el.find(["p", "h1", "h2", "h3", "li", "pre"]):
            continue
        if _CHROME_RE.match(el.get_text(" ", strip=True) or "·"):
            el.decompose()
    h1 = art.find("h1")
    if h1:
        h1.decompose()  # title is added separately
    return str(art)


def matches_tags(article: Article, include_tags: list[str]) -> bool:
    if not include_tags:
        return True
    wanted = {t.lower() for t in include_tags}
    return any(t.lower() in wanted for t in article.tags)
