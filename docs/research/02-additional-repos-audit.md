# 02 — Additional Repos Audit

Code-level audit of six more repos (NotebookLM clone, research harness, summarizer CLI, video/audio summarizers, local TTS engine) for the same useful features and workflows. See [README](README.md) for the consolidated backlog and license posture.

---

## PageLM
Repo: `CaviraOSS/PageLM` · **Non-commercial custom license (patterns only if commercial)** · TypeScript (Express + LangGraph + React) · 1661★

✅ Mostly real — a NotebookLM clone producing podcasts, quizzes, Cornell notes, and flashcards from study materials. Document ingest (PDF/DOCX/MD) → chunk (512/30) → embed → Chroma/JSON vector store. Multi-provider LLM (Ollama default) and multi-provider TTS (Edge TTS default/free → ElevenLabs/Google/speech-sdk gateway).

Gaps found at the code level:
- **Flashcards are NOT AI-generated** — `/flashcards` is pure CRUD (`routes/flashcards.ts`), despite the README implying generation.
- **The podcast pipeline ignores uploaded documents** — `makeScript` receives only a `topic` string, not RAG-retrieved content; the RAG layer exists but isn't wired into podcast/notes.

Transferable (TS→Python port; patterns only — license):
- **[S] Two-speaker podcast system prompt** (`services/podcast/index.ts:10-46`): 8–16 alternating segments with tone rules → adapt segment count/tone per our digest vs deep-dive modes.
- **[M] Multi-provider TTS abstraction + ffmpeg concat** (`utils/tts/index.ts`): per-segment synth → individual mp3 → ffmpeg concat list; provider switch (Edge free/ElevenLabs/Google). Python equivalents: `edge-tts`, `elevenlabs`, `google-cloud-texttospeech`. Caveat: native multi-speaker render (speech-sdk `generateConversation`) has no Python equivalent — use per-segment.
- **[M] Cornell Notes prompt→JSON→PDF** (`services/smartnotes/index.ts`): `{title, notes, summary, questions[], answers[]}` maps directly to our `study-notes` mode; two-pass LLM (attempt + strict retry) + `extractFirstJsonObject`. PDF via `pypdf`/`reportlab`.
- **[S] LLM JSON coerce+validate chain** (`services/quiz/index.ts:56-105`): `stripFences → extractArray → tryParse → coerce → validate` + retry → trivial Python port for planner schema outputs.
- **[M] ExamLab LangGraph retry graph + file cache** (`examlab/generator.ts:192-206`): SHA-256 key on (type, count, style, difficulty, topic, prompt) avoids regenerating identical sections when mode/sources are unchanged.
- **[S] Transcription post-processing → study materials** (`transcriber/index.ts:245-296`): summary/keyPoints/topics/terms+defs/questions schema for media-ingest enrichment.

Skip: React frontend, the homework/Pomodoro scheduler (≠ our calendar-context reading), flashcard CRUD, LangChain model abstraction (we use the OpenAI SDK), debate/companion routes.

---

## deer-flow
Repo: `bytedance/deer-flow` · **MIT** · Python 3.12 (LangGraph multi-agent harness) · 73,174★

✅ Mostly real — a hosted multi-agent harness with prompt-based "skills." Has a **real, production-grade podcast TTS pipeline** (`skills/public/podcast-generation/scripts/generate.py`). But "deep research" / "consulting analysis" are **prompt methodology documents** (the `SKILL.md` *is* the implementation), simpler than the marketing implies, and audio "mixing" is literally `b"".join(chunks)` (a misnomer). Most of the repo is overkill for us.

