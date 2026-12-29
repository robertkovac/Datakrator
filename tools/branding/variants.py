"""Datakrator – variants of the mark (other symbols of a ruler), for choosing:

    python tools/branding/variants.py [out_dir]      (default: branding/variants)

Each variant: an SVG (1024 box, the indigo tile) and its PNG at 512 / 64 / 32; sheet.png shows them side by side,
each at 256, 64 and 32 px (an icon must hold up at 32 px). The colours are those of make_brand.py.
"""
from __future__ import annotations

import math
import os
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from crown_v1 import GOLD_1, GOLD_2, GOLD_3, GOLD_LINE, INDIGO_1, INDIGO_2, INK, ROOT, symbol  # noqa: E402

GRAD = f"""
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{INDIGO_1}"/><stop offset="1" stop-color="{INDIGO_2}"/></linearGradient>
    <linearGradient id="body" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#FFFFFF"/><stop offset="0.55" stop-color="#F1EEFF"/><stop offset="1" stop-color="#CFC6F5"/></linearGradient>
    <linearGradient id="gold" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{GOLD_1}"/><stop offset="0.55" stop-color="{GOLD_2}"/><stop offset="1" stop-color="{GOLD_3}"/></linearGradient>
    <linearGradient id="goldh" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{GOLD_3}"/><stop offset="0.45" stop-color="{GOLD_1}"/><stop offset="1" stop-color="{GOLD_3}"/></linearGradient>
    <radialGradient id="sphere" cx="0.38" cy="0.32" r="0.75"><stop offset="0" stop-color="#FFFFFF"/><stop offset="0.6" stop-color="#EEEAFF"/><stop offset="1" stop-color="#BDB2F0"/></radialGradient>
    <radialGradient id="goldr" cx="0.4" cy="0.35" r="0.7"><stop offset="0" stop-color="{GOLD_1}"/><stop offset="0.6" stop-color="{GOLD_2}"/><stop offset="1" stop-color="{GOLD_3}"/></radialGradient>"""
TILE = '<rect width="1024" height="1024" rx="228" fill="url(#bg)"/>'
_n = [0]


def cyl(cx, ty, rx, ry, h, lines=2, top="#E6E0FF", body="url(#body)", ink=INK, sw=None):
    """a database cylinder: its body, the lines between its disks (clipped to it), its top"""
    _n[0] += 1
    cid = f"c{_n[0]}"
    sw = sw or max(rx * 0.085, 6)
    d = f"M{cx - rx} {ty} V{ty + h} A{rx} {ry} 0 0 0 {cx + rx} {ty + h} V{ty} Z"
    ls = "".join(f'<path d="M{cx - rx} {ty + h * k / (lines + 1):.1f} A{rx} {ry} 0 0 0 {cx + rx} {ty + h * k / (lines + 1):.1f}" '
                 f'fill="none" stroke="{ink}" stroke-width="{sw:.1f}"/>' for k in range(1, lines + 1))
    return (f'<clipPath id="{cid}"><path d="{d}"/></clipPath><g clip-path="url(#{cid})"><path d="{d}" fill="{body}"/>{ls}</g>'
            f'<ellipse cx="{cx}" cy="{ty}" rx="{rx}" ry="{ry}" fill="{top}"/>')


def gem(cx, cy, r):
    return f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{GOLD_1}" stroke="{GOLD_LINE}" stroke-width="{max(r * 0.3, 6):.0f}"/>'


# ------------------------------------------------------------------ the variants
def v_crown():
    return symbol()


