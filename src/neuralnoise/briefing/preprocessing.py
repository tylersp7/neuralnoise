"""Pure-logic preprocessing utilities for the briefing layer.

Adapted from the 2026-06 external repo audit (see docs/research/):
- ``strip_llm_artifacts``      — AI-Video-Transcriber (Apache-2.0)
- ``clip_at_sentence_boundary``/``caption_is_truncated`` — summarize (MIT)
- ``split_into_sentences``     — news-summarizer lesson
- ``time_decay_weight``        — condenseit (MIT)

Everything here is a side-effect-free function so it can be unit-tested in
isolation (see tests/test_preprocessing.py).
"""

from __future__ import annotations

import re

__all__ = [
    "strip_llm_artifacts",
    "clip_at_sentence_boundary",
    "caption_is_truncated",
    "split_into_sentences",
    "time_decay_weight",
]


# --- strip_llm_artifacts -------------------------------------------------

# A leading "Here is the summary:" / "Sure, ...:" style preamble line.
_PREAMBLE = re.compile(
    r"(?i)^(here(?:'s| is)|sure|certainly|of course)\b.*[:：]\s*$"
)

# A meta closing line. Anchored at the start of the (stripped) line so a real
# sentence that merely *contains* "let me know" mid-clause is preserved.
_META_CLOSER = re.compile(
    r"(?i)^("
    r"let me know|feel free|i hope (?:this|that)|hope (?:this|it) helps|"
    r"if you (?:need|have any)|please let me know|"
    r"如需|如有需要|希望对你|请告诉我|如果(?:您)?需要"
    r")"
)


def strip_llm_artifacts(text: str) -> str:
    """Remove a leading meta-preamble and trailing meta-closing lines.

    Conservative: only drops the *first* line if it is a preamble, and only
    drops trailing lines (skipping blanks) while they look like meta closers.
    Body content is never touched.
    """
    lines = text.splitlines()

    start = 0
    while start < len(lines) and not lines[start].strip():
        start += 1
    if start < len(lines) and _PREAMBLE.match(lines[start].strip()):
        start += 1

    end = len(lines)
    while end > start:
        last = end - 1
        while last >= start and not lines[last].strip():
            last -= 1
        if last < start:
            break
        if _META_CLOSER.match(lines[last].strip()):
            end = last
        else:
            break

    return "\n".join(lines[start:end]).strip()


# --- clip_at_sentence_boundary -------------------------------------------

# (separator, characters to keep relative to the match index)
_SENTENCE_SEPS: tuple[tuple[str, int], ...] = (
    (". ", 1),
    ("! ", 1),
    ("? ", 1),
    ("。", 1),
    ("！", 1),
    ("？", 1),
    ("\n\n", 0),
)


def clip_at_sentence_boundary(text: str, max_chars: int) -> str:
    """Clip ``text`` to ``max_chars``, preferring a sentence/paragraph break.

    If the latest boundary in the window is past the halfway point we clip
    there (keeping whole sentences); otherwise we hard-cut at ``max_chars``
    rather than throw away more than half the budget.
    """
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text

    window = text[:max_chars]
    best = -1
    for sep, keep in _SENTENCE_SEPS:
        idx = window.rfind(sep)
        if idx != -1:
            best = max(best, idx + keep)

    if best >= max_chars * 0.5:
        return text[:best].strip()
    return window.strip()


# --- caption_is_truncated ------------------------------------------------

def caption_is_truncated(text: str, duration_seconds: float | None) -> bool:
    """Heuristic: an auto-caption is likely truncated if it has far fewer
    words than the runtime implies. Only applied to videos > 3 minutes, where
    the heuristic is reliable. Unknown duration -> ``False``.
    """
    if not duration_seconds or duration_seconds <= 180:
        return False
    words = len(text.split())
    return words < duration_seconds / 3


# --- split_into_sentences ------------------------------------------------

_ABBREVIATIONS = {
    "dr", "mr", "mrs", "ms", "prof", "sr", "jr", "st", "vs",
    "etc", "inc", "ltd", "co", "no", "fig", "approx",
}
_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+")
_TRAILING_WORD = re.compile(r"(\w+)\.$")


def split_into_sentences(text: str) -> list[str]:
    """Split into sentences without breaking on common abbreviations.

    Preferable to a naive ``". "`` split for turning dense summaries into
    scannable bullets in ``content.md``.
    """
    text = text.strip()
    if not text:
        return []

    parts = _SENTENCE_BOUNDARY.split(text)
    merged: list[str] = []
    for part in parts:
        if merged:
            match = _TRAILING_WORD.search(merged[-1])
            if match and match.group(1).lower() in _ABBREVIATIONS:
                merged[-1] = f"{merged[-1]} {part}"
                continue
        merged.append(part)

    return [sentence.strip() for sentence in merged if sentence.strip()]


# --- time_decay_weight ---------------------------------------------------

def time_decay_weight(age_days: float, half_life_days: float = 30.0) -> float:
    """Exponential recency weight in (0, 1].

    ``weight(0) == 1`` and ``weight(half_life) == 0.5``. Negative ages
    (clock skew / future timestamps) clamp to 1.0.
    """
    if half_life_days <= 0:
        return 1.0
    age = max(0.0, age_days)
    return 2.0 ** (-(age / half_life_days))
