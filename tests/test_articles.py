"""Reading the full article behind a headline, and what a feed sends of it."""

import asyncio
import xml.etree.ElementTree as ET
from datetime import UTC, datetime

import pytest

from neuralnoise.briefing.articles import read_articles
from neuralnoise.briefing.ingest import _rss_entry_to_item
from neuralnoise.briefing.models import BriefingConfig, BriefingItem, BriefingSource
from neuralnoise.extract import WebResult

HEADLINE = "City council raises parking fees downtown"
STORY = "The council voted seven to two on Tuesday for the new fees. " * 20
PAGE = (
    f"Menu Subscribe\n\n# {HEADLINE}\n\n![A meter](https://x.example/m.png)\n\n{STORY}"
)
CONFIG = BriefingConfig(
    sources=[
        BriefingSource(id="feed", type="rss", label="Feed"),
        BriefingSource(id="news", type="google_news", label="News"),
        BriefingSource(id="hn", type="hackernews", label="HN"),
        *(
            BriefingSource(id=kind, type=kind, label="Private")
            for kind in ("imap", "gmail", "google_calendar", "google_tasks", "manual")
        ),
        BriefingSource(id="twice", type="rss", label="News"),
        BriefingSource(id="twice", type="gmail", label="Mail"),
    ]
)


