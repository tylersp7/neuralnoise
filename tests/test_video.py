"""`nn brief video`: the scene script, its checks, the timing and the command."""

from __future__ import annotations

import itertools
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from neuralnoise.briefing import cli, video_render
from neuralnoise.briefing.citations import build_episode_citations
from neuralnoise.briefing.models import BriefingItem, BriefingNote, EpisodePlan
from neuralnoise.briefing.video_render import (
    Spoken,
    build_timeline,
    captions_srt,
    place_words,
)
from neuralnoise.briefing.video_script import (
    Message,
    VideoScript,
    find_problems,
    stories_in,
    write_video_script,
)

SOURCE = (
    "Hillside Paint Supply wrote: \u201cOur bank details have changed. Please pay today.\u201d "
    "The invoice is for $3,600,000 and 40% is due on July 1, 2027. Two crews are waiting."
)


def _item(content: str = SOURCE, **changes: Any) -> BriefingItem:
    values = {
        "id": "news-1",
        "source_id": "local-news",
        "source_label": "Local News",
        "title": "A supplier's new bank details",
        "url": "https://example.com/story",
        "content": content,
        "category": "news",
    }
    return BriefingItem(**{**values, **changes})


def _script(**changes: Any) -> dict[str, Any]:
    script: dict[str, Any] = {
        "title": "Before you pay",
        "scenes": [
            {
                "kind": "headline",
                "title": "A new account",
                "say": "A supplier has a new account.",
            },
            {
                "kind": "message",
                "sender": "Hillside Paint Supply",
                "lines": ["Our bank details have changed.", "Please pay today."],
                "say": "Here is what they wrote.",
                "points": [
                    {"say": "It rushes you.", "line": 2, "label": "It rushes you"}
                ],
            },
            {
                "kind": "steps",
                "heading": "What happens next",
                "steps": [
                    {"say": "First, the invoice.", "title": "The invoice"},
                    {"say": "Then, the payment.", "title": "The payment"},
                ],
            },
            {
                "kind": "compare",
                "heading": "Two dates",
                "left": {"say": "Some is due now.", "title": "Now", "detail": "40%"},
                "right": {"say": "The rest is due later.", "title": "Later"},
            },
            {
                "kind": "number",
                "value": "$3.6 million",
                "label": "on the invoice",
                "say": "It is $3.6 million.",
            },
        ],
        "closing": {"say": "Check before you pay.", "takeaway": "Check first."},
    }
    return {**script, **changes}


def _parsed(**changes: Any) -> VideoScript:
    return VideoScript.model_validate(_script(**changes))


def _with_closing(say: str) -> VideoScript:
    return _parsed(closing={"say": say, "takeaway": "Check first."})


# --- the checks -------------------------------------------------------------


def test_a_script_that_matches_its_source_has_no_problems() -> None:
    assert find_problems(_parsed(), _item()) == []


@pytest.mark.parametrize(
    "say",
    [
        "It costs $3,600,000.",
        "It costs 3.6 million dollars.",
        "It costs $3.6M.",
        "It is 40 percent.",
        "It is due July 1, 2027.",
        "Here are two things to know.",
    ],
)
def test_the_same_number_written_another_way_passes(say: str) -> None:
    assert find_problems(_with_closing(say), _item()) == []


@pytest.mark.parametrize(
    ("say", "number"),
    [
        ("It costs $3,500,000.", "3,500,000"),
        ("It costs $3.6 billion.", "3.6 billion"),
        ("It is 40.", "40"),
        ("About 2027% more.", "2027%"),
        ("That is forty people.", "forty"),
        ("Millions of people are affected.", "millions"),
    ],
)
def test_a_number_the_source_does_not_have_is_a_problem(say: str, number: str) -> None:
    problems = find_problems(_with_closing(say), _item())
    assert len(problems) == 1
    assert number in problems[0].lower()


def test_numbers_on_screen_are_checked_too() -> None:
    script = _script()
    script["scenes"][4]["value"] = "$9 million"
    problems = find_problems(VideoScript.model_validate(script), _item())
    assert any("$9 million" in p or "9 million" in p for p in problems)


def test_a_quoted_line_must_be_word_for_word() -> None:
    script = _script()
    script["scenes"][1]["lines"][1] = "Please pay right now."
    problems = find_problems(VideoScript.model_validate(script), _item())
    assert len(problems) == 1
    assert "Please pay right now." in problems[0]


def test_a_quote_cannot_start_or_end_inside_a_word() -> None:
    script = _script()
    script["scenes"][1]["lines"][1] = "lease pay today."
    assert find_problems(VideoScript.model_validate(script), _item())


