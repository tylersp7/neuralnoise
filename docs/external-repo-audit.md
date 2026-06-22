# External Repo Audit

> **Update 2026-06-22:** A deeper, **code-verified** pass (each repo cloned and read, with "does it do what it says" verdicts and license analysis) now lives in [`research/`](research/README.md). It confirms this document's conclusion — the same three best near-term transfers — and adds a prioritized, license-clean backlog. Notably it found several headline features here are stubs or vaporware (hexu's "anti-churn memory" is unbuilt; AI-Powered-Email-Summarizer is an empty README; inbox-forge's Excel export is dead code). Treat `research/` as the current source of truth; this file remains the original README-level survey.

## Goal

Review adjacent audio, briefing, research, and summarization repos for features or workflows that would materially improve `neuralnoise` as a local-first personal briefing system.

## Recommendation Summary

### Strongest Near-Term Adds

1. Add briefing templates and output modes.
   Multiple repos treat one source bundle as the input to several output experiences instead of one fixed script path.
2. Add a `doctor` or setup health workflow.
   Several repos invest in preflight/setup checks. `neuralnoise` now has source status and audit views, but not a single operator-facing preflight command.
3. Add richer transcript ingestion and transcript-first workflows.
   Multiple repos treat transcripts as the central normalized input for later summary/podcast generation, which fits `neuralnoise` well.
4. Add higher-fidelity audio rendering options.
   Some repos show stronger multi-speaker TTS, emotion/prosody control, and voice customization than the current default path.
5. Add output companion artifacts beyond the audio file.
   Study notes, source maps, summaries, and transcript experiences repeatedly show up as high-value companion surfaces.

### Worth Considering Later

1. Browser and mobile capture flows for sending source material into a local queue.
2. OCR and slide extraction from video/transcript workflows.
3. Agentic research pipelines for deep-dive episodes.
4. More robust caching and resumability around expensive summarization/render steps.

### Low Priority Or Poor Fit

1. Public SaaS workflows and growth surfaces.
   Useful for product inspiration, not for the current local/private direction.
2. Education-specific quizzes and exam prep as a core feature.
   Transferable only if `neuralnoise` deliberately broadens into study tooling.

## Repo Findings

### PageLM

Repo:
`https://github.com/CaviraOSS/PageLM`

What looks useful:

- Multi-output learning artifacts such as smart notes, flashcards, quizzes, and mind maps suggest a strong pattern: one normalized source bundle can feed several downstream products, not just one podcast script.
- Voice transcription and document parsing point toward a transcript-first ingestion path that could complement `nn brief` for local audio/video and document sources.
- Collaborative or debate-style interaction modes suggest future `deep dive` and `compare` briefing templates rather than a single neutral summary voice.

Best transfer to `neuralnoise`:

1. Add alternate output modes from one briefing bundle.
2. Add richer local transcript/document ingestion before rendering.
3. Add companion note artifacts beside the audio output.

What does not fit as well:

- Student/exam-specific flows such as homework help and quizzes are not core to the personal briefing replacement unless `neuralnoise` intentionally moves into study tooling.

### deer-flow

Repo:
`https://github.com/bytedance/deer-flow`

What looks useful:

- Agentic research workflow orchestration is the clearest takeaway. This is a stronger model for future `deep dive` briefings than the current single-pass ranking-and-render flow.
- Setup and health tooling such as a setup wizard and `doctor` style checks are directly relevant. `neuralnoise` should likely add one consolidated preflight command.
- Better operator surfaces around tracing, debugging, and workflow inspection reinforce the direction of `audit`, `history`, and `source status`.

Best transfer to `neuralnoise`:

1. Add `nn brief doctor`.
2. Add a research/deep-dive mode with multi-step source gathering before script generation.
3. Add richer run diagnostics and explicit workflow state transitions.

What does not fit as well:

- General-purpose open-ended research agents are broader than the current briefing scope and should remain optional.

### summarize

Repo:
`https://github.com/steipete/summarize`

