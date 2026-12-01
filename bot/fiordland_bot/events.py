"""The catalogue of things the bot can log."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LogEvent:
    key: str
    category: str
    label: str
    default: bool = True


CATEGORIES: dict[str, str] = {
    "moderation": "Moderation",
    "message": "Messages",
    "member": "Members",
    "server": "Server",
    "voice": "Voice",
    "ticket": "Tickets",
    "automod": "Automod",
}

EVENTS: tuple[LogEvent, ...] = (
    LogEvent("case_created", "moderation", "Moderation cases"),
    LogEvent("member_ban", "moderation", "Bans"),
    LogEvent("member_unban", "moderation", "Unbans"),
    LogEvent("member_kick", "moderation", "Kicks"),
    LogEvent("member_timeout", "moderation", "Timeouts"),
    LogEvent("message_delete", "message", "Deleted messages"),
    LogEvent("message_edit", "message", "Edited messages"),
    LogEvent("message_bulk_delete", "message", "Purged messages"),
    LogEvent("member_join", "member", "Joins"),
    LogEvent("member_leave", "member", "Leaves"),
    LogEvent("member_nick", "member", "Nickname changes"),
    LogEvent("member_roles", "member", "Role changes"),
    LogEvent("member_avatar", "member", "Profile changes", False),
    LogEvent("member_boost", "member", "Boosts"),
    LogEvent("invite_create", "server", "Invites created"),
    LogEvent("invite_delete", "server", "Invites deleted"),
    LogEvent("channel_create", "server", "Channels created"),
    LogEvent("channel_delete", "server", "Channels deleted"),
    LogEvent("channel_update", "server", "Channels changed"),
    LogEvent("role_create", "server", "Roles created"),
    LogEvent("role_delete", "server", "Roles deleted"),
    LogEvent("role_update", "server", "Roles changed"),
    LogEvent("emoji_update", "server", "Emoji and stickers"),
    LogEvent("guild_update", "server", "Server settings"),
    LogEvent("thread_create", "server", "Threads created", False),
    LogEvent("thread_delete", "server", "Threads deleted", False),
    LogEvent("voice_join", "voice", "Voice joins", False),
    LogEvent("voice_leave", "voice", "Voice leaves", False),
    LogEvent("voice_move", "voice", "Voice moves", False),
    LogEvent("voice_state", "voice", "Mute, deafen and stream", False),
    LogEvent("ticket_open", "ticket", "Tickets opened"),
    LogEvent("ticket_claim", "ticket", "Tickets claimed"),
    LogEvent("ticket_close", "ticket", "Tickets closed"),
    LogEvent("ticket_transcript", "ticket", "Ticket transcripts"),
    LogEvent("ticket_edit", "ticket", "Ticket changes"),
    LogEvent("automod_action", "automod", "Automod actions"),
)

BY_KEY: dict[str, LogEvent] = {event.key: event for event in EVENTS}
DEFAULT_ENABLED: list[str] = [event.key for event in EVENTS if event.default]


def by_category(category: str) -> list[LogEvent]:
    return [event for event in EVENTS if event.category == category]
