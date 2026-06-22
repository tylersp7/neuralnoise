from __future__ import annotations

from neuralnoise.briefing.models import BriefingCitation, BriefingItem, BriefingNote


def build_episode_citations(
    notes: list[BriefingNote],
    items: list[BriefingItem],
) -> list[BriefingCitation]:
    citations: list[BriefingCitation] = []

    for index, note in enumerate(notes, start=1):
        citations.append(
            BriefingCitation(
                label=f"N{index}",
                kind="note",
                reference_id=note.id,
                title=note.title,
                locator=f"note:{note.id}",
                snippet=_compact(note.content),
            )
        )

    for index, item in enumerate(items, start=1):
        citations.append(
            BriefingCitation(
                label=f"S{index}",
                kind="item",
                reference_id=item.id,
                title=item.title,
                locator=item.source_id,
                source_label=item.source_label,
                url=item.url,
                snippet=_compact(item.content),
            )
        )

    return citations


def citation_map(citations: list[BriefingCitation]) -> dict[tuple[str, str], BriefingCitation]:
    return {(citation.kind, citation.reference_id): citation for citation in citations}


def citation_for_note(note: BriefingNote, citations: list[BriefingCitation]) -> BriefingCitation:
    return citation_map(citations)[("note", note.id)]


def citation_for_item(item: BriefingItem, citations: list[BriefingCitation]) -> BriefingCitation:
    return citation_map(citations)[("item", item.id)]


def _compact(content: str, max_chars: int = 240) -> str:
    return " ".join(content.split())[:max_chars]
