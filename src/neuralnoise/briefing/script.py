"""Structured dialogue-script schema + tolerant parser.

The schema is the script-gen -> TTS contract (deer-flow pattern): a title plus
ordered ``(speaker, paragraph)`` lines, which enables per-line TTS, speaker
tagging, and transcript generation from one artifact. The parser turns a
generated dialogue string (``[HOST_A]: ...`` markers) into that schema, merging
accidental consecutive same-speaker runs (hexu pattern). Both MIT.
"""

from __future__ import annotations

import re

from pydantic import BaseModel

# A speaker marker is either bracketed ([HOST_A] / [Alice]) or a bare HOST_x
# token, at line start, before a colon. A bare "Note:" is deliberately NOT a
# speaker so prose colons don't fragment the dialogue.
_SPEAKER_RE = re.compile(
    r"^\s*(?:\[(?P<bracketed>[^\]]{1,40})\]|(?P<host>HOST_[A-Za-z0-9]+))\s*[:：]\s*(?P<text>.*)$"
)


class ScriptLine(BaseModel):
    speaker: str
    paragraph: str


class Script(BaseModel):
    title: str = ""
    lines: list[ScriptLine] = []

    def to_transcript(self) -> str:
        return "\n\n".join(f"{line.speaker}: {line.paragraph}" for line in self.lines)


def parse_dialogue_script(text: str, title: str = "") -> Script:
    blocks: list[tuple[str, list[str]]] = []
    speaker: str | None = None
    parts: list[str] = []

    for raw in text.splitlines():
        match = _SPEAKER_RE.match(raw)
        if match:
            if speaker is not None:
                blocks.append((speaker, parts))
            speaker = (match.group("bracketed") or match.group("host")).strip()
            first = match.group("text").strip()
            parts = [first] if first else []
        elif raw.strip() and speaker is not None:
            parts.append(raw.strip())
    if speaker is not None:
        blocks.append((speaker, parts))

    lines: list[ScriptLine] = []
    for spk, chunk in blocks:
        paragraph = " ".join(p for p in chunk if p).strip()
        if not paragraph:
            continue
        if lines and lines[-1].speaker == spk:
            lines[-1].paragraph = f"{lines[-1].paragraph} {paragraph}".strip()
        else:
            lines.append(ScriptLine(speaker=spk, paragraph=paragraph))

    return Script(title=title, lines=lines)
