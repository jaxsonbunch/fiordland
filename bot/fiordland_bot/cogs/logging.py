"""Server logging: messages, members, roles, channels, voice, invites and the audit log."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import discord
from discord.ext import commands

from ..cards import logs as cards

from ..cards import mod as modcards
from .. import theme
from ..text import now as utcnow

log = logging.getLogger(__name__)
WEEK = timedelta(days=7)


def _avatar(user: discord.abc.User) -> str | None:
    return user.display_avatar.url if user else None


def _perm_summary(changes) -> list[tuple[str, str, str]]:
    """Turn an AuditLogChanges into (label, before, after) rows."""
    rows = []
    before, after = dict(changes.before), dict(changes.after)
    for key in sorted(set(before) | set(after)):
        old, new = before.get(key), after.get(key)
        if old == new:
            continue
        label = key.replace("_", " ").capitalize()
        rows.append((label, _short(old), _short(new)))
    return rows


def _short(value) -> str:
    if value is None:
        return "None"
    if isinstance(value, bool):
        return "On" if value else "Off"
    if isinstance(value, discord.Permissions):
        return f"{sum(1 for _, v in value if v)} permissions"
    if isinstance(value, discord.Colour):
        return str(value)
    if hasattr(value, "name"):
        return str(value.name)
    return str(value)


class Logging(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.logs = bot.logs

    # Messages -----------------------------------------------------------------------------

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent) -> None:
        guild = self.bot.get_guild(payload.guild_id) if payload.guild_id else None
        if guild is None:
            return
        message = payload.cached_message
        if message is not None and not self.logs.wants(guild, "message_delete", member=message.author, channel_id=message.channel.id):
            return
        if message is None:
            if not self.logs.wants(guild, "message_delete", channel_id=payload.channel_id):
                return
            card = cards.event_card("Message deleted", theme.DANGER, subject=f"In <#{payload.channel_id}>, author unknown because it was sent before I last started.", ids={"Message": payload.message_id}, when=utcnow())
            await self.logs.emit(guild, "message_delete", card, channel_id=payload.channel_id)
            return
        files = [a.filename for a in message.attachments]
        card = cards.message_deleted(
            str(message.author), message.author.id, message.channel.id, message.content, avatar=_avatar(message.author),
            message_id=message.id, attachments=files, show_content=self.bot.settings.get(guild.id, "log.show_content"), when=utcnow(),
        )
        await self.logs.emit(guild, "message_delete", card, member=message.author, channel_id=message.channel.id)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message) -> None:
        if after.guild is None or before.content == after.content:
            return
        guild = after.guild
        card = cards.message_edited(
            str(after.author), after.author.id, after.channel.id, before.content, after.content, avatar=_avatar(after.author),
            message_id=after.id, jump_url=after.jump_url, show_content=self.bot.settings.get(guild.id, "log.show_content"), when=utcnow(),
        )
        await self.logs.emit(guild, "message_edit", card, member=after.author, channel_id=after.channel.id)

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self, payload: discord.RawBulkMessageDeleteEvent) -> None:
        guild = self.bot.get_guild(payload.guild_id) if payload.guild_id else None
        if guild is None:
            return
        await self.logs.emit(guild, "message_bulk_delete", cards.messages_purged(payload.channel_id, len(payload.message_ids), when=utcnow()), channel_id=payload.channel_id)

    # Members ----------------------------------------------------------------------------------

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        card = cards.member_joined(
            str(member), member.id, avatar=_avatar(member), created_at=member.created_at, count=member.guild.member_count or 0,
            is_bot=member.bot, new_account=utcnow() - member.created_at < WEEK, when=utcnow(),
        )
        await self.logs.emit(member.guild, "member_join", card, member=member)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        roles = [r.name for r in member.roles if not r.is_default()]
        card = cards.member_left(str(member), member.id, avatar=_avatar(member), joined_at=member.joined_at, roles=roles, count=member.guild.member_count or 0, when=utcnow())
        await self.logs.emit(member.guild, "member_leave", card, member=member)

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member) -> None:
        guild = after.guild
        if before.nick != after.nick:
            card = cards.nickname_changed(str(after), after.id, before.nick, after.nick, avatar=_avatar(after), when=utcnow())
            await self.logs.emit(guild, "member_nick", card, member=after)
        if before.roles != after.roles:
            added = [r.mention for r in after.roles if r not in before.roles]
            removed = [r.mention for r in before.roles if r not in after.roles]
            card = cards.roles_changed(str(after), after.id, added, removed, avatar=_avatar(after), when=utcnow())
            await self.logs.emit(guild, "member_roles", card, member=after)
        if before.premium_since != after.premium_since:
            card = cards.member_boosted(str(after), after.id, started=after.premium_since is not None, avatar=_avatar(after), when=utcnow())
            await self.logs.emit(guild, "member_boost", card, member=after)

    @commands.Cog.listener()
    async def on_user_update(self, before: discord.User, after: discord.User) -> None:
        what = None
        if before.display_avatar != after.display_avatar:
            what = "avatar"
        elif before.name != after.name:
            what = "username"
        if what is None:
            return
        for guild in self.bot.guilds:
            member = guild.get_member(after.id)
            if member is not None:
                await self.logs.emit(guild, "member_avatar", cards.profile_changed(str(after), after.id, what, avatar=_avatar(after), when=utcnow()), member=member)

    # Server ---------------------------------------------------------------------------------------

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel) -> None:
        card = cards.object_event("Channel", "created", f"{channel.mention} ({channel.type.name.replace('_', ' ')})", channel.id, theme.OK, when=utcnow())
        await self.logs.emit(channel.guild, "channel_create", card)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        card = cards.object_event("Channel", "deleted", f"#{channel.name} ({channel.type.name.replace('_', ' ')})", channel.id, theme.DANGER, when=utcnow())
        await self.logs.emit(channel.guild, "channel_delete", card, channel_id=channel.id)

    @commands.Cog.listener()
    async def on_guild_channel_update(self, before: discord.abc.GuildChannel, after: discord.abc.GuildChannel) -> None:
        changes = []
        if before.name != after.name:
            changes.append(("Name", before.name, after.name))
        if getattr(before, "topic", None) != getattr(after, "topic", None):
            changes.append(("Topic", getattr(before, "topic", None) or "None", getattr(after, "topic", None) or "None"))
        if getattr(before, "slowmode_delay", None) != getattr(after, "slowmode_delay", None):
            changes.append(("Slowmode", f"{before.slowmode_delay}s", f"{after.slowmode_delay}s"))
        if before.category_id != after.category_id:
            changes.append(("Category", getattr(before.category, "name", "None"), getattr(after.category, "name", "None")))
        if before.overwrites != after.overwrites:
            changes.append(("Permissions", "Overwrites", "Changed"))
        if changes:
            await self.logs.emit(after.guild, "channel_update", cards.changes_card("Channel", after.mention, after.id, changes, when=utcnow()), channel_id=after.id)

    @commands.Cog.listener()
    async def on_guild_role_create(self, role: discord.Role) -> None:
        await self.logs.emit(role.guild, "role_create", cards.object_event("Role", "created", role.mention, role.id, theme.OK, when=utcnow()))

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role) -> None:
        await self.logs.emit(role.guild, "role_delete", cards.object_event("Role", "deleted", role.name, role.id, theme.DANGER, when=utcnow()))

    @commands.Cog.listener()
    async def on_guild_role_update(self, before: discord.Role, after: discord.Role) -> None:
        changes = []
        if before.name != after.name:
            changes.append(("Name", before.name, after.name))
        if before.colour != after.colour:
            changes.append(("Colour", str(before.colour), str(after.colour)))
        if before.permissions != after.permissions:
            gained = [n.replace("_", " ") for n, v in after.permissions if v and not getattr(before.permissions, n)]
            lost = [n.replace("_", " ") for n, v in before.permissions if v and not getattr(after.permissions, n)]
            if gained:
                changes.append(("Gained", "", ", ".join(gained[:6])))
            if lost:
                changes.append(("Lost", "", ", ".join(lost[:6])))
        if before.hoist != after.hoist:
            changes.append(("Shown separately", _short(before.hoist), _short(after.hoist)))
        if before.mentionable != after.mentionable:
            changes.append(("Mentionable", _short(before.mentionable), _short(after.mentionable)))
        if changes:
            await self.logs.emit(after.guild, "role_update", cards.changes_card("Role", after.mention, after.id, changes, when=utcnow()))

    @commands.Cog.listener()
    async def on_guild_emojis_update(self, guild: discord.Guild, before, after) -> None:
        added = [e.name for e in after if e not in before]
        removed = [e.name for e in before if e not in after]
        if added or removed:
            rows = [("Added", ", ".join(added) or None), ("Removed", ", ".join(removed) or None)]
            await self.logs.emit(guild, "emoji_update", cards.object_event("Emoji", "updated", "Server emoji", guild.id, theme.WARN, rows=rows, when=utcnow()))

    @commands.Cog.listener()
    async def on_guild_update(self, before: discord.Guild, after: discord.Guild) -> None:
        changes = []
        for label, a, b in (("Name", before.name, after.name), ("Verification level", before.verification_level.name, after.verification_level.name), ("AFK timeout", f"{before.afk_timeout}s", f"{after.afk_timeout}s")):
            if a != b:
                changes.append((label, str(a), str(b)))
        if before.icon != after.icon:
            changes.append(("Icon", "Old", "Changed"))
        if changes:
            await self.logs.emit(after, "guild_update", cards.changes_card("Server", after.name, after.id, changes, when=utcnow()))

    @commands.Cog.listener()
    async def on_invite_create(self, invite: discord.Invite) -> None:
        if invite.guild is None:
            return
        card = cards.invite_event(True, invite.code, invite.channel.id if invite.channel else None, str(invite.inviter) if invite.inviter else None, max_uses=invite.max_uses, max_age=invite.max_age, when=utcnow())
        await self.logs.emit(invite.guild, "invite_create", card)

    @commands.Cog.listener()
    async def on_invite_delete(self, invite: discord.Invite) -> None:
        if invite.guild is None:
            return
        await self.logs.emit(invite.guild, "invite_delete", cards.invite_event(False, invite.code, invite.channel.id if invite.channel else None, None, uses=invite.uses, when=utcnow()))

    @commands.Cog.listener()
    async def on_thread_create(self, thread: discord.Thread) -> None:
        await self.logs.emit(thread.guild, "thread_create", cards.object_event("Thread", "created", thread.mention, thread.id, theme.OK, rows=[("In", f"<#{thread.parent_id}>")], when=utcnow()))

    @commands.Cog.listener()
    async def on_thread_delete(self, thread: discord.Thread) -> None:
        await self.logs.emit(thread.guild, "thread_delete", cards.object_event("Thread", "deleted", thread.name, thread.id, theme.DANGER, rows=[("In", f"<#{thread.parent_id}>")], when=utcnow()))

    # Voice -----------------------------------------------------------------------------------------

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState) -> None:
        guild, name, avatar = member.guild, str(member), _avatar(member)
        if before.channel is None and after.channel is not None:
            await self.logs.emit(guild, "voice_join", cards.voice_event("Joined voice", name, member.id, f"Joined {after.channel.mention}", avatar=avatar, accent=theme.OK, when=utcnow()), member=member, channel_id=after.channel.id)
        elif before.channel is not None and after.channel is None:
            await self.logs.emit(guild, "voice_leave", cards.voice_event("Left voice", name, member.id, f"Left {before.channel.mention}", avatar=avatar, accent=theme.DANGER, when=utcnow()), member=member, channel_id=before.channel.id)
        elif before.channel != after.channel:
            await self.logs.emit(guild, "voice_move", cards.voice_event("Moved voice", name, member.id, f"{before.channel.mention} to {after.channel.mention}", avatar=avatar, accent=theme.WARN, when=utcnow()), member=member)
        else:
            flags = [(label, getattr(before, attr), getattr(after, attr)) for label, attr in (("Server mute", "mute"), ("Server deafen", "deaf"), ("Streaming", "self_stream"), ("Camera", "self_video"))]
            changed = [f"{label}: {'on' if new else 'off'}" for label, old, new in flags if old != new]
            if changed:
                await self.logs.emit(guild, "voice_state", cards.voice_event("Voice state", name, member.id, "\n".join(changed), avatar=avatar, when=utcnow()), member=member)

    # Audit log: cases for actions taken outside the bot ---------------------------------------------------

    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entry: discord.AuditLogEntry) -> None:
        if entry.user_id == self.bot.user.id or entry.user is None:
            return
        action, expires = None, None
        A = discord.AuditLogAction
        if entry.action is A.ban:
            action = "ban"
        elif entry.action is A.unban:
            action = "unban"
        elif entry.action is A.kick:
            action = "kick"
        elif entry.action is A.member_update:
            until = getattr(entry.after, "timed_out_until", None)
            was = getattr(entry.before, "timed_out_until", None)
            if until and until > datetime.now(timezone.utc):
                action, expires = "timeout", int(until.timestamp())
            elif was and not until:
                action = "untimeout"
        if action is None or entry.target is None:
            return
        guild = entry.guild
        case = await self.bot.cases.create(guild.id, entry.target.id, entry.user_id, action, entry.reason, expires_at=expires, source="audit")
        target = entry.target
        card = modcards.case_card(
            case, member=str(target) if hasattr(target, "name") else f"<@{target.id}>", member_id=target.id, moderator=str(entry.user),
            avatar=target.display_avatar.url if hasattr(target, "display_avatar") else None,
        )
        from ..services.moderation import LOG_EVENT

        message = await self.logs.send_now(guild, LOG_EVENT.get(action, "case_created"), card)
        if message is not None:
            await self.bot.cases.set_log_message(case.id, message.channel.id, message.id)


async def setup(bot) -> None:
    await bot.add_cog(Logging(bot))
