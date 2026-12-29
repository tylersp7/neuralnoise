from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from email import policy
from email.header import decode_header, make_header
from email.message import Message
from email.parser import BytesParser
from email.utils import parseaddr
from email.utils import parsedate_to_datetime
import difflib
import hashlib
import imaplib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import NamedTemporaryFile
from time import perf_counter
from typing import Any, Literal
import xml.etree.ElementTree as ET
from urllib.parse import parse_qs, quote_plus, urlparse

from openai import OpenAI
import requests

from neuralnoise.briefing.models import (
    BriefingConfig,
    BriefingItem,
    BriefingSource,
    TranscriptionProvider,
)
from neuralnoise.briefing.preferences import PreferenceProfile, apply_preferences
from neuralnoise.briefing.safety import clean_untrusted_text

GMAIL_SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
GOOGLE_CALENDAR_SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]
GOOGLE_TASKS_SCOPES = ["https://www.googleapis.com/auth/tasks.readonly"]


@dataclass
class SourceIngestReport:
    source_id: str
    label: str
    source_type: str
    item_count: int
    duration_seconds: float
    cached: bool = False
    error: str | None = None
    details: list[str] = field(default_factory=list)


@dataclass
class IngestReport:
    generated_at: str
    total_duration_seconds: float
    source_reports: list[SourceIngestReport]

    def as_json(self) -> dict[str, object]:
        return {
            "generated_at": self.generated_at,
            "total_duration_seconds": round(self.total_duration_seconds, 3),
            "source_reports": [asdict(report) for report in self.source_reports],
        }


def write_ingest_report(report: IngestReport, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report.as_json(), indent=2), encoding="utf-8")
    return path


@dataclass
class MediaTranscriptJob:
    source_id: str
    fingerprint: str
    provider: str
    media_path: str
    audio_path: str
    transcript_path: str
    status: str
    attempts: int
    started_at: str
    updated_at: str
    error: str | None = None

    def as_json(self) -> dict[str, object]:
        return asdict(self)


def ingest_sources(
    config: BriefingConfig,
    profile: "PreferenceProfile | None" = None,
) -> list[BriefingItem]:
    items, _report = ingest_sources_with_report(config, profile=profile)
    return items


def ingest_sources_with_report(
    config: BriefingConfig,
    continue_on_error: bool = False,
    profile: "PreferenceProfile | None" = None,
) -> tuple[list[BriefingItem], IngestReport]:
    start = perf_counter()
    items: list[BriefingItem] = []
    source_reports: list[SourceIngestReport] = []

    for source in config.sources:
        if not source.enabled:
            continue
        source_items, report = _ingest_source_with_report(source, config=config)
        source_reports.append(report)
        if report.error:
            if continue_on_error:
                continue
            raise RuntimeError(f"{source.id}: {report.error}")
        items.extend(source_items)

    scored = dedupe_items(score_items(items, config, profile))
    report = IngestReport(
        generated_at=datetime.now(timezone.utc).isoformat(),
        total_duration_seconds=perf_counter() - start,
        source_reports=source_reports,
    )
    return scored, report


def ingest_source(
    source: BriefingSource,
    config: BriefingConfig | None = None,
) -> list[BriefingItem]:
    if config is None:
        config = BriefingConfig(sources=[source])
    items, _report = _ingest_source_with_report(source, config=config)
    return items


def _ingest_source_with_report(
    source: BriefingSource,
    config: BriefingConfig,
) -> tuple[list[BriefingItem], SourceIngestReport]:
    start = perf_counter()
    details: list[str] = []
    cached = False

    try:
        items, details, cached = _ingest_source_internal(source, config)
        report = SourceIngestReport(
            source_id=source.id,
            label=source.label,
            source_type=source.type,
            item_count=len(items),
            duration_seconds=perf_counter() - start,
            cached=cached,
            details=details,
        )
        return items, report
    except Exception as exc:
        report = SourceIngestReport(
            source_id=source.id,
            label=source.label,
            source_type=source.type,
            item_count=0,
            duration_seconds=perf_counter() - start,
            cached=cached,
            error=str(exc),
            details=details,
        )
        return [], report


def _ingest_source_internal(
    source: BriefingSource,
    config: BriefingConfig,
) -> tuple[list[BriefingItem], list[str], bool]:
    if source.type == "manual":
        return _ingest_manual(source), ["local manual file"], False
    if source.type == "transcript":
        return _ingest_transcript(source), ["local transcript"], False
    if source.type == "document":
        return _ingest_document(source, config.cache_dir)
    if source.type == "youtube":
        return _ingest_youtube(source, config.cache_dir)
    if source.type == "media":
        provider = config.media_transcription_provider
        return _ingest_media(source, provider=provider, cache_dir=config.cache_dir)
    if source.type == "rss":
        return _ingest_rss(source), ["rss feed"], False
    if source.type == "google_news":
        return _ingest_google_news(source), ["google news rss"], False
    if source.type == "github_releases":
        return _ingest_github_releases(source), ["github releases atom"], False
    if source.type == "reddit":
        return _ingest_reddit(source), ["reddit json"], False
    if source.type == "hackernews":
        return _ingest_hackernews(source), ["hacker news algolia"], False
    if source.type == "website":
        return _ingest_website(source, config.cache_dir)
    if source.type == "imap":
        return _ingest_imap(source), [f"mode={source.email_summary_mode}"], False
    if source.type == "gmail":
        return _ingest_gmail(source), [f"mode={source.email_summary_mode}", "google oauth"], False
    if source.type == "google_calendar":
        return _ingest_google_calendar(source), ["google oauth"], False
    if source.type == "google_tasks":
        return _ingest_google_tasks(source), ["google oauth"], False
    raise ValueError(f"Unsupported source type: {source.type}")


