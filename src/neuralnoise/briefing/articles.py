"""Read the full article behind a story whose feed sent only a headline.

Pages are found and read with Firecrawl (see :mod:`neuralnoise.extract`), so this sends
the headline and link of those stories to it. A page is used only when its own main
heading matches the story: error pages, consent pages and the wrong article are common.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

from neuralnoise.briefing.models import BriefingConfig, BriefingItem
from neuralnoise.briefing.safety import clean_untrusted_text
from neuralnoise.extract import WebResult, load_web_page, search_web
from neuralnoise.media import strip_media

ARTICLE_SOURCES = {"rss", "google_news", "hackernews"}
# A feed entry with at least this much text is used as it is.
ENOUGH_CHARS = 600
MIN_ARTICLE_CHARS = 600
MIN_HEADLINE_MATCH = 0.6
READ_SECONDS = 40
READS_AT_ONCE = 4

SearchFn = Callable[[str], Awaitable[list[WebResult]]]
LoadFn = Callable[[str], Awaitable[str]]

_HEADING_RE = re.compile(r"^#[ \t]+(.+)$", re.MULTILINE)
_WORD_RE = re.compile(r"[^\W_]{3,}")


def read_articles(
    items: list[BriefingItem],
    config: BriefingConfig,
    *,
    search: SearchFn = search_web,
    load: LoadFn = load_web_page,
) -> list[BriefingItem]:
    """``items``, with the full article in place of a bare headline where one was found."""
    kinds = {source.id: source.type for source in config.sources}

    async def read_all() -> list[BriefingItem]:
        slots = asyncio.Semaphore(READS_AT_ONCE)

        async def read(item: BriefingItem) -> BriefingItem:
            if kinds.get(item.source_id) not in ARTICLE_SOURCES or not needs_article(item):
                return item
            async with slots:
                try:
                    async with asyncio.timeout(READ_SECONDS):
                        return await _with_article(item, search, load)
                except Exception:  # a story without its article is still a story
                    return item

        return await asyncio.gather(*(read(item) for item in items))

    return asyncio.run(read_all())


def needs_article(item: BriefingItem) -> bool:
    return bool(item.url) and len(item.content) < ENOUGH_CHARS


async def _with_article(item: BriefingItem, search: SearchFn, load: LoadFn) -> BriefingItem:
    headline, url = item.title, item.url
    if item.publisher_url:
        # Google News links lead to Google, not the article, and end the title with the
        # publisher's name.
        headline = headline.rsplit(" - ", 1)[0]
        url = await _find_article(headline, item.publisher_url, search)
    if not url:
        return item
    text = _article_text(await load(url), headline)
    return item.model_copy(update={"content": text, "url": url}) if text else item


async def _find_article(headline: str, publisher_url: str, search: SearchFn) -> str | None:
    site = _host(publisher_url)
    if not site:
        return None
    results = [
        result
        for result in await search(f"{headline} site:{site}")
        if _host(result.url) == site or _host(result.url).endswith(f".{site}")
    ]
    best = max(results, key=lambda result: _match(headline, result.title), default=None)
    if best is None or _match(headline, best.title) < MIN_HEADLINE_MATCH:
        return None
    return best.url


def _article_text(page: str, headline: str) -> str:
    """The article under the main heading that matches ``headline``, or "" if none does.

    It ends at the next main heading, where some pages go on with another article."""
    headings = list(_HEADING_RE.finditer(page))
    ends = [heading.start() for heading in headings[1:]] + [len(page)]
    for heading, end in zip(headings, ends, strict=True):
        if _match(headline, heading[1]) >= MIN_HEADLINE_MATCH:
            text = clean_untrusted_text(strip_media(page[heading.start() : end]))
            return text if len(text) >= MIN_ARTICLE_CHARS else ""
    return ""


def _match(headline: str, other: str) -> float:
    """How much of ``headline``'s words ``other`` has, from 0 to 1."""
    words = set(_WORD_RE.findall(headline.lower()))
    return len(words & set(_WORD_RE.findall(other.lower()))) / len(words) if words else 0.0


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.")
