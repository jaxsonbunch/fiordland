"""The embed builder.

/embed create opens a private panel with a live preview. The same document can be
sent as a classic embed or as a component card, saved by name, exported as JSON
and loaded again. Messages the bot sent earlier can be pulled back in and edited.
"""

from __future__ import annotations

import io
import json
import logging
import time
from collections.abc import Callable

import discord
from discord import app_commands, ui
from discord.ext import commands

from ..cards.embeds import doc_card
from ..checks import guild_only, staff_only
from ..respond import NO_MENTIONS, defer, done, fail, send
from ..services.embeds import COLOURS, MAX_BUTTONS, MAX_FIELDS, DocError, EmbedDoc, parse_color, send_doc, starter
from ..text import clip
from ..ui import kit
from ..ui.forms import Choice, Text, ask
from ..ui.kit import rows

log = logging.getLogger(__name__)

SEND_PERMISSIONS = ("view_channel", "send_messages", "embed_links", "attach_files")


def placeholders(guild: discord.Guild, channel: discord.abc.GuildChannel, user: discord.abc.User) -> dict[str, object]:
    return {"server": guild.name, "channel": channel.mention, "count": f"{guild.member_count:,}", "user": user.mention, "username": user.display_name}


class Builder:
    """One person's open panel. Holds the document and builds each render."""

    def __init__(self, cog: Embeds, interaction: discord.Interaction, doc: EmbedDoc, target: discord.Message | None = None) -> None:
        self.cog = cog
        self.owner = interaction.user
        self.guild = interaction.guild
        self.doc = doc
        self.target = target
        self.channel: discord.abc.GuildChannel = target.channel if target else interaction.channel
        self.message: discord.WebhookMessage | None = None
        self.notice = ""
        self.touched = time.time()

    # Rendering ------------------------------------------------------------------------

    def values(self) -> dict[str, object]:
        return placeholders(self.guild, self.channel, self.owner)

    def controls(self) -> list[ui.Item]:
        def button(label: str, callback: Callable, *, icon: str | None = None, style=discord.ButtonStyle.secondary, disabled: bool = False) -> ui.Button:
            item = kit.button(label, icon=icon, style=style, disabled=disabled)
            item.callback = callback
            return item

        items: list[ui.Item] = [
            button("Text", self.edit_text, icon="edit"),
            button("Author", self.edit_author, icon="user"),
            button("Footer", self.edit_footer, icon="list"),
            button("Images", self.edit_images, icon="eye"),
            button("Color", self.edit_color, icon="sparkle"),
            button("Add field", self.add_field, icon="plus", disabled=len(self.doc.fields) >= MAX_FIELDS),
            button("Add link", self.add_link, icon="external", disabled=len(self.doc.buttons) >= MAX_BUTTONS),
            button("Timestamp: on" if self.doc.timestamp else "Timestamp: off", self.toggle_time, icon="clock"),
            button("Style: card" if self.doc.style == "card" else "Style: embed", self.toggle_style, icon="refresh"),
            button("JSON", self.json_menu, icon="file"),
        ]
        picker = ui.ChannelSelect(placeholder=f"Send to #{getattr(self.channel, 'name', 'channel')}", channel_types=[discord.ChannelType.text, discord.ChannelType.news], min_values=1, max_values=1)
        picker.callback = self.pick_channel
        items.append(picker)
        entries = [discord.SelectOption(label=clip(f"Remove field: {f['name']}", 100), value=f"f{i}") for i, f in enumerate(self.doc.fields)]
        entries += [discord.SelectOption(label=clip(f"Remove link: {b['label']}", 100), value=f"b{i}") for i, b in enumerate(self.doc.buttons)]
        if entries:
            remover = ui.Select(placeholder="Remove a field or link", options=entries[:25])
            remover.callback = self.remove_entry
            items.append(remover)
        label = "Update message" if self.target else "Send"
        items += [
            button(label, self.send_it, icon="check", style=discord.ButtonStyle.success),
            button("Make sticky", self.make_sticky, icon="flag"),
            button("Save", self.save, icon="download"),
            button("Load", self.load, icon="folder"),
            button("Close", self.close, icon="cross"),
        ]
        return items

    def payload(self) -> dict:
        """The panel itself: a classic message with a real embed preview, or a card."""
        controls = self.controls()
        problems = self.doc.problems()
        note = self.notice or (problems[0] if problems else "")
        if self.doc.style == "card":
            view = doc_card(self.doc, self.values())
            if note:
                view.container.add_item(ui.TextDisplay(f"-# {note}"))
            for row in rows(controls):
                view.add_item(row)
            return {"view": view}
        view = ui.View(timeout=1800)
        for item in controls:
            view.add_item(item)
        content = f"Embed builder. {note}" if note else "Embed builder. Everything you change shows up in the preview below."
        if self.doc.content:
            content += f"\n\n**Message text**\n{clip(self.doc.content, 300)}"
        return {"content": content, "embeds": [self.doc.to_embed(self.values())], "view": view}

    @property
    def layout(self) -> bool:
        return self.doc.style == "card"

    async def present(self, interaction: discord.Interaction) -> None:
        """Send the panel as a new private message."""
        kwargs = self.payload()
        if files := self.doc.files():
            kwargs["files"] = files
        self.shown_as_layout = self.layout
        if interaction.response.is_done():
            self.message = await interaction.followup.send(ephemeral=True, wait=True, allowed_mentions=NO_MENTIONS, **kwargs)
        else:
            await interaction.response.send_message(ephemeral=True, allowed_mentions=NO_MENTIONS, **kwargs)
            self.message = await interaction.original_response()

    async def refresh(self, interaction: discord.Interaction, *, notice: str = "") -> None:
        """Redraw the panel after a change. A message cannot switch between embeds and cards, so a style change starts a fresh one."""
        self.notice = notice
        self.touched = time.time()
        if self.message is not None and self.shown_as_layout != self.layout:
            try:
                await self.message.delete()
            except discord.HTTPException:
                pass
            self.message = None
        if self.message is None:
            await self.present(interaction)
            return
        kwargs = self.payload()
        kwargs["attachments"] = self.doc.files()
        if interaction.response.is_done():
            await interaction.edit_original_response(**kwargs)
        else:
            await interaction.response.edit_message(**kwargs)

    shown_as_layout = False

    # Guard ----------------------------------------------------------------------------

    async def check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner.id:
            await fail(interaction, "This builder belongs to someone else.")
            return False
        return True

    # Editing --------------------------------------------------------------------------

    async def edit_text(self, interaction: discord.Interaction) -> None:
        d = self.doc

        async def save(i: discord.Interaction, v: dict[str, str]) -> None:
            d.title, d.description, d.url = v["title"].strip(), v["description"].strip(), v["url"].strip()
            if style_text := v.get("content"):
                d.content = style_text.strip()
            else:
                d.content = ""
            await self.refresh(i)

        fields = [
            Text("title", "Title", value=d.title, required=False, max_length=256),
            Text("description", "Description", value=d.description, style="long", required=False, max_length=4000, hint="Markdown works. Placeholders: {server} {channel} {count} {user}"),
            Text("url", "Title link", value=d.url, required=False, max_length=300, placeholder="https://"),
        ]
        if d.style == "embed":
            fields.append(Text("content", "Message text above the embed", value=d.content, style="long", required=False, max_length=2000))
        if not await self.check(interaction):
            return
        await ask(interaction, "Text", fields, save)

    async def edit_author(self, interaction: discord.Interaction) -> None:
        d = self.doc

        async def save(i: discord.Interaction, v: dict[str, str]) -> None:
            d.author_name, d.author_icon, d.author_url = v["name"].strip(), v["icon"].strip(), v["url"].strip()
            await self.refresh(i)

        if await self.check(interaction):
            await ask(interaction, "Author", [
                Text("name", "Name", value=d.author_name, required=False, max_length=256),
                Text("icon", "Icon link", value=d.author_icon, required=False, max_length=300, placeholder="https://"),
                Text("url", "Name link", value=d.author_url, required=False, max_length=300, placeholder="https://"),
            ], save)

    async def edit_footer(self, interaction: discord.Interaction) -> None:
        d = self.doc

        async def save(i: discord.Interaction, v: dict[str, str]) -> None:
            d.footer_text, d.footer_icon = v["text"].strip(), v["icon"].strip()
            await self.refresh(i)

        if await self.check(interaction):
            await ask(interaction, "Footer", [
                Text("text", "Text", value=d.footer_text, required=False, max_length=2000),
                Text("icon", "Icon link", value=d.footer_icon, required=False, max_length=300, placeholder="https://"),
            ], save)

    async def edit_images(self, interaction: discord.Interaction) -> None:
        d = self.doc

        async def save(i: discord.Interaction, v: dict[str, str]) -> None:
            for slot in ("image", "thumbnail"):
                value = v[slot].strip()
                if value != getattr(d, slot):
                    d.assets.pop(slot, None)
                    setattr(d, slot, value)
            await self.refresh(i)

        shown = lambda slot: "" if slot in d.assets else getattr(d, slot)  # noqa: E731
        if await self.check(interaction):
            await ask(interaction, "Images", [
                Text("image", "Large image link", value=shown("image"), required=False, max_length=400, placeholder="https://", hint="To upload a file instead, use /embed create and attach it."),
                Text("thumbnail", "Small image link", value=shown("thumbnail"), required=False, max_length=400, placeholder="https://"),
            ], save)

    async def edit_color(self, interaction: discord.Interaction) -> None:
        d = self.doc

        async def save(i: discord.Interaction, v: dict[str, str]) -> None:
            try:
                d.color = parse_color(v["color"])
            except DocError as error:
                await self.refresh(i, notice=str(error))
                return
            await self.refresh(i)

        if await self.check(interaction):
            names = ", ".join(sorted(n for n in COLOURS if n not in ("gray", "fiordland")))
            await ask(interaction, "Color", [Text("color", "Hex code or name", value=f"#{d.color:06x}", max_length=20, hint=clip(names, 100))], save)

    async def add_field(self, interaction: discord.Interaction) -> None:
        async def save(i: discord.Interaction, v: dict[str, str]) -> None:
            self.doc.fields.append({"name": v["name"].strip(), "value": v["value"].strip(), "inline": v["inline"] == "yes"})
            await self.refresh(i)

        if await self.check(interaction):
            await ask(interaction, "Add a field", [
                Text("name", "Name", max_length=256),
                Text("value", "Value", style="long", max_length=1024),
                Choice("inline", "Show next to other fields", [("no", "No, on its own line"), ("yes", "Yes, side by side")], default="no"),
            ], save)

    async def add_link(self, interaction: discord.Interaction) -> None:
        async def save(i: discord.Interaction, v: dict[str, str]) -> None:
            url = v["url"].strip()
            if not url.startswith(("http://", "https://")):
                await self.refresh(i, notice="A link button needs a web address starting with https://.")
                return
            self.doc.buttons.append({"label": v["label"].strip()[:80], "url": url})
            await self.refresh(i)

        if await self.check(interaction):
            await ask(interaction, "Add a link button", [Text("label", "Button label", max_length=80), Text("url", "Link", max_length=400, placeholder="https://")], save)

    async def toggle_time(self, interaction: discord.Interaction) -> None:
        if await self.check(interaction):
            self.doc.timestamp = not self.doc.timestamp
            await self.refresh(interaction)

    async def toggle_style(self, interaction: discord.Interaction) -> None:
        if await self.check(interaction):
            self.doc.style = "card" if self.doc.style == "embed" else "embed"
            if self.doc.style == "card":
                self.doc.content = ""
            await self.refresh(interaction)

    async def pick_channel(self, interaction: discord.Interaction) -> None:
        if not await self.check(interaction):
            return
        picked = interaction.data["values"][0]
        channel = self.guild.get_channel(int(picked))
        if channel is None:
            await fail(interaction, "I cannot see that channel.")
            return
        if self.target is not None:
            await self.refresh(interaction, notice="You are editing an existing message, so it stays in its channel.")
            return
        self.channel = channel
        await self.refresh(interaction)

    async def remove_entry(self, interaction: discord.Interaction) -> None:
        if not await self.check(interaction):
            return
        kind, index = interaction.data["values"][0][0], int(interaction.data["values"][0][1:])
        try:
            (self.doc.fields if kind == "f" else self.doc.buttons).pop(index)
        except IndexError:
            pass
        await self.refresh(interaction)

    # Sending --------------------------------------------------------------------------

    async def send_it(self, interaction: discord.Interaction) -> None:
        if not await self.check(interaction):
            return
        problems = self.doc.problems()
        if problems:
            await self.refresh(interaction, notice=problems[0])
            return
        perms = self.channel.permissions_for(self.guild.me)
        missing = [p.replace("_", " ") for p in SEND_PERMISSIONS if not getattr(perms, p, False)]
        if missing:
            await self.refresh(interaction, notice=f"I am missing {', '.join(missing)} in {self.channel.mention}.")
            return
        values = self.values()
        files = self.doc.files()
        try:
            if self.target is not None:
                await self.edit_target(values, files)
                where = self.target.jump_url
                verb = "updated"
            else:
                sent = await self.deliver(values, files)
                where = sent.jump_url
                verb = "sent"
        except discord.HTTPException as error:
            await self.refresh(interaction, notice=f"Discord refused it: {clip(error.text, 160)}")
            return
        await self.refresh(interaction, notice=f"Message {verb}. Jump to it: {where}")

    async def deliver(self, values: dict[str, object], files: list[discord.File] | None = None) -> discord.Message:
        return await send_doc(self.channel, self.doc, values)

    async def edit_target(self, values: dict[str, object], files: list[discord.File]) -> None:
        doc = self.doc
        view = ui.View()
        for button in doc.link_buttons():
            view.add_item(button)
        from ..text import fill

        await self.target.edit(content=fill(doc.content, values) if doc.content else None, embed=doc.to_embed(values), attachments=files or discord.utils.MISSING, view=view, allowed_mentions=NO_MENTIONS)

    async def make_sticky(self, interaction: discord.Interaction) -> None:
        if not await self.check(interaction):
            return
        problems = self.doc.problems()
        if problems:
            await self.refresh(interaction, notice=problems[0])
            return
        sticky = self.cog.bot.get_cog("Sticky")
        if sticky is None:
            await self.refresh(interaction, notice="Sticky messages are not loaded.")
            return
        error = await sticky.stick(self.channel, "doc", self.doc.to_json(with_assets=True), self.owner.id)
        await self.refresh(interaction, notice=error or f"Stuck to {self.channel.mention}. Remove it with /sticky remove.")

    # Saving ---------------------------------------------------------------------------

    async def save(self, interaction: discord.Interaction) -> None:
        if not await self.check(interaction):
            return

        async def store(i: discord.Interaction, v: dict[str, str]) -> None:
            name = v["name"].strip().lower().replace(" ", "-")
            await self.cog.bot.db.execute(
                "INSERT INTO saved_messages (guild_id, name, data, author_id, updated_at) VALUES (?, ?, ?, ?, ?) ON CONFLICT(guild_id, name) DO UPDATE SET data = excluded.data, author_id = excluded.author_id, updated_at = excluded.updated_at",
                (i.guild_id, name, self.doc.to_json(with_assets=True), i.user.id, int(time.time())),
            )
            note = "Saved."
            if self.doc.assets and "assets" not in json.loads(self.doc.to_json(with_assets=True)):
                note = "Saved, but uploaded images over 1 MB are not kept. Use an image link for those."
            await self.refresh(i, notice=f"{note} Send it any time with `/embed send {name}`.")

        await ask(interaction, "Save as a template", [Text("name", "Name", max_length=32, placeholder="rules, welcome, release-notes")], store)

    async def load(self, interaction: discord.Interaction) -> None:
        if not await self.check(interaction):
            return
        names = await self.cog.saved_names(interaction.guild_id)
        if not names:
            await self.refresh(interaction, notice="There are no saved templates yet. Press Save to make one.")
            return
        select = ui.Select(placeholder="Pick a template to load", options=[discord.SelectOption(label=n, value=n) for n in names[:25]])

        async def chosen(i: discord.Interaction) -> None:
            doc = await self.cog.load_doc(i.guild_id, select.values[0])
            if doc is None:
                await fail(i, "That template no longer exists.")
                return
            self.doc = doc
            await i.response.defer()
            await interaction.delete_original_response()
            await self.refresh(i, notice=f"Loaded {select.values[0]}.")

        select.callback = chosen
        view = ui.View(timeout=120)
        view.add_item(select)
        await interaction.response.send_message("Which template?", view=view, ephemeral=True)

    async def json_menu(self, interaction: discord.Interaction) -> None:
        if not await self.check(interaction):
            return
        export = kit.button("Export", icon="download")
        importer = kit.button("Import", icon="plus")

        async def do_export(i: discord.Interaction) -> None:
            data = io.BytesIO(self.doc.to_json(with_assets=False).encode())
            await i.response.send_message("Here is the JSON.", file=discord.File(data, filename="embed.json"), ephemeral=True)

        async def do_import(i: discord.Interaction) -> None:
            async def read(j: discord.Interaction, v: dict[str, str]) -> None:
                try:
                    doc = EmbedDoc.from_json(v["json"])
                except DocError as error:
                    await fail(j, str(error))
                    return
                self.doc = doc
                await self.refresh(j, notice="Imported.")

            await ask(i, "Import JSON", [Text("json", "JSON", style="long", max_length=4000, placeholder="Paste a Fiordland export or a Discord embed object")], read)

        export.callback, importer.callback = do_export, do_import
        view = ui.View(timeout=120)
        view.add_item(export)
        view.add_item(importer)
        await interaction.response.send_message("Export the current message or import one.", view=view, ephemeral=True)

    async def close(self, interaction: discord.Interaction) -> None:
        if not await self.check(interaction):
            return
        self.cog.sessions.pop(self.owner.id, None)
        await interaction.response.edit_message(content="Builder closed.", embeds=[], view=None, attachments=[])