def score_items(
    items: list[BriefingItem],
    config: BriefingConfig,
    profile: "PreferenceProfile | None" = None,
) -> list[BriefingItem]:
    include_terms = [term.lower() for term in config.interests.include]
    exclude_terms = [term.lower() for term in config.interests.exclude]
    source_map = {source.id: source for source in config.sources}
    scored: list[BriefingItem] = []

    for item in items:
        source = source_map.get(item.source_id)
        score = source.weight if source else 1.0
        reasons = [f"source weight {score:.2f}", *item.score_reasons]
        breakdown: dict[str, float] = dict(item.score_breakdown)
        haystack = f"{item.title}\n{item.content}".lower()
        item_category = item.category or (source.category if source else None)

        for term in include_terms:
            if term and term in item.title.lower():
                score += 3.0
                reasons.append(f"title matches interest: {term}")
            elif term and term in haystack:
                score += 1.0
                reasons.append(f"body matches interest: {term}")

        for term in exclude_terms:
            if term and term in haystack:
                score -= 4.0
                reasons.append(f"excluded topic match: {term}")

        if source:
            for term in source.highlight_terms:
                lowered = term.lower()
                if lowered in item.title.lower():
                    score += 2.0
                    reasons.append(f"title matches source highlight: {lowered}")
                elif lowered in haystack:
                    score += 0.75
                    reasons.append(f"body matches source highlight: {lowered}")
            for term in source.hide_terms:
                lowered = term.lower()
                if lowered in haystack:
                    score -= 2.5
                    reasons.append(f"matches source hide term: {lowered}")

        if item.published_at:
            age_hours = (
                datetime.now(timezone.utc) - item.published_at.astimezone(timezone.utc)
            ).total_seconds() / 3600
            recency_hours = (
                source.recency_hours
                if source and source.recency_hours is not None
                else config.news_recency_hours
            )
            freshness_bonus = max(0.0, 2.0 * (1.0 - (age_hours / recency_hours)))
            if freshness_bonus > 0:
                score += freshness_bonus
                reasons.append(f"fresh within {recency_hours}h window")
            else:
                stale_penalty = min(2.0, age_hours / recency_hours)
                score -= stale_penalty
                reasons.append(f"older than {recency_hours}h window")

        content_length = len(item.content)
        if config.template == "deep-dive" and content_length >= 900:
            score += 0.75
            reasons.append("deep-dive prefers denser sources")
        elif config.template == "compare" and item_category:
            score += 0.35
            reasons.append(f"compare mode values category context: {item_category}")
        elif config.template == "study-notes" and source and source.type in {
            "document",
            "transcript",
            "youtube",
            "media",
        }:
            score += 1.0
            reasons.append("study-notes prefers reference material")
        elif config.template == "digest" and item.published_at is not None:
            score += 0.25
            reasons.append("digest mode rewards timely items")

        if profile is not None and profile.rating_count > 0:
            probe = item.model_copy(update={"category": item_category})
            delta, pref_breakdown, pref_reasons = apply_preferences(probe, profile)
            score += delta
            reasons.extend(pref_reasons)
            breakdown.update(pref_breakdown)

        scored.append(
            item.model_copy(
                update={
                    "score": score,
                    "score_reasons": reasons,
                    "score_breakdown": breakdown,
                    "category": item_category,
                }
            )
        )

    ranked = sorted(scored, key=lambda item: item.score, reverse=True)
    return _apply_diversity_penalty(ranked, config.source_diversity_penalty)


def dedupe_items(items: list[BriefingItem]) -> list[BriefingItem]:
    deduped: dict[str, BriefingItem] = {}
    duplicates: dict[str, int] = {}

    for item in items:
        key = _dedupe_key(item)
        existing = deduped.get(key)
        if existing is None or item.score > existing.score:
            if existing is not None:
                duplicates[key] = duplicates.get(key, 0) + 1
            deduped[key] = item
            continue
        duplicates[key] = duplicates.get(key, 0) + 1

    result: list[BriefingItem] = []
    for key, item in deduped.items():
        duplicate_count = duplicates.get(key, 0)
        if duplicate_count:
            reasons = [*item.score_reasons, f"deduped {duplicate_count} overlapping item(s)"]
            item = item.model_copy(update={"score_reasons": reasons})
        result.append(item)

    return sorted(result, key=lambda item: item.score, reverse=True)


def _apply_diversity_penalty(
    items: list[BriefingItem],
    diversity_penalty: float,
) -> list[BriefingItem]:
    if diversity_penalty <= 0:
        return items

    source_counts: dict[str, int] = {}
    category_counts: dict[str, int] = {}
    adjusted: list[BriefingItem] = []
    for item in items:
        source_repeat = source_counts.get(item.source_id, 0)
        category_key = item.category or ""
        category_repeat = category_counts.get(category_key, 0) if category_key else 0
        penalty = (source_repeat * diversity_penalty) + (
            category_repeat * diversity_penalty * 0.35
        )
        if penalty > 0:
            adjusted.append(
                item.model_copy(
                    update={
                        "score": item.score - penalty,
                        "score_reasons": [
                            *item.score_reasons,
                            f"diversity penalty {penalty:.2f}",
                        ],
                    }
                )
            )
        else:
            adjusted.append(item)
        source_counts[item.source_id] = source_repeat + 1
        if category_key:
            category_counts[category_key] = category_repeat + 1

    return sorted(adjusted, key=lambda item: item.score, reverse=True)


def _ingest_manual(source: BriefingSource) -> list[BriefingItem]:
    if source.path is None:
        raise ValueError(f"Manual source {source.id} must define path")
    path = Path(source.path)
    if not path.exists():
        return []
    content = clean_untrusted_text(path.read_text(encoding="utf-8"))
    if not content:
        return []
    return [
        BriefingItem(
            id=_stable_id(source.id, str(path), content),
            source_id=source.id,
            source_label=source.label,
            title=path.stem.replace("-", " ").replace("_", " ").title(),
            url=None,
            content=content,
            published_at=None,
            category=source.category,
        )
    ]


def _ingest_transcript(source: BriefingSource) -> list[BriefingItem]:
    if source.path is None:
        raise ValueError(f"Transcript source {source.id} must define path")
    path = Path(source.path)
    if not path.exists():
        return []
    cleaned = _normalize_transcript_text(path.read_text(encoding="utf-8"))
    if not cleaned:
        return []
    return [
        BriefingItem(
            id=_stable_id(source.id, str(path), cleaned),
            source_id=source.id,
            source_label=source.label,
            title=path.stem.replace("-", " ").replace("_", " ").title(),
            url=None,
            content=clean_untrusted_text(cleaned),
            published_at=None,
            category=source.category,
        )
    ]


def _ingest_document(
    source: BriefingSource,
    cache_dir: Path,
) -> tuple[list[BriefingItem], list[str], bool]:
    if source.path is None:
        raise ValueError(f"Document source {source.id} must define path")
    path = Path(source.path)
    if not path.exists():
        return [], ["missing local document"], False

    fingerprint = f"{path.stat().st_mtime_ns}:{path.stat().st_size}"
    content, cached = _read_or_compute_text_cache(
        cache_dir,
        namespace="documents",
        key=source.id,
        fingerprint=fingerprint,
        compute=lambda: _extract_document_text(path),
    )
    if not content:
        return [], ["empty document"], cached

    item = BriefingItem(
        id=_stable_id(source.id, str(path), content),
        source_id=source.id,
        source_label=source.label,
        title=path.stem.replace("-", " ").replace("_", " ").title(),
        url=None,
        content=clean_untrusted_text(content),
        published_at=None,
        category=source.category,
    )
    details = ["document cache hit" if cached else "document extracted"]
    return [item], details, cached


def _ingest_youtube(
    source: BriefingSource,
    cache_dir: Path,
) -> tuple[list[BriefingItem], list[str], bool]:
    if source.url is None:
        raise ValueError(f"YouTube source {source.id} must define url")
    video_id = _extract_youtube_video_id(source.url)
    transcript, cached = _read_or_compute_text_cache(
        cache_dir,
        namespace="youtube",
        key=video_id,
        fingerprint=video_id,
        compute=lambda: _extract_youtube_transcript(video_id),
    )
    content = clean_untrusted_text(transcript)
    if not content:
        return [], ["empty youtube transcript"], cached
    return [
        BriefingItem(
            id=_stable_id(source.id, video_id, content),
            source_id=source.id,
            source_label=source.label,
            title=f"YouTube {video_id}",
            url=source.url,
            content=content,
            published_at=None,
            category=source.category,
        )
    ], ["youtube transcript cache hit" if cached else "youtube transcript fetched"], cached


