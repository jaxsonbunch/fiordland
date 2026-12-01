"""The document the embed builder edits.

One EmbedDoc can be sent as a classic embed or as a component card. It knows how
to validate itself against Discord's limits, how to turn into JSON and back, and
how to read the JSON Discord and other embed tools use.
"""

from __future__ import annotations

import base64
import io
import json
import re
from dataclasses import dataclass, field
from typing import Any

import discord

from .. import theme
from ..text import fill

MAX_FIELDS = 25
MAX_BUTTONS = 5
MAX_ASSET_BYTES = 8 * 1024 * 1024
SAVED_ASSET_BYTES = 1024 * 1024
SLOTS = ("image", "thumbnail")

COLOURS = {
    "blue": theme.ACCENT, "fiordland": theme.ACCENT, "sky": theme.INFO, "green": theme.OK, "red": theme.DANGER,
    "amber": theme.WARN, "gold": theme.GOLD, "grey": theme.MUTED, "gray": theme.MUTED, "white": 0xF2F3F5,
    "black": 0x111214, "purple": 0x8E6BBF, "pink": 0xD36B9A, "orange": 0xE0803B, "teal": 0x3FA7A0,
}
HEX = re.compile(r"^#?([0-9a-fA-F]{6})$")


class DocError(ValueError):
    """Raised with a message that is safe to show to the member."""


def parse_color(text: str) -> int:
    text = text.strip().lower()
    if text in COLOURS:
        return COLOURS[text]
    match = HEX.match(text)
    if not match:
        raise DocError("Use a hex colour such as `#3e7dbb` or a name like `blue`, `green`, `red` or `gold`.")
    return int(match[1], 16)


def is_url(value: str) -> bool:
    return value.startswith(("http://", "https://", "attachment://"))


