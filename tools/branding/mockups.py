"""Datakrator – the icon where people will see it: a taskbar, a dock, the tab of a browser and the title bar of a
window (generic drawings, no logos of the systems). Drawn at twice the size, with the icon PNGs of the sizes
the systems use (taskbar 24 → 48 px, dock 64 → 128 px, tab 16 → 32 px, title bar 16 → 32 px).

    python tools/branding/mockups.py [branding]        → branding/mockups/in-context.png (+ one PNG per scene)
"""
from __future__ import annotations

import os
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
F = "/usr/share/fonts/opentype/inter/"
S = 2                                                            # (everything at twice the size)


def font(name, size):
    return ImageFont.truetype(F + name, size * S)


def icon(brand, px):
    return Image.open(os.path.join(brand, "png", f"datakrator-{px}.png")).convert("RGBA")


def other(d, box, colour, r=None, shape="sq"):
    """a generic icon of another program: a rounded square with a simple shape"""
    x0, y0, x1, y1 = box
    w = x1 - x0
    d.rounded_rectangle(box, radius=r or w // 4, fill=colour)
    c = (x0 + w // 2, y0 + w // 2)
    k = w // 4
    if shape == "circle":
        d.ellipse((c[0] - k, c[1] - k, c[0] + k, c[1] + k), outline="white", width=max(2, w // 14))
    elif shape == "lines":
        for i in range(3):
            d.line((c[0] - k, c[1] - k + i * k, c[0] + k, c[1] - k + i * k), fill="white", width=max(2, w // 14))
    else:
        d.rectangle((c[0] - k, c[1] - k, c[0] + k, c[1] + k), outline="white", width=max(2, w // 14))


def taskbar(brand):
    W, H = 760, 150
    im = Image.new("RGB", (W * S, H * S))
    g = Image.linear_gradient("L").resize((W * S, H * S))
    im = Image.composite(Image.new("RGB", im.size, "#3B5B8C"), Image.new("RGB", im.size, "#1E2F4F"), g)
    d = ImageDraw.Draw(im, "RGBA")
    bar = (0, (H - 48) * S, W * S, H * S)
    d.rectangle(bar, fill=(24, 26, 32, 235))
    slots = ["circle", "sq", "lines", "dk", "sq", "circle"]
    cols = ["#2D6CDF", "#E8A33D", "#3FA55B", None, "#8A5CC4", "#D2453F"]
    x = (W * S - len(slots) * 44 * S) // 2
    y = (H - 48 + 12) * S
    for i, (sh, c) in enumerate(zip(slots, cols)):
        cx = x + i * 44 * S
        if sh == "dk":
            d.rounded_rectangle((cx - 6 * S, y - 7 * S, cx + 30 * S, y + 31 * S), radius=5 * S, fill=(255, 255, 255, 26))
            ic = icon(brand, 48)                                      # (24 px at 2×)
            im.paste(ic, (cx, y), ic)
            d.rounded_rectangle((cx + 6 * S, y + 32 * S, cx + 18 * S, y + 34 * S), radius=S, fill="#A78BFA")
        else:
            other(d, (cx, y, cx + 24 * S, y + 24 * S), c, shape=sh)
    d.text((W * S - 16 * S, (H - 24) * S), "12:34", fill="white", font=font("Inter-Regular.otf", 12), anchor="rm")
    return im, "Taskbar · 24 px"


def dock(brand):
    W, H = 760, 150
    im = Image.new("RGB", (W * S, H * S), "#C9D6E8")
    g = Image.linear_gradient("L").resize((W * S, H * S))
    im = Image.composite(Image.new("RGB", im.size, "#9DB3D6"), Image.new("RGB", im.size, "#E3D7F0"), g)
    d = ImageDraw.Draw(im, "RGBA")
    n, cell = 6, 72
    w = n * cell + 16
    x0 = (W - w) // 2
    d.rounded_rectangle((x0 * S, 52 * S, (x0 + w) * S, 140 * S), radius=22 * S, fill=(255, 255, 255, 120), outline=(255, 255, 255, 170), width=S)
    cols = ["#2D6CDF", "#3FA55B", None, "#E8A33D", "#D2453F", "#6B7280"]
    shapes = ["circle", "lines", "dk", "sq", "circle", "sq"]
    for i in range(n):
        x = (x0 + 8 + i * cell + 4) * S
        y = 60 * S
        if shapes[i] == "dk":
            ic = icon(brand, 128)                                     # (64 px at 2×)
            im.paste(ic, (x, y), ic)
            d.ellipse((x + 30 * S, y + 68 * S, x + 34 * S, y + 72 * S), fill="#1F2937")
            d.rounded_rectangle((x - 6 * S, y - 40 * S, x + 70 * S, y - 16 * S), radius=6 * S, fill=(30, 30, 36, 220))
            d.text((x + 32 * S, y - 28 * S), "Datakrator", fill="white", font=font("Inter-Medium.otf", 12), anchor="mm")
        else:
            other(d, (x, y, x + 64 * S, y + 64 * S), cols[i], r=15 * S, shape=shapes[i])
    return im, "Dock · 64 px"


def browser(brand):
    W, H = 760, 150
    im = Image.new("RGB", (W * S, H * S), "#DEE1E6")
    d = ImageDraw.Draw(im, "RGBA")
    f = font("Inter-Regular.otf", 12)
    tabs = [("Datakrator", True), ("Releases · GitHub", False), ("Documentation", False)]
    x = 14
    for title, active in tabs:
        w = 210
        if active:
            d.rounded_rectangle((x * S, 16 * S, (x + w) * S, 60 * S), radius=10 * S, fill="white")
            ic = icon(brand, 32)                                      # (16 px at 2×)
            im.paste(ic, ((x + 12) * S, 26 * S), ic)
        else:
            d.ellipse(((x + 12) * S, 26 * S, (x + 28) * S, 42 * S), fill="#9AA0A6")
        d.text(((x + 36) * S, 34 * S), title, fill="#202124", font=f, anchor="lm")
        d.text(((x + w - 18) * S, 34 * S), "×", fill="#5F6368", font=f, anchor="mm")
        x += w + 6
    d.rectangle((0, 52 * S, W * S, H * S), fill="white")
    d.rounded_rectangle((90 * S, 62 * S, (W - 20) * S, 92 * S), radius=15 * S, fill="#F1F3F4")
    d.text((110 * S, 77 * S), "localhost:8765", fill="#202124", font=f, anchor="lm")
    for i, ch in enumerate("←→↻"):
        d.text(((20 + i * 24) * S, 77 * S), ch, fill="#5F6368", font=font("Inter-Regular.otf", 14), anchor="mm")
    d.rectangle((0, 102 * S, W * S, H * S), fill="#0F172A")
    lg = icon(brand, 48)
    im.paste(lg, (14 * S, 112 * S), lg)
    d.text((46 * S, 124 * S), "Datakrator", fill="white", font=font("Inter-SemiBold.otf", 13), anchor="lm")
    return im, "Browser tab · 16 px"


def titlebar(brand):
    W, H = 760, 150
    im = Image.new("RGB", (W * S, H * S), "#1B2333")
    d = ImageDraw.Draw(im, "RGBA")
    d.rounded_rectangle((40 * S, 26 * S, (W - 40) * S, (H + 30) * S), radius=10 * S, fill="#0F172A", outline="#334155", width=S)
    d.rectangle((41 * S, 27 * S, (W - 41) * S, 62 * S), fill="#111827")
    ic = icon(brand, 32)
    im.paste(ic, (56 * S, 36 * S), ic)
    d.text((82 * S, 44 * S), "Prodaja (Firebird) – Datakrator", fill="#E5E7EB", font=font("Inter-Regular.otf", 12), anchor="lm")
    cx, cy, k = (W - 140) * S, 44 * S, 5 * S                           # (minimize, maximize, close – drawn)
    d.line((cx - k, cy, cx + k, cy), fill="#9CA3AF", width=S)
    d.rectangle((cx + 40 * S - k, cy - k, cx + 40 * S + k, cy + k), outline="#9CA3AF", width=S)
    d.line((cx + 80 * S - k, cy - k, cx + 80 * S + k, cy + k), fill="#9CA3AF", width=S)
    d.line((cx + 80 * S - k, cy + k, cx + 80 * S + k, cy - k), fill="#9CA3AF", width=S)
    sw = Image.new("RGBA", (300 * S, 52 * S), (0, 0, 0, 0))                   # the Alt+Tab-like switcher
    sd = ImageDraw.Draw(sw)
    sd.rounded_rectangle((0, 0, 300 * S - 1, 52 * S - 1), radius=12 * S, fill=(30, 41, 59, 240), outline=(124, 58, 237, 200), width=S)
    big = icon(brand, 64)
    sw.paste(big, (10 * S, 10 * S), big)
    sd.text((54 * S, 26 * S), "Datakrator", fill="white", font=font("Inter-SemiBold.otf", 14), anchor="lm")
    im.paste(sw, ((W - 330) * S, 82 * S), sw)
    return im, "Title bar · 16 px, switcher · 32 px"


def main(brand):
    out = os.path.join(brand, "mockups")
    os.makedirs(out, exist_ok=True)
    scenes = [taskbar(brand), dock(brand), browser(brand), titlebar(brand)]
    pad, lab = 24 * S, 34 * S
    w, h = scenes[0][0].size
    sheet = Image.new("RGB", (pad + 2 * (w + pad), pad + 2 * (h + lab + pad)), "#0F172A")
    d = ImageDraw.Draw(sheet)
    names = ["taskbar", "dock", "browser-tab", "title-bar"]
    for i, ((im, label), name) in enumerate(zip(scenes, names)):
        im.save(os.path.join(out, f"{name}.png"))
        x = pad + (i % 2) * (w + pad)
        y = pad + (i // 2) * (h + lab + pad)
        m = Image.new("L", im.size, 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), radius=12 * S, fill=255)
        sheet.paste(im, (x, y + lab), m)
        d.text((x, y + 4 * S), label, fill="#94A3B8", font=font("Inter-Medium.otf", 14))
    sheet.save(os.path.join(out, "in-context.png"))
    print(os.path.join(out, "in-context.png"))


if __name__ == "__main__":
    main(os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "branding")))
