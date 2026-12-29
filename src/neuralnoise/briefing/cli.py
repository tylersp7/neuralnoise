from __future__ import annotations

from datetime import datetime, timezone
from functools import partial
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import shlex
import subprocess
from pathlib import Path
from typing import Literal, NoReturn
from urllib.parse import parse_qsl, urlencode, urlsplit
from xml.sax.saxutils import escape

import typer

from neuralnoise.briefing.articles import needs_article, read_articles
from neuralnoise.briefing.audit import (
    collect_history_row,
    latest_episode_dir,
    recent_episode_dirs,
    render_audit_index,
    render_history_index,
    render_audit_summary,
    validation_ok,
)
from neuralnoise.briefing.config import (
    DEFAULT_CONFIG_PATH,
    load_config,
    write_starter_config,
)
from neuralnoise.briefing.feed import publish_feed
from neuralnoise.briefing.ingest import (
    IngestReport,
    _find_media_sidecar,
    _resolve_google_oauth_paths,
    _local_whisper_available,
    _openai_whisper_available,
    _transcribe_media_local,
    _whisper_cpp_present_without_model,
    ingest_source,
    ingest_sources_with_report,
    score_items,
    write_ingest_report,
)
from neuralnoise.briefing.blueprints import coverage_gaps, item_kind
from neuralnoise.briefing.models import (
    DEFAULT_TEXT_MODEL,
    OPENAI_SHUTDOWNS,
    BriefingConfig,
    BriefingItem,
    BriefingNote,
)
from neuralnoise.briefing.notify import BriefRunSummary, notify as send_notification
from neuralnoise.briefing.render_verify import (
    AudioCheck,
    check_audio_completeness,
    diff_script_vs_transcript,
)
from neuralnoise.briefing.planner import build_episode_plan, write_episode_artifacts
from neuralnoise.briefing.preferences import PreferenceProfile, Rating, build_profile
from neuralnoise.briefing.query import (
    render_context_report,
    search_briefing_context,
    synthesize_answer,
)
from neuralnoise.briefing.render_backend import (
    EdgeTTSRenderBackend,
    build_render_backend,
    complete_text,
    load_studio_config,
    validate_studio_config_path,
)
from neuralnoise.briefing.reporting import (
    write_citation_appendix,
    write_episode_html,
    write_episode_packet,
)
from neuralnoise.briefing.rendering import copy_rendered_artifacts, write_transcript_markdown
from neuralnoise.briefing.source_status import summarize_source_status
from neuralnoise.briefing.storage import (
    BriefingStore,
    display_note_id,
    item_from_row,
    note_from_row,
)
from neuralnoise.briefing.tts_edge import VoiceError
from neuralnoise.briefing.validation import (
    validate_rendered_script_citations,
    write_validation_report,
)
from neuralnoise.briefing.video_render import make_video
from neuralnoise.briefing.video_script import read_video_script, stories_in, write_video_script

app = typer.Typer(help="Build local personal audio briefings.")
note_app = typer.Typer(help="Manage saved briefing notes.")
source_app = typer.Typer(help="Inspect briefing source health.")
app.add_typer(note_app, name="note")
app.add_typer(source_app, name="source")

GOOGLE_OAUTH_SCOPES = sorted(
    {
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/calendar.readonly",
        "https://www.googleapis.com/auth/tasks.readonly",
    }
)


@app.command()
def init(
    config_path: Path = typer.Option(
        DEFAULT_CONFIG_PATH,
        "--config",
        help="Path for the briefing TOML config.",
    ),
    force: bool = typer.Option(False, help="Overwrite an existing briefing config."),
):
    """Create starter briefing config and local state directory."""
    created = write_starter_config(config_path, force=force)
    config = load_config(config_path)
    store = BriefingStore(config.database_path)
    store.init()
    store.upsert_sources(config.id, config.sources)

    if created:
        typer.secho(f"Created briefing config at {config_path}", fg=typer.colors.GREEN)
    else:
        typer.secho(f"Briefing config already exists at {config_path}", fg=typer.colors.YELLOW)
    typer.echo(f"Initialized briefing database at {config.database_path}")


@app.command()
def ingest(
    config_path: Path = typer.Option(
        DEFAULT_CONFIG_PATH,
        "--config",
        help="Path to the briefing TOML config.",
    ),
    dry_run: bool = typer.Option(False, help="Fetch and rank items without storing."),
):
    """Fetch and rank briefing source items."""
    config = load_config(config_path)
    items, report = ingest_sources_with_report(config, continue_on_error=True)

    if not dry_run:
        store = BriefingStore(config.database_path)
        store.init()
        store.upsert_sources(config.id, config.sources)
        store.upsert_items(config.id, items)
        write_ingest_report(report, _latest_ingest_report_path(config))

    typer.echo(f"Fetched {len(items)} item(s)")
    typer.echo(f"Ingest duration: {report.total_duration_seconds:.2f}s")
    _report_source_failures(report)
    for item in items[: config.max_items]:
        typer.echo(f"{item.score:5.2f}  {item.source_label}: {item.title}")


@app.command()
def email_test(
    config_path: Path = typer.Option(
        DEFAULT_CONFIG_PATH,
        "--config",
        help="Path to the briefing TOML config.",
    ),
    source_id: str | None = typer.Option(
        None,
        "--source-id",
        help="Specific IMAP source id to test.",
    ),
    limit: int = typer.Option(10, help="Maximum fetched email items to display."),
    store_items: bool = typer.Option(False, help="Persist fetched email items."),
):
    """Test a configured IMAP source using read-only mailbox access."""
    config = load_config(config_path)
    imap_sources = [source for source in config.sources if source.type == "imap"]
    if source_id:
        imap_sources = [source for source in imap_sources if source.id == source_id]
    if not imap_sources:
        typer.secho("No matching IMAP sources configured.", fg=typer.colors.RED)
        raise typer.Exit(1)

    store = BriefingStore(config.database_path)
    if store_items:
        store.init()
        store.upsert_sources(config.id, config.sources)

    for source in imap_sources:
        typer.echo(f"Testing IMAP source {source.id} ({source.label})")
        try:
            items = score_items(ingest_source(source), config)
        except Exception as exc:
            typer.secho(f"IMAP test failed for {source.id}: {exc}", fg=typer.colors.RED)
            raise typer.Exit(1) from exc

        if store_items:
            store.upsert_items(config.id, items)

        typer.echo(f"Fetched {len(items)} item(s)")
        for item in items[:limit]:
            typer.echo(f"{item.score:5.2f}  {item.title}")


