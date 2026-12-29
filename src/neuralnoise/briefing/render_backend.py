from __future__ import annotations

import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Literal, Protocol

from pydantic import ValidationError

from neuralnoise.briefing.models import DEFAULT_TEXT_MODEL, BriefingConfig
from neuralnoise.briefing.script import parse_dialogue_script
from neuralnoise.briefing.tts_edge import (
    DEFAULT_VOICES,
    CombineFn,
    SynthFn,
    synthesize_script,
)
from neuralnoise.llm import api_key_names
from neuralnoise.models import StudioConfig
from neuralnoise.studio import generate_podcast_episode
from neuralnoise.tts import TTSSetupError, check_providers

FAST_ELEVENLABS_MODEL = "eleven_v4_turbo"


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
        """What still has to be set up before this studio config can render."""
        missing = _missing_api_keys(studio_config.llm.model)
        for model in studio_config.llm.agent_models.values():
            missing.extend(_missing_api_keys(model))
        speakers = studio_config.speakers.values()
        if any(s.settings.provider == "elevenlabs" for s in speakers):
            missing.extend(_unset(("ELEVENLABS_API_KEY",)))
        try:
            check_providers(speakers)
        except TTSSetupError as exc:
            missing.append(str(exc))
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
                config=_apply_render_profile(studio_config, render_profile),
                format=audio_format,
                only_script=only_script,
            )
        except Exception as exc:
            raise RuntimeError(
                "NeuralNoise render backend failed. "
                "Check the studio config, required TTS credentials, and upstream model availability."
            ) from exc


ScriptFn = Callable[[str], str]


class EdgeTTSRenderBackend:
    """Render via a free LLM dialogue-script step + edge-tts synthesis.

    Unlike the NeuralNoise backend (which generates its own script.json), this
    backend turns the briefing prompt into a two-host dialogue, then synthesizes
    it with edge-tts, writing artifacts directly into the episode directory.
    The script LLM call and the synth/combine functions are injectable for tests.
    """

    def __init__(
        self,
        config: BriefingConfig,
        *,
        script_fn: ScriptFn | None = None,
        synth_fn: SynthFn | None = None,
        combine_fn: CombineFn | None = None,
        voices: dict[str, str] | None = None,
    ) -> None:
        self.config = config
        self._script_fn = script_fn
        self._synth_fn = synth_fn
        self._combine_fn = combine_fn
        self._voices = voices or DEFAULT_VOICES

    def validate(self) -> list[str]:
        # edge-tts is keyless; the dialogue-script step needs its model's key (unless
        # a script_fn is injected).
        if self._script_fn is not None:
            return []
        model = self._script_model()
        return _missing_api_keys(model if _names_provider(model) else f"openai:{model}")

    def _script_model(self) -> str:
        return self.config.model_for("script") or DEFAULT_TEXT_MODEL

    def render(
        self,
        episode_name: str,
        content_markdown: str,
        episode_dir: Path,
        *,
        only_script: bool = False,
    ) -> dict[str, Path]:
        script_fn = self._script_fn or self._generate_script
        dialogue = script_fn(content_markdown)
        script = parse_dialogue_script(dialogue, title=episode_name)
        if not script.lines:
            raise RuntimeError(
                "edge render: the generated script had no [HOST_A]/[HOST_B] dialogue lines."
            )

        episode_dir.mkdir(parents=True, exist_ok=True)
        script_path = episode_dir / "script.txt"
        transcript_path = episode_dir / "transcript.md"
        script_path.write_text(dialogue.strip() + "\n", encoding="utf-8")
        transcript_path.write_text(script.to_transcript() + "\n", encoding="utf-8")
        artifacts = {"script": script_path, "transcript": transcript_path}

        if not only_script:
            artifacts["audio"] = self.record(episode_dir)
        return artifacts

    def record(self, episode_dir: Path) -> Path:
        """Read the saved script of an episode aloud, continuing an unfinished recording."""
        dialogue = (episode_dir / "script.txt").read_text(encoding="utf-8")
        return synthesize_script(
            parse_dialogue_script(dialogue, title=episode_dir.name),
            self._voices,
            episode_dir / "output.mp3",
            synth_fn=self._synth_fn,
            combine_fn=self._combine_fn,
            pieces_dir=episode_dir / "voice",
        )

    def _generate_script(self, content_markdown: str) -> str:
        model = self._script_model()
        prompt = _build_script_prompt(
            content_markdown,
            detailed=self.config.detail_level == "detailed",
            style=self.config.narration_style,
        )
        return complete_text(model, prompt)


