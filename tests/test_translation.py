"""Tests for translation preprocessing (Tranche 4, Priority 3 — pure-logic slice).

Pattern from AI-Video-Transcriber (Apache-2.0): a should_translate() gate that
normalizes language codes, plus paragraph-then-sentence chunking for long
foreign transcripts before an LLM translation pass.
"""

from __future__ import annotations

from neuralnoise.briefing.translation import (
    chunk_for_translation,
    normalize_lang,
    should_translate,
)


# --- normalize_lang / should_translate ------------------------------------

def test_normalize_lang_collapses_zh_variants():
    assert normalize_lang("zh-CN") == "zh"
    assert normalize_lang("zh-Hans") == "zh"
    assert normalize_lang("zh") == "zh"


def test_normalize_lang_strips_region():
    assert normalize_lang("en-US") == "en"
    assert normalize_lang("pt_BR") == "pt"


def test_should_translate_true_when_languages_differ():
    assert should_translate("zh", "en") is True
    assert should_translate("fr", "en") is True


def test_should_translate_false_for_same_language():
    assert should_translate("en", "en") is False
    assert should_translate("zh-cn", "zh") is False
    assert should_translate("en-US", "en") is False


def test_should_translate_false_for_unknown_source():
    assert should_translate("", "en") is False
    assert should_translate(None, "en") is False


# --- chunk_for_translation ------------------------------------------------

def test_chunk_short_text_single_chunk():
    assert chunk_for_translation("short text", max_chars=100) == ["short text"]


def test_chunk_empty_returns_empty():
    assert chunk_for_translation("   ", max_chars=100) == []


def test_chunk_splits_paragraphs_under_limit_and_preserves_content():
    paragraph = "A" * 1000
    text = "\n\n".join([paragraph] * 10)
    chunks = chunk_for_translation(text, max_chars=4000)
    assert len(chunks) >= 3
    assert all(len(chunk) <= 4000 for chunk in chunks)
    # No content lost.
    assert sum(chunk.count("A") for chunk in chunks) == 10000


def test_chunk_splits_a_long_paragraph_by_sentences():
    paragraph = " ".join(f"Sentence number {i} is here." for i in range(400))
    chunks = chunk_for_translation(paragraph, max_chars=1000)
    assert len(chunks) > 1
    assert all(len(chunk) <= 1000 for chunk in chunks)
