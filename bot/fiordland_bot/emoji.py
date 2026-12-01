"""Custom emoji for the bot.

The icons live in assets/emoji and are uploaded as application emoji on start
up, so every server sees them without needing the emoji slots or a permission.
If an upload fails the lookup returns an empty string and messages still read
fine without a glyph.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

log = logging.getLogger(__name__)

ASSETS = Path(__file__).resolve().parent.parent / "assets" / "emoji"
PREFIX = "fl_"


def asset_names() -> list[str]:
    return sorted(path.stem for path in ASSETS.glob("*.png"))


def asset_bytes(name: str) -> bytes:
    return (ASSETS / f"{name}.png").read_bytes()


class Emojis:
    """Name to markup lookup, filled in by sync()."""

    def __init__(self) -> None:
        self._markup: dict[str, str] = {}
        self._ids: dict[str, int] = {}

    def __call__(self, name: str) -> str:
        return self._markup.get(name, "")

    def id(self, name: str) -> int | None:
        return self._ids.get(name)

    def partial(self, name: str):
        """A PartialEmoji for buttons and selects, or None when unavailable."""
        import discord

        emoji_id = self._ids.get(name)
        if emoji_id is None:
            return None
        return discord.PartialEmoji(name=PREFIX + name, id=emoji_id)

    def register(self, name: str, emoji_id: int) -> None:
        self._ids[name] = emoji_id
        self._markup[name] = f"<:{PREFIX}{name}:{emoji_id}>"

    def label(self, name: str, text: str) -> str:
        glyph = self(name)
        return f"{glyph} {text}" if glyph else text

    async def sync(self, client, state: dict[str, str]) -> None:
        """Upload missing or changed icons. state maps name to the image hash."""
        try:
            existing = {e.name: e for e in await client.fetch_application_emojis()}
        except Exception:
            log.exception("could not list application emoji")
            return
        for name in asset_names():
            data = asset_bytes(name)
            digest = hashlib.sha1(data).hexdigest()
            full = PREFIX + name
            current = existing.get(full)
            if current is not None and state.get(name) == digest:
                self.register(name, current.id)
                continue
            try:
                if current is not None:
                    await current.delete()
                created = await client.create_application_emoji(name=full, image=data)
            except Exception:
                log.exception("could not upload emoji %s", full)
                continue
            state[name] = digest
            self.register(name, created.id)


emojis = Emojis()


def e(name: str) -> str:
    """Shorthand used all over the UI code."""
    return emojis(name)
