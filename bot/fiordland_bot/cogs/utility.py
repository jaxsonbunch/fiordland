"""Everyday commands: info, tags and polls."""

from __future__ import annotations

import json
import logging
import platform
import re
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from ..cards import utility as cards
from ..checks import guild_only, is_staff, staff_only
from ..respond import defer, done, edit, fail, send
from ..text import clip, format_duration, parse_duration
from ..ui.forms import Text, ask

log = logging.getLogger(__name__)

TAG_NAME = re.compile(r"^[a-z0-9_-]{1,32}$")
FLAG_NAMES = {
    "staff": "Discord staff",
    "partner": "Partner",
    "hypesquad": "HypeSquad",
    "bug_hunter": "Bug hunter",
    "verified_bot_developer": "Bot developer",
    "active_developer": "Active developer",
    "early_supporter": "Early supporter",
}


def private_option():
    return app_commands.describe(private="Only show the answer to you")


class Utility(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.started = time.time()

    async def cog_load(self) -> None:
        self.close_polls.start()

    async def cog_unload(self) -> None:
        self.close_polls.cancel()

    # Information ----------------------------------------------------------------------

    @app_commands.command(description="About the bot")
    @private_option()
    async def botinfo(self, interaction: discord.Interaction, private: bool = False) -> None:
        card = cards.bot_card(
            servers=len(self.bot.guilds),
            members=sum(g.member_count or 0 for g in self.bot.guilds),
            uptime=format_duration(time.time() - self.started),
            commands=len(self.bot.tree.get_commands()),
            python=platform.python_version(),
            library=discord.__version__,
            version="2.0",
        )
        await send(interaction, card, ephemeral=private)

    @app_commands.command(description="Information about a member")
    @app_commands.describe(member="Defaults to you")
    @private_option()
    @guild_only()
    async def userinfo(self, interaction: discord.Interaction, member: discord.Member | None = None, private: bool = False) -> None:
        member = member or interaction.user
        await defer(interaction, ephemeral=private)
        banner = None
        try:
            full = await self.bot.fetch_user(member.id)
            banner = full.banner.url if full.banner else None
        except discord.HTTPException:
            pass
        flags = [FLAG_NAMES[name] for name, on in member.public_flags if on and name in FLAG_NAMES]
        await send(interaction, cards.user_card(member, banner=banner, badges=flags), ephemeral=private)

    @app_commands.command(description="Information about this server")
    @private_option()
    @guild_only()
    async def serverinfo(self, interaction: discord.Interaction, private: bool = False) -> None:
        guild = interaction.guild
        bots = sum(1 for m in guild.members if m.bot)
        humans = (guild.member_count or len(guild.members)) - bots
        await send(interaction, cards.server_card(guild, humans=humans, bots=bots), ephemeral=private)

    # Tags -----------------------------------------------------------------------------

    tag = app_commands.Group(name="tag", description="Saved answers for common questions", guild_only=True)

    async def tag_names(self, guild_id: int) -> list[str]:
        return [r["name"] for r in await self.bot.db.all("SELECT name FROM tags WHERE guild_id = ? ORDER BY name", (guild_id,))]

    async def complete_tags(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        names = await self.tag_names(interaction.guild_id)
        return [app_commands.Choice(name=n, value=n) for n in names if current.lower() in n][:25]

    @tag.command(name="show", description="Post a tag")
    @app_commands.describe(name="Tag name", private="Only show it to you")
    @app_commands.autocomplete(name=complete_tags)
    async def tag_show(self, interaction: discord.Interaction, name: str, private: bool = False) -> None:
        row = await self.bot.db.one("SELECT content FROM tags WHERE guild_id = ? AND name = ?", (interaction.guild_id, name.lower()))
        if row is None:
            await fail(interaction, f"There is no tag called `{clip(name, 40)}`.")
            return
        await self.bot.db.execute("UPDATE tags SET uses = uses + 1 WHERE guild_id = ? AND name = ?", (interaction.guild_id, name.lower()))
        await send(interaction, cards.tag_card(name, row["content"]), ephemeral=private)

    @tag.command(name="list", description="All tags")
    async def tag_list(self, interaction: discord.Interaction) -> None:
        await send(interaction, cards.tag_list_card(await self.tag_names(interaction.guild_id)), ephemeral=True)

    @tag.command(name="info", description="Who made a tag and how often it is used")
    @app_commands.autocomplete(name=complete_tags)
    async def tag_info(self, interaction: discord.Interaction, name: str) -> None:
        row = await self.bot.db.one("SELECT * FROM tags WHERE guild_id = ? AND name = ?", (interaction.guild_id, name.lower()))
        if row is None:
            await fail(interaction, f"There is no tag called `{clip(name, 40)}`.")
            return
        card = cards.tag_info_card(row["name"], f"<@{row['author_id']}>", row["uses"], row["created_at"], len(row["content"]))
        await send(interaction, card, ephemeral=True)

    @tag.command(name="create", description="Add a tag")
    @staff_only()
    async def tag_create(self, interaction: discord.Interaction, name: str) -> None:
        name = name.lower().strip()
        if not TAG_NAME.match(name):
            await fail(interaction, "Tag names use lowercase letters, numbers, dashes and underscores, up to 32 characters.")
            return
        if await self.bot.db.scalar("SELECT 1 FROM tags WHERE guild_id = ? AND name = ?", (interaction.guild_id, name)):
            await fail(interaction, f"A tag called `{name}` already exists. Use `/tag edit`.")
            return

        async def save(i: discord.Interaction, values: dict[str, str]) -> None:
            await self.bot.db.execute(
                "INSERT INTO tags (guild_id, name, content, author_id, created_at) VALUES (?, ?, ?, ?, ?)",
                (i.guild_id, name, values["content"], i.user.id, int(time.time())),
            )
            await done(i, f"Tag `{name}` created.")

        await ask(interaction, f"New tag: {name}", [Text("content", "Content", style="long", max_length=1800)], save)

    @tag.command(name="edit", description="Change a tag")
    @app_commands.autocomplete(name=complete_tags)
    @staff_only()
    async def tag_edit(self, interaction: discord.Interaction, name: str) -> None:
        row = await self.bot.db.one("SELECT content FROM tags WHERE guild_id = ? AND name = ?", (interaction.guild_id, name.lower()))
        if row is None:
            await fail(interaction, f"There is no tag called `{clip(name, 40)}`.")
            return

        async def save(i: discord.Interaction, values: dict[str, str]) -> None:
            await self.bot.db.execute("UPDATE tags SET content = ? WHERE guild_id = ? AND name = ?", (values["content"], i.guild_id, name.lower()))
            await done(i, f"Tag `{name.lower()}` updated.")

        await ask(interaction, f"Edit tag: {name.lower()}", [Text("content", "Content", value=row["content"], style="long", max_length=1800)], save)

    @tag.command(name="delete", description="Remove a tag")
    @app_commands.autocomplete(name=complete_tags)
    @staff_only()
    async def tag_delete(self, interaction: discord.Interaction, name: str) -> None:
        count = await self.bot.db.scalar("SELECT COUNT(*) FROM tags WHERE guild_id = ? AND name = ?", (interaction.guild_id, name.lower()), default=0)
        if not count:
            await fail(interaction, f"There is no tag called `{clip(name, 40)}`.")
            return
        await self.bot.db.execute("DELETE FROM tags WHERE guild_id = ? AND name = ?", (interaction.guild_id, name.lower()))
        await done(interaction, f"Tag `{name.lower()}` deleted.")

    # Polls ----------------------------------------------------------------------------

    poll = app_commands.Group(name="poll", description="Polls", guild_only=True)

    async def poll_view(self, poll_id: int) -> tuple[discord.ui.LayoutView, bool] | None:
        row = await self.bot.db.one("SELECT * FROM polls WHERE id = ?", (poll_id,))
        if row is None:
            return None
        options = json.loads(row["options"])
        counts = [0] * len(options)
        for vote in await self.bot.db.all("SELECT option, COUNT(*) AS n FROM poll_votes WHERE poll_id = ? GROUP BY option", (poll_id,)):
            counts[vote["option"]] = vote["n"]
        author = f"<@{row['author_id']}>"
        card = cards.poll_card(poll_id, row["question"], options, counts, closed=bool(row["closed"]), multi=bool(row["multi"]), ends_at=row["ends_at"], author=author)
        return card, bool(row["closed"])

    @poll.command(name="create", description="Start a poll")
    @app_commands.describe(question="What to ask", options="Two to five choices separated by commas", duration="For example 1d or 6h, leave empty to keep it open", multiple="Let people pick more than one")
    async def poll_create(self, interaction: discord.Interaction, question: app_commands.Range[str, 3, 200], options: str, duration: str | None = None, multiple: bool = False) -> None:
        choices = [o.strip() for o in options.split(",") if o.strip()]
        if not 2 <= len(choices) <= 5:
            await fail(interaction, "Give between two and five options, separated by commas.")
            return
        ends = None
        if duration:
            delta = parse_duration(duration)
            if delta is None or delta.total_seconds() < 60:
                await fail(interaction, "Use a duration like `6h` or `2d`, at least a minute.")
                return
            ends = int(time.time() + delta.total_seconds())
        poll_id = await self.bot.db.execute(
            "INSERT INTO polls (guild_id, channel_id, author_id, question, options, multi, ends_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (interaction.guild_id, interaction.channel_id, interaction.user.id, question, json.dumps(choices), int(multiple), ends),
        )
        view, _ = await self.poll_view(poll_id)
        await send(interaction, view, ephemeral=False)
        message = await interaction.original_response()
        await self.bot.db.execute("UPDATE polls SET message_id = ? WHERE id = ?", (message.id, poll_id))

    async def on_vote(self, interaction: discord.Interaction, arg: str) -> None:
        poll_id, index = (int(x) for x in arg.split("."))
        row = await self.bot.db.one("SELECT multi, closed FROM polls WHERE id = ?", (poll_id,))
        if row is None or row["closed"]:
            await fail(interaction, "That poll is closed.")
            return
        mine = {r["option"] for r in await self.bot.db.all("SELECT option FROM poll_votes WHERE poll_id = ? AND user_id = ?", (poll_id, interaction.user.id))}
        if index in mine:
            await self.bot.db.execute("DELETE FROM poll_votes WHERE poll_id = ? AND user_id = ? AND option = ?", (poll_id, interaction.user.id, index))
        else:
            if not row["multi"]:
                await self.bot.db.execute("DELETE FROM poll_votes WHERE poll_id = ? AND user_id = ?", (poll_id, interaction.user.id))
            await self.bot.db.execute("INSERT INTO poll_votes (poll_id, user_id, option) VALUES (?, ?, ?)", (poll_id, interaction.user.id, index))
        view, _ = await self.poll_view(poll_id)
        await edit(interaction, view)

    async def on_end(self, interaction: discord.Interaction, arg: str) -> None:
        poll_id = int(arg)
        row = await self.bot.db.one("SELECT author_id FROM polls WHERE id = ?", (poll_id,))
        if row is None:
            await fail(interaction, "That poll no longer exists.")
            return
        if interaction.user.id != row["author_id"] and not is_staff(self.bot, interaction.user):
            await fail(interaction, "Only the person who started the poll or staff can end it.")
            return
        await self.bot.db.execute("UPDATE polls SET closed = 1 WHERE id = ?", (poll_id,))
        view, _ = await self.poll_view(poll_id)
        await edit(interaction, view)

    @tasks.loop(seconds=60)
    async def close_polls(self) -> None:
        rows = await self.bot.db.all("SELECT id, channel_id, message_id FROM polls WHERE closed = 0 AND ends_at IS NOT NULL AND ends_at <= ?", (int(time.time()),))
        for row in rows:
            await self.bot.db.execute("UPDATE polls SET closed = 1 WHERE id = ?", (row["id"],))
            channel = self.bot.get_channel(row["channel_id"])
            if channel is None or not row["message_id"]:
                continue
            try:
                message = channel.get_partial_message(row["message_id"])
                view, _ = await self.poll_view(row["id"])
                await message.edit(view=view)
            except discord.HTTPException:
                pass

    @close_polls.before_loop
    async def polls_ready(self) -> None:
        await self.bot.wait_until_ready()

async def setup(bot) -> None:
    await bot.add_cog(Utility(bot))
