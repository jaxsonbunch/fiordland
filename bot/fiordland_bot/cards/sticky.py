"""The sticky list."""

from __future__ import annotations

from collections.abc import Sequence

from .. import theme
from ..services.stickies import Sticky
from ..text import clip, ts
from ..ui.kit import Card


def sticky_list_card(items: Sequence[Sticky], limit: int) -> Card:
    if not items:
        return Card(title="Sticky messages", description="There are none yet. Add one with `/sticky text` or from the embed builder.", accent=theme.MUTED)
    lines = []
    for item in items:
        what = clip(item.body.replace("\n", " "), 60) if item.kind == "text" else "Embed or card"
        state = "  paused" if item.paused else ""
        lines.append(f"<#{item.channel_id}>{state}\n-# {what}\n-# Added {ts(item.created_at, 'R')}")
    return Card(title=f"Sticky messages ({len(items)} of {limit})", description="\n\n".join(lines), accent=theme.ACCENT, footer="Remove one with /sticky remove")
