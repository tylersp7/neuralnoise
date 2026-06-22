# Local Huxe Replacement Spec

## Goal

Build a local-first personal audio briefing system on top of NeuralNoise. NeuralNoise remains the podcast rendering engine; the new briefing layer is responsible for private source ingestion, ranking, safety, episode planning, delivery, and scheduling.

## Product Scope

The local replacement should generate personalized daily podcast-style briefings from sources the user controls:

- email accounts and newsletters
- RSS/news feeds
- manual URLs and files
- calendar events, after the daily briefing loop works
- on-demand deep-dive prompts

The first version should run locally on macOS from `~/DevVault/neuralnoise`, keep its state in SQLite, and publish artifacts to local files. A later version can expose a private RSS feed over localhost or Tailscale.

## Non-Goals For MVP

- full Huxe-style real-time voice interruption
- public web hosting
- multi-user accounts
- write access to email or calendar
- autonomous email replies, unsubscribe actions, or inbox mutation

## Architecture

```text
Sources
  -> connectors normalize source items
  -> safety layer strips and labels untrusted text
  -> ranking/deduplication selects briefing items
  -> episode planner creates a structured source bundle
  -> NeuralNoise generates script and audio
  -> publisher writes MP3, transcript, metadata, and RSS/feed artifacts
```

## Repository Layout

```text
src/neuralnoise/briefing/
  cli.py          # `nn brief ...` commands
  config.py       # TOML config loader and starter config writer
  ingest.py       # RSS/manual source ingestion
  models.py       # briefing source/item/run models
  planner.py      # daily episode source bundle builder
  storage.py      # SQLite schema and persistence
```

## MVP

The MVP should support:

- `nn brief init`
- `nn brief ingest --dry-run`
- `nn brief run --dry-run`
- `nn brief feed`
- `nn brief serve`
- `nn brief email-test`
- local SQLite state in `.neuralnoise/briefing.sqlite3`
- `briefing.toml` config with interests and sources
- RSS and manual file sources
- read-only IMAP email sources
- item ranking by source weight and interest keyword matches
- generated `output/briefings/<episode-name>/content.md`
- generated `output/briefings/feed.xml`
- optional handoff to NeuralNoise rendering with `nn brief run --render`
- rendered MP3 copied into `output/briefings/<episode-name>/output.mp3`
- RSS enclosure metadata after audio rendering

This gets to a real daily briefing bundle before taking on OAuth, calendar, a web UI, and mobile playback.

## Current Roadmap

1. Add workspace identity so a briefing has a durable scope, description, and isolated history.
2. Add saved notes as a first-class layer between raw sources and final podcast rendering.
3. Add local retrieval and `ask` workflows across stored sources and notes.
4. Add structured citations in the briefing manifest and rendered script outputs.
5. Add reusable briefing templates such as daily digest, deep dive, and compare mode.

The first four layers now exist in basic form:

- workspace-scoped briefing identity
- saved notes
- `nn brief ask` retrieval and synthesis
- structured `[N1]` / `[S1]` citations in prompts, ask output, and `manifest.json`

The strongest near-term transfers from adjacent repos now also exist in basic form:

- transcript-first local source ingestion
- first-class local document and YouTube transcript connectors
- local audio/video media connector with sidecar-or-transcribe fallback
- configurable media transcription via local `whisper` CLI or OpenAI fallback
- briefing templates via `briefing.template`
- conversational two-host briefing mode via `briefing.template = "conversation"`
- explicit render backend preflight around studio config + provider credentials
- render profiles via `briefing.default_render_profile` and `nn brief run --render-profile`
- companion artifacts such as `episode_packet.md` and `transcript.md`
- `nn brief doctor` preflight checks
- HTML episode summaries via `summary.html`
- scheduled-run scaffolding via `nn brief schedule`
- overlapping-source deduplication during ingest
- read-only Gmail API, Google Calendar, and Google Tasks OAuth connectors

Templates now also persist explicit episode blueprint steps into the episode plan and companion artifacts, and the planner now uses mode-specific item selection so `digest`, `deep-dive`, `compare`, `study-notes`, and `conversation` differ in evidence mix rather than only in prompt wording.

Rendered briefings now also emit `render_validation.json`, which records whether the generated `script.json` preserved the required citation labels, which labels were actually used, and whether the script over-relied on notes or source items. `citation_appendix.md` provides the readable source ledger for the episode. `nn brief run --render --citation-strict` can enforce missing citation labels as a hard failure.

`nn brief audit` now reads those artifacts back and prints a compact per-episode health summary.
`nn brief audit --all` adds a recent-episodes index view with status, citation counts, ingest health, and warnings.
`nn brief source status` adds a pre-render source-health view so stale or silent inputs are visible before you generate a weak episode.
`nn brief history` adds a recent-runs view that combines stored episode timestamps with artifact-derived audit status and ingest timing.
`nn brief ingest` now persists a rolling `ingest-latest.json`, while `nn brief run` writes episode-local `ingest_report.json` artifacts for fetch diagnostics and later audits.

## Remaining Steps

### Highest Priority

