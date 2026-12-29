"""Tests for the preference-learning ranker (Tranche 2, TDD-first).

Pattern adapted from condenseit (MIT): a transparent, additive profile built
from explicit + implicit ratings, time-decay weighted, exposing a
per-signal score_breakdown.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from neuralnoise.briefing.models import BriefingItem
from neuralnoise.briefing.planner import build_episode_plan
from neuralnoise.briefing.preferences import (
    Rating,
    apply_preferences,
    build_profile,
)


def _now() -> datetime:
    return datetime(2026, 6, 22, tzinfo=timezone.utc)


def _rating(**kw) -> Rating:
    base = dict(
        item_key="k",
        title="",
        source_id="src",
        category=None,
        rating=5.0,
        signal="explicit",
        created_at=_now(),
    )
    base.update(kw)
    return Rating(**base)


def _item(**kw) -> BriefingItem:
    base = dict(
        id="i1",
        source_id="src",
        source_label="Src",
        title="",
        content="",
    )
    base.update(kw)
    return BriefingItem(**base)


def test_profile_counts_ratings():
    profile = build_profile([_rating(), _rating()], now=_now())
    assert profile.rating_count == 2


def test_high_rating_boosts_same_source():
    profile = build_profile(
        [_rating(source_id="alpha", rating=5.0, title="x")], now=_now()
    )
    delta, breakdown, _ = apply_preferences(_item(source_id="alpha"), profile)
    assert breakdown["preference_source"] > 0
    assert delta > 0


def test_low_rating_penalizes_same_source():
    profile = build_profile(
        [_rating(source_id="alpha", rating=1.0, title="x")], now=_now()
    )
    delta, breakdown, _ = apply_preferences(_item(source_id="alpha"), profile)
    assert breakdown["preference_source"] < 0
    assert delta < 0


def test_recent_ratings_dominate_via_time_decay():
    # Same source rated 1 long ago and 5 recently -> mean should lean high.
    profile = build_profile(
        [
            _rating(source_id="alpha", rating=1.0, created_at=_now() - timedelta(days=120)),
            _rating(source_id="alpha", rating=5.0, created_at=_now()),
        ],
        half_life_days=30.0,
        now=_now(),
    )
    assert profile.source_mean["alpha"] > 3.0


def test_implicit_signals_weigh_less_than_explicit():
    explicit = build_profile([_rating(source_id="a", rating=5.0)], now=_now())
    implicit = build_profile(
        [_rating(source_id="a", signal="read", rating=0.0)], now=_now()
    )
    e_delta, _, _ = apply_preferences(_item(source_id="a"), explicit)
    i_delta, _, _ = apply_preferences(_item(source_id="a"), implicit)
    # read == virtual 3.8 (mild positive) and is down-weighted, so its source
    # delta must be smaller than an explicit 5-star.
    assert 0 < i_delta < e_delta


def test_term_affinity_boosts_matching_title_terms():
    profile = build_profile(
        [_rating(rating=5.0, title="OpenAI agents launch new model")], now=_now()
    )
    delta, breakdown, _ = apply_preferences(
        _item(title="OpenAI agents ship update"), profile
    )
    assert breakdown.get("preference_terms", 0) > 0
    assert delta > 0


def test_disliked_keyword_surfaced_in_reasons_and_penalized():
    profile = build_profile(
        [_rating(rating=1.0, title="celebrity gossip drama")], now=_now()
    )
    delta, breakdown, reasons = apply_preferences(
        _item(title="celebrity gossip roundup"), profile
    )
    assert delta < 0
    assert any("disliked" in r.lower() for r in reasons)


def test_category_mean_signal():
    profile = build_profile(
        [_rating(rating=5.0, category="news", title="a")], now=_now()
    )
    _, breakdown, _ = apply_preferences(
        _item(category="news"), profile
    )
    assert breakdown["preference_category"] > 0


def test_empty_profile_is_noop():
    profile = build_profile([], now=_now())
    delta, breakdown, reasons = apply_preferences(_item(source_id="x"), profile)
    assert delta == 0.0
    assert breakdown == {}
    assert reasons == []


def test_profile_ready_gate():
    assert build_profile([_rating()], now=_now()).is_ready(min_ratings=5) is False
    five = [_rating(item_key=str(i)) for i in range(5)]
    assert build_profile(five, now=_now()).is_ready(min_ratings=5) is True


# --- storage + integration + CLI -----------------------------------------

from pathlib import Path  # noqa: E402

from typer.testing import CliRunner  # noqa: E402

from neuralnoise.briefing.cli import app as brief_app  # noqa: E402
from neuralnoise.briefing.config import load_config  # noqa: E402
from neuralnoise.briefing.ingest import score_items  # noqa: E402
from neuralnoise.briefing.models import BriefingConfig, BriefingSource  # noqa: E402
from neuralnoise.briefing.storage import BriefingStore  # noqa: E402

runner = CliRunner()


def test_store_rating_roundtrip(tmp_path: Path):
    store = BriefingStore(tmp_path / "b.sqlite3")
    store.init()
    store.add_rating(
        "daily",
        Rating(
            item_key="abc",
            title="OpenAI agents",
            source_id="src",
            category="news",
            rating=5.0,
            signal="explicit",
            created_at=_now(),
        ),
    )
    out = store.list_ratings("daily")
    assert len(out) == 1
    assert out[0].item_key == "abc"
    assert out[0].rating == 5.0
    assert out[0].category == "news"


def test_score_items_with_profile_boosts_rated_source():
    config = BriefingConfig(
        id="daily",
        sources=[BriefingSource(id="alpha", type="manual", label="A", weight=1.0)],
    )
    items = [
        BriefingItem(
            id="i1",
            source_id="alpha",
            source_label="A",
            title="OpenAI agents news",
            content="OpenAI shipped agents.",
        )
    ]
    base = score_items(items, config)[0].score
    profile = build_profile(
        [
            Rating(
                item_key="x",
                title="OpenAI agents",
                source_id="alpha",
                category=None,
                rating=5.0,
                signal="explicit",
                created_at=_now(),
            )
        ],
        now=_now(),
    )
    boosted = score_items(items, config, profile)[0]
    assert boosted.score > base
    assert "preference_source" in boosted.score_breakdown


def test_cli_rate_records_rating(tmp_path: Path):
    config_path = tmp_path / "briefing.toml"
    config_path.write_text(
        f"""
