"""Moderation cases: storage and the warning escalation rules."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import timedelta

from ..db import Database
from ..text import parse_duration

ACTIONS = ("warn", "timeout", "untimeout", "kick", "ban", "tempban", "unban", "softban", "note")

# Actions that create a lasting state a later action can lift.
LASTING = {"warn", "timeout", "ban", "tempban"}


@dataclass
class Case:
    id: int
    guild_id: int
    number: int
    user_id: int
    moderator_id: int
    action: str
    reason: str | None
    created_at: int
    expires_at: int | None
    active: bool
    source: str
    log_channel_id: int | None
    log_message_id: int | None

    @classmethod
    def from_row(cls, row) -> Case:
        return cls(
            id=row["id"],
            guild_id=row["guild_id"],
            number=row["number"],
            user_id=row["user_id"],
            moderator_id=row["moderator_id"],
            action=row["action"],
            reason=row["reason"],
            created_at=row["created_at"],
            expires_at=row["expires_at"],
            active=bool(row["active"]),
            source=row["source"],
            log_channel_id=row["log_channel_id"],
            log_message_id=row["log_message_id"],
        )

    @property
    def jump_url(self) -> str | None:
        if self.log_channel_id and self.log_message_id:
            return f"https://discord.com/channels/{self.guild_id}/{self.log_channel_id}/{self.log_message_id}"
        return None


@dataclass(frozen=True)
class EscalationRule:
    warnings: int
    action: str
    duration: timedelta | None = None


def parse_escalation(text: str) -> list[EscalationRule]:
    """Parse lines such as "3 timeout 1h". Bad lines are skipped."""
    rules: list[EscalationRule] = []
    for raw in text.splitlines():
        parts = raw.split()
        if len(parts) < 2 or not parts[0].isdigit() or parts[1].lower() not in {"timeout", "kick", "ban"}:
            continue
        duration = parse_duration(parts[2]) if len(parts) > 2 else None
        action = parts[1].lower()
        if action == "timeout" and duration is None:
            duration = timedelta(hours=1)
        if action == "timeout" and duration > timedelta(days=28):
            duration = timedelta(days=28)
        rules.append(EscalationRule(int(parts[0]), action, duration if action != "kick" else None))
    return sorted(rules, key=lambda r: r.warnings)


def rule_for(rules: list[EscalationRule], warnings: int) -> EscalationRule | None:
    """The rule that triggers at exactly this many active warnings."""
    for rule in rules:
        if rule.warnings == warnings:
            return rule
    return None


class CaseStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def create(
        self,
        guild_id: int,
        user_id: int,
        moderator_id: int,
        action: str,
        reason: str | None = None,
        *,
        expires_at: int | None = None,
        source: str = "bot",
        created_at: int | None = None,
    ) -> Case:
        if action not in ACTIONS:
            raise ValueError(f"unknown action {action}")
        now = created_at or int(time.time())

        def work(conn):
            number = conn.execute("SELECT COALESCE(MAX(number), 0) + 1 FROM cases WHERE guild_id = ?", (guild_id,)).fetchone()[0]
            cur = conn.execute(
                "INSERT INTO cases (guild_id, number, user_id, moderator_id, action, reason, created_at, expires_at, active, source)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (guild_id, number, user_id, moderator_id, action, reason, now, expires_at, 1 if action in LASTING else 0, source),
            )
            return conn.execute("SELECT * FROM cases WHERE id = ?", (cur.lastrowid,)).fetchone()

        return Case.from_row(await self.db.atomic(work))

    async def next_number(self, guild_id: int) -> int:
        return await self.db.scalar("SELECT COALESCE(MAX(number), 0) + 1 FROM cases WHERE guild_id = ?", (guild_id,), default=1)

    async def get(self, guild_id: int, number: int) -> Case | None:
        row = await self.db.one("SELECT * FROM cases WHERE guild_id = ? AND number = ?", (guild_id, number))
        return Case.from_row(row) if row else None

    async def for_user(self, guild_id: int, user_id: int, *, limit: int = 8, offset: int = 0) -> list[Case]:
        rows = await self.db.all(
            "SELECT * FROM cases WHERE guild_id = ? AND user_id = ? ORDER BY number DESC LIMIT ? OFFSET ?",
            (guild_id, user_id, limit, offset),
        )
        return [Case.from_row(r) for r in rows]

    async def count_for_user(self, guild_id: int, user_id: int) -> int:
        return await self.db.scalar("SELECT COUNT(*) FROM cases WHERE guild_id = ? AND user_id = ?", (guild_id, user_id), default=0)

    async def active_warnings(self, guild_id: int, user_id: int) -> int:
        return await self.db.scalar(
            "SELECT COUNT(*) FROM cases WHERE guild_id = ? AND user_id = ? AND action = 'warn' AND active = 1",
            (guild_id, user_id),
            default=0,
        )

    async def set_reason(self, guild_id: int, number: int, reason: str) -> None:
        await self.db.execute("UPDATE cases SET reason = ? WHERE guild_id = ? AND number = ?", (reason, guild_id, number))

    async def set_log_message(self, case_id: int, channel_id: int, message_id: int) -> None:
        await self.db.execute("UPDATE cases SET log_channel_id = ?, log_message_id = ? WHERE id = ?", (channel_id, message_id, case_id))

    async def deactivate(self, guild_id: int, number: int) -> None:
        await self.db.execute("UPDATE cases SET active = 0 WHERE guild_id = ? AND number = ?", (guild_id, number))

    async def clear_warnings(self, guild_id: int, user_id: int) -> int:
        before = await self.active_warnings(guild_id, user_id)
        await self.db.execute("UPDATE cases SET active = 0 WHERE guild_id = ? AND user_id = ? AND action = 'warn'", (guild_id, user_id))
        return before

    async def lift_user(self, guild_id: int, user_id: int, actions: tuple[str, ...]) -> None:
        marks = ",".join("?" for _ in actions)
        await self.db.execute(f"UPDATE cases SET active = 0 WHERE guild_id = ? AND user_id = ? AND action IN ({marks})", (guild_id, user_id, *actions))

    async def due(self, now: int | None = None) -> list[Case]:
        rows = await self.db.all(
            "SELECT * FROM cases WHERE active = 1 AND expires_at IS NOT NULL AND expires_at <= ? AND action IN ('tempban', 'timeout')",
            (now or int(time.time()),),
        )
        return [Case.from_row(r) for r in rows]
