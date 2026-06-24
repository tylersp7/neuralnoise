"""Post-render audio integrity checks.

The edge TTS path can silently drop spans of a turn (rany2/edge-tts#190): the
script is complete but the *audio* is short. Nothing caught that until a human
listened. These pure, injectable helpers give the render path a fast duration
sanity check (always-on) and a deep transcript diff (the `verify-audio` command
/ weekly audit) so a lossy render is flagged at 07:02, not on the commute.
"""

from __future__ import annotations

import difflib
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

DEFAULT_WPM = 150.0

# Drop "[HOST_A]: " speaker markers and spoken-citation labels so the word count
# reflects only narrated words (what the listener actually hears).
_SPEAKER_MARKER_RE = re.compile(r"^\s*\[[^\]]+\]\s*[:：]\s*", re.MULTILINE)
_CITATION_RE = re.compile(r"\[[NS]\d+\]", re.IGNORECASE)
_WORD_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)

ProbeFn = Callable[[Path], float | None]


def spoken_word_count(script_text: str) -> int:
    text = _SPEAKER_MARKER_RE.sub("", script_text)
    text = _CITATION_RE.sub("", text)
    return len(_WORD_RE.findall(text))


def expected_speech_seconds(word_count: int, wpm: float = DEFAULT_WPM) -> float:
    if wpm <= 0:
        raise ValueError("wpm must be positive")
    return word_count / wpm * 60.0


def _ffprobe_seconds(path: Path) -> float | None:
    try:
        proc = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    try:
        return float(proc.stdout.strip())
    except ValueError:
        return None


def probe_audio_seconds(path: Path | str, probe_fn: ProbeFn | None = None) -> float | None:
    fn = probe_fn or _ffprobe_seconds
    return fn(Path(path))


@dataclass
class AudioCheck:
    ok: bool
    word_count: int
    expected_seconds: float
    actual_seconds: float | None
    ratio: float | None
    min_ratio: float

    @property
    def measured(self) -> bool:
        return self.ratio is not None

    @property
    def summary(self) -> str:
        if not self.measured:
            return f"audio: {self.word_count} words, duration unmeasurable (ffprobe missing?)"
        verdict = "ok" if self.ok else "SHORT — likely dropped content"
        return (
            f"audio: {self.actual_seconds:.0f}s vs ~{self.expected_seconds:.0f}s expected "
            f"({self.ratio:.0%} of {self.word_count} words) — {verdict}"
        )


def check_audio_completeness(
    script_text: str,
    audio_path: Path | str,
    *,
    min_ratio: float = 0.9,
    wpm: float = DEFAULT_WPM,
    probe_fn: ProbeFn | None = None,
) -> AudioCheck:
    """Flag audio that is too short for its script (a fast proxy for dropped
    content). Unmeasurable duration (no ffprobe) is non-blocking: ``ok=True``,
    ``ratio=None`` so the caller logs 'unknown' rather than failing the brief."""
    words = spoken_word_count(script_text)
    expected = expected_speech_seconds(words, wpm)
    actual = probe_audio_seconds(audio_path, probe_fn)
    if actual is None or expected <= 0:
        return AudioCheck(
            ok=True,
            word_count=words,
            expected_seconds=expected,
            actual_seconds=actual,
            ratio=None,
            min_ratio=min_ratio,
        )
    ratio = actual / expected
    return AudioCheck(
        ok=ratio >= min_ratio,
        word_count=words,
        expected_seconds=expected,
        actual_seconds=actual,
        ratio=ratio,
        min_ratio=min_ratio,
    )


def _norm_words(text: str) -> list[str]:
    text = _SPEAKER_MARKER_RE.sub("", text)
    text = _CITATION_RE.sub("", text)
    return [w.lower() for w in _WORD_RE.findall(text)]


@dataclass
class TranscriptDiff:
    script_words: int
    audio_words: int
    gap: int
    ratio: float
    missing_runs: list[str]


def diff_script_vs_transcript(
    script_text: str, transcript_text: str, *, min_run: int = 4
) -> TranscriptDiff:
    """Word-align the script against a transcript of the rendered audio and
    surface runs of >=``min_run`` consecutive script words absent from the audio
    (the dropped chunks). This is the diagnostic used in the 2026-06-24
    post-mortem, packaged for the ``verify-audio`` deep audit."""
    a = _norm_words(script_text)
    b = _norm_words(transcript_text)
    matcher = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    missing: list[str] = []
    for tag, i1, i2, _j1, _j2 in matcher.get_opcodes():
        if tag in ("delete", "replace") and (i2 - i1) >= min_run:
            missing.append(" ".join(a[i1:i2]))
    return TranscriptDiff(
        script_words=len(a),
        audio_words=len(b),
        gap=len(a) - len(b),
        ratio=matcher.ratio(),
        missing_runs=missing,
    )