@dataclass
class EmbedDoc:
    style: str = "embed"  # embed or card
    content: str = ""
    title: str = ""
    description: str = ""
    url: str = ""
    color: int = theme.ACCENT
    author_name: str = ""
    author_icon: str = ""
    author_url: str = ""
    footer_text: str = ""
    footer_icon: str = ""
    timestamp: bool = False
    thumbnail: str = ""
    image: str = ""
    fields: list[dict[str, Any]] = field(default_factory=list)
    buttons: list[dict[str, str]] = field(default_factory=list)
    assets: dict[str, tuple[str, bytes]] = field(default_factory=dict)

    # Assets ---------------------------------------------------------------------------

    def set_asset(self, slot: str, filename: str, data: bytes) -> None:
        if slot not in SLOTS:
            raise DocError("Unknown image slot.")
        if len(data) > MAX_ASSET_BYTES:
            raise DocError("That file is larger than 8 MB.")
        name = re.sub(r"[^A-Za-z0-9._-]", "_", filename)[:60] or f"{slot}.png"
        self.assets[slot] = (f"{slot}_{name}", data)
        setattr(self, slot, f"attachment://{self.assets[slot][0]}")

    def clear_image(self, slot: str) -> None:
        self.assets.pop(slot, None)
        setattr(self, slot, "")

    def files(self) -> list[discord.File]:
        return [discord.File(io.BytesIO(data), filename=name) for name, data in self.assets.values()]

    # Checks ---------------------------------------------------------------------------

    @property
    def size(self) -> int:
        total = len(self.title) + len(self.description) + len(self.footer_text) + len(self.author_name)
        return total + sum(len(f["name"]) + len(f["value"]) for f in self.fields)

    @property
    def empty(self) -> bool:
        return not (self.title or self.description or self.fields or self.image or self.thumbnail or self.author_name or self.footer_text or self.content)

    def problems(self) -> list[str]:
        out: list[str] = []
        if self.empty:
            out.append("There is nothing to send yet. Add a title or a description first.")
        if len(self.title) > 256:
            out.append("The title is over 256 characters.")
        if len(self.description) > 4096:
            out.append("The description is over 4096 characters.")
        if len(self.content) > 2000:
            out.append("The message text is over 2000 characters.")
        if self.style == "embed" and self.size > 6000:
            out.append(f"The embed holds {self.size:,} characters, the limit is 6,000.")
        if self.style == "card" and self.size > 3500:
            out.append(f"The card holds {self.size:,} characters, the limit is about 3,500.")
        if self.style == "card" and self.content:
            out.append("Cards have no separate message text. Put it in the description or switch to an embed.")
        for label, value in (("title link", self.url), ("author icon", self.author_icon), ("author link", self.author_url), ("footer icon", self.footer_icon), ("thumbnail", self.thumbnail), ("image", self.image)):
            if value and not is_url(value):
                out.append(f"The {label} must be a link starting with https://.")
        if self.url and self.url.startswith("attachment://"):
            out.append("The title link must be a web address.")
        if len(self.fields) > MAX_FIELDS:
            out.append("An embed can hold at most 25 fields.")
        for f in self.fields:
            if len(f["name"]) > 256 or len(f["value"]) > 1024:
                out.append(f"The field `{f['name'][:30]}` is too long.")
        return out

    # Output ---------------------------------------------------------------------------

    def to_embed(self, values: dict[str, object] | None = None) -> discord.Embed:
        text = (lambda s: fill(s, values) if values else s)
        embed = discord.Embed(title=text(self.title) or None, description=text(self.description) or None, url=self.url or None, colour=self.color)
        if self.author_name:
            embed.set_author(name=text(self.author_name), icon_url=self.author_icon or None, url=self.author_url or None)
        for f in self.fields:
            embed.add_field(name=text(f["name"]), value=text(f["value"]), inline=bool(f.get("inline")))
        if self.image:
            embed.set_image(url=self.image)
        if self.thumbnail:
            embed.set_thumbnail(url=self.thumbnail)
        if self.footer_text:
            embed.set_footer(text=text(self.footer_text), icon_url=self.footer_icon or None)
        if self.timestamp:
            embed.timestamp = discord.utils.utcnow()
        return embed

    def link_buttons(self) -> list[discord.ui.Button]:
        return [discord.ui.Button(style=discord.ButtonStyle.link, label=b["label"], url=b["url"]) for b in self.buttons]

    # Storage --------------------------------------------------------------------------

    def to_json(self, *, with_assets: bool = False) -> str:
        data = {k: v for k, v in self.__dict__.items() if k != "assets"}
        if with_assets and self.assets and sum(len(d) for _, d in self.assets.values()) <= SAVED_ASSET_BYTES:
            data["assets"] = {slot: {"name": n, "data": base64.b64encode(d).decode()} for slot, (n, d) in self.assets.items()}
        elif self.assets:
            for slot in self.assets:
                data[slot] = ""
        return json.dumps(data, indent=2, ensure_ascii=False)

    @classmethod
    def from_json(cls, text: str) -> EmbedDoc:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as error:
            raise DocError(f"That is not valid JSON ({error.msg} near character {error.pos}).") from None
        if not isinstance(data, dict):
            raise DocError("The JSON must be an object.")
        if "embeds" in data and isinstance(data["embeds"], list) and data["embeds"]:
            content = str(data.get("content") or "")
            doc = cls.from_discord(data["embeds"][0])
            doc.content = content
            return doc
        if "style" in data or "author_name" in data or "footer_text" in data:
            return cls._from_own(data)
        return cls.from_discord(data)

    @classmethod
    def _from_own(cls, data: dict[str, Any]) -> EmbedDoc:
        known = set(cls.__dataclass_fields__) - {"assets"}
        doc = cls(**{k: v for k, v in data.items() if k in known})
        for slot, item in (data.get("assets") or {}).items():
            try:
                doc.assets[slot] = (item["name"], base64.b64decode(item["data"]))
            except (KeyError, ValueError):
                setattr(doc, slot, "")
        doc._normalise()
        return doc

    @classmethod
    def from_discord(cls, data: dict[str, Any]) -> EmbedDoc:
        author, footer = data.get("author") or {}, data.get("footer") or {}
        color = data.get("color", data.get("colour", theme.ACCENT))
        doc = cls(
            title=str(data.get("title") or ""),
            description=str(data.get("description") or ""),
            url=str(data.get("url") or ""),
            color=int(color) if isinstance(color, int) else theme.ACCENT,
            author_name=str(author.get("name") or ""),
            author_icon=str(author.get("icon_url") or ""),
            author_url=str(author.get("url") or ""),
            footer_text=str(footer.get("text") or ""),
            footer_icon=str(footer.get("icon_url") or ""),
            timestamp=bool(data.get("timestamp")),
            thumbnail=str((data.get("thumbnail") or {}).get("url") or ""),
            image=str((data.get("image") or {}).get("url") or ""),
            fields=[{"name": str(f.get("name", "")), "value": str(f.get("value", "")), "inline": bool(f.get("inline"))} for f in data.get("fields", []) if isinstance(f, dict)],
        )
        doc._normalise()
        return doc

    @classmethod
    def from_embed(cls, embed: discord.Embed) -> EmbedDoc:
        return cls.from_discord(embed.to_dict())

    def _normalise(self) -> None:
        self.style = self.style if self.style in ("embed", "card") else "embed"
        self.fields = [f for f in self.fields if isinstance(f, dict) and f.get("name") and f.get("value")][:MAX_FIELDS]
        self.buttons = [b for b in self.buttons if isinstance(b, dict) and b.get("label") and is_url(b.get("url", ""))][:MAX_BUTTONS]
        if not isinstance(self.color, int):
            self.color = theme.ACCENT


async def send_doc(destination, doc: EmbedDoc, values: dict[str, object] | None = None) -> discord.Message:
    """Send a document to a channel as a classic embed or a component card."""
    from ..cards.embeds import doc_card

    mentions = discord.AllowedMentions.none()
    if doc.style == "card":
        return await destination.send(view=doc_card(doc, values), files=doc.files(), allowed_mentions=mentions)
    view = discord.ui.View()
    for button in doc.link_buttons():
        view.add_item(button)
    content = fill(doc.content, values) if doc.content and values else (doc.content or None)
    return await destination.send(content=content, embed=doc.to_embed(values), files=doc.files(), view=view if doc.buttons else None, allowed_mentions=mentions)


def starter(server: str) -> EmbedDoc:
    """What a fresh builder starts with, so the preview is never blank."""
    return EmbedDoc(title="Your title", description="Write your message here. Use the buttons below to change anything.", footer_text=server)