def _ingest_media(
    source: BriefingSource,
    provider: TranscriptionProvider,
    cache_dir: Path,
) -> tuple[list[BriefingItem], list[str], bool]:
    if source.path is None:
        raise ValueError(f"Media source {source.id} must define path")
    path = Path(source.path)
    if not path.exists():
        return [], ["missing media file"], False

    sidecar = _find_media_sidecar(path)
    if sidecar is not None:
        transcript = _normalize_transcript_text(sidecar.read_text(encoding="utf-8"))
        cached = False
        details = [f"sidecar transcript {sidecar.name}"]
    else:
        # "v2": transcripts from before 2026-12-29 may belong to an older recording.
        fingerprint = (
            f"{path.stat().st_mtime_ns}:{path.stat().st_size}:{provider}"
            f":{os.getenv('WHISPER_MODEL', '')}:v2"
        )
        transcript, cached, job_details = _read_or_resume_media_transcript_cache(
            cache_dir=cache_dir,
            source_id=source.id,
            media_path=path,
            provider=provider,
            fingerprint=fingerprint,
        )
        details = job_details

    content = clean_untrusted_text(transcript)
    if not content:
        return [], ["empty media transcript"], cached
    return [
        BriefingItem(
            id=_stable_id(source.id, str(path), content),
            source_id=source.id,
            source_label=source.label,
            title=path.stem.replace("-", " ").replace("_", " ").title(),
            url=None,
            content=content,
            published_at=None,
            category=source.category,
        )
    ], details, cached


def _ingest_imap(source: BriefingSource) -> list[BriefingItem]:
    if source.host is None:
        raise ValueError(f"IMAP source {source.id} must define host")
    if source.username_env is None or source.password_env is None:
        raise ValueError(
            f"IMAP source {source.id} must define username_env and password_env"
        )

    username = os.getenv(source.username_env)
    password = os.getenv(source.password_env)
    if not username or not password:
        raise RuntimeError(
            f"Missing IMAP credentials for {source.id}. "
            f"Set {source.username_env} and {source.password_env}."
        )

    with imaplib.IMAP4_SSL(source.host, source.port) as mailbox:
        mailbox.login(username, password)
        mailbox.select(source.mailbox, readonly=True)
        status, search_data = mailbox.search(None, *_build_imap_search_criteria(source))
        if status != "OK" or not search_data:
            return []

        message_ids = search_data[0].split()[-source.max_messages :]
        items: list[BriefingItem] = []
        for message_id in reversed(message_ids):
            status, fetch_data = mailbox.fetch(message_id, "(RFC822)")
            if status != "OK":
                continue
            for response_part in fetch_data:
                if not isinstance(response_part, tuple):
                    continue
                message = BytesParser(policy=policy.default).parsebytes(response_part[1])
                if item := email_message_to_item(source, message):
                    items.append(item)
        return _cap_items_per_sender(items, source.max_per_sender)


def _build_imap_search_criteria(source: BriefingSource) -> list[str]:
    """IMAP search criteria for an email source.

    With ``search_since_days`` set, fetch a rolling recent window (read OR
    unread) instead of the literal ``search`` (e.g. ``UNSEEN``). When a
    ``from_allowlist`` is set, push it into the search as an OR-chain of ``FROM``
    clauses so the server returns only allowlisted senders — otherwise the
    ``[-max_messages:]`` slice could be starved by unrelated mail.
    """
    if source.search_since_days is not None:
        since = (
            datetime.now(timezone.utc) - timedelta(days=source.search_since_days)
        ).strftime("%d-%b-%Y")
        criteria = ["SINCE", since]
    else:
        criteria = source.search.split()
    if source.from_allowlist:
        criteria += _imap_from_or(source.from_allowlist)
    return criteria


def _imap_from_or(senders: list[str]) -> list[str]:
    """Build an IMAP OR-chain matching any of ``senders`` in the From header.

    IMAP ``OR`` is binary, so N terms nest right: ``OR a OR b c``.
    """
    clauses = [["FROM", sender] for sender in senders]
    tokens = list(clauses[-1])
    for clause in reversed(clauses[:-1]):
        tokens = ["OR", *clause, *tokens]
    return tokens


def _cap_items_per_sender(
    items: list[BriefingItem], max_per_sender: int | None
) -> list[BriefingItem]:
    """Keep at most ``max_per_sender`` items per sender domain (order preserved).

    Stops one high-volume newsletter (e.g. Medium) from crowding out the others
    once it's allowlisted.
    """
    if max_per_sender is None:
        return items
    counts: dict[str, int] = {}
    capped: list[BriefingItem] = []
    for item in items:
        addr = item.url or ""
        domain = addr.split("@")[-1].lower() if "@" in addr else addr.lower()
        if counts.get(domain, 0) >= max_per_sender:
            continue
        counts[domain] = counts.get(domain, 0) + 1
        capped.append(item)
    return capped


def _ingest_gmail(source: BriefingSource, *, service: object | None = None) -> list[BriefingItem]:
    if service is None:
        credentials = _load_google_credentials(source, GMAIL_SCOPES)
        service = _build_google_service("gmail", "v1", credentials)

    query = source.query or "newer_than:1d"
    response = (
        service.users()  # type: ignore[union-attr]
        .messages()
        .list(userId="me", q=query, maxResults=source.max_messages)
        .execute()
    )
    message_refs = response.get("messages", [])
    items: list[BriefingItem] = []
    for ref in message_refs:
        message = (
            service.users()  # type: ignore[union-attr]
            .messages()
            .get(
                userId="me",
                id=ref["id"],
                format="metadata",
                metadataHeaders=["Subject", "From", "Date"],
            )
            .execute()
        )
        if item := gmail_message_to_item(source, message):
            items.append(item)
    return sorted(items, key=lambda item: item.published_at or item.fetched_at, reverse=True)


def _ingest_google_calendar(
    source: BriefingSource,
    *,
    service: object | None = None,
) -> list[BriefingItem]:
    if service is None:
        credentials = _load_google_credentials(source, GOOGLE_CALENDAR_SCOPES)
        service = _build_google_service("calendar", "v3", credentials)

    now = datetime.now(tz=timezone.utc)
    lookahead_hours = source.recency_hours or 24
    upper = now + _hours_delta(lookahead_hours)
    response = (
        service.events()  # type: ignore[union-attr]
        .list(
            calendarId=source.calendar_id,
            timeMin=now.isoformat(),
            timeMax=upper.isoformat(),
            singleEvents=True,
            orderBy="startTime",
            maxResults=source.max_events,
        )
        .execute()
    )
    items = [
        calendar_event_to_item(source, event)
        for event in response.get("items", [])
    ]
    return [item for item in items if item is not None]