@app.command("google-oauth-setup")
def google_oauth_setup(
    config_path: Path = typer.Option(
        DEFAULT_CONFIG_PATH,
        "--config",
        help="Path to the briefing TOML config.",
    ),
    source_id: str | None = typer.Option(
        None,
        "--source-id",
        help="Specific Gmail or Google Calendar source id to bootstrap.",
    ),
):
    """Run the read-only Google OAuth flow for Gmail/Calendar sources."""
    config = load_config(config_path)
    google_sources = [
        source
        for source in config.sources
        if source.type in {"gmail", "google_calendar", "google_tasks"}
    ]
    if source_id:
        google_sources = [source for source in google_sources if source.id == source_id]
    if not google_sources:
        typer.secho("No matching Google OAuth sources configured.", fg=typer.colors.RED)
        raise typer.Exit(1)

    source = google_sources[0]
    token_path, client_secret_path = _resolve_google_oauth_paths(source)
    if not client_secret_path.exists():
        typer.secho(
            f"Google OAuth client secret not found at {client_secret_path}.",
            fg=typer.colors.RED,
        )
        raise typer.Exit(1)
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow  # type: ignore[import-not-found]
    except ImportError as exc:
        typer.secho(
            "google-auth-oauthlib is not installed in this environment.",
            fg=typer.colors.RED,
        )
        raise typer.Exit(1) from exc

    flow = InstalledAppFlow.from_client_secrets_file(
        str(client_secret_path),
        GOOGLE_OAUTH_SCOPES,
    )
    credentials = flow.run_local_server(port=0)
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(credentials.to_json(), encoding="utf-8")
    typer.secho(f"Stored Google OAuth token at {token_path}", fg=typer.colors.GREEN)


@app.command()
def run(
    config_path: Path = typer.Option(
        DEFAULT_CONFIG_PATH,
        "--config",
        help="Path to the briefing TOML config.",
    ),
    dry_run: bool = typer.Option(False, help="Build the episode plan without writing."),
    render: bool = typer.Option(False, help="Render the episode with NeuralNoise."),
    only_script: bool = typer.Option(
        False,
        "--only-script",
        help="When rendering, generate the script without audio.",
    ),
    audio_format: Literal["mp3", "wav", "ogg"] = typer.Option(
        "mp3",
        help="Audio format to export when rendering.",
    ),
    update_feed: bool = typer.Option(
        True,
        "--feed/--no-feed",
        help="Publish the local RSS feed after writing the briefing.",
    ),
    studio_config: Path = typer.Option(
        Path("neuralnoise.json"),
        help="NeuralNoise studio config used for rendering.",
    ),
    render_profile: Literal["balanced", "fast", "hq"] | None = typer.Option(
        None,
        help="Render profile for TTS quality/speed.",
    ),
    citation_strict: bool = typer.Option(
        False,
        "--citation-strict",
        help="Fail the run when the script cites an unknown source or, with the "
        "neuralnoise backend, leaves one out.",
    ),
    verify_audio_strict: bool = typer.Option(
        False,
        "--verify-audio-strict",
        help="Fail the run when rendered audio is too short for its script "
        "(default: warn + notify, never skip the brief).",
    ),
):
    """Build a daily briefing bundle and optionally render it."""
    config = load_config(config_path)
    store = BriefingStore(config.database_path)
    store.init()
    profile = _load_preference_profile(config, store)
    items, ingest_report = ingest_sources_with_report(
        config, continue_on_error=True, profile=profile
    )
    source_warnings = _report_source_failures(ingest_report)
    notes = [note_from_row(config.id, row) for row in store.list_notes(config.id, limit=config.max_notes)]
    episode = build_episode_plan(
        config, items, notes=notes, expand=partial(_expand_articles, config)
    )

    for gap in coverage_gaps(config.template, episode.items, items):
        typer.echo(f"⚠ coverage gap: {gap}")

    if dry_run:
        typer.echo(episode.content_markdown)
        return

    store.upsert_sources(config.id, config.sources)
    store.upsert_items(config.id, items)
    store.upsert_items(config.id, episode.items)  # with the articles that were read
    store.save_episode(config.id, episode)

    episode_dir = write_episode_artifacts(config, episode)
    write_ingest_report(ingest_report, episode_dir / "ingest_report.json")
    write_ingest_report(ingest_report, _latest_ingest_report_path(config))
    write_citation_appendix(episode, episode_dir / "citation_appendix.md")
    write_episode_packet(episode, episode_dir / "episode_packet.md")
    write_episode_html(episode, episode_dir / "summary.html")
    typer.secho(f"Wrote briefing bundle to {episode_dir}", fg=typer.colors.GREEN)

    audio_check = None
    render_warnings = source_warnings
    feed_url: str | None = None
    try:
        if render and config.render_backend == "edge":
            backend = build_render_backend(config)
            missing_render_envs = backend.validate()
            if missing_render_envs:
                typer.secho(
                    "Render prerequisites missing: " + ", ".join(missing_render_envs),
                    fg=typer.colors.RED,
                )
                raise typer.Exit(1)
            artifacts = backend.render(
                episode.name, episode.content_markdown, episode_dir, only_script=True
            )
            typer.echo("Rendered artifacts:")
            for label, path in artifacts.items():
                typer.echo(f"- {label}: {path}")
            # Validate citations against the edge backend's plain-text script. Gate on
            # *invalid* (hallucinated) labels, not coverage — a digest deliberately
            # speaks only a subset of selected items, so missing_labels is expected.
            validation = validate_rendered_script_citations(episode, episode_dir / "script.txt")
            write_validation_report(validation, episode_dir / "render_validation.json")
            write_citation_appendix(
                episode, episode_dir / "citation_appendix.md", validation=validation
            )
            write_episode_html(episode, episode_dir / "summary.html", validation=validation)
            if validation.invalid_labels:
                typer.secho(
                    "Rendered script cites unknown labels: "
                    + ", ".join(f"[{label}]" for label in validation.invalid_labels),
                    fg=typer.colors.RED if citation_strict else typer.colors.YELLOW,
                )
                if citation_strict:
                    raise typer.Exit(1)
            else:
                typer.secho("Validated rendered script citations", fg=typer.colors.GREEN)
            # Audio integrity: a complete script can still render SHORT audio
            # (edge-tts truncation, 2026-06-24). Flag it instead of shipping silently.
            if not only_script:
                audio_check = _record_episode(config, backend, episode_dir)
                if not audio_check.ok:
                    render_warnings.append(audio_check.summary)
                    if verify_audio_strict:
                        raise typer.Exit(1)
            typer.secho("Rendered briefing with edge-tts", fg=typer.colors.GREEN)
        elif render:
            try:
                studio = load_studio_config(studio_config)
            except ValueError as exc:
                typer.secho(str(exc), fg=typer.colors.RED)
                raise typer.Exit(1) from exc
            backend = build_render_backend(config)
            missing_render_envs = backend.validate(studio)
            if missing_render_envs:
                typer.secho(
                    "Render prerequisites missing: " + ", ".join(missing_render_envs),
                    fg=typer.colors.RED,
                )
                raise typer.Exit(1)
            backend.render(
                episode.name,
                episode.content_markdown,
                studio_config=studio,
                audio_format=audio_format,
                only_script=only_script,
                render_profile=render_profile or config.default_render_profile,
            )
            copied = copy_rendered_artifacts(
                episode.name,
                episode_dir,
                audio_format=audio_format,
            )
            if copied:
                typer.echo("Copied render artifacts:")
                for path in copied:
                    typer.echo(f"- {path}")
            script_path = episode_dir / "script.json"
            transcript_path = write_transcript_markdown(script_path, episode_dir / "transcript.md")
            if transcript_path is not None:
                typer.echo(f"Wrote transcript to {transcript_path}")
            validation = validate_rendered_script_citations(episode, script_path)
            write_validation_report(validation, episode_dir / "render_validation.json")
            write_citation_appendix(
                episode,
                episode_dir / "citation_appendix.md",
                validation=validation,
            )
            write_episode_html(
                episode,
                episode_dir / "summary.html",
                validation=validation,
            )
            if validation.ok:
                typer.secho("Validated rendered script citations", fg=typer.colors.GREEN)
            else:
                problems = [
                    f"{problem}: " + ", ".join(f"[{label}]" for label in labels)
                    for problem, labels in (
                        ("cites unknown sources", validation.invalid_labels),
                        ("is missing citation labels", validation.missing_labels),
                    )
                    if labels
                ]
                typer.secho(
                    "Rendered script " + "; ".join(problems),
                    fg=typer.colors.YELLOW if not citation_strict else typer.colors.RED,
                )
                if citation_strict:
                    raise typer.Exit(1)
            typer.secho("Rendered briefing with NeuralNoise", fg=typer.colors.GREEN)

        if update_feed:
            feed_path = publish_feed(config, store)
            feed_url = f"{config.feed_base_url.rstrip('/')}/briefings/latest/output.mp3"
            typer.secho(f"Wrote feed to {feed_path}", fg=typer.colors.GREEN)
    except typer.Exit:
        raise  # intentional abort (missing env / strict gate) — already logged loud
    except VoiceError as exc:
        _notify_run(config, episode, status="failed", error=str(exc))
        _exit_unfinished_audio(exc)
    except Exception as exc:  # genuine crash — alert, then propagate
        _notify_run(config, episode, status="failed", error=str(exc))
        raise

    _notify_run(
        config,
        episode,
        status="warning" if render_warnings else "ok",
        audio_check=audio_check,
        warnings=render_warnings,
        url=feed_url,
    )


