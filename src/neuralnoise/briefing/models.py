from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


SourceType = Literal[
    "rss",
    "manual",
    "imap",
    "transcript",
    "youtube",
    "document",
    "media",
    "google_news",
    "github_releases",
    "website",
    "gmail",
    "google_calendar",
    "google_tasks",
    "reddit",
    "hackernews",
]
BriefingTemplate = Literal[
    "digest",
    "deep-dive",
    "compare",
    "study-notes",
    "conversation",
]
# OpenAI model for the spoken script, `nn brief ask` and translation.
DEFAULT_TEXT_MODEL = "gpt-6-luna"
# Models OpenAI has announced it is turning off, for `nn brief doctor`:
# https://developers.openai.com/api/docs/deprecations
OPENAI_SHUTDOWNS = dict.fromkeys(
    ("gpt-4o", "gpt-4o-mini", "gpt-4.1", "gpt-4.1-mini"), "January 14, 2027"
)
RenderProfile = Literal["balanced", "fast", "hq"]
TranscriptionProvider = Literal["auto", "openai", "local"]
DetailLevel = Literal["brief", "detailed"]
NarrationStyle = Literal["dialogue", "narrator"]
EmailSummaryMode = Literal["full", "key-points", "action-items", "sender-digest"]
RenderBackend = Literal["neuralnoise", "edge"]
NotifyOn = Literal["never", "always", "warning", "failure"]


class BriefingSource(BaseModel):
    id: str
    type: SourceType
    label: str
    url: str | None = None
    path: Path | None = None
    host: str | None = None
    port: int = 993
    username_env: str | None = None
    password_env: str | None = None
    oauth_client_secret_path: Path | None = None
    oauth_token_path: Path | None = None
    mailbox: str = "INBOX"
    calendar_id: str = "primary"
    task_list_id: str = "@default"
    search: str = "UNSEEN"
    max_messages: int = Field(default=25, ge=1, le=200)
    max_events: int = Field(default=25, ge=1, le=200)
    max_tasks: int = Field(default=25, ge=1, le=200)
    from_allowlist: list[str] = Field(default_factory=list)
    from_blocklist: list[str] = Field(default_factory=list)
    query: str | None = None
    category: str | None = None
    highlight_terms: list[str] = Field(default_factory=list)
    hide_terms: list[str] = Field(default_factory=list)
    recency_hours: int | None = Field(default=None, ge=1, le=24 * 30)
    email_summary_mode: EmailSummaryMode = "full"
    skip_no_reply: bool = False
    search_since_days: int | None = Field(default=None, ge=1, le=30)
    max_per_sender: int | None = Field(default=None, ge=1, le=50)
    sort: str = "hot"
    weight: float = 1.0
    enabled: bool = True


class InterestProfile(BaseModel):
    include: list[str] = Field(default_factory=list)
    exclude: list[str] = Field(default_factory=list)


class ModelRoles(BaseModel):
    """Per-role model overrides (open-notebook pattern): a cheap planner model
    with a premium script model, etc. ``None`` falls back to the caller default.
    """

    outline: str | None = None
    script: str | None = None
    tts: str | None = None
    embedding: str | None = None


class BriefingConfig(BaseModel):
    id: str = "default"
    name: str = "Local Daily Brief"
    description: str = "A private local audio briefing workspace."
    timezone: str = "America/Denver"
    template: BriefingTemplate = "digest"
    max_items: int = Field(default=12, ge=1, le=50)
    news_quota: int = Field(default=0, ge=0, le=20)
    email_quota: int = Field(default=0, ge=0, le=20)
    detail_level: DetailLevel = "brief"
    narration_style: NarrationStyle = "dialogue"
    max_notes: int = Field(default=5, ge=0, le=20)
    stale_after_hours: int = Field(default=72, ge=1, le=24 * 30)
    news_recency_hours: int = Field(default=72, ge=1, le=24 * 30)
    source_diversity_penalty: float = Field(default=0.35, ge=0.0, le=5.0)
    preference_learning_enabled: bool = False
    preference_half_life_days: float = Field(default=30.0, gt=0.0, le=365.0)
    min_ratings: int = Field(default=5, ge=1, le=1000)
    ensure_personal_context: bool = False
    models: ModelRoles = Field(default_factory=ModelRoles)
    # Read the full article behind a news story whose feed sent only a headline. This
    # sends those headlines and links to Firecrawl.
    read_articles: bool = False
    render_backend: RenderBackend = "neuralnoise"
    min_audio_ratio: float = Field(default=0.9, ge=0.0, le=1.0)
    notify_on: NotifyOn = "never"
    notify_webhook_url_env: str | None = None
    notify_telegram_token_env: str | None = None
    notify_telegram_chat_id_env: str | None = None
    # Shown at the end of `nn brief video`, under the source, e.g. your website.
    video_credit: str = ""
    default_render_profile: RenderProfile = "balanced"
    media_transcription_provider: TranscriptionProvider = "auto"
    database_path: Path = Path(".neuralnoise/briefing.sqlite3")
    cache_dir: Path = Path(".neuralnoise/cache")
    output_dir: Path = Path("output/briefings")
    feed_path: Path = Path("output/briefings/feed.xml")
    feed_base_url: str = "http://127.0.0.1:8787"
    interests: InterestProfile = Field(default_factory=InterestProfile)
    sources: list[BriefingSource] = Field(default_factory=list)

    def model_for(self, role: str, default: str | None = None) -> str | None:
        """Return the configured model for a role (outline/script/tts/embedding),
        falling back to ``default`` when unset."""
        return getattr(self.models, role, None) or default


class BriefingItem(BaseModel):
    id: str
    source_id: str
    source_label: str
    title: str
    url: str | None = None
    # The website of the story's publisher, when ``url`` leads somewhere else first.
    publisher_url: str | None = None
    content: str
    published_at: datetime | None = None
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    score: float = 0.0
    score_reasons: list[str] = Field(default_factory=list)
    score_breakdown: dict[str, float] = Field(default_factory=dict)
    category: str | None = None


class BriefingCitation(BaseModel):
    label: str
    kind: Literal["note", "item"]
    reference_id: str
    title: str
    locator: str | None = None
    source_label: str | None = None
    url: str | None = None
    snippet: str | None = None


class OutlineSection(BaseModel):
    slot: str
    guidance: str
    item_ids: list[str] = Field(default_factory=list)


class EpisodePlan(BaseModel):
    name: str
    title: str
    template: BriefingTemplate
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    items: list[BriefingItem]
    notes: list["BriefingNote"] = Field(default_factory=list)
    citations: list[BriefingCitation] = Field(default_factory=list)
    blueprint: list[str] = Field(default_factory=list)
    outline: list[OutlineSection] = Field(default_factory=list)
    content_markdown: str


class BriefingNote(BaseModel):
    id: str
    title: str
    content: str
    tags: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
