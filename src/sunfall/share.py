"""The picture that chat apps show under a link to the page. Drawn again on every run."""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from sunfall import config
from sunfall.snapshot import Snapshot

SIZE = (1200, 630)
SHARP = 2  # drawn larger, then shrunk, so that the curves come out smooth
INK, DIM, SUN = (240, 238, 230), (169, 167, 159), (226, 136, 93)
SUN_AT, EARTH_AT = (700, 315), (1130, 315)
SPREAD = 38  # half the angle of an arc, in degrees


def _font(paths: config.Paths, name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(paths.site / "fonts" / name, size * SHARP)


def words(shown: Snapshot) -> tuple[str, str]:
    """The number, and the line under it."""
    best = max((c.chance_now for c in shown.clouds), default=0.0)
    if not shown.clouds:
        return "0%", "No cloud from the Sun is on its way."
    number = "<1%" if best < 0.01 else ">99%" if best > 0.99 else f"{best * 100:.0f}%"
    count = len(shown.clouds)
    clouds = "1 cloud" if count == 1 else f"{count} clouds"
    return number, f"The best chance among {clouds}\nthe Sun threw out this week."


def draw(paths: config.Paths, shown: Snapshot) -> Image.Image:
    picture = Image.new("RGB", (SIZE[0] * SHARP, SIZE[1] * SHARP), "black")
    pen = ImageDraw.Draw(picture)

    def ball(at: tuple[int, int], radius: int, colour: tuple[int, int, int]) -> None:
        x, y = at
        box = [(x - radius) * SHARP, (y - radius) * SHARP, (x + radius) * SHARP]
        pen.ellipse([*box, (y + radius) * SHARP], fill=colour)

    road = EARTH_AT[0] - SUN_AT[0]
    best = max(shown.clouds, key=lambda c: c.chance_now, default=None)
    for cloud in sorted(shown.clouds, key=lambda c: c.chance_now):
        trip = (cloud.expected - cloud.launch).total_seconds()
        flown = (shown.as_of - cloud.launch).total_seconds() / trip
        if not 0.12 < flown <= 1:
            continue
        radius = road * flown
        x, y = SUN_AT
        box = [(x - radius) * SHARP, (y - radius) * SHARP, (x + radius) * SHARP]
        # The page's map with Earth moved from the bottom to the right. Pillow counts clockwise.
        light = 0.22 + 0.78 * math.sqrt(cloud.chance_now)
        colour = SUN if cloud is best else tuple(int(part * light) for part in INK)
        pen.arc(
            [*box, (y + radius) * SHARP],
            -cloud.lon - min(cloud.half_width, SPREAD),
            -cloud.lon + min(cloud.half_width, SPREAD),
            fill=colour,
            width=(7 if cloud is best else 3) * SHARP,
        )
    # The words go on their own dark half, so an arc can never run through them.
    pen.rectangle([0, 0, 600 * SHARP, SIZE[1] * SHARP], fill="black")
    ball(SUN_AT, 44, SUN)
    ball(EARTH_AT, 11, INK)

    serif, mono = "instrument-serif-latin-400-normal.woff2", "ibm-plex-mono-latin-400-normal.woff2"
    number, line = words(shown)
    left = 72 * SHARP
    pen.text((left, 62 * SHARP), "Will a solar storm hit Earth?", INK, _font(paths, serif, 46))
    pen.text((left, 420 * SHARP), number, INK, _font(paths, serif, 270), anchor="ls")
    pen.multiline_text((left, 456 * SHARP), line, DIM, _font(paths, serif, 34), spacing=6 * SHARP)
    day = f"Sunfall, {shown.as_of.day} {shown.as_of:%b %Y, %H:%M} UTC"
    pen.text((left, 562 * SHARP), day, DIM, _font(paths, mono, 20))
    return picture.resize(SIZE, Image.Resampling.LANCZOS)


def export(paths: config.Paths, shown: Snapshot) -> Path:
    path = paths.site / "data" / "share.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    draw(paths, shown).save(path, optimize=True)
    return path
