"""Datakrator – the first mark (a gold crown on database cylinders, 29. 12. 2026), kept for the variant sheet.

    python tools/branding/make_brand.py [out_dir]          (default: branding/)

The icon: a stack of database cylinders under a gold crown on royal indigo – "the ruler of the data". Two drawings:
the full one (48 px and up) and a simpler one for 16 – 32 px (fewer, thicker shapes). The wordmark: the icon and
"Datakrator" in Inter Display (SIL Open Font License) – the letters are turned into paths, so the SVG needs no font.

It writes (needs rsvg-convert, Pillow; uharfbuzz for kerning when there):
  datakrator-icon.svg, datakrator-icon-small.svg     the drawings
  png/datakrator-<size>.png                         16 … 1024
  datakrator.ico                                    Windows (16 – 256)
  datakrator.icns                                   macOS (16 – 1024)
  datakrator-wordmark-light.svg / -dark.svg (+ .png) the logo for light and dark backgrounds
  favicon.svg                                       the web page
  preview.png                                       all of it on one sheet
"""
from __future__ import annotations

import os
import subprocess
import sys

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

INDIGO_1, INDIGO_2, INK = "#4A35B0", "#1F1458", "#2E2178"
GOLD_1, GOLD_2, GOLD_3, GOLD_LINE = "#FFE08A", "#F4B940", "#D98E1F", "#B8730F"
GOLD_TEXT_LIGHT, GOLD_TEXT_DARK = "#C47F12", "#F4B940"
FONT = "/usr/share/fonts/opentype/inter/InterDisplay-Bold.otf"

DEFS = f"""<defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{INDIGO_1}"/><stop offset="1" stop-color="{INDIGO_2}"/></linearGradient>
    <linearGradient id="body" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#FFFFFF"/><stop offset="0.55" stop-color="#F1EEFF"/><stop offset="1" stop-color="#CFC6F5"/></linearGradient>
    <linearGradient id="gold" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{GOLD_1}"/><stop offset="0.55" stop-color="{GOLD_2}"/><stop offset="1" stop-color="{GOLD_3}"/></linearGradient>
    <clipPath id="cyl"><path d="M252 548 V796 A260 74 0 0 0 772 796 V548 Z"/></clipPath>
  </defs>"""


def symbol(tile: bool = True) -> str:
    """the full drawing in a 1024 box (tile: the indigo rounded square behind it)"""
    bg = '<rect width="1024" height="1024" rx="228" fill="url(#bg)"/>' if tile else ""
    return f"""{bg}
  <g clip-path="url(#cyl)">
    <path d="M252 548 V796 A260 74 0 0 0 772 796 V548 Z" fill="url(#body)"/>
    <path d="M252 630 A260 74 0 0 0 772 630" fill="none" stroke="{INK}" stroke-width="22"/>
    <path d="M252 712 A260 74 0 0 0 772 712" fill="none" stroke="{INK}" stroke-width="22"/>
  </g>
  <ellipse cx="512" cy="548" rx="260" ry="74" fill="#E6E0FF"/>
  <path d="M322 522 L304 330 L410 418 L512 250 L614 418 L720 330 L702 522 Q512 562 322 522 Z" fill="url(#gold)" stroke="{GOLD_LINE}" stroke-width="10" stroke-linejoin="round"/>
  <path d="M326 476 Q512 510 698 476" fill="none" stroke="{GOLD_LINE}" stroke-width="10" stroke-linecap="round"/>
  <circle cx="304" cy="324" r="28" fill="{GOLD_1}" stroke="{GOLD_LINE}" stroke-width="10"/>
  <circle cx="512" cy="242" r="32" fill="{GOLD_1}" stroke="{GOLD_LINE}" stroke-width="10"/>
  <circle cx="720" cy="324" r="28" fill="{GOLD_1}" stroke="{GOLD_LINE}" stroke-width="10"/>
  <circle cx="512" cy="502" r="16" fill="{INDIGO_1}"/>
  <circle cx="424" cy="496" r="12" fill="{INDIGO_1}"/>
  <circle cx="600" cy="496" r="12" fill="{INDIGO_1}"/>"""


def icon_svg() -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">\n  {DEFS}\n  {symbol()}\n</svg>\n'


def small_svg() -> str:
    """16 – 32 px: a fuller tile, one cylinder line, a crown of three plain points – nothing thinner than a pixel"""
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">
  <defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{INDIGO_1}"/><stop offset="1" stop-color="{INDIGO_2}"/></linearGradient></defs>
  <rect width="32" height="32" rx="7" fill="url(#bg)"/>
  <path d="M6 17.5 V25 A10 3 0 0 0 26 25 V17.5 Z" fill="#F1EEFF"/>
  <path d="M6 21.2 A10 3 0 0 0 26 21.2" fill="none" stroke="{INK}" stroke-width="1.5"/>
  <ellipse cx="16" cy="17.5" rx="10" ry="3" fill="#DCD5FF"/>
  <path d="M8.5 17 L7.5 8.5 L12 12.5 L16 5.5 L20 12.5 L24.5 8.5 L23.5 17 Q16 18.6 8.5 17 Z" fill="{GOLD_2}"/>