What looks useful:

- Transcript-first treatment of media inputs is highly relevant. It suggests `neuralnoise` should normalize local audio/video and YouTube-like material into text before later briefing stages.
- OCR and slide extraction are useful additions for videos, talks, and decks that have visual content not captured in speech alone.
- Cache-aware, resumable summarization and simple operator commands are a strong workflow fit for repeated local use.

Best transfer to `neuralnoise`:

1. Add local media-to-transcript ingestion.
2. Add optional OCR/slide extraction for video-based briefings.
3. Add resumable preprocessing and caching around transcript jobs.

What does not fit as well:

- The repo is centered more on summarization than end-to-end briefing publication, so it is better as an ingestion inspiration than a product-shape template.

### BibiGPT-v1

Repo:
`https://github.com/JimmyLv/BibiGPT-v1`

What looks useful:

- Broad source capture across video, audio, webpages, and documents is relevant for expanding `nn brief` beyond RSS/manual/IMAP.
- Strong emphasis on quick capture and later summarization suggests a future browser-to-local-queue workflow.
- The repo’s caching and asynchronous workflow hints are relevant for keeping repeated transcript/summarization jobs cheap and robust.

Best transfer to `neuralnoise`:

1. Add a local source queue for URLs and media.
2. Add richer media and webpage ingestion.
3. Add caching and resumable processing around expensive source extraction.

What does not fit as well:

- Public-product and platform-specific distribution surfaces are less useful for the current local/private direction.

### SoulX-Podcast

Repo:
`https://github.com/Soul-AILab/SoulX-Podcast`

What looks useful:

- High-fidelity podcast audio generation is the main takeaway: multi-speaker control, emotional nuance, and better prosody are directly relevant if `neuralnoise` wants a step up in final audio quality.
- Voice customization and stronger dialogue performance could make future briefing modes more expressive without changing the retrieval/audit stack.

Best transfer to `neuralnoise`:

1. Add more expressive multi-speaker templates.
2. Add higher-fidelity TTS backend options and voice presets.
3. Add render-mode selection based on episode type, such as calm digest versus conversational deep dive.

What does not fit as well:

- Full podcast-production emphasis can outrun the simpler daily-briefing product if adopted too early.

### AI-Video-Transcriber

Repo:
`https://github.com/wendy7756/AI-Video-Transcriber`

What looks useful:

- Subtitle/transcript-first processing is again the key fit. This reinforces that local transcript extraction should be a first-class connector path in `neuralnoise`.
- BYO-model configuration and local workflow ergonomics align well with the repo’s privacy-friendly direction.
- Translation, optimization, and summary stages suggest a pipeline where transcript cleanup happens before script planning.

Best transfer to `neuralnoise`:

1. Add local audio/video transcript connectors.
2. Add preprocessing stages such as cleanup, language normalization, and optional translation before planning.
3. Add model-selection ergonomics for local or privacy-sensitive ingest flows.

What does not fit as well:

- Video-specific UI concerns are less important than the transcript-processing architecture itself.

### hexu

Repo:
`https://github.com/broomva/hexu`

Audit basis:

- Reviewed a shallow local clone at `/private/tmp/hexu-audit`.
- Verified the claimed core surfaces in code: Gmail fetcher, Calendar fetcher, RSS fetcher, LiteLLM dialogue generation, pluggable TTS, feed publishing, CLI, OAuth setup script, and cron wrapper.
- Ran the repo's focused test suite for fetchers, dialogue, feed, Podcastfy adapter, and OmniVoice renderer: `38 passed`.

What it actually implements:

- A thin pipeline: Gmail metadata/snippets, Calendar events, and RSS entries are fetched, assembled into one prompt context, turned into a two-host script via LiteLLM, rendered to audio, and published into an RSS feed.
- Gmail intake is read-only via Gmail API OAuth and only collects subject, sender, snippet, timestamp, and Gmail's `IMPORTANT` label.
- Calendar intake is read-only via Google Calendar OAuth and collects near-term events with title, time, location, attendee count, and optional description.
- News intake is feed-level only via RSS/Atom and dedupes by exact URL.
- The TTS layer is the strongest engineering area: Podcastfy, OmniVoice, Sesame, and Kokoro paths exist, and OmniVoice in particular has substantial request/response and failure-path coverage.

