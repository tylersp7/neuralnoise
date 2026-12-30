# Local Huxe Quickstart

## Initialize

```bash
cd neuralnoise   # the folder you cloned
uv run --no-sync --no-dev nn brief init
```

This creates:

- `briefing.toml`
- `.neuralnoise/briefing.sqlite3`

Both are local runtime files and are ignored by git.

The starter config now includes a workspace id and description so a briefing can act like a scoped notebook instead of one global queue.
It also includes a default briefing template, render backend/profile settings, richer news/email source examples, and example transcript sources.

## Save Working Notes

Store your own synthesis before generating the audio briefing:

```bash
uv run --no-sync --no-dev nn brief note add --title "Launch themes" "Focus on agents, product moves, and noteworthy funding signals."
uv run --no-sync --no-dev nn brief note list
```

Saved notes are pulled into the next `nn brief run` prompt automatically.

## Ask Questions Against Saved Context

Inspect the saved workspace without generating a full episode:

```bash
uv run --no-sync --no-dev nn brief ask "What matters most for citation support?" --no-llm
```

When `OPENAI_API_KEY` is available, you can synthesize an answer and save it back into the workspace:

```bash
uv run --no-sync --no-dev nn brief ask "What product workflow should we prioritize next?" --save-note "Next-step answer"
```

`nn brief run` and `nn brief ask` now share structured citation labels such as `[N1]` for saved notes and `[S1]` for source items.
Templates now also drive an explicit episode blueprint that is written into the bundle and companion artifacts.
If you want a more NotebookLM-like host dynamic, set `briefing.template = "conversation"` for a two-host conversational planning mode.

## Add Manual Notes

Create `briefing_sources/manual.md` and add URLs, notes, or raw source text for the next briefing.

```bash
mkdir -p briefing_sources
```

## Add Transcript Sources

Local transcript files such as `.srt` can feed the briefing directly:

```bash
cp ~/Downloads/meeting.srt briefing_sources/meeting.srt
```

Enable the example `meeting-transcript` source in `briefing.toml`, then ingest normally.

## Add Documents And YouTube Transcripts

You can also ingest local documents and YouTube transcripts:

```bash
cp ~/Downloads/strategy.pdf briefing_sources/strategy.pdf
```

Then enable the example `strategy-doc` or `youtube-briefing` sources in `briefing.toml`.
`document` sources work well for `.pdf`, `.md`, and `.txt` files. `youtube` sources pull the transcript from the configured video URL before normal ranking and planning.

## Add Local Audio Or Video

Local media files can also feed the briefing:

```bash
cp ~/Downloads/voice-memo.m4a briefing_sources/voice-memo.m4a
```

Enable the example `voice-memo` source in `briefing.toml`.
If a matching sidecar transcript such as `voice-memo.srt`, `voice-memo.vtt`, or `voice-memo.txt` exists, `nn brief` will use that first. Otherwise it will extract audio with `ffmpeg` and transcribe it through the configured provider path.
Set `briefing.media_transcription_provider` to control fallback behavior:

- `auto` prefers a local whisper install and falls back to OpenAI when `OPENAI_API_KEY` is available
- `local` requires a local whisper backend
- `openai` requires `OPENAI_API_KEY` and sends the audio to OpenAI (`gpt-transcribe`)

The local backend is one of two whisper CLIs, preferred in this order:

1. **openai-whisper** (recommended) — `pipx install openai-whisper` (or `pip install openai-whisper`). Provides the `whisper` command and **auto-downloads** its model weights (~1.5 GB for the default `turbo`) to `~/.cache/whisper` on first run. Needs `ffmpeg` on PATH.
   Set `WHISPER_MODEL` (for example `base.en`) to use a smaller, faster model.
2. **whisper.cpp** (`brew install whisper-cpp`) — provides `whisper-cli`. It does **not** download a model, so set `WHISPER_CPP_MODEL` to a GGML `.bin` you've downloaded (from <https://huggingface.co/ggerganov/whisper.cpp/tree/main>); otherwise it is ignored and `doctor` will tell you so. Also needs `ffmpeg`.

