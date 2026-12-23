#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = ["cairosvg", "fonttools"]
# ///
"""Generate the Seekloft logo files from the mark's geometry.

Writes docs/assets/seekloft-{mark,lockup}[-dark].svg and the web app icons in
web/static/ (favicon.svg, favicon-16/32.png, apple-touch-icon.png,
icon-192/512.png, icon-maskable-512.png). cairosvg needs the system libcairo.

The wordmark is Manrope 800, outlined to paths. Get the font file with
`npm pack @fontsource/manrope` (files/manrope-latin-800-normal.woff), then:

    uv run tools/build-logo.py path/to/manrope-latin-800-normal.woff

The Android icons (android/app/src/main/res/drawable/ic_launcher_*.xml) and
web/src/lib/ui/Logo.svelte embed the same mark by hand. The latter also holds the
wordmark; copy the
wordmark path, its offset and the lockup's width from docs/assets/seekloft-lockup.svg
when it changes.
"""

import sys
from pathlib import Path

import cairosvg
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

FONT = sys.argv[1]
REPO = Path(__file__).resolve().parent.parent
ASSETS = REPO / "docs/assets"
STATIC = REPO / "web/static"
ASSETS.mkdir(parents=True, exist_ok=True)

# A gabled house (the loft) whose round attic window is a magnifier (seek).
HOUSE = "M32 10L55 29V53H9V29Z"
HANDLE = "M37.5 40.5L45 48"
CORAL = "#ff5a36"
LIGHT = {"house": "#26313a", "word": "#26313a"}
DARK = {"house": "#c9d0d5", "word": "#e4e8eb"}


LENS = (
    f'<circle cx="30" cy="33" r="9" fill="none" stroke="{CORAL}" stroke-width="5.5"/>'
    f'<path d="{HANDLE}" stroke="{CORAL}" stroke-width="6" stroke-linecap="round"/>'
)


def mark(c: dict[str, str]) -> str:
    house = c["house"]
    return (
        f'<path d="{HOUSE}" fill="{house}" stroke="{house}" stroke-width="7" '
        f'stroke-linejoin="round"/>{LENS}'
    )


def svg(w: float, h: float, body: str, label: str = "Seekloft") -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w:g} {h:g}" '
        f'role="img" aria-label="{label}">{body}</svg>\n'
    )


# Wordmark "seekloft", Manrope 800, tracking -0.03em, outlined.
font = TTFont(FONT)
upm = font["head"].unitsPerEm
gs, cmap, hmtx = font.getGlyphSet(), font.getBestCmap(), font["hmtx"]
FS = 40.0
scale = FS / upm
pen = SVGPathPen(gs, ntos=lambda v: f"{v:.2f}".rstrip("0").rstrip("."))
x = 0.0
for ch in "seekloft":
    g = cmap[ord(ch)]
    gs[g].draw(TransformPen(pen, (scale, 0, 0, -scale, x, 0)))
    x += hmtx[g][0] * scale - 0.03 * FS
word_w = x + 0.03 * FS  # no tracking after the last letter
word_d = pen.getCommands()
asc = font["OS/2"].sTypoAscender * scale
xh = font["OS/2"].sxHeight * scale
# Baseline so that the x-height band is centred on the ring (y = 33).
baseline = 33 + xh / 2
GAP = 14
lock_w = 64 + GAP + word_w
print(f"wordmark width {word_w:.1f}, lockup {lock_w:.1f}x64, ascender top {baseline - asc:.1f}")

for name, c in (("", LIGHT), ("-dark", DARK)):
    (ASSETS / f"seekloft-mark{name}.svg").write_text(svg(64, 64, mark(c)))
    word = (
        f'<path transform="translate({64 + GAP} {baseline:.2f})" d="{word_d}" fill="{c["word"]}"/>'
    )
    (ASSETS / f"seekloft-lockup{name}.svg").write_text(svg(round(lock_w, 1), 64, mark(c) + word))

# Favicon: switches with the OS colour scheme.
fav = (
    "<style>.h{fill:#26313a;stroke:#26313a}"
    "@media (prefers-color-scheme:dark){.h{fill:#c9d0d5;stroke:#c9d0d5}}</style>"
    f'<path class="h" d="{HOUSE}" stroke-width="7" stroke-linejoin="round"/>{LENS}'
)
(STATIC / "favicon.svg").write_text(svg(64, 64, fav))


def png(out: str, size: int, frac: float, bg: str | None) -> None:
    """Mark scaled to `frac` of the canvas, centred, on an optional square background."""
    s = 64 * frac
    off = (64 - s) / 2
    back = f'<rect width="64" height="64" fill="{bg}"/>' if bg else ""
    body = back + f'<g transform="translate({off:g} {off:g}) scale({frac:g})">{mark(LIGHT)}</g>'
    cairosvg.svg2png(
        bytestring=svg(64, 64, body).encode(),
        write_to=str(STATIC / out),
        output_width=size,
        output_height=size,
    )


png("favicon-16.png", 16, 1.0, None)
png("favicon-32.png", 32, 1.0, None)
png("icon-192.png", 192, 0.94, None)
png("icon-512.png", 512, 0.94, None)
png("apple-touch-icon.png", 180, 0.8, "#f3f4f5")
png("icon-maskable-512.png", 512, 0.6, "#f3f4f5")
