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
    _sanitize_for_tts,
    _split_sentences,
    VoiceError,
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


def test_sanitize_strips_citations_markdown_and_ampersand():
    out = _sanitize_for_tts("**Seltz** raised $12M [S1] for AI & search [s2].")
    # spoken citation labels and markdown emphasis are gone
    assert "[S1]" not in out and "[s2]" not in out
    assert "*" not in out
    # the literal & that edge-tts skips on becomes a spoken word
    assert "&" not in out
    assert "and" in out
    # no dangling space before the period left by stripping "[S1]"
    assert "12M for" in out


def test_split_sentences_packs_without_breaking_sentences():
    text = "One sentence here. Two follows it. Three closes things out."
    # tiny budget forces one chunk per sentence; no sentence is cut
    chunks = _split_sentences(text, max_chars=20)
    assert chunks == [
        "One sentence here.",
        "Two follows it.",
        "Three closes things out.",
    ]
    # a roomy budget packs them back into a single chunk
    assert _split_sentences(text, max_chars=200) == [text]
    # an over-long single sentence is kept intact as its own chunk
    long_one = "word " * 60
    assert _split_sentences(long_one.strip(), max_chars=20) == [long_one.strip()]


def test_long_turn_is_split_into_multiple_synth_calls(tmp_path: Path):
    # one speaker turn, many sentences > MAX_CHUNK_CHARS -> several synth calls,
    # so edge-tts never receives the whole block (the truncation trigger).
    paragraph = " ".join(f"Sentence number {n} carries enough words here." for n in range(10))
    calls: list[str] = []

    def fake_synth(text: str, voice: str) -> bytes:
        calls.append(text)
        return b"x" * (len(text) * 100)  # plausibly-sized, never "truncated"

    synthesize_script(
        Script(lines=[ScriptLine(speaker="HOST_A", paragraph=paragraph)]),
        voices={},
        out_path=tmp_path / "e.mp3",
        synth_fn=fake_synth,
        combine_fn=_combine,
    )
    assert len(calls) > 1  # the turn was chunked
    # every word survives across the chunks, in order
    assert " ".join(calls).split() == paragraph.split()


def test_retry_recovers_from_transient_empty(tmp_path: Path):
    attempts: list[int] = [0]

    def flaky_synth(text: str, voice: str) -> bytes:
        attempts[0] += 1
        return b"" if attempts[0] == 1 else b"recovered"

    out = tmp_path / "e.mp3"
    synthesize_script(
        Script(lines=[ScriptLine(speaker="HOST_A", paragraph="Hi.")]),
        voices={},
        out_path=out,
        synth_fn=flaky_synth,
        combine_fn=_combine,
    )
    assert out.read_bytes() == b"recovered"
    assert attempts[0] == 2  # first empty result was retried


def test_short_audio_is_retried(tmp_path: Path):
    # a long chunk that first comes back implausibly short (edge-tts truncation)
    # must be retried; the fuller second take wins.
    long_text = "This sentence is comfortably longer than the size-check threshold."
    takes = [b"x", b"x" * (len(long_text) * 100)]

    def synth(text: str, voice: str) -> bytes:
        return takes.pop(0)

    out = tmp_path / "e.mp3"
    synthesize_script(
        Script(lines=[ScriptLine(speaker="HOST_A", paragraph=long_text)]),
        voices={},
        out_path=out,
        synth_fn=synth,
        combine_fn=_combine,
    )
    assert out.read_bytes() == b"x" * (len(long_text) * 100)
    assert not takes  # both takes consumed -> the short one triggered a retry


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


@pytest.fixture(autouse=True)
def waits(monkeypatch) -> list[float]:
    """The pauses between tries, taken without waiting."""
    taken: list[float] = []
    monkeypatch.setattr("neuralnoise.briefing.tts_edge.time.sleep", taken.append)
    return taken


def test_a_silent_service_is_given_time_to_come_back(tmp_path: Path, waits: list[float]):
    def down(text: str, voice: str) -> bytes:
        raise ConnectionError("closed")

    with pytest.raises(VoiceError, match="after 5 attempts"):
        synthesize_script(_two_lines(), {}, tmp_path / "e.mp3", synth_fn=down, combine_fn=_combine)
    assert waits == sorted(waits) and len(waits) == 4


def test_a_missing_voice_package_is_not_retried(tmp_path: Path, waits: list[float]):
    def missing(text: str, voice: str) -> bytes:
        raise ImportError("edge_tts")

    with pytest.raises(ImportError):
        synthesize_script(
            _two_lines(), {}, tmp_path / "e.mp3", synth_fn=missing, combine_fn=_combine
        )
    assert waits == []


def test_an_unfinished_recording_continues_where_it_stopped(tmp_path: Path):
    out, pieces = tmp_path / "e.mp3", tmp_path / "voice"
    asked: list[str] = []

    def stops_at_two(text: str, voice: str) -> bytes:
        asked.append(text)
        if text == "Two.":
            raise ConnectionError("closed")
        return text.encode()

    def works(text: str, voice: str) -> bytes:
        asked.append(text)
        return text.encode()

    with pytest.raises(VoiceError):
        synthesize_script(
            _two_lines(), {}, out, synth_fn=stops_at_two, combine_fn=_combine, pieces_dir=pieces
        )
    assert not out.exists()
    asked.clear()
    synthesize_script(
        _two_lines(), {}, out, synth_fn=works, combine_fn=_combine, pieces_dir=pieces
    )
    assert asked == ["Two."]
    assert out.read_bytes() == _combine([b"One.", b"Two."])
    assert not pieces.exists()


def test_saved_parts_are_kept_per_voice_and_only_when_whole(tmp_path: Path):
    text = "This sentence is comfortably longer than the size-check threshold."
    whole = {"en-A": b"a" * 5000, "en-B": b"b" * 6000, "en-C": b"c"}  # C comes out cut short

    def stop(segments: list[bytes]) -> bytes:
        raise RuntimeError("stop before the parts are cleared")

    with pytest.raises(RuntimeError, match="stop before"):
        synthesize_script(
            Script(lines=[ScriptLine(speaker=name, paragraph=text) for name in whole]),
            {name: name for name in whole},
            tmp_path / "e.mp3",
            synth_fn=lambda text, voice: whole[voice],
            combine_fn=stop,
            pieces_dir=tmp_path / "voice",
        )
    kept = {part.read_bytes() for part in (tmp_path / "voice").iterdir()}
    assert kept == {whole["en-A"], whole["en-B"]}


def _two_lines() -> Script:
    return Script(
        lines=[
            ScriptLine(speaker="HOST_A", paragraph="One."),
            ScriptLine(speaker="HOST_B", paragraph="Two."),
        ]
    )
