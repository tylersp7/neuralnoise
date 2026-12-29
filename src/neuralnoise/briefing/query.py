from __future__ import annotations

import os
import re
from dataclasses import dataclass

from openai import OpenAI

from neuralnoise.briefing.models import DEFAULT_TEXT_MODEL
from neuralnoise.briefing.citations import build_episode_citations, citation_for_item, citation_for_note
from neuralnoise.briefing.models import BriefingItem, BriefingNote
from neuralnoise.briefing.preprocessing import strip_llm_artifacts


@dataclass
class ContextHit:
    kind: str
    id: str
    title: str
    score: float
    citation: str
    snippet: str
    content: str


def search_briefing_context(
    question: str,
    items: list[BriefingItem],
    notes: list[BriefingNote],
    limit: int = 6,
) -> list[ContextHit]:
    query_tokens = _tokens(question)
    hits: list[ContextHit] = []
    citations = build_episode_citations(notes, items)

    for note in notes:
        score = _score_text(query_tokens, note.title, note.content)
        if score <= 0:
            continue
        citation = citation_for_note(note, citations)
        hits.append(
            ContextHit(
                kind="note",
                id=note.id,
                title=note.title,
                score=score + 1.5,
                citation=f"[{citation.label}]",
                snippet=_snippet(note.content, query_tokens),
                content=note.content,
            )
        )

    for item in items:
        score = _score_text(query_tokens, item.title, item.content)
        if score <= 0:
            continue
        citation = citation_for_item(item, citations)
        citation_label = f"[{citation.label}]"
        if citation.url:
            citation_label = f"{citation_label} {citation.source_label} | {citation.title} | {citation.url}"
        elif citation.source_label:
            citation_label = f"{citation_label} {citation.source_label} | {citation.title}"
        hits.append(
            ContextHit(
                kind="item",
                id=item.id,
                title=item.title,
                score=score,
                citation=citation_label,
                snippet=_snippet(item.content, query_tokens),
                content=item.content,
            )
        )

    return sorted(hits, key=lambda hit: hit.score, reverse=True)[:limit]


def render_context_report(question: str, hits: list[ContextHit]) -> str:
    lines = [f"Question: {question}", ""]
    if not hits:
        lines.append("No relevant notes or source items were found.")
        return "\n".join(lines)

    for index, hit in enumerate(hits, start=1):
        lines.extend(
            [
                f"{index}. [{hit.kind}] {hit.title}",
                f"   Citation: {hit.citation}",
                f"   Score: {hit.score:.2f}",
                f"   Snippet: {hit.snippet}",
            ]
        )
    return "\n".join(lines)


def synthesize_answer(
    question: str,
    hits: list[ContextHit],
    model: str = DEFAULT_TEXT_MODEL,
) -> str:
    if not hits:
        return "No relevant notes or source items were found."

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("Missing OPENAI_API_KEY for synthesis.")

    client = OpenAI(api_key=api_key)
    prompt = _render_synthesis_prompt(question, hits)
    response = client.responses.create(
        model=model,
        input=prompt,
    )
    return strip_llm_artifacts(response.output_text)


def _render_synthesis_prompt(question: str, hits: list[ContextHit]) -> str:
    lines = [
        "Answer the question using only the provided context.",
        "Be concise and grounded.",
        "Do not repeat sentences and avoid generic filler or industry commentary.",
        "Cite claims inline using the provided citation labels.",
        "If the context is insufficient, say so plainly.",
        "",
        f"Question: {question}",
        "",
        "Context:",
        "",
    ]
    for index, hit in enumerate(hits, start=1):
        lines.extend(
            [
                f"[{index}] kind={hit.kind}",
                f"title={hit.title}",
                f"citation={hit.citation}",
                hit.content,
                "",
            ]
        )
    return "\n".join(lines)


def _score_text(query_tokens: set[str], title: str, content: str) -> float:
    if not query_tokens:
        return 0.0
    title_tokens = _tokens(title)
    body_tokens = _tokens(content)
    title_overlap = len(query_tokens & title_tokens)
    body_overlap = len(query_tokens & body_tokens)
    return (title_overlap * 3.0) + body_overlap


def _tokens(value: str) -> set[str]:
    normalized: set[str] = set()
    for token in re.findall(r"[a-z0-9]+", value.lower()):
        if len(token) < 3:
            continue
        normalized.add(token)
        if token.endswith("s") and len(token) >= 5:
            normalized.add(token[:-1])
    return normalized


def _snippet(content: str, query_tokens: set[str], max_chars: int = 220) -> str:
    compact = " ".join(content.split())
    if not compact:
        return ""
    if not query_tokens:
        return compact[:max_chars]

    lower = compact.lower()
    positions = [lower.find(token) for token in query_tokens if lower.find(token) != -1]
    if not positions:
        return compact[:max_chars]

    start = max(0, min(positions) - 60)
    end = min(len(compact), start + max_chars)
    snippet = compact[start:end]
    if start > 0:
        snippet = "..." + snippet
    if end < len(compact):
        snippet += "..."
    return snippet
