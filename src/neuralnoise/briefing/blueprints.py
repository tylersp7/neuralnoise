"""Per-mode episode structure: typed section schemas, outline assignment, and
coverage checks.

Replaces the flat per-template prose blueprint with named sections so each mode
(digest/deep-dive/compare/study-notes/conversation) has a real, fillable shape
(deer-flow / open-notebook pattern). Phase-1 outline assignment produces an
inspectable ``episode_outline.json`` artifact before any script/TTS spend.

Also the home for item-kind classification (moved here from planner so both the
planner and coverage checks share one definition without a circular import).
"""

from __future__ import annotations

from dataclasses import dataclass

from neuralnoise.briefing.models import BriefingItem, OutlineSection


@dataclass(frozen=True)
class SectionSpec:
    slot: str
    guidance: str


# Guidance strings are kept byte-for-byte identical to the previous
# planner._template_blueprint so existing episode output is unchanged.
MODE_SECTIONS: dict[str, list[SectionSpec]] = {
    "digest": [
        SectionSpec("top_developments", "Open with the top developments."),
        SectionSpec("why_it_matters", "Explain why they matter right now."),
        SectionSpec("watchlist", "Close with a short watchlist or next-step lens."),
    ],
    "deep-dive": [
        SectionSpec("thesis", "Open with the core thesis and why it matters."),
        SectionSpec("evidence", "Walk through the strongest evidence and source-backed claims."),
        SectionSpec("tensions", "Highlight tensions, contradictions, or unresolved questions."),
        SectionSpec("implications", "Close with implications, bets, and what to watch next."),
    ],
    "compare": [
        SectionSpec("framing", "State the comparison target or framing question."),
        SectionSpec("similarities", "Lay out the strongest similarities across sources."),
        SectionSpec("differences", "Highlight differences, tradeoffs, and contradictions."),
        SectionSpec("recommendation", "End with a recommendation or decision lens."),
    ],
    "conversation": [
        SectionSpec("open", "Open with HOST_A framing the top development or question."),
        SectionSpec("implication", "Have HOST_B pull out the practical implication or listener-facing tension."),
        SectionSpec("connect", "Use alternating turns to connect email, schedule, and news context naturally."),
        SectionSpec("takeaway", "Close with a short HOST_A takeaway and one thing to watch next."),
    ],
    "study-notes": [
        SectionSpec("intro", "Introduce the topic in plain language."),
        SectionSpec("definitions", "Extract definitions, concepts, and key facts."),
        SectionSpec("takeaways", "Reinforce the highest-value takeaways."),
        SectionSpec("recap", "End with recall-friendly recap prompts."),
    ],
}


# Two-host conversational framing, adapted from hexu's daily-briefing-system.md
# + two-host-personas.md (MIT). Used for the `conversation` template.
CONVERSATION_HOST_FRAMING: list[str] = [
    "Host framing (two recurring hosts):",
    "- HOST_A is the analyst: calm, connective, frames why each item matters.",
    "- HOST_B is the curious co-host: practical, asks the listener's questions, surfaces tensions.",
    "- Alternate the hosts naturally with clear hand-offs; avoid long monologues.",
    "- Keep every claim grounded in the cited material; do not invent specifics.",
    "Privacy and tone:",
    "- Do not quote sensitive email or calendar content verbatim; summarize it.",
    "- Name senders and attendees sparingly, only when it adds value.",
    "- Keep a warm, concise, conversational pace suited to audio.",
]


def conversation_host_framing() -> list[str]:
    return list(CONVERSATION_HOST_FRAMING)


def mode_sections(template: str) -> list[SectionSpec]:
    return MODE_SECTIONS.get(template, MODE_SECTIONS["digest"])


def blueprint_steps(template: str) -> list[str]:
    """The prose blueprint (one guidance line per section) for a mode."""
    return [section.guidance for section in mode_sections(template)]


def assign_items_to_sections(
    template: str,
    items: list[BriefingItem],
) -> list[OutlineSection]:
    """Phase-1 outline: distribute selected items across the mode's sections.

    Round-robin in selection order so every section gets coverage and each item
    is assigned exactly once (no item is dropped or duplicated).
    """
    sections = mode_sections(template)
    outline = [
        OutlineSection(slot=section.slot, guidance=section.guidance)
        for section in sections
    ]
    if not sections:
        return outline
    for index, item in enumerate(items):
        outline[index % len(sections)].item_ids.append(item.id)
    return outline


def coverage_gaps(
    template: str,
    selected_items: list[BriefingItem],
    available_items: list[BriefingItem],
) -> list[str]:
    """Flag mode-relevant context that was available but didn't make the cut.

    Currently: time-sensitive personal context (calendar/tasks) that exists in
    the day's pool but isn't represented in a digest/conversation episode.
    """
    gaps: list[str] = []
    if template not in {"digest", "conversation"}:
        return gaps

    selected_kinds = {item_kind(item) for item in selected_items}
    available_kinds = {item_kind(item) for item in available_items}
    for kind, label in (("calendar", "today's calendar"), ("tasks", "open tasks")):
        if kind in available_kinds and kind not in selected_kinds:
            gaps.append(f"{label} were available but not included in this {template} episode")
    return gaps


_PERSONAL_KINDS = ("calendar", "tasks")


def fuse_personal_context(
    template: str,
    selected: list[BriefingItem],
    available: list[BriefingItem],
    max_items: int,
) -> list[BriefingItem]:
    """Guarantee today's calendar/tasks appear in a digest/conversation episode.

    Opt-in calendar/task fusion (Priority 2): for each personal kind that's
    available but missing from the selection, include its top-scored item —
    appending if under ``max_items``, otherwise displacing the lowest-scored
    non-personal item. No-op for other templates or when already represented.
    """
    if template not in {"digest", "conversation"}:
        return selected

    result = list(selected)
    chosen_ids = {item.id for item in result}
    present_kinds = {item_kind(item) for item in result}

    for kind in _PERSONAL_KINDS:
        if kind in present_kinds:
            continue
        candidates = [
            item
            for item in available
            if item_kind(item) == kind and item.id not in chosen_ids
        ]
        if not candidates:
            continue
        best = max(candidates, key=lambda item: item.score)

        if len(result) < max_items:
            result.append(best)
        else:
            displaceable = [
                item for item in result if item_kind(item) not in _PERSONAL_KINDS
            ]
            if not displaceable:
                continue
            victim = min(displaceable, key=lambda item: item.score)
            result = [item for item in result if item.id != victim.id]
            result.append(best)

        chosen_ids.add(best.id)
        present_kinds.add(kind)

    return result


def item_kind(item: BriefingItem) -> str:
    category = (item.category or "").lower()
    source = item.source_id.lower()
    source_label = item.source_label.lower()

    if category in {"email"} or "gmail" in source or "email" in source or "mail" in source_label:
        return "email"
    if category in {"calendar"} or "calendar" in source or "calendar" in source_label:
        return "calendar"
    if category in {"tasks"} or "task" in source or "task" in source_label:
        return "tasks"
    if category in {"news", "releases", "watch"}:
        return "news"
    if category in {"document"} or "document" in source:
        return "document"
    if category in {"transcript"} or "transcript" in source:
        return "transcript"
    if category in {"media"} or "voice" in source or "media" in source:
        return "media"
    if category in {"youtube"} or "youtube" in source:
        return "youtube"
    if category in {"manual"} or "manual" in source:
        return "manual"
    return "other"


def kind_rank(kind: str, ordered_kinds: list[str]) -> int:
    try:
        return len(ordered_kinds) - ordered_kinds.index(kind)
    except ValueError:
        return 0
