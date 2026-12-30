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

import hashlib
import re
import shutil
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from neuralnoise.briefing.script import Script, parse_dialogue_script

DEFAULT_VOICES: dict[str, str] = {
    "HOST_A": "en-US-AndrewNeural",
    "HOST_B": "en-US-AvaNeural",
}
DEFAULT_VOICE = "en-US-AndrewNeural"

SynthFn = Callable[[str, str], bytes]
CombineFn = Callable[[list[bytes]], bytes]

# --- edge-tts robustness knobs -------------------------------------------------
# edge-tts silently truncates an arbitrary span when handed a long multi-sentence
# block (rany2/edge-tts#190) and skips on a literal "&" / certain markup. We
# therefore sanitize, split each turn into sentence-sized chunks (small inputs
# almost never truncate), and retry a chunk whose audio is empty or implausibly
# short for its text length. The free service also drops connections for minutes at a
# time, so the pauses between tries grow, and finished chunks can be kept for a rerun.
MAX_CHUNK_CHARS = 200
RETRY_WAITS = (2, 5, 15, 30)
# Conservative floor: real edge-tts mp3 is ~270 bytes/char; only retry when a
# chunk's audio is <35% of a 60-bytes/char estimate (i.e. <8% of normal) so the
# short-audio guard never false-fires on ordinary short sentences.
_MIN_BYTES_PER_CHAR = 60
_SHORT_AUDIO_RATIO = 0.35
_MIN_CHARS_FOR_SIZE_CHECK = 40

_CITATION_RE = re.compile(r"\[S\d+\]", re.IGNORECASE)
_MD_EMPHASIS_RE = re.compile(r"[*_`#]+")
_SPACE_BEFORE_PUNCT_RE = re.compile(r"\s+([.,;:!?…])")
_WS_RE = re.compile(r"\s+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+")


class VoiceError(RuntimeError):
    """The voice service gave no audio for part of the script."""


def _sanitize_for_tts(text: str) -> str:
    """Strip what edge-tts mishandles: spoken citation labels, markdown, and the
    literal ``&`` that makes it skip to the next block."""
    text = _CITATION_RE.sub("", text)
    text = text.replace("&", " and ")
    text = _MD_EMPHASIS_RE.sub("", text)
    text = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", text)
    return _WS_RE.sub(" ", text).strip()


def _split_sentences(text: str, max_chars: int = MAX_CHUNK_CHARS) -> list[str]:
    """Pack sentences into chunks of at most ``max_chars`` without ever splitting
    a sentence. A single over-long sentence becomes its own chunk."""
    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(text) if s.strip()]
    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        if not current:
            current = sentence
        elif len(current) + 1 + len(sentence) <= max_chars:
            current = f"{current} {sentence}"
        else:
            chunks.append(current)
            current = sentence
    if current:
        chunks.append(current)
    return chunks


def _looks_truncated(text: str, audio: bytes) -> bool:
    if len(text) < _MIN_CHARS_FOR_SIZE_CHECK:
        return False
    return len(audio) < _SHORT_AUDIO_RATIO * _MIN_BYTES_PER_CHAR * len(text)


def _synth_chunk(
    synth: SynthFn, text: str, voice: str, line_index: int, *, waits: Sequence[float] = RETRY_WAITS
) -> bytes:
    """Synthesize one chunk, retrying on empty/exception/suspiciously-short audio.

    Keeps the longest non-empty attempt; only fails loud when *every* attempt
    produced nothing (a partial/silent episode is worse than a clear error).
    """
    best = b""
    last_exc: Exception | None = None
    attempts = len(waits) + 1
    for attempt in range(attempts):
        if attempt:
            time.sleep(waits[attempt - 1])
        try:
            audio = synth(text, voice) or b""
        except ImportError:  # edge-tts is not installed: trying again cannot help
            raise
        except Exception as exc:  # transient edge-tts/network failure
            last_exc = exc
            audio = b""
        if len(audio) > len(best):
            best = audio
        if best and not _looks_truncated(text, best):
            return best
    if not best:
        if last_exc is not None:
            raise VoiceError(
                f"edge-tts failed on line {line_index} after {attempts} attempts "
                f"(chunk {text[:40]!r}); failing loud instead of a partial episode"
            ) from last_exc
        raise VoiceError(
            f"edge-tts returned empty audio for line {line_index} after {attempts} "
            f"attempts (chunk {text[:40]!r})"
        )
    return best  # non-empty but possibly short: best effort beats failing the brief


def synthesize_script(
    script: Script,
    voices: dict[str, str],
    out_path: Path | str,
    *,
    synth_fn: SynthFn | None = None,
    combine_fn: CombineFn | None = None,
    default_voice: str = DEFAULT_VOICE,
    pieces_dir: Path | None = None,
) -> Path:
    """Synthesize ``script`` to a single audio file at ``out_path``.

    With ``pieces_dir``, finished chunks wait there until the file is complete, so a run
    that fails can be continued.
    """
    synth = synth_fn or _edge_synth
    combine = combine_fn or _pydub_combine_mp3

    if not script.lines:
        raise RuntimeError("edge-tts: no lines to synthesize")

    segments: list[bytes] = []
    for index, line in enumerate(script.lines, start=1):
        voice = voices.get(line.speaker, default_voice)
        text = _sanitize_for_tts(line.paragraph)
        for chunk in _split_sentences(text):
            segments.append(_saved_chunk(synth, chunk, voice, index, pieces_dir))

    if not segments:
        raise RuntimeError("edge-tts: nothing to synthesize after sanitizing the script")
    combined = combine(segments)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(combined)
    if pieces_dir is not None:
        shutil.rmtree(pieces_dir, ignore_errors=True)
    return out


def _saved_chunk(
    synth: SynthFn, text: str, voice: str, line_index: int, pieces_dir: Path | None
) -> bytes:
    if pieces_dir is None:
        return _synth_chunk(synth, text, voice, line_index)
    piece = pieces_dir / f"{hashlib.sha256(f'{voice} {text}'.encode()).hexdigest()[:24]}.mp3"
    if piece.exists():
        return piece.read_bytes()
    audio = _synth_chunk(synth, text, voice, line_index)
    if not _looks_truncated(text, audio):
        pieces_dir.mkdir(parents=True, exist_ok=True)
        unfinished = piece.with_suffix(".part")
        unfinished.write_bytes(audio)
        unfinished.replace(piece)
    return audio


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
