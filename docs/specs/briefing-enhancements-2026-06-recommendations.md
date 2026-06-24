# Briefing enhancements — post-mortem recommendations (2026-06-24)

## Context

The first real 7am run dropped chunks of narration mid-story. Diagnosis (whisper-transcribe
the served mp3, difflib-diff vs `script.txt`) showed edge-tts silently truncates long
multi-sentence turns (rany2/edge-tts#190); fixed by sentence-chunking synthesis (`26c587b`).
Two failures reached the listener silently because **nothing verifies the rendered artifact
and nothing alerts on a bad run**. These recommendations close that gap and advance the
product goal (a reliable, personal, detail-rich daily audio brief).

Ranked by leverage. #1/#2 are the safety net; #3/#4 are personalization wins (already
wired in code — config + docs only); #5 is the depth lever; #6 is deferred.

---

## #1 — Post-render audio verification gate  (shore up process)

**Goal:** never ship a brief whose audio is missing content, and catch it automatically at
07:02 instead of when the user listens.

**Approach:**
- New `briefing/render_verify.py` (pure, injectable):
  - `expected_speech_seconds(word_count, wpm=150.0)`
  - `probe_audio_seconds(path, probe_fn=None)` — ffprobe duration, injectable.
  - `check_audio_completeness(script_text, audio_path, *, min_ratio, probe_fn=None) -> AudioCheck`
    — strips `[HOST_x]:` markers, counts spoken words, compares actual/expected duration ratio.
  - `diff_script_vs_transcript(script_text, transcript_text, min_run=4) -> TranscriptDiff`
    — the difflib word-alignment used in the post-mortem; reusable for the deep audit.
- Wire into the edge render branch (`cli.run`): after audio synth, run
  `check_audio_completeness` on `script.txt` + `output.mp3`; record into
  `render_validation.json`; log loud if `ratio < min_audio_ratio`; carry the warning to #2.
  Add `--verify-audio-strict` to raise (off by default — an unattended 07:00 run should
  warn+alert, not skip the whole brief).
- New command `nn brief verify-audio [--episode latest]` — transcribes the episode mp3 via
  the existing local-whisper path and prints the word-gap + missing runs (the weekly deep
  audit; user can cron it).
- Config: `min_audio_ratio: float = 0.9`.

**Why a ratio, not exact:** speaking rate varies; a 90% floor flags real drops (today was
307/331 = 0.93 — a dropped-sentence run pushes it under) without false alarms.

**Testing strategy (TDD — pure logic):** unit-test `expected_speech_seconds`,
`check_audio_completeness` ok/short with an injected `probe_fn`, and
`diff_script_vs_transcript` on fixture strings with a known dropped run.

## #2 — Morning notification hook  (shore up process + reliability goal)

**Goal:** turn the silent cron into a monitored one — a phone ping with the brief's vitals,
or a loud failure alert.

**Approach:**
- New `briefing/notify.py`:
  - `BriefRunSummary` dataclass (status ok|warning|failed, item/news/email counts,
    duration, audio_ratio, url, warnings, error).
  - `format_summary(summary) -> str`.
  - `notify(summary, config, *, sender_fn=None)` — dispatches per `notify_on`; channels are
    a webhook POST and Telegram `sendMessage`, both env-driven (no secret → no-op + log).
    `sender_fn` injectable for tests.
- Wire into `cli.run`: wrap render+feed; on success build the summary (counts from the
  episode + the #1 audio check + feed status) and notify; on exception notify `failed`,
  then re-raise.
- Config: `notify_on: Literal["never","always","warning","failure"] = "never"`,
  `notify_webhook_url_env`, `notify_telegram_token_env`, `notify_telegram_chat_id_env`.

**Why env-indirection:** mirrors the IMAP `*_env` pattern; secrets stay out of the gitignored
config and out of git.

**Testing strategy (TDD):** `format_summary` content per status; `notify` respects
`notify_on` × status (e.g. `failure` mode stays silent on ok); channel resolution from env
(monkeypatch); dispatch via injected `sender_fn`.

## #3 — Activate the preference-learning ranker  (personalization goal)

**Status:** already built + wired (`preferences.py`; `ingest` applies it via
`_load_preference_profile`, gated by `preference_learning_enabled` + `min_ratings`). With 0
ratings `apply_preferences` is a no-op, so enabling is safe.

**Approach:** set `preference_learning_enabled = true` in `briefing.toml`; document the
`nn brief rate` workflow in the quickstart so ratings accrue and the brief learns taste
(time-decay term/source/category affinity, transparent `score_breakdown`).

**Testing strategy:** covered by existing `tests/test_preferences.py`; no new code. Smoke:
`nn brief run` with the flag on and 0 ratings produces an identical plan (no-op verified).

## #4 — Add the calendar source  (personalization goal — "here's your day")

**Status:** connector built (`_ingest_google_calendar`) + fusion flag
(`ensure_personal_context`) wired in the planner.

**Approach:** add a `google_calendar` `[[sources]]` block to `briefing.toml`
(enabled=false until OAuth, mirroring the email "verify before enabling" caution — a failing
source aborts the run) and set `ensure_personal_context = true`. The user runs
`nn brief google-oauth-setup` (browser, read-only scope) once, drops `client_secret.json`,
then flips `enabled = true`.

**Testing strategy:** connector already tested; config-load validation only. No new code.

## #5 — Single-narrator narration mode  (depth lever)

**Goal:** more detail per minute. The two-host dialogue spends words on HOST_B's filler
questions; a single analyst voice packs more signal for a personal brief.

**Approach:**
- Config: `narration_style: Literal["dialogue","narrator"] = "dialogue"`.
- `render_backend._build_script_prompt(content, detailed, *, style)`: narrator variant asks
  for a single expert-analyst monologue, every paragraph tagged `[HOST_A]:`, no second host,
  no Q&A — keeping the existing detail/coverage guidance. `_generate_script` passes
  `config.narration_style`.
- No TTS change needed: `parse_dialogue_script` merges same-speaker runs; a single-speaker
  script maps to one voice; the `[HOST_A]:` markers still satisfy the "has dialogue lines"
  guard.

**Testing strategy (TDD):** `_build_script_prompt` narrator variant asserts single-narrator
language + absence of two-host framing + still embeds the material + keeps `[HOST_A]:`;
existing dialogue tests stay green (default style unchanged).

## #6 — Replace edge-tts with local neural TTS  (DEFERRED)

Tempting (no network dep, better prosody, no API cost) but the #1 chunking fix already
resolved the drop pain and this is a real lift (model, MPS, packaging). Revisit only if
edge-tts breaks again or voice quality becomes a priority. Documented, not scheduled.

---

## Rollout

Branch `feat/briefing-enhancements-v2`; spec committed first. Implement #5, #1, #2 (new code
+ tests), then #3/#4 (config + docs). Full pytest + ruff, then a live render via
`launchctl start com.neuralnoise.brief` to confirm the verification + narrator + (configured)
notify fire end-to-end before merge. Defaults are conservative: `narration_style` defaults to
`dialogue`, `notify_on` to `never`, `min_audio_ratio` to 0.9 — committed code changes nothing
until the gitignored `briefing.toml` opts in.
