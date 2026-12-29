from __future__ import annotations

import shutil
import tomllib
from pathlib import Path
from typing import Any

from neuralnoise.briefing.models import (
    BriefingConfig,
    BriefingSource,
    InterestProfile,
)

DEFAULT_CONFIG_PATH = Path("briefing.toml")
EXAMPLE_CONFIG_PATH = Path("config/briefing.example.toml")
STARTER_CONFIG = """[briefing]
id = "default"
name = "Local Daily Brief"
description = "A private local audio briefing workspace."
timezone = "America/Denver"
template = "digest"
max_items = 12
max_notes = 5
stale_after_hours = 72
news_recency_hours = 72
# Many news feeds send only headlines. When true, the briefing reads the articles behind
# them with Firecrawl, which gets those headlines and links (never your email or notes).
read_articles = true
source_diversity_penalty = 0.35
preference_learning_enabled = false
preference_half_life_days = 30.0
min_ratings = 5
# When true, digest/conversation episodes always reserve a slot for today's
# calendar + tasks when available (displacing the lowest-scored news item).
ensure_personal_context = false
# render_backend: "neuralnoise" (AG2 multi-agent + studio TTS) or "edge"
# (free/keyless edge-tts; needs the `edge` extra + OPENAI_API_KEY for the
# dialogue-script step). See docs/local-huxe-quickstart.md.
render_backend = "neuralnoise"
# narration_style: "dialogue" (two hosts) or "narrator" (single analyst voice,
# no Q&A — packs more detail per minute for a personal brief).
narration_style = "dialogue"
# Post-render audio gate: flag (warn + notify) when rendered audio is shorter
# than min_audio_ratio of its expected length — catches edge-tts dropping content.
min_audio_ratio = 0.9
# Morning notification: "never" | "always" | "warning" | "failure". Channels are
# env-driven so secrets stay out of this file; unset env = logged no-op.
notify_on = "never"
# notify_webhook_url_env = "NN_BRIEF_NOTIFY_WEBHOOK_URL"
# notify_telegram_token_env = "NN_BRIEF_NOTIFY_TELEGRAM_TOKEN"
# notify_telegram_chat_id_env = "NN_BRIEF_NOTIFY_TELEGRAM_CHAT_ID"

# The model that writes the spoken script for render_backend = "edge": an OpenAI model,
# or "<provider>:<model>" for any other, e.g. "ollama:qwen3" on this computer. To set
# it, add this table at the end of the file:
# [briefing.models]
# script = "gpt-6-luna"
default_render_profile = "balanced"
media_transcription_provider = "auto"
database_path = ".neuralnoise/briefing.sqlite3"
cache_dir = ".neuralnoise/cache"
output_dir = "output/briefings"
feed_path = "output/briefings/feed.xml"
feed_base_url = "http://127.0.0.1:8787"

[interests]
include = [
  "artificial intelligence",
  "openai",
  "agents",
  "startups",
  "markets",
]
exclude = [
  "celebrity",
  "sports rumors",
]

[[sources]]
id = "manual-notes"
type = "manual"
label = "Manual briefing notes"
path = "briefing_sources/manual.md"
weight = 1.5
enabled = true

[[sources]]
id = "meeting-transcript"
type = "transcript"
label = "Meeting transcript"
path = "briefing_sources/meeting.srt"
weight = 1.0
enabled = false

[[sources]]
id = "strategy-doc"
type = "document"
label = "Strategy document"
path = "briefing_sources/strategy.pdf"
weight = 1.0
enabled = false

[[sources]]
id = "youtube-briefing"
type = "youtube"
label = "YouTube transcript"
url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
weight = 0.9
enabled = false

[[sources]]
id = "voice-memo"
type = "media"
label = "Voice memo"
path = "briefing_sources/voice-memo.m4a"
weight = 1.0
enabled = false

[[sources]]
id = "hacker-news"
type = "rss"
label = "Hacker News front page"
url = "https://hnrss.org/frontpage"
category = "news"
weight = 0.8
enabled = false

[[sources]]
id = "google-ai-news"
type = "google_news"
label = "Google News: AI agents"
query = '"AI agents" OR OpenAI OR Anthropic'
category = "news"
highlight_terms = ["launch", "model", "agent", "funding"]
recency_hours = 72
weight = 1.0
enabled = false

[[sources]]
id = "openai-releases"
type = "github_releases"
label = "OpenAI releases"
url = "https://github.com/openai/openai-python"
category = "releases"
recency_hours = 168
weight = 0.9
enabled = false

[[sources]]
id = "product-watch"
type = "website"
label = "Website watch"
url = "https://openai.com/news/"
category = "watch"
highlight_terms = ["launch", "model", "api"]
weight = 0.8
enabled = false

[[sources]]
id = "reddit-localllama"
type = "reddit"
label = "r/LocalLLaMA"
url = "LocalLLaMA"
sort = "hot"
category = "news"
max_messages = 15
weight = 0.8
enabled = false

[[sources]]
id = "hacker-news-front"
type = "hackernews"
label = "Hacker News front page"
query = "front_page"
category = "news"
max_messages = 20
weight = 0.8
enabled = false

[[sources]]
id = "personal-email"
type = "imap"
label = "Personal email"
host = "imap.gmail.com"
port = 993
username_env = "NN_BRIEF_IMAP_USERNAME"
password_env = "NN_BRIEF_IMAP_PASSWORD"
mailbox = "INBOX"
search = "UNSEEN"
max_messages = 25
from_allowlist = []
from_blocklist = []
email_summary_mode = "key-points"
weight = 1.2
enabled = false

[[sources]]
id = "gmail-inbox"
type = "gmail"
label = "Gmail inbox"
oauth_client_secret_path = "client_secret.json"
oauth_token_path = ".neuralnoise/google_token.json"
query = "category:primary newer_than:1d"
max_messages = 25
email_summary_mode = "key-points"
weight = 1.1
enabled = false

[[sources]]
id = "today-calendar"
type = "google_calendar"
label = "Google Calendar"
oauth_client_secret_path = "client_secret.json"
oauth_token_path = ".neuralnoise/google_token.json"
calendar_id = "primary"
recency_hours = 24
max_events = 20
weight = 1.0
enabled = false

[[sources]]
id = "my-tasks"
type = "google_tasks"
label = "Google Tasks"
oauth_client_secret_path = "client_secret.json"
oauth_token_path = ".neuralnoise/google_token.json"
task_list_id = "@default"
recency_hours = 168
max_tasks = 20
weight = 0.9
enabled = false
"""


def load_config(path: Path = DEFAULT_CONFIG_PATH) -> BriefingConfig:
    if not path.exists():
        raise FileNotFoundError(
            f"Briefing config not found at {path}. Run `nn brief init` first."
        )

    data = tomllib.loads(path.read_text(encoding="utf-8"))
    briefing_data: dict[str, Any] = data.get("briefing", {})
    interests = InterestProfile.model_validate(data.get("interests", {}))
    sources = [
        BriefingSource.model_validate(source) for source in data.get("sources", [])
    ]

    return BriefingConfig.model_validate(
        {
            **briefing_data,
            "interests": interests,
            "sources": sources,
        }
    )


def write_starter_config(
    path: Path = DEFAULT_CONFIG_PATH,
    force: bool = False,
) -> bool:
    if path.exists() and not force:
        return False

    path.parent.mkdir(parents=True, exist_ok=True)
    if EXAMPLE_CONFIG_PATH.exists():
        shutil.copyfile(EXAMPLE_CONFIG_PATH, path)
    else:
        path.write_text(STARTER_CONFIG, encoding="utf-8")
    return True
