"""Automod: message rules and raid alerts."""

from __future__ import annotations

import logging
import time
from datetime import timedelta

import discord
from discord.ext import commands

from .. import theme
from ..cards import logs as cards
from ..checks import is_staff
from ..services.automod import AutomodEngine, RaidDetector, Rules
from ..services.moderation import ModerationError
from ..text import now as utcnow
from ..ui.kit import Card

log = logging.getLogger(__name__)


class Automod(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.engine = AutomodEngine()
        self.raids = RaidDetector()

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        guild = message.guild
        if guild is None or message.author.bot or message.webhook_id or not isinstance(message.author, discord.Member):
            return
        settings = self.bot.settings.guild(guild.id)
        if not settings["automod.enabled"]:
            return
        if message.channel.id in settings["automod.exempt_channels"]:
            return
        exempt = set(settings["automod.exempt_roles"])
        if exempt & {r.id for r in message.author.roles} or is_staff(self.bot, message.author):
            return
        mentions = len(set(message.mentions)) + len(set(message.role_mentions)) + (5 if message.mention_everyone else 0)
        violation = self.engine.evaluate(guild.id, message.author.id, message.content, mentions, time.monotonic(), Rules.from_settings(settings))
        if violation is None:
            return
        await self.punish(message, violation, settings)

    async def punish(self, message: discord.Message, violation, settings) -> None:
        guild, member = message.guild, message.author
        action = settings["automod.action"]
        try:
            await message.delete()
        except discord.HTTPException:
            pass
        outcome = "Message deleted"
        try:
            if action == "warn":
                await self.bot.moderation.act(guild, "warn", member, self.bot.user, f"Automod: {violation.rule}", source="bot")
                outcome = "Message deleted, member warned"
            elif action == "timeout":
                await self.bot.moderation.act(guild, "timeout", member, self.bot.user, f"Automod: {violation.rule}", duration=timedelta(seconds=settings["automod.timeout"]), source="bot")
                outcome = "Message deleted, member timed out"
        except ModerationError:
            outcome += ", but I could not act on the member"
        self.engine.forget(guild.id, member.id)
        try:
            await message.channel.send(view=Card(description=f"{member.mention}, your message was removed: {violation.rule.lower()}.", accent=theme.WARN), delete_after=8)
        except discord.HTTPException:
            pass
        card = cards.automod_action(str(member), member.id, message.channel.id, violation.rule + (f" ({violation.detail})" if violation.detail else ""), outcome, message.content, avatar=member.display_avatar.url, when=utcnow())
        await self.bot.logs.emit(guild, "automod_action", card, channel_id=message.channel.id)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        settings = self.bot.settings.guild(member.guild.id)
        if not (settings["automod.enabled"] and settings["automod.raid"]):
            return
        names = self.raids.record(member.guild.id, str(member), time.monotonic(), settings["automod.raid_joins"], settings["automod.raid_window"])
        if names:
            await self.bot.logs.emit(member.guild, "automod_action", cards.raid_alert(len(names), settings["automod.raid_window"], names=names))


async def setup(bot) -> None:
    await bot.add_cog(Automod(bot))
