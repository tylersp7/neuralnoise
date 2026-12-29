from __future__ import annotations

import json
import re
from pathlib import Path

from pydantic import BaseModel, Field

from neuralnoise.briefing.models import EpisodePlan


class CitationValidationResult(BaseModel):
    required_labels: list[str] = Field(default_factory=list)
    present_labels: list[str] = Field(default_factory=list)
    missing_labels: list[str] = Field(default_factory=list)
    unused_labels: list[str] = Field(default_factory=list)
    invalid_labels: list[str] = Field(default_factory=list)
    note_labels_used: list[str] = Field(default_factory=list)
    item_labels_used: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    segment_count: int = 0
    # A spoken digest covers a selection, so leaving a source out is not a failure there.
    coverage_required: bool = True

    @property
    def ok(self) -> bool:
        if self.coverage_required:
            return not self.missing_labels
        return not self.invalid_labels


def validate_rendered_script_citations(
    episode: EpisodePlan,
    script_path: Path,
) -> CitationValidationResult:
    required_labels = [citation.label for citation in episode.citations]
    label_kinds = {citation.label: citation.kind for citation in episode.citations}
    if not script_path.exists():
        return CitationValidationResult(
            required_labels=required_labels,
            missing_labels=required_labels,
        )

    raw = script_path.read_text(encoding="utf-8")
    if script_path.suffix == ".json":
        segments = _iter_segment_content(json.loads(raw))
    else:
        # Plain-text script (the edge backend writes script.txt, one
        # "[HOST_X]: ..." line per turn) — treat each non-empty line as a segment.
        segments = [line.strip() for line in raw.splitlines() if line.strip()]
    segment_text = "\n".join(segments)
    present_labels = sorted(set(re.findall(r"\[(N\d+|S\d+)\]", segment_text)))
    missing_labels = [label for label in required_labels if label not in present_labels]
    unused_labels = missing_labels[:]
    invalid_labels = [label for label in present_labels if label not in required_labels]
    note_labels_used = [label for label in present_labels if label_kinds.get(label) == "note"]
    item_labels_used = [label for label in present_labels if label_kinds.get(label) == "item"]
    warnings = _coverage_warnings(required_labels, note_labels_used, item_labels_used)

    return CitationValidationResult(
        required_labels=required_labels,
        present_labels=present_labels,
        missing_labels=missing_labels,
        unused_labels=unused_labels,
        invalid_labels=invalid_labels,
        note_labels_used=note_labels_used,
        item_labels_used=item_labels_used,
        warnings=warnings,
        segment_count=len(segments),
        coverage_required=script_path.suffix == ".json",
    )


def write_validation_report(result: CitationValidationResult, output_path: Path) -> Path:
    output_path.write_text(
        json.dumps(result.model_dump(mode="json"), indent=2),
        encoding="utf-8",
    )
    return output_path


def _iter_segment_content(script: dict) -> list[str]:
    sections = script.get("sections", {})
    content: list[str] = []
    for section in sections.values():
        for segment in section.get("segments", []):
            text = segment.get("content")
            if isinstance(text, str):
                content.append(text)
    return content


def _coverage_warnings(
    required_labels: list[str],
    note_labels_used: list[str],
    item_labels_used: list[str],
) -> list[str]:
    warnings: list[str] = []
    if required_labels and note_labels_used and not item_labels_used:
        warnings.append("Rendered script cites notes but no source items.")
    if required_labels and item_labels_used and not note_labels_used:
        warnings.append("Rendered script cites source items but no saved notes.")
    if required_labels and not note_labels_used and not item_labels_used:
        warnings.append("Rendered script does not cite any structured references.")
    return warnings
