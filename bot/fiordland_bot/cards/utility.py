"""Cards for the everyday commands: info, tags and polls."""

from __future__ import annotations

from collections.abc import Sequence

import discord

from .. import theme
from ..text import clip, ts
from ..ui.kit import Card, fields, link, stats
from ..ui.persistent import action_button

BAR = 12


def user_card(member: discord.Member | discord.User, *, banner: str | None = None, badges: Sequence[str] = ()) -> Card:
    in_guild = isinstance(member, discord.Member)
    colour = member.colour.value if in_guild and member.colour.value else theme.ACCENT
    dates = [("created", ts(member.created_at, "D"))]
    extra: list[tuple[str, object]] = []
    if in_guild:
        if member.joined_at:
            dates.append(("joined", ts(member.joined_at, "D")))
        if member.premium_since:
            dates.append(("boosting since", ts(member.premium_since, "D")))
        if member.timed_out_until:
            extra.append(("Timed out until", ts(member.timed_out_until, "f")))
        roles = [r.mention for r in reversed(member.roles[1:])]
        if roles:
            more = f" and {len(roles) - 12} more" if len(roles) > 12 else ""
            extra.append((f"Roles ({len(roles)})", " ".join(roles[:12]) + more))
    if badges:
        extra.append(("Badges", ", ".join(badges)))
    handle = f"@{member.name}" + ("   Bot" if member.bot else "")
    return Card(
        title=member.display_name,
        description=f"{handle}   `{member.id}`",
        accent=colour,
        thumbnail=member.display_avatar.url,
        blocks=[stats(dates), *fields(extra)],
        media=[banner] if banner else (),
    )


def server_card(guild: discord.Guild, *, humans: int, bots: int) -> Card:
    people = [("owner", f"<@{guild.owner_id}>"), ("created", ts(guild.created_at, "D"))]
    counts = [("members", f"{humans:,}"), ("bots", bots), ("roles", len(guild.roles) - 1), ("boosts", f"{guild.premium_subscription_count} (level {guild.premium_tier})")]
    channels = [("text", len(guild.text_channels)), ("voice", len(guild.voice_channels)), ("categories", len(guild.categories))]
    return Card(
        title=guild.name,
        description=(clip(guild.description, 300) + "\n" if guild.description else "") + f"`{guild.id}`",
        accent=theme.ACCENT,
        thumbnail=guild.icon.url if guild.icon else theme.LOGO_URL,
        blocks=[stats(people), stats(counts), stats(channels)],
        media=[guild.banner.url] if guild.banner else (),
    )


def bot_card(*, servers: int, members: int, uptime: str, commands: int, python: str, library: str, version: str) -> Card:
    rows = [("Version", version), ("Servers", f"{servers:,}"), ("Members", f"{members:,}"), ("Commands", commands), ("Uptime", uptime)]
    return Card(
        title="Fiordland Bot",
        description="The bot for the Fiordland Linux community. Moderation, tickets and community tools. For help with Fiordland, ask in the support channel where people answer.",
        thumbnail=theme.LOGO_URL,
        blocks=[stats(rows), f"-# Running on Python {python} and discord.py {library}"],
        actions=[link("Website", theme.SITE, "external"), link("Source", theme.GITHUB, "branch")],
    )


def tag_card(name: str, content: str) -> Card:
    return Card(description=content, accent=theme.ACCENT)


def tag_info_card(name: str, author: str, uses: int, created_at: int, size: int) -> Card:
    return Card(title=name, accent=theme.ACCENT, blocks=[stats([("author", author), ("uses", f"{uses:,}"), ("created", ts(created_at, "D")), ("length", f"{size} characters")])])


def tag_list_card(names: Sequence[str]) -> Card:
    if not names:
        return Card(title="Tags", description="There are no tags yet. Staff can add one with `/tag create`.", accent=theme.MUTED)
    return Card(title=f"Tags ({len(names)})", description=", ".join(f"`{n}`" for n in names), accent=theme.ACCENT, footer="Use /tag name to post one")


def poll_card(poll_id: int, question: str, options: Sequence[str], counts: Sequence[int], *, closed: bool, multi: bool, ends_at: int | None, author: str) -> Card:
    total = sum(counts)
    voters = total
    lines = []
    for index, (option, count) in enumerate(zip(options, counts)):
        share = count / total if total else 0
        filled = round(share * BAR)
        lines.append(f"**{clip(option, 80)}**\n{'▰' * filled}{'▱' * (BAR - filled)}  {count} ({share:.0%})")
    status = "Closed" if closed else (f"Closes {ts(ends_at, 'R')}" if ends_at else "Open")
    actions = []
    if not closed:
        for index, option in enumerate(options):
            actions.append(action_button(clip(option, 40), "poll", "vote", f"{poll_id}.{index}"))
        actions.append(action_button("End poll", "poll", "end", poll_id, icon="stop"))
    return Card(
        title=question,
        description="\n\n".join(lines),
        accent=theme.MUTED if closed else theme.ACCENT,
        footer=f"{status}. {voters} {'vote' if voters == 1 else 'votes'}. {'Pick several' if multi else 'Pick one'}. Started by {author}",
        actions=actions,
    )
