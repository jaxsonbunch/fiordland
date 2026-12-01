"""The welcome image.

The Fiordland wallpaper, darkened toward the left, with the member's avatar and
their name set in plain type. No badges, buttons or footer: it is a picture, so
it only has to say hello. Drawn at twice the size and scaled down for smooth edges.
"""

from __future__ import annotations

import io
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ASSETS = Path(__file__).resolve().parent.parent.parent / "assets"
WIDTH, HEIGHT = 1100, 380
SCALE = 2
INK = (10, 16, 26)
WHITE = (255, 255, 255, 255)


@lru_cache(maxsize=16)
def font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(ASSETS / "fonts" / f"Inter-{weight}.otf"), size * SCALE)


@lru_cache(maxsize=1)
def wallpaper() -> Image.Image:
    return Image.open(ASSETS / "wallpaper.webp").convert("RGB")


def cover(image: Image.Image, width: int, height: int, focus: tuple[float, float] = (0.55, 0.62)) -> Image.Image:
    """Scale and crop to fill width by height, keeping the focus point in view."""
    ratio = max(width / image.width, height / image.height)
    resized = image.resize((round(image.width * ratio), round(image.height * ratio)), Image.LANCZOS)
    left = min(max(round(resized.width * focus[0] - width / 2), 0), resized.width - width)
    top = min(max(round(resized.height * focus[1] - height / 2), 0), resized.height - height)
    return resized.crop((left, top, left + width, top + height))


def circle(image: Image.Image, size: int) -> Image.Image:
    image = image.convert("RGBA").resize((size, size), Image.LANCZOS)
    mask = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    image.putalpha(mask.resize((size, size), Image.LANCZOS))
    return image


def fit(draw: ImageDraw.ImageDraw, text: str, weight: str, start: int, max_width: int, floor: int = 30) -> ImageFont.FreeTypeFont:
    for size in range(start, floor - 1, -2):
        candidate = font(weight, size)
        if draw.textlength(text, font=candidate) <= max_width * SCALE:
            return candidate
    return font(weight, floor)


def render(*, avatar: bytes | Image.Image, name: str, line: str = "Welcome to Fiordland", detail: str = "") -> bytes:
    """Return a PNG. line sits above the name, detail below it."""
    W, H = WIDTH * SCALE, HEIGHT * SCALE
    base = cover(wallpaper(), W, H).convert("RGBA")
    shade = Image.new("RGBA", (W, H), (*INK, 0))
    ramp = Image.new("L", (W, 1))
    ramp.putdata([int(232 - 160 * min(1.0, x / (W * 0.85))) for x in range(W)])
    shade.putalpha(ramp.resize((W, H)))
    base.alpha_composite(shade)
    draw = ImageDraw.Draw(base, "RGBA")

    size = 176 * SCALE
    ax, ay = 76 * SCALE, (H - size) // 2
    image = avatar if isinstance(avatar, Image.Image) else Image.open(io.BytesIO(avatar))
    base.alpha_composite(circle(image, size), (ax, ay))

    left = ax + size + 52 * SCALE
    room = WIDTH - left // SCALE - 60
    title = fit(draw, name, "Bold", 64, room)
    block = int(font("SemiBold", 26).size * 1.5) + int(title.size * 1.25) + (int(font("SemiBold", 26).size * 1.5) if detail else 0)
    y = (H - block) // 2
    draw.text((left, y), line, font=font("SemiBold", 26), fill=WHITE)
    y += int(font("SemiBold", 26).size * 1.5)
    draw.text((left, y), name, font=title, fill=WHITE)
    if detail:
        y += int(title.size * 1.25)
        draw.text((left, y), detail, font=font("SemiBold", 26), fill=WHITE)

    out = base.convert("RGB").resize((WIDTH, HEIGHT), Image.LANCZOS)
    buffer = io.BytesIO()
    out.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()
