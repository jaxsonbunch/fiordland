"""Replying to interactions.

One rule runs through the whole bot: anything that is for a single person, or
only for staff, is sent privately. Only things meant for the room are public.
"""

from __future__ import annotations

from typing import Any

import discord
from discord import ui

from .ui import kit

NO_MENTIONS = discord.AllowedMentions.none()


async def send(
    interaction: discord.Interaction,
    view: ui.LayoutView | None = None,
    *,
    ephemeral: bool = True,
    **kwargs: Any,
) -> discord.Message | None:
    """Respond or follow up, whichever is still allowed."""
    kwargs.setdefault("allowed_mentions", NO_MENTIONS)
    if view is not None:
        kwargs["view"] = view
    if interaction.response.is_done():
        return await interaction.followup.send(ephemeral=ephemeral, wait=True, **kwargs)
    await interaction.response.send_message(ephemeral=ephemeral, **kwargs)
    return None


async def edit(interaction: discord.Interaction, view: ui.LayoutView | None = None, **kwargs: Any) -> None:
    """Replace the message a component sits on."""
    kwargs.setdefault("allowed_mentions", NO_MENTIONS)
    if view is not None:
        kwargs["view"] = view
    if interaction.response.is_done():
        await interaction.edit_original_response(**kwargs)
    else:
        await interaction.response.edit_message(**kwargs)


async def defer(interaction: discord.Interaction, *, ephemeral: bool = True, thinking: bool = True) -> None:
    if not interaction.response.is_done():
        await interaction.response.defer(ephemeral=ephemeral, thinking=thinking)


async def fail(interaction: discord.Interaction, text: str) -> None:
    await send(interaction, kit.error(text), ephemeral=True)


async def done(interaction: discord.Interaction, text: str, *, ephemeral: bool = True) -> None:
    await send(interaction, kit.ok(text), ephemeral=ephemeral)
