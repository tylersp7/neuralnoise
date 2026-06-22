# 01 — Huxe Successor + Email/News Summarizers

Deep-dive of the direct competitor (hexu) and six email/news summarization repos. Each was cloned and read at the code level. See [README](README.md) for the consolidated backlog and license posture.

---

## Part A — hexu (the direct competitor)

Repo: `https://github.com/broomva/hexu` · **MIT** · Python ≥3.11 · single commit `8b0b126`, 0★, created & last pushed 2026-06-04 (never iterated)

hexu describes itself as a self-hosted, "anti-churn" daily AI podcast briefing — a successor to the sunset Huxe: Gmail/Calendar/RSS → two-host dialogue → RSS feed, via Podcastfy + LiteLLM + local TTS. It is the closest analog to our project and is also Python.

### What's real (verified, tested)
- **Pipeline** `sources → context → dialogue → audio → publish`, orchestrated in `pipelines/daily_briefing.py:35-130`; a second `pipelines/topic_explore.py` does ad-hoc topic episodes.
- **Ingest:** Gmail (`gmail.readonly`, `format=metadata` — Subject/From/Date + snippet, **never the body**, flags `IMPORTANT`), Calendar (`calendar.readonly`, primary, now→+Nh), RSS (feedparser, dedup-by-URL **within a single run only**). Filtering is minimal — no keyword/weight/recency ranking; the raw top-15 articles (300 chars each) are handed to the LLM with "pick 1–2 interesting."
- **Dialogue:** one LiteLLM call (default `gemini-2.5-pro`, temp 0.7) against a strong file-based NotebookLM-style prompt (`prompts/daily-briefing-system.md` + `prompts/two-host-personas.md`): HOST_A analyst / HOST_B curious, strict `[HOST_A]:`/`[HOST_B]:` alternation, 5–7 min, privacy rules. **Podcastfy is used only for TTS, not dialogue generation.** A tolerant regex parser merges accidental same-speaker runs (`dialogue/generator.py:65-112`).
- **TTS:** `podcastfy` default → edge-tts (free/keyless) or openai/elevenlabs/gemini; **`omnivoice`** = the only other real renderer (per-turn POST to a local OmniVoice Studio backend at `127.0.0.1:3900`, base64 WAV, stdlib `wave` concat with 0.35s gaps, voice cloning, 646 languages, free).
- **Publish:** feedgen with the podcast extension → iTunes-compatible RSS with `<enclosure>` (length from `stat().st_size`) + `itunes_duration`; hand-written RSS fallback. Served by stdlib `ThreadingHTTPServer` over `output/` on `:8080`. Scheduling = a plain crontab line calling `scripts/cron-daily.sh`.
- **State:** flat files (`output/episodes.json` + `feed.xml` + `audio/*.wav`) — **no database, no multi-workspace, single feed/user.** Config via `pydantic-settings`; storage is `LocalStorage` or `S3Storage` (boto3, R2/MinIO).

### What's NOT real (claims vs. code) — the key finding
- **"Anti-churn memory" does not exist.** A repo-wide search finds no cross-day state, no "what did we cover yesterday," no story clustering. The README's `Smart deduplication…` / `Memory of past episodes…` are unchecked roadmap bullets. "Anti-churn" in practice means **vendor/cost durability** (own your TTS so the stack can't be killed like Huxe was), *not* "don't repeat yesterday's stories." This is the single feature that most distinguishes the project on paper, and it isn't built.
- **No automatic "Claude fallback"** — `anthropic_api_key` is read into settings but never used; it's Gemini-only unless you hand-edit `LLM_MODEL`.
- **`sesame` and `kokoro` TTS are silent-WAV stubs** (`# TODO` where the model call should be). With `HEXU_ALLOW_SILENT=1`, a misconfigured run **silently produces a valid-but-silent episode** — a failure mode to consciously avoid in our renderer.

