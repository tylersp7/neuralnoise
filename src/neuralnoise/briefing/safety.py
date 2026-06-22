from __future__ import annotations

import html
import re

MAX_ITEM_CHARS = 4500

_SCRIPT_RE = re.compile(r"<(script|style)\b.*?</\1>", flags=re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")
_SECRET_RE = re.compile(
    r"(?i)\b(api[_-]?key|token|secret|password)\b\s*[:=]\s*['\"]?[\w.\-+/=]{8,}"
)
_SPACE_RE = re.compile(r"\s+")


def clean_untrusted_text(value: str, max_chars: int = MAX_ITEM_CHARS) -> str:
    value = _SCRIPT_RE.sub(" ", value)
    value = _TAG_RE.sub(" ", value)
    value = html.unescape(value)
    value = _SECRET_RE.sub("[redacted secret]", value)
    value = _SPACE_RE.sub(" ", value).strip()
    return value[:max_chars]
