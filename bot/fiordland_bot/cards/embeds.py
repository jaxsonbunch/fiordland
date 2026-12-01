"""The card style output of the embed builder."""

from __future__ import annotations

from ..services.embeds import EmbedDoc

from ..ui.kit import Card, Field, link


def doc_card(doc: EmbedDoc, values: dict[str, object] | None = None) -> Card:
    from ..text import fill

    text = (lambda s: fill(s, values) if values else s)
    head = []
    if doc.author_name:
        head.append(f"-# {text(doc.author_name)}")
    if doc.description:
        head.append(text(doc.description))
    blocks: list = [Field(text(f["name"]), text(f["value"])) for f in doc.fields]
    media = [doc.image] if doc.image else []
    footer = text(doc.footer_text) if doc.footer_text else None
    return Card(
        title=text(doc.title) or None,
        description="\n".join(head) or None,
        accent=doc.color,
        thumbnail=doc.thumbnail or None,
        blocks=blocks,
        media=media,
        footer=footer,
        actions=[link(b["label"], b["url"]) for b in doc.buttons],
    )
