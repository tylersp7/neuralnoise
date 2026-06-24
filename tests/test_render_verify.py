"""Tests for post-render audio integrity checks.

The duration check and transcript diff are pure + injectable (no ffprobe/whisper
needed), so the "did the audio drop content" logic is exercised directly.
"""

from __future__ import annotations

import pytest

from neuralnoise.briefing.render_verify import (
    check_audio_completeness,
    diff_script_vs_transcript,
    expected_speech_seconds,
    spoken_word_count,
)

SCRIPT = (
    "[HOST_A]: First up, the markets rallied today on strong earnings [S1].\n"
    "[HOST_B]: And what about the tech sector specifically [S2]?\n"
)


def test_spoken_word_count_strips_markers_and_citations():
    # 16 narrated words across the two turns; HOST_A/HOST_B/S1/S2 are NOT counted
    # turn 1: "First up the markets rallied today on strong earnings" = 9
    # turn 2: "And what about the tech sector specifically" = 7
    assert spoken_word_count(SCRIPT) == 16


def test_expected_speech_seconds_scales_with_words():
    assert expected_speech_seconds(150, wpm=150.0) == pytest.approx(60.0)
    assert expected_speech_seconds(0) == 0.0
    with pytest.raises(ValueError):
        expected_speech_seconds(100, wpm=0)


def test_check_flags_short_audio_as_drop():
    # 150 words ~= 60s expected; only 30s of audio -> 50% -> SHORT
    script = "word " * 150
    check = check_audio_completeness(
        script, "x.mp3", min_ratio=0.9, probe_fn=lambda _p: 30.0
    )
    assert check.ok is False
    assert check.ratio == pytest.approx(0.5, abs=0.05)
    assert "SHORT" in check.summary


def test_check_passes_full_length_audio():
    script = "word " * 150
    check = check_audio_completeness(
        script, "x.mp3", min_ratio=0.9, probe_fn=lambda _p: 58.0
    )
    assert check.ok is True
    assert check.ratio == pytest.approx(0.967, abs=0.01)


def test_check_unmeasurable_duration_is_non_blocking():
    # no ffprobe -> ratio None, ok True (never fail the brief on a missing tool)
    check = check_audio_completeness("word " * 50, "x.mp3", probe_fn=lambda _p: None)
    assert check.ok is True
    assert check.measured is False
    assert "unmeasurable" in check.summary


def test_diff_surfaces_the_dropped_run():
    script = (
        "[HOST_A]: First up Seltz a startup raised twelve million in seed funding. "
        "This backing shows strong investor interest in the space."
    )
    # the audio transcript is missing the entire first sentence
    transcript = "This backing shows strong investor interest in the space."
    diff = diff_script_vs_transcript(script, transcript, min_run=4)
    assert diff.gap > 0
    assert any("seltz" in run and "seed funding" in run for run in diff.missing_runs)


def test_diff_clean_render_has_no_missing_runs():
    script = "[HOST_A]: The quarterly numbers beat expectations across every division."
    transcript = "The quarterly numbers beat expectations across every division."
    diff = diff_script_vs_transcript(script, transcript)
    assert diff.missing_runs == []
    assert diff.gap == 0
