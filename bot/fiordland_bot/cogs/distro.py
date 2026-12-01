"""Fiordland specific commands: ISO, packages, install help, FAQ, releases and status."""

from __future__ import annotations

import logging
import os
import sys
import time
from pathlib import Path

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import theme
from ..cards import distro as cards

from ..respond import NO_MENTIONS, defer, fail, send
from ..state import load_state, save_state
from ..ui import kit

# core.py sits next to the package and keeps the file and parsing helpers the
# original bot had, with their tests.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import core  # noqa: E402

log = logging.getLogger(__name__)
def private_option():
    """A fresh decorator each time, because describe() keeps state on the decorator."""
    return app_commands.describe(private="Only show the answer to you")


class Distro(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.status_index = 0

    async def cog_load(self) -> None:
        self.releases.start()
        self.rotate.start()

    async def cog_unload(self) -> None:
        self.releases.cancel()
        self.rotate.cancel()

    # Information commands ---------------------------------------------------------

    @app_commands.command(description="Search the Fiordland and Arch repos")
    @app_commands.describe(name="Package name")
    @private_option()
    async def pkg(self, interaction: discord.Interaction, name: str, private: bool = False) -> None:
        query = core.clean_query(name)
        if not query:
            await fail(interaction, "Use a package name such as `firefox`.")
            return
        await defer(interaction, ephemeral=private)
        hits: list[cards.PackageHit] = []
        try:
            hits += [cards.PackageHit("fiordland", r["name"], r["version"], r["desc"]) for r in core.search_repo(query)]
        except (OSError, ValueError):
            pass
        try:
            for r in core.parse_arch(await self.bot.fetch_json(core.arch_url(query)), 5):
                hits.append(cards.PackageHit(r["repo"], r["name"], r["version"], r["desc"], f"https://archlinux.org/packages/{r['repo']}/x86_64/{r['name']}/"))
        except (aiohttp.ClientError, ValueError):
            pass
        if not hits:
            await send(interaction, cards.nothing_found(query, suggest="`/aur`"), ephemeral=private)
            return
        await send(interaction, cards.package_card(query, hits), ephemeral=private)

    @app_commands.command(description="Search the AUR")
    @app_commands.describe(name="Package name")
    @private_option()
    async def aur(self, interaction: discord.Interaction, name: str, private: bool = False) -> None:
        query = core.clean_query(name)
        if not query:
            await fail(interaction, "Use a package name such as `spotify`.")
            return
        await defer(interaction, ephemeral=private)
        try:
            rows = core.parse_aur(await self.bot.fetch_json(core.aur_url(query)), 5)
        except (aiohttp.ClientError, ValueError):
            await send(interaction, kit.error("The AUR did not answer. Try again shortly."), ephemeral=True)
            return
        if not rows:
            await send(interaction, cards.nothing_found(query), ephemeral=private)
            return
        hits = [cards.PackageHit("aur", r["name"], r["version"], r["desc"], f"https://aur.archlinux.org/packages/{r['name']}") for r in rows]
        await send(interaction, cards.package_card(query, hits), ephemeral=private)

    @app_commands.command(description="Check the site, repo and ISO")
    @private_option()
    async def status(self, interaction: discord.Interaction, private: bool = False) -> None:
        await defer(interaction, ephemeral=private)
        rows: list[tuple[str, bool, str]] = []
        try:
            info = core.iso_info()
            rows.append(("ISO", True, f"{info['date']}, {info['size']}"))
        except (OSError, ValueError, KeyError):
            rows.append(("ISO", False, "latest.json missing"))
        try:
            count = len(core.repo_rows())
            age = max(0, int(time.time() - core.REPO_DB.stat().st_mtime))
            rows.append(("Package repo", True, f"{count} packages, updated {age // 3600}h ago"))
        except (OSError, ValueError):
            rows.append(("Package repo", False, "database not readable"))
        started = time.monotonic()
        try:
            async with self.bot.http_session.head(core.SITE) as response:
                rows.append(("Website", response.status < 400, f"{(time.monotonic() - started) * 1000:.0f} ms"))
        except aiohttp.ClientError:
            rows.append(("Website", False, "not reachable"))
        await send(interaction, cards.status_card(rows), ephemeral=private)

    # Support threads --------------------------------------------------------------------

    @app_commands.command(description="Mark this support thread as solved")
    async def solved(self, interaction: discord.Interaction) -> None:
        thread = interaction.channel
        if not isinstance(thread, discord.Thread):
            await fail(interaction, "Use this inside a support thread.")
            return
        allowed = thread.owner_id == interaction.user.id or interaction.permissions.manage_threads
        if not allowed:
            await fail(interaction, "Only the thread author or a moderator can do that.")
            return
        await send(interaction, kit.ok("Marked as solved. Reply here to reopen it."), ephemeral=False)
        changes: dict = {"archived": True}
        tag_name = self.bot.settings.get(interaction.guild_id, "support.solved_tag").lower()
        if isinstance(thread.parent, discord.ForumChannel):
            tag = discord.utils.find(lambda t: t.name.lower() == tag_name, thread.parent.available_tags)
            tags = list(thread.applied_tags)
            if tag and tag not in tags:
                tags.append(tag)
            changes["applied_tags"] = tags[:5]
        elif not thread.name.startswith("[Solved]"):
            changes["name"] = f"[Solved] {thread.name}"[:100]
        try:
            await thread.edit(**changes)
        except discord.HTTPException:
            pass

    @commands.Cog.listener()
    async def on_thread_create(self, thread: discord.Thread) -> None:
        """Reply to new help threads with the checklist."""
        guild = thread.guild
        if self.bot.settings.get(guild.id, "support.channel") != thread.parent_id:
            return
        if not self.bot.settings.get(guild.id, "support.post_template"):
            return
        try:
            await thread.send(view=cards.help_card(), allowed_mentions=NO_MENTIONS)
        except discord.HTTPException:
            pass

    # Release announcements -------------------------------------------------------------------

    @tasks.loop(minutes=10)
    async def releases(self) -> None:
        try:
            data = await self.bot.fetch_json(f"https://api.github.com/repos/{core.REPO}/releases/latest")
        except aiohttp.ClientResponseError as error:
            if error.status == 404:
                state = load_state()
                if "release" not in state:
                    state["release"] = 0
                    save_state(state)
            return
        except (aiohttp.ClientError, ValueError):
            return
        fields = core.release_embed_fields(data)
        state = load_state()
        if "release" not in state:
            state["release"] = fields["id"]
            save_state(state)
            return
        if state["release"] == fields["id"]:
            return
        state["release"] = fields["id"]
        save_state(state)
        card = cards.release_card(fields["title"], fields["description"], fields["url"], data.get("tag_name"))
        for guild in self.bot.guilds:
            settings = self.bot.settings.guild(guild.id)
            if not settings["releases.enabled"]:
                continue
            channel = guild.get_channel(settings["releases.channel"]) if settings["releases.channel"] else discord.utils.get(guild.text_channels, name="announcements")
            if channel is None:
                continue
            role_id = settings["releases.ping_role"]
            role = guild.get_role(role_id) if role_id else None
            try:
                await channel.send(content=role.mention if role else None, view=card, allowed_mentions=discord.AllowedMentions(roles=[role]) if role else NO_MENTIONS)
            except (discord.HTTPException, TypeError):
                try:
                    await channel.send(view=card, allowed_mentions=NO_MENTIONS)
                except discord.HTTPException:
                    pass

    @releases.before_loop
    async def wait_ready(self) -> None:
        await self.bot.wait_until_ready()

    # Presence ---------------------------------------------------------------------------------

    @tasks.loop(minutes=3)
    async def rotate(self) -> None:
        state = load_state()
        items = core.status_items(state)
        save_state({**load_state(), "dl": state["dl"]})
        kind, text = items[self.status_index % len(items)]
        self.status_index += 1
        activity = discord.Activity(type=discord.ActivityType.watching if kind == "watching" else discord.ActivityType.playing, name=text)
        try:
            await self.bot.change_presence(activity=activity)
        except discord.HTTPException:
            pass

    @rotate.before_loop
    async def wait_ready_rotate(self) -> None:
        await self.bot.wait_until_ready()


async def setup(bot) -> None:
    await bot.add_cog(Distro(bot))
