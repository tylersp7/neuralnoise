# Spec — Briefing Layer Enhancements (2026-06)

Turns the [`docs/research/`](../research/README.md) audit backlog into ordered, testable implementation tickets. Each ticket names the real code seam it touches, the source repo + license, an effort estimate, and a test plan. Sequenced into tranches; tranches ship independently.

## Goals

Advance the three confirmed near-term transfers, plus license-clean cross-cutting wins:
1. **Mode-specific planning & ranking** — add preference learning and real per-mode structure (currently heuristic).
2. **Calendar & task sources** — *use* the existing connectors in planning (we already fetch them).
3. **Richer preprocessing** — OCR, translation, and smarter transcript acquisition.

## Implementation status (updated 2026-06-22)

| Tranche | Status | Notes |
|---|---|---|
| T1 — preprocessing utilities | ✅ shipped | `preprocessing.py` (23 tests); `strip_llm_artifacts` wired into `ask` |
| T2 — preference-learning ranker | ✅ shipped | `preferences.py` + ratings table + `nn brief rate` + scoring wiring (14 tests) |
| T3 — mode-specific planning + model-by-role | ✅ shipped | `blueprints.py` typed sections + outline artifact + `ModelRoles` (13 tests) |
| T4 — richer preprocessing | 🟡 partial | shipped: translation gate + chunker + `translate_text` (injectable client), summary cache (`summary_cache` table + key). **remaining:** subtitle fast-path + `<podcast:transcript>` chain (need yt-dlp/network fixtures), wiring `translate_text`/cache into the ingest media path, faster-whisper config, vision OCR |
| T5 — output / TTS | 🟢 mostly | shipped: two-host persona prompt, `Script`/`ScriptLine` schema + parser + transcript, edge-tts synthesizer, **and `EdgeTTSRenderBackend` wired into `nn brief run --render` via `render_backend = "edge"`** (LLM dialogue-script step + edge-tts synth → episode `output.mp3`; 6 backend tests). **remaining:** OmniVoice backend, `esperanto` spike, and a live end-to-end run to confirm edge-tts audio on this machine |
| T6 — calendar fusion + connectors + cross-cutting | 🟢 mostly | shipped: Reddit/HN connectors, no-reply filter (now on **both** IMAP + Gmail builders), anti-padding directive, `coverage_gaps` warnings in `run`. RSS recency fallback **and Gmail metadata-only fetch already existed** (`_ingest_gmail` uses `format=metadata` + `metadataHeaders`, snippet only — verified, no change needed). shipped: opt-in calendar/task **fusion** (`ensure_personal_context` reserves a slot for today's calendar+tasks in digest/conversation, displacing the lowest news item). **remaining:** nothing material — T6 complete for the verifiable scope |

All shipped work is committed + pushed to `origin/main`; full suite green (132 tests). Also fixed a pre-existing Python-3.11 f-string SyntaxError in `reporting.py`.

The remaining items in T4/T5/T6 share one trait: they need an external dependency or live service (yt-dlp subtitle download, a running edge-tts/OmniVoice TTS backend, a live Gmail fetch) to verify honestly, so they're left as focused integration follow-ups rather than committed untested.

## Current-state anchors (verified)

- Scoring: `ingest.score_items()` (ingest.py:203) — additive, transparent via `BriefingItem.score_reasons`; `_apply_diversity_penalty` (ingest.py:323); dedupe `dedupe_items()` + `_dedupe_key()` (ingest.py:298/1230).
- Planning: `planner.build_episode_plan()` (planner.py:22); per-mode selection `_select_items_for_template` (planner.py:194); static `_template_blueprint` (planner.py:392); markdown in `render_episode_markdown` (planner.py:72).
- State: `storage.BriefingStore` + `SCHEMA`/`MIGRATIONS` (storage.py:16/62) — tables `sources/items/episodes/notes`, scoped by `briefing_id`. **No ratings table.**
- Models: `models.py` — `BriefingItem` has `score`/`score_reasons`/`category`; `BriefingConfig` has `interests`, `source_diversity_penalty`, `media_transcription_provider`. `BriefingTemplate` = digest/deep-dive/compare/study-notes/conversation.
- Config: TOML via `config.load_config()` (config.py:184); starter in `STARTER_CONFIG`.
- Tests: `tests/test_briefing.py` (49 tests), pytest + `typer.testing.CliRunner`, direct module imports.

## Testing strategy (per CLAUDE.md hybrid policy)

- **TDD for pure logic / filters / ranking math** — Tranche 1 utilities, the preference-scoring signals, time-decay, dedup, per-mode selection, sentence clipping. Test written first; the test is the spec.
- **Integration tests with committed real fixtures** — external boundaries: a captured RSS `<podcast:transcript>` sample, a yt-dlp subtitle JSON, a Gmail metadata payload, a Reddit/HN JSON page. Test parsing/coercion against the fixture.
- **Contract tests** — the script-gen→TTS schema (`{title, lines:[{speaker, paragraph}]}`) pinned on both producer and consumer; model-by-role config keys pinned against the renderer.
- **CLI tests** — every new `nn brief` subcommand gets a `CliRunner` test.
- Every change updates tests in the same commit. No deferred tests.

---

## Tranche 1 — Pure-logic preprocessing utilities  ·  [Task #2]

New module `src/neuralnoise/briefing/preprocessing.py`. All pure functions, TDD-first. Low risk, immediately useful, license-clean (Apache/MIT).

| Ticket | Source (license) | Seam | Effort |
|---|---|---|---|
| `strip_llm_artifacts(text)` — scrub "let me know"/"feel free to"/meta-closings (EN + CJK) | AI-Video-Transcriber (Apache) | new module; wire into `planner.render_episode_markdown` summary output + `query` answers | S |
| `clip_at_sentence_boundary(text, max_chars)` — clip at last `./!/?/\n\n`, hard-cut only if last break <50% | summarize (MIT) | new module; use in `score_items`/ingest content truncation | S |
| `caption_is_truncated(text, duration_s)` — `words < duration/3` for >3min | summarize (MIT) | new module; consumed in Tranche 4 subtitle path | S |
| `split_into_sentences(text)` — robust sentence split (no naive `". "`) | news-summarizer lesson | new module | S |
| `time_decay_weight(age_days, half_life_days)` — `exp(-ln2/half_life·days)` | condenseit (MIT) | new module; consumed by Tranche 2 | S |

**Tests:** `tests/test_preprocessing.py` — table-driven cases incl. CJK tails, abbreviation edge cases ("Dr. Smith"), boundary < 50%, decay half-life math (`weight(half_life) == 0.5`).

---

## Tranche 2 — Preference-learning ranker (Priority 1)  ·  [Task #3]

Port condenseit's transparent, additive learning ranker (MIT). The biggest single win.

1. **Ratings store** — add `ratings` table to `storage.SCHEMA` (`item_key, briefing_id, rating REAL, signal TEXT ['explicit'|'read'|'skip'|'replay'|'save'|'dismiss'], created_at`); `BriefingStore.add_rating()` / `list_ratings()`. Idempotent `CREATE TABLE IF NOT EXISTS`. **[M]**
2. **`nn brief rate <item> <1-5>` CLI** + implicit capture hooks (later: mine play/skip). We have no GUI, so explicit `rate` is the cold-start path. **[S]**
3. **Preference signals in `score_items`** — new `preferences.py` building a profile from ratings: liked/disliked term overlap, title bigram overlap, source-mean−neutral, category-mean−neutral, implicit signals (read=3.8/save=4.5/dismiss=1.5 scaled 0.5), **time-decay** (Tranche 1) weighting each rating (30-day half-life default), auto-derived dislike keywords from 1–2★ vocab. **[M]**
4. **`score_breakdown`** — extend `BriefingItem` with an optional `score_breakdown: dict[str, float]` (keep `score_reasons` for prose) so each signal's contribution is inspectable. **[S]**
5. Config: `preference_learning_enabled` (default false), `preference_half_life_days` (30), `min_ratings` (5). **[S]**

**Tests (TDD):** `tests/test_preferences.py` — decay direction, min_ratings gate, explicit>implicit dominance, dislike-keyword derivation, breakdown sums to score delta. CLI test for `rate`.

**Caveat:** batch profile rebuild per run is fine at single-user scale (document it).

---

## Tranche 3 — Mode-specific planning + model-by-role (Priority 1)  ·  [Task #4]

Give each mode real structure instead of only item selection + a static blueprint.

1. **Per-mode section schema** — Pydantic models with `Literal` slot names per mode (e.g. digest = `[headlines, why_it_matters, watchlist]`; deep-dive = `[thesis, evidence, tensions, implications]`), in a new `blueprints.py`. Replaces the flat `_template_blueprint` string list with a typed, fillable structure carried on `EpisodePlan.blueprint`. **[M]**
2. **Phase-split planning** — optional Phase-1 outline (assign selected items → sections) written as an inspectable artifact (`episode_outline.json`) before script-gen/TTS spend (deer-flow/open-notebook). **[M]**
3. **Coverage checklist gate** — per-mode required-coverage (e.g. morning brief must include a calendar glance if calendar items exist); surfaced in `doctor`/audit, not a hard failure by default. **[S]**
4. **Model-by-role registry** — `BriefingConfig.models: {outline, script, tts, embedding}` (open-notebook pattern) so a mode can use a cheap planner + premium script model. Thread into render backend. **[S]**

**Tests (TDD):** per-mode schema population from a fixed item set; outline assigns every selected item to exactly one section; coverage gate flags a missing calendar glance; config round-trips model-by-role.

---

## Tranche 4 — Richer preprocessing in ingest (Priority 3)  ·  [Task #5]

1. **Subtitle fast-path** — before media Whisper transcription, try platform captions (yt-dlp) + `caption_is_truncated` guard (Tranche 1); fall back to Whisper. Extends the resumable media job in `ingest.py`. **[M]**
2. **Podcast `<podcast:transcript>` RSS chain** — in the RSS/podcast path, prefer a published transcript (Podcasting 2.0) → enclosure → og:audio before transcribing. **[M]**
3. **Chunked LLM translation** — `should_translate()` gate (normalize `zh-cn`/`zh-hans`→`zh`, skip if source==target) + paragraph→sentence chunking + per-chunk position context, for foreign transcripts → English. **[M]**
4. **faster-whisper anti-hallucination config** — if/when faster-whisper is used: `condition_on_previous_text=False`, VAD, temp ladder. **[S]**
5. **Summary cache** — `(url_hash, mode, model) → summary` in SQLite to skip re-summarization across episodes. **[S]**
6. **Vision-LLM OCR ingestion** — optional screenshot/image source → base64 vision call (the OCR piece). **[M]**
7. **`whisper-cli` (whisper.cpp) local backend fallback** — ✅ **shipped 2026-06-23** (`ingest.py` + `cli.py` doctor + tests). Before: `_local_whisper_available()` only matched a binary literally named `whisper` (openai-whisper) and `_transcribe_media_local()` hardcoded its CLI, so `brew install whisper-cpp` (gives `whisper-cli`, *not* `whisper`) did **not** count and `auto` mode silently fell through to OpenAI. Now whisper.cpp is a real fallback **after** openai-whisper. Three non-obvious requirements handled:
   - **Explicit model path, no auto-download.** whisper.cpp needs a GGML `.bin` via `-m`; it never fetches one (the brew post-install warning). **Resolution is env-only via `WHISPER_CPP_MODEL`** — `_resolve_whisper_cpp_model()` returns the path only if the file exists. `_local_whisper_available()` reports whisper.cpp ready only when **both** `shutil.which("whisper-cli")` and a resolvable model are present. **Decision: dropped the originally-planned `BriefingConfig.whisper_cpp_model_path` field** — threading it through `_resolve_transcription_provider`/`_transcribe_media_job`/`_ingest_media` would break existing tests that monkeypatch those with fixed-arity lambdas, and env-only matches the established `OPENAI_API_KEY` precedent (also env-only, read at point of use). Revisit if declarative TOML config is wanted later.
   - **16 kHz mono WAV input.** `whisper-cli` (dr_wav) does not decode the mp3 that `_extract_audio_track()` produces, so `_run_whisper_cpp()` transcodes (`ffmpeg -i <mp3> -ar 16000 -ac 1 <wav>`) then cleans up the temp wav + generated txt.
   - **Different argv + output.** `whisper-cli -m <model> -f <wav> -otxt -of <prefix>` → reads `<prefix>.txt` (`-of` is a *prefix*, not a dir). openai-whisper stays preferred; whisper.cpp used only when `whisper` is absent.
   - **Doctor:** distinguishes openai-whisper ready · whisper.cpp present-but-no-model (actionable hint: "download a ggml `.bin` and set `WHISPER_CPP_MODEL`, or install openai-whisper") · neither.

**Tests:** integration tests against committed fixtures (subtitle JSON, `<podcast:transcript>` RSS sample); unit tests for `should_translate` + chunker; cache hit/miss. Network calls mocked. **For ticket 7:** unit truth-table for `_local_whisper_available()` (monkeypatch `shutil.which` + `WHISPER_CPP_MODEL`: `whisper`→True; only `whisper-cli`+model→True; only `whisper-cli` no model→**False**; neither→False); contract test that backend dispatch builds the correct argv per backend (assert argv shape, don't run the binary); integration test that the whisper.cpp branch transcodes to WAV then reads/cleans up `<prefix>.txt` via a stub `whisper-cli` that writes a known transcript; doctor reports the present-but-no-model state distinctly from ready.

---

## Tranche 5 — Output / TTS upgrades  ·  [Task #6]

1. **Two-host dialogue prompt + persona spec** — port hexu's `daily-briefing-system.md` + `two-host-personas.md` (MIT) into the `conversation` mode prompt (currently inline in planner.py:93-102 / 378-383). **[S]**
2. **Structured script schema** — `{title, lines:[{speaker, paragraph}]}` as the script-gen→TTS contract (deer-flow/open-notebook); enables transcript-from-artifact + per-line isolation. **[S]**
3. **Per-line TTS fail-loud** — replace any silent-WAV degradation with explicit failure after retries (deer-flow); **avoid hexu's silent-episode trap**. **[S]**
4. **edge-tts free tier + OmniVoice local backend** — new render backends behind the existing `render_backend` surface (`RenderBackend` literal in models.py:35); edge-tts = zero-key default, OmniVoice = local voice cloning (hexu `tts/omnivoice.py`, MIT). **[M]**
5. **Evaluate `esperanto`** (open-notebook, MIT) for multi-LLM + multi-TTS behind one factory vs. hand-rolled backends. Spike first; adopt only if it reduces glue. **[S spike]**

**Tests:** schema contract test (producer + consumer agree); fail-loud raises on synth error (no silent WAV); render-backend registry resolves edge/omnivoice; `esperanto` spike documented.

---

## Tranche 6 — Calendar/task fusion + connectors + cross-cutting (Priority 2)  ·  [Task #7]

1. **Calendar/task fusion** — a planner path/mode that guarantees today's calendar + tasks appear when present (ties to Tranche 3 coverage gate). We already ingest them; this is planning use. **[M]**
2. **Reddit + Hacker News connectors** — keyless public JSON (condenseit, MIT); add `reddit`/`hackernews` to `SourceType` + handlers in ingest.py. **[S]**
3. **Gmail metadata-only fetch** — `format=metadata` + snippet, never body (hexu) — privacy-forward; apply to the gmail connector. **[S]**
4. **No-reply / bulk-sender filter** — `is_no_reply_email()` + domain blocklist before scoring (aomail pattern, reimplement). **[S]**
5. **Cross-cutting:** anti-padding/anti-repetition prompt directives (AI-news-Automation/news-summarizer); domain→readable-name map (so TTS doesn't read URLs); recency `published_parsed→updated_parsed` fallback. **[S each]**

**Tests:** connector parsing against committed Reddit/HN JSON fixtures; no-reply filter table; domain-map; gmail metadata shaping.

---

## Sequencing & licenses

Execution order: **T1 → T2 → T3 → T4 → T5 → T6** (T1 underpins T2/T4; T2/T3 are Priority 1). Within a tranche, pure-logic tickets first (TDD), then integration.

**License posture (from the audit):** copy freely from MIT/Apache (hexu, condenseit, summarize, deer-flow, open-notebook, AI-Video-Transcriber); **reimplement only** (do not copy code) for AGPL (aomail), GPL (BibiGPT), non-commercial (PageLM), and no-license (inbox-forge, AI-news-Automation, news-summarizer) sources. All "reimplement" tickets above take only the *pattern*, written fresh.

## Out of scope (deferred, with reason)

- **SoulX-Podcast local TTS** — CUDA/Linux-only, unusable on the Mac target; revisit on a Linux GPU or MPS port.
- **Adopting any external framework wholesale** (LangGraph/deer-flow harness, open-notebook app, hexu as a base) — we keep our architecture; see the audit's strategic verdicts.
