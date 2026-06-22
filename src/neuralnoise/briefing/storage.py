from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from neuralnoise.briefing.models import (
    BriefingItem,
    BriefingNote,
    BriefingSource,
    EpisodePlan,
)

if TYPE_CHECKING:
    from neuralnoise.briefing.preferences import Rating


SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    id TEXT PRIMARY KEY,
    briefing_id TEXT NOT NULL DEFAULT 'default',
    type TEXT NOT NULL,
    label TEXT NOT NULL,
    uri TEXT,
    weight REAL NOT NULL,
    enabled INTEGER NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY,
    briefing_id TEXT NOT NULL DEFAULT 'default',
    source_id TEXT NOT NULL,
    source_label TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT,
    content TEXT NOT NULL,
    published_at TEXT,
    fetched_at TEXT NOT NULL,
    score REAL NOT NULL,
    score_reasons TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS episodes (
    name TEXT PRIMARY KEY,
    briefing_id TEXT NOT NULL DEFAULT 'default',
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    content_markdown TEXT NOT NULL,
    item_ids TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notes (
    id TEXT PRIMARY KEY,
    briefing_id TEXT NOT NULL DEFAULT 'default',
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    tags TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ratings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    briefing_id TEXT NOT NULL DEFAULT 'default',
    item_key TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    source_id TEXT NOT NULL DEFAULT '',
    category TEXT,
    rating REAL NOT NULL,
    signal TEXT NOT NULL DEFAULT 'explicit',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS summary_cache (
    cache_key TEXT PRIMARY KEY,
    briefing_id TEXT NOT NULL DEFAULT 'default',
    summary TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

MIGRATIONS = {
    "sources": {
        "briefing_id": "ALTER TABLE sources ADD COLUMN briefing_id TEXT NOT NULL DEFAULT 'default'",
    },
    "items": {
        "briefing_id": "ALTER TABLE items ADD COLUMN briefing_id TEXT NOT NULL DEFAULT 'default'",
    },
    "episodes": {
        "briefing_id": "ALTER TABLE episodes ADD COLUMN briefing_id TEXT NOT NULL DEFAULT 'default'",
    },
}


class BriefingStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def init(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            self._apply_migrations(conn)

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def upsert_sources(self, briefing_id: str, sources: list[BriefingSource]) -> None:
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO sources (id, briefing_id, type, label, uri, weight, enabled)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    briefing_id = excluded.briefing_id,
                    type = excluded.type,
                    label = excluded.label,
                    uri = excluded.uri,
                    weight = excluded.weight,
                    enabled = excluded.enabled,
                    updated_at = CURRENT_TIMESTAMP
                """,
                [
                    (
                        _scoped_id(briefing_id, source.id),
                        briefing_id,
                        source.type,
                        source.label,
                        source.url or str(source.path or "") or source.host,
                        source.weight,
                        int(source.enabled),
                    )
                    for source in sources
                ],
            )

    def upsert_items(self, briefing_id: str, items: list[BriefingItem]) -> None:
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO items (
                    id, briefing_id, source_id, source_label, title, url, content,
                    published_at, fetched_at, score, score_reasons
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    briefing_id = excluded.briefing_id,
                    source_label = excluded.source_label,
                    title = excluded.title,
                    url = excluded.url,
                    content = excluded.content,
                    published_at = excluded.published_at,
                    fetched_at = excluded.fetched_at,
                    score = excluded.score,
                    score_reasons = excluded.score_reasons,
                    updated_at = CURRENT_TIMESTAMP
                """,
                [_item_row(briefing_id, item) for item in items],
            )

    def save_episode(self, briefing_id: str, episode: EpisodePlan) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO episodes (
                    name, briefing_id, title, created_at, content_markdown, item_ids
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    briefing_id = excluded.briefing_id,
                    title = excluded.title,
                    created_at = excluded.created_at,
                    content_markdown = excluded.content_markdown,
                    item_ids = excluded.item_ids
                """,
                (
                    episode.name,
                    briefing_id,
                    episode.title,
                    episode.created_at.isoformat(),
                    episode.content_markdown,
                    json.dumps([_scoped_id(briefing_id, item.id) for item in episode.items]),
                ),
            )

    def list_episodes(self, briefing_id: str, limit: int = 50) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return list(
                conn.execute(
                    """
                    SELECT name, title, created_at, content_markdown, item_ids
                    FROM episodes
                    WHERE briefing_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (briefing_id, limit),
                )
            )

    def list_items(self, briefing_id: str, limit: int = 250) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return list(
                conn.execute(
                    """
                    SELECT id, source_id, source_label, title, url, content,
                           published_at, fetched_at, score, score_reasons
                    FROM items
                    WHERE briefing_id = ?
                    ORDER BY fetched_at DESC, score DESC
                    LIMIT ?
                    """,
                    (briefing_id, limit),
                )
            )

    def list_source_rows(self, briefing_id: str) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return list(
                conn.execute(
                    """
                    SELECT
                        sources.id,
                        sources.label,
                        sources.type,
                        sources.enabled,
                        COUNT(items.id) AS item_count,
                        MAX(items.fetched_at) AS last_fetched_at
                    FROM sources
                    LEFT JOIN items
                        ON items.briefing_id = sources.briefing_id
                       AND items.source_id = sources.id
                    WHERE sources.briefing_id = ?
                    GROUP BY sources.id, sources.label, sources.type, sources.enabled
                    ORDER BY sources.enabled DESC, sources.label ASC
                    """,
                    (briefing_id,),
                )
            )

    def add_note(self, briefing_id: str, note: BriefingNote) -> str:
        scoped_id = _scoped_id(briefing_id, note.id)
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO notes (id, briefing_id, title, content, tags, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title = excluded.title,
                    content = excluded.content,
                    tags = excluded.tags,
                    created_at = excluded.created_at
                """,
                (
                    scoped_id,
                    briefing_id,
                    note.title,
                    note.content,
                    json.dumps(note.tags),
                    note.created_at.isoformat(),
                ),
            )
        return scoped_id

    def list_notes(self, briefing_id: str, limit: int = 20) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return list(
                conn.execute(
                    """
                    SELECT id, title, content, tags, created_at
                    FROM notes
                    WHERE briefing_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (briefing_id, limit),
                )
            )

    def get_note(self, briefing_id: str, note_id: str) -> sqlite3.Row | None:
        scoped_id = _scoped_id(briefing_id, note_id)
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT id, title, content, tags, created_at
                FROM notes
                WHERE briefing_id = ? AND id = ?
                """,
                (briefing_id, scoped_id),
            ).fetchone()

    def get_item(self, briefing_id: str, item_id: str) -> BriefingItem | None:
        scoped_id = _scoped_id(briefing_id, item_id)
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT id, source_id, source_label, title, url, content,
                       published_at, fetched_at, score, score_reasons
                FROM items
                WHERE briefing_id = ? AND id = ?
                """,
                (briefing_id, scoped_id),
            ).fetchone()
        return item_from_row(briefing_id, row) if row else None

    def add_rating(self, briefing_id: str, rating: Rating) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO ratings (
                    briefing_id, item_key, title, source_id, category,
                    rating, signal, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    briefing_id,
                    rating.item_key,
                    rating.title,
                    rating.source_id,
                    rating.category,
                    float(rating.rating),
                    rating.signal,
                    rating.created_at.isoformat(),
                ),
            )

    def list_ratings(self, briefing_id: str) -> list[Rating]:
        from neuralnoise.briefing.preferences import Rating

        with self.connect() as conn:
            rows = list(
                conn.execute(
                    """
                    SELECT item_key, title, source_id, category, rating, signal, created_at
                    FROM ratings
                    WHERE briefing_id = ?
                    ORDER BY created_at ASC
                    """,
                    (briefing_id,),
                )
            )
        return [
            Rating(
                item_key=str(row["item_key"]),
                title=str(row["title"]),
                source_id=str(row["source_id"]),
                category=str(row["category"]) if row["category"] is not None else None,
                rating=float(row["rating"]),
                signal=str(row["signal"]),
                created_at=datetime.fromisoformat(str(row["created_at"])),
            )
            for row in rows
        ]

    def get_cached_summary(self, briefing_id: str, cache_key: str) -> str | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT summary FROM summary_cache WHERE briefing_id = ? AND cache_key = ?",
                (briefing_id, cache_key),
            ).fetchone()
        return str(row["summary"]) if row else None

    def set_cached_summary(self, briefing_id: str, cache_key: str, summary: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO summary_cache (cache_key, briefing_id, summary)
                VALUES (?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    summary = excluded.summary,
                    briefing_id = excluded.briefing_id,
                    created_at = CURRENT_TIMESTAMP
                """,
                (cache_key, briefing_id, summary),
            )

    def _apply_migrations(self, conn: sqlite3.Connection) -> None:
        for table, migrations in MIGRATIONS.items():
            columns = {
                row["name"]
                for row in conn.execute(f"PRAGMA table_info({table})")
            }
            for column, statement in migrations.items():
                if column not in columns:
                    conn.execute(statement)


def _item_row(briefing_id: str, item: BriefingItem) -> tuple:
    return (
        _scoped_id(briefing_id, item.id),
        briefing_id,
        _scoped_id(briefing_id, item.source_id),
        item.source_label,
        item.title,
        item.url,
        item.content,
        item.published_at.isoformat() if item.published_at else None,
        item.fetched_at.isoformat(),
        item.score,
        json.dumps(item.score_reasons),
    )


def _scoped_id(briefing_id: str, local_id: str) -> str:
    return f"{briefing_id}:{local_id}"


def summary_cache_key(url: str, mode: str, model: str) -> str:
    """Cache key for a generated summary, scoped to the params that change it
    (url + mode + model) — BibiGPT/news-summarizer pattern."""
    import hashlib

    digest = hashlib.sha256(f"{url}\n{mode}\n{model}".encode("utf-8")).hexdigest()
    return digest[:32]


def display_note_id(briefing_id: str, scoped_id: str) -> str:
    prefix = f"{briefing_id}:"
    if scoped_id.startswith(prefix):
        return scoped_id[len(prefix) :]
    return scoped_id


def note_from_row(briefing_id: str, row: sqlite3.Row) -> BriefingNote:
    return BriefingNote(
        id=display_note_id(briefing_id, str(row["id"])),
        title=str(row["title"]),
        content=str(row["content"]),
        tags=json.loads(str(row["tags"])),
        created_at=datetime.fromisoformat(str(row["created_at"])),
    )


def item_from_row(briefing_id: str, row: sqlite3.Row) -> BriefingItem:
    return BriefingItem(
        id=display_note_id(briefing_id, str(row["id"])),
        source_id=display_note_id(briefing_id, str(row["source_id"])),
        source_label=str(row["source_label"]),
        title=str(row["title"]),
        url=str(row["url"]) if row["url"] is not None else None,
        content=str(row["content"]),
        published_at=(
            datetime.fromisoformat(str(row["published_at"]))
            if row["published_at"] is not None
            else None
        ),
        fetched_at=datetime.fromisoformat(str(row["fetched_at"])),
        score=float(row["score"]),
        score_reasons=json.loads(str(row["score_reasons"])),
    )