def _notify_run(
    config,
    episode,
    *,
    status: str,
    audio_check=None,
    warnings: list[str] | None = None,
    url: str | None = None,
    error: str | None = None,
) -> None:
    """Build a run summary and dispatch it (a no-op unless ``notify_on`` matches
    the status and a channel's env vars are set). News vs email is inferred from
    each item's source type."""
    source_types = {s.id: s.type for s in config.sources}
    email_kinds = {"imap", "gmail"}
    news_kinds = {"rss", "google_news", "github_releases", "reddit", "hackernews", "website"}
    summary = BriefRunSummary(
        status=status,
        item_count=len(episode.items),
        news_count=sum(1 for it in episode.items if source_types.get(it.source_id) in news_kinds),
        email_count=sum(1 for it in episode.items if source_types.get(it.source_id) in email_kinds),
        duration_seconds=audio_check.actual_seconds if audio_check else None,
        audio_ratio=audio_check.ratio if audio_check else None,
        url=url,
        warnings=list(warnings or []),
        error=error,
    )
    sent = send_notification(summary, config)
    if sent:
        typer.secho(f"Notified: {', '.join(sent)}", fg=typer.colors.BLUE)


def _report_source_failures(report: IngestReport) -> list[str]:
    """Say which sources failed. Stops only when none of them worked."""
    failures = [
        f"{source.source_id}: {source.error}" for source in report.source_reports if source.error
    ]
    if failures:
        typer.secho("Source failures: " + "; ".join(failures), fg=typer.colors.YELLOW)
        if len(failures) == len(report.source_reports):
            typer.secho("Every source failed, so there is nothing to brief.", fg=typer.colors.RED)
            raise typer.Exit(1)
    return [f"Source failed: {failure}" for failure in failures]


def _expand_articles(config: BriefingConfig, items: list[BriefingItem]) -> list[BriefingItem]:
    if not config.read_articles:
        return items
    expanded = read_articles(items, config)
    read = sum(old.content != new.content for old, new in zip(items, expanded, strict=True))
    if read or any(map(needs_article, items)):
        typer.echo(f"Read {read} full article(s) behind the headlines")
    return expanded


def _record_episode(
    config: BriefingConfig, backend: EdgeTTSRenderBackend, episode_dir: Path
) -> AudioCheck:
    """Read the saved script aloud and check the length of the result."""
    audio_path = backend.record(episode_dir)
    typer.echo(f"- audio: {audio_path}")
    check = check_audio_completeness(
        (episode_dir / "script.txt").read_text(encoding="utf-8"),
        audio_path,
        min_ratio=config.min_audio_ratio,
    )
    (episode_dir / "audio_check.json").write_text(
        json.dumps(check.__dict__, indent=2), encoding="utf-8"
    )
    typer.secho(check.summary, fg=typer.colors.GREEN if check.ok else typer.colors.RED)
    return check


