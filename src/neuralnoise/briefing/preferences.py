"""Preference-learning ranker for the briefing layer.

Pattern adapted from condenseit (MIT): build a transparent, additive taste
profile from explicit star ratings plus implicit engagement signals, weight
every rating by exponential time-decay so recent taste dominates, and expose
each signal's contribution as a ``score_breakdown`` rather than a black box.

Pure functions over plain data so the scoring math is unit-testable without a
database (see tests/test_preferences.py). The SQLite/CLI plumbing lives in
storage.py / cli.py and feeds ``Rating`` objects in here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from neuralnoise.briefing.models import BriefingItem
from neuralnoise.briefing.preprocessing import time_decay_weight

NEUTRAL = 3.0
DISLIKE_THRESHOLD = -1.0
IMPLICIT_WEIGHT = 0.5
# Virtual star values for implicit engagement signals (condenseit-style).
IMPLICIT_VALUES: dict[str, float] = {
    "read": 3.8,
    "save": 4.5,
    "replay": 4.7,
    "skip": 2.0,
    "dismiss": 1.5,
}

_STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "is", "are",
    "new", "with", "at", "by", "from", "this", "that", "as", "it", "its",
}


@dataclass
class Rating:
    item_key: str
    title: str
    source_id: str
    category: str | None
    rating: float
    signal: str  # 'explicit' | 'read' | 'skip' | 'replay' | 'save' | 'dismiss'
    created_at: datetime


@dataclass
class PreferenceProfile:
    term_score: dict[str, float] = field(default_factory=dict)
    source_mean: dict[str, float] = field(default_factory=dict)
    category_mean: dict[str, float] = field(default_factory=dict)
    disliked_keywords: set[str] = field(default_factory=set)
    total_weight: float = 0.0
    rating_count: int = 0

    def is_ready(self, min_ratings: int) -> bool:
        return self.rating_count >= min_ratings


def build_profile(
    ratings: list[Rating],
    *,
    half_life_days: float = 30.0,
    now: datetime | None = None,
) -> PreferenceProfile:
    now = now or datetime.now(timezone.utc)
    src: dict[str, list[float]] = {}
    cat: dict[str, list[float]] = {}
    term: dict[str, list[float]] = {}

    total_w = 0.0
    for rating in ratings:
        value = _effective_value(rating)
        age_days = (now - _as_aware(rating.created_at)).total_seconds() / 86400.0
        weight = time_decay_weight(age_days, half_life_days)
        if rating.signal != "explicit":
            weight *= IMPLICIT_WEIGHT
        if weight <= 0:
            continue
        total_w += weight
        _accumulate(src, rating.source_id, value, weight)
        if rating.category:
            _accumulate(cat, rating.category, value, weight)
        sentiment = value - NEUTRAL
        for token in _tokens(rating.title):
            entry = term.setdefault(token, [0.0, 0.0])
            entry[0] += sentiment * weight
            entry[1] += weight

    term_score = {k: v[0] / v[1] for k, v in term.items() if v[1] > 0}
    return PreferenceProfile(
        term_score=term_score,
        source_mean={k: v[0] / v[1] for k, v in src.items() if v[1] > 0},
        category_mean={k: v[0] / v[1] for k, v in cat.items() if v[1] > 0},
        disliked_keywords={k for k, s in term_score.items() if s <= DISLIKE_THRESHOLD},
        total_weight=total_w,
        rating_count=len(ratings),
    )


def apply_preferences(
    item: BriefingItem,
    profile: PreferenceProfile,
    *,
    term_weight: float = 0.5,
    source_weight: float = 1.0,
    category_weight: float = 0.5,
) -> tuple[float, dict[str, float], list[str]]:
    """Return ``(score_delta, breakdown, reasons)`` for one item.

    ``breakdown`` sums to ``score_delta`` (disliked-keyword hits are surfaced
    as a reason but already counted inside the term-affinity signal, so they
    are not double-charged).
    """
    breakdown: dict[str, float] = {}
    reasons: list[str] = []
    delta = 0.0
    if profile.rating_count == 0:
        return 0.0, breakdown, reasons

    tokens = _tokens(f"{item.title} {item.content[:500]}")

    matched = [profile.term_score[t] for t in tokens if t in profile.term_score]
    if matched:
        term_delta = term_weight * (sum(matched) / len(matched))
        if term_delta:
            delta += term_delta
            breakdown["preference_terms"] = term_delta
            reasons.append(f"preference: term affinity {term_delta:+.2f}")

    if item.source_id in profile.source_mean:
        source_delta = source_weight * (profile.source_mean[item.source_id] - NEUTRAL)
        if source_delta:
            delta += source_delta
            breakdown["preference_source"] = source_delta
            reasons.append(f"preference: source history {source_delta:+.2f}")

    if item.category and item.category in profile.category_mean:
        category_delta = category_weight * (
            profile.category_mean[item.category] - NEUTRAL
        )
        if category_delta:
            delta += category_delta
            breakdown["preference_category"] = category_delta
            reasons.append(f"preference: category history {category_delta:+.2f}")

    hits = sorted(t for t in tokens if t in profile.disliked_keywords)
    if hits:
        reasons.append(f"preference: disliked keyword(s): {', '.join(hits)}")

    return delta, breakdown, reasons


def _effective_value(rating: Rating) -> float:
    if rating.signal == "explicit":
        return float(rating.rating)
    return IMPLICIT_VALUES.get(rating.signal, NEUTRAL)


def _accumulate(store: dict[str, list[float]], key: str, value: float, weight: float) -> None:
    entry = store.setdefault(key, [0.0, 0.0])
    entry[0] += value * weight
    entry[1] += weight


def _as_aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _tokens(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9]+", text.lower())
        if len(token) >= 3 and token not in _STOPWORDS
    }
