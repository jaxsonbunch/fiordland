"""Community features: suggestions, starboard, self assignable roles and GitHub links."""

from __future__ import annotations

import logging
import re
import time

import discord
from discord import app_commands
from discord.ext import commands

from ..cards import community as cards
from ..checks import admin_only, guild_only, is_staff
from ..respond import done, edit, fail, send
from ..text import clip
from ..ui import kit
from ..ui.forms import Text, ask

log = logging.getLogger(__name__)

STAR = "\N{WHITE MEDIUM STAR}"
REF = re.compile(r"(?<![\w/`])(?:([\w.-]+/[\w.-]+))?#(\d{1,5})\b")
CACHE_SECONDS = 300


class Community(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.issue_cache: dict[tuple[str, int], tuple[float, dict | None]] = {}

    # Suggestions ----------------------------------------------------------------------

    async def suggestion_view(self, guild: discord.Guild, number: int, controls: bool = True):
        row = await self.bot.db.one("SELECT * FROM suggestions WHERE guild_id = ? AND number = ?", (guild.id, number))
        if row is None:
            return None
        votes = {r["vote"]: r["n"] for r in await self.bot.db.all("SELECT vote, COUNT(*) AS n FROM suggestion_votes WHERE suggestion_id = ? GROUP BY vote", (row["id"],))}
        anonymous = self.bot.settings.get(guild.id, "suggestions.anonymous")
        author = "Anonymous" if anonymous else f"<@{row['author_id']}>"
        member = guild.get_member(row["author_id"])
        decided = f"<@{row['decided_by']}>" if row["decided_by"] else None
        return cards.suggestion_card(number, row["content"], author, row["status"], votes.get(1, 0), votes.get(-1, 0), avatar=None if anonymous or member is None else member.display_avatar.url, decided_by=decided, reason=row["reason"], controls=controls, created_at=row["created_at"])

    @app_commands.command(description="Suggest a change for the server or for Fiordland")
    @app_commands.describe(idea="What you would like to see")
    @guild_only()
    async def suggest(self, interaction: discord.Interaction, idea: app_commands.Range[str, 10, 1500]) -> None:
        settings = self.bot.settings.guild(interaction.guild_id)
        channel = interaction.guild.get_channel(settings["suggestions.channel"] or 0)
        if not settings["suggestions.enabled"] or channel is None:
            await fail(interaction, "Suggestions are not set up on this server.")
            return
        number = (await self.bot.db.scalar("SELECT MAX(number) FROM suggestions WHERE guild_id = ?", (interaction.guild_id,), default=0)) + 1
        sid = await self.bot.db.execute(
            "INSERT INTO suggestions (guild_id, number, author_id, content, created_at) VALUES (?, ?, ?, ?, ?)",
            (interaction.guild_id, number, interaction.user.id, idea, int(time.time())),
        )
        view = await self.suggestion_view(interaction.guild, number)
        try:
            message = await channel.send(view=view)
        except discord.HTTPException:
            await self.bot.db.execute("DELETE FROM suggestions WHERE id = ?", (sid,))
            await fail(interaction, "I could not post in the suggestions channel.")
            return
        await self.bot.db.execute("UPDATE suggestions SET channel_id = ?, message_id = ? WHERE id = ?", (channel.id, message.id, sid))
        await done(interaction, f"Suggestion {number} posted in {channel.mention}.")

    async def on_sugvote(self, interaction: discord.Interaction, arg: str) -> None:
        number, way = arg.split(".")
        row = await self.bot.db.one("SELECT id, status FROM suggestions WHERE guild_id = ? AND number = ?", (interaction.guild_id, int(number)))
        if row is None or row["status"] != "open":
            await fail(interaction, "Voting on that suggestion is closed.")
            return
        value = 1 if way == "up" else -1
        current = await self.bot.db.scalar("SELECT vote FROM suggestion_votes WHERE suggestion_id = ? AND user_id = ?", (row["id"], interaction.user.id))
        if current == value:
            await self.bot.db.execute("DELETE FROM suggestion_votes WHERE suggestion_id = ? AND user_id = ?", (row["id"], interaction.user.id))
        else:
            await self.bot.db.execute("INSERT INTO suggestion_votes (suggestion_id, user_id, vote) VALUES (?, ?, ?) ON CONFLICT(suggestion_id, user_id) DO UPDATE SET vote = excluded.vote", (row["id"], interaction.user.id, value))
        await edit(interaction, await self.suggestion_view(interaction.guild, int(number)))

    async def on_sugdecide(self, interaction: discord.Interaction, arg: str) -> None:
        if not is_staff(self.bot, interaction.user):
            await fail(interaction, "Only staff can decide on suggestions.")
            return
        number, status = arg.split(".")

        async def save(i: discord.Interaction, values: dict[str, str]) -> None:
            await self.bot.db.execute(
                "UPDATE suggestions SET status = ?, decided_by = ?, reason = ? WHERE guild_id = ? AND number = ?",
                (status, i.user.id, values["reason"].strip() or None, i.guild_id, int(number)),
            )
            await edit(i, await self.suggestion_view(i.guild, int(number)))
            if self.bot.settings.get(i.guild_id, "suggestions.notify"):
                row = await self.bot.db.one("SELECT author_id FROM suggestions WHERE guild_id = ? AND number = ?", (i.guild_id, int(number)))
                member = i.guild.get_member(row["author_id"])
                if member is not None:
                    try:
                        await member.send(view=kit.info(f"Your suggestion {number} in {i.guild.name} was {status}." + (f" Reason: {clip(values['reason'], 300)}" if values["reason"].strip() else "")))
                    except discord.HTTPException:
                        pass

        await ask(interaction, f"{status.capitalize()} suggestion {number}", [Text("reason", "Reason, shown to everyone", style="long", required=False, max_length=500)], save)

    # Starboard ------------------------------------------------------------------------

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent) -> None:
        await self.starred(payload)

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent) -> None:
        await self.starred(payload)

    async def starred(self, payload: discord.RawReactionActionEvent) -> None:
        if payload.guild_id is None or str(payload.emoji) != STAR:
            return
        settings = self.bot.settings.guild(payload.guild_id)
        if not settings["starboard.enabled"] or payload.channel_id in settings["starboard.ignore_channels"]:
            return
        guild = self.bot.get_guild(payload.guild_id)
        board = guild.get_channel(settings["starboard.channel"] or 0) if guild else None
        source = guild.get_channel_or_thread(payload.channel_id) if guild else None
        if board is None or source is None or source.id == board.id:
            return
        try:
            message = await source.fetch_message(payload.message_id)
        except discord.HTTPException:
            return
        if message.author.bot and message.author.id == self.bot.user.id:
            return
        reaction = discord.utils.get(message.reactions, emoji=STAR)
        stars = reaction.count if reaction else 0
        if reaction and not settings["starboard.self_star"]:
            async for user in reaction.users():
                if user.id == message.author.id:
                    stars -= 1
                    break
        row = await self.bot.db.one("SELECT star_message_id FROM starboard WHERE guild_id = ? AND message_id = ?", (guild.id, message.id))
        if stars < settings["starboard.threshold"] and row is None:
            return
        image = next((a.url for a in message.attachments if (a.content_type or "").startswith("image/")), None)
        card = cards.starboard_card(stars, message.author, message.content, message.jump_url, image=image, channel=source.mention)
        if row and row["star_message_id"]:
            try:
                await board.get_partial_message(row["star_message_id"]).edit(view=card)
            except discord.HTTPException:
                pass
            await self.bot.db.execute("UPDATE starboard SET stars = ? WHERE guild_id = ? AND message_id = ?", (stars, guild.id, message.id))
            return
        try:
            sent = await board.send(view=card)
        except discord.HTTPException:
            return
        await self.bot.db.execute(
            "INSERT OR REPLACE INTO starboard (guild_id, message_id, channel_id, author_id, star_message_id, stars) VALUES (?, ?, ?, ?, ?, ?)",
            (guild.id, message.id, source.id, message.author.id, sent.id, stars),
        )

    # Self assignable roles ------------------------------------------------------------

    def role_options(self, guild: discord.Guild) -> list[discord.SelectOption]:
        roles = [r for rid in self.bot.settings.get(guild.id, "roles.self_assign") if (r := guild.get_role(rid))]
        return [discord.SelectOption(label=clip(r.name, 100), value=str(r.id)) for r in roles[:25]]

    rolemenu = app_commands.Group(name="rolemenu", description="Self assignable roles", guild_only=True)

    @rolemenu.command(name="post", description="Post a role menu in a channel")
    @app_commands.describe(title="Heading of the menu", description="Short text under the heading")
    @admin_only()
    async def post_menu(self, interaction: discord.Interaction, title: str = "Pick your roles", description: str = "Choose any that fit. Open the menu again to change them.", channel: discord.TextChannel | None = None) -> None:
        options = self.role_options(interaction.guild)
        if not options:
            await fail(interaction, "No roles are set yet. Add some under Roles in `/config`.")
            return
        target = channel or interaction.channel
        try:
            await target.send(view=cards.role_menu_card(title, description, options))
        except discord.HTTPException:
            await fail(interaction, f"I cannot post in {target.mention}.")
            return
        await done(interaction, f"Role menu posted in {target.mention}.")

    async def on_roles(self, interaction: discord.Interaction, arg: str) -> None:
        guild, member = interaction.guild, interaction.user
        allowed = {r.id: r for rid in self.bot.settings.get(guild.id, "roles.self_assign") if (r := guild.get_role(rid))}
        chosen = {int(v) for v in interaction.data.get("values", []) if int(v) in allowed}
        have = {r.id for r in member.roles}
        add = [allowed[i] for i in chosen - have]
        remove = [allowed[i] for i in set(allowed) - chosen if i in have]
        try:
            if add:
                await member.add_roles(*add, reason="Role menu")
            if remove:
                await member.remove_roles(*remove, reason="Role menu")
        except discord.HTTPException:
            await fail(interaction, "I could not change your roles. My role may sit below one of them.")
            return
        parts = []
        if add:
            parts.append("Added " + ", ".join(r.mention for r in add))
        if remove:
            parts.append("Removed " + ", ".join(r.mention for r in remove))
        await send(interaction, kit.ok(". ".join(parts) + "." if parts else "Nothing changed."), ephemeral=True)

    # GitHub links ---------------------------------------------------------------------

    def repos(self, guild_id: int) -> list[str]:
        return [r.strip() for r in self.bot.settings.get(guild_id, "github.repos").splitlines() if "/" in r]

    async def issue(self, repo: str, number: int) -> dict | None:
        key = (repo.lower(), number)
        cached = self.issue_cache.get(key)
        if cached and time.time() - cached[0] < CACHE_SECONDS:
            return cached[1]
        try:
            data = await self.bot.fetch_json(f"https://api.github.com/repos/{repo}/issues/{number}", headers={"Accept": "application/vnd.github+json"})
        except Exception:
            data = None
        if len(self.issue_cache) > 300:
            self.issue_cache.clear()
        self.issue_cache[key] = (time.time(), data)
        return data

    @commands.Cog.listener("on_message")
    async def autolink(self, message: discord.Message) -> None:
        if message.guild is None or message.author.bot or not self.bot.settings.get(message.guild.id, "github.autolink"):
            return
        repos = self.repos(message.guild.id)
        if not repos:
            return
        known = {r.lower() for r in repos}
        found: list[tuple[str, int]] = []
        for repo, number in REF.findall(message.content):
            target = repo or repos[0]
            if target.lower() in known and (target, int(number)) not in found:
                found.append((target, int(number)))
        for repo, number in found[:3]:
            data = await self.issue(repo, number)
            if data:
                await message.channel.send(view=cards.issue_card(repo, data), reference=message, mention_author=False)


async def setup(bot) -> None:
    await bot.add_cog(Community(bot))