def _exit_unfinished_audio(error: VoiceError) -> NoReturn:
    typer.secho(
        f"The voice service stopped answering ({error}). The script and the finished parts "
        "are saved: run `nn brief audio` later to continue.",
        fg=typer.colors.RED,
    )
    raise typer.Exit(1) from error


@app.command()
def audio(
    config_path: Path = typer.Option(
        DEFAULT_CONFIG_PATH, "--config", help="Path to the briefing TOML config."
    ),
    episode: str = typer.Option("latest", help="Episode dir under output_dir, or 'latest'."),
    update_feed: bool = typer.Option(
        True, "--feed/--no-feed", help="Publish the local RSS feed afterwards."
    ),
):
    """Read an episode's saved script aloud with the Edge voice, without writing a new one."""
    config = load_config(config_path)
    episode_dir = config.output_dir / episode
    if episode == "latest":
        episode_dir = latest_episode_dir(config.output_dir) or episode_dir
    if not (episode_dir / "script.txt").exists():
        typer.secho(f"No script at {episode_dir / 'script.txt'}", fg=typer.colors.RED)
        raise typer.Exit(1)
    try:
        _record_episode(config, EdgeTTSRenderBackend(config), episode_dir)
    except VoiceError as exc:
        _exit_unfinished_audio(exc)
    except ImportError as exc:
        typer.secho(
            "The Edge voice is not installed: run `uv sync --extra edge`.", fg=typer.colors.RED
        )
        raise typer.Exit(1) from exc
    if update_feed:
        store = BriefingStore(config.database_path)
        store.init()
        typer.secho(f"Wrote feed to {publish_feed(config, store)}", fg=typer.colors.GREEN)


@app.command(name="verify-audio")
def verify_audio(
    config_path: Path = typer.Option(
        DEFAULT_CONFIG_PATH, "--config", help="Path to the briefing TOML config."
    ),
    episode: str = typer.Option(
        "latest", help="Episode dir under output_dir, or 'latest'."
    ),
    min_run: int = typer.Option(
        4, help="Min consecutive missing words to report as a dropped run."
    ),
):
    """Deep audio audit: transcribe a rendered episode with local whisper and
    diff it against the script to surface any narration the TTS dropped (the
    2026-06-24 post-mortem, packaged — cron it weekly)."""
    config = load_config(config_path)
    episode_dir = config.output_dir / episode
    if episode == "latest":
        episode_dir = latest_episode_dir(config.output_dir) or episode_dir
    script_path = episode_dir / "script.txt"
    audio_path = episode_dir / "output.mp3"
    for label, path in (("audio", audio_path), ("script", script_path)):
        if not path.exists():
            typer.secho(f"No {label} at {path}", fg=typer.colors.RED)
            raise typer.Exit(1)
    if not _local_whisper_available():
        typer.secho(
            "Local whisper unavailable — install openai-whisper (`whisper`) or "
            "point WHISPER_CPP_MODEL at a GGML model for whisper.cpp (`whisper-cli`).",
            fg=typer.colors.RED,
        )
        raise typer.Exit(1)
    typer.echo(f"Transcribing {audio_path} with local whisper …")
    transcript = _transcribe_media_local(audio_path)
    diff = diff_script_vs_transcript(
        script_path.read_text(encoding="utf-8"), transcript, min_run=min_run
    )
    typer.echo(
        f"script words={diff.script_words}  audio words={diff.audio_words}  "
        f"gap={diff.gap}  match={diff.ratio:.1%}"
    )
    if diff.missing_runs:
        typer.secho(f"{len(diff.missing_runs)} dropped run(s) in the audio:", fg=typer.colors.RED)
        for index, run in enumerate(diff.missing_runs, start=1):
            typer.echo(f"  [{index}] {run}")
        raise typer.Exit(1)
    typer.secho("No dropped runs — audio matches the script.", fg=typer.colors.GREEN)


@app.command()
def video(
    story: str | None = typer.Argument(
        None, help="The story's label, such as S2. Leave it out to list the stories."
    ),
    config_path: Path = typer.Option(
        DEFAULT_CONFIG_PATH, "--config", help="Path to the briefing TOML config."
    ),
    episode: str = typer.Option("latest", help="Episode dir under output_dir, or 'latest'."),
    script_only: bool = typer.Option(
        False, "--script-only", help="Write the script and stop, so you can edit it first."
    ),
    rewrite: bool = typer.Option(
        False, "--rewrite", help="Write a new script, replacing the saved one."
    ),
):
    """Make a short explainer video with captions from one story of an episode."""
    config = load_config(config_path)
    episode_dir = config.output_dir / episode
    if episode == "latest":
        episode_dir = latest_episode_dir(config.output_dir) or episode_dir
    try:
        stories = stories_in(episode_dir)
    except ValueError as exc:
        _stop(str(exc))

    if story is None:
        for label, item in stories.items():
            typer.echo(f"{label:>4}  {item.title} ({item.source_label})")
        typer.echo("\nPick one: nn brief video S1")
        return
    label = story.upper()
    if label not in stories:
        _stop(f"{episode_dir.name} has no story {label}. Run `nn brief video` to list them.")
    item = stories[label]
    privacy = _story_privacy(config, item)
    if privacy == "private":
        # A scam email would also become a video that repeats its request.
        _stop(f"{label} comes from {item.source_label}. Videos are for stories you can share.")
    if privacy == "unknown":
        typer.secho(
            f"{label} comes from {item.source_label}, which may be private. Check the video "
            "before you share it.",
            fg=typer.colors.YELLOW,
        )

    # Named after the story too: a rebuilt episode can give its label to another one.
    story_id = hashlib.sha256(f"{item.source_id} {item.id}".encode()).hexdigest()[:8]
    folder = episode_dir / "videos" / f"{label}-{story_id}"
    saved = folder / "video.json"
    reused = saved.exists() and not rewrite
    if reused:
        script, problems = read_video_script(saved.read_text(encoding="utf-8"), item)
    else:
        model = config.model_for("script") or DEFAULT_TEXT_MODEL
        typer.echo(f"Writing the script with {model} ...")
        try:
            script, problems = write_video_script(
                item, lambda prompt: complete_text(model, prompt)
            )
        except Exception as exc:  # a missing key, no network, an unknown model
            _stop(f"{model} did not answer: {exc}")
        if script is not None:
            # The newest folder is the latest episode, so leave this one's date alone.
            before = episode_dir.stat()
            folder.mkdir(parents=True, exist_ok=True)
            os.utime(episode_dir, ns=(before.st_atime_ns, before.st_mtime_ns))
            saved.write_text(script.model_dump_json(indent=2) + "\n", encoding="utf-8")
    if script is None or problems:
        for problem in problems:
            typer.echo(f"- {problem}")
        _stop(
            f"Fix these in {saved} and run this again, or add --rewrite for a new script."
            if reused or script is not None
            else "The model did not write a usable script. Run this again."
        )
    if script_only:
        typer.secho(f"Wrote {saved}. Edit it, then run this without --script-only.", fg=typer.colors.GREEN)
        return

    typer.echo("Recording the voice. The free service can take a minute or more ...")
    link = _short_link(item.url) if privacy == "public" else ""
    try:
        out = make_video(
            script, folder, source=item.source_label, link=link, credit=config.video_credit,
            progress=typer.echo,
        )
    except ImportError as exc:
        _stop(f"Videos need two more packages: uv sync --extra edge --extra video ({exc})")
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        _stop(f"The video was not made: {exc}")
    typer.secho(f"Wrote {out}", fg=typer.colors.GREEN)
    typer.echo(
        "Its numbers and quotes are in the story. Watch it before you share it: the rest of "
        "the wording is not checked."
    )


