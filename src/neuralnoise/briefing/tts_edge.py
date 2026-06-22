"""Free/keyless local-ish TTS via edge-tts.

edge-tts is pure text-to-speech, so this synthesizes a structured ``Script``
(speaker-tagged lines) into one audio file: one synthesis call per line, mapped
to a per-speaker voice, concatenated in order. Failures are **loud** — a missing
line raises rather than emitting a partial or silent episode (deer-flow pattern;
the opposite of hexu's silent-WAV degradation).

The edge-tts call and the pydub concat are injectable (``synth_fn`` /
``combine_fn``) so the orchestration is unit-tested without network or ffmpeg;
the lazy defaults are used in production.

Install with: ``uv sync --extra edge``. Two-host default voices mirror hexu.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from neuralnoise.briefing.script import Script, parse_dialogue_script

DEFAULT_VOICES: dict[str, str] = {
    "HOST_A": "en-US-AndrewNeural",
    "HOST_B": "en-US-AvaNeural",
}
DEFAULT_VOICE = "en-US-AndrewNeural"

SynthFn = Callable[[str, str], bytes]
CombineFn = Callable[[list[bytes]], bytes]


def synthesize_script(
    script: Script,
    voices: dict[str, str],
    out_path: Path | str,
    *,
    synth_fn: SynthFn | None = None,
    combine_fn: CombineFn | None = None,
    default_voice: str = DEFAULT_VOICE,
) -> Path:
    """Synthesize ``script`` to a single audio file at ``out_path``."""
    synth = synth_fn or _edge_synth
    combine = combine_fn or _pydub_combine_mp3

    if not script.lines:
        raise RuntimeError("edge-tts: no lines to synthesize")

    segments: list[bytes] = []
    for index, line in enumerate(script.lines, start=1):
        voice = voices.get(line.speaker, default_voice)
        try:
            audio = synth(line.paragraph, voice)
        except Exception as exc:  # fail loud — never emit a partial episode
            raise RuntimeError(
                f"edge-tts failed on line {index} (speaker {line.speaker}); "
                "failing loud instead of emitting a partial or silent episode"
            ) from exc
        if not audio:
            raise RuntimeError(
                f"edge-tts returned empty audio for line {index} (speaker {line.speaker})"
            )
        segments.append(audio)

    combined = combine(segments)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(combined)
    return out


def synthesize_dialogue_text(
    dialogue_text: str,
    out_path: Path | str,
    *,
    voices: dict[str, str] | None = None,
    synth_fn: SynthFn | None = None,
    combine_fn: CombineFn | None = None,
    default_voice: str = DEFAULT_VOICE,
) -> Path:
    """Parse a ``[HOST_A]: ...`` dialogue string into a Script and synthesize it."""
    script = parse_dialogue_script(dialogue_text)
    return synthesize_script(
        script,
        voices or DEFAULT_VOICES,
        out_path,
        synth_fn=synth_fn,
        combine_fn=combine_fn,
        default_voice=default_voice,
    )


def _edge_synth(text: str, voice: str) -> bytes:
    """Default synth: one edge-tts request -> mp3 bytes (network; lazy import)."""
    import asyncio

    import edge_tts  # type: ignore[import-not-found]

    async def _run() -> bytes:
        communicate = edge_tts.Communicate(text, voice)
        buffer = bytearray()
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                buffer.extend(chunk["data"])
        return bytes(buffer)

    return asyncio.run(_run())


def _pydub_combine_mp3(segments: list[bytes]) -> bytes:
    """Default combine: concatenate mp3 segments via pydub (needs ffmpeg)."""
    from io import BytesIO

    from pydub import AudioSegment

    combined = AudioSegment.empty()
    for segment in segments:
        combined += AudioSegment.from_file(BytesIO(segment), format="mp3")
    out = BytesIO()
    combined.export(out, format="mp3")
    return out.getvalue()
