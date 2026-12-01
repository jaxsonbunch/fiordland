"""Colours and constants shared by every message the bot sends."""

from __future__ import annotations

import os

SITE = "https://fiordlandlinux.org"
REPO = "Fiordland-Linux/fiordland"
GITHUB = f"https://github.com/{REPO}"
# The square icon is served from the repository. Testing from a fork can point it elsewhere.
LOGO_URL = os.environ.get("FIORDLAND_ICON_URL", f"https://raw.githubusercontent.com/{REPO}/main/bot/assets/icon.png")

# Palette taken from the website so the bot and the site read as one product.
ACCENT = 0x3E7DBB
OK = 0x4FA777
WARN = 0xD9A441
DANGER = 0xD25B5B
MUTED = 0x4B5058
INFO = 0x7FB4EA
GOLD = 0xFFC72F

# Discord limits worth naming once.
TEXT_DISPLAY_LIMIT = 4000