For non-sidecar media, transcript jobs are now resumable. The workflow persists extracted audio, transcript output, and job state under `.neuralnoise/cache/media_jobs/`, so a failed or interrupted transcription can retry from the cached job artifacts instead of reprocessing the source media from scratch.

Use the preflight check to confirm the chosen path before a scheduled run:

```bash
uv run --no-sync --no-dev nn brief doctor --skip-ingest
```

## Dry Run

```bash
uv run --no-sync --no-dev nn brief ingest --dry-run
uv run --no-sync --no-dev nn brief run --dry-run
```

## Read The Full Articles

Many news feeds send only a headline. To read the articles behind them, set this in
`briefing.toml`:

```toml
[briefing]
read_articles = true
```

It covers `rss`, `google_news` and `hackernews` sources, and only the stories picked for the
episode. Pages are found and read with Firecrawl, which gets the headline and link;
`FIRECRAWL_API_KEY` in `.env` raises its limits. An article is used only when its own headline
matches the story, and Google News stories are searched for only among the past week's pages.
Otherwise the story keeps what the feed sent.

A source that does not answer is reported, and the briefing goes on without it. If no
stories come in from the others either, it stops before writing a script.

## Build A Briefing Bundle

```bash
uv run --no-sync --no-dev nn brief run
```

This writes:

- `output/briefings/<episode>/content.md`
- `output/briefings/<episode>/manifest.json`
- `output/briefings/<episode>/citation_appendix.md`
- `output/briefings/<episode>/episode_packet.md`
- `output/briefings/<episode>/summary.html`

## Publish Local Feed

```bash
uv run --no-sync --no-dev nn brief feed
uv run --no-sync --no-dev nn brief serve
```

The local feed URL is:

```text
http://127.0.0.1:8787/briefings/feed.xml
```

The feed-first path is still the default delivery model.
`nn brief run --render` writes the episode bundle, copies audio into the episode directory, and then `nn brief feed` exposes that audio through the local RSS enclosure path.

## Enable IMAP Email

In `briefing.toml`, enable the `personal-email` source and set credentials through environment variables:

```bash
export NN_BRIEF_IMAP_USERNAME="you@example.com"
export NN_BRIEF_IMAP_PASSWORD="app-password-or-token"
```

The IMAP connector opens the mailbox read-only and uses the configured search query, such as `UNSEEN`.
Per-source preprocessing can also switch email items into `key-points`, `action-items`, or `sender-digest` mode before they reach the planner.

Test a configured email source without adding it to the normal daily run:

```bash
uv run --no-sync --no-dev nn brief email-test --source-id personal-email
```

To persist fetched email items during the test:

```bash
uv run --no-sync --no-dev nn brief email-test --source-id personal-email --store-items
```

## Enable Gmail OAuth

The Gmail, Google Calendar, and Google Tasks connectors require the optional `google`
dependency group (the libraries are imported lazily, so the rest of the CLI works without them):

```bash
uv sync --extra google
```

If you prefer Gmail API read-only access over IMAP, enable the `gmail-inbox` source in `briefing.toml`.

Place your Google desktop OAuth client JSON at the configured `oauth_client_secret_path`, then run:

```bash
uv run --no-sync --no-dev nn brief google-oauth-setup --source-id gmail-inbox
```

This stores a local token at the configured `oauth_token_path`. The Gmail, Google Calendar, and Google Tasks connectors stay read-only and ingest into the same ranking and planning flow.

## Enable Google Calendar

If you want near-term meeting context in the briefing, enable the `today-calendar` source.

It reuses the same Google OAuth token bootstrap flow:

```bash
uv run --no-sync --no-dev nn brief google-oauth-setup --source-id today-calendar
```

The connector is read-only and turns upcoming events into normal briefing items so schedule context can be ranked alongside email and news.

## Generate A Script

```bash
uv run --no-sync --no-dev nn brief run --render --only-script
```

