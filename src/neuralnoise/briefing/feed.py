from __future__ import annotations

from datetime import datetime
from email.utils import format_datetime
from pathlib import Path
from urllib.parse import quote
import xml.etree.ElementTree as ET

from neuralnoise.briefing.models import BriefingConfig
from neuralnoise.briefing.storage import BriefingStore


def publish_feed(config: BriefingConfig, store: BriefingStore, limit: int = 50) -> Path:
    episodes = store.list_episodes(config.id, limit=limit)
    config.feed_path.parent.mkdir(parents=True, exist_ok=True)

    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = config.name
    ET.SubElement(channel, "link").text = _url(config.feed_base_url, "briefings/feed.xml")
    ET.SubElement(channel, "description").text = (
        "Private local NeuralNoise personal briefing feed."
    )
    ET.SubElement(channel, "language").text = "en-us"

    for episode in episodes:
        name = str(episode["name"])
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = str(episode["title"])
        ET.SubElement(item, "guid", {"isPermaLink": "false"}).text = name
        ET.SubElement(item, "link").text = _url(
            config.feed_base_url,
            f"briefings/{quote(name)}/content.md",
        )
        ET.SubElement(item, "description").text = _summary(
            str(episode["content_markdown"])
        )
        if published := _parse_datetime(str(episode["created_at"])):
            ET.SubElement(item, "pubDate").text = format_datetime(published)

        if audio := _find_audio_file(config, name):
            ET.SubElement(
                item,
                "enclosure",
                {
                    "url": _audio_url(config, name, audio),
                    "length": str(audio.stat().st_size),
                    "type": _mime_type(audio),
                },
            )

    tree = ET.ElementTree(rss)
    ET.indent(tree, space="  ")
    tree.write(config.feed_path, encoding="utf-8", xml_declaration=True)
    return config.feed_path


def _summary(markdown: str, max_chars: int = 500) -> str:
    lines = [
        line.strip()
        for line in markdown.splitlines()
        if line.strip() and not line.startswith("<")
    ]
    return " ".join(lines)[:max_chars]


def _parse_datetime(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _find_audio_file(config: BriefingConfig, episode_name: str) -> Path | None:
    candidates = [
        config.output_dir / episode_name / "output.mp3",
        config.output_dir / episode_name / "output.wav",
        Path("output") / episode_name / "output.mp3",
        Path("output") / episode_name / "output.wav",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def _audio_url(config: BriefingConfig, episode_name: str, audio: Path) -> str:
    try:
        relative = audio.relative_to(Path("output"))
    except ValueError:
        relative = Path("briefings") / episode_name / audio.name
    return _url(config.feed_base_url, quote(str(relative), safe="/"))


def _url(base_url: str, path: str) -> str:
    return f"{base_url.rstrip('/')}/{path.lstrip('/')}"


def _mime_type(path: Path) -> str:
    if path.suffix == ".mp3":
        return "audio/mpeg"
    if path.suffix == ".wav":
        return "audio/wav"
    return "application/octet-stream"
