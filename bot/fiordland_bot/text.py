"""Small text helpers. Nothing here depends on discord."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

ELLIPSIS = "..."
_DURATION = re.compile(r"(\d+)\s*(w|d|h|m|s)", re.IGNORECASE)
_UNITS = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}


def clip(text: str | None, limit: int) -> str:
    """Cut text to limit characters, marking the cut."""
    text = text or ""
    if len(text) <= limit:
        return text
    return text[: max(0, limit - len(ELLIPSIS))].rstrip() + ELLIPSIS


def parse_duration(text: str) -> timedelta | None:
    """Parse 1w2d3h4m5s style strings. Returns None when nothing parses."""
    text = text.strip()
    if not text:
        return None
    pos = 0
    total = 0
    for match in _DURATION.finditer(text):
        if text[pos : match.start()].strip():
            return None
        total += int(match.group(1)) * _UNITS[match.group(2).lower()]
        pos = match.end()
    if text[pos:].strip() or total <= 0:
        return None
    return timedelta(seconds=total)


def format_duration(delta: timedelta | int | float, parts: int = 2) -> str:
    """Render a duration as, for example, 2d 4h."""
    seconds = int(delta.total_seconds() if isinstance(delta, timedelta) else delta)
    if seconds <= 0:
        return "0s"
    out = []
    for unit, size in (("w", 604800), ("d", 86400), ("h", 3600), ("m", 60), ("s", 1)):
        count, seconds = divmod(seconds, size)
        if count:
            out.append(f"{count}{unit}")
    return " ".join(out[:parts])


def ts(when: datetime | float | int, style: str = "f") -> str:
    """Discord timestamp markup."""
    if isinstance(when, datetime):
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        when = when.timestamp()
    return f"<t:{int(when)}:{style}>"


def now() -> datetime:
    return datetime.now(timezone.utc)


def plural(count: int, singular: str, plural_form: str | None = None) -> str:
    word = singular if count == 1 else (plural_form or singular + "s")
    return f"{count:,} {word}"


def code(text: str) -> str:
    """Inline code that survives backticks in the input."""
    return "`" + text.replace("`", "'") + "`"


def block(text: str, language: str = "") -> str:
    """Fenced code block that cannot be closed early by the content."""
    return f"```{language}\n{text.replace('```', chr(96) * 2 + chr(8203) + chr(96))}\n```"


def mention_safe(text: str) -> str:
    """Break @everyone, @here and role pings so quoted content never pings."""
    return text.replace("@", "@\u200b")


def human_bytes(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1000 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1000
    return f"{size:.1f} TB"


def fill(template: str, values: dict[str, object]) -> str:
    """Replace {name} placeholders, leaving unknown ones untouched."""

    def sub(match: re.Match[str]) -> str:
        key = match.group(1)
        return str(values[key]) if key in values else match.group(0)

    return re.sub(r"\{([a-z_.]+)\}", sub, template)
