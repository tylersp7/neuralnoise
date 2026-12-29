"""Record a video script with the free Edge voice, time every word and draw the frames."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

from neuralnoise.briefing.tts_edge import DEFAULT_VOICE, _sanitize_for_tts
from neuralnoise.briefing.video_script import VideoScript, scenes_of, spoken_parts

FPS = 30
PAGE = Path(__file__).with_name("video.html")
VOICE_RATE = "-4%"
VOICE_ATTEMPTS = 6
# Seconds of quiet: before the first word, between lines, between scenes, at the end.
LEAD, LINE_GAP, SCENE_GAP, TAIL = 0.6, 0.35, 0.65, 2.6
AFTER_LAST_WORD = 0.12
LONG_CAPTION = 44

Word = tuple[float, float, str]


@dataclass
class Spoken:
    """One recorded line: its MP3, and when each word starts and ends."""

    text: str
    audio: bytes
    words: list[Word]


VoiceFn = Callable[[str], Spoken]


# --- the voice --------------------------------------------------------------


def edge_voice(text: str) -> Spoken:
    import asyncio

    import edge_tts

    async def fetch() -> tuple[bytes, list[Word]]:
        audio, words = bytearray(), []
        line = edge_tts.Communicate(
            _sanitize_for_tts(text), DEFAULT_VOICE, rate=VOICE_RATE, boundary="WordBoundary",
            connect_timeout=8, receive_timeout=12,
        )
        async for part in line.stream():
            if part["type"] == "audio":
                audio.extend(part["data"])
            else:
                start = part["offset"] / 1e7
                words.append((start, start + part["duration"] / 1e7, part["text"]))
        return bytes(audio), words

    audio, words = asyncio.run(fetch())
    if not audio or not words:
        raise ConnectionError("the voice service sent no sound")
    return Spoken(text, audio, words)


def record(
    lines: list[str],
    folder: Path,
    voice: VoiceFn,
    *,
    wait: float = 2,
    progress: Callable[[str], None] = lambda _: None,
) -> list[Spoken]:
    """Record each line, or reuse it when its text has not changed.

    One at a time: the free service refuses many requests at once and drops out at times.
    """
    folder.mkdir(parents=True, exist_ok=True)
    spoken = []
    for number, line in enumerate(lines, 1):
        spoken.append(_record_line(line, folder, voice, wait))
        progress(f"Recorded line {number} of {len(lines)}")
    return spoken


def _record_line(line: str, folder: Path, voice: VoiceFn, wait: float) -> Spoken:
    key = hashlib.sha256(f"{DEFAULT_VOICE} {VOICE_RATE} {line}".encode()).hexdigest()[:16]
    sound, times = folder / f"{key}.mp3", folder / f"{key}.json"
    # The times are written last, so a line with times is complete.
    if times.exists() and sound.exists():
        words = [(a, b, word) for a, b, word in json.loads(times.read_text(encoding="utf-8"))]
        return Spoken(line, sound.read_bytes(), words)
    problem: Exception | None = None
    for attempt in range(VOICE_ATTEMPTS):
        if attempt:
            time.sleep(wait)
        try:
            spoken = voice(line)
        except ImportError:
            raise
        except Exception as exc:  # any network or service failure is worth another try
            problem = exc
            continue
        sound.write_bytes(spoken.audio)
        unfinished = times.with_suffix(".part")
        unfinished.write_text(json.dumps(spoken.words), encoding="utf-8")
        unfinished.replace(times)
        return spoken
    raise RuntimeError(
        f'The voice service did not answer for "{line[:50]}". Finished lines are kept, so '
        "run this again later."
    ) from problem


# --- the timing -------------------------------------------------------------


def _letters(text: str) -> str:
    return re.sub(r"[\W_]", "", text.lower())


def place_words(text: str, heard: list[Word]) -> list[Word]:
    """Give the words of ``text`` the times the voice reported.

    The voice reports words without punctuation and can split or join them, so words are
    matched letter by letter. When it says something else (``$5`` as "five dollars"), the
    words are spread over the line by their length.
    """
    tokens = text.split()
    sizes = [len(_letters(token)) for token in tokens]
    edges: list[tuple[float, float]] = []  # when each letter starts and ends
    if "".join(map(_letters, tokens)) == "".join(_letters(word) for _, _, word in heard):
        for start, end, word in heard:
            size = len(_letters(word))
            step = (end - start) / size if size else 0
            edges += [(start + i * step, start + (i + 1) * step) for i in range(size)]
    else:
        sizes = [max(size, 1) for size in sizes]
        start, end = heard[0][0], heard[-1][1]
        step = (end - start) / sum(sizes)
        edges = [(start + i * step, start + (i + 1) * step) for i in range(sum(sizes))]

    placed, at, last = [], 0, heard[0][0]
    for token, size in zip(tokens, sizes, strict=True):
        begin = edges[at][0] if size else last
        last = edges[at + size - 1][1] if size else last
        placed.append((round(begin, 3), round(last, 3), token))
        at += size
    return placed


def build_timeline(
    script: VideoScript, spoken: list[Spoken], *, source: str, link: str = "", credit: str = ""
) -> dict[str, Any]:
    """Everything the page needs to draw any moment: when each part, word and caption shows."""
    data = script.model_dump()
    scenes, recorded = scenes_of(data), iter(spoken)
    lines: list[dict[str, Any]] = []
    captions: list[dict[str, Any]] = []
    at = LEAD
    for scene in scenes:
        if lines:
            at += SCENE_GAP - LINE_GAP
        if "lines" in scene:
            # A quote cut before "said ..." keeps a comma that means nothing on its own.
            scene["lines"] = [text.rstrip(",;: ") for text in scene["lines"]]
        scene["start"] = 0.0 if not lines else round(at - 0.35, 3)
        for part in spoken_parts(scene):
            line = next(recorded)
            words = [(at + a, at + b, w) for a, b, w in place_words(line.text, line.words)]
            length = line.words[-1][1] + AFTER_LAST_WORD
            part["at"] = round(at, 3)
            lines.append({"at": part["at"], "length": round(length, 3)})
            captions += _captions(words)
            at += length + LINE_GAP
    for scene, following in zip(scenes, scenes[1:], strict=False):
        scene["end"] = following["start"]
    length = round(at - LINE_GAP + TAIL, 3)
    scenes[-1].update(end=length, source=source, link=link, credit=credit)
    for number, caption in enumerate(captions):
        latest = captions[number + 1]["start"] - 0.02 if number + 1 < len(captions) else length
        caption["end"] = round(min(caption["end"] + 0.9, latest), 3)
    return {"length": length, "note": data["note"], "scenes": scenes, "lines": lines, "captions": captions}


def _captions(words: list[Word]) -> list[dict[str, Any]]:
    """Split a line into captions at the ends of sentences, or at a pause in a long one."""
    captions, now = [], []
    for index, word in enumerate(words):
        now.append(word)
        shown = " ".join(w for _, _, w in now)
        rest = " ".join(w for _, _, w in words[index + 1 :])
        sentence_ends = word[2].rstrip("\"'\u201d\u2019").endswith((".", "?", "!"))
        pause = word[2].endswith((",", ";", ":")) and len(shown) > 14
        full = len(shown) > LONG_CAPTION
        if not rest or (len(rest) > 12 and (sentence_ends or pause or full)):
            captions.append(
                {
                    "start": round(now[0][0], 3),
                    "end": now[-1][1],
                    "words": [(round(start, 3), w) for start, _, w in now],
                }
            )
            now = []
    return captions


def captions_srt(captions: list[dict[str, Any]]) -> str:
    def stamp(seconds: float) -> str:
        ms = round(seconds * 1000)
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"

    return "".join(
        f"{number}\n{stamp(c['start'])} --> {stamp(c['end'])}\n{' '.join(w for _, w in c['words'])}\n\n"
        for number, c in enumerate(captions, 1)
    )


# --- the picture ------------------------------------------------------------


@contextmanager
def _browser() -> Iterator[Any]:
    from playwright.sync_api import Error, sync_playwright

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Error as exc:
            raise RuntimeError(
                "The browser that draws the video is not installed. Run "
                "`uv run playwright install chromium` once."
                if "playwright install" in str(exc)
                else f"The browser that draws the video did not start: {exc}"
            ) from exc
        try:
            yield browser
        finally:
            browser.close()


def _check_tools() -> None:
    """Find out what is missing now, not after a minute of recording."""
    if not shutil.which("ffmpeg"):
        raise RuntimeError("Videos need FFmpeg. Install it and run this again.")
    with _browser():
        pass


@contextmanager
def _page(timeline: dict[str, Any]) -> Iterator[Any]:
    with _browser() as browser:
        page = browser.new_page(viewport={"width": 1920, "height": 1080})
        page.goto(PAGE.as_uri())
        if too_long := page.evaluate("timeline => window.setup(timeline)", timeline):
            raise RuntimeError(
                f"The text of scene {', '.join(map(str, too_long))} does not fit on the "
                "screen. Shorten it in video.json and run this again."
            )
        yield page


def _draw(timeline: dict[str, Any], first: int, last: int, out: Path) -> Path:
    """Draw frames ``first`` up to ``last`` straight into a video file."""
    command = [
        "ffmpeg", "-v", "error", "-y", "-f", "image2pipe", "-framerate", str(FPS),
        "-c:v", "mjpeg", "-i", "-",
        "-vf", "scale=in_range=pc:out_range=tv:out_color_matrix=bt709,format=yuv420p",
        "-c:v", "libx264", "-preset", "fast", "-crf", "17",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", str(out),
    ]  # fmt: skip
    with _page(timeline) as page, subprocess.Popen(command, stdin=subprocess.PIPE) as film:
        for frame in range(first, last):
            page.evaluate("seconds => window.seek(seconds)", frame / FPS)
            film.stdin.write(page.screenshot(type="jpeg", quality=95))
    if film.returncode:
        raise RuntimeError("FFmpeg could not write the video. See its message above.")
    return out


def make_video(
    script: VideoScript,
    folder: Path,
    *,
    source: str,
    link: str = "",
    credit: str = "",
    voice: VoiceFn = edge_voice,
    progress: Callable[[str], None] = lambda _: None,
) -> Path:
    """Write ``video.mp4`` and ``captions.srt`` in ``folder``."""
    from pydub import AudioSegment

    _check_tools()
    work = folder / "work"
    spoken = record(script.spoken_lines(), work, voice, progress=progress)
    timeline = build_timeline(script, spoken, source=source, link=link, credit=credit)
    captions = work / "captions.srt"
    captions.write_text(captions_srt(timeline["captions"]), encoding="utf-8")

    sound = AudioSegment.silent(duration=round(timeline["length"] * 1000), frame_rate=48000)
    for line, when in zip(spoken, timeline["lines"], strict=True):
        clip = AudioSegment.from_file(BytesIO(line.audio), format="mp3")
        sound = sound.overlay(clip[: round(when["length"] * 1000)], position=round(when["at"] * 1000))
    sound.export(work / "voice.wav", format="wav")

    progress("Drawing the video")
    frames = round(timeline["length"] * FPS)
    parts = max(1, min(4, (os.cpu_count() or 2) // 2))
    with ThreadPoolExecutor(parts) as pool:
        jobs = [
            pool.submit(
                _draw, timeline, frames * n // parts, frames * (n + 1) // parts, work / f"part{n}.mp4"
            )
            for n in range(parts)
        ]
        films = [job.result() for job in jobs]
    (work / "parts.txt").write_text("".join(f"file '{film.name}'\n" for film in films))
    done = work / "video.mp4"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y", "-f", "concat", "-i", str(work / "parts.txt"),
            "-i", str(work / "voice.wav"), "-c:v", "copy", "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
            "-ar", "48000", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
            "-metadata", f"title={script.title}", str(done),
        ],
        check=True,
    )  # fmt: skip
    # Move the finished files last, so an interrupted run leaves the old pair alone.
    captions.replace(folder / "captions.srt")
    return done.replace(folder / "video.mp4")