def complete_text(model: str, prompt: str) -> str:
    """One answer from an OpenAI model, or from ``<provider>:<model>`` for any other."""
    if _names_provider(model):
        import any_llm

        completion = any_llm.completion(
            model=model, messages=[{"role": "user", "content": prompt}]
        )
        text = completion.choices[0].message.content or ""
        # Local reasoning models can think out loud before the answer.
        return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()

    from openai import OpenAI

    return OpenAI().responses.create(model=model, input=prompt).output_text


def _names_provider(model: str) -> bool:
    """Whether ``model`` is an any-llm name (``ollama:qwen3``). A bare name, or a
    fine-tuned one (``ft:...``), is an OpenAI model."""
    return ":" in model and not model.startswith("ft:")


def _build_script_prompt(
    content_markdown: str, detailed: bool, *, style: str = "dialogue"
) -> str:
    """Build the spoken-script prompt for the edge backend.

    Two shapes share one coverage/length contract:
    - ``dialogue`` (default): two hosts (analyst + curious co-host).
    - ``narrator``: a single expert analyst monologue — no second host, no Q&A —
      so the words go to substance instead of filler questions (more detail per
      minute for a personal brief).

    The length guidance must agree with the digest's ``detail_level``: a hardcoded
    "keep it concise" here previously overrode the "cover each item in depth"
    directive baked into the briefing material, capping output length.
    """
    length_guidance = (
        "Produce a thorough, long-form script that covers EVERY item in the "
        "material below — every news story AND every email — each as its own "
        "multi-sentence segment with concrete specifics (names, numbers, dates) "
        "and why it matters. Do not skip any item; in particular do not drop the "
        "email items, and do not compress items into one-liners."
        if detailed
        else "Keep it concise and conversational."
    )
    if style == "narrator":
        framing = (
            "Write a single-narrator audio briefing from the material below, in the "
            "voice of one expert analyst speaking directly to the listener. There is "
            "NO second host and NO question-and-answer — do not invent a co-host or "
            "interview format. Start every paragraph with `[HOST_A]:` at the start of "
            "the line (one voice throughout)."
        )
    else:
        framing = (
            "Write a natural two-host audio dialogue from the material below. "
            "Mark every turn with `[HOST_A]:` or `[HOST_B]:` at the start of the line. "
            "HOST_A is the analyst; HOST_B is the curious co-host."
        )
    return (
        f"{framing} Ground every claim in the cited material. {length_guidance} "
        "Do not invent specifics or read out raw URLs. Quote only what the material "
        "says word for word; put everything else in your own words. Use plain spoken "
        "English, and skip stock phrases such as \"let's dive in\", \"delve\", "
        "\"game-changer\", \"in today's fast-paced world\" and \"it's important to "
        "note\".\n\n"
        f"{content_markdown}"
    )


def build_render_backend(config: BriefingConfig) -> RenderBackend:
    if config.render_backend == "edge":
        return EdgeTTSRenderBackend(config)
    return NeuralNoiseRenderBackend(config)


def validate_studio_config_path(path: Path) -> list[str]:
    if not path.exists():
        return [f"missing studio config: {path}"]
    return []


def load_studio_config(path: Path) -> StudioConfig:
    """The studio config at ``path``, or a ``ValueError`` that says what to fix."""
    if issues := validate_studio_config_path(path):
        raise ValueError(f"{issues[0]}. Create one with `nn init`.")
    text = path.read_text(encoding="utf-8")
    try:
        return StudioConfig.model_validate_json(text)
    except ValidationError as exc:
        hint = ""
        if re.search(r'"provider"\s*:\s*"(openai|hume)"', text):
            hint = (
                " OpenAI and Hume voices are no longer supported: use elevenlabs, kokoro "
                "or qwen (`nn init` writes a new config)."
            )
        problem = exc.errors()[0]["msg"]
        raise ValueError(f"{path} is not a valid studio config: {problem}.{hint}") from exc


def _unset(names: tuple[str, ...]) -> list[str]:
    """``names`` joined as one entry when none of them is set, else nothing."""
    if not names or any(os.getenv(name) for name in names):
        return []
    return [" or ".join(names)]


def _missing_api_keys(model: str) -> list[str]:
    try:
        return _unset(api_key_names(model))
    except ValueError as exc:
        return [f"valid model name ({exc})"]


def _apply_render_profile(
    config: StudioConfig, render_profile: Literal["balanced", "fast", "hq"]
) -> StudioConfig:
    """``fast`` swaps ElevenLabs voices to the turbo model. ``balanced`` and ``hq``
    keep the models in the studio config; local voices have one quality."""
    if render_profile != "fast":
        return config
    speakers = {}
    for speaker_id, speaker in config.speakers.items():
        settings = speaker.settings
        if settings.provider == "elevenlabs":
            settings = settings.model_copy(update={"voice_model": FAST_ELEVENLABS_MODEL})
        speakers[speaker_id] = speaker.model_copy(update={"settings": settings})
    return config.model_copy(update={"speakers": speakers})
