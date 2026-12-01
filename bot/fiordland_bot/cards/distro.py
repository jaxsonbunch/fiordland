"""Cards for the distribution commands: ISO, packages, install, compare, links, help."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .. import theme
from ..text import clip, code
from ..ui.kit import Card, Field, link, stats

SOURCE_LABELS = {"fiordland": "Fiordland repo", "core": "Arch core", "extra": "Arch extra", "multilib": "Arch multilib", "aur": "AUR"}

HELP_STEPS = (
    ("Version", "Fiordland version and kernel from `uname -r`"),
    ("Desktop", "Desktop or window manager you are using"),
    ("What happened", "What you did and what you expected"),
    ("Error", "The exact error text, pasted as text and not as a photo"),
    ("Hardware", "CPU, GPU and whether it is a virtual machine"),
)


@dataclass(frozen=True)
class PackageHit:
    source: str
    name: str
    version: str
    desc: str = ""
    url: str | None = None


def _hit_line(hit: PackageHit) -> str:
    name = f"[{code(hit.name)}]({hit.url})" if hit.url else code(hit.name)
    line = f"{name} {hit.version}"
    if hit.desc:
        line += f"\n-# {clip(hit.desc, 110)}"
    return line


def package_card(query: str, hits: Sequence[PackageHit]) -> Card:
    """Package search results grouped by where they come from."""
    groups: dict[str, list[PackageHit]] = {}
    for hit in hits:
        groups.setdefault(hit.source, []).append(hit)
    blocks: list[Field | str] = []
    for source, items in groups.items():
        label = SOURCE_LABELS.get(source, source)
        blocks.append(Field(label, "\n".join(_hit_line(h) for h in items)))
    top = hits[0]
    install = f"tawaki install {top.name}"
    return Card(
        title=f"Packages for {query}",
        description=f"Install the top match with `{install}`.",
        blocks=blocks,
        footer=f"{len(hits)} shown, from {len(groups)} source{'s' if len(groups) != 1 else ''}",
        actions=[
            link("Arch packages", f"https://archlinux.org/packages/?q={query}", "package"),
            link("AUR", f"https://aur.archlinux.org/packages?K={query}", "external"),
            link("tawaki docs", f"{theme.SITE}/docs/apps/", "book"),
        ],
    )


def nothing_found(query: str, *, suggest: str | None = None) -> Card:
    from ..ui.kit import info

    hint = f" Try {suggest}." if suggest else ""
    return info(f"Nothing found for {code(query)}.{hint}")


def help_card() -> Card:
    body = "\n".join(f"**{i}. {name}**  {text}" for i, (name, text) in enumerate(HELP_STEPS, 1))
    commands = "```\nfiordland report\ninxi -Fxz\njournalctl -b -p err --no-pager | tail -50\n```"
    return Card(
        title="Asking for help",
        description="Post these in the support channel so someone can answer in one go. I cannot diagnose problems, people do.",
        blocks=[
            body,
            Field("Collect it for me", commands),
            "-# `fiordland report` replaces your user and host names and uploads nothing. Never paste passwords or WiFi keys.",
        ],
        actions=[link("Getting help", f"{theme.SITE}/docs/help/", "wrench"), link("Wiki", f"{theme.SITE}/docs/", "book")],
    )


def release_card(title: str, notes: str, url: str, tag: str | None = None) -> Card:
    return Card(
        title=title,
        description=clip(notes, 900) or "A new Fiordland release is out.",
        thumbnail=theme.LOGO_URL,
        blocks=[stats([("release", tag)])] if tag else [],
        actions=[link("Release notes", url, "external"), link("Download", f"{theme.SITE}/download/", "download")],
    )


def status_card(rows: Sequence[tuple[str, bool, str]]) -> Card:
    """rows are (name, healthy, detail)."""
    from ..emoji import emojis

    lines = []
    for name, healthy, detail in rows:
        glyph = emojis("check" if healthy else "cross")
        lines.append(f"{glyph} **{name}**  {detail}".strip())
    ok = all(healthy for _, healthy, _ in rows)
    return Card(
        title="Fiordland status",
        description="\n".join(lines),
        accent=theme.OK if ok else theme.WARN,
        actions=[link("Status of GitHub", "https://www.githubstatus.com", "external")],
    )
