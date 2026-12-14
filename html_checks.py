"""HTML content checks: <title>, meta description, meta viewport, and link extraction."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urldefrag, urljoin, urlparse

from bs4 import BeautifulSoup

HTML_CONTENT_TYPES = ("text/html", "application/xhtml+xml")


@dataclass
class TagCheck:
    present: bool
    value: str | None = None


@dataclass
class HTMLInfo:
    title: TagCheck
    meta_description: TagCheck
    meta_viewport: TagCheck


def is_html(content_type: str | None) -> bool:
    return bool(content_type) and content_type.split(";")[0].strip().lower() in HTML_CONTENT_TYPES


def _clean(text: str | None) -> str | None:
    """Collapse whitespace; treat empty strings as missing."""
    if text is None:
        return None
    text = " ".join(text.split())
    return text or None


def _meta_content(soup: BeautifulSoup, name: str) -> TagCheck:
    # name="..." is case-insensitive in HTML ("Description" is common).
    tag = soup.find("meta", attrs={"name": lambda v: v is not None and v.strip().lower() == name})
    value = _clean(tag.get("content")) if tag else None
    return TagCheck(present=value is not None, value=value)


def analyze_html(body: bytes) -> HTMLInfo:
    """Parse page bytes (BeautifulSoup detects the encoding) and check key tags."""
    soup = BeautifulSoup(body, "html.parser")
    title = _clean(soup.title.get_text()) if soup.title else None
    return HTMLInfo(
        title=TagCheck(present=title is not None, value=title),
        meta_description=_meta_content(soup, "description"),
        meta_viewport=_meta_content(soup, "viewport"),
    )


def extract_links(body: bytes, base_url: str, limit: int = 10) -> list[str]:
    """Return up to `limit` unique absolute http(s) links from <a href> tags.

    Skips in-page anchors, mailto:, tel:, javascript: and the page itself.
    """
    soup = BeautifulSoup(body, "html.parser")
    base = soup.find("base", href=True)
    base_url = urljoin(base_url, base["href"]) if base else base_url
    page = urldefrag(base_url).url

    links: list[str] = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith("#"):
            continue
        absolute = urldefrag(urljoin(base_url, href)).url
        if urlparse(absolute).scheme not in ("http", "https") or absolute in seen or absolute == page:
            continue
        seen.add(absolute)
        links.append(absolute)
        if len(links) >= limit:
            break
    return links
