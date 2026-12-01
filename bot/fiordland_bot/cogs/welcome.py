"""Greeting new members: welcome card, join roles, direct message and verification."""

from __future__ import annotations

import asyncio
import io
import logging

import discord
from discord import app_commands
from discord.ext import commands

from ..cards import welcome as cards
from ..checks import admin_only, guild_only
from ..images import welcome as image
from ..respond import done, fail, send
from ..text import fill, now, plural
from ..ui import kit

log = logging.getLogger(__name__)


def values(member: discord.Member) -> dict[str, object]:
    return {
        "user": member.mention,
        "username": member.display_name,
        "server": member.guild.name,
        "count": f"{member.guild.member_count:,}",
    }


def channel_url(guild_id: int, channel_id: int) -> str:
    return f"https://discord.com/channels/{guild_id}/{channel_id}"


class Welcome(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot

    # Building blocks ------------------------------------------------------------------

    async def build(self, member: discord.Member) -> tuple[discord.ui.LayoutView, list[discord.File]]:
        settings = self.bot.settings.guild(member.guild.id)
        links = []
        for key, label, icon in (("welcome.rules_channel", "Rules", "book"), ("welcome.help_channel", "Get help", "message")):
            if channel_id := settings[key]:
                links.append((label, channel_url(member.guild.id, channel_id), icon))
        text = fill(settings["welcome.message"], values(member))
        files: list[discord.File] = []
        with_image = bool(settings["welcome.image"])
        if with_image:
            try:
                avatar = await member.display_avatar.replace(format="png", size=256).read()
                data = await asyncio.to_thread(
                    image.render, avatar=avatar, name=member.display_name, detail=f"Member {member.guild.member_count:,}"
                )
                files.append(discord.File(io.BytesIO(data), filename="welcome.png"))
            except Exception:
                log.exception("could not draw the welcome image")
                with_image = False
        view = cards.welcome_card(text, avatar=member.display_avatar.url, with_image=with_image, links=links)
        return view, files

    # Events ---------------------------------------------------------------------------

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        if member.bot:
            return
        settings = self.bot.settings.guild(member.guild.id)
        roles = [r for rid in settings["welcome.autoroles"] if (r := member.guild.get_role(rid))]
        if roles and not settings["verify.enabled"]:
            try:
                await member.add_roles(*roles, reason="Join roles")
            except discord.HTTPException:
                log.warning("could not give join roles in %s", member.guild.id)
        if settings["welcome.enabled"] and (channel := member.guild.get_channel(settings["welcome.channel"] or 0)):
            view, files = await self.build(member)
            try:
                await channel.send(view=view, files=files, allowed_mentions=discord.AllowedMentions(users=[member]))
            except discord.HTTPException:
                log.warning("could not post the welcome card in %s", member.guild.id)
        if settings["welcome.dm"]:
            text = fill(settings["welcome.dm_message"], values(member))
            icon = member.guild.icon.url if member.guild.icon else None
            try:
                await member.send(view=cards.dm_card(text, member.guild.name, icon))
            except discord.HTTPException:
                pass

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        settings = self.bot.settings.guild(member.guild.id)
        if member.bot or not settings["welcome.leave_enabled"]:
            return
        channel = member.guild.get_channel(settings["welcome.leave_channel"] or 0)
        if channel is None:
            return
        text = fill(settings["welcome.leave_message"], values(member))
        try:
            await channel.send(view=cards.leave_card(text))
        except discord.HTTPException:
            pass

    # Commands -------------------------------------------------------------------------

    verify = app_commands.Group(name="verify", description="Member verification", guild_only=True)

    @verify.command(name="panel", description="Post the verification button in a channel")
    @app_commands.describe(channel="Where to post it, defaults to this channel")
    @admin_only()
    async def panel(self, interaction: discord.Interaction, channel: discord.TextChannel | None = None) -> None:
        settings = self.bot.settings.guild(interaction.guild_id)
        if not settings["verify.role"]:
            await fail(interaction, "Pick a verified role first with `/config` under Welcome.")
            return
        target = channel or interaction.channel
        rules = settings["welcome.rules_channel"]
        view = cards.verify_card(interaction.guild.name, rules_url=channel_url(interaction.guild_id, rules) if rules else None)
        try:
            await target.send(view=view)
        except discord.HTTPException:
            await fail(interaction, f"I cannot post in {target.mention}.")
            return
        await done(interaction, f"Verification panel posted in {target.mention}.")

    # Buttons --------------------------------------------------------------------------

    async def on_verify(self, interaction: discord.Interaction, arg: str) -> None:
        member = interaction.user
        settings = self.bot.settings.guild(interaction.guild_id)
        role = interaction.guild.get_role(settings["verify.role"] or 0)
        if role is None:
            await fail(interaction, "Verification is not set up properly. Tell a moderator.")
            return
        if role in member.roles:
            await send(interaction, kit.info("You are already verified."), ephemeral=True)
            return
        age = (now() - member.created_at).days
        minimum = settings["verify.min_age_days"]
        if age < minimum:
            wait = minimum - age
            await fail(interaction, f"Your account is too new. Try again in {plural(wait, 'day')}.")
            return
        extra = [r for rid in settings["welcome.autoroles"] if (r := interaction.guild.get_role(rid))]
        try:
            await member.add_roles(role, *extra, reason="Verified")
        except discord.HTTPException:
            await fail(interaction, "I could not give you the role. Tell a moderator.")
            return
        await done(interaction, "You are verified. Welcome in.")


async def setup(bot) -> None:
    await bot.add_cog(Welcome(bot))
