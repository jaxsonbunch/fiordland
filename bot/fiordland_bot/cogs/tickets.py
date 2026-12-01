"""Tickets: private channels for things only the maintainers can handle, with logs and transcripts."""

from __future__ import annotations

import asyncio
import io
import logging
import time

import discord
from discord import app_commands, ui
from discord.ext import commands, tasks

from ..cards import tickets as cards
from ..checks import admin_only, guild_only, is_admin, is_staff
from ..respond import defer, edit, fail, send
from ..services import tickets as svc
from ..text import now as utcnow
from ..ui import forms
from ..ui.kit import Card, button, fields, info, link, ok
from .config import Panel, register_extra

log = logging.getLogger(__name__)

CLOSE_DELAY = 10
TRANSCRIPT_LIMIT = 5000
TOUCH_INTERVAL = 60


class Tickets(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.store = svc.TicketStore(bot.db)
        self.channels: set[int] = set()
        self._touched: dict[int, float] = {}
        self._cooldowns: dict[tuple[int, int], float] = {}

    async def cog_load(self) -> None:
        self.channels = await self.store.all_open_channels()
        register_extra("tickets", "Edit categories", "list", self.edit_categories)
        register_extra("tickets", "Post panel", "ticket", self.post_panel_prompt)
        self.autoclose.start()

    async def cog_unload(self) -> None:
        self.autoclose.cancel()

    # Lookups -----------------------------------------------------------------------------------

    def categories(self, guild_id: int) -> list[dict]:
        return svc.valid_categories(self.bot.settings.get(guild_id, "tickets.categories"))

    def category(self, guild_id: int, category_id: str) -> dict:
        for item in self.categories(guild_id):
            if item["id"] == category_id:
                return item
        return {"id": category_id, "label": category_id.replace("-", " ").capitalize(), "questions": [], "notice": "", "private": False, "roles": []}

    def can_manage(self, member: discord.Member, ticket: svc.Ticket) -> bool:
        settings = self.bot.settings.guild(ticket.guild_id)
        roles = {r.id for r in member.roles}
        if is_admin(self.bot, member):
            return True
        if ticket.private:
            allowed = set(settings["tickets.security_roles"]) | set(self.category(ticket.guild_id, ticket.category).get("roles", []))
            return bool(roles & (allowed or set(settings["tickets.staff_roles"])))
        return bool(roles & (set(settings["tickets.staff_roles"]) | set(self.category(ticket.guild_id, ticket.category).get("roles", [])))) or is_staff(self.bot, member)

    async def _ticket_here(self, interaction: discord.Interaction) -> svc.Ticket | None:
        ticket = await self.store.by_channel(interaction.channel_id) if interaction.channel_id else None
        if ticket is None or ticket.status != "open":
            await fail(interaction, "Run this inside an open ticket.")
            return None
        return ticket

    async def _staff_ticket(self, interaction: discord.Interaction, arg: str) -> svc.Ticket | None:
        ticket = await self.store.by_id(int(arg))
        if ticket is None or ticket.status != "open":
            await fail(interaction, "That ticket is already closed.")
            return None
        if not isinstance(interaction.user, discord.Member) or not self.can_manage(interaction.user, ticket):
            await fail(interaction, "Only the ticket staff can do that.")
            return None
        return ticket

    # Panel ------------------------------------------------------------------------------------------

    ticket = app_commands.Group(name="ticket", description="Ticket tools", guild_only=True)

    @ticket.command(name="panel", description="Post the ticket panel in a channel")
    @app_commands.default_permissions(manage_guild=True)
    @admin_only()
    async def panel(self, interaction: discord.Interaction, channel: discord.TextChannel | None = None) -> None:
        await self.post_panel(interaction, channel or interaction.channel)

    async def post_panel(self, interaction: discord.Interaction, channel) -> None:
        guild = interaction.guild
        if not self.categories(guild.id):
            await fail(interaction, "There are no ticket categories. Add one in the config panel first.")
            return
        card = cards.panel_card(self.categories(guild.id), guild.name, guild.icon.url if guild.icon else None)
        try:
            await channel.send(view=card)
        except discord.HTTPException:
            await fail(interaction, f"I cannot post in {channel.mention}.")
            return
        await send(interaction, ok(f"Panel posted in {channel.mention}."), ephemeral=True)

    async def post_panel_prompt(self, interaction: discord.Interaction, panel: Panel) -> None:
        select = ui.ChannelSelect(placeholder="Channel for the panel", channel_types=[discord.ChannelType.text, discord.ChannelType.news])

        async def pick(chosen: discord.Interaction) -> None:
            await self.post_panel(chosen, chosen.guild.get_channel(select.values[0].id))

        select.callback = pick
        await edit(interaction, panel.card(title="Post the ticket panel", description="Pick the channel members will open tickets from.", actions=[select, panel.back_button(lambda: panel.module("tickets"))]))

    # Opening ------------------------------------------------------------------------------------------

    async def on_open(self, interaction: discord.Interaction, arg: str) -> None:
        guild, member = interaction.guild, interaction.user
        settings = self.bot.settings.guild(guild.id)
        values = interaction.data.get("values") or []
        category = next((c for c in self.categories(guild.id) if c["id"] == (values[0] if values else "")), None)
        if category is None:
            await fail(interaction, "That category no longer exists.")
            return
        if not settings["tickets.enabled"]:
            await fail(interaction, "Tickets are turned off right now.")
            return
        if len(await self.store.open_for(guild.id, member.id)) >= settings["tickets.max_open"]:
            await fail(interaction, f"You already have {settings['tickets.max_open']} open. Close one before opening another.")
            return
        wait = settings["tickets.cooldown"] - (time.time() - await self.store.last_opened(guild.id, member.id))
        if wait > 0:
            await fail(interaction, f"Wait {int(wait) + 1} more seconds before opening another ticket.")
            return
        questions = category.get("questions", [])[: svc.MAX_QUESTIONS]
        if not questions:
            await defer(interaction, ephemeral=True)
            await self.create(interaction, category, {})
            return

        async def submit(modal: discord.Interaction, answers: dict[str, str]) -> None:
            await defer(modal, ephemeral=True)
            await self.create(modal, category, answers)

        specs = [forms.Text(q["id"], q["label"], placeholder=q.get("placeholder", ""), style=q.get("style", "short"), required=q.get("required", True), max_length=900 if q.get("style") == "long" else 200) for q in questions]
        await forms.ask(interaction, category["label"], specs, submit)

    async def create(self, interaction: discord.Interaction, category: dict, answers: dict[str, str]) -> None:
        guild, member = interaction.guild, interaction.user
        settings = self.bot.settings.guild(guild.id)
        parent = guild.get_channel(settings["tickets.category"]) if settings["tickets.category"] else None
        if parent is None:
            await fail(interaction, "Tickets are not set up fully. Tell an admin there is no ticket category.")
            return
        private = bool(category.get("private"))
        plan = svc.plan_access(opener_id=member.id, staff_roles=settings["tickets.staff_roles"], security_roles=settings["tickets.security_roles"], category_roles=category.get("roles", []), private=private)
        base = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True, attach_files=True, embed_links=True)
        staff = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True, attach_files=True, embed_links=True, manage_messages=True)
        overwrites: dict = {guild.default_role: discord.PermissionOverwrite(view_channel=False), guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True, manage_messages=True, embed_links=True, attach_files=True, read_message_history=True), member: base}
        for role_id in plan["roles"]:
            role = guild.get_role(role_id)
            if role:
                overwrites[role] = staff
        number = await self.store.next_number(guild.id)
        name = svc.channel_name(settings["tickets.name_format"], category=category["id"], number=number, user=member.name)
        try:
            channel = await guild.create_text_channel(name, category=parent, overwrites=overwrites, topic=f"{category['label']} for {member} ({member.id})", reason=f"Ticket opened by {member}")
        except discord.HTTPException:
            await fail(interaction, "I could not create the channel. Tell an admin to check my permissions and the category size.")
            return
        ticket = await self.store.create(guild.id, channel.id, member.id, category["id"], answers, private)
        self.channels.add(channel.id)
        if ticket.number != number:
            await channel.edit(name=svc.channel_name(settings["tickets.name_format"], category=category["id"], number=ticket.number, user=member.name))
        mentions = [member.mention] + [f"<@&{r}>" for r in plan["roles"]]
        await channel.send(content=" ".join(mentions), allowed_mentions=discord.AllowedMentions(users=[member], roles=[discord.Object(id=r) for r in plan["roles"]]))
        await channel.send(view=cards.ticket_card(ticket, category, str(member), member.display_avatar.url))
        await self.bot.logs.emit(guild, "ticket_open", cards.log_open(ticket, category, str(member), member.display_avatar.url, channel.id))
        await send(interaction, Card(description=f"Your ticket is open: {channel.mention}", accent=0x4FA777, actions=[link("Go to ticket", channel.jump_url, "arrow")]), ephemeral=True)

    # Controls inside a ticket -----------------------------------------------------------------------------

    async def on_claim(self, interaction: discord.Interaction, arg: str) -> None:
        ticket = await self._staff_ticket(interaction, arg)
        if ticket is None:
            return
        await self.store.claim(ticket.id, interaction.user.id)
        ticket.claimed_by = interaction.user.id
        opener = interaction.guild.get_member(ticket.opener_id)
        category = self.category(ticket.guild_id, ticket.category)
        await edit(interaction, cards.ticket_card(ticket, category, str(opener) if opener else f"<@{ticket.opener_id}>", opener.display_avatar.url if opener else None, claimer=str(interaction.user)))
        await self.bot.logs.emit(interaction.guild, "ticket_claim", cards.log_claim(ticket, str(interaction.user)))

    async def on_priority(self, interaction: discord.Interaction, arg: str) -> None:
        ticket = await self._staff_ticket(interaction, arg)
        if ticket is None:
            return
        priority = interaction.data["values"][0]
        await self.store.set_priority(ticket.id, priority)
        ticket.priority = priority
        claimer = interaction.guild.get_member(ticket.claimed_by) if ticket.claimed_by else None
        opener = interaction.guild.get_member(ticket.opener_id)
        await edit(interaction, cards.ticket_card(ticket, self.category(ticket.guild_id, ticket.category), str(opener) if opener else f"<@{ticket.opener_id}>", opener.display_avatar.url if opener else None, claimer=str(claimer) if claimer else None))
        await self.bot.logs.emit(interaction.guild, "ticket_edit", cards.log_edit(ticket, f"priority set to {priority}", str(interaction.user)))

    async def _member_picker(self, interaction: discord.Interaction, arg: str, adding: bool) -> None:
        ticket = await self._staff_ticket(interaction, arg)
        if ticket is None:
            return
        select = ui.UserSelect(placeholder="Pick a member", min_values=1, max_values=5)

        async def pick(chosen: discord.Interaction) -> None:
            channel = chosen.guild.get_channel(ticket.channel_id)
            for user in select.values:
                if adding:
                    await channel.set_permissions(user, view_channel=True, send_messages=True, read_message_history=True, attach_files=True, reason=f"Added by {chosen.user}")
                elif user.id != ticket.opener_id:
                    await channel.set_permissions(user, overwrite=None, reason=f"Removed by {chosen.user}")
            names = ", ".join(u.mention for u in select.values)
            await edit(chosen, Card(description=f"{'Added' if adding else 'Removed'} {names}.", accent=0x4FA777))
            await self.bot.logs.emit(chosen.guild, "ticket_edit", cards.log_edit(ticket, f"{'added' if adding else 'removed'} {', '.join(str(u) for u in select.values)}", str(chosen.user)))

        select.callback = pick
        await send(interaction, Card(description=f"Choose who to {'add to' if adding else 'remove from'} this ticket.", actions=[select]), ephemeral=True)

    async def on_add(self, interaction: discord.Interaction, arg: str) -> None:
        await self._member_picker(interaction, arg, True)

    async def on_remove(self, interaction: discord.Interaction, arg: str) -> None:
        await self._member_picker(interaction, arg, False)

    async def on_transcript(self, interaction: discord.Interaction, arg: str) -> None:
        ticket = await self._staff_ticket(interaction, arg)
        if ticket is None:
            return
        await defer(interaction, ephemeral=True)
        page, _ = await self.transcript(interaction.guild, ticket)
        await send(interaction, info("Transcript so far."), ephemeral=True, file=discord.File(io.BytesIO(page.encode()), filename=f"ticket-{ticket.number:04d}.html"))

    # Closing --------------------------------------------------------------------------------------------------

    async def on_close(self, interaction: discord.Interaction, arg: str) -> None:
        ticket = await self.store.by_id(int(arg))
        if ticket is None or ticket.status != "open":
            await fail(interaction, "That ticket is already closed.")
            return
        member = interaction.user
        if member.id != ticket.opener_id and not self.can_manage(member, ticket):
            await fail(interaction, "Only the member who opened this or the ticket staff can close it.")
            return

        async def submit(modal: discord.Interaction, values: dict[str, str]) -> None:
            await defer(modal, ephemeral=True)
            await self.close(modal.guild, ticket, modal.user, values["reason"].strip() or None)

        await forms.ask(interaction, f"Close ticket {ticket.number:04d}", [forms.Text("reason", "Reason", required=False, style="long", max_length=400, placeholder="Optional, shown in the log")], submit)

    async def transcript(self, guild: discord.Guild, ticket: svc.Ticket) -> tuple[str, int]:
        channel = guild.get_channel(ticket.channel_id)
        messages: list[svc.TranscriptMessage] = []
        if channel is not None:
            async for m in channel.history(limit=TRANSCRIPT_LIMIT, oldest_first=True):
                if not m.content and not m.attachments and not m.embeds:
                    continue
                messages.append(svc.TranscriptMessage(
                    author=str(m.author), author_id=m.author.id, avatar=m.author.display_avatar.url, bot=m.author.bot, created=m.created_at,
                    content=m.content, attachments=[(a.filename, a.url) for a in m.attachments], embeds=[(e.title or "", e.description or "") for e in m.embeds if e.description or e.title],
                ))
        opener = guild.get_member(ticket.opener_id)
        details = [("Opened by", f"{opener or ticket.opener_id}"), ("Category", self.category(guild.id, ticket.category)["label"]), ("Opened", f"{utcnow():%Y-%m-%d %H:%M} UTC (transcript made)")]
        return svc.render_transcript(f"Ticket {ticket.number:04d}", details, messages), len(messages)

    async def close(self, guild: discord.Guild, ticket: svc.Ticket, closer: discord.abc.User, reason: str | None) -> None:
        if ticket.status != "open":
            return
        settings = self.bot.settings.guild(guild.id)
        await self.store.close(ticket.id, closer.id, reason)
        self.channels.discard(ticket.channel_id)
        channel = guild.get_channel(ticket.channel_id)
        if channel is not None:
            try:
                await channel.send(view=cards.closing_card(reason, str(closer), CLOSE_DELAY))
            except discord.HTTPException:
                pass
        category = self.category(guild.id, ticket.category)
        opener = guild.get_member(ticket.opener_id)
        opener_name = str(opener) if opener else f"user {ticket.opener_id}"
        page, count = (await self.transcript(guild, ticket)) if settings["tickets.transcripts"] else ("", 0)
        data = page.encode()
        filename = f"ticket-{ticket.number:04d}.html"
        duration = int(time.time()) - ticket.created_at
        files = [discord.File(io.BytesIO(data), filename=filename)] if data else []
        await self.bot.logs.emit(guild, "ticket_close", cards.log_close(ticket, category, opener_name, str(closer), messages=count, duration=duration, reason=reason, files=bool(data)), files=files)
        if opener is not None and settings["general.dm_notices"] and closer.id != opener.id:
            dm_files = [discord.File(io.BytesIO(data), filename=filename)] if data and settings["tickets.dm_transcript"] and not ticket.private else []
            try:
                await opener.send(view=cards.dm_closed(guild.name, ticket, reason, ask_rating=settings["tickets.ask_rating"], has_transcript=bool(dm_files)), files=dm_files)
            except (discord.Forbidden, discord.HTTPException):
                pass
        if channel is not None:
            await asyncio.sleep(CLOSE_DELAY)
            try:
                await channel.delete(reason=f"Ticket closed by {closer}")
            except discord.HTTPException:
                pass

    async def on_rate(self, interaction: discord.Interaction, arg: str) -> None:
        ticket_id, stars = (int(x) for x in arg.split("."))
        ticket = await self.store.by_id(ticket_id)
        if ticket is None or ticket.opener_id != interaction.user.id:
            await fail(interaction, "That rating is not yours to give.")
            return
        if ticket.rating is not None:
            await fail(interaction, "You already rated this ticket.")
            return
        await self.store.set_rating(ticket.id, stars)
        await edit(interaction, Card(description=f"Thanks. You rated it {stars} out of 5.", accent=0x4FA777))
        guild = self.bot.get_guild(ticket.guild_id)
        if guild:
            await self.bot.logs.emit(guild, "ticket_edit", cards.log_rating(ticket, stars))

    @tasks.loop(minutes=10)
    async def autoclose(self) -> None:
        for guild in self.bot.guilds:
            hours = self.bot.settings.get(guild.id, "tickets.auto_close_hours")
            if not hours:
                continue
            for ticket in await self.store.idle(hours, guild.id):
                try:
                    await self.close(guild, ticket, self.bot.user, f"No messages for {hours} hours.")
                except Exception:
                    log.exception("auto close failed for ticket %s", ticket.id)

    @autoclose.before_loop
    async def wait_ready(self) -> None:
        await self.bot.wait_until_ready()

    # Keeping track ----------------------------------------------------------------------------------------------

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.channel.id in self.channels and not message.author.bot:
            now = time.monotonic()
            if now - self._touched.get(message.channel.id, 0) > TOUCH_INTERVAL:
                self._touched[message.channel.id] = now
                await self.store.touch(message.channel.id)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        if channel.id not in self.channels:
            return
        ticket = await self.store.by_channel(channel.id)
        self.channels.discard(channel.id)
        if ticket and ticket.status == "open":
            await self.store.close(ticket.id, self.bot.user.id, "The channel was deleted.")
            await self.bot.logs.emit(channel.guild, "ticket_close", cards.log_close(ticket, self.category(ticket.guild_id, ticket.category), f"user {ticket.opener_id}", "Channel deleted", messages=0, duration=int(time.time()) - ticket.created_at, reason="The channel was deleted without closing the ticket.", files=False))

    # Commands inside a ticket ---------------------------------------------------------------------------------------

    @ticket.command(name="close", description="Close this ticket")
    async def close_command(self, interaction: discord.Interaction, reason: str | None = None) -> None:
        ticket = await self._ticket_here(interaction)
        if ticket is None:
            return
        if interaction.user.id != ticket.opener_id and not self.can_manage(interaction.user, ticket):
            await fail(interaction, "Only the member who opened this or the ticket staff can close it.")
            return
        await defer(interaction, ephemeral=True)
        await self.close(interaction.guild, ticket, interaction.user, reason)

    @ticket.command(name="add", description="Add a member to this ticket")
    async def add_command(self, interaction: discord.Interaction, member: discord.Member) -> None:
        ticket = await self._ticket_here(interaction)
        if ticket is None or not self.can_manage(interaction.user, ticket):
            if ticket:
                await fail(interaction, "Only the ticket staff can do that.")
            return
        await interaction.channel.set_permissions(member, view_channel=True, send_messages=True, read_message_history=True, attach_files=True)
        await send(interaction, ok(f"Added {member.mention}."), ephemeral=False)
        await self.bot.logs.emit(interaction.guild, "ticket_edit", cards.log_edit(ticket, f"added {member}", str(interaction.user)))

    @ticket.command(name="remove", description="Remove a member from this ticket")
    async def remove_command(self, interaction: discord.Interaction, member: discord.Member) -> None:
        ticket = await self._ticket_here(interaction)
        if ticket is None or not self.can_manage(interaction.user, ticket):
            if ticket:
                await fail(interaction, "Only the ticket staff can do that.")
            return
        if member.id == ticket.opener_id:
            await fail(interaction, "You cannot remove the member who opened it. Close the ticket instead.")
            return
        await interaction.channel.set_permissions(member, overwrite=None)
        await send(interaction, ok(f"Removed {member.mention}."), ephemeral=False)
        await self.bot.logs.emit(interaction.guild, "ticket_edit", cards.log_edit(ticket, f"removed {member}", str(interaction.user)))

    @ticket.command(name="rename", description="Rename this ticket channel")
    async def rename_command(self, interaction: discord.Interaction, name: str) -> None:
        ticket = await self._ticket_here(interaction)
        if ticket is None or not self.can_manage(interaction.user, ticket):
            if ticket:
                await fail(interaction, "Only the ticket staff can do that.")
            return
        await interaction.channel.edit(name=svc.channel_name(name, category="", number=ticket.number, user=""))
        await send(interaction, ok("Renamed."), ephemeral=True)

    @ticket.command(name="claim", description="Claim this ticket")
    async def claim_command(self, interaction: discord.Interaction) -> None:
        ticket = await self._ticket_here(interaction)
        if ticket is None or not self.can_manage(interaction.user, ticket):
            if ticket:
                await fail(interaction, "Only the ticket staff can do that.")
            return
        await self.store.claim(ticket.id, interaction.user.id)
        await send(interaction, ok(f"{interaction.user.mention} claimed this ticket."), ephemeral=False)
        await self.bot.logs.emit(interaction.guild, "ticket_claim", cards.log_claim(ticket, str(interaction.user)))

    @ticket.command(name="list", description="List open tickets")
    @app_commands.default_permissions(manage_messages=True)
    async def list_command(self, interaction: discord.Interaction) -> None:
        if not is_staff(self.bot, interaction.user):
            await fail(interaction, "Only staff can use that.")
            return
        tickets = [t for t in await self.store.open_all(interaction.guild_id) if self.can_manage(interaction.user, t)]
        names = {t.opener_id: (interaction.guild.get_member(t.opener_id) or t.opener_id) for t in tickets}
        await send(interaction, cards.ticket_list_card(tickets, {k: str(v) for k, v in names.items()}), ephemeral=True)

    # Category editor in the config panel ------------------------------------------------------------------------------

    async def edit_categories(self, interaction: discord.Interaction, panel: Panel) -> None:
        await edit(interaction, self.categories_page(panel))

    def categories_page(self, panel: Panel, notice: str | None = None) -> Card:
        guild_id = panel.guild.id
        items = self.categories(guild_id)
        lines = [f"**{c['label']}**{'  `private`' if c.get('private') else ''}\n-# {c.get('description', '')} {len(c.get('questions', []))} questions" for c in items]
        select = ui.Select(placeholder="Edit a category", options=[discord.SelectOption(label=c["label"][:100], value=c["id"]) for c in items[:25]]) if items else None
        controls: list[ui.Item] = []
        if select:
            async def pick(i: discord.Interaction) -> None:
                await edit(i, self.category_page(panel, select.values[0]))

            select.callback = pick
            controls.append(select)
        add, reset = button("Add category", icon="plus"), button("Reset to defaults", icon="refresh", style=discord.ButtonStyle.danger)

        async def add_callback(i: discord.Interaction) -> None:
            async def submit(m: discord.Interaction, v: dict[str, str]) -> None:
                current = self.categories(guild_id)
                if len(current) >= 25:
                    await fail(m, "A panel can have at most 25 categories.")
                    return
                item = svc.new_category(v["label"].strip(), v["description"].strip(), private=v["private"] == "yes")
                if any(c["id"] == item["id"] for c in current):
                    item["id"] += str(len(current))
                await panel.set("tickets.categories", current + [item])
                await edit(m, self.category_page(panel, item["id"], "Category added. Add its questions next."))

            await forms.ask(i, "Add a category", [forms.Text("label", "Name", max_length=80), forms.Text("description", "Description", required=False, max_length=100), forms.Choice("private", "Who can see these tickets", [("no", "Ticket staff"), ("yes", "Security team only")], default="no")], submit)

        async def reset_callback(i: discord.Interaction) -> None:
            await self.bot.settings.reset(guild_id, "tickets.categories")
            await edit(i, self.categories_page(panel, "Restored the default categories."))

        add.callback, reset.callback = add_callback, reset_callback
        controls += [add, reset, panel.back_button(lambda: panel.module("tickets"))]
        return panel.card(title="Ticket categories", description=notice or "What members can open a ticket for.", blocks=["\n\n".join(lines) or "No categories."], actions=controls)

    def category_page(self, panel: Panel, category_id: str, notice: str | None = None) -> Card:
        guild_id = panel.guild.id
        current = self.categories(guild_id)
        cat = next((c for c in current if c["id"] == category_id), None)
        if cat is None:
            return self.categories_page(panel, "That category is gone.")

        async def save(updated: dict) -> None:
            await panel.set("tickets.categories", [updated if c["id"] == category_id else c for c in self.categories(guild_id)])

        details, questions, delete = button("Edit details", icon="edit"), button("Edit questions", icon="list"), button("Delete", icon="trash", style=discord.ButtonStyle.danger)

        async def details_callback(i: discord.Interaction) -> None:
            async def submit(m: discord.Interaction, v: dict[str, str]) -> None:
                await save({**cat, "label": v["label"].strip(), "description": v["description"].strip(), "notice": v["notice"].strip(), "private": v["private"] == "yes"})
                await edit(m, self.category_page(panel, category_id, "Saved."))

            await forms.ask(i, "Edit category", [forms.Text("label", "Name", value=cat["label"], max_length=80), forms.Text("description", "Description", value=cat.get("description", ""), required=False, max_length=100), forms.Text("notice", "Notice shown in the ticket", value=cat.get("notice", ""), required=False, style="long", max_length=300), forms.Choice("private", "Who can see these tickets", [("no", "Ticket staff"), ("yes", "Security team only")], default="yes" if cat.get("private") else "no")], submit)

        async def questions_callback(i: discord.Interaction) -> None:
            async def submit(m: discord.Interaction, v: dict[str, str]) -> None:
                await save({**cat, "questions": svc.parse_questions(v["text"])})
                await edit(m, self.category_page(panel, category_id, "Questions saved."))

            await forms.ask(i, "Edit questions", [forms.Text("text", "One per line", value=svc.format_questions(cat.get("questions", [])), required=False, style="long", max_length=1500, hint="label | placeholder | short or long | required or optional. Up to 5.")], submit)

        async def delete_callback(i: discord.Interaction) -> None:
            await panel.set("tickets.categories", [c for c in self.categories(guild_id) if c["id"] != category_id])
            await edit(i, self.categories_page(panel, "Category deleted."))

        details.callback, questions.callback, delete.callback = details_callback, questions_callback, delete_callback
        roles = ui.RoleSelect(placeholder="Extra roles that can see these tickets", min_values=0, max_values=10, default_values=[r for r in (panel.guild.get_role(x) for x in cat.get("roles", [])) if r])

        async def roles_callback(i: discord.Interaction) -> None:
            await save({**cat, "roles": [r.id for r in roles.values]})
            await edit(i, self.category_page(panel, category_id, "Roles saved."))

        roles.callback = roles_callback
        q_lines = "\n".join(f"{n}. {q['label']}" + ("" if q.get("required", True) else " (optional)") for n, q in enumerate(cat.get("questions", []), 1)) or "No questions. Members open the ticket straight away."
        body = [*fields([("Description", cat.get("description") or "None"), ("Visible to", "Security team only" if cat.get("private") else "Ticket staff"), ("Notice", cat.get("notice") or "None")]), "**Questions**\n" + q_lines]
        if notice:
            body.insert(0, notice)
        return panel.card(title=cat["label"], blocks=body, actions=[roles, details, questions, delete, panel.back_button(lambda: self.categories_page(panel))])


async def setup(bot) -> None:
    await bot.add_cog(Tickets(bot))