def _ingest_google_tasks(
    source: BriefingSource,
    *,
    service: object | None = None,
) -> list[BriefingItem]:
    if service is None:
        credentials = _load_google_credentials(source, GOOGLE_TASKS_SCOPES)
        service = _build_google_service("tasks", "v1", credentials)

    response = (
        service.tasks()  # type: ignore[union-attr]
        .list(
            tasklist=source.task_list_id,
            showCompleted=True,
            showHidden=False,
            maxResults=source.max_tasks,
        )
        .execute()
    )
    items = [
        google_task_to_item(source, task)
        for task in response.get("items", [])
    ]
    filtered = [item for item in items if item is not None]
    return sorted(filtered, key=lambda item: item.published_at or item.fetched_at, reverse=True)


def _ingest_rss(source: BriefingSource) -> list[BriefingItem]:
    if source.url is None:
        raise ValueError(f"RSS source {source.id} must define url")
    response = requests.get(source.url, timeout=20)
    response.raise_for_status()
    root = ET.fromstring(response.content)
    entries = root.findall(".//channel/item")
    if not entries:
        entries = root.findall(".//{http://www.w3.org/2005/Atom}entry")
    return [_rss_entry_to_item(source, entry) for entry in entries]


def _ingest_google_news(source: BriefingSource) -> list[BriefingItem]:
    query = source.query or source.url
    if not query:
        raise ValueError(f"Google News source {source.id} must define query or url")
    url = (
        query
        if query.startswith("http://") or query.startswith("https://")
        else (
            "https://news.google.com/rss/search?q="
            f"{quote_plus(query)}&hl=en-US&gl=US&ceid=US:en"
        )
    )
    proxy_source = source.model_copy(update={"url": url, "type": "rss"})
    return _ingest_rss(proxy_source)


def _ingest_github_releases(source: BriefingSource) -> list[BriefingItem]:
    if source.url is None:
        raise ValueError(f"GitHub Releases source {source.id} must define url")
    url = source.url.rstrip("/")
    if not url.endswith(".atom"):
        url = f"{url}/releases.atom"
    proxy_source = source.model_copy(update={"url": url, "type": "rss"})
    return _ingest_rss(proxy_source)


_NO_REPLY_KEYWORDS = ("noreply", "donotreply", "mailerdaemon", "postmaster")


def is_no_reply_sender(address: str) -> bool:
    """True for automated senders (no-reply, do-not-reply, mailer-daemon, ...).

    Pattern reimplemented from aomail's bulk-sender filter (their code is AGPL;
    this is written fresh).
    """
    if not address or "@" not in address:
        return False
    local = address.split("@", 1)[0].lower()
    normalized = re.sub(r"[._-]", "", local)
    return any(keyword in normalized for keyword in _NO_REPLY_KEYWORDS)


def reddit_listing_to_items(source: BriefingSource, payload: dict) -> list[BriefingItem]:
    """Parse a Reddit listing JSON payload into briefing items (pure)."""
    children = payload.get("data", {}).get("children", [])
    items: list[BriefingItem] = []
    for child in children:
        data = child.get("data", {})
        if data.get("stickied"):
            continue
        title = data.get("title") or "Untitled"
        permalink = data.get("permalink")
        url = f"https://www.reddit.com{permalink}" if permalink else data.get("url")
        created = data.get("created_utc")
        published = (
            datetime.fromtimestamp(created, tz=timezone.utc) if created else None
        )
        meta = (
            f"r/{data.get('subreddit', '')} | {data.get('score', 0)} points "
            f"| {data.get('num_comments', 0)} comments"
        )
        body = "\n\n".join(part for part in (meta, data.get("selftext") or "") if part)
        items.append(
            BriefingItem(
                id=_stable_id(source.id, str(data.get("id") or permalink or title)),
                source_id=source.id,
                source_label=source.label,
                title=clean_untrusted_text(title, max_chars=300),
                url=url,
                content=clean_untrusted_text(body),
                published_at=published,
                category=source.category or "news",
            )
        )
    return items


def _ingest_reddit(source: BriefingSource) -> list[BriefingItem]:
    target = source.url or ""
    if target.startswith("http://") or target.startswith("https://"):
        url = target
    else:
        subreddit = target or "popular"
        url = (
            f"https://www.reddit.com/r/{subreddit}/{source.sort}.json"
            f"?limit={source.max_messages}"
        )
    response = requests.get(
        url, timeout=20, headers={"User-Agent": "neuralnoise-briefing/1.0"}
    )
    response.raise_for_status()
    return reddit_listing_to_items(source, response.json())


def hn_search_to_items(source: BriefingSource, payload: dict) -> list[BriefingItem]:
    """Parse a Hacker News Algolia search payload into briefing items (pure)."""
    items: list[BriefingItem] = []
    for hit in payload.get("hits", []):
        title = hit.get("title") or hit.get("story_title") or "Untitled"
        object_id = hit.get("objectID")
        discussion = (
            f"https://news.ycombinator.com/item?id={object_id}" if object_id else None
        )
        url = hit.get("url") or discussion
        created = hit.get("created_at_i")
        published = (
            datetime.fromtimestamp(created, tz=timezone.utc) if created else None
        )
        meta_parts = [
            f"{hit.get('points', 0)} points | {hit.get('num_comments', 0)} comments"
        ]
        if discussion:
            meta_parts.append(f"HN discussion: {discussion}")
        body = "\n\n".join(
            part for part in (" | ".join(meta_parts), hit.get("story_text") or "") if part
        )
        items.append(
            BriefingItem(
                id=_stable_id(source.id, str(object_id or title)),
                source_id=source.id,
                source_label=source.label,
                title=clean_untrusted_text(title, max_chars=300),
                url=url,
                content=clean_untrusted_text(body),
                published_at=published,
                category=source.category or "news",
            )
        )
    return items


def _ingest_hackernews(source: BriefingSource) -> list[BriefingItem]:
    tag = source.query or "front_page"
    url = (
        f"https://hn.algolia.com/api/v1/search?tags={tag}"
        f"&hitsPerPage={source.max_messages}"
    )
    response = requests.get(url, timeout=20)
    response.raise_for_status()
    return hn_search_to_items(source, response.json())


def _ingest_website(
    source: BriefingSource,
    cache_dir: Path,
) -> tuple[list[BriefingItem], list[str], bool]:
    if source.url is None:
        raise ValueError(f"Website source {source.id} must define url")

    response = requests.get(
        source.url,
        timeout=20,
        headers={"User-Agent": "neuralnoise-briefing/1.0"},
    )
    response.raise_for_status()
    current = _extract_website_text(response.text)
    if not current:
        return [], ["empty website content"], False

    snapshot_path = cache_dir / "website" / f"{source.id}.txt"
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    previous = snapshot_path.read_text(encoding="utf-8") if snapshot_path.exists() else ""
    normalized_previous = clean_untrusted_text(previous)
    normalized_current = clean_untrusted_text(current)

    if normalized_previous == normalized_current and normalized_current:
        return [], ["website unchanged"], True

    _write_text(snapshot_path, normalized_current)
    diff_excerpt = _summarize_text_diff(normalized_previous, normalized_current)
    content = diff_excerpt or normalized_current[:4000]
    title = source.label
    if normalized_previous:
        details = ["website changed since last snapshot"]
    else:
        details = ["website baseline snapshot created"]
    return [
        BriefingItem(
            id=_stable_id(source.id, source.url, normalized_current[:800]),
            source_id=source.id,
            source_label=source.label,
            title=title,
            url=source.url,
            content=content,
            published_at=datetime.now(timezone.utc),
            category=source.category or "watch",
        )
    ], details, False