def v_sceptre():
    """a sceptre whose head is a database"""
    return TILE + f"""
  <rect x="474" y="455" width="76" height="430" rx="38" fill="url(#goldh)" stroke="{GOLD_LINE}" stroke-width="10"/>
  <rect x="452" y="700" width="120" height="34" rx="17" fill="url(#goldh)" stroke="{GOLD_LINE}" stroke-width="10"/>
  <rect x="452" y="776" width="120" height="34" rx="17" fill="url(#goldh)" stroke="{GOLD_LINE}" stroke-width="10"/>
  <circle cx="512" cy="900" r="46" fill="url(#goldr)" stroke="{GOLD_LINE}" stroke-width="10"/>
  <ellipse cx="512" cy="462" rx="128" ry="38" fill="url(#gold)" stroke="{GOLD_LINE}" stroke-width="10"/>
  {cyl(512, 268, 172, 50, 180)}
  <ellipse cx="512" cy="268" rx="172" ry="50" fill="none" stroke="{GOLD_LINE}" stroke-width="12"/>
  <ellipse cx="512" cy="232" rx="44" ry="14" fill="url(#gold)" stroke="{GOLD_LINE}" stroke-width="8"/>
  <path d="M512 92 L550 170 L512 222 L474 170 Z" fill="url(#gold)" stroke="{GOLD_LINE}" stroke-width="10" stroke-linejoin="round"/>"""


def v_sceptre_cross():
    """the stack and a sceptre across behind it"""
    return TILE + f"""
  <g transform="translate(-10 58) rotate(36 512 540)">
    <rect x="482" y="150" width="60" height="620" rx="30" fill="url(#goldh)" stroke="{GOLD_LINE}" stroke-width="10"/>
    <rect x="462" y="250" width="100" height="30" rx="15" fill="url(#goldh)" stroke="{GOLD_LINE}" stroke-width="9"/>
    <rect x="462" y="320" width="100" height="30" rx="15" fill="url(#goldh)" stroke="{GOLD_LINE}" stroke-width="9"/>
    <circle cx="512" cy="146" r="72" fill="url(#goldr)" stroke="{GOLD_LINE}" stroke-width="10"/>
    <path d="M442 152 Q512 182 582 152" fill="none" stroke="{GOLD_LINE}" stroke-width="10"/>
    <path d="M512 0 L546 56 L512 84 L478 56 Z" fill="url(#gold)" stroke="{GOLD_LINE}" stroke-width="9" stroke-linejoin="round"/>
  </g>
  {cyl(452, 530, 230, 66, 290)}"""


def v_orb():
    """the orb of a ruler – a sphere of data disks, a gold band, a gem on top"""
    return TILE + f"""
  <clipPath id="sph"><circle cx="512" cy="590" r="290"/></clipPath>
  <circle cx="512" cy="590" r="290" fill="url(#sphere)"/>
  <g clip-path="url(#sph)" fill="none" stroke="{INK}" stroke-width="22">
    <path d="M222 700 A290 64 0 0 0 802 700"/><path d="M222 790 A290 56 0 0 0 802 790"/>
  </g>
  <g clip-path="url(#sph)">
    <path d="M222 590 A290 74 0 0 0 802 590" fill="none" stroke="url(#gold)" stroke-width="56"/>
    <path d="M222 590 A290 74 0 0 0 802 590" fill="none" stroke="{GOLD_LINE}" stroke-width="6" transform="translate(0 -28)"/>
    <path d="M222 590 A290 74 0 0 0 802 590" fill="none" stroke="{GOLD_LINE}" stroke-width="6" transform="translate(0 28)"/>
    <rect x="484" y="290" width="56" height="320" fill="url(#goldh)"/>
  </g>
  <circle cx="512" cy="590" r="290" fill="none" stroke="#2E2178" stroke-opacity="0.25" stroke-width="8"/>
  <ellipse cx="512" cy="300" rx="70" ry="22" fill="url(#gold)" stroke="{GOLD_LINE}" stroke-width="9"/>
  <path d="M512 130 L560 218 L512 276 L464 218 Z" fill="url(#gold)" stroke="{GOLD_LINE}" stroke-width="10" stroke-linejoin="round"/>"""