def test_a_message_must_name_someone_the_source_names() -> None:
    script = _script()
    script["scenes"][1]["sender"] = "Riverside Bank"
    problems = find_problems(VideoScript.model_validate(script), _item())
    assert len(problems) == 1
    assert "Riverside Bank" in problems[0]


def test_a_point_must_be_about_a_line_that_exists() -> None:
    script = _script()
    script["scenes"][1]["points"][0]["line"] = 3
    problems = find_problems(VideoScript.model_validate(script), _item())
    assert len(problems) == 1


def test_labels_and_links_are_not_read_aloud() -> None:
    assert find_problems(_with_closing("Check first [S1]."), _item())
    assert find_problems(_with_closing("Go to https://example.com now."), _item())


def test_quotation_marks_need_the_exact_words() -> None:
    assert find_problems(_with_closing('They wrote "please pay today."'), _item()) == []
    assert find_problems(_with_closing('They wrote "pay us now."'), _item())


def test_a_script_that_would_run_too_long_is_a_problem() -> None:
    script = _script()
    for step in script["scenes"][2]["steps"]:
        step["say"] = "a b " * 50
    problems = find_problems(VideoScript.model_validate(script), _item())
    assert len(problems) == 1
    assert "spoken words" in problems[0]


# --- writing the script -----------------------------------------------------


def _replies(*texts: str) -> tuple[Callable[[str], str], list[str]]:
    prompts: list[str] = []
    waiting = list(texts)

    def ask(prompt: str) -> str:
        prompts.append(prompt)
        return waiting.pop(0)

    return ask, prompts


def test_the_writer_reads_json_inside_a_code_block() -> None:
    ask, prompts = _replies("Here it is:\n```json\n" + json.dumps(_script()) + "\n```")
    script, problems = write_video_script(_item(), ask)
    assert problems == []
    assert script is not None and script.title == "Before you pay"
    assert SOURCE in prompts[0]


def test_the_writer_gets_one_more_try_with_the_problems() -> None:
    wrong = _script(closing={"say": "It costs $99.", "takeaway": "Check first."})
    ask, prompts = _replies(json.dumps(wrong), json.dumps(_script()))
    script, problems = write_video_script(_item(), ask)
    assert problems == []
    assert script == _parsed()
    assert len(prompts) == 2
    assert "99" in prompts[1]


def test_the_writer_stops_after_two_tries() -> None:
    ask, prompts = _replies("not json", "still not json", json.dumps(_script()))
    script, problems = write_video_script(_item(), ask)
    assert script is None
    assert problems
    assert len(prompts) == 2


# --- timing -----------------------------------------------------------------


def test_words_keep_their_spelling_when_the_voice_splits_them() -> None:
    heard = [(0.1, 0.3, "It"), (0.4, 0.6, "costs"), (0.7, 0.9, "$3"), (0.9, 1.4, "600")]
    assert place_words("It costs $3,600.", heard) == [
        (0.1, 0.3, "It"),
        (0.4, 0.6, "costs"),
        (0.7, 1.4, "$3,600."),
    ]


def test_words_are_spread_out_when_the_voice_says_something_else() -> None:
    placed = place_words(
        "Pay $5 now", [(0.0, 0.5, "pay"), (0.5, 2.0, "five dollars now")]
    )
    assert [w for _, _, w in placed] == ["Pay", "$5", "now"]
    starts = [a for a, _, _ in placed]
    assert starts == sorted(starts)
    assert placed[0][0] == 0.0
    assert placed[-1][1] == 2.0


def _spoken(text: str) -> Spoken:
    words = text.split()
    return Spoken(
        text=text,
        audio=b"mp3",
        words=[(i * 0.4, i * 0.4 + 0.3, w) for i, w in enumerate(words)],
    )


def test_each_part_appears_when_its_line_starts() -> None:
    script = _parsed()
    timeline = build_timeline(
        script, [_spoken(t) for t in script.spoken_lines()], source="Local News"
    )
    scenes = timeline["scenes"]
    assert [s["kind"] for s in scenes] == [
        "headline",
        "message",
        "steps",
        "compare",
        "number",
        "closing",
    ]
    line_starts = [line["at"] for line in timeline["lines"]]
    assert len(line_starts) == len(script.spoken_lines())
    # There is a longer pause between scenes than between the lines of one scene.
    pauses = [
        round(b["at"] - a["at"] - a["length"], 2)
        for a, b in zip(timeline["lines"], timeline["lines"][1:], strict=False)
    ]
    assert pauses == [0.65, 0.35, 0.65, 0.35, 0.65, 0.35, 0.65, 0.65]
    steps = scenes[2]
    assert [s["at"] for s in steps["steps"]] == line_starts[3:5]
    assert scenes[1]["points"][0]["at"] == line_starts[2]
    assert scenes[5]["source"] == "Local News"
    # No scene starts before the one before it has ended, and the last word is heard.
    assert all(a["end"] <= b["start"] for a, b in itertools.pairwise(scenes))
    assert timeline["length"] > timeline["captions"][-1]["end"]


