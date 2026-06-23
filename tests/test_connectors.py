"""Tests for Tranche 6: Reddit + Hacker News connectors, the no-reply sender
filter, and the anti-padding synthesis directive.

Connector parsers are tested against committed payload fixtures that mirror the
real Reddit listing / HN Algolia API shapes, so parsing is verified without
network access.
"""

from __future__ import annotations

from email.message import EmailMessage

from neuralnoise.briefing.ingest import (
    email_message_to_item,
    gmail_message_to_item,
    hn_search_to_items,
    is_no_reply_sender,
    reddit_listing_to_items,
)
from neuralnoise.briefing.models import BriefingSource
from neuralnoise.briefing.query import ContextHit, _render_synthesis_prompt


REDDIT_PAYLOAD = {
    "kind": "Listing",
    "data": {
        "children": [
            {
                "kind": "t3",
                "data": {
                    "id": "abc1",
                    "title": "A new local-first AI tool",
                    "permalink": "/r/programming/comments/abc1/x/",
                    "url": "https://example.com/x",
                    "selftext": "Some details about the tool.",
                    "subreddit": "programming",
                    "score": 120,
                    "num_comments": 45,
                    "created_utc": 1781000000,
                    "stickied": False,
                },
            },
            {
                "kind": "t3",
                "data": {
                    "id": "sticky",
                    "title": "Subreddit rules",
                    "permalink": "/r/programming/sticky/",
                    "stickied": True,
                },
            },
        ]
    },
}

HN_PAYLOAD = {
    "hits": [
        {
            "objectID": "111",
            "title": "A great engineering post",
            "url": "https://example.com/post",
            "points": 250,
            "num_comments": 80,
            "created_at_i": 1781000000,
            "story_text": None,
        },
        {
            "objectID": "222",
            "title": "Ask HN: how do you self-host?",
            "url": None,
            "points": 40,
            "num_comments": 12,
            "created_at_i": 1781000100,
            "story_text": "body text here",
        },
    ]
}


def _source(**kw) -> BriefingSource:
    base = dict(id="s", type="reddit", label="S")
    base.update(kw)
    return BriefingSource(**base)


# --- Reddit ---------------------------------------------------------------

def test_reddit_parse_skips_stickied_and_builds_items():
    items = reddit_listing_to_items(_source(type="reddit"), REDDIT_PAYLOAD)
    assert len(items) == 1  # stickied post dropped
    item = items[0]
    assert item.title == "A new local-first AI tool"
    assert item.url == "https://www.reddit.com/r/programming/comments/abc1/x/"
    assert "120 points" in item.content
    assert "Some details about the tool." in item.content
    assert item.published_at is not None
    assert item.category == "news"


# --- Hacker News ----------------------------------------------------------

def test_hn_parse_builds_items_and_falls_back_to_discussion_url():
    items = hn_search_to_items(_source(type="hackernews", label="HN"), HN_PAYLOAD)
    assert len(items) == 2
    assert items[0].url == "https://example.com/post"
    # No external url -> link to the HN discussion thread.
    assert items[1].url == "https://news.ycombinator.com/item?id=222"
    assert "250 points" in items[0].content
    assert "body text here" in items[1].content


# --- no-reply filter ------------------------------------------------------

def test_is_no_reply_sender_table():
    assert is_no_reply_sender("noreply@example.com") is True
    assert is_no_reply_sender("no-reply@example.com") is True
    assert is_no_reply_sender("do.not.reply@example.com") is True
    assert is_no_reply_sender("mailer-daemon@example.com") is True
    assert is_no_reply_sender("tyler@example.com") is False
    assert is_no_reply_sender("") is False


def _email(sender: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = sender
    msg["Subject"] = "Receipt"
    msg["Date"] = "Tue, 22 Jun 2026 10:00:00 +0000"
    msg.set_content("Your receipt is attached.")
    return msg


def test_email_skip_no_reply_when_enabled():
    source = _source(type="imap", skip_no_reply=True)
    assert email_message_to_item(source, _email("No Reply <noreply@example.com>")) is None


def test_email_keeps_no_reply_when_disabled():
    source = _source(type="imap", skip_no_reply=False)
    item = email_message_to_item(source, _email("No Reply <noreply@example.com>"))
    assert item is not None


def test_email_keeps_real_sender_even_when_skip_enabled():
    source = _source(type="imap", skip_no_reply=True)
    item = email_message_to_item(source, _email("Tyler <tyler@example.com>"))
    assert item is not None


# --- Gmail metadata-only parsing + no-reply -------------------------------

def _gmail_message(sender: str) -> dict:
    return {
        "id": "m1",
        "snippet": "Your weekly digest is ready to read.",
        "labelIds": ["INBOX", "IMPORTANT"],
        "internalDate": "1781000000000",
        "payload": {
            "headers": [
                {"name": "From", "value": sender},
                {"name": "Subject", "value": "Weekly digest"},
                {"name": "Date", "value": "Tue, 22 Jun 2026 10:00:00 +0000"},
            ]
        },
    }


def test_gmail_builds_item_from_metadata_only():
    # No message body anywhere in the payload — item must come from headers +
    # snippet, confirming the metadata-only fetch is sufficient.
    item = gmail_message_to_item(_source(type="gmail"), _gmail_message("Tyler <tyler@example.com>"))
    assert item is not None
    assert item.title == "Weekly digest"
    assert "weekly digest is ready" in item.content.lower()
    assert item.published_at is not None


def test_gmail_skips_no_reply_when_enabled():
    src = _source(type="gmail", skip_no_reply=True)
    assert gmail_message_to_item(src, _gmail_message("noreply@example.com")) is None


def test_gmail_keeps_no_reply_when_disabled():
    src = _source(type="gmail", skip_no_reply=False)
    assert gmail_message_to_item(src, _gmail_message("noreply@example.com")) is not None


# --- anti-padding synthesis directive -------------------------------------

def test_synthesis_prompt_contains_anti_padding_directive():
    prompt = _render_synthesis_prompt("What shipped?", [])
    assert "Do not repeat sentences" in prompt


def test_reddit_and_hackernews_are_valid_source_types():
    # Pydantic must accept the new Literal members.
    assert _source(type="reddit").type == "reddit"
    assert _source(type="hackernews").type == "hackernews"
