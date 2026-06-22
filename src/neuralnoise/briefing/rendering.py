from __future__ import annotations

import json
import shutil
from pathlib import Path


def copy_rendered_artifacts(
    episode_name: str,
    episode_dir: Path,
    audio_format: str = "mp3",
    render_root: Path = Path("output"),
) -> list[Path]:
    """Copy NeuralNoise render artifacts into the briefing episode directory."""
    source_dir = render_root / episode_name
    copied: list[Path] = []
    candidates = [
        source_dir / "script.json",
        source_dir / "final_state.json",
        source_dir / f"output.{audio_format}",
    ]

    episode_dir.mkdir(parents=True, exist_ok=True)
    for candidate in candidates:
        if not candidate.exists():
            continue
        target = episode_dir / candidate.name
        if candidate.resolve() == target.resolve():
            continue
        shutil.copy2(candidate, target)
        copied.append(target)

    return copied


def write_transcript_markdown(script_path: Path, output_path: Path) -> Path | None:
    if not script_path.exists():
        return None

    script = json.loads(script_path.read_text(encoding="utf-8"))
    lines = ["# Rendered Transcript", ""]
    sections = script.get("sections", {})
    for section_id in sorted(sections.keys()):
        section = sections[section_id]
        section_title = section.get("section_title") or f"Section {section_id}"
        lines.extend([f"## {section_title}", ""])
        for segment in section.get("segments", []):
            speaker = segment.get("speaker", "speaker")
            content = segment.get("content", "")
            lines.append(f"- **{speaker}**: {content}")
        lines.append("")

    output_path.write_text("\n".join(lines), encoding="utf-8")
    return output_path
