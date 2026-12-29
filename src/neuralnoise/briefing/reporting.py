from __future__ import annotations

import html
from pathlib import Path

from neuralnoise.briefing.models import EpisodePlan
from neuralnoise.briefing.validation import CitationValidationResult


def write_citation_appendix(
    episode: EpisodePlan,
    output_path: Path,
    validation: CitationValidationResult | None = None,
) -> Path:
    lines = [
        f"# Citation Appendix: {episode.title}",
        "",
        f"Episode: `{episode.name}`",
        "",
    ]

    if validation is None:
        lines.extend(
            [
                "Render validation: Not run",
                "",
            ]
        )
    elif validation.ok:
        lines.extend(
            [
                "Render validation: Passed",
                f"Validated citation labels: {', '.join(f'[{label}]' for label in validation.present_labels) or 'None'}",
                f"Unused citation labels: {', '.join(f'[{label}]' for label in validation.unused_labels) or 'None'}",
                f"Saved note citations used: {', '.join(f'[{label}]' for label in validation.note_labels_used) or 'None'}",
                f"Source item citations used: {', '.join(f'[{label}]' for label in validation.item_labels_used) or 'None'}",
                f"Rendered segments checked: {validation.segment_count}",
                "",
            ]
        )
    else:
        lines.extend(
            [
                "Render validation: Failed",
                f"Missing citation labels: {', '.join(f'[{label}]' for label in validation.missing_labels) or 'None'}",
                f"Unknown citation labels: {', '.join(f'[{label}]' for label in validation.invalid_labels) or 'None'}",
                f"Present citation labels: {', '.join(f'[{label}]' for label in validation.present_labels) or 'None'}",
                f"Unused citation labels: {', '.join(f'[{label}]' for label in validation.unused_labels) or 'None'}",
                f"Saved note citations used: {', '.join(f'[{label}]' for label in validation.note_labels_used) or 'None'}",
                f"Source item citations used: {', '.join(f'[{label}]' for label in validation.item_labels_used) or 'None'}",
                f"Rendered segments checked: {validation.segment_count}",
                "",
            ]
        )

    if validation and validation.warnings:
        lines.extend(
            [
                "## Coverage Warnings",
                "",
            ]
        )
        for warning in validation.warnings:
            lines.append(f"- {warning}")
        lines.append("")

    lines.extend(
        [
            "## Citations",
            "",
        ]
    )

    if not episode.citations:
        lines.append("No structured citations were captured for this episode.")
        lines.append("")
    else:
        for citation in episode.citations:
            lines.extend(
                [
                    f"### [{citation.label}] {citation.title}",
                    "",
                    f"- Kind: {citation.kind}",
                    f"- Reference ID: `{citation.reference_id}`",
                    f"- Locator: {citation.locator or 'N/A'}",
                    f"- Source: {citation.source_label or 'N/A'}",
                    f"- URL: {citation.url or 'N/A'}",
                    f"- Snippet: {citation.snippet or 'N/A'}",
                    "",
                ]
            )

    output_path.write_text("\n".join(lines), encoding="utf-8")
    return output_path


def write_episode_packet(episode: EpisodePlan, output_path: Path) -> Path:
    lines = [
        f"# Episode Packet: {episode.title}",
        "",
        f"Episode: `{episode.name}`",
        f"Template: `{episode.template}`",
        f"Items: {len(episode.items)}",
        f"Notes: {len(episode.notes)}",
        f"Citations: {len(episode.citations)}",
        "",
        "## Blueprint",
        "",
    ]

    if episode.blueprint:
        lines.extend([f"- {step}" for step in episode.blueprint])
    else:
        lines.append("- None")

    lines.extend(
        [
        "",
        "## Notes",
        "",
        ]
    )

    if episode.notes:
        for note in episode.notes:
            lines.extend(
                [
                    f"- **{note.title}**: {' '.join(note.content.split())[:180]}",
                ]
            )
    else:
        lines.append("- None")

    lines.extend(["", "## Source Items", ""])
    if episode.items:
        for item in episode.items:
            lines.extend(
                [
                    f"- **{item.source_label}** / {item.title}: {' '.join(item.content.split())[:180]}",
                ]
            )
    else:
        lines.append("- None")

    output_path.write_text("\n".join(lines), encoding="utf-8")
    return output_path


