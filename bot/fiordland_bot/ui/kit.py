"""Card builder on top of Discord's component layouts.

Every message the bot sends is built here so the look stays consistent: a
container with an accent edge, a title, quiet small labels over values,
and a row of actions at the bottom. Nothing in this module talks to Discord.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import discord
from discord import ui

from .. import theme
from ..emoji import emojis
from ..text import clip

MAX_ACTION_ROWS = 5
BUTTONS_PER_ROW = 5


@dataclass(frozen=True)
class Field:
    """A labelled value shown in small text over the value."""

    label: str
    value: str

    def render(self) -> str:
        return f"-# {self.label}\n{self.value}"


def fields(rows: Iterable[tuple[str, object]]) -> list[Field]:
    """Turn (label, value) pairs into fields, dropping the empty ones."""
    return [Field(label, str(value)) for label, value in rows if value not in (None, "")]


def link(label: str, url: str, icon: str | None = None) -> ui.Button:
    return ui.Button(style=discord.ButtonStyle.link, label=label, url=url, emoji=emojis.partial(icon) if icon else None)


def button(
    label: str | None = None,
    *,
    icon: str | None = None,
    style: discord.ButtonStyle = discord.ButtonStyle.secondary,
    custom_id: str | None = None,
    disabled: bool = False,
) -> ui.Button:
    kwargs = {"style": style, "label": label, "disabled": disabled, "emoji": emojis.partial(icon) if icon else None}
    if custom_id:
        kwargs["custom_id"] = custom_id
    return ui.Button(**kwargs)


def rows(items: Sequence[ui.Item]) -> list[ui.ActionRow]:
    """Pack buttons into action rows. Selects always take a row to themselves."""
    out: list[ui.ActionRow] = []
    current: list[ui.Item] = []
    for item in items:
        full_width = isinstance(item, (ui.Select, ui.ChannelSelect, ui.RoleSelect, ui.UserSelect, ui.MentionableSelect))
        if full_width:
            if current:
                out.append(ui.ActionRow(*current))
                current = []
            out.append(ui.ActionRow(item))
            continue
        current.append(item)
        if len(current) == BUTTONS_PER_ROW:
            out.append(ui.ActionRow(*current))
            current = []
    if current:
        out.append(ui.ActionRow(*current))
    return out[:MAX_ACTION_ROWS]


class Card(ui.LayoutView):
    """A single container message.

    title        shown as a heading
    description  body text under the title
    thumbnail    small image on the right of the header
    blocks       Field objects or plain strings, separated from the header
    media        image urls shown as a gallery below the text
    footer       quiet line at the bottom
    actions      buttons and selects, packed into rows below the container
    inside       when True the actions sit inside the container
    owner_id     when set, only this user may press the controls
    """

    def __init__(
        self,
        *,
        title: str | None = None,
        description: str | None = None,
        accent: int | None = theme.ACCENT,
        thumbnail: str | None = None,
        blocks: Sequence[Field | str] = (),
        media: Sequence[str] = (),
        footer: str | None = None,
        actions: Sequence[ui.Item] = (),
        inside: bool = True,
        timeout: float | None = None,
        owner_id: int | None = None,
    ) -> None:
        super().__init__(timeout=timeout)
        self.owner_id = owner_id
        children: list[ui.Item] = []

        head = [f"## {title}"] if title else []
        if description:
            head.append(description)
        if head:
            text = clip("\n".join(head), theme.TEXT_DISPLAY_LIMIT - 200)
            if thumbnail:
                children.append(ui.Section(text, accessory=ui.Thumbnail(thumbnail)))
            else:
                children.append(ui.TextDisplay(text))

        if blocks:
            if children:
                children.append(ui.Separator(spacing=discord.SeparatorSpacing.small))
            rendered = [b.render() if isinstance(b, Field) else b for b in blocks]
            budget = max(300, (theme.TEXT_DISPLAY_LIMIT - 400 - sum(len(c.content) if isinstance(c, ui.TextDisplay) else 600 for c in children)) // max(1, len(rendered)))
            children.append(ui.TextDisplay("\n\n".join(clip(r, budget) for r in rendered)))

        if media:
            children.append(ui.MediaGallery(*[discord.MediaGalleryItem(url) for url in media[:10]]))

        if footer:
            children.append(ui.Separator(visible=False))
            children.append(ui.TextDisplay(f"-# {clip(footer, 300)}"))

        action_rows = rows(actions)
        if action_rows and inside:
            children.append(ui.Separator(visible=False))
            children.extend(action_rows)

        self.container = ui.Container(*children, accent_colour=accent)
        self.add_item(self.container)
        if action_rows and not inside:
            for row in action_rows:
                self.add_item(row)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.owner_id is None or interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message("This panel belongs to someone else. Run the command yourself to open your own.", ephemeral=True)
        return False


def notice(text: str, *, kind: str = "info") -> Card:
    """A one-line status card: success, failure or plain information."""
    accent, icon = {
        "ok": (theme.OK, "check"),
        "error": (theme.DANGER, "cross"),
        "warn": (theme.WARN, "warn"),
        "info": (theme.ACCENT, "info"),
    }[kind]
    glyph = emojis(icon)
    body = f"{glyph} {text}" if glyph else text
    return Card(description=body, accent=accent)


def ok(text: str) -> Card:
    return notice(text, kind="ok")


def error(text: str) -> Card:
    return notice(text, kind="error")


def warn(text: str) -> Card:
    return notice(text, kind="warn")


def info(text: str) -> Card:
    return notice(text, kind="info")


def stats(rows: Iterable[tuple[str, object]]) -> str:
    """A line of label and bold value pairs.

    stats([("size", "2.8 GB"), ("released", "2026.11.23")]) renders as
    Size **2.8 GB**   Released **2026.11.23**
    """
    return "   ".join(f"{label.capitalize()} **{value}**" for label, value in rows if value not in (None, ""))
