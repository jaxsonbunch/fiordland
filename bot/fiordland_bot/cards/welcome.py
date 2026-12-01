"""Cards for greetings and verification."""

from __future__ import annotations

from .. import theme
from ..ui.kit import Card, link
from ..ui.persistent import action_button


def welcome_card(text: str, *, avatar: str | None = None, with_image: bool = False, links: list[tuple[str, str, str]] = ()) -> Card:
    """links is a list of (label, url, icon)."""
    return Card(
        description=text,
        accent=theme.ACCENT,
        thumbnail=None if with_image else avatar,
        media=["attachment://welcome.png"] if with_image else (),
        actions=[link(label, url, icon) for label, url, icon in links],
    )


def leave_card(text: str) -> Card:
    return Card(description=text, accent=theme.MUTED)


def dm_card(text: str, server: str, icon: str | None = None) -> Card:
    return Card(title=f"Welcome to {server}", description=text, accent=theme.ACCENT, thumbnail=icon)


def verify_card(server: str, *, rules_url: str | None = None) -> Card:
    actions = [action_button("Verify", "welcome", "verify", icon="check", style=_primary())]
    if rules_url:
        actions.append(link("Read the rules", rules_url, "book"))
    return Card(
        title="Verify to join the server",
        description=f"Press the button below to get access to {server}. It takes one click, and it keeps bots and raid accounts out.",
        accent=theme.ACCENT,
        actions=actions,
    )


def _primary():
    import discord

    return discord.ButtonStyle.primary