Where the README overstates or compresses reality:

1. "Claude fallback" is not implemented as an explicit fallback workflow.
   The config exposes `ANTHROPIC_API_KEY`, but dialogue generation makes one LiteLLM call against `config.llm_model`; there is no retry or provider failover logic.
2. "Email summaries" are really Gmail snippets plus prompt-time narration.
   The Gmail fetcher does not fetch full bodies, thread structure, or extract action items; it only passes subject, sender, snippet, timestamp, and importance into the prompt.
3. "News summarization" is really RSS summary forwarding plus final-script synthesis.
   There is no article extraction, cross-source clustering, or separate summarization stage before the dialogue prompt.
4. The prompt layer is not hardened against source prompt injection.
   Raw email snippets and RSS summaries are inserted directly into the user prompt without explicit untrusted-source boundaries or sanitization rules like the ones already present in `neuralnoise`.

Useful transfers to `neuralnoise`:

1. Keep the pipeline decomposition simple.
   `hexu` is useful as a reminder that Gmail/news/calendar → prompt → audio → feed can stay operationally small if the boundaries are clear.
2. Preserve the feed-first podcast delivery path.
   The local feed publishing flow is straightforward and fits the same "subscribe from any podcast app" goal.
3. Add an optional two-host render mode.
   `hexu`'s NotebookLM-style host alternation is one of its clearest product-level differentiators and could become a future `nn brief` render/template mode.
4. Borrow the stronger TTS abstraction pattern, not the whole prompt stack.
   The OmniVoice and Podcastfy adapters are the strongest, most-tested pieces of the repo.
5. Keep read-only Google OAuth connectors on the roadmap.
   `hexu` confirms that Gmail and Calendar read-only OAuth is a practical long-term path beyond IMAP bootstrap.

What `neuralnoise` should explicitly not copy:

- Prompting raw email/news source text without stronger safety wrapping.
- Depending on one large final prompt instead of doing source scoring, artifact generation, validation, and audit in explicit intermediate steps.
- Treating snippets as equivalent to true email summarization.
- Claiming provider fallback behavior that is not encoded in control flow.

Best near-term transfers reinforced by this repo:

1. Calendar and task sources.
   This is the strongest direct gap `hexu` highlights for `neuralnoise`: mixing daily context with inbox/news materially improves usefulness.
2. Mode-specific planning and ranking.
   `hexu` is mostly one big prompt; `neuralnoise` should keep its stronger structured-planning direction and extend it with a dedicated two-host or conversational mode rather than collapsing back to one flat context dump.
3. Read-only email preprocessing.
   The repo shows the demand clearly, but also shows why `neuralnoise` should do better: sender rules, key-point/action-item extraction, and mailbox-scoped querying before planning.
4. Richer diagnostics and feed ergonomics.
   `hexu` has a clean feed path and a minimal cron wrapper, but `neuralnoise` should keep its stronger doctor/audit/history path and extend it rather than simplifying down.

## Cross-Repo Recommendations For NeuralNoise

### Build Next

1. Richer transcript connectors
   Local transcript-file ingestion, local document ingest, YouTube transcript URLs, and local media files are now base capabilities. Media transcription can now prefer local `whisper` CLI or fall back to OpenAI; next add deeper native/local ASR, OCR/slide extraction, cleanup, translation, and resumable preprocessing.
2. Mode-specific planning
   Templates now exist, but they still share one broad planning path. Add stronger mode-specific structure and host behavior.
3. Better rendering modes
   Render profiles now exist for speed/quality; next deepen them with stronger TTS/provider presets and mode-specific defaults.
