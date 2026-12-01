"""Cards for tickets: the panel, the ticket itself, logs and the notices around closing."""

from __future__ import annotations

from collections.abc import Sequence

import discord

from .. import theme
from ..services.tickets import PRIORITIES, Ticket
from ..text import clip, format_duration, ts
from ..ui.kit import Card, Field, fields
from ..ui.persistent import action_button, action_select

PRIORITY_LABEL = {"low": "Low", "normal": "Normal", "high": "High", "urgent": "Urgent"}


def panel_card(categories: Sequence[dict], guild_name: str, guild_icon: str | None = None) -> Card:
    lines = "\n".join(f"**{c['label']}**\n-# {c.get('description', '')}" for c in categories)
    select = action_select(
        "tickets", "open", placeholder="Open a ticket",
        options=[discord.SelectOption(label=c["label"][:100], value=c["id"], description=(c.get("description") or "")[:100] or None) for c in categories[:25]],
    )
    return Card(
        title=f"Contact the {guild_name} team",
        description="For help installing or using Fiordland, ask in the support channel first. A ticket is for things only the maintainers can sort out.",
        thumbnail=guild_icon,
        blocks=[lines, "-# Tickets are private. Staff are volunteers, so please give us a day."],
        actions=[select],
    )


def ticket_card(ticket: Ticket, category: dict, opener: str, avatar: str | None, *, claimer: str | None = None, closed: bool = False) -> Card:
    answers = []
    for question in category.get("questions", []):
        value = ticket.answers.get(question["id"])
        if value:
            answers.append(Field(question["label"], clip(value, 900)))
    rows = [("Opened by", opener), ("Claimed by", claimer or "Not claimed yet"), ("Priority", PRIORITY_LABEL[ticket.priority])]
    blocks: list = [*fields(rows), *answers]
    if category.get("notice"):
        blocks.append(f"-# {category['notice']}")
    accent = theme.DANGER if ticket.priority == "urgent" else theme.ACCENT
    actions = []
    if not closed:
        actions = [
            action_button("Claim", "tickets", "claim", ticket.id, icon="user", disabled=bool(claimer)),
            action_button("Close", "tickets", "close", ticket.id, icon="lock", style=discord.ButtonStyle.danger),
            action_button("Add member", "tickets", "add", ticket.id, icon="plus"),
            action_button("Remove member", "tickets", "remove", ticket.id, icon="minus"),
            action_button("Transcript", "tickets", "transcript", ticket.id, icon="file"),
            action_select(
                "tickets", "priority", ticket.id, placeholder="Set priority",
                options=[discord.SelectOption(label=PRIORITY_LABEL[p], value=p, default=p == ticket.priority) for p in PRIORITIES],
            ),
        ]
    return Card(title=f"{category['label']}", description=f"Ticket {ticket.number:04d}", accent=accent, thumbnail=avatar, blocks=blocks, footer=f"Opened {ts(ticket.created_at, 'f')}", actions=actions)


def closing_card(reason: str | None, closer: str, seconds: int) -> Card:
    blocks = fields([("Closed by", closer), ("Reason", reason or "No reason given.")])
    return Card(title="Closing this ticket", description=f"The channel is deleted in {seconds} seconds. A transcript is kept for staff.", accent=theme.MUTED, blocks=blocks)


def log_open(ticket: Ticket, category: dict, opener: str, avatar: str | None, channel_id: int) -> Card:
    return Card(
        title=f"Ticket {ticket.number:04d} opened", accent=theme.OK, thumbnail=avatar,
        blocks=fields([("Member", f"{opener} (<@{ticket.opener_id}>)"), ("Category", category["label"]), ("Channel", f"<#{channel_id}>")]),
        footer=f"Ticket {ticket.id}   {ts(ticket.created_at, 'f')}",
    )


def log_claim(ticket: Ticket, claimer: str, *, released: bool = False) -> Card:
    return Card(title=f"Ticket {ticket.number:04d} {'released' if released else 'claimed'}", accent=theme.ACCENT, description=f"{claimer} {'released' if released else 'claimed'} <#{ticket.channel_id}>.")


def log_edit(ticket: Ticket, what: str, by: str) -> Card:
    return Card(title=f"Ticket {ticket.number:04d} changed", accent=theme.WARN, description=f"{by}: {what}", footer=f"Ticket {ticket.id}")


def log_close(ticket: Ticket, category: dict, opener: str, closer: str, *, messages: int, duration: int, reason: str | None, files: bool) -> Card:
    rows = [
        ("Member", f"{opener} (<@{ticket.opener_id}>)"), ("Category", category["label"]), ("Closed by", closer), ("Reason", reason or "No reason given."),
        ("Open for", format_duration(duration)), ("Messages", f"{messages:,}"), ("Claimed by", f"<@{ticket.claimed_by}>" if ticket.claimed_by else None),
    ]
    return Card(title=f"Ticket {ticket.number:04d} closed", accent=theme.DANGER, blocks=fields(rows), footer=("Transcript attached" if files else "No transcript") + f"   Ticket {ticket.id}")


def log_rating(ticket: Ticket, stars: int) -> Card:
    return Card(title=f"Ticket {ticket.number:04d} rated", accent=theme.GOLD, description=f"{stars} out of 5 from <@{ticket.opener_id}>.")


def dm_closed(guild_name: str, ticket: Ticket, reason: str | None, *, ask_rating: bool, has_transcript: bool) -> Card:
    actions = [action_button(str(n), "tickets", "rate", f"{ticket.id}.{n}", icon="star") for n in range(1, 6)] if ask_rating else []
    blocks = fields([("Ticket", f"{ticket.number:04d}"), ("Reason", reason or "No reason given.")])
    if has_transcript:
        blocks.append("-# A transcript is attached.")
    if ask_rating:
        blocks.append("How was the help? Pick a number from 1 to 5.")
    return Card(title=f"Your ticket in {guild_name} was closed", accent=theme.MUTED, blocks=blocks, actions=actions)


def ticket_list_card(tickets: Sequence[Ticket], names: dict[int, str]) -> Card:
    if not tickets:
        return Card(description="No open tickets.")
    lines = [f"**{t.number:04d}** <#{t.channel_id}>   {names.get(t.opener_id, t.opener_id)}   {PRIORITY_LABEL[t.priority]}\n-# {t.category}, opened {ts(t.created_at, 'R')}" + (f", claimed by <@{t.claimed_by}>" if t.claimed_by else "") for t in tickets[:15]]
    return Card(title="Open tickets", description=f"{len(tickets)} open", blocks=["\n\n".join(lines)])
