"""Read the full article behind a story whose feed sent only a headline.

Pages are found and read with Firecrawl (see :mod:`neuralnoise.extract`), so this sends
the headline and link of those stories to it. A page is used only when its own main
heading matches the story: error pages, consent pages and the wrong article are common.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from functools import partial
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
MatchFn = Callable[[str, str], bool]

_HEADING_RE = re.compile(r"^#[ \t]+(.+)$", re.MULTILINE)
# A "# comment" in a code block is not a heading.
_CODE_RE = re.compile(r"^(```|~~~).*?^\1", re.MULTILINE | re.DOTALL)
# A number such as 1.2 or 4,500 is one word.
_WORD_RE = re.compile(r"\d+(?:[.,]\d+)+|[^\W_]+")


def read_articles(
    items: list[BriefingItem],
    config: BriefingConfig,
    *,
    # An older story can have nearly the same headline.
    search: SearchFn = partial(search_web, past_week=True),
    load: LoadFn = load_web_page,
    report: Callable[[str], None] = lambda _: None,
) -> list[BriefingItem]:
    """``items``, with the full article in place of a bare headline where one was found."""
    news = {source.id for source in config.sources if source.type in ARTICLE_SOURCES}
    news -= {source.id for source in config.sources if source.type not in ARTICLE_SOURCES}
    thin = [index for index, item in enumerate(items) if _is_headline(item, news)]
    if not thin:
        return items

    async def read_all() -> list[BriefingItem | BaseException]:
        slots = asyncio.Semaphore(READS_AT_ONCE)

        async def read(item: BriefingItem) -> BriefingItem:
            async with slots, asyncio.timeout(READ_SECONDS):
                return await _with_article(item, search, load)

        return await asyncio.gather(*(read(items[i]) for i in thin), return_exceptions=True)

    expanded = list(items)
    problems = []
    for index, result in zip(thin, asyncio.run(read_all()), strict=True):
        if isinstance(result, BriefingItem):
            expanded[index] = result
        else:  # a story without its article is still a story
            problems.append(str(result) or "it took too long")
    read = sum(expanded[i].content != items[i].content for i in thin)
    report(f"Read the articles behind {read} of {len(thin)} headlines")
    if problems:
        report(f"{len(problems)} could not be looked up: {problems[0][:300]}")
    return expanded


def _is_headline(item: BriefingItem, news: set[str]) -> bool:
    return (
        item.source_id in news
        and len(item.content) < ENOUGH_CHARS
        and (item.url or "").startswith(("https://", "http://"))
    )


async def _with_article(item: BriefingItem, search: SearchFn, load: LoadFn) -> BriefingItem:
    if not item.publisher_url:
        text = _article_text(await load(item.url or ""), item.title, _alike)
        return item.model_copy(update={"content": text}) if text else item
    # Google News links lead to Google, not the article, and end the title with the
    # publisher's name.
    headline = item.title.rsplit(" - ", 1)[0]
    url = await _find_article(headline, item.publisher_url, search)
    if not url:
        return item
    text = _article_text(await load(url), headline, _same_story)
    return item.model_copy(update={"content": text, "url": url}) if text else item


async def _find_article(headline: str, publisher_url: str, search: SearchFn) -> str | None:
    site = _host(publisher_url)
    if not site:
        return None
    # Search results can cut a title short, so this only picks the page to look at.
    results = [
        result
        for result in await search(f"{headline} site:{site}")
        if (_host(result.url) == site or _host(result.url).endswith(f".{site}"))
        and _alike(headline, result.title)
    ]
    best = max(results, key=lambda result: _closeness(headline, result.title), default=None)
    return best.url if best else None


def _article_text(page: str, headline: str, matches: MatchFn) -> str:
    """The article under the main heading that matches ``headline``, or "" if none does.

    It ends at the next main heading, where some pages go on with another article."""
    without_code = _CODE_RE.sub(lambda code: " " * len(code[0]), page)
    headings = list(_HEADING_RE.finditer(without_code))
    for index, heading in enumerate(headings):
        if matches(headline, heading[1]):
            end = headings[index + 1].start() if index + 1 < len(headings) else len(page)
            text = clean_untrusted_text(strip_media(page[heading.start() : end]))
            return text if len(text) >= MIN_ARTICLE_CHARS else ""
    return ""


def _closeness(headline: str, title: str) -> tuple[bool, float]:
    return _same_story(headline, title), _match(headline, title)


def _alike(headline: str, heading: str) -> bool:
    return _match(headline, heading) >= MIN_HEADLINE_MATCH


def _same_story(headline: str, heading: str) -> bool:
    """Whether a page found by searching is this story. "Rates rise" and "Rates fall", or
    "up 1.2%" and "up 2.1%", are not, so the words have to be the same, in order."""
    return _words(headline) == _words(heading)


def _match(headline: str, other: str) -> float:
    """How much of ``headline``'s words ``other`` has, from 0 to 1."""
    words = set(_words(headline))
    return len(words & set(_words(other))) / len(words) if words else 0.0


def _words(text: str) -> list[str]:
    return _WORD_RE.findall(text.lower())


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.")