4. Companion artifacts
   Transcript, packet, and HTML summary artifacts now exist; next add source-to-claim maps and richer local presentation.
5. Scheduling preflight
   `nn brief doctor` now exists; next integrate it into scheduled-run wrappers and failure notifications.

### Keep Optional

1. Full agentic research orchestration.
2. Education-first quiz/flashcard outputs.
3. Public SaaS or sharing features.

## Additional Email And News Repo Findings

### Inbox Forge

Repo:
`https://github.com/ChenxingJi-Innovate/inbox-forge`

Status:

- I could not reliably inspect this repo from the current environment because GitHub fetches for that URL were unavailable during review.

Recommendation:

- Recheck this repo later if it becomes fetchable, but do not block current `neuralnoise` planning on it because the other reviewed repos already cover the strongest email and news workflow patterns.

### Aomail

Repo:
`https://github.com/aomail-ai/aomail-app`

What looks useful:

- Multi-provider email support across Gmail, Outlook, and IMAP reinforces that `neuralnoise` should keep IMAP as the bootstrap path but leave room for read-only OAuth connectors later.
- AI categorization, summaries, custom rules, and "search emails or ask AI questions" support a stronger operator workflow around triage rather than one passive daily dump.
- Multi-account handling and analytics suggest useful future admin surfaces once the local-first core is stable.

Best transfer to `neuralnoise`:

1. Add source-level email rules such as priority senders, blocklists, and topic labels that affect ranking before summarization.
2. Extend `nn brief ask` so mailbox-derived items are easy to query as a separate slice of context.
3. Keep the future connector plan read-only and provider-flexible rather than binding the product to one mailbox vendor.

What does not fit as well:

- Reply composition, forwarding, and inbox mutation are outside the current read-only private briefing scope.
- Multi-account dashboards and SaaS analytics are lower priority than source quality, ranking, and calendar/news synthesis.

### AI News Automation

Repo:
`https://github.com/Deepender25/AI-news-Automation`

What looks useful:

- The repo emphasizes parallel feed collection, recency windows, duplicate detection, fallback summarization, health checks, and email-ready HTML delivery.
- Its article evaluation flow treats ranking as a distinct step before summarization, which is a good fit for `nn brief`.
- Operationally, diagnostics and timed pipeline stages are a useful model for scheduled local runs.

Best transfer to `neuralnoise`:

1. Add configurable recency windows for news-heavy briefings instead of one generic freshness heuristic.
2. Add a stronger fetch-stage summary in `doctor` or `schedule` output so a failing news source is obvious before render time.
3. Add simple pipeline timing metrics per run so slow fetch, summarize, or render stages are visible in history/audit output.

What does not fit as well:

- Hosted-serverless deployment patterns and Brevo-specific delivery are less relevant than the ranking, fallback, and diagnostics workflow.

### news-summarizer

Repo:
`https://github.com/Nutlope/news-summarizer`

What looks useful:

- It is a simple article-to-summary pipeline that keeps the expensive generation step narrow and explicit.
- The repo calls out cost controls such as rate limiting and caching, which remain important for any repeated summarization surface.
- Streaming summary UX is less relevant to CLI-first `nn brief`, but the idea of incremental operator feedback still transfers.

Best transfer to `neuralnoise`:

1. Add caching for repeated article and transcript summarization so re-runs do not reprocess unchanged inputs.
2. Add tighter bounds around which articles get summarized after ranking, especially for news-focused runs.
3. Add clearer "in progress" reporting for long ingest or transcription steps so local scheduled jobs are easier to debug.

What does not fit as well:

- Public web-app abuse controls matter less for a local-private install than resumability and cache reuse.

### CondenseIt

Repo:
`https://github.com/wildlifechorus/condenseit`

What looks useful:

- This is the strongest direct fit for news ingestion and ranking: multiple source types, local-or-remote LLM choice, preference learning, transparent ranking reasons, category balancing, schedule controls, and budget visibility.
- Website diffs, Google News search, Hacker News, Reddit, GitHub releases, and podcast feeds are all strong inputs for a personal briefing workflow.
- The explicit "Why ranked here?" breakdown is especially relevant because `neuralnoise` already has score reasons and should expose them more clearly.

Best transfer to `neuralnoise`:

1. Add richer news source connectors such as Google News RSS search, website watch/diff sources, Hacker News, Reddit, GitHub releases, and podcast feed discovery.
2. Strengthen ranking with category balance, source diversity, time decay, optional reranking, and explicit explanation output in audit/history surfaces.
3. Add lightweight preference learning from note tags, asks, skips, or future ratings so recurring interests influence ranking without making the system opaque.
4. Add schedule controls and simple budget/cost visibility for local LLM or remote API usage.

What does not fit as well:

- A browser-first digest reader/admin product is useful inspiration, but the immediate need is connector and ranking depth inside the existing local CLI workflow.

### AI-Powered-Email-Summarizer

Repo:
`https://github.com/mvkro1/AI-Powered-Email-Summarizer`

What looks useful:

- The repo is small, but the cross-provider and multilingual summary angle is relevant for mailbox sources.
- Key-point extraction is a useful framing: some email inputs should become compact bullets or action items rather than long narrative summaries.

Best transfer to `neuralnoise`:

1. Add optional email-specific summary modes such as key points, action items, and sender digest blocks before those items enter the final episode plan.
2. Add language normalization and optional translation for non-English mail before ranking and synthesis.

What does not fit as well:

- The repo does not appear to add deeper operational workflow patterns beyond those already covered by the stronger email/news repos.

## Updated Recommendation Summary For Email And News

### Strongest Additions From This Pass

1. Strengthen news ranking and explanation output.
   The biggest gap is not fetching one more feed; it is making ranking more recency-aware, source-diverse, mode-aware, and explainable.
2. Add richer read-only source connectors around news and monitoring.
   Google News search, website diffs, Hacker News, Reddit, GitHub releases, and podcast discovery are all high-value local briefing inputs.
3. Add email-specific preprocessing before final episode planning.
   Mail items should support sender rules, topic labels, action-item extraction, key-point mode, translation, and mailbox-scoped querying.
4. Add resumability, caching, and run diagnostics.
   Scheduled local runs need artifact reuse, timing visibility, and preflight failure reporting, especially for news fetch and transcript jobs.

### Keep The Same Best Near-Term Transfers

These repo findings reinforce the same three remaining near-term transfers rather than replacing them:

1. Mode-specific planning and ranking.
   This now clearly includes news ranking explanations, source diversity, category balance, sender/topic rules, and optional mode-aware reranking.
2. Calendar and task sources.
   Email and news summarization become much more useful once they can be fused with today's meetings, reminders, deadlines, and action items.
3. Richer preprocessing around OCR, translation, and resumable transcript jobs.
   This should now also include multilingual email normalization, cached summarization, and resumable fetch/transcribe stages for long-running source jobs.

## Sources

- PageLM: `https://github.com/CaviraOSS/PageLM`
- deer-flow: `https://github.com/bytedance/deer-flow`
- summarize: `https://github.com/steipete/summarize`
- BibiGPT-v1: `https://github.com/JimmyLv/BibiGPT-v1`
- SoulX-Podcast: `https://github.com/Soul-AILab/SoulX-Podcast`
- AI-Video-Transcriber: `https://github.com/wendy7756/AI-Video-Transcriber`
- Inbox Forge: `https://github.com/ChenxingJi-Innovate/inbox-forge`
- Aomail: `https://github.com/aomail-ai/aomail-app`
- AI News Automation: `https://github.com/Deepender25/AI-news-Automation`
- news-summarizer: `https://github.com/Nutlope/news-summarizer`
- CondenseIt: `https://github.com/wildlifechorus/condenseit`
- AI-Powered-Email-Summarizer: `https://github.com/mvkro1/AI-Powered-Email-Summarizer`
