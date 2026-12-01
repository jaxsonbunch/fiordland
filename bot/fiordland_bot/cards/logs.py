"""Cards for the log channels.

Every log message has the same shape: a short title, who and where, the detail
as quoted text, then ids and a timestamp in the footer. Colour tells the kind of
event apart at a glance: green for things added, red for things removed or
punished, amber for changes, blue for everything else.
"""

from __future__ import annotations

from collections.abc import Sequence

from .. import theme
from ..text import clip, format_duration, ts
from ..ui.kit import Card, Field, fields

QUOTE_LIMIT = 900


def _quote(text: str | None, limit: int = QUOTE_LIMIT) -> str:
    text = (text or "").strip()
    if not text:
        return "> *empty*"
    return "\n".join("> " + line for line in clip(text, limit).splitlines())


def _footer(ids: dict[str, object], when: object | None = None) -> str:
    parts = [f"{label} {value}" for label, value in ids.items() if value is not None]
    if when is not None:
        parts.append(ts(when, "f"))
    return "   ".join(parts)


def event_card(
    title: str,
    accent: int,
    *,
    subject: str | None = None,
    avatar: str | None = None,
    blocks: Sequence[Field | str] = (),
    ids: dict[str, object] | None = None,
    when: object | None = None,
) -> Card:
    return Card(
        title=title,
        description=subject,
        accent=accent,
        thumbnail=avatar,
        blocks=list(blocks),
        footer=_footer(ids or {}, when),
    )


# Messages ------------------------------------------------------------------------

def message_deleted(author: str, author_id: int, channel_id: int, content: str | None, *, avatar: str | None, message_id: int, attachments: Sequence[str] = (), show_content: bool = True, when=None) -> Card:
    blocks: list[Field | str] = []
    if show_content:
        blocks.append(Field("Content", _quote(content)))
    if attachments:
        blocks.append(Field("Attachments", "\n".join(clip(a, 120) for a in attachments[:6])))
    return event_card("Message deleted", theme.DANGER, subject=f"{author} in <#{channel_id}>", avatar=avatar, blocks=blocks, ids={"User": author_id, "Message": message_id}, when=when)


def message_edited(author: str, author_id: int, channel_id: int, before: str | None, after: str | None, *, avatar: str | None, message_id: int, jump_url: str, show_content: bool = True, when=None) -> Card:
    blocks: list[Field | str] = []
    if show_content:
        blocks = [Field("Before", _quote(before, 700)), Field("After", _quote(after, 700))]
    return event_card("Message edited", theme.WARN, subject=f"{author} in <#{channel_id}>\n[Jump to message]({jump_url})", avatar=avatar, blocks=blocks, ids={"User": author_id, "Message": message_id}, when=when)


def messages_purged(channel_id: int, count: int, *, by: str | None = None, when=None) -> Card:
    return event_card("Messages purged", theme.DANGER, subject=f"{count} messages removed in <#{channel_id}>" + (f" by {by}" if by else ""), when=when)


# Members -----------------------------------------------------------------------------

def member_joined(name: str, user_id: int, *, avatar: str | None, created_at, count: int, is_bot: bool = False, new_account: bool = False, when=None) -> Card:
    rows = [("Account created", f"{ts(created_at, 'D')} ({ts(created_at, 'R')})"), ("Members", f"{count:,}")]
    blocks: list[Field | str] = fields(rows)
    if new_account:
        blocks.append("-# This account is less than a week old.")
    return event_card("Member joined" + (" (bot)" if is_bot else ""), theme.OK, subject=f"{name} (<@{user_id}>)", avatar=avatar, blocks=blocks, ids={"User": user_id}, when=when)


def member_left(name: str, user_id: int, *, avatar: str | None, joined_at, roles: Sequence[str], count: int, when=None) -> Card:
    rows = [("Joined", f"{ts(joined_at, 'D')} ({ts(joined_at, 'R')})" if joined_at else None), ("Roles", ", ".join(roles[:15]) if roles else None), ("Members", f"{count:,}")]
    return event_card("Member left", theme.DANGER, subject=f"{name} (<@{user_id}>)", avatar=avatar, blocks=fields(rows), ids={"User": user_id}, when=when)


