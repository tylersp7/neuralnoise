# Competitive Deep-Dive Audit — 2026-06-22

Code-level audit of 14 adjacent repos (Huxe successors, email/news summarizers, NotebookLM clones, transcript/TTS engines) for features and workflows worth transferring into the `neuralnoise` briefing layer.

This is the **code-verified** pass: each repo was cloned and read (not just its README), with a "does it actually do what it says" verdict, license check, and `file:line`-grounded findings. It supersedes and extends the earlier README-level pass in [`../external-repo-audit.md`](../external-repo-audit.md), whose conclusion it **confirms** (see [Reaffirming the three near-term transfers](#reaffirming-the-three-near-term-transfers)).

## Documents

- [01 — Huxe successor + email/news summarizers](01-huxe-and-email-news-summarizers.md) — hexu deep dive (the direct competitor) + inbox-forge, aomail, AI-news-Automation, news-summarizer, condenseit, AI-Powered-Email-Summarizer, plus the hosting verdict.
- [02 — Additional repos audit](02-additional-repos-audit.md) — PageLM, deer-flow, summarize, BibiGPT-v1, SoulX-Podcast, AI-Video-Transcriber.
- [03 — open-notebook review](03-open-notebook-review.md) — the most capable NotebookLM alternative; what to lift.

## Headline finding

**Stay on our `neuralnoise` fork and cherry-pick.** None of the 14 repos is a better base than what we already have. The closest competitor (hexu) is a single-commit scaffold that **does not implement its own headline feature** ("anti-churn memory") — which we already have. The most capable repo (open-notebook) is the wrong *product* (manual GUI research tool, no briefing cadence, and — tellingly — no citations in its podcasts). The deep audit reaffirms the same three near-term priorities the prior pass landed on, and now names a concrete, license-clean source implementation for each.

## "Does it do what it says?" — verification table

The single biggest value of the code-level pass: several repos' headline features are stubs, dead code, or empty.

| Repo | Verdict | Reality vs. claims |
|---|---|---|
| **hexu** | ⚠️ Partial | Plumbing real & tested; **"anti-churn memory" NOT built** (roadmap only), "Claude fallback" NOT built (Gemini-only), `sesame`/`kokoro` TTS are silent-WAV stubs |
| **condenseit** | ✅ Real | **Over-delivers** — 11-signal preference-learning ranker is real and unit-tested |
| **summarize** (steipete) | ✅ Real | High quality, tested; unified extraction + transcript fallbacks all verified |
| **AI-Video-Transcriber** | ✅ Real | Substantial; subtitle fast-path + multi-language translation real |
| **open-notebook** | ✅ Real | More capable than its README; but **podcast output has no citations** (chat/ask do) |
| **aomail-app** | ✅ Mostly | Categorize/summarize complete; knowledge-tree Q&A naive; one runtime bug |
| **deer-flow** | ✅ Mostly | Podcast TTS real & production-grade; "deep research" is prompt docs; "mixing" = raw concat |
| **PageLM** | ✅ Mostly | Podcast/notes/quiz real; **flashcards are NOT AI-generated**; podcast ignores uploaded docs/RAG |
| **SoulX-Podcast** | ✅ Real, ⛔ unusable for us | Real multi-speaker TTS, but **CUDA/Linux-only** — no Mac/MPS path |
| **AI-news-Automation** | ✅ Real (minimal) | Works; sequential LLM calls, weak dedup, no cross-run state |
| **BibiGPT-v1** | ⚠️ Partial | YouTube/Bilibili real; **podcast/meeting/local-file are enum-only stubs** (the v2 hosted product, not this repo) |
| **inbox-forge** | ⚠️ Partial | Dossier builder real; **"Gemini→Excel" tagline is false** (Excel is dead code, Gemini replaced by DeepSeek) |
| **news-summarizer** (Nutlope) | ⚠️ Stale demo | TechCrunch-only, uses deprecated `text-davinci-003` (live deploy broken); ~200-line PoC |
| **AI-Powered-Email-Summarizer** | ⛔ Vaporware | **README only — zero lines of code** |

## License posture — what we may copy vs. only learn from

Tyler's work is often commercial, so this matters.

| License | Repos | Rule |
|---|---|---|
| **MIT** | hexu, condenseit, summarize, deer-flow, open-notebook | ✅ Copy freely (keep attribution) |
| **Apache-2.0** | AI-Video-Transcriber, SoulX-Podcast | ✅ Copy freely (keep NOTICE) |
| **GPL-3.0** | BibiGPT-v1 | ⚠️ Copyleft — reimplement from patterns, don't copy code |
| **AGPL-3.0 + commercial clause** | aomail-app | ⚠️ Fine for private/local use; reimplement if distributed |
| **Non-commercial (custom)** | PageLM | ⚠️ Patterns only if neuralnoise is/becomes commercial |
| **None (all rights reserved)** | inbox-forge, AI-news-Automation, news-summarizer, AI-Powered-Email-Summarizer | ⚠️ Reimplement only — no license = no grant |

Practically: the highest-value lifts (condenseit's ranker, summarize's extraction, open-notebook's `esperanto`, hexu's dialogue prompt + OmniVoice) are all **MIT/Apache** — clean to use.

## Reaffirming the three near-term transfers

The deep audit **confirms** the prior pass: the three best near-term transfers are unchanged. What's new is a concrete, license-clean source for each.

### Priority 1 — Mode-specific planning & ranking
*The single biggest opportunity. We have transparent ranking but no learning and shallow mode differentiation.*

| Transfer | Source (license) | Effort |
|---|---|---|
| **Preference-learning ranker** — additive named signals → `score_breakdown`, explicit ratings + implicit (read/skip/replay as virtual stars), **exponential time-decay**, auto-derived dislike keywords | **condenseit** (MIT) — `learning/preference_engine.py` | **M** |
| Per-mode Pydantic section templates + phase-split outline→script planning (inspectable artifact before TTS spend) | deer-flow + open-notebook (MIT) | M |
| Model-by-role registry — cheap planner model + premium script model per mode | open-notebook `esperanto` (MIT) | S |
| LLM rerank as blended, fail-safe top-K pass + cold-start free-text profile | condenseit (MIT) | M |
| Coverage/category-balanced selection gated on learned prefs | condenseit (MIT) | S |
| Item-scoring JSON prompt (importance tiers) + `spam/newsletter` flags for the safety stage | aomail (AGPL — reimplement) | S |

> Requires a feedback signal: add an `nn brief rate` command and/or mine play/skip/replay from the player, since we have no GUI to capture stars like condenseit does.

### Priority 2 — Calendar & task sources
*We already ship `google_calendar` / `google_tasks` connectors — the gap is **using** them in planning, not fetching.*

| Transfer | Source (license) | Effort |
|---|---|---|
| Mode that fuses calendar/tasks with news (e.g. "morning brief = headlines + today's calendar glance + one deep item") via a coverage checklist the planner must satisfy | deer-flow pattern (MIT) | M |
| Gmail **metadata-only** fetch (Subject/From/Date + snippet, never body) — privacy-forward & cheap | hexu (MIT) — `fetchers/gmail.py` | S |
| `is_no_reply_email()` + bulk-sender blocklist before scoring | aomail (AGPL — reimplement) | S |
| Reddit + Hacker News connectors (keyless public JSON) — broaden the feed | condenseit (MIT) — `collectors/{reddit,hackernews}.py` | S |

### Priority 3 — Richer preprocessing (OCR / translation / resumable transcripts)
*We have resumable Whisper jobs; the gaps are translation, OCR, and skipping Whisper when captions already exist.*

| Transfer | Source (license) | Effort |
|---|---|---|
| **Subtitle fast-path** — try platform captions (yt-dlp) before downloading+transcribing; ~10× faster, YouTube has them ~70% of the time | AI-Video-Transcriber (Apache) + summarize (MIT) | M |
| Podcast `<podcast:transcript>` RSS chain (Podcasting 2.0) — free transcripts we currently skip | summarize (MIT) | M |
| Chunked LLM **translation** w/ `should_translate()` gate + per-chunk position context (long foreign transcripts → English) | AI-Video-Transcriber (Apache) | M |
| `strip_llm_artifacts()` — scrub "let me know"/meta-closings from every LLM output (direct lift, ~12 lines) | AI-Video-Transcriber (Apache) | S |
| faster-whisper anti-hallucination config (`condition_on_previous_text=False`, VAD, temp ladder) | AI-Video-Transcriber (Apache) | S |
| Caption truncation-detection heuristic (`words < duration/3` → re-transcribe) | summarize (MIT) | S |
| Vision-LLM screenshot ingestion (the **OCR** piece) | inbox-forge pattern (no license — reimplement) | M |
| Transformations-as-insights preprocessing layer (prompt → re-embedded insight at ingest) | open-notebook (MIT) | M |
| Content-budget clip at sentence boundary; hardened cheap-LLM JSON parser; Groq-first transcription cascade | summarize / condenseit | S–L |

### Cross-cutting wins (beyond the three — mostly output/TTS quality)

| Transfer | Source (license) | Effort |
|---|---|---|
| **Two-host dialogue system prompt + persona spec** — the best free artifact found; copy near-verbatim into `conversation` mode | hexu (MIT) — `prompts/daily-briefing-system.md` | S |
| **OmniVoice local TTS renderer** + **edge-tts** free/keyless default tier — local & zero-cost audio | hexu (MIT) — `tts/omnivoice.py` | M / S |
| `esperanto` provider/TTS abstraction — multi-LLM + multi-TTS behind one factory | open-notebook (MIT) | S |
| Structured `{title, lines:[{speaker, paragraph}]}` script schema as the script→TTS contract | deer-flow / open-notebook (MIT) | S |
| Per-line TTS **fail-loud** (vs hexu's silent-WAV masking — a failure mode to avoid) | deer-flow (MIT) | S |
| Per-speaker persona model + 3 seeded casts (digest/deep-dive/panel analogues) | open-notebook (MIT) | S |
| Summary cache keyed `url_hash + mode + model` to skip re-summarization across episodes | news-summarizer / BibiGPT (reimplement) | S |
| Anti-padding / anti-repetition prompt directives | AI-news-Automation, news-summarizer (reimplement) | S |

## Strategic verdicts

- **Hosting (replace Huxe locally / on a VPS):** Extend **our** neuralnoise fork. Vanilla `leopiney/neuralnoise` is only a podcast script+audio generator — it has no email/news ingestion; our briefing layer *is* the Huxe replacement. Run it locally on the Mac for daily briefings; host on a VPS only if you want always-on generation + a remotely-reachable podcast feed (mind the headless Google OAuth — bootstrap the token locally, copy it up). See [doc 01 → Hosting verdict](01-huxe-and-email-news-summarizers.md#hosting-verdict).
- **vs. hexu:** Don't switch. It's thinner than us on every axis that's hard (memory, connectors, ranking, modes, safety, multi-workspace) and only ahead on a dialogue prompt + local TTS, both small lifts. Steal those.
- **vs. open-notebook:** Don't adopt the app. Pip-in its **libraries** (`esperanto` first) and reimplement its patterns into our SQLite/typer stack. Keep our citation-grounded podcast — open-notebook's podcasts aren't cited.
- **Local TTS:** SoulX-Podcast is Mac-unusable today (CUDA/Linux). For local/free audio now, use **edge-tts** (free) or **OmniVoice** (local, from hexu), or `esperanto` for multi-provider. Revisit SoulX when a Linux GPU or an MPS port exists.

## Method & provenance

14 background agents, one per repo, each cloned the repo into a scratchpad and read the code; findings are `file:line`-grounded. Repos were verified to exist first; `leopiney/neuralnoisec` (in the original request) does not exist and was a typo for `leopiney/neuralnoise` — our upstream base, already covered.