## Generate Audio

Generating full audio requires a valid studio config plus whatever TTS credentials the configured speaker providers need.
`nn brief doctor --studio-config ...` now checks both the studio config path and provider-specific render credentials before a scheduled run.

```bash
uv run --no-sync --no-dev nn brief run --render
```

By default this renders MP3, copies `script.json` and `output.mp3` into the briefing episode directory, and refreshes `output/briefings/feed.xml` so podcast clients can see an audio enclosure.
It also writes `render_validation.json` to record whether the rendered script preserved the required `[N#]` and `[S#]` citation labels.
`citation_appendix.md` is refreshed after render so the episode folder has a human-readable source ledger plus validation status.
`transcript.md` is generated from the rendered script, and `episode_packet.md` captures notes, items, and episode context in one place.
`summary.html` provides a simple local visual dashboard for the episode packet, sources, citations, and validation state.
The render audit now also tracks which citation labels were actually used, which were unused, and whether the script cited only saved notes or only source items.
Source ingestion now also deduplicates overlapping items by URL/title-content signature and keeps the strongest scored version.
Template selection is now mode-specific: `conversation` prefers a cross-source mix like news plus inbox/calendar/tasks, `study-notes` prefers denser reference material, `compare` favors distinct sources/categories, and `deep-dive` leans toward longer supporting evidence.

To fail the run when the render drops citations:

```bash
uv run --no-sync --no-dev nn brief run --render --citation-strict
```

To switch TTS quality/speed behavior:

```bash
uv run --no-sync --no-dev nn brief run --render --render-profile fast
uv run --no-sync --no-dev nn brief run --render --render-profile hq
```

The current default render backend is `neuralnoise`, but the briefing layer treats it as an explicit backend surface.

### Free/local audio with edge-tts

Set `render_backend = "edge"` in `briefing.toml` for a free, keyless audio path:

```bash
uv sync --extra edge
uv run --no-sync --no-dev nn brief run --render
```

The `edge` backend turns the briefing into a spoken script with one AI call, then synthesizes it with edge-tts
(no TTS key needed) into `output/briefings/<episode>/output.mp3`. Synthesis is
per-line and fails loud, so a missing line errors rather than producing a silent
episode. Default voices are `en-US-AndrewNeural` (HOST_A) / `en-US-AvaNeural`
(HOST_B). Use `--only-script` to write just the dialogue without audio.

The script is written by OpenAI's `gpt-6-luna` unless you name another model at the end of
`briefing.toml`. A name with a provider in front goes to that provider, so
`ollama:<model>` runs on your computer and needs no key:

```toml
[briefing.models]
script = "ollama:qwen3"
```

This setting is for `render_backend = "edge"`; the `neuralnoise` backend takes its models from
`neuralnoise.json`. Ollama can cut off a long briefing without saying so. If stories go
missing, give it more room by starting it with a larger `OLLAMA_CONTEXT_LENGTH`.

If the voice service stops answering, the script and the finished parts are kept. Continue later,
without paying for a new script:

```bash
uv run nn brief audio
```

## Audit A Briefing

Print a compact health summary for the latest episode:

```bash
uv run --no-sync --no-dev nn brief audit
```

Or audit a specific episode directory:

```bash
uv run --no-sync --no-dev nn brief audit daily-briefing-2026-06-22
```

To scan recent episodes in one view:

```bash
uv run --no-sync --no-dev nn brief audit --all
```

Each episode audit now also shows `ingest_report.json` details when present, including per-source fetch duration, cached runs, and source-level failures.

## Check Source Health

Inspect which sources are active, silent, stale, or disabled:

```bash
uv run --no-sync --no-dev nn brief source status
```

To tighten or relax the stale threshold:

```bash
uv run --no-sync --no-dev nn brief source status --stale-after-hours 24
```

## Review Recent Runs

Show recent briefing runs with audit status:

```bash
uv run --no-sync --no-dev nn brief history
```