def nickname_changed(name: str, user_id: int, before: str | None, after: str | None, *, avatar: str | None, when=None) -> Card:
    return event_card("Nickname changed", theme.WARN, subject=f"{name} (<@{user_id}>)", avatar=avatar, blocks=fields([("Before", before or "None"), ("After", after or "None")]), ids={"User": user_id}, when=when)


def roles_changed(name: str, user_id: int, added: Sequence[str], removed: Sequence[str], *, avatar: str | None, by: str | None = None, when=None) -> Card:
    rows = [("Added", ", ".join(added) if added else None), ("Removed", ", ".join(removed) if removed else None), ("Changed by", by)]
    return event_card("Roles changed", theme.WARN, subject=f"{name} (<@{user_id}>)", avatar=avatar, blocks=fields(rows), ids={"User": user_id}, when=when)


def profile_changed(name: str, user_id: int, what: str, *, avatar: str | None, when=None) -> Card:
    return event_card("Profile changed", theme.ACCENT, subject=f"{name} (<@{user_id}>)\nChanged their {what}.", avatar=avatar, ids={"User": user_id}, when=when)


def member_boosted(name: str, user_id: int, *, started: bool, avatar: str | None, when=None) -> Card:
    return event_card("Server boosted" if started else "Boost ended", theme.OK if started else theme.MUTED, subject=f"{name} (<@{user_id}>)", avatar=avatar, ids={"User": user_id}, when=when)


# Server ------------------------------------------------------------------------------------

def object_event(kind: str, verb: str, name: str, object_id: int, accent: int, *, rows: Sequence[tuple[str, object]] = (), by: str | None = None, when=None) -> Card:
    rows = [*rows, ("By", by)]
    return event_card(f"{kind} {verb}", accent, subject=name, blocks=fields(rows), ids={"ID": object_id}, when=when)


def changes_card(kind: str, name: str, object_id: int, changes: Sequence[tuple[str, str, str]], *, by: str | None = None, when=None) -> Card:
    lines = [f"**{label}**\n{clip(before, 120)}  to  {clip(after, 120)}" for label, before, after in changes[:12]]
    blocks: list[Field | str] = ["\n\n".join(lines)]
    if by:
        blocks.append(Field("Changed by", by))
    return event_card(f"{kind} changed", theme.WARN, subject=name, blocks=blocks, ids={"ID": object_id}, when=when)


def invite_event(created: bool, code: str, channel_id: int | None, inviter: str | None, *, max_uses: int | None = None, max_age: int | None = None, uses: int | None = None, when=None) -> Card:
    rows = [
        ("Code", f"`{code}`"),
        ("Channel", f"<#{channel_id}>" if channel_id else None),
        ("Created by", inviter),
        ("Uses", "Unlimited" if created and not max_uses else (str(max_uses) if created else (str(uses) if uses is not None else None))),
        ("Expires", format_duration(max_age) if created and max_age else ("Never" if created else None)),
    ]
    return event_card("Invite created" if created else "Invite deleted", theme.OK if created else theme.DANGER, blocks=fields(rows), when=when)


# Voice ------------------------------------------------------------------------------------------

def voice_event(kind: str, name: str, user_id: int, detail: str, *, avatar: str | None, accent: int = theme.ACCENT, when=None) -> Card:
    return event_card(kind, accent, subject=f"{name} (<@{user_id}>)\n{detail}", avatar=avatar, ids={"User": user_id}, when=when)


# Automod -----------------------------------------------------------------------------------------

def automod_action(name: str, user_id: int, channel_id: int, rule: str, action: str, content: str | None, *, avatar: str | None, when=None) -> Card:
    rows = [("Rule", rule), ("Action", action)]
    blocks: list[Field | str] = fields(rows)
    if content:
        blocks.append(Field("Message", _quote(content, 500)))
    return event_card("Automod", theme.WARN, subject=f"{name} in <#{channel_id}>", avatar=avatar, blocks=blocks, ids={"User": user_id}, when=when)


def raid_alert(joins: int, window: int, *, names: Sequence[str] = ()) -> Card:
    blocks: list[Field | str] = []
    if names:
        blocks.append(Field("Recent joins", ", ".join(names[:12])))
    return event_card("Possible raid", theme.DANGER, subject=f"{joins} accounts joined in {window} seconds.", blocks=blocks)
