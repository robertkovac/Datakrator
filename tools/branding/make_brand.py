"""Datakrator – the logo, the icon in every size the systems ask for, the wordmark and the brand board.

    python tools/branding/make_brand.py [out_dir]          (default: branding/)

The mark (after the template branding/reference/template.png): a sceptre drawn in glowing lines – its head a stack
of database disks, an emerald on top, a circuit along its rod – "rule your data". Two drawings: the full one (256 px
and up), a bolder one for 40 – 128 px and a simple one for 16 – 32 px (fewer and thicker lines). The wordmark: the sceptre, "Datakrator"
in Inter Display Bold and RULE YOUR DATA (or VLADAJTE SVOJIM PODATKOM) in spaced capitals; the letters are turned into
paths, so the SVG needs no font (Inter: SIL Open Font License).

It writes (needs rsvg-convert, Pillow; uharfbuzz for kerning when there):
  datakrator-icon.svg (256 px and up), -medium.svg (40 – 128), -small.svg (16 – 32), favicon.svg
  png/datakrator-<size>.png                       16 … 1024
  datakrator.ico (16 – 256), datakrator.icns (16@2x – 512@2x)
  datakrator-wordmark-dark.svg / -light.svg (+ .png, + -sl variants with the Slovenian line)
  datakrator-mark.svg                             the sceptre alone (no tile), for print and the web
  brand-board.png                                 everything on one sheet, like the template
"""
from __future__ import annotations

import os
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PURPLE, EMERALD, SLATE, WHITE = "#7C3AED", "#10B981", "#0F172A", "#FFFFFF"
FILL = "#131B34"            # (the inside of the sceptre: a little lighter than the slate)
FILL_TOP = "#1C2550"
MUTED = "#94A3B8"           # (the slogan on the dark background)
FONT_BOLD = "/usr/share/fonts/opentype/inter/InterDisplay-Bold.otf"
FONT_TAG = "/usr/share/fonts/opentype/inter/Inter-Medium.otf"

GLOW = """<filter id="glow" x="-30%" y="-30%" width="160%" height="160%">
      <feGaussianBlur in="SourceGraphic" stdDeviation="9" result="b"/>
      <feColorMatrix in="b" type="matrix" values="0 0 0 0 0.486  0 0 0 0 0.227  0 0 0 0 0.929  0 0 0 0.9 0" result="g"/>
      <feMerge><feMergeNode in="g"/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>"""