The history table now includes fetch health and total ingest time, so a bad Gmail/news/calendar pull is visible without opening the episode directory.

## Run Preflight Checks

Check template/config health, source activity, ingest viability, credentials, and latest run status:

```bash
uv run --no-sync --no-dev nn brief doctor
```

To include render-backend checks against a specific studio config:

```bash
uv run --no-sync --no-dev nn brief doctor --studio-config neuralnoise.json
```

`nn brief ingest` now also writes `.neuralnoise/ingest-latest.json` beside the briefing database, and `nn brief run` writes both the episode-local `ingest_report.json` and the rolling latest report.

## Print A Scheduled Run Plan

Generate a launchd-ready command and plist snippet:

```bash
uv run --no-sync --no-dev nn brief schedule --hour 8 --minute 15 --render-profile hq
```

That generated command now includes both a doctor pass and the explicit studio config path so feed-first scheduled runs fail earlier when TTS prerequisites are missing.

## Choose Narration Style

`narration_style` in `[briefing]` controls the spoken format:

- `dialogue` (default) — two hosts (analyst + curious co-host).
- `narrator` — a single expert-analyst voice, no Q&A, so the words go to substance
  instead of filler questions. More detail per minute for a personal brief.

Flip it any time; it only affects the edge backend's script step.

## Verify Rendered Audio

edge-tts can silently truncate a long turn (the script is complete but the audio is short).
`nn brief run --render` now runs a fast duration check after synth: if the audio is shorter
than `min_audio_ratio` (default 0.9) of its expected length, it logs a loud warning, records
`audio_check.json`, and carries the warning into the notification. Add `--verify-audio-strict`
to fail the run instead of warning.

For a deep audit (transcribe the audio with local whisper and diff it against the script to
surface exactly which words were dropped):

```bash
uv run --no-sync --no-dev nn brief verify-audio            # latest episode
uv run --no-sync --no-dev nn brief verify-audio --episode default-briefing-2026-06-24
```

Needs local whisper (`whisper` from openai-whisper, or `whisper-cli` + `WHISPER_CPP_MODEL`).
Good as a weekly cron over `latest`.

## Morning Notifications

Turn the silent 07:00 cron into a monitored one. Set `notify_on` in `[briefing]`
(`never` | `always` | `warning` | `failure`) and point the env-name fields at your secrets:

```toml
notify_on = "always"
notify_telegram_token_env = "NN_BRIEF_NOTIFY_TELEGRAM_TOKEN"
notify_telegram_chat_id_env = "NN_BRIEF_NOTIFY_TELEGRAM_CHAT_ID"
# notify_webhook_url_env = "NN_BRIEF_NOTIFY_WEBHOOK_URL"   # any POST-{"text":...} endpoint
```

Then set the values in `.env`. A Telegram bot token + your chat id delivers a phone ping like
`✅ Daily brief ready: 8 items · 5 news · 3 email · 6:12 · <url>` (or `❌ Daily brief FAILED`).
With no channel configured it's a logged no-op, so it's safe to leave `notify_on` on.

## Train The Ranker

With `preference_learning_enabled = true`, rate items so the brief learns your taste
(time-decay term/source/category affinity, surfaced transparently in `score_breakdown`):

```bash
uv run --no-sync --no-dev nn brief rate                 # go through the latest episode
uv run --no-sync --no-dev nn brief rate <item-id> 5     # more like this
uv run --no-sync --no-dev nn brief rate <item-id> 1     # less like this
```

(Item ids are shown in the episode manifest/content. `--signal read|skip|save|replay`
records implicit engagement instead of an explicit star.)

It's a no-op until you reach `min_ratings` (default 5), so enabling it changes nothing until
you've actually expressed enough preference.

## OAuth Notes

Read-only Gmail API, Google Calendar, and Google Tasks OAuth connectors are live (install the
`google` extra, then run `nn brief google-oauth-setup`). They stay read-only and feed the same
ranking and planning flow as every other source.
The starter config still keeps IMAP/manual/RSS as the simplest zero-OAuth working path.
