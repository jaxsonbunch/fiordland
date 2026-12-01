"""Writes events to the configured log channels."""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from typing import Any

import discord
from discord import ui

from ..events import BY_KEY

log = logging.getLogger(__name__)


class LogService:
    """Resolves where an event goes, checks the ignore rules and sends in order."""

    def __init__(self, bot) -> None:
        self.bot = bot
        self._queues: dict[int, asyncio.Queue] = defaultdict(asyncio.Queue)
        self._workers: dict[int, asyncio.Task] = {}
        self._warned: set[int] = set()

    # Resolution -----------------------------------------------------------

    def enabled(self, guild_id: int, event_key: str) -> bool:
        return event_key in self.bot.settings.get(guild_id, "log.events")

    def channel_id(self, guild_id: int, event_key: str) -> int | None:
        category = BY_KEY[event_key].category
        settings = self.bot.settings
        return settings.get(guild_id, f"log.channel.{category}") or settings.get(guild_id, "log.channel.default")

    def ignored(self, guild: discord.Guild, *, member: discord.abc.User | None = None, channel_id: int | None = None) -> bool:
        s = self.bot.settings
        if channel_id and channel_id in s.get(guild.id, "log.ignore_channels"):
            return True
        if member is not None:
            if s.get(guild.id, "log.ignore_bots") and getattr(member, "bot", False):
                return True
            ignored_roles = set(s.get(guild.id, "log.ignore_roles"))
            if ignored_roles and ignored_roles & {r.id for r in getattr(member, "roles", [])}:
                return True
        return False

    def wants(self, guild: discord.Guild, event_key: str, *, member: discord.abc.User | None = None, channel_id: int | None = None) -> bool:
        if not self.enabled(guild.id, event_key) or self.channel_id(guild.id, event_key) is None:
            return False
        return not self.ignored(guild, member=member, channel_id=channel_id)

    # Sending --------------------------------------------------------------

    async def emit(
        self,
        guild: discord.Guild,
        event_key: str,
        view: ui.LayoutView,
        *,
        member: discord.abc.User | None = None,
        channel_id: int | None = None,
        files: list[discord.File] | None = None,
    ) -> None:
        """Queue a log message. Returns at once; sending happens in the background."""
        if not self.wants(guild, event_key, member=member, channel_id=channel_id):
            return
        target = self.channel_id(guild.id, event_key)
        channel = guild.get_channel(target) if target else None
        if channel is None:
            return
        await self._queues[channel.id].put((channel, view, files or []))
        worker = self._workers.get(channel.id)
        if worker is None or worker.done():
            self._workers[channel.id] = asyncio.create_task(self._drain(channel.id))

    async def _drain(self, channel_id: int) -> None:
        queue = self._queues[channel_id]
        while not queue.empty():
            channel, view, files = await queue.get()
            await self._send(channel, view, files)

    async def _send(self, channel: discord.abc.Messageable, view: ui.LayoutView, files: list[discord.File]) -> discord.Message | None:
        kwargs: dict[str, Any] = {"view": view, "allowed_mentions": discord.AllowedMentions.none()}
        if files:
            kwargs["files"] = files
        try:
            return await channel.send(**kwargs)
        except (discord.Forbidden, discord.NotFound):
            if channel.id not in self._warned:
                self._warned.add(channel.id)
                log.warning("cannot write to log channel %s", channel.id)
        except discord.HTTPException:
            log.exception("log message failed in %s", channel.id)
        return None

    async def send_now(self, guild: discord.Guild, event_key: str, view: ui.LayoutView, **kwargs: Any) -> discord.Message | None:
        """Send straight away and return the message, used when the caller needs its id."""
        target = self.channel_id(guild.id, event_key)
        channel = guild.get_channel(target) if target else None
        if channel is None or not self.enabled(guild.id, event_key):
            return None
        return await self._send(channel, view, kwargs.get("files") or [])