class Embeds(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.sessions: dict[int, Builder] = {}

    # Storage helpers ------------------------------------------------------------------

    async def saved_names(self, guild_id: int) -> list[str]:
        return [r["name"] for r in await self.bot.db.all("SELECT name FROM saved_messages WHERE guild_id = ? ORDER BY name", (guild_id,))]

    async def load_doc(self, guild_id: int, name: str) -> EmbedDoc | None:
        row = await self.bot.db.one("SELECT data FROM saved_messages WHERE guild_id = ? AND name = ?", (guild_id, name))
        return EmbedDoc.from_json(row["data"]) if row else None

    async def complete_saved(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        return [app_commands.Choice(name=n, value=n) for n in await self.saved_names(interaction.guild_id) if current.lower() in n][:25]

    async def open(self, interaction: discord.Interaction, doc: EmbedDoc, target: discord.Message | None = None) -> None:
        builder = Builder(self, interaction, doc, target)
        self.sessions[interaction.user.id] = builder
        await builder.present(interaction)

    # Commands -------------------------------------------------------------------------

    embed = app_commands.Group(name="embed", description="Build and send messages", guild_only=True, default_permissions=discord.Permissions(manage_messages=True))

    @embed.command(name="create", description="Open the builder")
    @app_commands.describe(channel="Where to send it, defaults to this channel", image="Upload a large image", thumbnail="Upload a small image")
    @staff_only()
    async def create(self, interaction: discord.Interaction, channel: discord.TextChannel | None = None, image: discord.Attachment | None = None, thumbnail: discord.Attachment | None = None) -> None:
        doc = starter(interaction.guild.name)
        try:
            for slot, attachment in (("image", image), ("thumbnail", thumbnail)):
                if attachment is not None:
                    if not (attachment.content_type or "").startswith("image/"):
                        await fail(interaction, f"The {slot} has to be an image file.")
                        return
                    doc.set_asset(slot, attachment.filename, await attachment.read())
        except DocError as error:
            await fail(interaction, str(error))
            return
        await defer(interaction)
        builder = Builder(self, interaction, doc)
        if channel is not None:
            builder.channel = channel
        self.sessions[interaction.user.id] = builder
        await builder.present(interaction)

    @embed.command(name="edit", description="Edit an embed the bot already sent")
    @app_commands.describe(message="The message link")
    @staff_only()
    async def edit(self, interaction: discord.Interaction, message: str) -> None:
        try:
            _, ids = message.strip().split("/channels/", 1)
            guild_id, channel_id, message_id = (int(x) for x in ids.split("/")[:3])
        except ValueError:
            await fail(interaction, "Paste a message link, which you get from Copy Message Link.")
            return
        channel = interaction.guild.get_channel(channel_id) if guild_id == interaction.guild_id else None
        if channel is None:
            await fail(interaction, "That message is not in this server.")
            return
        try:
            target = await channel.fetch_message(message_id)
        except discord.HTTPException:
            await fail(interaction, "I could not find that message.")
            return
        if target.author.id != self.bot.user.id or not target.embeds:
            await fail(interaction, "I can only edit embeds that I sent myself. Cards cannot be edited here.")
            return
        doc = EmbedDoc.from_embed(target.embeds[0])
        doc.content = target.content
        await defer(interaction)
        await self.open(interaction, doc, target)

    @embed.command(name="send", description="Send a saved template")
    @app_commands.describe(name="Template name", channel="Where to send it, defaults to this channel")
    @app_commands.autocomplete(name=complete_saved)
    @staff_only()
    async def send_saved(self, interaction: discord.Interaction, name: str, channel: discord.TextChannel | None = None) -> None:
        doc = await self.load_doc(interaction.guild_id, name.lower())
        if doc is None:
            await fail(interaction, f"There is no template called `{clip(name, 40)}`.")
            return
        builder = Builder(self, interaction, doc)
        builder.channel = channel or interaction.channel
        problems = doc.problems()
        if problems:
            await fail(interaction, problems[0])
            return
        try:
            sent = await builder.deliver(builder.values(), doc.files())
        except discord.HTTPException as error:
            await fail(interaction, f"Discord refused it: {clip(error.text, 160)}")
            return
        await done(interaction, f"Sent. [Jump to it]({sent.jump_url})")

    @embed.command(name="templates", description="Saved templates")
    @staff_only()
    async def templates(self, interaction: discord.Interaction) -> None:
        names = await self.saved_names(interaction.guild_id)
        text = ", ".join(f"`{n}`" for n in names) if names else "None yet. Open `/embed create` and press Save."
        await send(interaction, kit.Card(title=f"Saved templates ({len(names)})", description=text), ephemeral=True)

    @embed.command(name="delete", description="Delete a saved template")
    @app_commands.autocomplete(name=complete_saved)
    @staff_only()
    async def delete(self, interaction: discord.Interaction, name: str) -> None:
        count = await self.bot.db.scalar("SELECT COUNT(*) FROM saved_messages WHERE guild_id = ? AND name = ?", (interaction.guild_id, name.lower()), default=0)
        if not count:
            await fail(interaction, f"There is no template called `{clip(name, 40)}`.")
            return
        await self.bot.db.execute("DELETE FROM saved_messages WHERE guild_id = ? AND name = ?", (interaction.guild_id, name.lower()))
        await done(interaction, f"Template `{name.lower()}` deleted.")


async def setup(bot) -> None:
    await bot.add_cog(Embeds(bot))
