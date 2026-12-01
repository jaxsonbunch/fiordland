"""Cards for moderation: cases, history and the notice sent to members."""

from __future__ import annotations

from collections.abc import Sequence

from .. import theme
from ..services.cases import Case
from ..text import clip, format_duration, ts
from ..ui.kit import Card, fields, stats
from ..ui.persistent import action_button


ACTION_STYLE = {
    "warn": ("Warning", theme.WARN, "warn"),
    "timeout": ("Timeout", theme.WARN, "timeout"),
    "untimeout": ("Timeout removed", theme.OK, "check"),
    "kick": ("Kick", theme.WARN, "kick"),
    "ban": ("Ban", theme.DANGER, "ban"),
    "tempban": ("Temporary ban", theme.DANGER, "ban"),
    "unban": ("Unban", theme.OK, "check"),
    "softban": ("Softban", theme.DANGER, "ban"),
    "note": ("Note", theme.MUTED, "edit"),
}

PAST = {"warn": "warned", "timeout": "timed out", "untimeout": "had the timeout removed", "kick": "kicked", "ban": "banned", "tempban": "banned", "unban": "unbanned", "softban": "softbanned", "note": "given a note"}


def label(action: str) -> str:
    return ACTION_STYLE[action][0]


def case_card(case: Case, *, member: str, member_id: int, moderator: str, avatar: str | None = None, controls: bool = True) -> Card:
    name, accent, _ = ACTION_STYLE[case.action]
    rows: list[tuple[str, object]] = [
        ("Member", f"{member} (`{member_id}`)"),
        ("Moderator", moderator if case.source == "bot" else f"{moderator}, from the audit log"),
        ("Reason", clip(case.reason or "No reason given.", 900)),
    ]
    if case.expires_at:
        rows.append(("Ends", f"{ts(case.expires_at, 'f')} ({ts(case.expires_at, 'R')})"))
    actions = []
    if controls:
        actions = [
            action_button("Edit reason", "moderation", "case_edit", case.number, icon="edit"),
            action_button("History", "moderation", "history", f"{case.user_id}.0", icon="history"),
        ]
    return Card(
        title=f"Case {case.number}: {name}",
        accent=accent,
        thumbnail=avatar,
        blocks=fields(rows),
        footer=f"Case {case.number}   {ts(case.created_at, 'f')}",
        actions=actions,
    )


def history_card(member: str, member_id: int, cases: Sequence[Case], *, total: int, active_warnings: int, avatar: str | None = None, page: int = 0, per_page: int = 6, controls: bool = True) -> Card:
    if not cases:
        lines = ["No cases on record."]
    else:
        lines = []
        for case in cases:
            name = label(case.action)
            reason = clip(case.reason or "No reason given.", 90)
            lines.append(f"**#{case.number}** {name}   {ts(case.created_at, 'd')}\n-# {reason}")
    pages = max(1, -(-total // per_page))
    actions = []
    if controls and pages > 1:
        actions = [
            action_button("Previous", "moderation", "history", f"{member_id}.{page - 1}", icon="left", disabled=page == 0),
            action_button(f"Page {page + 1} of {pages}", "moderation", "noop", "", disabled=True),
            action_button("Next", "moderation", "history", f"{member_id}.{page + 1}", icon="right", disabled=page + 1 >= pages),
        ]
    return Card(
        title=f"History for {member}",
        description=stats([("cases", total), ("active warnings", active_warnings)]),
        accent=theme.ACCENT,
        thumbnail=avatar,
        blocks=["\n\n".join(lines)],
        footer=f"User ID {member_id}",
        actions=actions,
    )


def notice_card(guild_name: str, action: str, *, reason: str | None, case_number: int | None, duration: str | None, appeal: str, guild_icon: str | None = None) -> Card:
    name, accent, _ = ACTION_STYLE[action]
    rows = [("Server", guild_name), ("Action", name), ("Reason", clip(reason or "No reason given.", 900)), ("Length", duration)]
    return Card(
        title=f"You were {PAST[action]}",
        accent=accent,
        thumbnail=guild_icon,
        blocks=[*fields(rows), f"-# {appeal}"] if appeal else fields(rows),
        footer=f"Case {case_number}" if case_number else None,
    )


def confirm_text(action: str, member: str, case_number: int, duration_seconds: int | None = None, dm_sent: bool | None = None) -> str:
    text = f"Case {case_number}: {member} was {PAST[action]}"
    if duration_seconds:
        text += f" for {format_duration(duration_seconds)}"
    text += "."
    if dm_sent is False:
        text += " They have direct messages closed, so the notice was not delivered."
    return text


