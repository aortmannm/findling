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

web/src/lib/ui/Logo.svelte embeds the same mark and wordmark path; copy the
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

STONE = "M9 45C5 34 11 20 23 14C34 8 49 10 55 21C61 32 58 45 50 51C41 57 16 57 9 45Z"
FACET = "M23 14C34 8 49 10 55 21C46 17 34 16 23 14Z"
CORAL = "#ff5a36"
LIGHT = {"stone": "#26313a", "facet": "#ffffff", "word": "#26313a"}
DARK = {"stone": "#c9d0d5", "facet": "#14181c", "word": "#e4e8eb"}


def mark(c: dict[str, str]) -> str:
    return (
        f'<path d="{STONE}" fill="{c["stone"]}"/>'
        f'<path d="{FACET}" fill="{c["facet"]}" opacity="0.18"/>'
        f'<circle cx="35" cy="33" r="10" fill="none" stroke="{CORAL}" stroke-width="5.5"/>'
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
    "<style>.s{fill:#26313a}.f{fill:#fff}"
    "@media (prefers-color-scheme:dark){.s{fill:#c9d0d5}.f{fill:#14181c}}</style>"
    f'<path class="s" d="{STONE}"/><path class="f" d="{FACET}" opacity="0.18"/>'
    f'<circle cx="35" cy="33" r="10" fill="none" stroke="{CORAL}" stroke-width="5.5"/>'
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
