"""Tests for src/neuralnoise/briefing/preprocessing.py (Tranche 1, TDD-first).

Pure-logic utilities lifted/adapted from the 2026-06 repo audit:
- strip_llm_artifacts  (AI-Video-Transcriber, Apache-2.0)
- clip_at_sentence_boundary, caption_is_truncated  (summarize, MIT)
- split_into_sentences  (news-summarizer lesson)
- time_decay_weight  (condenseit, MIT)
"""

from __future__ import annotations

import math

import pytest

from neuralnoise.briefing.preprocessing import (
    caption_is_truncated,
    clip_at_sentence_boundary,
    split_into_sentences,
    strip_llm_artifacts,
    time_decay_weight,
)


# --- strip_llm_artifacts -------------------------------------------------

def test_strip_trailing_english_meta_closing():
    text = "OpenAI shipped a new model today.\n\nLet me know if you'd like more detail!"
    assert strip_llm_artifacts(text) == "OpenAI shipped a new model today."


def test_strip_multiple_trailing_meta_lines():
    text = (
        "Three things happened in markets.\n"
        "I hope this helps.\n"
        "Feel free to ask if you have any questions."
    )
    assert strip_llm_artifacts(text) == "Three things happened in markets."


def test_strip_cjk_meta_tail():
    text = "今天的新闻摘要。\n希望对你有帮助。"
    assert strip_llm_artifacts(text) == "今天的新闻摘要。"


def test_strip_leading_preamble():
    text = "Here is the summary:\nThe agents launched."
    assert strip_llm_artifacts(text) == "The agents launched."


def test_strip_preserves_content_mentioning_meta_phrase_midsentence():
    # A real sentence that happens to contain "let me know" must survive.
    text = "The CEO said employees should let me know about issues directly, per the memo."
    assert strip_llm_artifacts(text) == text


def test_strip_is_idempotent_and_trims():
    once = strip_llm_artifacts("Body.\n\nHope this helps.\n")
    assert once == "Body."
    assert strip_llm_artifacts(once) == once


# --- clip_at_sentence_boundary -------------------------------------------

def test_clip_returns_text_when_under_limit():
    assert clip_at_sentence_boundary("Short text.", 100) == "Short text."


def test_clip_at_sentence_boundary_keeps_whole_sentences():
    text = "First sentence is here. Second sentence is here. Third runs over the budget."
    out = clip_at_sentence_boundary(text, 48)
    assert out == "First sentence is here. Second sentence is here."


def test_clip_hard_cuts_when_no_late_boundary():
    # No sentence break in the back half -> hard cut at max_chars.
    text = "a" * 20 + ". " + "b" * 80
    out = clip_at_sentence_boundary(text, 60)
    assert len(out) <= 60
    # The only boundary (index ~21) is far below 50% of 60, so it must hard-cut, not clip to it.
    assert out != "a" * 20 + "."


def test_clip_handles_paragraph_break_boundary():
    text = "Para one ends here.\n\nPara two keeps going well past the limit for sure."
    out = clip_at_sentence_boundary(text, 24)
    assert out == "Para one ends here."


# --- caption_is_truncated ------------------------------------------------

def test_caption_truncated_when_too_few_words_for_duration():
    # 600s video, only 50 words -> way under 600/3 == 200.
    assert caption_is_truncated("word " * 50, duration_seconds=600) is True


def test_caption_not_truncated_when_enough_words():
    assert caption_is_truncated("word " * 300, duration_seconds=600) is False


def test_caption_short_video_never_truncated():
    # <= 180s videos are exempt (auto-caption heuristic is unreliable there).
    assert caption_is_truncated("hi", duration_seconds=120) is False


def test_caption_unknown_duration_is_false():
    assert caption_is_truncated("anything", duration_seconds=0) is False
    assert caption_is_truncated("anything", duration_seconds=None) is False


# --- split_into_sentences ------------------------------------------------

def test_split_basic():
    assert split_into_sentences("Hello world. This is fine.") == [
        "Hello world.",
        "This is fine.",
    ]


def test_split_respects_common_abbreviations():
    assert split_into_sentences("Dr. Smith went home. He slept.") == [
        "Dr. Smith went home.",
        "He slept.",
    ]


def test_split_handles_question_and_exclamation():
    assert split_into_sentences("Really? Yes! Okay then.") == [
        "Really?",
        "Yes!",
        "Okay then.",
    ]


def test_split_empty_returns_empty_list():
    assert split_into_sentences("   ") == []


# --- time_decay_weight ---------------------------------------------------

def test_decay_now_is_one():
    assert time_decay_weight(0.0, half_life_days=30.0) == pytest.approx(1.0)


def test_decay_half_life_is_half():
    assert time_decay_weight(30.0, half_life_days=30.0) == pytest.approx(0.5)


def test_decay_two_half_lives_is_quarter():
    assert time_decay_weight(60.0, half_life_days=30.0) == pytest.approx(0.25)


def test_decay_matches_exponential_formula():
    assert time_decay_weight(10.0, half_life_days=14.0) == pytest.approx(
        math.exp(-math.log(2) * 10.0 / 14.0)
    )


def test_decay_negative_age_clamped_to_one():
    assert time_decay_weight(-5.0, half_life_days=30.0) == pytest.approx(1.0)