</svg>
"""


def text_paths(text_parts, size: float, x0: float, baseline: float):
    """the text as SVG paths (Inter Display Bold), with kerning when uharfbuzz is there; returns (svg, width)"""
    from fontTools.pens.svgPathPen import SVGPathPen
    from fontTools.pens.transformPen import TransformPen
    from fontTools.ttLib import TTFont
    font = TTFont(FONT)
    upm = font["head"].unitsPerEm
    gs = font.getGlyphSet()
    cmap = font.getBestCmap()
    scale = size / upm
    full = "".join(t for t, _ in text_parts)
    try:
        import uharfbuzz as hb
        blob = hb.Blob.from_file_path(FONT)
        hbf = hb.Font(hb.Face(blob))
        buf = hb.Buffer()
        buf.add_str(full)
        buf.guess_segment_properties()
        hb.shape(hbf, buf, {"kern": True, "liga": True})
        order = font.getGlyphOrder()
        glyphs = [(order[i.codepoint], p.x_advance, p.x_offset) for i, p in zip(buf.glyph_infos, buf.glyph_positions)]
    except ImportError:
        glyphs = [(cmap[ord(c)], gs[cmap[ord(c)]].width, 0) for c in full]
    out, x, i = [], x0, 0
    for text, color in text_parts:
        pen = SVGPathPen(gs)
        for _ in text:
            name, adv, off = glyphs[i]
            gs[name].draw(TransformPen(pen, (scale, 0, 0, -scale, x + off * scale, baseline)))
            x += adv * scale
            i += 1
        out.append(f'<path fill="{color}" d="{pen.getCommands()}"/>')
    return "\n  ".join(out), x - x0


def wordmark_svg(dark: bool) -> tuple[str, int, int]:
    h, icon = 256, 256
    text, width = text_paths([("Data", "#FFFFFF" if dark else INK), ("krator", GOLD_TEXT_DARK if dark else GOLD_TEXT_LIGHT)],
                             150, icon + 44, 184)
    pad = 40                                              # (room around it, also on the dark background)
    w = int(icon + 44 + width) + 2 * pad
    h += 2 * pad
    bg = f'<rect width="{w}" height="{h}" rx="32" fill="#17112E"/>' if dark else ""
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">
  {DEFS}
  {bg}
  <g transform="translate({pad} {pad})">
  <g transform="scale(0.25)">{symbol()}</g>
  {text}
  </g>
</svg>
"""
    return svg, w, h


def render(svg_path: str, png_path: str, w: int, h: int | None = None):
    subprocess.run(["rsvg-convert", "-w", str(w), "-h", str(h or w), svg_path, "-o", png_path], check=True)


def main(out: str):
    os.makedirs(os.path.join(out, "png"), exist_ok=True)
    big, small = os.path.join(out, "datakrator-icon.svg"), os.path.join(out, "datakrator-icon-small.svg")
    open(big, "w").write(icon_svg())
    open(small, "w").write(small_svg())
    open(os.path.join(out, "favicon.svg"), "w").write(small_svg())
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256, 512, 1024]
    pngs = {}
    for s in sizes:
        p = os.path.join(out, "png", f"datakrator-{s}.png")
        render(small if s <= 32 else big, p, s)
        pngs[s] = p
    ico = [Image.open(pngs[s]).convert("RGBA") for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)]
    ico[-1].save(os.path.join(out, "datakrator.ico"), sizes=[(i.width, i.height) for i in ico], append_images=ico[:-1])
    # (each size of the .icns from its own drawing – 16 and 32 from the small one – not scaled down from 1024)
    Image.open(pngs[1024]).save(os.path.join(out, "datakrator.icns"),
                                append_images=[Image.open(pngs[s]) for s in (16, 32, 64, 128, 256, 512)])
    marks = []
    for dark in (False, True):
        svg, w, h = wordmark_svg(dark)
        name = f"datakrator-wordmark-{'dark' if dark else 'light'}"
        open(os.path.join(out, name + ".svg"), "w").write(svg)
        render(os.path.join(out, name + ".svg"), os.path.join(out, name + ".png"), w * 2, h * 2)
        marks.append(os.path.join(out, name + ".png"))
    # the sheet: the sizes at 1:1 (and 16 / 32 also 4×), the wordmarks
    sheet = Image.new("RGBA", (1600, 1000), (246, 245, 250, 255))
    x = 40
    for s in (512, 256, 128, 64, 48, 32, 16):
        im = Image.open(pngs[s]).convert("RGBA")
        sheet.paste(im, (x, 40 + (512 - s) // 2), im)
        x += s + 28
    for i, s in enumerate((16, 32)):
        im = Image.open(pngs[s]).convert("RGBA").resize((s * 4, s * 4), Image.NEAREST)
        sheet.paste(im, (1180 + i * 120, 440), im)
    for i, m in enumerate(marks):
        im = Image.open(m).convert("RGBA")
        im.thumbnail((760, 200))
        sheet.paste(im, (40 + i * 790, 640), im)
    sheet.convert("RGB").save(os.path.join(out, "preview.png"))
    print(f"{out}: {len(sizes)} sizes, .ico, .icns, wordmarks, preview.png")


if __name__ == "__main__":
    main(os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "branding")))