def sceptre(glow: bool = True, on_light: bool = False, bold: bool = False) -> str:
    """the sceptre, upright (y from -472 to 334); the caller turns and places it. bold: for 40 – 128 px – thicker
    lines, two disk lines instead of four, no fine white lines inside"""
    line = "#E2E8F0" if not on_light else "#FFFFFF"
    fill = FILL if not on_light else "#2A2350"
    top = FILL_TOP if not on_light else "#3A2F72"
    k = 1.75 if bold else 1.0                         # (the strokes)
    rx, ry, ty, by = 136, 40, -300, -110              # (the head: a stack of disks)
    body = f"M{-rx} {ty} V{by} A{rx} {ry} 0 0 0 {rx} {by} V{ty} Z"
    ys = (-237, -173) if bold else (-262, -224, -186, -148)
    seps = "".join(f'<path d="M{-rx} {y} A{rx} {ry} 0 0 0 {rx} {y}" fill="none" stroke="{PURPLE}" stroke-width="{12 * k:.0f}"/>'
                   + ("" if bold else f'<path d="M{-rx + 14} {y + 13} A{rx - 14} {ry - 5} 0 0 0 {rx - 14} {y + 13}" fill="none" '
                                      f'stroke="{line}" stroke-width="4" opacity="0.85"/>') for y in ys)
    fine = "" if bold else f"""
    <path d="M0 -24 V40 L-10 54 V122 L8 140 V222" fill="none" stroke="{line}" stroke-width="4"/>
    <circle cx="0" cy="40" r="7" fill="{EMERALD}"/><circle cx="-10" cy="122" r="7" fill="{EMERALD}"/><circle cx="8" cy="222" r="7" fill="{EMERALD}"/>
    <path d="M-14 288 L0 282 L14 288 L10 306 L0 312 L-10 306 Z" fill="none" stroke="{line}" stroke-width="4"/>
    <path d="M-48 -76 L-24 -40 L24 -40 L48 -76" fill="none" stroke="{line}" stroke-width="4"/>
    <ellipse cx="0" cy="{ty}" rx="86" ry="24" fill="none" stroke="{line}" stroke-width="5"/>"""
    leds = (f'<circle cx="78" cy="-128" r="{7 * k:.0f}" fill="{EMERALD}"/><circle cx="102" cy="-134" r="{7 * k:.0f}" fill="{EMERALD}"/>'
            + ("" if bold else f'<circle cx="78" cy="-162" r="7" fill="{EMERALD}"/>'))
    w = lambda n: f"{n * k:.0f}"  # noqa: E731
    return f"""<g{' filter="url(#glow)"' if glow else ''} stroke-linejoin="round" stroke-linecap="round">
    <rect x="-26" y="-50" width="52" height="320" rx="13" fill="{fill}" stroke="{PURPLE}" stroke-width="{w(12)}"/>
    <rect x="-40" y="168" width="80" height="32" rx="10" fill="{fill}" stroke="{PURPLE}" stroke-width="{w(12)}"/>
    <path d="M-38 278 L0 262 L38 278 L28 320 L0 334 L-28 320 Z" fill="{fill}" stroke="{PURPLE}" stroke-width="{w(12)}"/>
    <path d="M-86 -84 L-38 -30 L38 -30 L86 -84 Z" fill="{fill}" stroke="{PURPLE}" stroke-width="{w(12)}"/>
    <clipPath id="head{int(bold)}{int(on_light)}"><path d="{body}"/></clipPath>
    <path d="{body}" fill="{fill}"/>
    <g clip-path="url(#head{int(bold)}{int(on_light)})">{seps}</g>
    <path d="{body}" fill="none" stroke="{PURPLE}" stroke-width="{w(14)}"/>
    {leds}
    <ellipse cx="0" cy="{ty}" rx="{rx}" ry="{ry}" fill="{top}" stroke="{PURPLE}" stroke-width="{w(14)}"/>
    <ellipse cx="0" cy="{ty}" rx="38" ry="11" fill="none" stroke="{PURPLE}" stroke-width="{w(7)}"/>{fine}
  </g>
  <g stroke="{EMERALD}" stroke-linejoin="round" fill="none"{' filter="url(#gglow)"' if glow else ''}>
    <path d="M0 -472 L54 -404 L0 -342 L-54 -404 Z" fill="{EMERALD}" fill-opacity="{0.35 if bold else 0.18}" stroke-width="{w(12)}"/>
    {'' if bold else '<path d="M-54 -404 H54 M0 -472 L-17 -404 L0 -342 M0 -472 L17 -404 L0 -342" stroke-width="6"/>'}
  </g>"""


GGLOW = """<filter id="gglow" x="-40%" y="-40%" width="180%" height="180%">
      <feGaussianBlur in="SourceGraphic" stdDeviation="7" result="b"/>
      <feColorMatrix in="b" type="matrix" values="0 0 0 0 0.063  0 0 0 0 0.725  0 0 0 0 0.506  0 0 0 0.8 0" result="g"/>
      <feMerge><feMergeNode in="g"/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>"""
PLACE = "translate(512 512) rotate(40) scale(1.0) translate(0 69)"
PLACE_ICON = "translate(512 512) rotate(40) scale(1.08) translate(0 69)"       # (in the tile a little larger)     # (the head top-right, the pommel bottom-left)


def icon_svg(bold: bool = False) -> str:
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">
  <defs>{GLOW}{GGLOW}
    <radialGradient id="tilebg" cx="0.5" cy="0.42" r="0.75"><stop offset="0" stop-color="#18213F"/><stop offset="1" stop-color="{SLATE}"/></radialGradient>
  </defs>
  <rect width="1024" height="1024" rx="228" fill="url(#tilebg)"/>
  <rect x="30" y="30" width="964" height="964" rx="200" fill="none" stroke="{PURPLE}" stroke-width="22" filter="url(#glow)"/>
  <g transform="{PLACE_ICON}">{sceptre(bold=bold)}</g>