### Head-to-head
- **hexu ahead of us:** a working two-host dialogue + TTS + RSS path *today* with a polished prompt; the OmniVoice local voice-cloning renderer; edge-tts as a free default; a clean LiteLLM provider seam.
- **We are far ahead:** we **have** the anti-churn memory hexu only promises (SQLite cross-day dedup); ~13 connectors vs. its 3; transparent ranking + a multi-mode planner vs. zero ranking and two fixed modes; a safety/redaction stage; multi-workspace; and richer outputs (content.md/manifest/transcript/citations/summary.html) vs. audio+RSS only.

### Transferable (both Python — direct lift; all MIT)
1. **[S] Dialogue system prompt + persona spec** (`prompts/daily-briefing-system.md`, `two-host-personas.md`) → our `conversation` mode, near-verbatim. The best free artifact in the whole audit. Adapt length per mode.
2. **[M] OmniVoice local renderer** (`tts/omnivoice.py`) → a fully-local, voice-cloning TTS option alongside OpenAI/ElevenLabs/Hume; the per-turn POST + stdlib `wave` concat (`_concat_wavs`, 202-242) is reusable as-is. Caveat: user must run the separate OmniVoice Studio backend; response field parsing is guess-based — confirm against a live backend.
3. **[S] edge-tts free/keyless default tier** → removes the API-key barrier on first run. Caveat: unofficial MS endpoint — ToS/reliability risk for a shipped product.
4. **[S] feedgen podcast-RSS + minimal fallback** (`feed/publisher.py:61-131`) → confirm our `:8787` feed carries iTunes `<enclosure>`/`itunes_duration` for podcast clients.
5. **[S] Gmail metadata-only fetch** (`fetchers/gmail.py:108-128`) → privacy-forward, cheap; mirror if our gmail connector currently pulls full bodies.
6. **[M] LiteLLM provider-agnostic seam** with injectable `completion` for tests — cheap multi-provider; though `esperanto` (doc 03) is the stronger option.

### Hosting verdict
**Extend neuralnoise — do not switch to hexu as the base.** hexu is a single-commit, 0★, never-iterated scaffold that doesn't implement its own headline differentiator (which we already have). Rebasing onto it would mean discarding our memory/SQLite/~13 connectors/ranking/modes/safety/multi-workspace to gain a script prompt, an OmniVoice renderer, and an RSS publisher — all small lifts into our existing code. Neither project uses Docker; both are `uv`-run Python with cron, so hexu offers no deployment advantage, and its browser-redirect OAuth wizard is slightly more awkward headless. Lift items 1–6 above; the OmniVoice + edge-tts renderers are the most valuable net-new capabilities.

---

## Part B — Email & News Summarizers

### inbox-forge
Repo: `ChenxingJi-Innovate/inbox-forge` · **No license (all rights reserved → reimplement only)** · Python (FastAPI + SQLite + DeepSeek/Qwen) · 17★

⚠️ Partial — tagline "Gemini → per-user Excel" is **false**: the Excel writer (`excel_service.py`) is well-written but never imported/routed (dead code), and Gemini was replaced by DeepSeek + Qwen (only the stale tagline/`run.sh` still say Gemini). The genuine, working feature is a **per-contact rolling dossier**. Low maturity (no tests, destructive DROP+rebuild migrations).

Transferable (reimplement — no license):
- **[S] Rolling-summary accumulation** (`deepseek_service.py:141-198`): pass the prior capped summary + last N item summaries, ask the LLM to summarize the new item *and* rewrite a 4-sentence rolling digest. Clean fix for unbounded prompt growth; key it per-source/per-topic (they key per-contact).
- **[S] Dual-prompt output-language enforcement** with "keep names/entities in original form" rules → serves the translation-preprocessing priority.
- **[S] Item-state taxonomy** (`Needs reply / In progress / Awaiting them / Resolved` + `current_topic` + `open_action_items`) as structured JSON → adapt for item tagging in ranking ("new development on ongoing story").
- **[M] Vision-LLM screenshot ingestion** (`vision_service.py:114-172`): PIL→JPEG→base64→vision call with a multi-image fusion prompt → a concrete pattern for the **OCR** preprocessing priority.

