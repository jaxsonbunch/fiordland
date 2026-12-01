"""The admin panel: /config.

Everything is private to whoever opened it. The panel is generated from the
settings schema, so a new setting appears here without touching this file.
Other cogs add their own buttons to a module page with register_extra().
"""

from __future__ import annotations

import io
import json
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import discord
from discord import app_commands, ui
from discord.ext import commands

from ..cards import config as text
from ..checks import admin_only, guild_only
from ..events import CATEGORIES, by_category
from ..respond import edit, fail, send
from ..schema import MODULES
from ..settings import SCHEMA, Kind, Setting, SettingError, module_settings
from ..text import clip, format_duration, parse_duration
from ..ui import forms
from ..ui.kit import Card, button, ok

log = logging.getLogger(__name__)

ExtraHandler = Callable[[discord.Interaction, "Panel"], Awaitable[None]]


@dataclass(frozen=True)
class Extra:
    label: str
    icon: str
    handler: ExtraHandler


EXTRAS: dict[str, list[Extra]] = defaultdict(list)


def register_extra(module: str, label: str, icon: str, handler: ExtraHandler) -> None:
    """Add a button to a module page. Called by other cogs when they load."""
    EXTRAS[module] = [e for e in EXTRAS[module] if e.label != label]
    EXTRAS[module].append(Extra(label, icon, handler))


CHANNEL_TYPES = {
    Kind.CHANNEL: [discord.ChannelType.text, discord.ChannelType.news, discord.ChannelType.forum],
    Kind.CHANNELS: [discord.ChannelType.text, discord.ChannelType.news, discord.ChannelType.forum, discord.ChannelType.voice, discord.ChannelType.stage_voice],
    Kind.CATEGORY: [discord.ChannelType.category],
}