def test_a_quote_does_not_end_on_a_comma() -> None:
    script = _parsed()
    message = script.scenes[1]
    assert isinstance(message, Message)
    message.lines[0] = "We had complaints,"
    spoken = [_spoken(line) for line in script.spoken_lines()]
    timeline = build_timeline(script, spoken, source="x")
    assert timeline["scenes"][1]["lines"] == ["We had complaints", "Please pay today."]


def test_captions_do_not_overlap_and_carry_every_word() -> None:
    script = _parsed()
    timeline = build_timeline(
        script, [_spoken(t) for t in script.spoken_lines()], source="x"
    )
    captions = timeline["captions"]
    assert all(a["end"] <= b["start"] for a, b in itertools.pairwise(captions))
    said = " ".join(w for c in captions for _, w in c["words"])
    assert said == " ".join(script.spoken_lines())
    srt = captions_srt(captions)
    assert srt.startswith("1\n00:00:00,")
    assert "A supplier has a new account." in srt


# --- the command ------------------------------------------------------------


def _workspace(root: Path, items: list[BriefingItem]) -> Path:
    config = root / "briefing.toml"
    config.write_text(
        '[briefing]\nid = "t"\nname = "T"\nrender_backend = "edge"\n'
        f'output_dir = "{root / "out"}"\ndatabase_path = "{root / "b.sqlite3"}"\n'
    )
    notes = [BriefingNote(id="n", title="Plumber", content="Call before noon.")]
    episode = EpisodePlan(
        name="ep", title="Ep", template="digest", items=items, notes=notes,
        citations=build_episode_citations(notes, items), content_markdown="",
    )  # fmt: skip
    (root / "out/ep").mkdir(parents=True)
    (root / "out/ep/manifest.json").write_text(episode.model_dump_json())
    return config


def _run(config: Path, *args: str) -> Any:
    return CliRunner().invoke(cli.app, ["video", *args, "--config", str(config)])


def test_stories_are_matched_to_their_labels(tmp_path: Path) -> None:
    _workspace(tmp_path, [_item()])
    stories = stories_in(tmp_path / "out/ep")
    assert {label: s.title for label, s in stories.items()} == {
        "N1": "Plumber",
        "S1": "A supplier's new bank details",
    }


def test_without_a_story_it_lists_them_and_spends_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        cli, "complete_text", lambda *_: pytest.fail("called the model")
    )
    result = _run(_workspace(tmp_path, [_item()]))
    assert result.exit_code == 0
    assert "S1" in result.output and "A supplier's new bank details" in result.output


def test_script_only_writes_a_script_you_can_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def answer(model: str, prompt: str) -> str:
        calls.append(model)
        return json.dumps(_script())

    monkeypatch.setattr(cli, "complete_text", answer)
    monkeypatch.setattr(
        cli, "make_video", lambda *_a, **_k: pytest.fail("made a video")
    )
    config = _workspace(tmp_path, [_item()])
    result = _run(config, "s1", "--script-only")
    assert result.exit_code == 0, result.output
    saved = tmp_path / "out/ep/videos/S1/video.json"
    assert json.loads(saved.read_text())["title"] == "Before you pay"

    # The second run keeps the edited script instead of paying for another.
    edited = _script(title="My own title")
    saved.write_text(json.dumps(edited))
    made: list[VideoScript] = []

    def make(script: VideoScript, *_a: Any, **_k: Any) -> Path:
        made.append(script)
        return saved.with_suffix(".mp4")

    monkeypatch.setattr(cli, "make_video", make)
    result = _run(config, "S1")
    assert result.exit_code == 0, result.output
    assert len(calls) == 1
    assert made[0].title == "My own title"


