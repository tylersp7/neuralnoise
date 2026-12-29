"""Transcribing recordings: what is reused, what is dropped, and which model runs.
ffmpeg, Whisper and OpenAI are replaced; the job folder on disk is real."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from neuralnoise.briefing import ingest


@pytest.fixture
def recording(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A recording whose "audio" is its text, and a transcriber that reads it back."""

    def extract(path: Path, output_path: Path) -> Path:
        output_path.write_bytes(path.read_bytes())
        return output_path

    def transcribe(audio_path: Path, provider: str, transcript_path: Path) -> str:
        transcript_path.write_text(audio_path.read_text())
        return audio_path.read_text()

    monkeypatch.setattr(ingest, "_resolve_transcription_provider", lambda _: "local")
    monkeypatch.setattr(ingest, "_extract_audio_track", extract)
    monkeypatch.setattr(ingest, "_transcribe_media_job", transcribe)
    path = tmp_path / "memo.m4a"
    path.write_text("first recording")
    return path


def read(recording: Path, fingerprint: str) -> str:
    cache = recording.parent / "cache"
    return ingest._read_or_resume_media_transcript_cache(
        cache, "memo", recording, "local", fingerprint
    )[0]


def test_a_replaced_recording_is_transcribed_again(recording: Path) -> None:
    assert read(recording, "one") == "first recording"
    recording.write_text("second recording")
    assert read(recording, "two") == "second recording"


def test_a_failed_conversion_does_not_bring_back_the_old_recording(
    recording: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert read(recording, "one") == "first recording"
    recording.write_text("second recording")

    def fail(path: Path, output_path: Path) -> Path:
        output_path.write_text("half a file")
        raise RuntimeError("ffmpeg stopped")

    with monkeypatch.context() as patch:
        patch.setattr(ingest, "_extract_audio_track", fail)
        with pytest.raises(RuntimeError, match="ffmpeg stopped"):
            read(recording, "two")

    assert read(recording, "two") == "second recording"


def test_a_damaged_job_file_starts_the_job_again(recording: Path) -> None:
    assert read(recording, "one") == "first recording"
    job = recording.parent / "cache" / "media_jobs" / "memo" / "job.json"
    job.write_text('{"source_id": "me')
    assert read(recording, "one") == "first recording"


def fake_whisper(
    monkeypatch: pytest.MonkeyPatch, segments: list[dict[str, Any]]
) -> list[str]:
    command: list[str] = []

    def run(cmd: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        command[:] = cmd
        audio = Path(cmd[1])
        audio.with_suffix(".json").write_text(json.dumps({"segments": segments}))
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr("neuralnoise.briefing.ingest.subprocess.run", run)
    return command


def test_a_result_left_by_an_earlier_run_is_not_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "audio.json").write_text(
        json.dumps({"segments": [{"text": "Old words."}]})
    )
    # Whisper can skip a file it cannot read and still report success.
    monkeypatch.setattr(
        "neuralnoise.briefing.ingest.subprocess.run",
        lambda cmd, **_: subprocess.CompletedProcess(cmd, 0),
    )
    with pytest.raises(RuntimeError, match="did not produce a transcript"):
        ingest._run_openai_whisper(tmp_path / "audio.mp3")


def test_words_whisper_invents_on_silence_are_left_out(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_whisper(
        monkeypatch,
        [
            {"text": " Hello.", "no_speech_prob": 0.1, "avg_logprob": -0.9},
            {"text": " Thank you.", "no_speech_prob": 0.8, "avg_logprob": -0.9},
            {"text": " Quiet, but sure.", "no_speech_prob": 0.8, "avg_logprob": -0.2},
        ],
    )
    text = ingest._run_openai_whisper(tmp_path / "audio.mp3")
    assert text == "Hello. Quiet, but sure."
    assert not (tmp_path / "audio.json").exists()


def test_whisper_model_can_be_chosen(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    command = fake_whisper(monkeypatch, [])
    monkeypatch.delenv("WHISPER_MODEL", raising=False)
    ingest._run_openai_whisper(tmp_path / "audio.mp3")
    assert command[command.index("--model") + 1] == "turbo"
    assert command[command.index("--condition_on_previous_text") + 1] == "False"

    monkeypatch.setenv("WHISPER_MODEL", "base.en")
    ingest._run_openai_whisper(tmp_path / "audio.mp3")
    assert command[command.index("--model") + 1] == "base.en"


def test_openai_transcription_uses_a_model_that_is_not_being_shut_down(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    used: list[str] = []

    def create(**request: Any) -> SimpleNamespace:
        used.append(request["model"])
        return SimpleNamespace(text="Hello.")

    client = SimpleNamespace(
        audio=SimpleNamespace(transcriptions=SimpleNamespace(create=create))
    )
    monkeypatch.setattr(ingest, "OpenAI", lambda **_: client)
    audio = tmp_path / "audio.mp3"
    audio.write_bytes(b"x")
    assert ingest._transcribe_media_openai(audio) == "Hello."
    assert used == ["gpt-transcribe"]
