"""Cards for suggestions, the starboard, role menus and GitHub links."""

from __future__ import annotations

import discord

from .. import theme
from ..text import clip, ts
from ..ui.kit import Card, fields, link, stats
from ..ui.persistent import action_button, action_select

STATUS = {
    "open": ("Open", theme.ACCENT),
    "approved": ("Approved", theme.OK),
    "denied": ("Denied", theme.DANGER),
    "implemented": ("Done", theme.GOLD),
}


def suggestion_card(number: int, content: str, author: str, status: str, up: int, down: int, *, avatar: str | None = None, decided_by: str | None = None, reason: str | None = None, controls: bool = True, created_at: int | None = None) -> Card:
    label, accent = STATUS[status]
    rows = [("Status", label if not decided_by else f"{label} by {decided_by}")]
    if reason:
        rows.append(("Reason", clip(reason, 500)))
    total = up + down
    approval = f"{up / total:.0%} approval" if total else "No votes yet"
    actions = []
    if status == "open" and controls:
        actions = [
            action_button(f"Agree {up}", "community", "sugvote", f"{number}.up", icon="up"),
            action_button(f"Disagree {down}", "community", "sugvote", f"{number}.down", icon="down"),
            action_button("Approve", "community", "sugdecide", f"{number}.approved", icon="check"),
            action_button("Deny", "community", "sugdecide", f"{number}.denied", icon="cross"),
        ]
    return Card(
        title=f"Suggestion {number}",
        description=f"{clip(content, 1800)}\n\n-# {author}",
        accent=accent,
        thumbnail=avatar,
        blocks=[*fields(rows), stats([("agree", up), ("disagree", down)]) + f"   {approval}"],
        footer=ts(created_at, "f") if created_at else None,
        actions=actions,
    )


def starboard_card(stars: int, author: discord.abc.User, content: str, jump_url: str, *, image: str | None = None, channel: str = "") -> Card:
    return Card(
        description=(clip(content, 1500) or "*No text*") + f"\n\n-# {author.display_name} in {channel}",
        accent=theme.GOLD,
        thumbnail=author.display_avatar.url,
        media=[image] if image else (),
        footer=f"{stars} stars",
        actions=[link("Jump to message", jump_url)],
    )


def role_menu_card(title: str, description: str, options: list[discord.SelectOption]) -> Card:
    select = action_select("community", "roles", "menu", placeholder="Pick your roles", options=options, min_values=0, max_values=len(options))
    return Card(title=title, description=description, accent=theme.ACCENT, actions=[select])


def issue_card(repo: str, data: dict) -> Card:
    is_pr = "pull_request" in data
    merged = bool((data.get("pull_request") or {}).get("merged_at"))
    state = "Merged" if merged else data["state"].capitalize()
    accent = {"Merged": 0x8E6BBF, "Open": theme.OK, "Closed": theme.DANGER}.get(state, theme.MUTED)
    labels = ", ".join(label["name"] for label in data.get("labels", [])[:6])
    rows = [("Labels", labels), ("Opened by", data["user"]["login"]), ("Comments", data.get("comments", 0))]
    body = clip((data.get("body") or "").strip().replace("\r", ""), 280)
    kind = "Pull request" if is_pr else "Issue"
    return Card(
        title=clip(data["title"], 200),
        description=f"{kind} {repo}#{data['number']}   **{state}**" + (f"\n\n{body}" if body else ""),
        accent=accent,
        blocks=fields(rows),
        actions=[link("Open on GitHub", data["html_url"], "branch")],
    )
