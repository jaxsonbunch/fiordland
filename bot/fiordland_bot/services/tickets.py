"""Ticket storage, access rules, question parsing and transcripts."""

from __future__ import annotations

import html
import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from ..db import Database

PRIORITIES = ("low", "normal", "high", "urgent")
MAX_QUESTIONS = 5


@dataclass
class Ticket:
    id: int
    guild_id: int
    number: int
    channel_id: int
    opener_id: int
    category: str
    answers: dict[str, str]
    status: str
    claimed_by: int | None
    priority: str
    private: bool
    created_at: int
    last_activity: int
    closed_at: int | None = None
    closed_by: int | None = None
    close_reason: str | None = None
    rating: int | None = None

    @classmethod
    def from_row(cls, row) -> Ticket:
        return cls(
            id=row["id"], guild_id=row["guild_id"], number=row["number"], channel_id=row["channel_id"], opener_id=row["opener_id"],
            category=row["category"], answers=json.loads(row["answers"] or "{}"), status=row["status"], claimed_by=row["claimed_by"],
            priority=row["priority"], private=bool(row["private"]), created_at=row["created_at"], last_activity=row["last_activity"],
            closed_at=row["closed_at"], closed_by=row["closed_by"], close_reason=row["close_reason"], rating=row["rating"],
        )


class TicketStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def next_number(self, guild_id: int) -> int:
        return await self.db.scalar("SELECT COALESCE(MAX(number), 0) + 1 FROM tickets WHERE guild_id = ?", (guild_id,), default=1)

    async def create(self, guild_id: int, channel_id: int, opener_id: int, category: str, answers: dict[str, str], private: bool) -> Ticket:
        now = int(time.time())

        def work(conn):
            number = conn.execute("SELECT COALESCE(MAX(number), 0) + 1 FROM tickets WHERE guild_id = ?", (guild_id,)).fetchone()[0]
            cur = conn.execute(
                "INSERT INTO tickets (guild_id, number, channel_id, opener_id, category, answers, private, created_at, last_activity) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (guild_id, number, channel_id, opener_id, category, json.dumps(answers), 1 if private else 0, now, now),
            )
            return conn.execute("SELECT * FROM tickets WHERE id = ?", (cur.lastrowid,)).fetchone()

        return Ticket.from_row(await self.db.atomic(work))

    async def by_channel(self, channel_id: int) -> Ticket | None:
        row = await self.db.one("SELECT * FROM tickets WHERE channel_id = ?", (channel_id,))
        return Ticket.from_row(row) if row else None

    async def by_id(self, ticket_id: int) -> Ticket | None:
        row = await self.db.one("SELECT * FROM tickets WHERE id = ?", (ticket_id,))
        return Ticket.from_row(row) if row else None

    async def open_for(self, guild_id: int, user_id: int) -> list[Ticket]:
        rows = await self.db.all("SELECT * FROM tickets WHERE guild_id = ? AND opener_id = ? AND status = 'open'", (guild_id, user_id))
        return [Ticket.from_row(r) for r in rows]

    async def open_all(self, guild_id: int) -> list[Ticket]:
        rows = await self.db.all("SELECT * FROM tickets WHERE guild_id = ? AND status = 'open' ORDER BY number", (guild_id,))
        return [Ticket.from_row(r) for r in rows]

    async def last_opened(self, guild_id: int, user_id: int) -> int:
        return await self.db.scalar("SELECT MAX(created_at) FROM tickets WHERE guild_id = ? AND opener_id = ?", (guild_id, user_id), default=0)

    async def all_open_channels(self) -> set[int]:
        return {r["channel_id"] for r in await self.db.all("SELECT channel_id FROM tickets WHERE status = 'open'")}

    async def claim(self, ticket_id: int, user_id: int | None) -> None:
        await self.db.execute("UPDATE tickets SET claimed_by = ? WHERE id = ?", (user_id, ticket_id))

    async def set_priority(self, ticket_id: int, priority: str) -> None:
        if priority not in PRIORITIES:
            raise ValueError(priority)
        await self.db.execute("UPDATE tickets SET priority = ? WHERE id = ?", (priority, ticket_id))

    async def touch(self, channel_id: int) -> None:
        await self.db.execute("UPDATE tickets SET last_activity = ? WHERE channel_id = ? AND status = 'open'", (int(time.time()), channel_id))

    async def close(self, ticket_id: int, closed_by: int, reason: str | None) -> None:
        await self.db.execute("UPDATE tickets SET status = 'closed', closed_at = ?, closed_by = ?, close_reason = ? WHERE id = ?", (int(time.time()), closed_by, reason, ticket_id))

    async def set_rating(self, ticket_id: int, rating: int) -> None:
        await self.db.execute("UPDATE tickets SET rating = ? WHERE id = ? AND rating IS NULL", (rating, ticket_id))

    async def idle(self, hours: int, guild_id: int | None = None) -> list[Ticket]:
        cutoff = int(time.time()) - hours * 3600
        rows = await self.db.all("SELECT * FROM tickets WHERE status = 'open' AND last_activity <= ?" + (" AND guild_id = ?" if guild_id else ""), (cutoff, guild_id) if guild_id else (cutoff,))
        return [Ticket.from_row(r) for r in rows]


# Categories and questions ---------------------------------------------------------------------------

def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:30] or "ticket"