def v_throne():
    """a throne – a gold back with three points, the seat a database"""
    return TILE + f"""
  <path d="M300 640 L300 300 L390 360 L512 200 L634 360 L724 300 L724 640 Z" fill="url(#gold)" stroke="{GOLD_LINE}" stroke-width="12" stroke-linejoin="round"/>
  <path d="M360 620 L360 400 L420 430 L512 320 L604 430 L664 400 L664 620 Z" fill="{INDIGO_1}" stroke="{GOLD_LINE}" stroke-width="8" stroke-linejoin="round"/>
  {gem(300, 292, 26)}{gem(512, 190, 30)}{gem(724, 292, 26)}
  <rect x="232" y="560" width="64" height="250" rx="22" fill="url(#goldh)" stroke="{GOLD_LINE}" stroke-width="10"/>
  <rect x="728" y="560" width="64" height="250" rx="22" fill="url(#goldh)" stroke="{GOLD_LINE}" stroke-width="10"/>
  {gem(264, 556, 30)}{gem(760, 556, 30)}
  {cyl(512, 640, 250, 64, 170, lines=1)}
  <rect x="300" y="866" width="56" height="50" rx="12" fill="url(#gold)" stroke="{GOLD_LINE}" stroke-width="8"/>
  <rect x="668" y="866" width="56" height="50" rx="12" fill="url(#gold)" stroke="{GOLD_LINE}" stroke-width="8"/>"""


def v_seal():
    """the royal seal – a gold medallion with an engraved database and crown"""
    pts = []
    for i in range(361):
        a = math.radians(i)
        r = 372 + 16 * math.cos(24 * a)
        pts.append(f"{512 + r * math.cos(a):.1f},{512 + r * math.sin(a):.1f}")
    edge = "M" + " L".join(pts) + " Z"
    eng = "#9A5E0A"
    return TILE + f"""
  <path d="{edge}" fill="url(#goldr)" stroke="{GOLD_LINE}" stroke-width="8"/>
  <circle cx="512" cy="512" r="300" fill="none" stroke="{eng}" stroke-width="14"/>
  <circle cx="512" cy="512" r="272" fill="none" stroke="{eng}" stroke-width="5"/>
  {cyl(512, 520, 150, 42, 170, top="none", body="none", ink=eng, sw=14)}
  <path d="M362 520 V690 A150 42 0 0 0 662 690 V520" fill="none" stroke="{eng}" stroke-width="14"/>
  <ellipse cx="512" cy="520" rx="150" ry="42" fill="none" stroke="{eng}" stroke-width="14"/>
  <path d="M410 470 L398 340 L460 392 L512 300 L564 392 L626 340 L614 470 Q512 492 410 470 Z" fill="none" stroke="{eng}" stroke-width="14" stroke-linejoin="round"/>"""


def v_crown_of_data():
    """a crown whose points are databases"""
    return TILE + f"""
  {cyl(338, 420, 82, 24, 150, lines=1)}
  {cyl(686, 420, 82, 24, 150, lines=1)}
  {cyl(512, 300, 96, 28, 270, lines=2)}
  {gem(338, 388, 26)}{gem(686, 388, 26)}{gem(512, 262, 30)}
  <path d="M248 566 Q512 616 776 566 L776 716 Q512 770 248 716 Z" fill="url(#gold)" stroke="{GOLD_LINE}" stroke-width="12" stroke-linejoin="round"/>
  <path d="M256 600 Q512 650 768 600" fill="none" stroke="{GOLD_LINE}" stroke-width="8"/>
  <circle cx="512" cy="680" r="26" fill="{INDIGO_1}"/><circle cx="392" cy="668" r="18" fill="{INDIGO_1}"/><circle cx="632" cy="668" r="18" fill="{INDIGO_1}"/>"""