Transferable PATTERNS (don't adopt the framework — it would replace AG2):
- **[S] Structured script schema** `{"locale","title","lines":[{"speaker","paragraph"}]}` as the script-gen→TTS contract → enables speaker tagging, per-line failure isolation, and transcript generation from one artifact.
- **[S] Per-line TTS, fail-loud + ordered parallel assembly** (`tts_node`): fail the whole run if any line can't synthesize after retries (a partial briefing is worse than a clear error). `ThreadPoolExecutor` + `results[idx]` ordered assembly — usable directly with OpenAI TTS. **This is the right antidote to hexu's silent-WAV masking.**
- **[S] Phase-split episode planning** — Phase 1 = ranked, mode-specific outline (item → segment); Phase 2 = script-gen from that outline. Produces an inspectable/overridable artifact *before* spending TTS budget. Serves Priority 1; cost is one extra LLM call.
- **[M] Per-mode structured templates** — named per-format slot schemas (Daily Digest vs Deep-Dive). Implement each mode as a Pydantic model with `Literal` slot names the planner fills. This is the core of mode-specific planning.
- **[M] Quality-bar checklist as a pre-synthesis gate** — verify coverage before writing (e.g. "morning brief = news + calendar glance + one deep item") via a Pydantic model the planner must satisfy.
- **[S] Static system prompt + dynamic context injection** (`DynamicContextMiddleware`) — keep the base prompt static (prefix-cache friendly), inject today's date/calendar/items as a separate block.

Skip: the LangGraph/LangChain framework, subagent executor, memory/tracing middleware, skills installer/sandbox/MCP, multi-channel gateways — all hosted-product infra; we're a batch, local-first CLI with AG2 already coordinating.

---

## summarize (steipete)
Repo: `steipete/summarize` · **MIT** · TypeScript (Node/Bun monorepo) · 6,239★ · real vitest suite

✅ Real and high quality — "point at any URL/YouTube/podcast/file, get the gist." CLI + Chrome extension + core library. The unified content-extraction layer is the relevant part and is genuinely well-engineered.

Transferable (TS→Python; MIT):
- **[S] Caption truncation-detection heuristic** (`youtube/provider-flow.ts:27-33`): reject a caption track when `wordCount < durationSeconds/3` for >3 min videos, then fall back to audio transcription → prevents silently ingesting broken auto-captions.
- **[S] Transcript-only short-circuit table** (`transcript-only-strategies.ts:31-86`): an array of `{matches, transcriptMode}` to route Spotify/Apple/direct-media without an HTML fetch → port as a Python dispatch dict; kills per-source if/else sprawl.
- **[M] Podcast RSS transcript chain** (`rss-transcript.ts`): try `<podcast:transcript>` (Podcasting 2.0, JSON/VTT/plain, preference-ranked) → `<enclosure>` → `og:audio`. **We currently skip free transcripts that are already published** → saves Whisper cost. `feedparser` gives the enclosure; `<podcast:transcript>` needs a small manual XML parse.
- **[M] Content-budget clip at sentence boundary** (`cleaner.ts:54-68`): clip at the last `./!/?/\n\n` before the limit; hard-cut only if the last break is <50% through → prevents garbled mid-sentence LLM context.
- **[M] Structured tagged prompt + sponsor suppression** (`link-summary.ts`, `summary-system.ts`): `<instructions>/<context>/<content>` blocks + "Treat sponsors as if they do not exist" → podcast ad-reads are a major noise source; copy the phrasing verbatim.
- **[L] Transcription provider cascade, Groq-first** (`whisper/core.ts:80-161`): Groq → ONNX local → whisper-cpp → AssemblyAI/Gemini/OpenAI/FAL, with an ffmpeg transcode retry on codec error. Groq is fast + cheap; add via the `groq` Python SDK.

Skip: Chrome extension, Slides extraction, Twitter/X, Firecrawl (paid), Apify fallback, the exact URL-routing list (we already have it in Python).

---

## BibiGPT-v1
Repo: `JimmyLv/BibiGPT-v1` · **GPL-3.0 (copyleft — reimplement, don't copy)** · TypeScript (Next.js) · 6,115★

⚠️ Partial — paste a YouTube/Bilibili URL → AI bullet summary. Only **Bilibili and YouTube (existing captions, no Whisper)** are implemented; `Podcast`, `Meeting`, `LocalVideo`, `LocalAudio` are **enum-only stubs** — the README's broad multi-platform claims describe the hosted v2 product, not this repo. The long-content "chunking" is a recursive random-drop byte-truncation (lossy) — not a model to follow.

Transferable (reimplement — GPL):
- **[S] Bilibili subtitle acquisition** (`fetchBilibiliSubtitleUrls.ts`): two-API-call pattern for multi-part videos + SESSDATA cookie rotation → reference *if* we ever add Bilibili.
- **[S] Subtitle grouping / timestamp normalization** (`reduceSubtitleTimestamp.ts`): group raw lines into fixed-size chunks with optional timestamp prefix — a ~60-line pure function, trivial Python port.
- **[M] Multi-dimensional cache key** (`getCacheId.ts`): key by `videoId + language + detailLevel + model` so cache hits only when all generation-affecting params match → adopt for our transcript/summary cache.
- **[S] Configurable-output prompt** (language/bullet-count/outline-depth/emoji/detail-level), with `wordsCount = (detailLevel/100)*2` as a verbosity dial.

Skip: Upstash rate-limiting, LemonSqueezy payments, Supabase auth, the fragile `savesubs.com` YouTube proxy (we use yt-dlp), and the lossy random-drop truncation.

---

## SoulX-Podcast
Repo: `Soul-AILab/SoulX-Podcast` · **Apache-2.0** · Python 3.11 (PyTorch) · 3,454★

✅ Real but ⛔ **unusable for our stack today.** A genuine multi-speaker, zero-shot-voice-cloning TTS engine (audio tokenizer → Qwen3-1.7B with interleaved speech tokens → flow matching → HiFiGAN), native N-speaker (S1–S4) dialogue from 5–15s reference clips. English supported but Mandarin-primary; no streaming.

Viability as a render backend:
- **Mac (Apple Silicon): not viable** — hard `.cuda()` calls throughout, no MPS path, and `triton` (a hard dep) doesn't install on macOS.
- **Linux GPU VPS: viable** with 8GB+ VRAM via the `hf` engine path; ~$0.50–1.50/hr GPU VPS, ~30–90s for ~2 min audio (estimated — no published RTF). Trades the ElevenLabs cloud dep for a GPU-VPS dep + ops burden, no streaming. **Integration effort: L** — expects pre-tokenized mel + speaker embeddings, not a simple `text→audio` call.

Recommendation: **learn from, don't adopt yet.**
- **[S] Paralinguistic inline tags** (`<|laughter|>`, `<|sigh|>`, `<|breathing|>`) → usable in our dialogue script format *today*, fed to ElevenLabs/Hume.
- **[S] JSON input schema** `{speakers:{S1:{prompt_audio,prompt_text}}, text:[[S1,"…"]]}` → a clean model for how our render-backend interface should be spec'd so any backend (cloud or local) can be swapped in later.
- Revisit when: a Linux GPU is available, or `mlx-audio`/`mlx-community` ports a CosyVoice2-style model to MPS, or a CPU-quantized GGUF emerges. For local/free audio now, prefer **edge-tts** or **OmniVoice** (doc 01).

---

## AI-Video-Transcriber
Repo: `wendy7756/AI-Video-Transcriber` · **Apache-2.0 (direct-lift OK)** · Python (FastAPI + faster-whisper + yt-dlp) · 2,794★

✅ Real and substantial — transcribe + summarize videos/podcasts, multi-platform (= yt-dlp coverage), multi-language. The strongest **translation** layer in the whole audit, directly serving Priority 3. (No OCR despite the name.) A 3-pass LLM pipeline: optimize → translate → summarize, with task persistence across restarts.

Transferable (both Python — direct lift; Apache):
- **[S] `strip_llm_artifacts()`** (`llm_sanitize.py`): a ~12-line direct lift, 6 regex passes that scrub "let me know"/"feel free to"/Chinese meta-closings from **every** LLM output — our `content.md` has the same problem. Copy as-is.
- **[S] faster-whisper anti-hallucination config** (`transcriber.py:56-74`): `vad_filter=True`, `min_silence_duration_ms=900`, `condition_on_previous_text=False` (prevents the long-audio runaway loop), `compression_ratio_threshold=2.3`, temperature ladder `[0.0, 0.2, 0.4]` → apply verbatim if/when we move to faster-whisper.
- **[M] Subtitle fast-path** (`video_processor.py:61-153`): `fetch_subtitles()` tries the yt-dlp subtitle API before downloading audio (~10× faster; YouTube has subs ~70% of the time), with VTT rolling-append dedup + SRT parser → adopt in our resumable transcript jobs: skip Whisper when a platform subtitle exists.
- **[M] Chunked LLM translation** (`translator.py:139-311`): paragraph-first then sentence-fallback chunking at 4000 chars, with `should_translate()` (normalizes `zh-cn`/`zh-hans` → `zh`, skips if source==target) and per-chunk position context injected into the prompt → exactly the long-foreign-transcript → English pattern we want.
- **[M] Transcript optimization prompts** (`summarizer.py:270-328`): strip timestamps, merge split sentences, preserve pronouns, re-paragraph (the English path is directly usable). Caveat: +1 GPT call per transcript.
- **[S] Audio normalization** (`video_processor.py:35-59`): one ffmpeg invocation → mono 16kHz AAC — the correct Whisper pre-processing for arbitrary local files.

Skip: the FastAPI web UI / SSE / `tasks.json`, the generic summarizer prompts (we have a planner), the char-ratio language detector (Whisper returns `info.language`), Docker.
