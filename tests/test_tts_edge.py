"""Tests for the edge-tts script synthesizer (Tranche 5).

edge-tts (free, keyless, local-ish) is pure TTS, so this synthesizes a
structured Script -> audio with per-line fail-loud (deer-flow pattern: a
partial/silent episode is worse than a clear error). The actual edge-tts call
and pydub concat are injectable, so the orchestration is fully tested without
network or ffmpeg.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from neuralnoise.briefing.script import Script, ScriptLine
from neuralnoise.briefing.tts_edge import (
    DEFAULT_VOICES,
    synthesize_dialogue_text,
    synthesize_script,
)


def _script() -> Script:
    return Script(
        title="t",
        lines=[
            ScriptLine(speaker="HOST_A", paragraph="Hello there."),
            ScriptLine(speaker="HOST_B", paragraph="Hi back."),
        ],
    )


def _combine(segments: list[bytes]) -> bytes:
    return b"||".join(segments)


def test_synthesize_orders_lines_and_maps_voices(tmp_path: Path):
    calls: list[tuple[str, str]] = []

    def fake_synth(text: str, voice: str) -> bytes:
        calls.append((text, voice))
        return f"audio:{text}".encode()

    out = tmp_path / "ep.mp3"
    result = synthesize_script(
        _script(),
        voices={"HOST_A": "voiceA", "HOST_B": "voiceB"},
        out_path=out,
        synth_fn=fake_synth,
        combine_fn=_combine,
    )
    assert result == out
    assert out.read_bytes() == b"audio:Hello there.||audio:Hi back."
    # order preserved, correct voice per speaker
    assert calls == [("Hello there.", "voiceA"), ("Hi back.", "voiceB")]


def test_unmapped_speaker_uses_default_voice(tmp_path: Path):
    seen: list[str] = []

    def fake_synth(text: str, voice: str) -> bytes:
        seen.append(voice)
        return b"x"

    synthesize_script(
        Script(lines=[ScriptLine(speaker="Mystery", paragraph="Hi.")]),
        voices={},
        out_path=tmp_path / "e.mp3",
        synth_fn=fake_synth,
        combine_fn=_combine,
        default_voice="fallback-voice",
    )
    assert seen == ["fallback-voice"]


def test_fail_loud_on_synth_error_and_no_file_written(tmp_path: Path):
    def fake_synth(text: str, voice: str) -> bytes:
        if "Hi back" in text:
            raise RuntimeError("boom")
        return b"ok"

    out = tmp_path / "ep.mp3"
    with pytest.raises(RuntimeError, match="line 2"):
        synthesize_script(
            _script(),
            voices={},
            out_path=out,
            synth_fn=fake_synth,
            combine_fn=_combine,
        )
    assert not out.exists()  # no partial/silent episode


def test_empty_audio_is_failure(tmp_path: Path):
    with pytest.raises(RuntimeError, match="empty audio"):
        synthesize_script(
            Script(lines=[ScriptLine(speaker="HOST_A", paragraph="Hi.")]),
            voices={},
            out_path=tmp_path / "e.mp3",
            synth_fn=lambda text, voice: b"",
            combine_fn=_combine,
        )


def test_no_lines_raises(tmp_path: Path):
    with pytest.raises(RuntimeError, match="no lines"):
        synthesize_script(
            Script(lines=[]),
            voices={},
            out_path=tmp_path / "e.mp3",
            synth_fn=lambda text, voice: b"x",
            combine_fn=_combine,
        )


def test_synthesize_dialogue_text_parses_then_synthesizes(tmp_path: Path):
    def fake_synth(text: str, voice: str) -> bytes:
        return f"[{voice}]{text}".encode()

    out = synthesize_dialogue_text(
        "[HOST_A]: One.\n[HOST_B]: Two.",
        out_path=tmp_path / "d.mp3",
        synth_fn=fake_synth,
        combine_fn=_combine,
    )
    data = out.read_bytes().decode()
    # default voices applied for HOST_A / HOST_B
    assert DEFAULT_VOICES["HOST_A"] in data
    assert DEFAULT_VOICES["HOST_B"] in data
    assert "One." in data and "Two." in data
