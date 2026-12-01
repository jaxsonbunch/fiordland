"""House style for everything the bot says. These rules are enforced, not suggested."""

import re
from pathlib import Path

from fiordland_bot.emoji import asset_names

ROOT = Path(__file__).resolve().parent.parent
SOURCES = [p for p in (ROOT / "fiordland_bot").rglob("*.py")] + [ROOT / "fiordbot.py"]
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B50\u2B06\u2194-\u21AA\u23E9-\u23FF\uFE0F]")


def test_no_em_or_en_dashes_in_source():
    for path in SOURCES:
        text = path.read_text()
        assert "\u2014" not in text and "\u2013" not in text, f"{path} contains a long dash"


def test_no_unicode_emoji_in_source():
    for path in SOURCES:
        for number, line in enumerate(path.read_text().splitlines(), 1):
            assert not EMOJI.search(line), f"{path}:{number} contains an emoji"


def test_every_icon_used_in_code_exists():
    names = set(asset_names())
    used = set()
    for path in SOURCES:
        used |= set(re.findall(r'(?:icon=|emojis\.partial\(|emojis\(|e\(|, )"(\w+)"', path.read_text()))
    referenced = set()
    for path in SOURCES:
        text = path.read_text()
        referenced |= set(re.findall(r'link\([^)]*?, "(\w+)"\)', text))
        referenced |= set(re.findall(r'icon="(\w+)"', text))
    missing = {n for n in referenced if n not in names}
    assert not missing, f"unknown icons: {sorted(missing)}"


def test_icon_files_are_square_png():
    from PIL import Image

    from fiordland_bot.emoji import ASSETS

    for name in asset_names():
        with Image.open(ASSETS / f"{name}.png") as image:
            assert image.size == (128, 128), name
        assert (ASSETS / f"{name}.png").stat().st_size < 256_000
