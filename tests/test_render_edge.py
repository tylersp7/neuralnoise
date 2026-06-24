"""Tests for the edge-tts render backend wiring (Tranche 5).

The LLM script step and the edge-tts synth/concat are injected, so the backend
is exercised end-to-end (prompt -> dialogue -> parsed script -> artifacts)
without network.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from neuralnoise.briefing.models import BriefingConfig
from neuralnoise.briefing.render_backend import (
    EdgeTTSRenderBackend,
    NeuralNoiseRenderBackend,
    _build_script_prompt,
    build_render_backend,
)

DIALOGUE = "[HOST_A]: Welcome to the brief.\n[HOST_B]: Glad to be here."


def test_script_prompt_length_guidance_follows_detail_level():
    deep = _build_script_prompt("BODY-TEXT", detailed=True)
    brief = _build_script_prompt("BODY-TEXT", detailed=False)
    # detailed asks for length and must NOT carry the brevity instruction that
    # previously capped output
    assert "long-form" in deep
    assert "concise" not in deep
    # detailed must force coverage of every item (esp. emails), not just depth
    assert "EVERY item" in deep
    assert "email" in deep.lower()
    # brief keeps the terse guidance
    assert "concise" in brief
    # both still embed the briefing material
    assert "BODY-TEXT" in deep and "BODY-TEXT" in brief


def test_script_prompt_narrator_style_drops_second_host():
    narrator = _build_script_prompt("BODY-TEXT", detailed=True, style="narrator")
    dialogue = _build_script_prompt("BODY-TEXT", detailed=True, style="dialogue")
    # narrator = one expert voice, explicitly no second host / no Q&A
    assert "single-narrator" in narrator
    assert "NO second host" in narrator
    assert "HOST_B" not in narrator  # never introduces the co-host
    # but still uses the [HOST_A]: marker the parser/TTS expects
    assert "[HOST_A]:" in narrator
    # dialogue keeps both hosts
    assert "HOST_B" in dialogue
    # both keep the detailed coverage contract and embed the material
    assert "EVERY item" in narrator and "EVERY item" in dialogue
    assert "BODY-TEXT" in narrator and "BODY-TEXT" in dialogue


def _backend(**kw) -> EdgeTTSRenderBackend:
    return EdgeTTSRenderBackend(
        BriefingConfig(id="daily"),
        script_fn=lambda prompt: DIALOGUE,
        synth_fn=lambda text, voice: f"a:{text}".encode(),
        combine_fn=lambda segments: b"||".join(segments),
        **kw,
    )


def test_edge_render_writes_script_transcript_and_audio(tmp_path: Path):
    artifacts = _backend().render("ep-1", "PROMPT", tmp_path, only_script=False)
    assert (tmp_path / "script.txt").read_text().startswith("[HOST_A]: Welcome")
    assert "HOST_A: Welcome to the brief." in (tmp_path / "transcript.md").read_text()
    audio = (tmp_path / "output.mp3").read_bytes()
    assert audio == b"a:Welcome to the brief.||a:Glad to be here."
    assert set(artifacts) == {"script", "transcript", "audio"}


def test_edge_only_script_skips_audio(tmp_path: Path):
    artifacts = _backend().render("ep-1", "PROMPT", tmp_path, only_script=True)
    assert (tmp_path / "script.txt").exists()
    assert not (tmp_path / "output.mp3").exists()
    assert "audio" not in artifacts


def test_edge_empty_dialogue_raises(tmp_path: Path):
    backend = EdgeTTSRenderBackend(
        BriefingConfig(id="daily"),
        script_fn=lambda prompt: "no speaker markers here",
        synth_fn=lambda text, voice: b"x",
        combine_fn=lambda segments: b"".join(segments),
    )
    with pytest.raises(RuntimeError, match="no .*dialogue lines"):
        backend.render("ep", "PROMPT", tmp_path)


def test_edge_validate_ok_with_injected_script_fn():
    assert _backend().validate() == []


def test_edge_validate_requires_openai_without_script_fn(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    backend = EdgeTTSRenderBackend(BriefingConfig(id="daily"))
    assert backend.validate() == ["OPENAI_API_KEY"]


def test_build_render_backend_selects_edge_vs_neuralnoise():
    assert isinstance(
        build_render_backend(BriefingConfig(id="d", render_backend="edge")),
        EdgeTTSRenderBackend,
    )
    assert isinstance(
        build_render_backend(BriefingConfig(id="d", render_backend="neuralnoise")),
        NeuralNoiseRenderBackend,
    )
