"""Buttons and selects that keep working after the bot restarts.

A custom id looks like fl:<cog>:<action>:<arg>. When it is pressed the bot finds
the cog with that name and calls its on_<action>(interaction, arg) method. The
same item is used when the message is first sent and when it is revived after a
restart, so there is only one code path.
"""

from __future__ import annotations

import logging
import re

import discord
from discord import ui

from ..emoji import emojis
from ..respond import fail

log = logging.getLogger(__name__)

_ID = r"(?P<cog>[a-z]+):(?P<action>[a-z_]+):(?P<arg>[\w.-]*)"


async def _route(interaction: discord.Interaction, cog: str, action: str, arg: str) -> None:
    target = interaction.client.get_cog(cog.capitalize())
    handler = getattr(target, f"on_{action}", None)
    if handler is None:
        log.warning("no handler for %s:%s", cog, action)
        await fail(interaction, "That button is no longer connected to anything.")
        return
    await handler(interaction, arg)


class ActionButton(ui.DynamicItem[ui.Button], template=r"fl:" + _ID):
    def __init__(self, item: ui.Button, cog: str, action: str, arg: str) -> None:
        super().__init__(item)
        self.cog, self.action, self.arg = cog, action, arg

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: ui.Button, match: re.Match[str], /) -> ActionButton:
        return cls(item, match["cog"], match["action"], match["arg"])

    async def callback(self, interaction: discord.Interaction) -> None:
        await _route(interaction, self.cog, self.action, self.arg)


class ActionSelect(ui.DynamicItem[ui.Select], template=r"fl:s:" + _ID):
    def __init__(self, item: ui.Select, cog: str, action: str, arg: str) -> None:
        super().__init__(item)
        self.cog, self.action, self.arg = cog, action, arg

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: ui.Select, match: re.Match[str], /) -> ActionSelect:
        return cls(item, match["cog"], match["action"], match["arg"])

    async def callback(self, interaction: discord.Interaction) -> None:
        await _route(interaction, self.cog, self.action, self.arg)


def action_button(
    label: str | None,
    cog: str,
    action: str,
    arg: object = "",
    *,
    icon: str | None = None,
    style: discord.ButtonStyle = discord.ButtonStyle.secondary,
    disabled: bool = False,
) -> ActionButton:
    custom_id = f"fl:{cog}:{action}:{arg}"
    item = ui.Button(style=style, label=label, emoji=emojis.partial(icon) if icon else None, custom_id=custom_id, disabled=disabled)
    return ActionButton(item, cog, action, str(arg))


def action_select(
    cog: str,
    action: str,
    arg: object = "",
    *,
    placeholder: str,
    options: list[discord.SelectOption],
    min_values: int = 1,
    max_values: int = 1,
) -> ActionSelect:
    item = ui.Select(placeholder=placeholder, options=options, min_values=min_values, max_values=max_values, custom_id=f"fl:s:{cog}:{action}:{arg}")
    return ActionSelect(item, cog, action, str(arg))
