from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class EpisodeAuditRow(BaseModel):
    episode: str
    title: str
    status: str
    citations: int
    notes: int
    items: int
    missing: int
    unused: int
    ingest_status: str = "unknown"
    ingest_seconds: float | None = None
    warnings: list[str] = Field(default_factory=list)


class EpisodeHistoryRow(BaseModel):
    episode: str
    created_at: str
    status: str
    citations: int
    missing: int
    ingest_status: str = "unknown"
    ingest_seconds: float | None = None
    warnings: list[str] = Field(default_factory=list)


def latest_episode_dir(output_dir: Path) -> Path | None:
    if not output_dir.exists():
        return None
    episode_dirs = [path for path in output_dir.iterdir() if path.is_dir()]
    if not episode_dirs:
        return None
    return max(episode_dirs, key=lambda path: (path.stat().st_mtime, path.name))


def recent_episode_dirs(output_dir: Path, limit: int = 10) -> list[Path]:
    if not output_dir.exists():
        return []
    episode_dirs = [path for path in output_dir.iterdir() if path.is_dir()]
    return sorted(
        episode_dirs,
        key=lambda path: (path.stat().st_mtime, path.name),
        reverse=True,
    )[:limit]


def render_audit_summary(episode_dir: Path) -> str:
    manifest = _read_json(episode_dir / "manifest.json")
    validation = _read_json_optional(episode_dir / "render_validation.json")
    ingest_report = _read_json_optional(episode_dir / "ingest_report.json")

    if manifest is None:
        return f"Audit failed: missing manifest.json in {episode_dir}"

    citations = manifest.get("citations", [])
    note_citations = [citation for citation in citations if citation.get("kind") == "note"]
    item_citations = [citation for citation in citations if citation.get("kind") == "item"]

    lines = [
        f"Episode: {episode_dir.name}",
        f"Title: {manifest.get('title', 'Unknown')}",
        f"Citations: {len(citations)} total ({len(note_citations)} notes, {len(item_citations)} source items)",
    ]

    if ingest_report is not None:
        source_reports = ingest_report.get("source_reports", [])
        failures = [
            report for report in source_reports if isinstance(report, dict) and report.get("error")
        ]
        cached = [
            report for report in source_reports if isinstance(report, dict) and report.get("cached")
        ]
        lines.append(
            "Ingest: "
            + f"{len(source_reports)} sources in {float(ingest_report.get('total_duration_seconds', 0.0)):.2f}s"
            + f" ({len(cached)} cached, {len(failures)} failed)"
        )
        for report in source_reports:
            if not isinstance(report, dict):
                continue
            status = "failed" if report.get("error") else "ok"
            if report.get("cached"):
                status += ", cached"
            detail = (
                f"error={report['error']}"
                if report.get("error")
                else f"items={report.get('item_count', 0)}"
            )
            lines.append(
                "- "
                + f"{report.get('source_id', '?')} ({report.get('source_type', '?')}): "
                + f"{status}, {detail}, {float(report.get('duration_seconds', 0.0)):.2f}s"
            )

    if validation is None:
        lines.append("Render validation: Not available")
        return "\n".join(lines)

    missing = validation.get("missing_labels", [])
    present = validation.get("present_labels", [])
    unused = validation.get("unused_labels", [])
    note_used = validation.get("note_labels_used", [])
    item_used = validation.get("item_labels_used", [])
    warnings = validation.get("warnings", [])

    lines.extend(
        [
            f"Render validation: {'Passed' if validation_ok(validation, episode_dir) else 'Failed'}",
            f"Present labels: {', '.join(f'[{label}]' for label in present) or 'None'}",
            f"Missing labels: {', '.join(f'[{label}]' for label in missing) or 'None'}",
            f"Unused labels: {', '.join(f'[{label}]' for label in unused) or 'None'}",
            f"Used note labels: {', '.join(f'[{label}]' for label in note_used) or 'None'}",
            f"Used source item labels: {', '.join(f'[{label}]' for label in item_used) or 'None'}",
        ]
    )
    if warnings:
        lines.append("Warnings:")
        for warning in warnings:
            lines.append(f"- {warning}")
    return "\n".join(lines)


def validation_ok(validation: dict, episode_dir: Path) -> bool:
    """Whether a saved render_validation.json passed. Reports from before
    ``coverage_required`` are digests when the episode has a plain-text script."""
    coverage_required = validation.get(
        "coverage_required", not (episode_dir / "script.txt").exists()
    )
    return not validation.get("invalid_labels") and not (
        coverage_required and validation.get("missing_labels")
    )