def parse_questions(text: str) -> list[dict[str, Any]]:
    """Parse "label | placeholder | short or long | required or optional", one per line."""
    out: list[dict[str, Any]] = []
    for raw in text.splitlines():
        if not raw.strip():
            continue
        parts = [p.strip() for p in raw.split("|")]
        label = parts[0][:45]
        if not label:
            continue
        style = "long" if len(parts) > 2 and parts[2].lower().startswith("l") else "short"
        required = not (len(parts) > 3 and parts[3].lower().startswith("o"))
        out.append({"id": slugify(label)[:20] or f"q{len(out) + 1}", "label": label, "placeholder": (parts[1] if len(parts) > 1 else "")[:100], "style": style, "required": required})
        if len(out) == MAX_QUESTIONS:
            break
    seen: set[str] = set()
    for i, question in enumerate(out):
        if question["id"] in seen:
            question["id"] = f"{question['id']}{i}"
        seen.add(question["id"])
    return out


def format_questions(questions: list[dict[str, Any]]) -> str:
    return "\n".join(f"{q['label']} | {q.get('placeholder', '')} | {q.get('style', 'short')} | {'required' if q.get('required', True) else 'optional'}" for q in questions)


def new_category(label: str, description: str, *, private: bool = False) -> dict[str, Any]:
    return {"id": slugify(label), "label": label[:80], "description": description[:100], "icon": "ticket", "private": private, "roles": [], "questions": [], "notice": ""}


def valid_categories(raw: Any) -> list[dict[str, Any]]:
    """Drop anything malformed so a bad edit can never break the panel."""
    out = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict) and item.get("id") and item.get("label"):
            out.append(item)
    return out[:25]


# Access ------------------------------------------------------------------------------------------------------

def plan_access(*, opener_id: int, staff_roles: list[int], security_roles: list[int], category_roles: list[int], private: bool) -> dict[str, list[int] | bool]:
    """Who can see a ticket channel. Returns role ids and whether @everyone is hidden.

    Private tickets go only to the security team and the category's own roles. If
    neither is configured they fall back to ticket staff so the ticket is not
    left with nobody able to answer it.
    """
    if private:
        roles = list(dict.fromkeys([*security_roles, *category_roles])) or list(staff_roles)
    else:
        roles = list(dict.fromkeys([*staff_roles, *category_roles]))
    return {"hide_everyone": True, "member": [opener_id], "roles": roles}


def channel_name(template: str, *, category: str, number: int, user: str) -> str:
    name = template.replace("{category}", slugify(category)).replace("{number}", f"{number:04d}").replace("{user}", slugify(user))
    return (re.sub(r"[^a-z0-9-_]+", "-", name.lower()).strip("-") or f"ticket-{number:04d}")[:90]


# Transcripts -------------------------------------------------------------------------------------------------

@dataclass
class TranscriptMessage:
    author: str
    author_id: int
    avatar: str | None
    bot: bool
    created: datetime
    content: str
    attachments: list[tuple[str, str]] = field(default_factory=list)  # (filename, url)
    embeds: list[tuple[str, str]] = field(default_factory=list)  # (title, description)


_CSS = (
    "body{margin:0;background:#1c1c1c;color:#e6e6e6;font:15px/1.5 system-ui,sans-serif}"
    "header{padding:28px 32px;border-bottom:1px solid #333;background:#232323}"
    "h1{margin:0 0 6px;font-size:22px}header p{margin:2px 0;color:#9a9a9a}"
    "main{padding:12px 32px 48px;max-width:900px}"
    ".m{display:flex;gap:14px;padding:10px 0}.m img{width:40px;height:40px;border-radius:50%;background:#333}"
    ".n{font-weight:600}.t{color:#8a8a8a;font-size:12px;margin-left:8px}.b{background:#3e7dbb;border-radius:3px;font-size:10px;padding:1px 4px;margin-left:6px}"
    ".c{white-space:pre-wrap;word-wrap:break-word}.e{border-left:4px solid #3e7dbb;background:#262626;padding:8px 12px;margin-top:6px;border-radius:3px}"
    ".a a{color:#7fb4ea}code{background:#262626;padding:1px 4px;border-radius:3px}a{color:#7fb4ea}"
)


def _inline(text: str) -> str:
    out = html.escape(text)
    out = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", out)
    out = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", out)
    out = re.sub(r"(https?://[^\s<]+)", r'<a href="\1">\1</a>', out)
    return out


def render_transcript(title: str, details: list[tuple[str, str]], messages: list[TranscriptMessage]) -> str:
    meta = "".join(f"<p>{html.escape(k)}: {html.escape(v)}</p>" for k, v in details)
    rows = []
    for m in messages:
        avatar = f'<img src="{html.escape(m.avatar)}" alt="">' if m.avatar else "<img alt=''>"
        tag = '<span class="b">APP</span>' if m.bot else ""
        body = f'<div class="c">{_inline(m.content)}</div>' if m.content else ""
        for title_, desc in m.embeds:
            body += f'<div class="e"><b>{html.escape(title_)}</b><div class="c">{_inline(desc)}</div></div>'
        for name, url in m.attachments:
            body += f'<div class="a"><a href="{html.escape(url)}">{html.escape(name)}</a></div>'
        rows.append(f'<div class="m">{avatar}<div><span class="n">{html.escape(m.author)}</span>{tag}<span class="t">{m.created:%Y-%m-%d %H:%M} UTC</span>{body}</div></div>')
    return f"<!doctype html><meta charset=utf-8><title>{html.escape(title)}</title><style>{_CSS}</style><header><h1>{html.escape(title)}</h1>{meta}<p>{len(messages)} messages</p></header><main>{''.join(rows)}</main>"
