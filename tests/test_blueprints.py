"""Tests for mode-specific planning (Tranche 3): per-mode section schemas,
phase-1 outline assignment, coverage gaps, and model-by-role config.
"""

from __future__ import annotations

import json
from pathlib import Path

from neuralnoise.briefing.blueprints import (
    assign_items_to_sections,
    blueprint_steps,
    coverage_gaps,
    item_kind,
    mode_sections,
)
from neuralnoise.briefing.config import load_config
from neuralnoise.briefing.models import (
    BriefingConfig,
    BriefingItem,
    ModelRoles,
)
from neuralnoise.briefing.planner import build_episode_plan, write_episode_artifacts


def _item(item_id: str, **kw) -> BriefingItem:
    base = dict(
        id=item_id,
        source_id="src",
        source_label="Src",
        title=f"Item {item_id}",
        content="body",
    )
    base.update(kw)
    return BriefingItem(**base)


# --- blueprint steps preserve the strings other tests/output depend on ----

def test_blueprint_steps_preserve_known_first_lines():
    assert blueprint_steps("compare")[0] == "State the comparison target or framing question."
    assert blueprint_steps("conversation")[0] == "Open with HOST_A framing the top development or question."
    assert blueprint_steps("digest")[0] == "Open with the top developments."


def test_unknown_template_falls_back_to_digest():
    assert blueprint_steps("nonexistent") == blueprint_steps("digest")


def test_mode_sections_slots():
    slots = [s.slot for s in mode_sections("digest")]
    assert slots == ["top_developments", "why_it_matters", "watchlist"]


# --- outline assignment ---------------------------------------------------

def test_assign_round_robin_covers_every_item_once():
    items = [_item(str(i)) for i in range(4)]
    outline = assign_items_to_sections("digest", items)
    assert len(outline) == 3  # digest has 3 sections
    assigned = [iid for section in outline for iid in section.item_ids]
    assert sorted(assigned) == ["0", "1", "2", "3"]
    # round-robin: first section gets items 0 and 3
    assert outline[0].item_ids == ["0", "3"]


def test_assign_empty_items_yields_empty_sections():
    outline = assign_items_to_sections("deep-dive", [])
    assert [s.slot for s in outline] == ["thesis", "evidence", "tensions", "implications"]
    assert all(s.item_ids == [] for s in outline)


# --- coverage gaps --------------------------------------------------------

def test_coverage_gap_flags_missing_calendar():
    available = [_item("a", category="calendar"), _item("b", category="news")]
    selected = [_item("b", category="news")]
    gaps = coverage_gaps("digest", selected, available)
    assert any("calendar" in g.lower() for g in gaps)


def test_no_coverage_gap_when_calendar_present():
    available = [_item("a", category="calendar")]
    selected = [_item("a", category="calendar")]
    assert coverage_gaps("digest", selected, available) == []


def test_coverage_gaps_only_apply_to_digest_and_conversation():
    available = [_item("a", category="calendar")]
    assert coverage_gaps("deep-dive", [], available) == []


def test_digest_selection_excludes_calendar_then_gap_is_flagged():
    # End-to-end: max_items=1 digest selects the news item, drops the calendar
    # item, and coverage_gaps surfaces the omission.
    config = BriefingConfig(id="d", template="digest", max_items=1)
    news = _item("n", source_id="news", source_label="News", category="news")
    cal = _item("c", source_id="today-calendar", source_label="Calendar", category="calendar")
    plan = build_episode_plan(config, [news, cal])
    assert [item.id for item in plan.items] == ["n"]
    gaps = coverage_gaps(config.template, plan.items, [news, cal])
    assert any("calendar" in g.lower() for g in gaps)


# --- item_kind ------------------------------------------------------------

def test_item_kind_classification():
    assert item_kind(_item("1", category="calendar")) == "calendar"
    assert item_kind(_item("2", source_id="gmail-inbox")) == "email"
    assert item_kind(_item("3", category="news")) == "news"
    assert item_kind(_item("4")) == "other"


# --- planner integration --------------------------------------------------

def test_build_episode_plan_populates_outline():
    config = BriefingConfig(id="daily", template="digest", max_items=10)
    items = [_item(str(i)) for i in range(3)]
    plan = build_episode_plan(config, items)
    assert plan.outline
    assigned = {iid for section in plan.outline for iid in section.item_ids}
    selected_ids = {item.id for item in plan.items}
    assert assigned == selected_ids


def test_conversation_mode_includes_two_host_persona_framing():
    config = BriefingConfig(id="daily", template="conversation", max_items=5)
    plan = build_episode_plan(config, [_item("1"), _item("2")])
    content = plan.content_markdown
    assert "HOST_A is the analyst" in content
    assert "Do not quote sensitive email or calendar content verbatim" in content


def test_digest_mode_omits_host_framing():
    config = BriefingConfig(id="daily", template="digest", max_items=5)
    plan = build_episode_plan(config, [_item("1")])
    assert "HOST_A is the analyst" not in plan.content_markdown


def test_write_episode_artifacts_emits_outline_json(tmp_path: Path):
    config = BriefingConfig(id="daily", template="digest", output_dir=tmp_path / "out")
    plan = build_episode_plan(config, [_item("1"), _item("2")])
    episode_dir = write_episode_artifacts(config, plan)
    outline_path = episode_dir / "episode_outline.json"
    assert outline_path.exists()
    data = json.loads(outline_path.read_text())
    assert data[0]["slot"] == "top_developments"


# --- model-by-role config -------------------------------------------------

def test_model_for_returns_override_or_default():
    config = BriefingConfig(models=ModelRoles(script="gpt-4o"))
    assert config.model_for("script") == "gpt-4o"
    assert config.model_for("outline", "fallback") == "fallback"


def test_model_roles_round_trip_from_toml(tmp_path: Path):
    config_path = tmp_path / "briefing.toml"
    config_path.write_text(
        """
[briefing]
id = "daily"
name = "Daily"
description = "d"
timezone = "America/Denver"

[briefing.models]
outline = "gpt-4o-mini"
script = "gpt-4o"
""",
        encoding="utf-8",
    )
    config = load_config(config_path)
    assert config.model_for("outline") == "gpt-4o-mini"
    assert config.model_for("script") == "gpt-4o"
    assert config.model_for("tts") is None