def collect_episode_audit_row(episode_dir: Path) -> EpisodeAuditRow:
    manifest = _read_json(episode_dir / "manifest.json")
    ingest_report = _read_json_optional(episode_dir / "ingest_report.json")
    ingest_status, ingest_seconds = _ingest_summary(ingest_report)
    if manifest is None:
        return EpisodeAuditRow(
            episode=episode_dir.name,
            title="Unknown",
            status="missing-manifest",
            citations=0,
            notes=0,
            items=0,
            missing=0,
            unused=0,
            ingest_status=ingest_status,
            ingest_seconds=ingest_seconds,
            warnings=["missing manifest.json"],
        )

    citations = manifest.get("citations", [])
    note_citations = [citation for citation in citations if citation.get("kind") == "note"]
    item_citations = [citation for citation in citations if citation.get("kind") == "item"]
    validation = _read_json_optional(episode_dir / "render_validation.json")
    if validation is None:
        return EpisodeAuditRow(
            episode=episode_dir.name,
            title=str(manifest.get("title", "Unknown")),
            status="no-validation",
            citations=len(citations),
            notes=len(note_citations),
            items=len(item_citations),
            missing=0,
            unused=0,
            ingest_status=ingest_status,
            ingest_seconds=ingest_seconds,
            warnings=[],
        )

    missing = validation.get("missing_labels", [])
    unused = validation.get("unused_labels", [])
    warnings = validation.get("warnings", [])
    return EpisodeAuditRow(
        episode=episode_dir.name,
        title=str(manifest.get("title", "Unknown")),
        status="passed" if validation_ok(validation, episode_dir) else "failed",
        citations=len(citations),
        notes=len(note_citations),
        items=len(item_citations),
        missing=len(missing),
        unused=len(unused),
        ingest_status=ingest_status,
        ingest_seconds=ingest_seconds,
        warnings=[str(warning) for warning in warnings],
    )


def render_audit_index(episode_dirs: list[Path]) -> str:
    if not episode_dirs:
        return "No briefing episodes found."

    rows = [collect_episode_audit_row(path) for path in episode_dirs]
    headers = [
        "Episode",
        "Status",
        "Fetch",
        "Sec",
        "Cit",
        "N",
        "S",
        "Missing",
        "Unused",
        "Warnings",
    ]
    table_rows = [
        [
            row.episode,
            row.status,
            row.ingest_status,
            f"{row.ingest_seconds:.1f}" if row.ingest_seconds is not None else "n/a",
            str(row.citations),
            str(row.notes),
            str(row.items),
            str(row.missing),
            str(row.unused),
            "; ".join(row.warnings) if row.warnings else "-",
        ]
        for row in rows
    ]
    widths = [
        max(len(header), *(len(record[index]) for record in table_rows))
        for index, header in enumerate(headers)
    ]
    header_line = "  ".join(
        header.ljust(widths[index]) for index, header in enumerate(headers)
    )
    separator_line = "  ".join("-" * widths[index] for index in range(len(headers)))
    body_lines = [
        "  ".join(value.ljust(widths[index]) for index, value in enumerate(record))
        for record in table_rows
    ]
    return "\n".join([header_line, separator_line, *body_lines])


def collect_history_row(
    episode_name: str,
    created_at: str,
    episode_dir: Path,
) -> EpisodeHistoryRow:
    audit = collect_episode_audit_row(episode_dir)
    return EpisodeHistoryRow(
        episode=episode_name,
        created_at=created_at,
        status=audit.status,
        citations=audit.citations,
        missing=audit.missing,
        ingest_status=audit.ingest_status,
        ingest_seconds=audit.ingest_seconds,
        warnings=audit.warnings,
    )


def render_history_index(rows: list[EpisodeHistoryRow]) -> str:
    if not rows:
        return "No briefing runs found."

    headers = ["Episode", "Created", "Status", "Fetch", "Sec", "Cit", "Missing", "Warnings"]
    table_rows = [
        [
            row.episode,
            row.created_at,
            row.status,
            row.ingest_status,
            f"{row.ingest_seconds:.1f}" if row.ingest_seconds is not None else "n/a",
            str(row.citations),
            str(row.missing),
            "; ".join(row.warnings) if row.warnings else "-",
        ]
        for row in rows
    ]
    widths = [
        max(len(header), *(len(record[index]) for record in table_rows))
        for index, header in enumerate(headers)
    ]
    header_line = "  ".join(
        header.ljust(widths[index]) for index, header in enumerate(headers)
    )
    separator_line = "  ".join("-" * widths[index] for index in range(len(headers)))
    body_lines = [
        "  ".join(value.ljust(widths[index]) for index, value in enumerate(record))
        for record in table_rows
    ]
    return "\n".join([header_line, separator_line, *body_lines])


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _read_json_optional(path: Path) -> dict[str, Any] | None:
    return _read_json(path)


def _ingest_summary(ingest_report: dict[str, Any] | None) -> tuple[str, float | None]:
    if ingest_report is None:
        return "missing", None

    source_reports = ingest_report.get("source_reports", [])
    failures = [
        report for report in source_reports if isinstance(report, dict) and report.get("error")
    ]
    if failures:
        return "failed", _as_float(ingest_report.get("total_duration_seconds"))
    return "ok", _as_float(ingest_report.get("total_duration_seconds"))


def _as_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