def test_an_edit_that_adds_a_number_stops_before_drawing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        cli, "make_video", lambda *_a, **_k: pytest.fail("made a video")
    )
    config = _workspace(tmp_path, [_item()])
    saved = tmp_path / "out/ep/videos/S1/video.json"
    saved.parent.mkdir(parents=True)
    saved.write_text(
        json.dumps(_script(closing={"say": "Pay $77.", "takeaway": "Pay."}))
    )
    result = _run(config, "S1")
    assert result.exit_code == 1
    assert "77" in result.output


def test_a_saved_note_comes_with_a_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = _script()
    script["scenes"] = [
        script["scenes"][0],
        {**script["scenes"][0], "title": "Call the plumber"},
    ]
    monkeypatch.setattr(cli, "complete_text", lambda *_: json.dumps(script))
    result = _run(_workspace(tmp_path, [_item()]), "N1", "--script-only")
    assert result.exit_code == 0, result.output
    assert "may be private" in result.output


@pytest.mark.parametrize("kind", ["email", "calendar", "tasks"])
def test_a_private_message_is_refused_before_anything_is_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    monkeypatch.setattr(
        cli, "complete_text", lambda *_: pytest.fail("called the model")
    )
    result = _run(_workspace(tmp_path, [_item(category=kind, source_id="mine")]), "S1")
    assert result.exit_code == 1
    assert "can share" in result.output


@pytest.mark.parametrize(
    "source_type", ["imap", "gmail", "google_calendar", "google_tasks"]
)
def test_the_type_of_the_source_decides_what_is_private(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source_type: str
) -> None:
    monkeypatch.setattr(
        cli, "complete_text", lambda *_: pytest.fail("called the model")
    )
    config = _workspace(tmp_path, [_item(category=None, source_id="inbox")])
    with config.open("a") as file:
        file.write(
            f'[[sources]]\nid = "inbox"\ntype = "{source_type}"\nlabel = "Inbox"\n'
        )
        file.write(
            'host = "imap.example.com"\nusername_env = "A"\npassword_env = "B"\n'
        )
    result = _run(config, "S1")
    assert result.exit_code == 1
    assert "can share" in result.output


def test_a_feed_without_a_category_is_public(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "complete_text", lambda *_: json.dumps(_script()))
    links: list[str] = []

    def make(*_a: Any, link: str, **_k: Any) -> Path:
        links.append(link)
        return tmp_path / "video.mp4"

    monkeypatch.setattr(cli, "make_video", make)
    config = _workspace(tmp_path, [_item(category=None, source_id="feed")])
    with config.open("a") as file:
        file.write(
            '[[sources]]\nid = "feed"\ntype = "rss"\nlabel = "F"\nurl = "https://e.com"\n'
        )
    result = _run(config, "S1")
    assert result.exit_code == 0, result.output
    assert "may be private" not in result.output
    assert links == ["example.com/story"]


@pytest.mark.parametrize(
    ("url", "shown"),
    [
        ("https://news.ycombinator.com/item?id=42", "news.ycombinator.com/item?id=42"),
        ("https://www.example.com/a?utm_source=rss&id=7", "example.com/a?id=7"),
        ("https://example.com/" + "long/" * 30, "example.com"),
        (None, ""),
    ],
)
def test_the_link_on_the_last_card_can_be_typed(url: str | None, shown: str) -> None:
    assert cli._short_link(url) == shown


def test_an_unknown_story_is_refused(tmp_path: Path) -> None:
    result = _run(_workspace(tmp_path, [_item()]), "S9")
    assert result.exit_code == 1
    assert "S9" in result.output


def test_a_recorded_line_is_kept_until_its_text_changes(tmp_path: Path) -> None:
    asked: list[str] = []

    def voice(text: str) -> Spoken:
        asked.append(text)
        return _spoken(text)

    said: list[str] = []
    video_render.record(
        ["One line.", "Two lines."], tmp_path, voice, progress=said.append
    )
    assert said == ["Recorded line 1 of 2", "Recorded line 2 of 2"]
    video_render.record(["One line.", "Two new lines."], tmp_path, voice)
    assert asked == ["One line.", "Two lines.", "Two new lines."]


def test_the_voice_is_asked_again_after_a_dropout(tmp_path: Path) -> None:
    tries: list[str] = []

    def voice(text: str) -> Spoken:
        tries.append(text)
        if len(tries) < 3:
            raise ConnectionError("dropped")
        return _spoken(text)

    assert (
        video_render.record(["Hello there."], tmp_path, voice, wait=0)[0].text
        == "Hello there."
    )

    def dead(text: str) -> Spoken:
        raise ConnectionError("dropped")

    with pytest.raises(RuntimeError, match="voice service"):
        video_render.record(["Another line."], tmp_path, dead, wait=0)