</svg>
"""


def small_svg() -> str:
    """16 – 32 px: the tile with a purple edge, the sceptre large in a few thick strokes (a lighter purple: it must
    stand out from the dark tile at a few pixels), the emerald as a solid diamond"""
    lp = "#A78BFA"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">
  <rect width="32" height="32" rx="7" fill="{SLATE}"/>
  <rect x="0.9" y="0.9" width="30.2" height="30.2" rx="6.3" fill="none" stroke="{PURPLE}" stroke-width="1.8"/>
  <g transform="translate(15.9 16.5) rotate(40) scale(0.97)" stroke-linecap="round">
    <path d="M0 -2 V13.6" stroke="{lp}" stroke-width="3"/>
    <path d="M-5.6 -11.4 V-4.8 A5.6 1.7 0 0 0 5.6 -4.8 V-11.4 Z" fill="{lp}"/>
    <path d="M-5.6 -8.1 A5.6 1.7 0 0 0 5.6 -8.1" fill="none" stroke="{SLATE}" stroke-width="1.1"/>
    <ellipse cx="0" cy="-11.4" rx="5.6" ry="1.7" fill="#DDD6FE"/>
    <path d="M-3 -3.6 L0 -0.6 L3 -3.6 Z" fill="{lp}"/>
    <path d="M0 -17.2 L2.5 -14.7 L0 -12.4 L-2.5 -14.7 Z" fill="{EMERALD}"/>
  </g>
</svg>
"""


def mark_svg() -> str:
    """the sceptre alone (no tile), on transparent"""
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="120 120 784 784">
  <defs>{GLOW}{GGLOW}</defs>
  <g transform="{PLACE}">{sceptre()}</g>
</svg>
"""


# ------------------------------------------------------------------ text as paths
def text_paths(text: str, font_file: str, size: float, x0: float, baseline: float, color: str, tracking: float = 0.0):
    """the text as one SVG path; tracking: extra space after each letter (in em); returns (svg, width)"""
    from fontTools.pens.svgPathPen import SVGPathPen
    from fontTools.pens.transformPen import TransformPen
    from fontTools.ttLib import TTFont
    font = TTFont(font_file)
    upm = font["head"].unitsPerEm
    gs = font.getGlyphSet()
    scale = size / upm
    try:
        import uharfbuzz as hb
        hbf = hb.Font(hb.Face(hb.Blob.from_file_path(font_file)))
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(hbf, buf, {"kern": True})
        order = font.getGlyphOrder()
        glyphs = [(order[i.codepoint], p.x_advance, p.x_offset) for i, p in zip(buf.glyph_infos, buf.glyph_positions)]
    except ImportError:
        cmap = font.getBestCmap()
        glyphs = [(cmap[ord(c)], gs[cmap[ord(c)]].width, 0) for c in text]
    from fontTools.pens.boundsPen import BoundsPen
    pen, bounds = SVGPathPen(gs), BoundsPen(gs)
    x = x0
    for n, (name, adv, off) in enumerate(glyphs):
        t = (scale, 0, 0, -scale, x + off * scale, baseline)
        gs[name].draw(TransformPen(pen, t))
        gs[name].draw(TransformPen(bounds, t))
        x += adv * scale + (tracking * size if n < len(glyphs) - 1 else 0)
    text_paths.ink = (bounds.bounds[0], bounds.bounds[2]) if bounds.bounds else (x0, x)   # (where the ink is: left, right)
    return f'<path fill="{color}" d="{pen.getCommands()}"/>', x - x0


def fit_line(text: str, font_file: str, size: float, color: str, left: float, right: float):
    """a line whose ink spans exactly from left to right: the space between the letters is chosen for it; when the
    line is too long even with a little space, the letters get smaller"""
    _, _ = text_paths(text, font_file, size, 0, 0, color, 0.0)
    ink0 = text_paths.ink[1] - text_paths.ink[0]
    gaps = len(text) - 1
    want = right - left
    track = (want - ink0) / (gaps * size)
    if track < 0.12:                                    # (too long: smaller letters, a little space between them)
        size = size * want / (ink0 + 0.12 * size * gaps)
        track = 0.12
        _, _ = text_paths(text, font_file, size, 0, 0, color, 0.0)
        ink0 = text_paths.ink[1] - text_paths.ink[0]
        track = (want - ink0) / (gaps * size)
    svg, _ = text_paths(text, font_file, size, 0, 0, color, track)
    shift = left - text_paths.ink[0]
    return svg, shift, size, track


def wordmark_svg(dark: bool, tagline: str = "RULE YOUR DATA") -> tuple[str, int, int]:
    pad, mark = 48, 300
    name_c = WHITE if dark else SLATE
    tag_c = MUTED if dark else SLATE
    name, nw = text_paths("Datakrator", FONT_BOLD, 150, 0, 0, name_c)
    ink_l, ink_r = text_paths.ink                       # (the ink of the name: from the D to the end of the r)
    # the line spans the whole name – from the left edge of the D to the right edge of the r
    tag, shift, _, _ = fit_line(tagline, FONT_TAG, 42, tag_c, ink_l, ink_r)
    tx = pad + mark + 36
    w = int(tx + max(nw, ink_r)) + pad
    h = mark + 2 * pad
    bg = f'<rect width="{w}" height="{h}" rx="36" fill="{SLATE}"/>' if dark else ""
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">
  <defs>{GLOW}{GGLOW}</defs>
  {bg}
  <g transform="translate({pad} {pad}) scale({mark / 784}) translate(-120 -120)"><g transform="{PLACE}">{sceptre(glow=dark, on_light=not dark)}</g></g>
  <g transform="translate({tx} {pad + 196})">{name}</g>
  <g transform="translate({tx + shift:.2f} {pad + 262})">{tag}</g>
</svg>
"""
    return svg, w, h


