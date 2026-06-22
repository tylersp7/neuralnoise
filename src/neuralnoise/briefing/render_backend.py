from __future__ import annotations

from pathlib import Path
from typing import Literal, Protocol

from neuralnoise.briefing.models import BriefingConfig
from neuralnoise.models import Speaker, StudioConfig
from neuralnoise.studio import generate_podcast_episode


class RenderBackend(Protocol):
    def validate(self, studio_config: StudioConfig) -> list[str]:
        ...

    def render(
        self,
        episode_name: str,
        content_markdown: str,
        *,
        studio_config: StudioConfig,
        audio_format: Literal["mp3", "wav", "ogg"],
        only_script: bool,
        render_profile: Literal["balanced", "fast", "hq"],
    ) -> None:
        ...


class NeuralNoiseRenderBackend:
    def __init__(self, config: BriefingConfig) -> None:
        self.config = config

    def validate(self, studio_config: StudioConfig) -> list[str]:
        missing: list[str] = []
        for speaker in studio_config.speakers.values():
            missing.extend(_speaker_env_requirements(speaker))
        return sorted(set(missing))

    def render(
        self,
        episode_name: str,
        content_markdown: str,
        *,
        studio_config: StudioConfig,
        audio_format: Literal["mp3", "wav", "ogg"],
        only_script: bool,
        render_profile: Literal["balanced", "fast", "hq"],
    ) -> None:
        try:
            generate_podcast_episode(
                episode_name,
                content_markdown,
                config=studio_config,
                format=audio_format,
                only_script=only_script,
                render_profile=render_profile,
            )
        except Exception as exc:
            raise RuntimeError(
                "NeuralNoise render backend failed. "
                "Check the studio config, required TTS credentials, and upstream model availability."
            ) from exc


def build_render_backend(config: BriefingConfig) -> RenderBackend:
    return NeuralNoiseRenderBackend(config)


def validate_studio_config_path(path: Path) -> list[str]:
    if not path.exists():
        return [f"missing studio config: {path}"]
    return []


def _speaker_env_requirements(speaker: Speaker) -> list[str]:
    if speaker.settings.provider == "openai":
        return ["OPENAI_API_KEY"]
    if speaker.settings.provider == "elevenlabs":
        return ["ELEVENLABS_API_KEY"]
    if speaker.settings.provider == "hume":
        return ["HUME_API_KEY"]
    return []