Skip: dead Excel export, FastAPI web server + magic-link auth, Turso dual-mode, contact-grouping model.

### aomail-app
Repo: `aomail-ai/aomail-app` · **AGPL-3.0 + commercial clause (local use OK; reimplement if distributed)** · Python (Django/DRF + Postgres) + Vue · 63★

✅ Mostly real — categorize+summarize is complete end-to-end; multi-provider LLM dispatch (Anthropic/Gemini/OpenAI/Mistral/Groq/DeepSeek); email via Gmail API / MS Graph / IMAP. Pure LLM-over-text (no embeddings/vector DB). Knowledge-tree Q&A is naive (LLM picks from a JSON list). One runtime bug in `apply_rule_actions` (`utils.py:332`).

Transferable (high-value items are pure Python, near-zero coupling):
- **[S] Single-shot categorize/score JSON prompt** (`prompts.py:140-211`): returns topic, response-needed tier, relevance, importance tier, flags, summary → maps straight onto item-inclusion ranking; add a `tts_inclusion_score`.
- **[S] `preprocess_email()` / `html_clear()`** (`email_processing.py:273-299`): pure BS4 HTML strip + whitespace normalize → drop-in pre-redaction cleaner.
- **[S] `flags` schema** `{spam, scam, newsletter, notification, meeting}` → a compact LLM signal to drop promo/spam in the safety stage *before* planning.
- **[M] User-defined importance guidelines as prompt injection** — plain-English config strings define "episode-worthy"; they even use an LLM to help *write* those guidelines.
- **[S] `is_no_reply_email()` + domain blocklist** → filter bulk senders before scoring.

Skip: OAuth/webhook plumbing, Django/DRF/Stripe billing, Vue frontend, knowledge-tree Q&A.

### AI-news-Automation
Repo: `Deepender25/AI-news-Automation` · **No license** · Python (Vercel serverless + Gemini + Brevo email) · 9★

✅ Real but minimal — fetch 6 hardcoded RSS feeds → per-article Gemini summary → HTML email. Sequential LLM calls risk the 200s ceiling; dedup is exact-normalized-title only; no cross-run state (same articles recur daily); no ranking.

Transferable (reimplement):
- **[S] Parallel RSS fetch with per-feed timeout** (`index.py:32-93`): `ThreadPoolExecutor` + `socket.setdefaulttimeout(3)` + `as_completed(timeout=15)` → one slow feed can't stall the fetch.
- **[S] Recency window filter** with `published_parsed → updated_parsed` fallback (an easy-to-miss correctness detail).
- **[M] Anti-padding summary prompt** (`index.py:172-177`): asks for who/what/significance in 3–4 sentences, "no generic industry commentary" → reduces TTS filler.
- **[S] Tiered fallback for failed summaries** → degrade to RSS body text rather than drop the item.
- **[S] Domain→readable-name mapping** → so TTS doesn't read out "technologyreview.com".

Skip: Brevo email, Vercel handler, HTML email template.

### news-summarizer (Nutlope)
Repo: `Nutlope/news-summarizer` · **No license** · TypeScript (Next.js + GPT-3) · 376★

⚠️ Stale demo — TechCrunch-only (hardcoded `.article-content`, no null guard), uses deprecated `text-davinci-003` (live deploy is broken), `max_tokens:200` truncates. A ~200-line PoC; cautionary rather than exemplary.

Transferable (1-liner ports / lessons):
- **[M] Anti-repetition prompt directive** ("Do not repeat sentences; make sentences clear and complete") → add to our summarize prompt.
- **[S] Sentence-split display** for scannable bullets → use Python `nltk.sent_tokenize()` (not a naive `". "` split) in the `content.md` renderer.
- **[L] Summary cache** (intended but never shipped): cache `url_hash → summary` in SQLite to skip re-summarizing the same article across episodes.
- **[M] Article-body extraction lesson:** prefer a fallback chain (site class → `<article>` → readability). Use `trafilatura`/`newspaper3k` in Python.

