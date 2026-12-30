"""`nn brief run` and `nn brief audio` when a source or the voice service lets them down."""

import sqlite3
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from neuralnoise.briefing.cli import app
from neuralnoise.briefing.models import BriefingConfig, BriefingItem
from neuralnoise.briefing.notify import BriefRunSummary

DIALOGUE = "[HOST_A]: The council met. [S1]\n[HOST_B]: What did it decide?"
NOTE_SOURCE = (
    '[[sources]]\nid = "note"\ntype = "manual"\nlabel = "Notes"\npath = "note.md"\n'
)
BROKEN_SOURCE = '[[sources]]\nid = "gone"\ntype = "rss"\nlabel = "No address"\n'


class Service:
    """The script model and the voice, and what each was asked for."""

    def __init__(self) -> None:
        self.scripts = 0
        self.spoken: list[str] = []
        self.voice_works = True

    def write(self, model: str, prompt: str) -> str:
        self.scripts += 1
        self.prompt = prompt
        return DIALOGUE

    def speak(self, text: str, voice: str) -> bytes:
        self.spoken.append(text)
        if not self.voice_works and text.startswith("What"):
            raise ConnectionError("closed")
        return text.encode()


@pytest.fixture
def service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Service:
    fake = Service()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setattr("neuralnoise.briefing.render_backend.complete_text", fake.write)
    monkeypatch.setattr("neuralnoise.briefing.tts_edge._edge_synth", fake.speak)
    monkeypatch.setattr("neuralnoise.briefing.tts_edge._pydub_combine_mp3", b" ".join)
    monkeypatch.setattr("neuralnoise.briefing.tts_edge.time.sleep", lambda _: None)
    (tmp_path / "note.md").write_text("The council met on Tuesday.")
    return fake


def nn(command: str, sources: str = NOTE_SOURCE, settings: str = "") -> Result:
    Path("briefing.toml").write_text(
        '[briefing]\nid = "t"\nname = "T"\nrender_backend = "edge"\noutput_dir = "out"\n'
        f'feed_path = "out/feed.xml"\ndatabase_path = "b.sqlite3"\n{settings}\n{sources}'
    )
    return CliRunner().invoke(app, command.split())


def episode() -> Path:
    [folder] = [path for path in Path("out").iterdir() if path.is_dir()]
    return folder


def test_a_source_that_fails_does_not_stop_the_briefing(service: Service) -> None:
    result = nn("run --render", NOTE_SOURCE + BROKEN_SOURCE)
    assert result.exit_code == 0, result.output
    assert "Source failures: gone:" in result.output
    assert (episode() / "output.mp3").exists()


@pytest.mark.parametrize(
    "other", ["", NOTE_SOURCE], ids=["on its own", "with an empty source"]
)
def test_nothing_is_made_when_no_stories_come_in(service: Service, other: str) -> None:
    Path("note.md").unlink()
    result = nn("run --render", BROKEN_SOURCE + other)
    assert result.exit_code == 1
    assert "No stories came in" in result.output
    assert service.scripts == 0 and not Path("out").exists()


def test_notifications_name_what_failed_without_its_address(
    service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[BriefRunSummary] = []

    def send(summary: BriefRunSummary, _: BriefingConfig) -> list[str]:
        sent.append(summary)
        return []

    monkeypatch.setattr("neuralnoise.briefing.cli.send_notification", send)
    nn(
        "run --render",
        NOTE_SOURCE + BROKEN_SOURCE + 'url = "http://127.0.0.1:9/f?token=PRIVATE"',
    )
    service.voice_works = False
    nn("run --render")
    assert [summary.status for summary in sent] == ["warning", "failed"]
    assert "Source failed: gone" in sent[0].warnings
    assert "PRIVATE" not in str(sent)


def test_audio_finishes_an_episode_without_a_new_script(service: Service) -> None:
    service.voice_works = False
    stopped = nn("run --render")
    assert stopped.exit_code == 1
    assert "run `nn brief audio` later" in " ".join(stopped.output.split())
    assert not (episode() / "output.mp3").exists()
    assert (episode() / "render_validation.json").exists()

    service.voice_works, service.spoken = True, []
    finished = nn("audio")
    assert finished.exit_code == 0, finished.output
    assert service.scripts == 1
    assert service.spoken == ["What did it decide?"]
    assert (
        episode() / "output.mp3"
    ).read_bytes() == b"The council met. What did it decide?"
    assert Path("out/feed.xml").exists()


def test_audio_needs_a_script(service: Service) -> None:
    result = nn("audio")
    assert result.exit_code == 1 and "No script at" in result.output


def test_only_script_makes_no_audio(service: Service) -> None:
    assert nn("run --render --only-script").exit_code == 0
    assert service.spoken == []


def test_articles_are_read_only_when_asked_for(
    service: Service, monkeypatch: pytest.MonkeyPatch
) -> None:
    def with_article(
        items: list[BriefingItem], _: BriefingConfig, **_options: object
    ) -> list[BriefingItem]:
        return [
            item.model_copy(update={"content": "The full article."}) for item in items
        ]

    monkeypatch.setattr("neuralnoise.briefing.cli.read_articles", with_article)
    assert "The full article." not in nn("run --dry-run").output
    result = nn("run --dry-run", settings="read_articles = true")
    assert "The full article." in result.output
    nn("run", settings="read_articles = true")
    with sqlite3.connect("b.sqlite3") as saved:
        assert saved.execute("SELECT content FROM items").fetchall() == [
            ("The full article.",)
        ]
