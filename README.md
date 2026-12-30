# NeuralNoise: your morning news, read to you

NeuralNoise collects the news, email, calendar and notes you choose, picks what matters
to you, and turns it into a short audio briefing with its sources listed.

It is built on [Leonardo Piñeyro's NeuralNoise](https://github.com/leopiney/neuralnoise),
an AI podcast studio. This version adds the daily briefing (`nn brief`) and keeps the
studio (`nn generate`).

**[Try the morning brief demo](https://claude.ai/artifact/GReRnT93xcX44bfsnWdP6j)**: it uses
made-up news and runs in your browser.

## What it does

- **Collects** from news feeds, Google News, Hacker News, Reddit, websites, GitHub releases,
  YouTube transcripts, email, Google Calendar and Tasks, documents, recordings and your own
  notes. Everything is read-only.
- **Chooses** by your interests, how recent a story is and how you rated earlier ones. It
  records why each story was picked.
- **Speaks** as one narrator or two hosts, with a transcript.
- **Checks itself.** It flags a script that cites a source it was not given. With the free
  Edge voices, it also flags audio that came out shorter than the script.
- **Delivers** an MP3 and a private podcast feed on your computer, with an optional Telegram
  or webhook message when it is ready.

```mermaid
flowchart LR
    A[Your sources] --> B[Collect and remove repeats]
    B --> C[Rank by interests, age and ratings]
    C --> D[Write the script]
    D --> E[Read it aloud]
    E --> F[Check sources and length]
    F --> G[MP3, transcript and feed]
    G -. your ratings .-> C
```

## Quick start

You need Python 3.11 to 3.13, [uv](https://docs.astral.sh/uv/) and
[FFmpeg](https://ffmpeg.org/).

```bash
git clone https://github.com/tylersp7/neuralnoise.git
cd neuralnoise
uv sync --extra edge
uv run nn brief init
```

This creates `briefing.toml`. Add a note, or change `enabled = false` to `true` on a source in
`briefing.toml` (Hacker News needs no account). Then build a written briefing, which needs no
API key:

```bash
uv run nn brief note add --title "Friday" "Call the plumber before noon."
uv run nn brief run
```

To hear it, set `render_backend = "edge"` in `briefing.toml`, put your `OPENAI_API_KEY` in a
`.env` file and run:

```bash
uv run nn brief run --render
```

The episode is saved in `output/briefings/`. If something is missing,
`uv run nn brief doctor` says what.

## Everyday commands

Put `uv run` in front of each one.

| Command | What it does |
| --- | --- |
| `nn brief run --render` | Build today's briefing and read it aloud |
| `nn brief audio` | Read the latest script aloud with the Edge voices, or finish a recording that stopped |
| `nn brief rate` | Rate the latest stories from 1 to 5, one by one |
| `nn brief ask "question"` | Answer from your saved notes and stories |
| `nn brief note add --title "..." "..."` | Save a note for the next briefing |
| `nn brief doctor` | Check settings, keys and sources |
| `nn brief source status` | Show which sources have gone quiet |
| `nn brief history` | List recent briefings and whether they passed their checks |
| `nn brief video` | List the latest stories, then make a one-minute video of the one you pick |
| `nn brief verify-audio` | Transcribe the latest Edge-voice episode and look for missing words (needs Whisper) |
| `nn brief feed`, then `nn brief serve` | Offer the episodes as a private podcast feed |
| `nn brief schedule --hour 7` | Print a daily schedule for macOS |

Ratings change the ranking once you set `preference_learning_enabled = true` and have rated
five stories. Recent ratings count more than old ones.

Many news feeds send only headlines. With `read_articles = true` under `[briefing]`, which new
setups have, the briefing looks for the full articles behind the stories it picked. It uses an
article only when its headline matches the story, so some stories stay as headlines. Long articles
are cut at 4,500 characters.

The [briefing guide](docs/local-huxe-quickstart.md) covers every source, email and Google
sign-in, narration styles, notifications and schedules.

## Choosing where the work happens

| Step | Online | On your computer |
| --- | --- | --- |
| Writing the script | OpenAI by default, or Anthropic, Gemini and others | A model in [Ollama](https://ollama.com/) |
| Reading it aloud | Microsoft Edge voices (free, no key) or ElevenLabs | Kokoro or Qwen3-TTS |
| Transcribing recordings | OpenAI | Whisper or whisper.cpp |

To write the script for the Edge voices with a local model, add this at the end of
`briefing.toml`:

```toml
[briefing.models]
script = "ollama:qwen3"
```

Ollama's default limit can be too small for a long briefing. If stories go missing, raise its
[context length](https://docs.ollama.com/context-length).

For local voices, run `uv sync --extra edge --extra kokoro`, set
`render_backend = "neuralnoise"` and run `uv run nn init` to choose the
model and voices. See [local voices](docs/studio.md#local-voices-kokoro-and-qwen3-tts).

**Privacy.** Your settings, database, episodes and `.env` stay on your computer and are
ignored by git. Any step you leave online sends that text or audio to its provider, including
email and calendar items if you turned those sources on. `read_articles` sends the headlines and
links of news stories to [Firecrawl](https://www.firecrawl.dev/), never your email, calendar or
notes. Leave it off if you follow a private news feed.

## Make a short video of one story

```bash
uv sync --extra edge --extra video
uv run playwright install chromium       # once: the browser that draws the video
uv run nn brief video                    # list the latest stories
uv run nn brief video S2 --script-only   # write the script, so you can edit it
uv run nn brief video S2                 # record the voice and draw the video
```

You get a 1080p `video.mp4` with captions and a `captions.srt`, in the episode's folder under
`videos/`. The script model picks from five kinds of scene (headline, message, steps,
comparison and number). NeuralNoise then looks for each number and quote in the story, and
stops if one isn't there, written the same way.

That check has limits. A real number can still be used for the wrong thing ("5 gigawatts" for
"5 megawatts"), a minus sign can be lost, a quote can be cut short, and words such as "doubled"
or "a third" aren't checked. Read the script and watch the video before you share it.

The story goes to your script model, and the spoken lines go to Microsoft's free Edge voice
service. The page that draws the video loads its fonts from Google. Emails, calendar events and
tasks are refused, and so is any story whose source is no longer in your config.

To show your website at the end, set `video_credit` under `[briefing]`.

## Make a podcast from an article

The original studio is included. It takes web pages, PDFs and YouTube links, and writes a
conversation, an interview or a narrated story:

```bash
uv run nn init
uv run nn generate --name my-episode https://example.com/article
```

See the [studio guide](docs/studio.md) for models, voices, music and editing the script.

## Updating from the June 2026 version

- Use Python 3.11 to 3.13. Version 3.14 is not supported yet.
- The studio's OpenAI and Hume voices are gone, along with `config/config_openai.json` and the
  other files like it. Run `uv run nn init` to create `neuralnoise.json`. Briefings that use
  `render_backend = "edge"` are not affected.
- OpenAI turns off `gpt-4o` and `gpt-4o-mini`
  [on January 14, 2027](https://developers.openai.com/api/docs/deprecations). If `briefing.toml`
  names one of them under `[briefing.models]`, change it to `gpt-6-luna`. `nn brief doctor`
  reminds you.
- To get full articles, add `read_articles = true` under `[briefing]` in `briefing.toml`. Existing
  setups keep it off, because it uses an online service.
- Feeds that send whole articles are now read in full, so your `include` and `exclude` words match
  more of them.
- Recordings without a transcript file are transcribed once more, because an earlier version
  could keep the words of an older recording.

## Development

```bash
uv sync
uv run pytest
uv run pre-commit run --all-files
```

The briefing is in `src/neuralnoise/briefing/`, the studio in the rest of `src/neuralnoise/`.
The briefing code is exempt from the studio's stricter style and type checks for now.

## Credits and license

The studio, its agents and the `nn` command are the work of
[Leonardo Piñeyro](https://github.com/leopiney) and the contributors to
[the original project](https://github.com/leopiney/neuralnoise). The daily briefing was added
by [Tyler Sparks](https://github.com/tylersp7).

[MIT License](LICENSE).
