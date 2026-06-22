"""Translation preprocessing for foreign-language transcripts/sources.

Pure-logic slice of Tranche 4 (Priority 3), adapted from AI-Video-Transcriber
(Apache-2.0): a ``should_translate`` gate that normalizes language codes and a
paragraph-then-sentence chunker that keeps each chunk under a character budget
before an LLM translation pass. The actual LLM call and ingest wiring build on
these primitives.
"""

from __future__ import annotations

import re

from neuralnoise.briefing.preprocessing import split_into_sentences

__all__ = ["normalize_lang", "should_translate", "chunk_for_translation"]

_PARAGRAPH = re.compile(r"\n\s*\n")


def normalize_lang(code: str) -> str:
    """Normalize a BCP-47-ish code to a base language.

    Collapses every Chinese variant (zh-CN / zh-Hans / ...) to ``zh`` and
    strips the region from everything else (en-US -> en, pt_BR -> pt).
    """
    cleaned = code.strip().lower().replace("_", "-")
    if cleaned.startswith("zh"):
        return "zh"
    return cleaned.split("-")[0]


def should_translate(source_lang: str | None, target_lang: str = "en") -> bool:
    """True when ``source_lang`` is known and differs from ``target_lang``."""
    if not source_lang:
        return False
    return normalize_lang(source_lang) != normalize_lang(target_lang)


def chunk_for_translation(text: str, max_chars: int = 4000) -> list[str]:
    """Chunk ``text`` for translation: paragraph-first, then sentence-fallback
    for over-long paragraphs, packing units up to ``max_chars`` per chunk."""
    text = text.strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    units: list[str] = []
    for paragraph in _PARAGRAPH.split(text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) <= max_chars:
            units.append(paragraph)
        else:
            units.extend(split_into_sentences(paragraph) or [paragraph])

    chunks: list[str] = []
    current = ""
    for unit in units:
        if current and len(current) + len(unit) + 2 > max_chars:
            chunks.append(current)
            current = unit
        else:
            current = f"{current}\n\n{unit}" if current else unit
    if current:
        chunks.append(current)
    return chunks