def email_message_to_item(source: BriefingSource, message: Message) -> BriefingItem | None:
    sender_name, sender_email = parseaddr(str(message.get("From", "")))
    sender = sender_email.lower()
    if source.from_allowlist and not _matches_any(sender, source.from_allowlist):
        return None
    if source.from_blocklist and _matches_any(sender, source.from_blocklist):
        return None
    if source.skip_no_reply and is_no_reply_sender(sender):
        return None

    subject = _decode_header(str(message.get("Subject", "No subject")))
    body = _extract_email_body(message)
    email_content = _format_email_content(
        sender_name=sender_name,
        sender_email=sender_email,
        subject=subject,
        body=body,
        mode=source.email_summary_mode,
    )
    content = clean_untrusted_text(email_content)
    if not content:
        return None

    message_id = str(message.get("Message-ID") or "")
    date_value = str(message.get("Date") or "")
    published_at = _parse_date(date_value)

    return BriefingItem(
        id=_stable_id(source.id, message_id or subject, date_value, sender),
        source_id=source.id,
        source_label=source.label,
        title=clean_untrusted_text(subject, max_chars=300),
        url=f"mailto:{sender_email}" if sender_email else None,
        content=content,
        published_at=published_at,
        category=source.category or "email",
    )


def gmail_message_to_item(
    source: BriefingSource,
    message: dict[str, object],
) -> BriefingItem | None:
    payload = message.get("payload", {})
    if not isinstance(payload, dict):
        return None
    headers = {
        str(header.get("name", "")).lower(): str(header.get("value", ""))
        for header in payload.get("headers", [])
        if isinstance(header, dict)
    }
    sender_name, sender_email = parseaddr(headers.get("from", ""))
    sender = sender_email.lower()
    if source.from_allowlist and not _matches_any(sender, source.from_allowlist):
        return None
    if source.from_blocklist and _matches_any(sender, source.from_blocklist):
        return None
    if source.skip_no_reply and is_no_reply_sender(sender):
        return None

    subject = _decode_header(headers.get("subject", "(no subject)"))
    snippet = str(message.get("snippet", "") or "").strip()
    label_ids = message.get("labelIds", [])
    important = (
        isinstance(label_ids, list)
        and any(str(label).upper() == "IMPORTANT" for label in label_ids)
    )
    body = snippet
    if important and snippet:
        body = f"Important Gmail message. {snippet}"
    email_content = _format_email_content(
        sender_name=sender_name,
        sender_email=sender_email,
        subject=subject,
        body=body,
        mode=source.email_summary_mode,
    )
    content = clean_untrusted_text(email_content)
    if not content:
        return None

    internal_date = str(message.get("internalDate") or "")
    published_at = _parse_google_timestamp_ms(internal_date) or _parse_date(headers.get("date"))
    message_id = str(message.get("id") or headers.get("message-id") or subject)
    reasons = ["gmail important flag"] if important else []
    return BriefingItem(
        id=_stable_id(source.id, message_id, subject, sender),
        source_id=source.id,
        source_label=source.label,
        title=clean_untrusted_text(subject, max_chars=300),
        url=f"mailto:{sender_email}" if sender_email else None,
        content=content,
        published_at=published_at,
        score_reasons=reasons,
        category=source.category or "email",
    )


def calendar_event_to_item(
    source: BriefingSource,
    event: dict[str, object],
) -> BriefingItem | None:
    start = _parse_google_event_time(event.get("start"))
    end = _parse_google_event_time(event.get("end"))
    title = clean_untrusted_text(str(event.get("summary") or "(no title)"), max_chars=300)
    location = clean_untrusted_text(str(event.get("location") or ""), max_chars=300)
    description = clean_untrusted_text(str(event.get("description") or ""), max_chars=2000)
    attendees = event.get("attendees") or []
    attendee_count = len(attendees) if isinstance(attendees, list) else 0
    if start is None:
        return None

    parts = [
        f"Event: {title}",
        f"Starts: {start.isoformat()}",
    ]
    if end is not None:
        parts.append(f"Ends: {end.isoformat()}")
    if location:
        parts.append(f"Location: {location}")
    if attendee_count:
        parts.append(f"Attendees: {attendee_count}")
    if description:
        parts.append(description)

    identifier = str(event.get("id") or title)
    html_link = str(event.get("htmlLink") or "") or None
    return BriefingItem(
        id=_stable_id(source.id, identifier, start.isoformat()),
        source_id=source.id,
        source_label=source.label,
        title=title,
        url=html_link,
        content="\n".join(parts),
        published_at=start,
        category=source.category or "calendar",
    )


def google_task_to_item(
    source: BriefingSource,
    task: dict[str, object],
) -> BriefingItem | None:
    title = clean_untrusted_text(str(task.get("title") or "(untitled task)"), max_chars=300)
    notes = clean_untrusted_text(str(task.get("notes") or ""), max_chars=2000)
    status = str(task.get("status") or "needsAction")
    due = _parse_google_datetime(task.get("due"))
    completed = _parse_google_datetime(task.get("completed"))
    updated = _parse_google_datetime(task.get("updated"))

    recency_hours = source.recency_hours or 168
    now = datetime.now(timezone.utc)
    if status == "completed":
        if completed is None:
            return None
        age_hours = (now - completed.astimezone(timezone.utc)).total_seconds() / 3600
        if age_hours > recency_hours:
            return None

    parts = [f"Task: {title}", f"Status: {status}"]
    if due is not None:
        parts.append(f"Due: {due.isoformat()}")
    if completed is not None:
        parts.append(f"Completed: {completed.isoformat()}")
    if updated is not None:
        parts.append(f"Updated: {updated.isoformat()}")
    if notes:
        parts.append(notes)

    link = str(task.get("selfLink") or "") or None
    identifier = str(task.get("id") or title)
    published_at = due or completed or updated
    reasons: list[str] = []
    if status == "completed":
        reasons.append("recently completed task")
    elif due is not None:
        reasons.append("task with due date")

    return BriefingItem(
        id=_stable_id(source.id, identifier, title),
        source_id=source.id,
        source_label=source.label,
        title=title,
        url=link,
        content="\n".join(parts),
        published_at=published_at,
        score_reasons=reasons,
        category=source.category or "tasks",
    )


def _rss_entry_to_item(source: BriefingSource, entry: ET.Element) -> BriefingItem:
    title = _find_text(entry, "title") or "Untitled"
    link = _find_text(entry, "link") or _find_atom_link(entry)
    guid = _find_text(entry, "guid") or link or title
    summary = _find_text(entry, "description") or _find_text(entry, "summary") or ""
    # Many feeds send the whole article next to its summary.
    full_text = clean_untrusted_text(_find_full_text(entry))
    content = max(clean_untrusted_text(summary), full_text, key=len)
    publisher = entry.find("source")
    published = (
        _find_text(entry, "pubDate")
        or _find_text(entry, "published")
        or _find_text(entry, "updated")
        or _find_text(entry, "{http://www.w3.org/2005/Atom}published")
        or _find_text(entry, "{http://www.w3.org/2005/Atom}updated")
    )
    return BriefingItem(
        id=_stable_id(source.id, guid, title),
        source_id=source.id,
        source_label=source.label,
        title=clean_untrusted_text(title, max_chars=300),
        url=link,
        publisher_url=(
            publisher.get("url")
            if publisher is not None and _is_google_news(link)
            else None
        ),
        content=content,
        published_at=_parse_date(published),
        category=source.category,
    )


