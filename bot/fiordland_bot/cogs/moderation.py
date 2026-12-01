"""Moderation: warnings, timeouts, kicks, bans, cases, purge and channel controls."""

from __future__ import annotations

import logging


import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import theme
from ..cards import mod as cards
from ..checks import can_act_on, guild_only, is_staff, staff_only
from ..respond import defer, edit, fail, send
from ..services.moderation import ModerationError
from ..text import clip, parse_duration
from ..ui import forms
from ..ui.kit import Card, Field, fields, ok
from ..ui.persistent import action_button

log = logging.getLogger(__name__)

PER_PAGE = 6


def reason_option():
    return app_commands.describe(reason="Why this is happening. Members see it in the notice")


class Moderation(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.menus = [
            app_commands.ContextMenu(name="Moderation history", callback=self.history_menu, type=discord.AppCommandType.user),
            app_commands.ContextMenu(name="Report message", callback=self.report_menu, type=discord.AppCommandType.message),
        ]
        self.menus[0].default_permissions = discord.Permissions(moderate_members=True)

    async def cog_load(self) -> None:
        for menu in self.menus:
            self.bot.tree.add_command(menu)
        self.expire.start()

    async def cog_unload(self) -> None:
        for menu in self.menus:
            self.bot.tree.remove_command(menu.name, type=menu.type)
        self.expire.cancel()

    # Shared flow --------------------------------------------------------------------------------

    async def _moderate(self, interaction: discord.Interaction, action: str, target, reason: str | None, **kwargs) -> None:
        await defer(interaction, ephemeral=True)
        guild = interaction.guild
        problem = can_act_on(interaction.user, target, guild.me)
        if problem:
            await fail(interaction, problem)
            return
        try:
            result = await self.bot.moderation.act(guild, action, target, interaction.user, reason, **kwargs)
        except ModerationError as error:
            await fail(interaction, str(error))
            return
        duration = kwargs.get("duration")
        name = str(target) if hasattr(target, "name") else f"<@{target.id}>"
        text = cards.confirm_text(action, name, result.case.number, int(duration.total_seconds()) if duration else None, result.dm_sent)
        if result.escalation:
            text += f" That reached the warning limit, so case {result.escalation.number} was opened as well."
        await send(interaction, ok(text), ephemeral=True)

    # Actions --------------------------------------------------------------------------------------------

    @app_commands.command(description="Warn a member")
    @app_commands.default_permissions(moderate_members=True)
    @reason_option()
    @guild_only()
    @staff_only()
    async def warn(self, interaction: discord.Interaction, member: discord.Member, reason: str) -> None:
        await self._moderate(interaction, "warn", member, reason)

    @app_commands.command(description="Time a member out")
    @app_commands.describe(duration="For example 10m, 2h or 1d. Empty uses the server default")
    @app_commands.default_permissions(moderate_members=True)
    @reason_option()
    @guild_only()
    @staff_only()
    async def timeout(self, interaction: discord.Interaction, member: discord.Member, duration: str | None = None, reason: str | None = None) -> None:
        length = None
        if duration:
            length = parse_duration(duration)
            if length is None:
                await fail(interaction, "Give a length like `30m`, `2h` or `1d`.")
                return
        await self._moderate(interaction, "timeout", member, reason, duration=length)

    @app_commands.command(description="Remove a member's timeout")
    @app_commands.default_permissions(moderate_members=True)
    @reason_option()
    @guild_only()
    @staff_only()
    async def untimeout(self, interaction: discord.Interaction, member: discord.Member, reason: str | None = None) -> None:
        await self._moderate(interaction, "untimeout", member, reason)

    @app_commands.command(description="Kick a member")
    @app_commands.default_permissions(kick_members=True)
    @reason_option()
    @guild_only()
    @staff_only()
    async def kick(self, interaction: discord.Interaction, member: discord.Member, reason: str | None = None) -> None:
        await self._moderate(interaction, "kick", member, reason)

    @app_commands.command(description="Ban a member or user id, for good or for a while")
    @app_commands.describe(user="Member or user", duration="Leave empty for a permanent ban, or 7d, 12h and so on", delete_days="Days of their messages to remove")
    @app_commands.default_permissions(ban_members=True)
    @reason_option()
    @guild_only()
    @staff_only()
    async def ban(self, interaction: discord.Interaction, user: discord.User, reason: str | None = None, duration: str | None = None, delete_days: app_commands.Range[int, 0, 7] | None = None) -> None:
        length = None
        if duration:
            length = parse_duration(duration)
            if length is None:
                await fail(interaction, "Give a length like `7d` or `12h`, or leave it empty.")
                return
        member = interaction.guild.get_member(user.id)
        await self._moderate(interaction, "tempban" if length else "ban", member or user, reason, duration=length, delete_days=delete_days)

    @app_commands.command(description="Remove a ban")
    @app_commands.describe(user_id="The user id from the ban or the case")
    @app_commands.default_permissions(ban_members=True)
    @reason_option()
    @guild_only()
    @staff_only()
    async def unban(self, interaction: discord.Interaction, user_id: str, reason: str | None = None) -> None:
        if not user_id.strip().isdigit():
            await fail(interaction, "Give the numeric user id.")
            return
        await self._moderate(interaction, "unban", discord.Object(id=int(user_id)), reason)

    @app_commands.command(description="Ban and unban at once to remove recent messages")
    @app_commands.default_permissions(ban_members=True)
    @reason_option()
    @guild_only()
    @staff_only()
    async def softban(self, interaction: discord.Interaction, member: discord.Member, reason: str | None = None) -> None:
        await self._moderate(interaction, "softban", member, reason)

    @app_commands.command(description="Add a private note to a member's record")
    @app_commands.default_permissions(moderate_members=True)
    @guild_only()
    @staff_only()
    async def note(self, interaction: discord.Interaction, member: discord.User, note: str) -> None:
        case = await self.bot.cases.create(interaction.guild_id, member.id, interaction.user.id, "note", note)
        await self.bot.moderation._log(interaction.guild, case, member)
        await send(interaction, ok(f"Case {case.number}: note added for {member}."), ephemeral=True)

    @app_commands.command(description="Clear a member's active warnings")
    @app_commands.default_permissions(moderate_members=True)
    @guild_only()
    @staff_only()
    async def clearwarnings(self, interaction: discord.Interaction, member: discord.User) -> None:
        cleared = await self.bot.cases.clear_warnings(interaction.guild_id, member.id)
        await send(interaction, ok(f"Cleared {cleared} active warning{'s' if cleared != 1 else ''} for {member}. The cases stay on record."), ephemeral=True)

    # Records -------------------------------------------------------------------------------------------------

    async def history_card(self, guild: discord.Guild, user_id: int, page: int) -> Card:
        user = guild.get_member(user_id) or self.bot.get_user(user_id)
        name = str(user) if user else f"user {user_id}"
        cases = await self.bot.cases.for_user(guild.id, user_id, limit=PER_PAGE, offset=page * PER_PAGE)
        total = await self.bot.cases.count_for_user(guild.id, user_id)
        warnings = await self.bot.cases.active_warnings(guild.id, user_id)
        return cards.history_card(name, user_id, cases, total=total, active_warnings=warnings, avatar=user.display_avatar.url if user else None, page=page, per_page=PER_PAGE)

    @app_commands.command(description="A member's moderation history")
    @app_commands.default_permissions(moderate_members=True)
    @guild_only()
    @staff_only()
    async def cases(self, interaction: discord.Interaction, member: discord.User) -> None:
        await send(interaction, await self.history_card(interaction.guild, member.id, 0), ephemeral=True)

    @app_commands.command(description="Show one case")
    @app_commands.default_permissions(moderate_members=True)
    @guild_only()
    @staff_only()
    async def case(self, interaction: discord.Interaction, number: int) -> None:
        case = await self.bot.cases.get(interaction.guild_id, number)
        if case is None:
            await fail(interaction, f"There is no case {number}.")
            return
        await send(interaction, self._case_view(interaction.guild, case), ephemeral=True)

    def _case_view(self, guild: discord.Guild, case) -> Card:
        user = guild.get_member(case.user_id) or self.bot.get_user(case.user_id)
        moderator = guild.get_member(case.moderator_id)
        return cards.case_card(
            case, member=str(user) if user else f"<@{case.user_id}>", member_id=case.user_id,
            moderator=str(moderator) if moderator else f"<@{case.moderator_id}>", avatar=user.display_avatar.url if user else None,
        )

    async def history_menu(self, interaction: discord.Interaction, member: discord.Member) -> None:
        if not interaction.guild or not is_staff(self.bot, interaction.user):
            await fail(interaction, "Only staff can use that.")
            return
        await send(interaction, await self.history_card(interaction.guild, member.id, 0), ephemeral=True)

    # Buttons on case cards ------------------------------------------------------------------------------------------

    async def _staff(self, interaction: discord.Interaction) -> bool:
        if interaction.guild and isinstance(interaction.user, discord.Member) and is_staff(self.bot, interaction.user):
            return True
        await fail(interaction, "Only staff can use that.")
        return False

    async def on_noop(self, interaction: discord.Interaction, arg: str) -> None:
        await interaction.response.defer()

    async def on_history(self, interaction: discord.Interaction, arg: str) -> None:
        if not await self._staff(interaction):
            return
        user_id, page = arg.split(".")
        card = await self.history_card(interaction.guild, int(user_id), int(page))
        if interaction.message and interaction.message.flags.ephemeral:
            await edit(interaction, card)
        else:
            await send(interaction, card, ephemeral=True)

    async def on_case_edit(self, interaction: discord.Interaction, arg: str) -> None:
        if not await self._staff(interaction):
            return
        number = int(arg)
        case = await self.bot.cases.get(interaction.guild_id, number)
        if case is None:
            await fail(interaction, "That case no longer exists.")
            return

        async def submit(modal: discord.Interaction, values: dict[str, str]) -> None:
            await self.bot.cases.set_reason(modal.guild_id, number, values["reason"].strip())
            fresh = await self.bot.cases.get(modal.guild_id, number)
            if modal.message is not None and not modal.message.flags.ephemeral:
                await edit(modal, self._case_view(modal.guild, fresh))
            else:
                await send(modal, ok(f"Reason for case {number} updated."), ephemeral=True)

        await forms.ask(interaction, f"Edit reason for case {number}", [forms.Text("reason", "Reason", value=case.reason or "", style="long", max_length=900)], submit)

    # Cleanup and channel controls ---------------------------------------------------------------------------------------

    @app_commands.command(description="Delete recent messages")
    @app_commands.describe(amount="How many recent messages to look at", member="Only this member", contains="Only messages containing this text", bots="Only messages from bots")
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.checks.bot_has_permissions(manage_messages=True, read_message_history=True)
    @guild_only()
    @staff_only()
    async def purge(self, interaction: discord.Interaction, amount: app_commands.Range[int, 1, 200], member: discord.User | None = None, contains: str | None = None, bots: bool = False) -> None:
        await defer(interaction, ephemeral=True)

        def check(message: discord.Message) -> bool:
            if message.pinned:
                return False
            if member and message.author.id != member.id:
                return False
            if bots and not message.author.bot:
                return False
            return not (contains and contains.lower() not in message.content.lower())

        deleted = await interaction.channel.purge(limit=amount, check=check, bulk=True, reason=f"Purge by {interaction.user}")
        await send(interaction, ok(f"Deleted {len(deleted)} message{'s' if len(deleted) != 1 else ''}. Pinned messages are never removed."), ephemeral=True)

    @app_commands.command(description="Set a channel's slowmode")
    @app_commands.describe(seconds="0 turns slowmode off")
    @app_commands.default_permissions(manage_channels=True)
    @app_commands.checks.bot_has_permissions(manage_channels=True)
    @guild_only()
    @staff_only()
    async def slowmode(self, interaction: discord.Interaction, seconds: app_commands.Range[int, 0, 21600], channel: discord.TextChannel | None = None) -> None:
        target = channel or interaction.channel
        await target.edit(slowmode_delay=seconds, reason=f"Slowmode by {interaction.user}")
        await send(interaction, ok(f"Slowmode in {target.mention} is {'off' if not seconds else f'{seconds} seconds'}."), ephemeral=True)

    async def _set_lock(self, interaction: discord.Interaction, channel, locked: bool) -> None:
        target = channel or interaction.channel
        everyone = interaction.guild.default_role
        overwrite = target.overwrites_for(everyone)
        overwrite.send_messages = False if locked else None
        overwrite.send_messages_in_threads = False if locked else None
        await target.set_permissions(everyone, overwrite=overwrite, reason=f"{'Lock' if locked else 'Unlock'} by {interaction.user}")
        await send(interaction, ok(f"{target.mention} is {'locked' if locked else 'unlocked'}."), ephemeral=True)
        notice = Card(description=("This channel is locked by staff. You cannot send messages for now." if locked else "This channel is open again."), accent=theme.WARN if locked else theme.OK)
        try:
            await target.send(view=notice)
        except discord.HTTPException:
            pass

    @app_commands.command(description="Stop everyone from sending messages in a channel")
    @app_commands.default_permissions(manage_channels=True)
    @app_commands.checks.bot_has_permissions(manage_channels=True)
    @guild_only()
    @staff_only()
    async def lock(self, interaction: discord.Interaction, channel: discord.TextChannel | None = None) -> None:
        await self._set_lock(interaction, channel, True)

    @app_commands.command(description="Let everyone send messages in a channel again")
    @app_commands.default_permissions(manage_channels=True)
    @app_commands.checks.bot_has_permissions(manage_channels=True)
    @guild_only()
    @staff_only()
    async def unlock(self, interaction: discord.Interaction, channel: discord.TextChannel | None = None) -> None:
        await self._set_lock(interaction, channel, False)

    # Reports --------------------------------------------------------------------------------------------------------------------------------------

    @app_commands.checks.cooldown(1, 30, key=lambda i: (i.guild_id, i.user.id))
    async def report_menu(self, interaction: discord.Interaction, message: discord.Message) -> None:
        guild = interaction.guild
        channel_id = self.bot.settings.get(guild.id, "mod.report_channel") if guild else None
        channel = guild.get_channel(channel_id) if channel_id else None
        if channel is None:
            await fail(interaction, "This server has not set up reports yet.")
            return
        if message.author.id == interaction.user.id:
            await fail(interaction, "You cannot report your own message.")
            return
        key = f"{message.channel.id}.{message.id}.{message.author.id}"
        card = Card(
            title="Message reported",
            accent=theme.WARN,
            thumbnail=message.author.display_avatar.url,
            blocks=[
                *fields([("Author", f"{message.author} (<@{message.author.id}>)"), ("Channel", message.channel.mention), ("Reported by", str(interaction.user))]),
                Field("Message", "\n".join("> " + line for line in clip(message.content or "No text", 700).splitlines())),
                f"[Jump to message]({message.jump_url})",
            ],
            footer=f"Message {message.id}",
            actions=[
                action_button("Delete message", "moderation", "report_delete", key, icon="trash", style=discord.ButtonStyle.danger),
                action_button("Warn author", "moderation", "report_warn", key, icon="warn"),
                action_button("Dismiss", "moderation", "report_dismiss", key, icon="check"),
            ],
        )
        await channel.send(view=card)
        await send(interaction, ok("Reported. Staff will take a look."), ephemeral=True)

    async def _resolve_report(self, interaction: discord.Interaction, arg: str, outcome: str) -> None:
        card = Card(description=f"{outcome} by {interaction.user.mention}.", accent=theme.MUTED)
        await edit(interaction, card)

    async def on_report_dismiss(self, interaction: discord.Interaction, arg: str) -> None:
        if await self._staff(interaction):
            await self._resolve_report(interaction, arg, "Dismissed")

    async def on_report_delete(self, interaction: discord.Interaction, arg: str) -> None:
        if not await self._staff(interaction):
            return
        channel_id, message_id, _ = (int(x) for x in arg.split("."))
        channel = interaction.guild.get_channel(channel_id)
        try:
            await (await channel.fetch_message(message_id)).delete()
        except (discord.HTTPException, AttributeError):
            pass
        await self._resolve_report(interaction, arg, "Message deleted")

    async def on_report_warn(self, interaction: discord.Interaction, arg: str) -> None:
        if not await self._staff(interaction):
            return
        _, _, author_id = (int(x) for x in arg.split("."))
        member = interaction.guild.get_member(author_id)
        if member is None:
            await fail(interaction, "That member is not in the server any more.")
            return
        problem = can_act_on(interaction.user, member, interaction.guild.me)
        if problem:
            await fail(interaction, problem)
            return
        try:
            await self.bot.moderation.act(interaction.guild, "warn", member, interaction.user, "Reported message")
        except ModerationError as error:
            await fail(interaction, str(error))
            return
        await self._resolve_report(interaction, arg, "Author warned")

    # Expiry ---------------------------------------------------------------------------------------------------------------------------------------------

    @tasks.loop(seconds=60)
    async def expire(self) -> None:
        try:
            await self.bot.moderation.expire_due()
        except Exception:
            log.exception("expiring cases failed")

    @expire.before_loop
    async def wait_ready(self) -> None:
        await self.bot.wait_until_ready()


async def setup(bot) -> None:
    await bot.add_cog(Moderation(bot))