Skip: SSE/ReadableStream (our `openai` SDK `stream=True` covers it); no ranking/dedup/structured-output exists.

### condenseit ⭐
Repo: `wildlifechorus/condenseit` · **MIT (clean to lift)** · Python 3.11+ (FastAPI + SQLite + numpy) · 70★ · ~10.9k LOC, 14 test files

✅ **Real and over-delivers** — this is the standout for Priority 1. Self-hosted "learning" news digest: 8 source types → local-or-cloud LLM summaries → browser digest. **No TTS, no podcast RSS** (browser-only) — so it's the *intelligence/ranking* analog, not the output analog; our audio+RSS output stays differentiated.

Head-to-head: ahead of us on preference learning, Reddit+HN connectors, LLM rerank, semantic-embedding dedup, and hardened cheap-LLM JSON parsing. We're ahead on audio/RSS output, connector breadth (imap/gmail/cal/tasks/media/pdf), the episode planner/modes, multi-workspace, and PII redaction.

Transferable (both Python — lift approach directly; MIT):
- **[M] Preference-learning ranker** (`learning/preference_engine.py`, 1098 LOC, unit-tested) — the prize. Additive **named** signals → a transparent `score_breakdown` dict (matches our ethos exactly). 11 signals: keyword boosts, liked/disliked term+bigram overlap, TF-IDF cosine, category/source mean−neutral, **implicit signals** (read=3.8★ / save=4.5★ / dismiss=1.5★, scaled 0.5 so explicit dominates), synonym boost, embedding-centroid cosine, LLM-topic overlap, LLM rerank. **Exponential time-decay** `exp(-ln2/half_life·days)` (30-day default) weights every rating so recent taste dominates; auto-derives a negative-keyword list from 1–2★ vocabulary. Caveat: batch (rebuilds the profile each run — fine single-user); we have no GUI, so we need an `nn brief rate` command or to mine play/skip/replay.
- **[S] Reddit + Hacker News collectors** (`collectors/{reddit,hackernews}.py`) — keyless public JSON, ~260 LOC total. Caveat: Reddit's unauth JSON is increasingly rate-limited from datacenter IPs (fine for local single-user).
- **[S] Time-decay + auto-derived negative keywords** (`_time_decay :1042`, `learned_disliked_keywords :802`) — cheap, self-contained.
- **[M] LLM rerank as a blended, fail-safe top-K pass** (`learning/reranker.py`) — blends `blend·llm + (1-blend)·classical`, degrades to classical order on any error; `build_profile_narrative` works at **cold start** (before any ratings) from a free-text profile.
- **[M] Two-stage dedup run *after* ranking** (`orchestrator.py:737`) — Jaccard title ≥0.35 → semantic embedding cosine; the best-scored member of each story cluster survives.
- **[S] Hardened cheap-LLM JSON parser** (`providers/base.py`) — 5 fallback strategies, partial-field recovery from truncated JSON, strips CJK refusal-tails (for local/cheap models).
- **[S] Category-balanced selection gated on learned prefs** (`pipeline/article_balance.py`) — coverage-first + exclude/demote thresholds + empty-digest safety net → the seed of "mode-specific ranking."

Skip: the entire web layer (~2.3k LOC), Preact frontend, in-process asyncio scheduler (use cron/launchd), deploy tooling, OpenRouter budget tracking.

### AI-Powered-Email-Summarizer
Repo: `mvkro1/AI-Powered-Email-Summarizer` · **No license** · 42★

⛔ **Vaporware.** Single commit adding a 25-line README; **zero lines of code**. None of the described files exist. Nothing to transfer. (The 42 stars are README-driven.)

---

## Reaffirmed conclusion

This pass confirms the prior audit's three best near-term transfers — **(1) mode-specific planning & ranking, (2) calendar & task sources, (3) richer preprocessing (OCR/translation/resumable transcripts)** — and now names a license-clean source for each (see the [README backlog](README.md#reaffirming-the-three-near-term-transfers)). The biggest single opportunity is lifting **condenseit's preference-learning ranker** into Priority 1.