class Panel:
    """State for one person's open panel. Each page is a fresh card."""

    def __init__(self, bot, guild: discord.Guild, user_id: int) -> None:
        self.bot = bot
        self.guild = guild
        self.user_id = user_id

    # Helpers ---------------------------------------------------------------------------

    def card(self, **kwargs) -> Card:
        return Card(owner_id=self.user_id, timeout=900, **kwargs)

    def value(self, setting: Setting) -> str:
        return text.value_text(setting, self.bot.settings.get(self.guild.id, setting.key), self.guild)

    async def set(self, key: str, value) -> None:
        await self.bot.settings.set(self.guild.id, key, value)

    def back_button(self, target: Callable[[], Card]) -> ui.Button:
        item = button("Back", icon="left")

        async def callback(interaction: discord.Interaction) -> None:
            await edit(interaction, target())

        item.callback = callback
        return item

    # Pages ---------------------------------------------------------------------------------

    def overview(self, notice: str | None = None) -> Card:
        select = ui.Select(
            placeholder="Choose a module",
            options=[discord.SelectOption(label=title, value=key, description=blurb[:100]) for key, (title, blurb, _) in MODULES.items()],
        )

        async def pick(interaction: discord.Interaction) -> None:
            await edit(interaction, self.module(select.values[0]))

        select.callback = pick
        export = button("Export", icon="download")
        import_ = button("Import", icon="file")
        export.callback = self.export
        import_.callback = self.import_prompt
        return self.card(
            title="Fiordland configuration",
            description=notice or "Every setting for this server. Changes apply at once.",
            blocks=[text.overview_lines(self.bot, self.guild)],
            actions=[select, export, import_],
            thumbnail=self.guild.icon.url if self.guild.icon else None,
        )

    def module(self, name: str, notice: str | None = None) -> Card:
        title, blurb, _ = MODULES[name]
        settings = module_settings(name)
        lines = [f"**{s.label}**\n-# {s.help}\n{self.value(s)}" if s.help else f"**{s.label}**\n{self.value(s)}" for s in settings]
        problems = text.diagnose(self.bot, self.guild, name)

        blocks: list = []
        if notice:
            blocks.append(notice)
        if problems:
            blocks.append("**Needs attention**\n" + "\n".join(f"- {p}" for p in problems))
        blocks.append("\n\n".join(lines))

        select = ui.Select(
            placeholder="Change a setting",
            options=[
                discord.SelectOption(label=s.label[:100], value=s.key, description=clip(text.short_value(s, self.bot.settings.get(self.guild.id, s.key), self.guild), 100))
                for s in settings[:25]
            ],
        )

        async def pick(interaction: discord.Interaction) -> None:
            await self.open_setting(interaction, select.values[0], name)

        select.callback = pick
        controls: list[ui.Item] = [select]
        for extra in EXTRAS.get(name, []):
            item = button(extra.label, icon=extra.icon)

            async def run(interaction: discord.Interaction, handler=extra.handler) -> None:
                await handler(interaction, self)

            item.callback = run
            controls.append(item)
        reset = button("Reset module", icon="refresh", style=discord.ButtonStyle.danger)

        async def reset_callback(interaction: discord.Interaction) -> None:
            await self.bot.settings.reset_module(self.guild.id, name)
            await edit(interaction, self.module(name, "Reset to defaults."))

        reset.callback = reset_callback
        controls += [self.back_button(self.overview), reset]
        return self.card(title=title, description=blurb, blocks=blocks, actions=controls)

    # Editing -----------------------------------------------------------------------------------

    async def open_setting(self, interaction: discord.Interaction, key: str, module: str) -> None:
        setting = SCHEMA[key]
        current = self.bot.settings.get(self.guild.id, key)
        back = lambda notice=None: self.module(module, notice)  # noqa: E731

        if setting.kind is Kind.BOOL:
            await self.set(key, not current)
            await edit(interaction, back(f"{setting.label} is now {'on' if not current else 'off'}."))
        elif setting.kind in (Kind.TEXT, Kind.LONGTEXT, Kind.INT, Kind.DURATION):
            await self.prompt(interaction, setting, current, back)
        elif setting.kind is Kind.CHOICE:
            await edit(interaction, self.choice_editor(setting, current, back))
        elif setting.kind is Kind.EVENTS:
            await edit(interaction, self.events_editor(setting, next(iter(CATEGORIES)), back))
        elif setting.kind is Kind.JSON:
            extra = next((e for e in EXTRAS.get(module, []) if e.label.startswith("Edit")), None)
            if extra:
                await extra.handler(interaction, self)
            else:
                await fail(interaction, "This setting is edited from its own page.")
        else:
            await edit(interaction, self.picker(setting, current, back))

    async def prompt(self, interaction: discord.Interaction, setting: Setting, current, back) -> None:
        if setting.kind is Kind.DURATION:
            shown, hint = format_duration(current).replace(" ", ""), "For example 90s, 10m, 2h or 1d"
        elif setting.kind is Kind.INT:
            shown, hint = str(current), f"A number from {setting.minimum or 0}" + (f" to {setting.maximum}" if setting.maximum is not None else "")
        else:
            shown, hint = str(current), setting.help
        long = setting.kind is Kind.LONGTEXT
        limit = 4000 if long else 300

        async def submit(modal_interaction: discord.Interaction, values: dict[str, str]) -> None:
            raw = values["value"].strip()
            try:
                if setting.kind is Kind.DURATION:
                    delta = parse_duration(raw)
                    if delta is None:
                        raise SettingError(f"{setting.label} needs a length such as 10m or 2h.")
                    value = int(delta.total_seconds())
                elif setting.kind is Kind.INT:
                    value = int(raw)
                else:
                    value = raw
                await self.set(setting.key, value)
            except SettingError as error:
                await fail(modal_interaction, str(error))
                return
            except ValueError:
                await fail(modal_interaction, f"{setting.label} must be a number.")
                return
            await edit(modal_interaction, back(f"{setting.label} saved."))

        await forms.ask(interaction, setting.label, [forms.Text("value", setting.label[:45], value=shown, style="long" if long else "short", required=setting.kind is not Kind.LONGTEXT and setting.kind is not Kind.TEXT, max_length=limit, hint=hint[:100] if hint else None)], submit)

    def choice_editor(self, setting: Setting, current: str, back) -> Card:
        select = ui.Select(options=[discord.SelectOption(label=c.capitalize(), value=c, default=c == current) for c in setting.choices], placeholder=setting.label)

        async def pick(interaction: discord.Interaction) -> None:
            await self.set(setting.key, select.values[0])
            await edit(interaction, back(f"{setting.label} saved."))

        select.callback = pick
        return self.card(title=setting.label, description=setting.help, actions=[select, self.back_button(back)])

    def picker(self, setting: Setting, current, back) -> Card:
        """Channel, category or role picker."""
        kind = setting.kind
        multi = kind in (Kind.CHANNELS, Kind.ROLES)
        ids = list(current) if multi else ([current] if current else [])
        if kind in (Kind.ROLE, Kind.ROLES):
            roles = [self.guild.get_role(i) for i in ids]
            select: ui.Item = ui.RoleSelect(placeholder=setting.label, min_values=0, max_values=25 if multi else 1, default_values=[r for r in roles if r])
        else:
            channels = [self.guild.get_channel(i) for i in ids]
            select = ui.ChannelSelect(placeholder=setting.label, min_values=0, max_values=25 if multi else 1, channel_types=CHANNEL_TYPES[kind], default_values=[c for c in channels if c])

        async def pick(interaction: discord.Interaction) -> None:
            chosen = [item.id for item in select.values]
            await self.set(setting.key, chosen if multi else (chosen[0] if chosen else None))
            await edit(interaction, back(f"{setting.label} saved."))

        select.callback = pick
        clear = button("Clear", icon="trash", style=discord.ButtonStyle.danger)

        async def clear_callback(interaction: discord.Interaction) -> None:
            await self.set(setting.key, [] if multi else None)
            await edit(interaction, back(f"{setting.label} cleared."))

        clear.callback = clear_callback
        return self.card(title=setting.label, description=f"{setting.help}\n\nCurrent: {text.value_text(setting, current, self.guild)}", actions=[select, self.back_button(back), clear])

    def events_editor(self, setting: Setting, category: str, back) -> Card:
        enabled = set(self.bot.settings.get(self.guild.id, setting.key))
        in_category = by_category(category)

        cats = ui.Select(placeholder="Category", options=[discord.SelectOption(label=label, value=key, default=key == category) for key, label in CATEGORIES.items()])

        async def switch(interaction: discord.Interaction) -> None:
            await edit(interaction, self.events_editor(setting, cats.values[0], back))

        cats.callback = switch
        events = ui.Select(
            placeholder="Events to log",
            min_values=0,
            max_values=len(in_category),
            options=[discord.SelectOption(label=e.label, value=e.key, default=e.key in enabled) for e in in_category],
        )

        async def choose(interaction: discord.Interaction) -> None:
            keys = {e.key for e in in_category}
            await self.set(setting.key, sorted((enabled - keys) | set(events.values)))
            await edit(interaction, self.events_editor(setting, category, back))

        events.callback = choose
        all_on = button("Enable all", icon="check")
        all_off = button("Disable all", icon="cross")

        async def set_all(interaction: discord.Interaction, on: bool) -> None:
            keys = {e.key for e in in_category}
            await self.set(setting.key, sorted((enabled - keys) | (keys if on else set())))
            await edit(interaction, self.events_editor(setting, category, back))

        all_on.callback = lambda i: set_all(i, True)
        all_off.callback = lambda i: set_all(i, False)
        on_count = sum(1 for e in in_category if e.key in enabled)
        return self.card(
            title=f"Logged events: {CATEGORIES[category]}",
            description=f"{on_count} of {len(in_category)} enabled in this category, {len(enabled)} in total.",
            actions=[cats, events, all_on, all_off, self.back_button(back)],
        )

    # Export and import ------------------------------------------------------------------------------

    async def export(self, interaction: discord.Interaction) -> None:
        data = await self.bot.settings.export(self.guild.id)
        payload = json.dumps(data, indent=2).encode()
        await send(interaction, ok(f"Exported {len(data)} changed settings. Import the file on any server to copy them."), ephemeral=True, file=discord.File(io.BytesIO(payload), filename=f"fiordland-config-{self.guild.id}.json"))

    async def import_prompt(self, interaction: discord.Interaction) -> None:
        upload = ui.FileUpload(required=True, min_values=1, max_values=1)
        modal = ui.Modal(title="Import configuration", timeout=900)
        modal.add_item(ui.Label(text="Config file", description="A file made with Export. Channel and role ids only work on the same server.", component=upload))

        async def submit(modal_interaction: discord.Interaction) -> None:
            attachment = upload.values[0]
            if attachment.size > 200_000:
                await fail(modal_interaction, "That file is too large.")
                return
            try:
                data = json.loads((await attachment.read()).decode())
                if not isinstance(data, dict):
                    raise ValueError
            except (ValueError, UnicodeDecodeError):
                await fail(modal_interaction, "That is not a valid config file.")
                return
            applied, rejected = await self.bot.settings.import_(self.guild.id, data)
            note = f"Imported {applied} settings." + (f" Skipped {len(rejected)}: {', '.join(rejected[:6])}." if rejected else "")
            await edit(modal_interaction, self.overview(note))

        modal.on_submit = submit
        await interaction.response.send_modal(modal)


class Config(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot

    @app_commands.command(description="Open the server configuration panel")
    @app_commands.default_permissions(manage_guild=True)
    @guild_only()
    @admin_only()
    async def config(self, interaction: discord.Interaction) -> None:
        panel = Panel(self.bot, interaction.guild, interaction.user.id)
        await send(interaction, panel.overview(), ephemeral=True)


async def setup(bot) -> None:
    await bot.add_cog(Config(bot))