def _story_privacy(config, item) -> Literal["public", "private", "unknown"]:
    """Whether a story can go in a video, from the type of its source."""
    types = {source.id: source.type for source in config.sources}
    source_type, kind = types.get(item.source_id), item_kind(item)
    if source_type is None:
        # A saved note, or a source that left the config, so nothing says what it was.
        return "unknown" if item.source_id == "note" else "private"
    if (item.url or "").startswith("mailto:"):
        return "private"
    if source_type in {"imap", "gmail", "google_calendar", "google_tasks"} or kind in {
        "email", "calendar", "tasks",
    }:
        return "private"
    if kind in {"news", "youtube"} or source_type in {
        "rss", "google_news", "github_releases", "website", "youtube", "reddit", "hackernews",
    }:
        return "public"
    return "unknown"


def _short_link(url: str | None) -> str:
    """A link short enough to read and type: no tracking, or only the site if it is long."""
    parts = urlsplit(url or "")
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if not k.startswith("utm_")])
    site = parts.netloc.removeprefix("www.")
    link = f"{site}{parts.path}" + (f"?{query}" if query else "")
    return link if len(link) <= 80 else site


def _stop(message: str) -> NoReturn:
    typer.secho(message, fg=typer.colors.RED)
    raise typer.Exit(1)


@app.command()
def feed(
    config_path: Path = typer.Option(
        DEFAULT_CONFIG_PATH,
        "--config",
        help="Path to the briefing TOML config.",
    ),
    limit: int = typer.Option(50, help="Maximum saved episodes to include."),
):
    """Publish a local RSS XML feed from saved briefing episodes."""
    config = load_config(config_path)
    store = BriefingStore(config.database_path)
    store.init()
    feed_path = publish_feed(config, store, limit=limit)
    typer.secho(f"Wrote feed to {feed_path}", fg=typer.colors.GREEN)


@app.command()
def audit(
    episode: str | None = typer.Argument(
        None,
        help="Episode directory name under output/briefings. Defaults to the latest episode.",
    ),
    config_path: Path = typer.Option(
        DEFAULT_CONFIG_PATH,
        "--config",
        help="Path to the briefing TOML config.",
    ),
    all: bool = typer.Option(
        False,
        "--all",
        help="Show a compact audit view across recent episodes.",
    ),
    limit: int = typer.Option(
        10,
        "--limit",
        help="Maximum recent episodes to include with --all.",
    ),
):
    """Print a compact audit summary for a briefing episode."""
    config = load_config(config_path)
    if all:
        typer.echo(render_audit_index(recent_episode_dirs(config.output_dir, limit=limit)))
        return

    if episode:
        episode_dir = config.output_dir / episode
    else:
        episode_dir = latest_episode_dir(config.output_dir)
        if episode_dir is None:
            typer.secho("No briefing episodes found.", fg=typer.colors.RED)
            raise typer.Exit(1)

    if not episode_dir.exists():
        typer.secho(f"Episode not found: {episode_dir}", fg=typer.colors.RED)
        raise typer.Exit(1)

    typer.echo(render_audit_summary(episode_dir))


@app.command()
def history(
    config_path: Path = typer.Option(
        DEFAULT_CONFIG_PATH,
        "--config",
        help="Path to the briefing TOML config.",
    ),
    limit: int = typer.Option(10, help="Maximum recent briefing runs to include."),
):
    """Show recent briefing runs with audit status."""
    config = load_config(config_path)
    store = BriefingStore(config.database_path)
    store.init()
    episodes = store.list_episodes(config.id, limit=limit)
    rows = [
        collect_history_row(
            episode_name=str(row["name"]),
            created_at=str(row["created_at"]),
            episode_dir=config.output_dir / str(row["name"]),
        )
        for row in episodes
    ]
    typer.echo(render_history_index(rows))