def splash_svg(tagline: str = "RULE YOUR DATA") -> str:
    """the start screen of the program: the wordmark that lights up (CSS animations inside the SVG – they run also
    when it is shown with <img>). First the purple lines of the sceptre are drawn, then it starts to glow, the emerald
    appears, the lights of the disks blink, the name and the line come up. Without the animations (reduced motion,
    a renderer without CSS animations) it is the finished wordmark."""
    pad, mark = 48, 300
    name, nw = text_paths("Datakrator", FONT_BOLD, 150, 0, 0, WHITE)
    ink_l, ink_r = text_paths.ink
    tag, shift, _, _ = fit_line(tagline, FONT_TAG, 42, MUTED, ink_l, ink_r)
    tx = pad + mark + 36
    w = int(tx + max(nw, ink_r)) + pad
    h = mark + 2 * pad
    full = sceptre(glow=True)
    cut = full.index('\n  <g stroke="' + EMERALD + '"')
    body, gem = full[:cut], full[cut:]
    import re
    plain = sceptre(glow=False)
    plain = plain[:plain.index('\n  <g stroke="' + EMERALD + '"')]
    lines = re.sub(r"<(rect|path|ellipse|circle) ", r'<\1 pathLength="1" ', plain)
    lines = lines.replace("clipPath id=\"head", "clipPath id=\"lhead").replace("url(#head", "url(#lhead")
    body = body.replace("<circle ", '<circle class="led" ')
    gem = gem.replace("<g ", '<g class="gem" ', 1)
    css = """
    .lines * { stroke-dasharray: 1; animation: draw .7s cubic-bezier(.4,0,.2,1) both; }
    .lines circle { animation: none; opacity: 0; }
    .lit { animation: lit .45s ease-out .6s both; }
    .gem { transform-box: fill-box; transform-origin: 50% 70%; animation: gem .45s cubic-bezier(.3,1.6,.5,1) .85s both; }
    .led { animation: led .3s steps(2, jump-none) 1s 2 both; }
    .name { animation: rise .5s cubic-bezier(.2,.8,.2,1) .75s both; }
    .tag { animation: fade .5s ease-out 1.05s both; }
    @keyframes draw { from { stroke-dashoffset: 1; fill-opacity: 0; } 70% { fill-opacity: 0; } to { stroke-dashoffset: 0; fill-opacity: 1; } }
    @keyframes lit { from { opacity: 0; } to { opacity: 1; } }
    @keyframes gem { from { opacity: 0; transform: scale(.2); } to { opacity: 1; transform: none; } }
    @keyframes led { from { opacity: .25; } to { opacity: 1; } }
    @keyframes rise { from { opacity: 0; transform: translateY(24px); } to { opacity: 1; transform: none; } }
    @keyframes fade { from { opacity: 0; } to { opacity: 1; } }
    @media (prefers-reduced-motion: reduce) { * { animation: none !important; } .lines { display: none; } }"""
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">
  <defs>{GLOW}{GGLOW}<style>{css}
  </style></defs>
  <g transform="translate({pad} {pad}) scale({mark / 784}) translate(-120 -120)"><g transform="{PLACE}">
    <g class="lines">{lines}</g>
    <g class="lit">{body}</g>{gem}
  </g></g>
  <g class="name"><g transform="translate({tx} {pad + 196})">{name}</g></g>
  <g class="tag"><g transform="translate({tx + shift:.2f} {pad + 262})">{tag}</g></g>
