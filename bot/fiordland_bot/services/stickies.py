"""Sticky messages: one per channel, kept at the bottom as people talk."""

from __future__ import annotations

import time
from dataclasses import dataclass

MAX_PER_SERVER = 25


@dataclass
class Sticky:
    channel_id: int
    guild_id: int
    kind: str  # text or doc
    body: str
    message_id: int | None
    paused: bool
    author_id: int
    created_at: int


def _sticky(row) -> Sticky:
    return Sticky(row["channel_id"], row["guild_id"], row["kind"], row["body"], row["message_id"], bool(row["paused"]), row["author_id"], row["created_at"])


class StickyStore:
    def __init__(self, db) -> None:
        self.db = db

    async def all(self) -> list[Sticky]:
        return [_sticky(r) for r in await self.db.all("SELECT * FROM stickies")]

    async def in_guild(self, guild_id: int) -> list[Sticky]:
        return [_sticky(r) for r in await self.db.all("SELECT * FROM stickies WHERE guild_id = ? ORDER BY channel_id", (guild_id,))]

    async def get(self, channel_id: int) -> Sticky | None:
        row = await self.db.one("SELECT * FROM stickies WHERE channel_id = ?", (channel_id,))
        return _sticky(row) if row else None

    async def put(self, guild_id: int, channel_id: int, kind: str, body: str, author_id: int) -> Sticky:
        """Create or replace the sticky for a channel. The old message id is kept so it can be removed."""
        await self.db.execute(
            "INSERT INTO stickies (channel_id, guild_id, kind, body, author_id, created_at) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(channel_id) DO UPDATE SET kind = excluded.kind, body = excluded.body, author_id = excluded.author_id, paused = 0",
            (channel_id, guild_id, kind, body, author_id, int(time.time())),
        )
        return await self.get(channel_id)

    async def count(self, guild_id: int) -> int:
        return await self.db.scalar("SELECT COUNT(*) FROM stickies WHERE guild_id = ?", (guild_id,), default=0)

    async def set_message(self, channel_id: int, message_id: int | None) -> None:
        await self.db.execute("UPDATE stickies SET message_id = ? WHERE channel_id = ?", (message_id, channel_id))

    async def set_paused(self, channel_id: int, paused: bool) -> None:
        await self.db.execute("UPDATE stickies SET paused = ? WHERE channel_id = ?", (int(paused), channel_id))

    async def remove(self, channel_id: int) -> None:
        await self.db.execute("DELETE FROM stickies WHERE channel_id = ?", (channel_id,))


def render_text(body: str) -> str:
    """Plain stickies carry a small label so people know why the message keeps moving."""
    return f"-# Sticky message\n{body}"