def story(source: str = "feed", **changes: str) -> BriefingItem:
    item = BriefingItem(
        id="1",
        source_id=source,
        source_label="L",
        title=HEADLINE,
        url="https://paper.example/fees",
        content="Short.",
        fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    return item.model_copy(update=changes)


def google_story() -> BriefingItem:
    return story(
        "news",
        title=f"{HEADLINE} - The Paper",
        url="https://news.google.com/rss/articles/abc",
        publisher_url="https://www.paper.example",
    )


def read(
    item: BriefingItem,
    page: str | Exception = PAGE,
    results: list[WebResult] | None = None,
) -> tuple[BriefingItem, list[str]]:
    """The item after reading, and what was asked of the web."""
    asked: list[str] = []

    async def search(query: str) -> list[WebResult]:
        asked.append(query)
        return results or []

    async def load(url: str) -> str:
        asked.append(url)
        if isinstance(page, Exception):
            raise page
        return page

    [result] = read_articles([item], CONFIG, search=search, load=load)
    return result, asked


def test_a_headline_gets_its_article_without_the_menu_or_images() -> None:
    item, _ = read(story())
    assert item.content.startswith(f"# {HEADLINE}")
    assert "seven to two" in item.content
    assert "Subscribe" not in item.content and "m.png" not in item.content


def test_the_next_article_on_the_page_is_left_out() -> None:
    item, _ = read(story(), f"{PAGE}\n\n# Dog wins race\n\nThe dog ran fast.")
    assert "seven to two" in item.content and "Dog" not in item.content


@pytest.mark.parametrize(
    "page",
    [
        "# 404 Error\n\n" + "This page does not exist. " * 50,
        f"# Newsroom\n\n## {HEADLINE}\n\n" + "Other stories of the week. " * 50,
        f"# {HEADLINE}\n\nSubscribe to read on.",
        ValueError("Could not read it"),
    ],
    ids=["error page", "list of stories", "paywall", "no answer"],
)
def test_a_story_stays_as_it_was_without_its_article(page: str | Exception) -> None:
    item, _ = read(story(), page)
    assert item == story()


@pytest.mark.parametrize(
    "source",
    ["imap", "gmail", "google_calendar", "google_tasks", "manual", "twice", "unknown"],
)
def test_nothing_private_is_looked_up(source: str) -> None:
    item, asked = read(story(source))
    assert item == story(source) and asked == []


@pytest.mark.parametrize(
    "changes", [{"content": "Long. " * 100}, {"url": "mailto:a@b.example"}]
)
def test_a_story_with_text_or_without_a_page_is_not_looked_up(
    changes: dict[str, str],
) -> None:
    assert read(story(**changes)) == (story(**changes), [])


def test_hacker_news_stories_are_looked_up() -> None:
    assert "seven to two" in read(story("hn"))[0].content


def test_a_comment_in_a_code_block_does_not_end_the_article() -> None:
    item, _ = read(
        story(), f"{PAGE}\n\n```bash\n# install it\n```\n\nThe last paragraph."
    )
    assert "install it" in item.content and "The last paragraph." in item.content


def test_a_google_news_story_is_found_on_its_publishers_site() -> None:
    results = [
        WebResult("https://other.example/fees", HEADLINE, ""),
        WebResult("https://paper.example/old", "Parking fees explained", ""),
        WebResult(
            "https://paper.example/fees",
            "City council raises downtown parking fees",
            "",
        ),
    ]
    item, asked = read(google_story(), results=results)
    assert asked == [f"{HEADLINE} site:paper.example", "https://paper.example/fees"]
    assert item.url == "https://paper.example/fees"
    assert "seven to two" in item.content


@pytest.mark.parametrize(
    ("new", "old"),
    [
        ("Fed cuts rates by 25 basis points", "Fed cuts rates by 50 basis points"),
        ("iPhone 17 review", "iPhone 16 review"),
        ("Python 3.14 released", "Python 3.13 released"),
        ("Apple reports Q4 earnings", "Apple reports Q1 earnings"),
        ("Nvidia stock falls after earnings", "Nvidia stock rises after earnings"),
        ("Judge blocks Trump tariff plan", "Judge upholds Trump tariff plan"),
        ("US jobs report beats forecasts", "UK jobs report beats forecasts"),
        ("Mortgage rates today", "Mortgage rates today, June 3"),
        ("Stocks fall 1.2%", "Stocks fall 2.1%"),
        ("Inflation rises 3.3% in May", "Inflation rises 3% in May"),
        ("Lakers beat Celtics", "Celtics beat Lakers"),
        ("Court to hear case", "Court not to hear case"),
    ],
)
def test_a_similar_older_story_is_not_used(new: str, old: str) -> None:
    item = google_story().model_copy(update={"title": f"{new} - The Paper"})
    results = [WebResult("https://paper.example/old", old, "")]
    assert read(item, f"# {old}\n\n{STORY}", results)[0] == item


def test_the_exact_headline_is_picked_over_one_with_the_same_words() -> None:
    results = [
        WebResult(
            "https://paper.example/other",
            "Downtown council raises city parking fees",
            "",
        ),
        WebResult("https://paper.example/fees", HEADLINE, ""),
    ]
    assert read(google_story(), results=results)[0].url == "https://paper.example/fees"


def test_a_page_without_a_heading_is_not_a_problem_to_report() -> None:
    said: list[str] = []

    async def load(_: str) -> str:
        return STORY

    assert read_articles([story()], CONFIG, load=load, report=said.append) == [story()]
    assert said == ["Read the articles behind 0 of 1 headlines"]


def test_a_google_news_story_without_a_match_is_not_replaced() -> None:
    results = [WebResult("https://paper.example/old", "Parking fees explained", "")]
    item, asked = read(google_story(), results=results)
    assert item == google_story() and len(asked) == 1


def test_the_reader_says_what_it_read_and_why_not() -> None:
    said: list[str] = []

    async def load(url: str) -> str:
        if url.endswith("limit"):
            raise ValueError("Get a free API key")
        return PAGE

    stories = [story(), story(url="https://paper.example/limit"), story("imap")]
    read_articles(stories, CONFIG, load=load, report=said.append)
    assert said == [
        "Read the articles behind 1 of 2 headlines",
        "1 could not be looked up: Get a free API key",
    ]


def test_a_page_that_hangs_does_not_hold_up_the_briefing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("neuralnoise.briefing.articles.READ_SECONDS", 0.01)

    async def hang(_: str) -> str:
        await asyncio.sleep(5)
        return PAGE

    assert read_articles([story()], CONFIG, load=hang) == [story()]


def entry(xml: str) -> BriefingItem:
    source = BriefingSource(id="feed", type="rss", label="Feed")
    return _rss_entry_to_item(source, ET.fromstring(xml))


def test_a_feed_with_the_whole_article_is_used_in_full() -> None:
    item = entry(
        '<item xmlns:content="http://purl.org/rss/1.0/modules/content/"><title>T</title>'
        "<description>Summary.</description>"
        "<content:encoded>&lt;p&gt;The whole article, at length.&lt;/p&gt;</content:encoded></item>"
    )
    assert item.content == "The whole article, at length."


def test_atom_content_can_be_elements() -> None:
    item = entry(
        '<entry xmlns="http://www.w3.org/2005/Atom"><title>v2</title>'
        '<content type="xhtml"><div>Faster <b>search</b>.</div></content></entry>'
    )
    assert item.content.startswith("Faster search")


def test_only_google_news_entries_keep_the_publishers_site() -> None:
    xml = '<item><title>T</title><link>{}</link><source url="https://p.example">P</source></item>'
    assert (
        entry(xml.format("https://news.google.com/a")).publisher_url
        == "https://p.example"
    )
    assert entry(xml.format("https://p.example/a")).publisher_url is None
