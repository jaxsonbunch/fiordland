"""Light stand-ins for Discord objects, enough to build and inspect messages."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import discord

from fiordland_bot.app import FiordlandBot


def _object(oid: int, kind, name: str, mention: str, permissions=None):
    """A real discord.Object, which selects accept as a default, with a few extra attributes."""
    obj = discord.Object(id=oid, type=kind)
    obj.name = name
    obj.mention = mention
    obj.permissions_for = permissions
    obj.__ge__ = lambda other: False
    return obj


def make_guild(guild_id: int = 1, *, channels: dict[int, str] | None = None, roles: dict[int, str] | None = None):
    channels = channels or {10: "general", 11: "mod-log", 12: "support"}
    roles = roles or {20: "Moderator", 21: "Security"}
    guild = MagicMock()
    guild.id = guild_id
    guild.name = "Fiordland"
    guild.icon = None
    guild.owner_id = 999
    guild.member_count = 1280

    def get_channel(cid):
        if cid not in channels:
            return None
        perms = lambda member: SimpleNamespace(view_channel=True, send_messages=True, attach_files=True, manage_messages=True)  # noqa: E731
        return _object(cid, discord.abc.GuildChannel, channels[cid], f"<#{cid}>", perms)

    def get_role(rid):
        return _object(rid, discord.Role, roles[rid], f"<@&{rid}>") if rid in roles else None

    guild.get_channel.side_effect = get_channel
    guild.get_role.side_effect = get_role
    perms = SimpleNamespace(view_audit_log=True, ban_members=True, kick_members=True, moderate_members=True, manage_messages=True, manage_channels=True, manage_roles=True, administrator=False, manage_guild=False)
    guild.me = SimpleNamespace(guild_permissions=perms, top_role=SimpleNamespace(position=50))
    return guild


async def make_bot(tmp_path) -> FiordlandBot:
    from discord.ext import tasks

    tasks.Loop.start = lambda self, *a, **k: None  # background loops need a live connection
    bot = FiordlandBot(db_path=tmp_path / "bot.db")
    await bot.db.open()
    await bot.settings.load()
    return bot


def components_ok(view) -> list[str]:
    """Return a list of problems with a layout view, empty when it is sendable."""
    problems = []
    payload = view.to_components()
    count = 0

    def walk(items):
        nonlocal count
        for item in items:
            count += 1
            walk(item.get("components", []))
            if "accessory" in item:
                count += 1

    walk(payload)
    if count > 40:
        problems.append(f"{count} components, limit is 40")
    if view.content_length() > 4000:
        problems.append(f"{view.content_length()} characters of text, limit is 4000")
    return problems
