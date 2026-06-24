"""Post-run notification for the briefing.

The 07:00 cron was fire-and-forget: a failed/short/empty brief was silent until
the listener noticed (or didn't). This turns it into a monitored job — a phone
ping with the brief's vitals, or a loud failure alert. Channels (a generic
webhook, Telegram) are env-driven so secrets stay out of the gitignored config;
with nothing configured it is a logged no-op. Sending is injectable for tests
and never raises into the run path.
"""

from __future__ import annotations

import json
import os
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field

from neuralnoise.briefing.models import BriefingConfig

# (channel, target, message) -> None
SenderFn = Callable[[str, str, str], None]

_ICON = {"ok": "✅", "warning": "⚠️", "failed": "❌"}


@dataclass
class BriefRunSummary:
    status: str  # "ok" | "warning" | "failed"
    item_count: int = 0
    news_count: int = 0
    email_count: int = 0
    duration_seconds: float | None = None
    audio_ratio: float | None = None
    url: str | None = None
    warnings: list[str] = field(default_factory=list)
    error: str | None = None


def _format_duration(seconds: float) -> str:
    minutes, secs = divmod(int(round(seconds)), 60)
    return f"{minutes}:{secs:02d}"


def format_summary(summary: BriefRunSummary) -> str:
    icon = _ICON.get(summary.status, "•")
    if summary.status == "failed":
        return f"{icon} Daily brief FAILED\n{summary.error or 'unknown error'}"
    parts = [f"{summary.item_count} items"]
    if summary.news_count:
        parts.append(f"{summary.news_count} news")
    if summary.email_count:
        parts.append(f"{summary.email_count} email")
    if summary.duration_seconds:
        parts.append(_format_duration(summary.duration_seconds))
    lines = [f"{icon} Daily brief ready: " + " · ".join(parts)]
    lines.extend(f"⚠️ {w}" for w in summary.warnings)
    if summary.url:
        lines.append(summary.url)
    return "\n".join(lines)


def should_notify(notify_on: str, status: str) -> bool:
    if notify_on == "always":
        return True
    if notify_on == "warning":
        return status in ("warning", "failed")
    if notify_on == "failure":
        return status == "failed"
    return False  # "never" or unknown


def resolve_channels(config: BriefingConfig) -> list[tuple[str, str]]:
    """[(channel, target)] resolved from env via the config's ``*_env`` names.
    A channel whose env vars are unset is silently skipped."""
    channels: list[tuple[str, str]] = []
    if config.notify_webhook_url_env:
        url = os.getenv(config.notify_webhook_url_env)
        if url:
            channels.append(("webhook", url))
    if config.notify_telegram_token_env and config.notify_telegram_chat_id_env:
        token = os.getenv(config.notify_telegram_token_env)
        chat = os.getenv(config.notify_telegram_chat_id_env)
        if token and chat:
            channels.append(("telegram", f"{token}|{chat}"))
    return channels


def notify(
    summary: BriefRunSummary,
    config: BriefingConfig,
    *,
    sender_fn: SenderFn | None = None,
) -> list[str]:
    """Send ``summary`` on configured channels when ``notify_on`` matches the
    status. Returns the channels actually sent on. Never raises — a broken
    notification must not fail the brief."""
    if not should_notify(config.notify_on, summary.status):
        return []
    message = format_summary(summary)
    send = sender_fn or _default_send
    sent: list[str] = []
    for channel, target in resolve_channels(config):
        try:
            send(channel, target, message)
            sent.append(channel)
        except Exception:  # noqa: BLE001 — never let a notify failure break the run
            continue
    return sent


def _default_send(channel: str, target: str, message: str) -> None:
    if channel == "webhook":
        _post_json(target, {"text": message})
    elif channel == "telegram":
        token, _, chat = target.partition("|")
        _post_json(
            f"https://api.telegram.org/bot{token}/sendMessage",
            {"chat_id": chat, "text": message},
        )


def _post_json(url: str, payload: dict) -> None:
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    urllib.request.urlopen(request, timeout=15).close()  # noqa: S310 — config-supplied URL