1. Add reusable briefing templates and modes.
   The planner now supports digest, deep-dive, compare, study-notes, and conversation prompts with explicit blueprint steps plus mode-specific item selection. The remaining gap is deeper section-level planning and eventual render-time formatting differences beyond source selection.
2. Add calendar and task context as first-class read-only sources.
   Personal briefing value increases sharply when the system can mix news with today's meetings, deadlines, and reminders.
3. Add source-level deduplication and stronger ranking.
   Basic overlap dedupe now exists, but ranking is still shallow. Add stronger freshness decay, source diversity balancing, and optional LLM reranking behind a flag.
4. Add richer transcript/media connectors.
   Local transcript files, local documents, YouTube transcript URLs, and local media files now work. Media transcription can now use local `whisper` CLI or OpenAI fallback, and media jobs now persist resumable extracted-audio/transcript state in the local cache. The next gap is deeper native/local ASR options, OCR/slide extraction, cleanup, and translation beyond the current sidecar-or-transcribe path.

### Medium Priority

1. Deepen OAuth connectors for Gmail and Google Calendar.
   Read-only Google OAuth connectors now exist in basic form. The next step is broader mailbox/calendar filtering, better event shaping, safer token lifecycle handling, and richer admin/setup ergonomics.
2. Add transcript and source coverage enforcement.
   The render validator currently checks citation presence and balance. Extend it to verify whether key planned sources were substantively represented in the final script.
3. Add episode-level HTML transcript and companion pages.
   The repo now emits Markdown companion artifacts; add simple local HTML views that link citations, artifacts, and validation results without requiring raw file inspection.
4. Add a retention and archiving policy.
   The local feed and history will accumulate indefinitely; add configurable cleanup rules that preserve audit metadata.

### Later

1. Add mobile/private playback paths such as Tailscale or a private relay.
2. Add personalization feedback loops from saved notes, asks, and skipped sources.
3. Add richer media inputs such as OCR, slides, and translation-aware preprocessing.
   PDF-style document ingest and local audio/video transcript extraction now exist; the remaining gap is richer preprocessing around visual and multilingual material.
4. Add optional local model and local TTS paths for more privacy-sensitive setups.
   The briefing layer now has explicit render-backend preflight. The next step is broadening backend choice beyond the current NeuralNoise render path.

## Source Connectors

### MVP

- RSS/Atom feeds
- manual Markdown/text files
- IMAP email accounts with read-only mailbox selection and credentials supplied through environment variables
- local transcript files
- local document files
- YouTube transcript URLs
- local audio/video media files

### V1

- Gmail API read-only OAuth
- Microsoft Graph Mail read-only OAuth
- Google Calendar read-only
- Outlook Calendar read-only

### Later

- Slack read-only export/API
- forwarded newsletter inbox
- browser-saved URL queue

## Safety Requirements

All source text is untrusted. The briefing layer should:

- wrap source content in explicit source boundaries
- strip obvious HTML/script content
- truncate individual source items
- redact common tokens/secrets before prompt construction
- keep source IDs and source URLs visible for audit
- support source allow/block lists
- exclude sensitive senders or labels before LLM processing

Email/calendar connectors must default to read-only scopes.

## Ranking

Start with transparent scoring:

- source weight
- interest keyword matches
- recency
- title matches weighted more than body matches
- dedupe by source ID, GUID, URL, and title hash

Later ranking can add LLM scoring and embeddings, but the MVP should remain inspectable and cheap.

## Delivery

MVP delivery is local files:

- `content.md`
- `manifest.json`
- generated `script.json`
- generated `output.mp3` or `output.wav`

V1 delivery should add:

- private RSS XML
- transcript page
- local web server
- optional Tailscale-only access for phone playback

The current local feed path is `output/briefings/feed.xml`. For local testing, run `nn brief serve` and subscribe to `http://127.0.0.1:8787/briefings/feed.xml` from a client that can reach the machine.

When `nn brief run --render` produces audio, the feed item should include an `<enclosure>` pointing at the rendered MP3 or WAV.
Keep this feed-first model even as connectors expand; it is the cleanest durable playback surface for a local/private replacement.

## Scheduling

MVP can be manual. V1 should install a macOS `launchd` job that runs:

```bash
cd ~/DevVault/neuralnoise
uv run --no-sync --no-dev nn brief run --render
```

The scheduler must write logs and never delete previous episodes without an explicit retention policy.
It should also run render preflight before the full episode command so missing TTS credentials or a missing studio config fail early.

## Implementation Phases

1. Document the plan and add the `nn brief` command group.
2. Add config, SQLite storage, RSS/manual ingestion, and dry-run output.
3. Generate daily `content.md` bundles and store run metadata.
4. Add optional NeuralNoise rendering from the bundle.
5. Add private RSS publishing and local server.
6. Add read-only email ingestion.
7. Add calendar ingestion.
8. Add feedback/personalization and on-demand deepcasts.

## Open Decisions

- Gmail API vs local IMAP for the first email connector.
- Whether phone playback should use local LAN, Tailscale, or a private VPS relay.
- Whether generated audio should default to MP3 instead of NeuralNoise's current WAV default.
- Whether Hume and ElevenLabs remain supported or OpenAI TTS becomes the default local path.
