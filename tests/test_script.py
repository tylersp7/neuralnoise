"""Tests for the structured dialogue-script schema (Tranche 5).

Schema is the deer-flow {title, lines:[{speaker, paragraph}]} contract; the
parser is hexu's tolerant alternation parser (both MIT), reimplemented to merge
consecutive same-speaker runs and ignore non-marker prose lines.
"""

from __future__ import annotations

from neuralnoise.briefing.script import Script, ScriptLine, parse_dialogue_script


def test_parse_basic_two_host_dialogue():
    text = "[HOST_A]: Welcome to the brief.\n[HOST_B]: Glad to be here."
    script = parse_dialogue_script(text, title="Daily")
    assert script.title == "Daily"
    assert script.lines == [
        ScriptLine(speaker="HOST_A", paragraph="Welcome to the brief."),
        ScriptLine(speaker="HOST_B", paragraph="Glad to be here."),
    ]


def test_parse_accepts_unbracketed_host_markers():
    text = "HOST_A: One.\nHOST_B: Two."
    script = parse_dialogue_script(text)
    assert [line.speaker for line in script.lines] == ["HOST_A", "HOST_B"]


def test_parse_merges_consecutive_same_speaker():
    text = "[HOST_A]: One.\n[HOST_A]: Two."
    script = parse_dialogue_script(text)
    assert len(script.lines) == 1
    assert script.lines[0].paragraph == "One. Two."


def test_parse_appends_continuation_lines_to_current_speaker():
    text = "[HOST_A]: First thought.\nstill the same turn.\n[HOST_B]: Reply."
    script = parse_dialogue_script(text)
    assert script.lines[0] == ScriptLine(
        speaker="HOST_A", paragraph="First thought. still the same turn."
    )
    assert script.lines[1].speaker == "HOST_B"


def test_parse_ignores_non_marker_colon_lines():
    # "Note:" must NOT be treated as a speaker.
    text = "[HOST_A]: Note: this is one line, not a new speaker."
    script = parse_dialogue_script(text)
    assert len(script.lines) == 1
    assert script.lines[0].speaker == "HOST_A"


def test_parse_named_speakers_in_brackets():
    text = "[Alice]: Hello.\n[Bob]: Hi."
    script = parse_dialogue_script(text)
    assert [line.speaker for line in script.lines] == ["Alice", "Bob"]


def test_to_transcript_round_trips_speakers():
    script = Script(
        title="t",
        lines=[
            ScriptLine(speaker="HOST_A", paragraph="One."),
            ScriptLine(speaker="HOST_B", paragraph="Two."),
        ],
    )
    assert script.to_transcript() == "HOST_A: One.\n\nHOST_B: Two."


def test_parse_empty_text_yields_no_lines():
    assert parse_dialogue_script("").lines == []
