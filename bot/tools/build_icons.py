"""Render the bot's custom emoji set.

Icons come from Lucide (ISC license, see bot/assets/emoji/LICENSE-lucide.txt)
and are recoloured to the Fiordland palette. The output PNGs are committed so
the bot itself never needs an SVG renderer.

    npm pack lucide-static
    tar xzf lucide-static-*.tgz
    python3 bot/tools/build_icons.py package/icons

Requires cairosvg.
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

import cairosvg

OUT = Path(__file__).resolve().parent.parent / "assets" / "emoji"
SIZE = 128

NEUTRAL = "#B9C3D0"
ACCENT = "#7FB4EA"
OK = "#5DBB84"
DANGER = "#E4686A"
WARN = "#E9B64B"

# emoji name -> (lucide icon, colour)
ICONS: dict[str, tuple[str, str]] = {
    "check": ("circle-check", OK),
    "cross": ("circle-x", DANGER),
    "warn": ("triangle-alert", WARN),
    "info": ("info", ACCENT),
    "lock": ("lock", NEUTRAL),
    "unlock": ("lock-open", NEUTRAL),
    "shield": ("shield", ACCENT),
    "ticket": ("ticket", NEUTRAL),
    "user": ("user", NEUTRAL),
    "users": ("users", NEUTRAL),
    "ban": ("ban", DANGER),
    "kick": ("log-out", WARN),
    "timeout": ("timer", WARN),
    "clock": ("clock", NEUTRAL),
    "calendar": ("calendar", NEUTRAL),
    "link": ("link", ACCENT),
    "external": ("external-link", ACCENT),
    "package": ("package", NEUTRAL),
    "download": ("download", ACCENT),
    "terminal": ("terminal", NEUTRAL),
    "cpu": ("cpu", NEUTRAL),
    "disc": ("disc-3", ACCENT),
    "branch": ("git-branch", NEUTRAL),
    "globe": ("globe", NEUTRAL),
    "server": ("server", NEUTRAL),
    "message": ("message-square", NEUTRAL),
    "edit": ("pencil", NEUTRAL),
    "trash": ("trash-2", DANGER),
    "plus": ("plus", OK),
    "minus": ("minus", DANGER),
    "search": ("search", NEUTRAL),
    "settings": ("sliders-horizontal", NEUTRAL),
    "bell": ("bell", NEUTRAL),
    "bell_off": ("bell-off", NEUTRAL),
    "pin": ("pin", NEUTRAL),
    "star": ("star", WARN),
    "flag": ("flag", WARN),
    "hash": ("hash", NEUTRAL),
    "mail": ("mail", NEUTRAL),
    "image": ("image", NEUTRAL),
    "file": ("file-text", NEUTRAL),
    "chart": ("chart-no-axes-column", NEUTRAL),
    "refresh": ("refresh-cw", NEUTRAL),
    "arrow": ("arrow-right", NEUTRAL),
    "folder": ("folder", NEUTRAL),
    "boost": ("zap", ACCENT),
    "eye": ("eye", NEUTRAL),
    "crown": ("crown", WARN),
    "book": ("book-open", NEUTRAL),
    "heart": ("heart", DANGER),
    "list": ("list", NEUTRAL),
    "gavel": ("gavel", DANGER),
    "history": ("history", NEUTRAL),
    "wrench": ("wrench", NEUTRAL),
    "bug": ("bug", WARN),
    "key": ("key-round", WARN),
    "up": ("chevron-up", NEUTRAL),
    "down": ("chevron-down", NEUTRAL),
    "left": ("chevron-left", NEUTRAL),
    "right": ("chevron-right", NEUTRAL),
    "mic": ("mic", NEUTRAL),
    "volume": ("volume-2", NEUTRAL),
    "role": ("badge-check", ACCENT),
    "sparkle": ("sparkles", ACCENT),
    "play": ("play", OK),
    "pause": ("pause", WARN),
    "stop": ("square", DANGER),
}


def render(source: Path, colour: str, target: Path) -> None:
    svg = source.read_text()
    svg = svg.replace("currentColor", colour)
    svg = re.sub(r'\s(width|height)="[^"]*"', "", svg, count=2)
    cairosvg.svg2png(bytestring=svg.encode(), write_to=str(target), output_width=SIZE, output_height=SIZE)


def main(icons_dir: Path) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    missing = []
    for name, (icon, colour) in ICONS.items():
        source = icons_dir / f"{icon}.svg"
        if not source.exists():
            missing.append(icon)
            continue
        render(source, colour, OUT / f"{name}.png")
    if missing:
        raise SystemExit(f"missing lucide icons: {', '.join(missing)}")
    license_file = icons_dir.parent / "LICENSE"
    if license_file.exists():
        shutil.copyfile(license_file, OUT / "LICENSE-lucide.txt")
    print(f"wrote {len(ICONS)} icons to {OUT}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