def v_laurel():
    """the stack in a laurel wreath (an imperator)"""
    def twig(p0, p1, p2, mirror):
        out = [f'<path d="M{p0[0]} {p0[1]} Q{p1[0]} {p1[1]} {p2[0]} {p2[1]}" fill="none" stroke="{GOLD_LINE}" stroke-width="12" stroke-linecap="round"/>']
        for k in range(7):
            t = 0.12 + k * 0.13
            x = (1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0]
            y = (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]
            dx = 2 * (1 - t) * (p1[0] - p0[0]) + 2 * t * (p2[0] - p1[0])
            dy = 2 * (1 - t) * (p1[1] - p0[1]) + 2 * t * (p2[1] - p1[1])
            ang = math.degrees(math.atan2(dy, dx))
            nx, ny = -dy / math.hypot(dx, dy), dx / math.hypot(dx, dy)
            for side in (-1, 1):
                lx, ly = x + side * nx * 34, y + side * ny * 34
                a = ang + side * 32 * (-1 if mirror else 1)
                out.append(f'<ellipse cx="{lx:.0f}" cy="{ly:.0f}" rx="50" ry="19" fill="url(#gold)" stroke="{GOLD_LINE}" '
                           f'stroke-width="6" transform="rotate({a:.0f} {lx:.0f} {ly:.0f})"/>')
        out.append(f'<ellipse cx="{p2[0]}" cy="{p2[1] - 30}" rx="19" ry="50" fill="url(#gold)" stroke="{GOLD_LINE}" stroke-width="6" '
                   f'transform="rotate({20 if mirror else -20} {p2[0]} {p2[1] - 30})"/>')
        return "".join(out)
    return (TILE + twig((470, 870), (180, 760), (250, 330), False) + twig((554, 870), (844, 760), (774, 330), True)
            + cyl(512, 400, 186, 54, 330) + gem(512, 876, 24))


VARIANTS = [
    ("A", "Krona (sedanja)", v_crown),
    ("B", "Žezlo z glavo iz podatkov", v_sceptre),
    ("C", "Žezlo za skladom", v_sceptre_cross),
    ("D", "Vladarsko jabolko", v_orb),
    ("E", "Prestol", v_throne),
    ("F", "Pečat", v_seal),
    ("G", "Krona iz baz", v_crown_of_data),
    ("H", "Lovorjev venec", v_laurel),
]


def main(out: str):
    os.makedirs(out, exist_ok=True)
    font = ImageFont.truetype("/usr/share/fonts/opentype/inter/Inter-SemiBold.otf", 26)
    small = ImageFont.truetype("/usr/share/fonts/opentype/inter/Inter-Regular.otf", 18)
    cw, ch, cols = 420, 470, 4
    sheet = Image.new("RGB", (cw * cols + 40, ch * 2 + 40), (246, 245, 250))
    dr = ImageDraw.Draw(sheet)
    for i, (key, name, fn) in enumerate(VARIANTS):
        _n[0] = 0
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">\n  <defs>{GRAD}\n  </defs>\n  {fn()}\n</svg>\n'
        base = os.path.join(out, f"{key}-{fn.__name__[2:]}")
        open(base + ".svg", "w").write(svg)
        ims = {}
        for s in (256, 64, 32, 512):
            subprocess.run(["rsvg-convert", "-w", str(s), "-h", str(s), base + ".svg", "-o", f"{base}-{s}.png"], check=True)
            ims[s] = Image.open(f"{base}-{s}.png").convert("RGBA")
        x0, y0 = 20 + (i % cols) * cw, 20 + (i // cols) * ch
        dr.text((x0 + 20, y0 + 6), f"{key}  {name}", fill=(30, 22, 80), font=font)
        sheet.paste(ims[256], (x0 + 20, y0 + 50), ims[256])
        sheet.paste(ims[64], (x0 + 296, y0 + 70), ims[64])
        sheet.paste(ims[32], (x0 + 312, y0 + 160), ims[32])
        dr.text((x0 + 296, y0 + 200), "64 · 32 px", fill=(110, 105, 140), font=small)
    sheet.save(os.path.join(out, "sheet.png"))
    print(f"{out}: {len(VARIANTS)} variants, sheet.png")


if __name__ == "__main__":
    main(os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "branding", "variants")))
