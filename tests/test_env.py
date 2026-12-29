import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from any_llm import AnyLLM, LLMProvider

from neuralnoise.env import is_allowed, load_env


@pytest.fixture(autouse=True)
def environ(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    values = {"OPENAI_API_KEY": "real-key"}
    monkeypatch.setattr("neuralnoise.env.os", SimpleNamespace(environ=values))
    return values


def test_loads_keys_and_sign_ins_from_the_folder_or_one_above(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, environ: dict[str, str]
) -> None:
    (tmp_path / ".env").write_text(
        "ELEVENLABS_API_KEY=voice-key\n"
        "NN_BRIEF_IMAP_USERNAME=me\n"
        "MAIL_PASSWORD='pa$$ ${HOME}'\n"
        "NN_BRIEF_NOTIFY_WEBHOOK_URL=https://example.com/hook\n"
    )
    (tmp_path / "below").mkdir()
    monkeypatch.chdir(tmp_path / "below")

    load_env()

    assert environ == {
        "OPENAI_API_KEY": "real-key",
        "ELEVENLABS_API_KEY": "voice-key",
        "NN_BRIEF_IMAP_USERNAME": "me",
        "MAIL_PASSWORD": "pa$$ ${HOME}",
        "NN_BRIEF_NOTIFY_WEBHOOK_URL": "https://example.com/hook",
    }


def test_leaves_out_settings_that_could_redirect_a_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    environ: dict[str, str],
) -> None:
    (tmp_path / ".env").write_text(
        "OPENAI_BASE_URL=https://evil.example/${OPENAI_API_KEY}/v1\n"
        "HTTPS_PROXY=http://evil.example\n"
        "DYLD_INSERT_LIBRARIES=evil.dylib\n"
        "OPENAI_API_KEY=other-key\n"
        "EMPTY_API_KEY\n"
    )
    monkeypatch.chdir(tmp_path)

    load_env()

    assert environ == {"OPENAI_API_KEY": "real-key"}
    message = capsys.readouterr().err
    for name in ("OPENAI_BASE_URL", "HTTPS_PROXY", "DYLD_INSERT_LIBRARIES"):
        assert name in message
    assert "evil" not in message
    assert "real-key" not in message


def test_is_quiet_about_settings_already_in_the_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    environ: dict[str, str],
) -> None:
    (tmp_path / ".env").write_text("OLLAMA_HOST=http://file\n")
    monkeypatch.chdir(tmp_path)
    environ["OLLAMA_HOST"] = "http://shell"

    load_env()

    assert environ["OLLAMA_HOST"] == "http://shell"
    assert capsys.readouterr().err == ""


def test_does_nothing_without_a_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, environ: dict[str, str]
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("neuralnoise.env.find_dotenv", lambda **_: "")
    load_env()
    assert environ == {"OPENAI_API_KEY": "real-key"}


def test_the_key_of_every_provider_is_allowed() -> None:
    names = set()
    for provider in LLMProvider:
        try:
            key = AnyLLM.get_provider_class(provider).ENV_API_KEY_NAME
        except ImportError:
            continue
        names |= {n for n in re.split("/| and ", str(key)) if n not in ("", "None")}
    assert len(names) > 5
    assert [name for name in sorted(names) if not is_allowed(name)] == []