def _is_google_news(link: str | None) -> bool:
    return urlparse(link or "").hostname == "news.google.com"


def _find_full_text(entry: ET.Element) -> str:
    full = entry.find("{http://purl.org/rss/1.0/modules/content/}encoded")
    if full is None:
        full = entry.find("{http://www.w3.org/2005/Atom}content")
    # Atom can hold the article as elements instead of text.
    return "" if full is None else " ".join(full.itertext())


def _find_text(entry: ET.Element, tag: str) -> str | None:
    found = entry.find(tag)
    if found is None and not tag.startswith("{"):
        found = entry.find(f"{{http://www.w3.org/2005/Atom}}{tag}")
    if found is None or found.text is None:
        return None
    return found.text.strip()


def _find_atom_link(entry: ET.Element) -> str | None:
    link = entry.find("{http://www.w3.org/2005/Atom}link")
    if link is None:
        return None
    return link.attrib.get("href")


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _parse_google_timestamp_ms(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc)
    except (TypeError, ValueError):
        return None


def _parse_google_datetime(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _parse_google_event_time(value: object) -> datetime | None:
    if not isinstance(value, dict):
        return None
    raw = value.get("dateTime") or value.get("date")
    if not isinstance(raw, str) or not raw:
        return None
    if len(raw) == 10:
        return datetime.fromisoformat(raw).replace(tzinfo=timezone.utc)
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def _hours_delta(hours: int) -> timedelta:
    return timedelta(hours=hours)


def _normalize_transcript_text(value: str) -> str:
    lines: list[str] = []
    for raw_line in value.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.isdigit():
            continue
        if "-->" in line:
            continue
        if re.fullmatch(r"\d{2}:\d{2}:\d{2}[,\.]\d{3}", line):
            continue
        lines.append(line)
    return "\n".join(lines)


def _extract_document_text(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        import fitz

        with fitz.open(path) as document:
            return "\n".join(page.get_text("text") for page in document).strip()
    return path.read_text(encoding="utf-8")


def _extract_youtube_transcript(video_id: str) -> str:
    from youtube_transcript_api import YouTubeTranscriptApi

    segments = YouTubeTranscriptApi.get_transcript(video_id)
    return "\n".join(
        segment["text"].strip()
        for segment in segments
        if isinstance(segment.get("text"), str) and segment["text"].strip()
    )


def _load_google_credentials(source: BriefingSource, scopes: list[str]) -> object:
    token_path, _client_secret_path = _resolve_google_oauth_paths(source)
    if not token_path.exists():
        raise RuntimeError(
            f"Google OAuth token not found at {token_path}. "
            "Run `nn brief google-oauth-setup` first."
        )
    from google.oauth2.credentials import Credentials  # type: ignore[import-not-found]

    return Credentials.from_authorized_user_file(str(token_path), scopes)


def _build_google_service(api_name: str, version: str, credentials: object) -> object:
    from googleapiclient.discovery import build  # type: ignore[import-not-found]

    return build(api_name, version, credentials=credentials, cache_discovery=False)


def _resolve_google_oauth_paths(source: BriefingSource) -> tuple[Path, Path]:
    if source.oauth_client_secret_path is None or source.oauth_token_path is None:
        raise ValueError(
            f"Google source {source.id} must define oauth_client_secret_path and oauth_token_path"
        )
    return Path(source.oauth_token_path), Path(source.oauth_client_secret_path)


def _extract_youtube_video_id(url: str) -> str:
    parsed = urlparse(url)
    if parsed.netloc in {"youtu.be", "www.youtu.be"}:
        video_id = parsed.path.strip("/")
        if video_id:
            return video_id
    if "youtube.com" in parsed.netloc:
        query_video_id = parse_qs(parsed.query).get("v", [None])[0]
        if query_video_id:
            return query_video_id
        path_parts = [part for part in parsed.path.split("/") if part]
        if len(path_parts) >= 2 and path_parts[0] in {"embed", "shorts", "live"}:
            return path_parts[1]
    raise ValueError(f"Could not extract YouTube video id from {url}")


def _find_media_sidecar(path: Path) -> Path | None:
    for suffix in [".srt", ".vtt", ".txt", ".md"]:
        candidate = path.with_suffix(suffix)
        if candidate.exists():
            return candidate
    return None


def _extract_media_transcript(
    path: Path,
    provider: TranscriptionProvider = "auto",
) -> str:
    selected_provider = _resolve_transcription_provider(provider)
    audio_path = _extract_audio_track(path)
    try:
        if selected_provider == "local":
            return _transcribe_media_local(audio_path)
        return _transcribe_media_openai(audio_path)
    finally:
        if audio_path.exists():
            audio_path.unlink()


def _transcribe_media_job(
    audio_path: Path,
    provider: Literal["local", "openai"],
    transcript_path: Path,
) -> str:
    if provider == "local":
        return _transcribe_media_local(audio_path, transcript_path=transcript_path)
    return _transcribe_media_openai(audio_path, transcript_path=transcript_path)


def _extract_audio_track(path: Path, output_path: Path | None = None) -> Path:
    if output_path is None:
        with NamedTemporaryFile(delete=False, suffix=".mp3") as handle:
            output_path = Path(handle.name)
    else:
        output_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(path),
                "-vn",
                "-acodec",
                "mp3",
                str(output_path),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("ffmpeg is required for media source extraction.") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"ffmpeg failed to extract audio from {path}") from exc
    return output_path


def _resolve_transcription_provider(
    provider: TranscriptionProvider,
) -> Literal["local", "openai"]:
    if provider == "local":
        if not _local_whisper_available():
            raise RuntimeError("Local Whisper CLI is not available.")
        return "local"
    if provider == "openai":
        if not os.getenv("OPENAI_API_KEY"):
            raise RuntimeError("OPENAI_API_KEY is required for media transcription.")
        return "openai"
    if _local_whisper_available():
        return "local"
    if os.getenv("OPENAI_API_KEY"):
        return "openai"
    raise RuntimeError(
        "No media transcription backend available. Install Whisper CLI or set OPENAI_API_KEY."
    )


def _local_whisper_available() -> bool:
    """True when a local transcription backend is usable.

    openai-whisper (the ``whisper`` CLI) auto-downloads its own weights, so its
    mere presence on PATH is enough. whisper.cpp (``whisper-cli``) never fetches
    a model, so it only counts when ``WHISPER_CPP_MODEL`` points at a real file.
    See docs/specs/briefing-enhancements-2026-06.md (Tranche 4, ticket 7).
    """
    return _openai_whisper_available() or _whisper_cpp_available()


def _openai_whisper_available() -> bool:
    return shutil.which("whisper") is not None


def _whisper_cpp_available() -> bool:
    return shutil.which("whisper-cli") is not None and _resolve_whisper_cpp_model() is not None


def _whisper_cpp_present_without_model() -> bool:
    """``whisper-cli`` is installed but no usable GGML model is configured.

    Lets ``doctor`` turn the whisper.cpp brew post-install warning into
    actionable guidance instead of a bare "missing whisper".
    """
    return shutil.which("whisper-cli") is not None and _resolve_whisper_cpp_model() is None


def _resolve_whisper_cpp_model() -> Path | None:
    candidate = os.getenv("WHISPER_CPP_MODEL")
    if not candidate:
        return None
    path = Path(candidate).expanduser()
    return path if path.is_file() else None


def _transcribe_media_local(audio_path: Path, transcript_path: Path | None = None) -> str:
    # Prefer openai-whisper (it fetches its own weights); fall back to whisper.cpp
    # when only `whisper-cli` + a GGML model (WHISPER_CPP_MODEL) are available.
    if _openai_whisper_available():
        text = _run_openai_whisper(audio_path)
    elif _whisper_cpp_available():
        text = _run_whisper_cpp(audio_path)
    else:
        raise RuntimeError("Whisper CLI is required for local media transcription.")
    if transcript_path is not None:
        _write_text(transcript_path, text)
    return text


def _write_text(path: Path, text: str) -> None:
    """Write through a temporary file, so an interrupted run leaves no half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.name}.partial")
    partial.write_text(text, encoding="utf-8")
    partial.replace(path)


def _spoken_text(segments: list[dict[str, Any]]) -> str:
    """The words of Whisper's segments, without those it invents on silence, beeps and
    music ("Thank you."): it marks them as probably not speech and is unsure of them."""
    return " ".join(
        str(segment.get("text", "")).strip()
        for segment in segments
        if segment.get("no_speech_prob", 0) < 0.6 or segment.get("avg_logprob", 0) > -0.7
    ).strip()


def _run_openai_whisper(audio_path: Path) -> str:
    output_dir = audio_path.parent
    generated_path = output_dir / f"{audio_path.stem}.json"
    generated_path.unlink(missing_ok=True)
    try:
        subprocess.run(
            [
                "whisper",
                str(audio_path),
                "--model",
                os.getenv("WHISPER_MODEL") or "turbo",
                # One misheard phrase otherwise repeats through the rest of the file.
                "--condition_on_previous_text",
                "False",
                "--output_format",
                "json",
                "--output_dir",
                str(output_dir),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("Whisper CLI is required for local media transcription.") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"Whisper CLI failed to transcribe {audio_path}") from exc
    if not generated_path.exists():
        raise RuntimeError("Whisper CLI did not produce a transcript file.")
    try:
        result = json.loads(generated_path.read_text(encoding="utf-8"))
        return _spoken_text(result.get("segments", []))
    finally:
        generated_path.unlink()


def _run_whisper_cpp(audio_path: Path) -> str:
    model_path = _resolve_whisper_cpp_model()
    if model_path is None:
        raise RuntimeError(
            "whisper.cpp transcription needs a GGML model: set WHISPER_CPP_MODEL to a .bin path."
        )
    # whisper.cpp (dr_wav) only decodes 16 kHz mono PCM WAV, but the extracted
    # audio is mp3 — transcode first. `-of` is an output *prefix*; `-otxt` makes
    # whisper-cli append `.txt`.
    stem = audio_path.stem
    wav_path = audio_path.parent / f"{stem}.whispercpp.wav"
    output_prefix = audio_path.parent / f"{stem}.whispercpp"
    generated_path = audio_path.parent / f"{stem}.whispercpp.txt"
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(audio_path), "-ar", "16000", "-ac", "1", str(wav_path)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.run(
            [
                "whisper-cli",
                "-m",
                str(model_path),
                "-f",
                str(wav_path),
                "-mc",
                "0",  # do not carry a misheard phrase into the next one
                "-otxt",
                "-of",
                str(output_prefix),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if not generated_path.exists():
            raise RuntimeError("whisper.cpp did not produce a transcript file.")
        return generated_path.read_text(encoding="utf-8").strip()
    except FileNotFoundError as exc:
        raise RuntimeError(
            "whisper.cpp transcription requires both ffmpeg and whisper-cli on PATH."
        ) from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"whisper.cpp failed to transcribe {audio_path}") from exc
    finally:
        for tmp in (wav_path, generated_path):
            if tmp.exists():
                tmp.unlink()


def _transcribe_media_openai(audio_path: Path, transcript_path: Path | None = None) -> str:
    client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    with audio_path.open("rb") as audio_file:
        transcript = client.audio.transcriptions.create(
            model="gpt-transcribe",
            file=audio_file,
        )
    text = getattr(transcript, "text", None)
    if not isinstance(text, str) or not text.strip():
        raise RuntimeError("Media transcription returned no text.")
    if transcript_path is not None:
        _write_text(transcript_path, text)
    return text


def _dedupe_key(item: BriefingItem) -> str:
    if item.url:
        return f"url:{item.url.strip().lower()}"
    title = re.sub(r"\s+", " ", item.title.lower()).strip()
    compact_content = re.sub(r"\s+", " ", item.content.lower()).strip()[:400]
    digest = hashlib.sha1(compact_content.encode("utf-8")).hexdigest()
    return f"title:{title}|content:{digest}"


def _stable_id(*parts: str) -> str:
    digest = hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()
    return digest[:24]


def _decode_header(value: str) -> str:
    try:
        return str(make_header(decode_header(value)))
    except (LookupError, UnicodeDecodeError, ValueError):
        return value


def _extract_email_body(message: Message) -> str:
    if message.is_multipart():
        html_body = ""
        for part in message.walk():
            content_disposition = str(part.get("Content-Disposition", "")).lower()
            if "attachment" in content_disposition:
                continue
            content_type = part.get_content_type()
            if content_type == "text/plain":
                return _get_part_content(part)
            if content_type == "text/html" and not html_body:
                html_body = _get_part_content(part)
        return html_body
    return _get_part_content(message)


def _get_part_content(part: Message) -> str:
    try:
        content = part.get_content()
    except (AttributeError, LookupError, UnicodeDecodeError):
        payload = part.get_payload(decode=True)
        if isinstance(payload, bytes):
            charset = part.get_content_charset() or "utf-8"
            return payload.decode(charset, errors="replace")
        return str(payload or "")
    return content if isinstance(content, str) else str(content or "")


def _matches_any(value: str, patterns: list[str]) -> bool:
    lowered = value.lower()
    return any(pattern.lower() in lowered for pattern in patterns)


def _format_email_content(
    sender_name: str,
    sender_email: str,
    subject: str,
    body: str,
    mode: str,
) -> str:
    sender_value = sender_name or sender_email or "Unknown sender"
    lines = [f"From: {sender_value}", f"Subject: {subject}"]
    cleaned_body = clean_untrusted_text(body, max_chars=5000)
    key_points = _extract_key_points(cleaned_body)
    action_items = _extract_action_items(cleaned_body)

    if mode == "key-points":
        lines.append("Key points:")
        lines.extend(f"- {point}" for point in (key_points or _extract_key_points(cleaned_body, 3)))
    elif mode == "action-items":
        lines.append("Action items:")
        if action_items:
            lines.extend(f"- {item}" for item in action_items)
        else:
            lines.append("- No explicit action items detected.")
        if key_points:
            lines.append("Context:")
            lines.extend(f"- {point}" for point in key_points[:3])
    elif mode == "sender-digest":
        lines.append(f"Sender digest for {sender_value}:")
        lines.extend(f"- {point}" for point in key_points[:4])
    else:
        lines.append(cleaned_body)
        return "\n".join(part for part in lines if part)

    if cleaned_body and mode != "full":
        lines.append("Body excerpt:")
        lines.append(cleaned_body[:1200])
    return "\n".join(part for part in lines if part)


def _extract_key_points(body: str, limit: int = 5) -> list[str]:
    candidates = _sentence_candidates(body)
    results: list[str] = []
    for sentence in candidates:
        normalized = sentence.strip(" -•\t")
        if len(normalized) < 24:
            continue
        if normalized in results:
            continue
        results.append(normalized)
        if len(results) >= limit:
            break
    return results


def _extract_action_items(body: str, limit: int = 5) -> list[str]:
    verb_markers = (
        "please ",
        "need to ",
        "action: ",
        "todo",
        "follow up",
        "send ",
        "review ",
        "confirm ",
        "schedule ",
        "prepare ",
    )
    results: list[str] = []
    for sentence in _sentence_candidates(body):
        lowered = sentence.lower().strip()
        if any(marker in lowered for marker in verb_markers):
            normalized = sentence.strip(" -•\t")
            if normalized not in results:
                results.append(normalized)
        if len(results) >= limit:
            break
    return results


def _sentence_candidates(value: str) -> list[str]:
    chunks = re.split(r"[\n\r]+|(?<=[\.\!\?])\s+", value)
    return [chunk.strip() for chunk in chunks if chunk.strip()]


def _extract_website_text(html: str) -> str:
    without_scripts = re.sub(
        r"<(script|style)[^>]*>.*?</\1>",
        " ",
        html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    text = re.sub(r"<[^>]+>", " ", without_scripts)
    text = re.sub(r"\s+", " ", text).strip()
    return clean_untrusted_text(text, max_chars=12000)


def _summarize_text_diff(previous: str, current: str) -> str:
    if not previous:
        return current[:4000]
    previous_lines = [line.strip() for line in previous.splitlines() if line.strip()]
    current_lines = [line.strip() for line in current.splitlines() if line.strip()]
    added: list[str] = []
    removed: list[str] = []
    for line in difflib.ndiff(previous_lines, current_lines):
        if line.startswith("+ "):
            added.append(line[2:])
        elif line.startswith("- "):
            removed.append(line[2:])
    sections: list[str] = []
    if added:
        sections.append("Updated lines:")
        sections.extend(f"- {line}" for line in added[:12])
    if removed:
        sections.append("Removed lines:")
        sections.extend(f"- {line}" for line in removed[:8])
    return "\n".join(sections)[:4000]


def _read_or_compute_text_cache(
    cache_dir: Path,
    namespace: str,
    key: str,
    fingerprint: str,
    compute,
) -> tuple[str, bool]:
    cache_path = cache_dir / namespace / f"{_safe_cache_key(key)}.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    if cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
        except ValueError:  # half written by an interrupted run
            cached = {}
        if cached.get("fingerprint") == fingerprint:
            return str(cached.get("text", "")), True
    text = str(compute() or "")
    _write_text(cache_path, json.dumps({"fingerprint": fingerprint, "text": text}, indent=2))
    return text, False


def _read_or_resume_media_transcript_cache(
    cache_dir: Path,
    source_id: str,
    media_path: Path,
    provider: TranscriptionProvider,
    fingerprint: str,
) -> tuple[str, bool, list[str]]:
    selected_provider = _resolve_transcription_provider(provider)
    job_root = cache_dir / "media_jobs" / _safe_cache_key(source_id)
    audio_path = job_root / "audio.mp3"
    transcript_path = job_root / "transcript.txt"
    state_path = job_root / "job.json"
    job_root.mkdir(parents=True, exist_ok=True)

    existing_job = _read_media_transcript_job(state_path)
    if (
        existing_job is not None
        and existing_job.fingerprint == fingerprint
        and existing_job.status == "completed"
        and transcript_path.exists()
    ):
        return transcript_path.read_text(encoding="utf-8"), True, ["media transcript cache hit", "resumed completed transcript job"]

    resumed_existing = (
        existing_job is not None
        and existing_job.fingerprint == fingerprint
        and existing_job.status in {"running", "failed"}
    )
    if not resumed_existing:
        # Audio and words of another version of this recording.
        audio_path.unlink(missing_ok=True)
        transcript_path.unlink(missing_ok=True)
    attempts = (existing_job.attempts if resumed_existing and existing_job is not None else 0) + 1
    now = datetime.now(timezone.utc).isoformat()
    job = MediaTranscriptJob(
        source_id=source_id,
        fingerprint=fingerprint,
        provider=selected_provider,
        media_path=str(media_path),
        audio_path=str(audio_path),
        transcript_path=str(transcript_path),
        status="running",
        attempts=attempts,
        started_at=existing_job.started_at if resumed_existing and existing_job is not None else now,
        updated_at=now,
        error=None,
    )
    _write_media_transcript_job(state_path, job)

    try:
        if not audio_path.exists():
            partial_audio = job_root / "partial.mp3"
            _extract_audio_track(media_path, output_path=partial_audio)
            partial_audio.replace(audio_path)
        text = _transcribe_media_job(
            audio_path,
            provider=selected_provider,
            transcript_path=transcript_path,
        )
        transcript = str(text or "").strip()
        if not transcript_path.exists():
            _write_text(transcript_path, transcript)
        completed = MediaTranscriptJob(
            **{
                **job.as_json(),
                "status": "completed",
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "error": None,
            }
        )
        _write_media_transcript_job(state_path, completed)
        details = ["media transcribed"]
        if resumed_existing:
            details.append("resumed prior transcript job")
        return transcript, False, details
    except Exception as exc:
        failed = MediaTranscriptJob(
            **{
                **job.as_json(),
                "status": "failed",
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "error": str(exc),
            }
        )
        _write_media_transcript_job(state_path, failed)
        raise


def _read_media_transcript_job(path: Path) -> MediaTranscriptJob | None:
    if not path.exists():
        return None
    try:
        return MediaTranscriptJob(**json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, TypeError):  # damaged, or written by another version
        return None


def _write_media_transcript_job(path: Path, job: MediaTranscriptJob) -> None:
    _write_text(path, json.dumps(job.as_json(), indent=2))


def _safe_cache_key(value: str) -> str:
    compact = re.sub(r"[^a-zA-Z0-9._-]+", "-", value).strip("-")
    if compact:
        return compact[:120]
    return hashlib.sha1(value.encode("utf-8")).hexdigest()[:16]