def write_episode_html(
    episode: EpisodePlan,
    output_path: Path,
    validation: CitationValidationResult | None = None,
) -> Path:
    validation_status = "Not run"
    if validation is not None:
        validation_status = "Passed" if validation.ok else "Failed"
    warnings = validation.warnings if validation else []

    notes_html = "".join(
        f"<li><strong>{html.escape(note.title)}</strong>: {html.escape(' '.join(note.content.split())[:220])}</li>"
        for note in episode.notes
    ) or "<li>None</li>"
    items_html = "".join(
        f"<li><strong>{html.escape(item.source_label)} / {html.escape(item.title)}</strong>: {html.escape(' '.join(item.content.split())[:220])}</li>"
        for item in episode.items
    ) or "<li>None</li>"
    citations_html = (
        "".join(_citation_list_item(citation) for citation in episode.citations)
        or "<li>None</li>"
    )
    warnings_html = "".join(f"<li>{html.escape(warning)}</li>" for warning in warnings) or "<li>None</li>"

    content = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(episode.title)}</title>
  <style>
    :root {{
      --bg: #f7f4ec;
      --ink: #1f1d1a;
      --muted: #6a6257;
      --card: #fffaf1;
      --line: #dccfb8;
      --accent: #0c6b58;
    }}
    body {{
      margin: 0;
      font-family: Georgia, "Iowan Old Style", serif;
      background: linear-gradient(180deg, #f2ebdc 0%, var(--bg) 100%);
      color: var(--ink);
    }}
    main {{
      max-width: 980px;
      margin: 0 auto;
      padding: 32px 20px 64px;
    }}
    .hero, .card {{
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 18px;
      padding: 20px;
      box-shadow: 0 12px 30px rgba(65, 46, 15, 0.06);
      margin-bottom: 20px;
    }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
      gap: 16px;
    }}
    h1, h2 {{ margin-top: 0; }}
    .meta {{ color: var(--muted); }}
    a {{ color: var(--accent); }}
  </style>
</head>
<body>
  <main>
    <section class="hero">
      <p class="meta">Episode</p>
      <h1>{html.escape(episode.title)}</h1>
      <p class="meta">Template: {html.escape(episode.template)} | Validation: {html.escape(validation_status)} | Notes: {len(episode.notes)} | Items: {len(episode.items)} | Citations: {len(episode.citations)}</p>
    </section>
    <section class="grid">
      <article class="card">
        <h2>Blueprint</h2>
        <ul>{"".join(f"<li>{html.escape(step)}</li>" for step in episode.blueprint) or "<li>None</li>"}</ul>
      </article>
      <article class="card">
        <h2>Notes</h2>
        <ul>{notes_html}</ul>
      </article>
      <article class="card">
        <h2>Source Items</h2>
        <ul>{items_html}</ul>
      </article>
    </section>
    <section class="card">
      <h2>Citations</h2>
      <ul>{citations_html}</ul>
    </section>
    <section class="card">
      <h2>Warnings</h2>
      <ul>{warnings_html}</ul>
    </section>
  </main>
</body>
</html>
"""
    output_path.write_text(content, encoding="utf-8")
    return output_path


def _citation_list_item(citation) -> str:
    link = ""
    if citation.url:
        # Single-quoted href avoids backslash escapes (Python 3.11-safe f-string).
        link = f" <a href='{html.escape(citation.url)}'>link</a>"
    return (
        "<li>"
        f"<strong>[{html.escape(citation.label)}]</strong> {html.escape(citation.title)}"
        f" <span>({html.escape(citation.kind)})</span>"
        f"{link}"
        "</li>"
    )
