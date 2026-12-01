"""Sticky messages that stay at the bottom of a channel."""

from __future__ import annotations

import logging
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from ..cards.sticky import sticky_list_card
from ..checks import guild_only, staff_only
from ..respond import done, fail, send
from ..services.embeds import DocError, EmbedDoc, send_doc
from ..services.stickies import MAX_PER_SERVER, StickyStore, render_text
from ..ui.forms import Text, ask

log = logging.getLogger(__name__)

NEEDS = ("view_channel", "send_messages", "embed_links", "attach_files")


class Sticky(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.store = StickyStore(bot.db)
        self.cache: dict[int, object] = {}
        self.pending: dict[int, float] = {}

    async def cog_load(self) -> None:
        self.cache = {s.channel_id: s for s in await self.store.all()}
        self.settle.start()

    async def cog_unload(self) -> None:
        self.settle.cancel()

    # Posting --------------------------------------------------------------------------

    def values(self, guild: discord.Guild, channel) -> dict[str, object]:
        return {"server": guild.name, "channel": channel.mention, "count": f"{guild.member_count:,}"}

    async def post(self, channel: discord.abc.Messageable, sticky) -> discord.Message:
        if sticky.kind == "text":
            return await channel.send(render_text(sticky.body), allowed_mentions=discord.AllowedMentions.none())
        return await send_doc(channel, EmbedDoc.from_json(sticky.body), self.values(channel.guild, channel))

    async def repost(self, sticky) -> None:
        channel = self.bot.get_channel(sticky.channel_id)
        if channel is None:
            return
        if sticky.message_id:
            try:
                await channel.get_partial_message(sticky.message_id).delete()
            except discord.HTTPException:
                pass
        try:
            sent = await self.post(channel, sticky)
        except discord.HTTPException:
            log.warning("could not repost the sticky in %s", sticky.channel_id)
            return
        sticky.message_id = sent.id
        await self.store.set_message(sticky.channel_id, sent.id)

    async def stick(self, channel: discord.abc.GuildChannel, kind: str, body: str, author_id: int) -> str | None:
        """Create or replace a sticky and post it. Returns a message when it cannot be done."""
        missing = [p.replace("_", " ") for p in NEEDS if not getattr(channel.permissions_for(channel.guild.me), p, False)]
        if missing:
            return f"I am missing {', '.join(missing)} in {channel.mention}."
        existing = self.cache.get(channel.id)
        if existing is None and await self.store.count(channel.guild.id) >= MAX_PER_SERVER:
            return f"This server already has {MAX_PER_SERVER} sticky messages. Remove one first."
        if kind == "doc":
            try:
                doc = EmbedDoc.from_json(body)
            except DocError as error:
                return str(error)
            if problems := doc.problems():
                return problems[0]
        old = existing.message_id if existing else None
        sticky = await self.store.put(channel.guild.id, channel.id, kind, body, author_id)
        sticky.message_id = old
        self.cache[channel.id] = sticky
        self.pending.pop(channel.id, None)
        await self.repost(sticky)
        return None

    async def unstick(self, channel_id: int) -> bool:
        sticky = self.cache.pop(channel_id, None)
        self.pending.pop(channel_id, None)
        if sticky is None:
            return False
        channel = self.bot.get_channel(channel_id)
        if channel is not None and sticky.message_id:
            try:
                await channel.get_partial_message(sticky.message_id).delete()
            except discord.HTTPException:
                pass
        await self.store.remove(channel_id)
        return True

    # Keeping it at the bottom ---------------------------------------------------------

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        sticky = self.cache.get(message.channel.id)
        if sticky is None or sticky.paused or message.author.id == self.bot.user.id:
            return
        self.pending[message.channel.id] = time.monotonic()

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        if channel.id in self.cache:
            self.cache.pop(channel.id, None)
            await self.store.remove(channel.id)

    @tasks.loop(seconds=2)
    async def settle(self) -> None:
        now = time.monotonic()
        for channel_id, last in list(self.pending.items()):
            sticky = self.cache.get(channel_id)
            if sticky is None:
                self.pending.pop(channel_id, None)
                continue
            if now - last < self.bot.settings.get(sticky.guild_id, "sticky.delay"):
                continue
            self.pending.pop(channel_id, None)
            try:
                await self.repost(sticky)
            except Exception:
                log.exception("sticky repost failed")

    @settle.before_loop
    async def ready(self) -> None:
        await self.bot.wait_until_ready()

    # Commands -------------------------------------------------------------------------

    sticky = app_commands.Group(name="sticky", description="Messages that stay at the bottom of a channel", guild_only=True, default_permissions=discord.Permissions(manage_messages=True))

    @sticky.command(name="text", description="Stick a plain message to a channel")
    @app_commands.describe(channel="Defaults to this channel")
    @staff_only()
    async def text(self, interaction: discord.Interaction, channel: discord.TextChannel | None = None) -> None:
        target = channel or interaction.channel
        current = self.cache.get(target.id)

        async def save(i: discord.Interaction, values: dict[str, str]) -> None:
            await i.response.defer(ephemeral=True)
            error = await self.stick(target, "text", values["body"].strip(), i.user.id)
            if error:
                await fail(i, error)
                return
            await done(i, f"Stuck to {target.mention}. Remove it with `/sticky remove`.")

        body = current.body if current and current.kind == "text" else ""
        await ask(interaction, "Sticky message", [Text("body", "Message", value=body, style="long", max_length=1800, placeholder="Markdown works. Mentions will not ping anyone.")], save)

    @sticky.command(name="template", description="Stick a saved embed template to a channel")
    @app_commands.describe(name="A template saved from the embed builder", channel="Defaults to this channel")
    @staff_only()
    async def template(self, interaction: discord.Interaction, name: str, channel: discord.TextChannel | None = None) -> None:
        row = await self.bot.db.one("SELECT data FROM saved_messages WHERE guild_id = ? AND name = ?", (interaction.guild_id, name.lower()))
        if row is None:
            await fail(interaction, f"There is no template called `{name[:40]}`. Build one with `/embed create` and press Save.")
            return
        target = channel or interaction.channel
        await interaction.response.defer(ephemeral=True)
        error = await self.stick(target, "doc", row["data"], interaction.user.id)
        await (fail(interaction, error) if error else done(interaction, f"Stuck to {target.mention}."))

    @template.autocomplete("name")
    async def complete_template(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        rows = await self.bot.db.all("SELECT name FROM saved_messages WHERE guild_id = ? ORDER BY name", (interaction.guild_id,))
        return [app_commands.Choice(name=r["name"], value=r["name"]) for r in rows if current.lower() in r["name"]][:25]

    @sticky.command(name="remove", description="Unstick the message in a channel")
    @app_commands.describe(channel="Defaults to this channel")
    @staff_only()
    async def remove(self, interaction: discord.Interaction, channel: discord.TextChannel | None = None) -> None:
        target = channel or interaction.channel
        if await self.unstick(target.id):
            await done(interaction, f"Unstuck {target.mention}. The message was deleted.")
        else:
            await fail(interaction, f"There is no sticky message in {target.mention}.")

    async def toggle(self, interaction: discord.Interaction, channel, paused: bool) -> None:
        target = channel or interaction.channel
        sticky = self.cache.get(target.id)
        if sticky is None:
            await fail(interaction, f"There is no sticky message in {target.mention}.")
            return
        sticky.paused = paused
        await self.store.set_paused(target.id, paused)
        if not paused:
            self.pending[target.id] = 0.0
        await done(interaction, f"Sticky message in {target.mention} {'paused. It stays where it is.' if paused else 'resumed.'}")

    @sticky.command(name="pause", description="Stop moving the message but keep it")
    @staff_only()
    async def pause(self, interaction: discord.Interaction, channel: discord.TextChannel | None = None) -> None:
        await self.toggle(interaction, channel, True)

    @sticky.command(name="resume", description="Start moving the message again")
    @staff_only()
    async def resume(self, interaction: discord.Interaction, channel: discord.TextChannel | None = None) -> None:
        await self.toggle(interaction, channel, False)

    @sticky.command(name="refresh", description="Move the message to the bottom now")
    @staff_only()
    async def refresh(self, interaction: discord.Interaction, channel: discord.TextChannel | None = None) -> None:
        target = channel or interaction.channel
        sticky = self.cache.get(target.id)
        if sticky is None:
            await fail(interaction, f"There is no sticky message in {target.mention}.")
            return
        await interaction.response.defer(ephemeral=True)
        await self.repost(sticky)
        await done(interaction, "Moved to the bottom.")

    @sticky.command(name="list", description="Every sticky message on this server")
    @staff_only()
    async def show(self, interaction: discord.Interaction) -> None:
        items = await self.store.in_guild(interaction.guild_id)
        await send(interaction, sticky_list_card(items, MAX_PER_SERVER), ephemeral=True)


async def setup(bot) -> None:
    await bot.add_cog(Sticky(bot))
