"""Translation preprocessing for foreign-language transcripts/sources.

Pure-logic slice of Tranche 4 (Priority 3), adapted from AI-Video-Transcriber
(Apache-2.0): a ``should_translate`` gate that normalizes language codes and a
paragraph-then-sentence chunker that keeps each chunk under a character budget
before an LLM translation pass. The actual LLM call and ingest wiring build on
these primitives.
"""

from __future__ import annotations

import re

from neuralnoise.briefing.models import DEFAULT_TEXT_MODEL
from neuralnoise.briefing.preprocessing import split_into_sentences, strip_llm_artifacts

__all__ = [
    "normalize_lang",
    "should_translate",
    "chunk_for_translation",
    "translate_text",
]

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


def _translation_prompt(
    chunk: str, source_lang: str, target_lang: str, part: int, total: int
) -> str:
    position = f" (part {part} of {total})" if total > 1 else ""
    return (
        f"Translate the following text from {source_lang} into {target_lang}{position}.\n"
        "Preserve Markdown, proper nouns, and named entities in their original form. "
        "Do not add preamble, notes, or commentary — output only the translation.\n\n"
        f"{chunk}"
    )


def translate_text(
    text: str,
    source_lang: str | None,
    target_lang: str = "en",
    *,
    client: object | None = None,
    model: str = DEFAULT_TEXT_MODEL,
    max_chars: int = 4000,
) -> str:
    """Translate ``text`` to ``target_lang`` via chunked LLM calls.

    Returns the original text unchanged when translation isn't needed
    (``should_translate`` is False). ``client`` is an OpenAI-style client
    exposing ``responses.create(model=..., input=...) -> obj.output_text``;
    injected for tests, lazily constructed otherwise.
    """
    if not should_translate(source_lang, target_lang):
        return text

    chunks = chunk_for_translation(text, max_chars=max_chars)
    if not chunks:
        return text

    if client is None:
        from openai import OpenAI

        client = OpenAI()

    translated: list[str] = []
    for index, chunk in enumerate(chunks, start=1):
        prompt = _translation_prompt(
            chunk, source_lang or "", target_lang, index, len(chunks)
        )
        response = client.responses.create(model=model, input=prompt)
        translated.append(strip_llm_artifacts(response.output_text))
    return "\n\n".join(translated)
