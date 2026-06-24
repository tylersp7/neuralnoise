"""Tests for the post-run notification hook.

Dispatch is injectable and env-driven, so the gating logic, message format, and
channel resolution are tested without any network or real secrets.
"""

from __future__ import annotations

import pytest

from neuralnoise.briefing.models import BriefingConfig
from neuralnoise.briefing.notify import (
    BriefRunSummary,
    format_summary,
    notify,
    resolve_channels,
    should_notify,
)


def _ok_summary(**kw) -> BriefRunSummary:
    base = dict(status="ok", item_count=8, news_count=5, email_count=3, duration_seconds=372.0,
                url="http://host/briefings/latest/output.mp3")
    base.update(kw)
    return BriefRunSummary(**base)


def test_format_ok_summary_has_vitals_and_url():
    msg = format_summary(_ok_summary())
    assert "✅" in msg
    assert "8 items" in msg and "5 news" in msg and "3 email" in msg
    assert "6:12" in msg  # 372s -> mm:ss
    assert "output.mp3" in msg


def test_format_warning_summary_lists_warnings():
    msg = format_summary(_ok_summary(status="warning", warnings=["audio: 250s vs 330s — SHORT"]))
    assert "⚠️" in msg
    assert "SHORT" in msg


def test_format_failed_summary_shows_error():
    msg = format_summary(BriefRunSummary(status="failed", error="edge-tts boom"))
    assert "❌" in msg and "FAILED" in msg and "edge-tts boom" in msg


@pytest.mark.parametrize(
    "notify_on,status,expected",
    [
        ("never", "failed", False),
        ("always", "ok", True),
        ("warning", "ok", False),
        ("warning", "warning", True),
        ("warning", "failed", True),
        ("failure", "warning", False),
        ("failure", "failed", True),
    ],
)
def test_should_notify_matrix(notify_on, status, expected):
    assert should_notify(notify_on, status) is expected


def test_resolve_channels_reads_env(monkeypatch):
    monkeypatch.setenv("NN_HOOK", "https://example.test/hook")
    monkeypatch.setenv("NN_TG_TOKEN", "tok")
    monkeypatch.setenv("NN_TG_CHAT", "123")
    config = BriefingConfig(
        id="d",
        notify_webhook_url_env="NN_HOOK",
        notify_telegram_token_env="NN_TG_TOKEN",
        notify_telegram_chat_id_env="NN_TG_CHAT",
    )
    channels = dict(resolve_channels(config))
    assert channels["webhook"] == "https://example.test/hook"
    assert channels["telegram"] == "tok|123"


def test_resolve_channels_skips_unset_env(monkeypatch):
    monkeypatch.delenv("NN_HOOK", raising=False)
    config = BriefingConfig(id="d", notify_webhook_url_env="NN_HOOK")
    assert resolve_channels(config) == []


def test_notify_dispatches_via_injected_sender(monkeypatch):
    monkeypatch.setenv("NN_HOOK", "https://example.test/hook")
    config = BriefingConfig(id="d", notify_on="always", notify_webhook_url_env="NN_HOOK")
    sent: list[tuple[str, str, str]] = []
    result = notify(_ok_summary(), config, sender_fn=lambda c, t, m: sent.append((c, t, m)))
    assert result == ["webhook"]
    assert sent[0][0] == "webhook" and "8 items" in sent[0][2]


def test_notify_silent_when_off():
    config = BriefingConfig(id="d", notify_on="never")
    calls: list = []
    assert notify(_ok_summary(), config, sender_fn=lambda *a: calls.append(a)) == []
    assert calls == []


def test_notify_swallows_sender_errors(monkeypatch):
    monkeypatch.setenv("NN_HOOK", "https://example.test/hook")
    config = BriefingConfig(id="d", notify_on="always", notify_webhook_url_env="NN_HOOK")

    def boom(channel, target, message):
        raise RuntimeError("network down")

    # a broken channel must never raise into the run path
    assert notify(_ok_summary(), config, sender_fn=boom) == []