@app.command()
def doctor(
    config_path: Path = typer.Option(
        DEFAULT_CONFIG_PATH,
        "--config",
        help="Path to the briefing TOML config.",
    ),
    skip_ingest: bool = typer.Option(
        False,
        "--skip-ingest",
        help="Skip live source ingest checks.",
    ),
    studio_config: Path = typer.Option(
        Path("neuralnoise.json"),
        help="Studio config used for render preflight checks.",
    ),
):
    """Run a preflight check for the current briefing workspace."""
    config = load_config(config_path)
    store = BriefingStore(config.database_path)
    store.init()
    store.upsert_sources(config.id, config.sources)

    lines = [
        f"Workspace: {config.id}",
        f"Template: {config.template}",
        f"Render backend: {config.render_backend}",
        f"Default render profile: {config.default_render_profile}",
        f"Media transcription provider: {config.media_transcription_provider}",
        f"Configured sources: {len(config.sources)}",
        "",
        "Checks:",
    ]

    source_rows = store.list_source_rows(config.id)
    source_statuses = []
    for row in source_rows:
        last_fetched_at = (
            datetime.fromisoformat(str(row["last_fetched_at"]))
            if row["last_fetched_at"] is not None
            else None
        )
        summary = summarize_source_status(
            source_id=display_note_id(config.id, str(row["id"])),
            label=str(row["label"]),
            source_type=str(row["type"]),
            enabled=bool(row["enabled"]),
            item_count=int(row["item_count"]),
            last_fetched_at=last_fetched_at,
            stale_after_hours=config.stale_after_hours,
        )
        source_statuses.append(summary.status)
    lines.append(
        "- Source health: "
        + (", ".join(source_statuses) if source_statuses else "no configured sources")
    )

    missing_envs: list[str] = []
    whisper_cpp_model_missing = False
    for source in config.sources:
        if not source.enabled:
            continue
        if source.type == "imap":
            for env_name in [source.username_env, source.password_env]:
                if env_name and not os.getenv(env_name):
                    missing_envs.append(env_name)
        if source.type in {"gmail", "google_calendar", "google_tasks"}:
            token_path, client_secret_path = _resolve_google_oauth_paths(source)
            if not client_secret_path.exists():
                missing_envs.append(str(client_secret_path))
            if not token_path.exists():
                missing_envs.append(str(token_path))
        if source.type == "media" and _find_media_sidecar(source.path) is None:
            if config.media_transcription_provider == "openai" and not os.getenv("OPENAI_API_KEY"):
                missing_envs.append("OPENAI_API_KEY")
            elif config.media_transcription_provider == "local" and not _local_whisper_available():
                missing_envs.append("whisper")
            elif (
                config.media_transcription_provider == "auto"
                and not _local_whisper_available()
                and not os.getenv("OPENAI_API_KEY")
            ):
                missing_envs.extend(["whisper", "OPENAI_API_KEY"])
            if (
                config.media_transcription_provider in {"local", "auto"}
                and not _openai_whisper_available()
                and _whisper_cpp_present_without_model()
            ):
                whisper_cpp_model_missing = True
    lines.append(
        "- Credentials: "
        + ("missing " + ", ".join(sorted(set(missing_envs))) if missing_envs else "ok")
    )
    if whisper_cpp_model_missing:
        lines.append(
            "  ↳ whisper.cpp (whisper-cli) is installed but WHISPER_CPP_MODEL is unset or "
            "missing — download a ggml .bin and set WHISPER_CPP_MODEL, or install openai-whisper."
        )

    script_model = (config.model_for("script") or "").removeprefix("openai:")
    if script_model in OPENAI_SHUTDOWNS:
        lines.append(
            f"- Script model: {script_model} stops working on {OPENAI_SHUTDOWNS[script_model]}. "
            f'Set script = "{DEFAULT_TEXT_MODEL}" under [briefing.models].'
        )

    backend = build_render_backend(config)
    if config.render_backend == "edge":
        # edge-tts is keyless and ignores the studio config; only the
        # dialogue-script step needs OPENAI_API_KEY.
        studio_config_issues = []
        studio_missing_envs = backend.validate()
        if studio_missing_envs:
            studio_config_issues.append(
                "missing render credentials: " + ", ".join(sorted(set(studio_missing_envs)))
            )
    else:
        studio_config_issues = validate_studio_config_path(studio_config)
        if studio_config.exists():
            try:
                studio_missing_envs = backend.validate(load_studio_config(studio_config))
            except ValueError as exc:
                studio_missing_envs = []
                studio_config_issues.append(str(exc))
            if studio_missing_envs:
                studio_config_issues.append(
                    "missing render credentials: " + ", ".join(sorted(set(studio_missing_envs)))
                )
    lines.append(
        "- Render preflight: "
        + ("ok" if not studio_config_issues else "; ".join(studio_config_issues))
    )

    if skip_ingest:
        lines.append("- Ingest check: skipped")
    else:
        _, report = ingest_sources_with_report(config, continue_on_error=True)
        ingest_failures = [source for source in report.source_reports if source.error]
        ok_count = len([source for source in report.source_reports if not source.error])
        lines.append(
            "- Ingest check: "
            + (
                f"{ok_count} ok in {report.total_duration_seconds:.2f}s"
                if not ingest_failures
                else f"{ok_count} ok, {len(ingest_failures)} failed in {report.total_duration_seconds:.2f}s; "
                + "; ".join(f"{source.source_id}: {source.error}" for source in ingest_failures)
            )
        )

    latest_episode = store.list_episodes(config.id, limit=1)
    if latest_episode:
        latest_name = str(latest_episode[0]["name"])
        validation_path = config.output_dir / latest_name / "render_validation.json"
        if validation_path.exists():
            validation = json.loads(validation_path.read_text(encoding="utf-8"))
            latest_status = (
                "passed" if validation_ok(validation, validation_path.parent) else "failed"
            )
        else:
            latest_status = "no-validation"
        lines.append(f"- Latest run: {latest_name} ({latest_status})")
    else:
        lines.append("- Latest run: none")

    typer.echo("\n".join(lines))


@app.command()
def schedule(
    config_path: Path = typer.Option(
        DEFAULT_CONFIG_PATH,
        "--config",
        help="Path to the briefing TOML config.",
    ),
    hour: int = typer.Option(7, min=0, max=23, help="24-hour local hour for launchd."),
    minute: int = typer.Option(0, min=0, max=59, help="Minute for launchd."),
    label: str = typer.Option(
        "com.neuralnoise.brief",
        help="launchd label to use in the generated plist.",
    ),
    render_profile: Literal["balanced", "fast", "hq"] | None = typer.Option(
        None,
        help="Override render profile in the generated command.",
    ),
    studio_config: Path = typer.Option(
        Path("neuralnoise.json"),
        help="Studio config path for the generated scheduled command.",
    ),
):
    """Print a launchd plist snippet and command for scheduled runs."""
    config = load_config(config_path)
    profile = render_profile or config.default_render_profile
    configs = shlex.join(["--config", str(config_path), "--studio-config", str(studio_config)])
    run_cmd = (
        f"cd {shlex.quote(str(Path.cwd()))} && "
        f"uv run --no-sync --no-dev nn brief doctor {configs} && "
        f"uv run --no-sync --no-dev nn brief run --render --render-profile {profile} {configs}"
    )
    plist = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>{label}</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/zsh</string>
    <string>-lc</string>
    <string>{escape(run_cmd)}</string>
  </array>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key>
    <integer>{hour}</integer>
    <key>Minute</key>
    <integer>{minute}</integer>
  </dict>
  <key>StandardOutPath</key>
  <string>/tmp/{label}.out.log</string>
  <key>StandardErrorPath</key>
  <string>/tmp/{label}.err.log</string>