[briefing]
id = "daily"
name = "Daily"
description = "d"
timezone = "America/Denver"
preference_learning_enabled = true
min_ratings = 1
database_path = "{tmp_path / "b.sqlite3"}"
output_dir = "{tmp_path / "out"}"
""",
        encoding="utf-8",
    )
    config = load_config(config_path)
    store = BriefingStore(config.database_path)
    store.init()
    store.upsert_items(
        "daily",
        [
            BriefingItem(
                id="item123",
                source_id="alpha",
                source_label="A",
                title="OpenAI agents news",
                content="body",
            )
        ],
    )

    result = runner.invoke(
        brief_app, ["rate", "item123", "5", "--config", str(config_path)]
    )
    assert result.exit_code == 0, result.output
    assert "Recorded" in result.output
    assert len(store.list_ratings("daily")) == 1


def test_summary_cache_roundtrip_and_key(tmp_path: Path):
    from neuralnoise.briefing.storage import summary_cache_key

    store = BriefingStore(tmp_path / "c.sqlite3")
    store.init()
    key = summary_cache_key("https://example.com/x", "digest", "gpt-4o-mini")
    assert store.get_cached_summary("daily", key) is None
    store.set_cached_summary("daily", key, "cached summary text")
    assert store.get_cached_summary("daily", key) == "cached summary text"
    # Same inputs -> same key; a different model -> different key.
    assert key == summary_cache_key("https://example.com/x", "digest", "gpt-4o-mini")
    assert key != summary_cache_key("https://example.com/x", "digest", "gpt-4o")


def test_cli_rate_unknown_item_errors(tmp_path: Path):
    config_path = tmp_path / "briefing.toml"
    config_path.write_text(
        f"""
[briefing]
id = "daily"
name = "Daily"
description = "d"
timezone = "America/Denver"
database_path = "{tmp_path / "b.sqlite3"}"
output_dir = "{tmp_path / "out"}"
""",
        encoding="utf-8",
    )
    result = runner.invoke(
        brief_app, ["rate", "missing", "5", "--config", str(config_path)]
    )
    assert result.exit_code == 1
    assert "No item found" in result.output


def _rating_workspace(tmp_path: Path) -> tuple[Path, BriefingStore]:
    config_path = tmp_path / "briefing.toml"
    config_path.write_text(
        f"""
[briefing]
id = "daily"
name = "Daily"
description = "d"
timezone = "America/Denver"
preference_learning_enabled = true
database_path = "{tmp_path / "b.sqlite3"}"
output_dir = "{tmp_path / "out"}"

[[sources]]
id = "alpha"
type = "rss"
label = "Alpha"
url = "https://example.com/feed"
category = "ai"
""",
        encoding="utf-8",
    )
    items = [
        BriefingItem(
            id=f"item{n}", source_id="alpha", source_label="Alpha",
            title=f"Story {n}", content="body",
        )
        for n in (1, 2, 3)
    ]
    config = load_config(config_path)
    store = BriefingStore(config.database_path)
    store.init()
    store.upsert_items("daily", items)
    store.save_episode(config.id, build_episode_plan(config, items))
    return config_path, store


def test_rate_without_an_id_walks_through_the_latest_episode(tmp_path: Path):
    config_path, store = _rating_workspace(tmp_path)

    # 5 for the first, a typo then 2 for the second, Enter to skip the third
    result = runner.invoke(
        brief_app, ["rate", "--config", str(config_path)], input="5\n9\n2\n\n"
    )

    assert result.exit_code == 0, result.output
    ratings = {r.title: r.rating for r in store.list_ratings("daily")}
    assert sorted(ratings.values()) == [2.0, 5.0]
    assert "2 stories rated" in result.output
    assert {r.category for r in store.list_ratings("daily")} == {"ai"}

    # Only the skipped story is asked about the next time; q stops
    again = runner.invoke(brief_app, ["rate", "--config", str(config_path)], input="q\n")
    assert again.exit_code == 0, again.output
    assert again.output.count("Story") == 1
    assert len(store.list_ratings("daily")) == 2


def test_rate_with_an_id_and_no_rating_explains_itself(tmp_path: Path):
    config_path, _ = _rating_workspace(tmp_path)
    result = runner.invoke(brief_app, ["rate", "item1", "--config", str(config_path)])
    assert result.exit_code == 2