</svg>
"""


def app_assets(out_static: str, brand_out: str, pngs: dict):
    """the icons of the program (datakrator/web/static): the window, the taskbar, the tab of the browser, the
    header, the start screen"""
    import shutil
    os.makedirs(os.path.join(out_static, "brand"), exist_ok=True)
    open(os.path.join(out_static, "icon.svg"), "w").write(icon_svg(bold=True))
    shutil.copyfile(pngs[256], os.path.join(out_static, "icon.png"))
    shutil.copyfile(os.path.join(brand_out, "datakrator.ico"), os.path.join(out_static, "icon.ico"))
    open(os.path.join(out_static, "favicon.svg"), "w").write(small_svg())
    open(os.path.join(out_static, "brand", "logo.svg"), "w").write(small_svg())
    open(os.path.join(out_static, "brand", "icon.svg"), "w").write(icon_svg(bold=True))
    open(os.path.join(out_static, "brand", "mark.svg"), "w").write(mark_svg())
    open(os.path.join(out_static, "brand", "splash.svg"), "w").write(splash_svg())
    open(os.path.join(out_static, "brand", "wordmark-dark.svg"), "w").write(wordmark_svg(True)[0])
    open(os.path.join(out_static, "brand", "wordmark-light.svg"), "w").write(wordmark_svg(False)[0])


def og(wordmark_png: str, path: str):
    """the picture of a link to the presentation page (Open Graph, 1200 × 630)"""
    im = Image.new("RGB", (1200, 630), SLATE)
    wm = Image.open(wordmark_png).convert("RGBA")
    wm.thumbnail((1040, 400))
    im.paste(wm, ((1200 - wm.width) // 2, (630 - wm.height) // 2), wm)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im.save(path)


def render(svg_path: str, png_path: str, w: int, h: int | None = None):
    subprocess.run(["rsvg-convert", "-w", str(w), "-h", str(h or w), svg_path, "-o", png_path], check=True)


def board(out: str, pngs: dict, marks: dict):
    """the brand board, laid out like the template: the logo, the icon, the colours, the light variant"""
    W, H = 1680, 1000
    im = Image.new("RGB", (W, H), SLATE)
    d = ImageDraw.Draw(im)
    f_label = ImageFont.truetype(FONT_TAG, 24)
    f_hex = ImageFont.truetype("/usr/share/fonts/opentype/inter/Inter-Regular.otf", 21)
    big = Image.open(marks["dark"]).convert("RGBA")
    big.thumbnail((1100, 340))
    im.paste(big, ((W - big.width) // 2, 40), big)
    d.line((90, 420, W - 90, 420), fill="#26314F", width=2)
    icon = Image.open(pngs[512]).convert("RGBA").resize((300, 300), Image.LANCZOS)
    im.paste(icon, (130, 480), icon)
    for i, s in enumerate((64, 32, 16)):
        sm = Image.open(pngs[s]).convert("RGBA")
        im.paste(sm, (460, 500 + i * 90), sm)
    d.text((280, 810), "App icon · 512 / 64 / 32 / 16 px", fill=MUTED, font=f_label, anchor="mm")
    d.line((560, 470, 560, 900), fill="#26314F", width=2)
    sw = [("Electric Purple", PURPLE), ("Emerald Green", EMERALD), ("Dark Slate", SLATE), ("Crisp White", WHITE)]
    for i, (n, c) in enumerate(sw):
        x = 620 + i * 260
        d.ellipse((x, 480, x + 56, 536), fill=c, outline="#334155" if c == SLATE else None, width=2)
        d.text((x + 72, 486), n, fill=WHITE, font=f_label)
        d.text((x + 72, 516), c, fill=MUTED, font=f_hex)
    d.line((620, 580, W - 90, 580), fill="#26314F", width=2)
    d.rounded_rectangle((620, 610, W - 90, 900), radius=24, fill=WHITE, outline="#CBD5E1", width=3)
    light = Image.open(marks["light"]).convert("RGBA")
    light.thumbnail((860, 230))
    im.paste(light, (620 + (W - 90 - 620 - light.width) // 2, 630), light)
    d.text(((620 + W - 90) // 2, 940), "Light mode", fill=MUTED, font=f_label, anchor="mm")
    im.save(os.path.join(out, "brand-board.png"))


def main(out: str):
    os.makedirs(os.path.join(out, "png"), exist_ok=True)
    big, small = os.path.join(out, "datakrator-icon.svg"), os.path.join(out, "datakrator-icon-small.svg")
    medium = os.path.join(out, "datakrator-icon-medium.svg")
    open(big, "w").write(icon_svg())
    open(medium, "w").write(icon_svg(bold=True))
    open(small, "w").write(small_svg())
    open(os.path.join(out, "favicon.svg"), "w").write(small_svg())
    open(os.path.join(out, "datakrator-mark.svg"), "w").write(mark_svg())
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256, 512, 1024]
    pngs = {}
    for s in sizes:
        p = os.path.join(out, "png", f"datakrator-{s}.png")
        render(small if s <= 32 else medium if s <= 128 else big, p, s)
        pngs[s] = p
    ico = [Image.open(pngs[s]).convert("RGBA") for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)]
    ico[-1].save(os.path.join(out, "datakrator.ico"), sizes=[(i.width, i.height) for i in ico], append_images=ico[:-1])
    # (each size of the .icns from its own drawing – 16@2x from the small one – not scaled down from 1024)
    Image.open(pngs[1024]).save(os.path.join(out, "datakrator.icns"),
                                append_images=[Image.open(pngs[s]) for s in (16, 32, 64, 128, 256, 512)])
    marks = {}
    for dark in (True, False):
        for tag, suffix in (("RULE YOUR DATA", ""), ("VLADAJTE SVOJIM PODATKOM", "-sl")):
            svg, w, h = wordmark_svg(dark, tag)
            name = f"datakrator-wordmark-{'dark' if dark else 'light'}{suffix}"
            open(os.path.join(out, name + ".svg"), "w").write(svg)
            render(os.path.join(out, name + ".svg"), os.path.join(out, name + ".png"), w * 2, h * 2)
            if not suffix:
                marks["dark" if dark else "light"] = os.path.join(out, name + ".png")
    board(out, pngs, marks)
    if os.path.abspath(out) == os.path.join(ROOT, "branding"):        # (the project: the icons of the program too)
        app_assets(os.path.join(ROOT, "datakrator", "web", "static"), out, pngs)
        og(marks["dark"], os.path.join(ROOT, "site", "og.png"))
    print(f"{out}: {len(sizes)} sizes, .ico, .icns, wordmarks (EN, SL), brand-board.png")


if __name__ == "__main__":
    main(os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "branding")))