</dict>
</plist>"""
    typer.echo("Command:")
    typer.echo(run_cmd)
    typer.echo("")
    typer.echo("launchd plist:")
    typer.echo(plist)


@app.command()
def ask(
    question: str = typer.Argument(..., help="Question to answer from the saved workspace."),
    config_path: Path = typer.Option(
        DEFAULT_CONFIG_PATH,
        "--config",
        help="Path to the briefing TOML config.",
    ),
    limit: int = typer.Option(6, help="Maximum notes/items to retrieve."),
    item_limit: int = typer.Option(250, help="Maximum stored items to search."),
    model: str = typer.Option(DEFAULT_TEXT_MODEL, help="OpenAI model for synthesis."),
    no_llm: bool = typer.Option(
        False,
        "--no-llm",
        help="Only print retrieved context without synthesis.",
    ),
    save_note_title: str | None = typer.Option(
        None,
        "--save-note",
        help="Save the synthesized answer as a note with this title.",
    ),
):
    """Ask a grounded question against saved notes and stored source items."""
    config = load_config(config_path)
    store = BriefingStore(config.database_path)
    store.init()
    notes = [note_from_row(config.id, row) for row in store.list_notes(config.id, limit=50)]
    items = [
        item_from_row(config.id, row)
        for row in store.list_items(config.id, limit=item_limit)
    ]
    hits = search_briefing_context(question, items=items, notes=notes, limit=limit)

    if no_llm:
        typer.echo(render_context_report(question, hits))
        return

    try:
        answer = synthesize_answer(question, hits, model=model)
    except Exception as exc:
        typer.secho(f"Ask failed: {exc}", fg=typer.colors.RED)
        raise typer.Exit(1) from exc

    typer.echo(answer)

    if save_note_title:
        note_id = _slugify(save_note_title)
        store.add_note(
            config.id,
            BriefingNote(
                id=note_id,
                title=save_note_title,
                content=answer,
                tags=["ask-answer"],
            ),
        )
        typer.secho(f"Saved answer as note {note_id}", fg=typer.colors.GREEN)


@source_app.command("status")
def source_status(
    config_path: Path = typer.Option(
        DEFAULT_CONFIG_PATH,
        "--config",
        help="Path to the briefing TOML config.",
    ),
    stale_after_hours: int = typer.Option(
        72,
        "--stale-after-hours",
        help="Mark a source stale when it has not produced items within this many hours.",
    ),
):
    """Show source activity and staleness for the current briefing workspace."""
    config = load_config(config_path)
    store = BriefingStore(config.database_path)
    store.init()
    rows = store.list_source_rows(config.id)
    if not rows:
        typer.echo("No configured sources found.")
        return

    headers = ["Source", "Type", "Status", "Items", "Last Fetch", "Age(h)"]
    table_rows: list[list[str]] = []
    for row in rows:
        last_fetched_at = (
            datetime.fromisoformat(str(row["last_fetched_at"]))
            if row["last_fetched_at"] is not None
            else None
        )
        summary = summarize_source_status(
            source_id=display_note_id(config.id, str(row["id"])),
            label=str(row["label"]),
            source_type=str(row["type"]),
            enabled=bool(row["enabled"]),
            item_count=int(row["item_count"]),
            last_fetched_at=last_fetched_at,
            stale_after_hours=stale_after_hours,
        )
        table_rows.append(
            [
                f"{summary.id} ({summary.label})",
                summary.type,
                summary.status,
                str(summary.item_count),
                summary.last_fetched_at.isoformat() if summary.last_fetched_at else "never",
                f"{summary.age_hours:.1f}" if summary.age_hours is not None else "n/a",
            ]
        )

    widths = [
        max(len(header), *(len(record[index]) for record in table_rows))
        for index, header in enumerate(headers)
    ]
    header_line = "  ".join(
        header.ljust(widths[index]) for index, header in enumerate(headers)
    )
    separator_line = "  ".join("-" * widths[index] for index in range(len(headers)))
    body_lines = [
        "  ".join(value.ljust(widths[index]) for index, value in enumerate(record))
        for record in table_rows
    ]
    typer.echo("\n".join([header_line, separator_line, *body_lines]))


@app.command()
def serve(
    directory: Path = typer.Option(
        Path("output"),
        "--directory",
        help="Directory to serve over HTTP.",
    ),
    host: str = typer.Option("127.0.0.1", help="Host interface to bind."),
    port: int = typer.Option(8787, help="Port to bind."),
):
    """Serve local briefing artifacts for private feed testing."""
    handler = partial(SimpleHTTPRequestHandler, directory=str(directory))
    server = ThreadingHTTPServer((host, port), handler)
    typer.secho(
        f"Serving {directory} at http://{host}:{port}",
        fg=typer.colors.GREEN,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        typer.echo("Stopping briefing server")


@note_app.command("add")
def note_add(
    content: str | None = typer.Argument(
        None,
        help="Note content. Omit when using --file.",
    ),
    config_path: Path = typer.Option(
        DEFAULT_CONFIG_PATH,
        "--config",
        help="Path to the briefing TOML config.",
    ),
    title: str = typer.Option(..., "--title", help="Short note title."),
    note_id: str | None = typer.Option(
        None,
        "--id",
        help="Stable local note id. Defaults to a slug from the title.",
    ),
    file: Path | None = typer.Option(
        None,
        "--file",
        help="Read note content from a file.",
    ),
    tags: list[str] = typer.Option(
        None,
        "--tag",
        help="Optional note tags. Repeat for multiple tags.",
    ),
):
    """Save a note into the local briefing workspace."""
    if content is None and file is None:
        typer.secho("Provide note content or use --file.", fg=typer.colors.RED)
        raise typer.Exit(1)
    if content is not None and file is not None:
        typer.secho("Use either direct content or --file, not both.", fg=typer.colors.RED)
        raise typer.Exit(1)

    config = load_config(config_path)
    store = BriefingStore(config.database_path)
    store.init()
    note_content = file.read_text(encoding="utf-8") if file else content or ""
    local_note_id = note_id or _slugify(title)
    note = BriefingNote(
        id=local_note_id,
        title=title,
        content=note_content.strip(),
        tags=tags or [],
    )
    store.add_note(config.id, note)
    typer.secho(
        f"Saved note {local_note_id} to briefing workspace {config.id}",
        fg=typer.colors.GREEN,
    )


@note_app.command("list")
def note_list(
    config_path: Path = typer.Option(
        DEFAULT_CONFIG_PATH,
        "--config",
        help="Path to the briefing TOML config.",
    ),
    limit: int = typer.Option(20, help="Maximum notes to display."),
):
    """List saved notes for the local briefing workspace."""
    config = load_config(config_path)
    store = BriefingStore(config.database_path)
    store.init()
    rows = store.list_notes(config.id, limit=limit)
    if not rows:
        typer.echo("No saved notes found.")
        return

    for row in rows:
        note = note_from_row(config.id, row)
        typer.echo(f"{note.id}\t{note.created_at.isoformat()}\t{note.title}")


@note_app.command("show")
def note_show(
    note_id: str = typer.Argument(..., help="Local note id to display."),
    config_path: Path = typer.Option(
        DEFAULT_CONFIG_PATH,
        "--config",
        help="Path to the briefing TOML config.",
    ),
):
    """Show a saved note."""
    config = load_config(config_path)
    store = BriefingStore(config.database_path)
    store.init()
    row = store.get_note(config.id, note_id)
    if row is None:
        typer.secho(f"Note {note_id} not found.", fg=typer.colors.RED)
        raise typer.Exit(1)

    note = note_from_row(config.id, row)
    typer.echo(f"# {note.title}")
    typer.echo(f"id: {display_note_id(config.id, str(row['id']))}")
    typer.echo(f"tags: {', '.join(note.tags) if note.tags else 'N/A'}")
    typer.echo("")
    typer.echo(note.content)


@app.command()
def rate(
    item_id: str | None = typer.Argument(
        None,
        help="Item id (as shown in the episode manifest/content). Leave it out to go "
        "through the latest episode's stories one by one.",
    ),
    rating: float | None = typer.Argument(None, help="Star rating 1-5 (5 = more like this)."),
    config_path: Path = typer.Option(
        DEFAULT_CONFIG_PATH, "--config", help="Path to the briefing TOML config."
    ),
    signal: str = typer.Option(
        "explicit",
        help="Rating signal: explicit | read | skip | replay | save | dismiss.",
    ),
):
    """Rate stories so the next briefings bring more of what you like.

    With no arguments it asks about each story of the latest episode.
    Ratings feed the preference-learning ranker (enable it with
    `preference_learning_enabled = true` in the config).
    """
    if item_id is not None:
        if rating is None:
            raise typer.BadParameter("Add a rating from 1 to 5 after the item id.")
        if signal == "explicit" and not (1.0 <= rating <= 5.0):
            raise typer.BadParameter("Explicit rating must be between 1 and 5.")

    config = load_config(config_path)
    store = BriefingStore(config.database_path)
    store.init()

    if item_id is None:
        _rate_latest_episode(config, store)
        _echo_learning_status(config, store)
        return

    item = store.get_item(config.id, item_id)
    if item is None:
        typer.echo(
            f"No item found with id '{item_id}'. Run `nn brief run` first, then "
            "rate an id from the episode manifest/content.md."
        )
        raise typer.Exit(code=1)

    _add_rating(config, store, item, rating, signal)
    typer.echo(f"Recorded {signal} rating {rating:g} for '{item.title}'.")
    _echo_learning_status(config, store)


def _add_rating(config, store: BriefingStore, item, rating: float, signal: str) -> None:
    # Saved items do not keep their category, so take it from the source.
    categories = {source.id: source.category for source in config.sources}
    store.add_rating(
        config.id,
        Rating(
            item_key=item.id,
            title=item.title,
            source_id=item.source_id,
            category=item.category or categories.get(item.source_id),
            rating=float(rating),
            signal=signal,
            created_at=datetime.now(timezone.utc),
        ),
    )


def _rate_latest_episode(config, store: BriefingStore) -> None:
    """Ask for a rating of each story of the latest episode that has none yet."""
    episodes = store.list_episodes(config.id, limit=1)
    if not episodes:
        typer.echo("No episode yet. Run `nn brief run` first.")
        raise typer.Exit(code=1)
    rated = {r.item_key for r in store.list_ratings(config.id) if r.signal == "explicit"}
    items = [
        item
        for item_id in json.loads(episodes[0]["item_ids"])
        if (item := store.get_item(config.id, display_note_id(config.id, item_id))) and item.id not in rated
    ]
    typer.echo("Rate 1 (less like this) to 5 (more like this). Enter skips, q stops.")
    count = 0
    for number, item in enumerate(items, start=1):
        typer.echo(f"\n{number}/{len(items)} {item.title} ({item.source_label})")
        answer = _ask_rating()
        if answer == "q":
            break
        if answer:
            _add_rating(config, store, item, float(answer), "explicit")
            count += 1
    typer.echo(f"\n{count} {'story' if count == 1 else 'stories'} rated.")


def _ask_rating() -> str:
    while True:
        answer = typer.prompt("Rating", default="", show_default=False).strip().lower()
        if answer in {"", "q", "1", "2", "3", "4", "5"}:
            return answer
        typer.echo("Type a number from 1 to 5, Enter or q.")


def _echo_learning_status(config, store: BriefingStore) -> None:
    total = len(store.list_ratings(config.id))
    if not config.preference_learning_enabled:
        typer.echo(
            "Note: preference learning is OFF. Set preference_learning_enabled = true "
            "in your config to apply ratings to ranking."
        )
    elif total < config.min_ratings:
        typer.echo(
            f"{total}/{config.min_ratings} ratings collected before preferences influence ranking."
        )


def _load_preference_profile(config, store: BriefingStore) -> PreferenceProfile | None:
    """Build the preference profile when learning is enabled and warmed up."""
    if not config.preference_learning_enabled:
        return None
    ratings = store.list_ratings(config.id)
    profile = build_profile(ratings, half_life_days=config.preference_half_life_days)
    if not profile.is_ready(config.min_ratings):
        return None
    return profile


def _slugify(value: str) -> str:
    slug = "".join(char.lower() if char.isalnum() else "-" for char in value).strip("-")
    return "-".join(part for part in slug.split("-") if part) or "note"


def _latest_ingest_report_path(config) -> Path:
    return config.database_path.parent / "ingest-latest.json"
