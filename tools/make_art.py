"""Draw the add-on icon (512x512), fanart (1920x1080) and the menu icons
(256x256, resources/media/menu/): a granary barn and silo on a dusk gradient,
and white symbols on the same gradient. Run: python3 tools/make_art.py"""

import math
import os
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "plugin.video.granary", "resources", "media")
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

TOP, BOTTOM = (28, 36, 64), (196, 112, 60)      # dusk sky
BARN, ROOF, SILO, DOME = (122, 40, 34), (70, 24, 22), (214, 206, 190), (150, 146, 140)
TRIM = (240, 232, 214)


def gradient(w, h):
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / float(h - 1)
        d.line([(0, y), (w, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(TOP, BOTTOM)))
    return img


def buildings(d, x, ground, s):
    """Barn + silo, scaled by s, standing on y=ground, left edge x."""
    # silo
    sx, sw, sh = x + 250 * s, 110 * s, 300 * s
    d.rectangle([sx, ground - sh, sx + sw, ground], fill=SILO)
    for i in range(1, 6):
        yy = ground - sh + i * sh / 6.0
        d.line([(sx, yy), (sx + sw, yy)], fill=DOME, width=max(1, int(4 * s)))
    d.pieslice([sx, ground - sh - sw / 2.0, sx + sw, ground - sh + sw / 2.0], 180, 360, fill=DOME)
    # barn
    bx, bw, bh = x, 260 * s, 170 * s
    d.rectangle([bx, ground - bh, bx + bw, ground], fill=BARN)
    d.polygon([(bx - 15 * s, ground - bh), (bx + bw / 2.0, ground - bh - 110 * s), (bx + bw + 15 * s, ground - bh)], fill=ROOF)
    dx, dw, dh = bx + bw / 2.0 - 50 * s, 100 * s, 120 * s
    d.rectangle([dx, ground - dh, dx + dw, ground], outline=TRIM, width=max(2, int(7 * s)))
    d.line([(dx, ground - dh), (dx + dw, ground)], fill=TRIM, width=max(2, int(6 * s)))
    d.line([(dx + dw, ground - dh), (dx, ground)], fill=TRIM, width=max(2, int(6 * s)))
    d.rectangle([bx + bw / 2.0 - 22 * s, ground - bh - 60 * s, bx + bw / 2.0 + 22 * s, ground - bh - 20 * s], fill=TRIM)


def icon():
    w = h = 512
    img = gradient(w, h)
    d = ImageDraw.Draw(img)
    d.ellipse([330, 60, 410, 140], fill=(250, 214, 140))       # low sun
    d.rectangle([0, 430, w, h], fill=(46, 54, 40))              # field
    buildings(d, 70, 432, 1.0)
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, w - 1, h - 1], radius=72, fill=255)
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    out.save(os.path.join(OUT, "icon.png"))


def fanart():
    w, h = 1920, 1080
    img = gradient(w, h)
    d = ImageDraw.Draw(img)
    d.ellipse([1380, 260, 1600, 480], fill=(250, 214, 140))
    d.rectangle([0, 900, w, h], fill=(40, 46, 34))
    buildings(d, 1180, 902, 1.6)
    img = img.filter(ImageFilter.GaussianBlur(1.2))
    d = ImageDraw.Draw(img)
    d.text((140, 380), "Granary", font=ImageFont.truetype(FONT, 150), fill=TRIM)
    d.text((148, 560), "for your Silo media server", font=ImageFont.truetype(FONT, 54), fill=(230, 220, 200))
    img.save(os.path.join(OUT, "fanart.jpg"), quality=88)


# ---------------------------------------------------------------- menu icons
# Drawn on a 1024 canvas and scaled down to 256 for smooth edges.
W = (250, 244, 232)          # symbol colour
SUN = (250, 214, 140)        # accent


def _heart(d):
    d.ellipse([232, 300, 532, 600], fill=W)
    d.ellipse([492, 300, 792, 600], fill=W)
    d.polygon([(250, 520), (774, 520), (512, 820)], fill=W)


def _bookmark(d):
    d.polygon([(330, 210), (694, 210), (694, 830), (512, 680), (330, 830)], fill=W)
    d.ellipse([462, 330, 562, 430], fill=SUN)


def _house(d):
    d.polygon([(512, 200), (840, 480), (184, 480)], fill=W)
    d.rectangle([270, 470, 754, 820], fill=W)
    d.rectangle([450, 600, 574, 820], fill=TOP)


def _play(d, x=0):
    d.polygon([(380 + x, 250), (380 + x, 640), (700 + x, 445)], fill=W)


def _resume(d):
    _play(d)
    d.rounded_rectangle([212, 730, 812, 790], radius=30, fill=(255, 255, 255, 90))
    d.rounded_rectangle([212, 730, 560, 790], radius=30, fill=SUN)


def _film(d):
    d.rounded_rectangle([200, 260, 824, 764], radius=40, fill=W)
    for i in range(6):
        x = 240 + i * 100
        d.rectangle([x, 290, x + 50, 340], fill=TOP)
        d.rectangle([x, 684, x + 50, 734], fill=TOP)
    d.polygon([(450, 410), (450, 614), (610, 512)], fill=BOTTOM)


def _tv(d):
    d.rounded_rectangle([170, 250, 854, 690], radius=50, fill=W)
    d.rounded_rectangle([220, 300, 804, 640], radius=24, fill=TOP)
    d.rectangle([462, 690, 562, 770], fill=W)
    d.rounded_rectangle([340, 760, 684, 810], radius=24, fill=W)


def _shelves(d):
    for x, h, c in ((220, 520, W), (350, 600, SUN), (480, 560, W)):
        d.rounded_rectangle([x, 820 - h, x + 110, 820], radius=18, fill=c)
    d.polygon([(640, 330), (740, 300), (830, 790), (730, 820)], fill=W)


def _search(d):
    d.ellipse([200, 200, 640, 640], outline=W, width=80)
    d.line([(580, 580), (820, 820)], fill=W, width=110)


def _person(d):
    d.ellipse([382, 190, 642, 450], fill=W)
    d.pieslice([232, 500, 792, 1060], 180, 360, fill=W)


def _gear(d):
    cx = cy = 512
    for i in range(8):
        a = math.radians(i * 45)
        x, y = cx + 300 * math.cos(a), cy + 300 * math.sin(a)
        d.regular_polygon((x, y, 90), 4, rotation=i * 45, fill=W)
    d.ellipse([cx - 280, cy - 280, cx + 280, cy + 280], fill=W)
    d.ellipse([cx - 120, cy - 120, cx + 120, cy + 120], fill=TOP)


def _warning(d):
    d.polygon([(512, 180), (860, 800), (164, 800)], fill=W)
    d.rounded_rectangle([477, 380, 547, 640], radius=30, fill=TOP)
    d.ellipse([475, 680, 549, 754], fill=TOP)


def _star(d):
    pts = []
    for i in range(10):
        r = 340 if i % 2 == 0 else 145
        a = math.radians(-90 + i * 36)
        pts.append((512 + r * math.cos(a), 540 + r * math.sin(a)))
    d.polygon(pts, fill=W)


def _new(d):
    _star(d)
    d.ellipse([440, 470, 584, 614], fill=SUN)


def _unwatched(d):
    d.ellipse([170, 330, 854, 700], fill=W)
    d.ellipse([382, 385, 642, 645], fill=TOP)
    d.ellipse([462, 465, 562, 565], fill=SUN)


def _tags(d):
    d.polygon([(220, 300), (560, 300), (820, 560), (560, 820), (220, 480)], fill=W)
    d.ellipse([300, 360, 380, 440], fill=TOP)


def _next(d):
    _play(d, -90)
    d.rectangle([660, 250, 740, 640], fill=W)
    d.rounded_rectangle([212, 730, 812, 790], radius=30, fill=SUN)


def _sort(d):
    for i, w in enumerate((440, 340, 240)):
        y = 280 + i * 170
        d.rounded_rectangle([212, y, 212 + w, y + 90], radius=40, fill=W)
    d.polygon([(700, 560), (860, 560), (780, 720)], fill=SUN)
    d.rectangle([755, 290, 805, 580], fill=SUN)


def _key(d):
    d.ellipse([170, 330, 470, 630], outline=W, width=80)
    d.rectangle([440, 445, 860, 515], fill=W)
    d.rectangle([720, 500, 790, 640], fill=W)
    d.rectangle([620, 500, 680, 600], fill=W)


def _calendar(d):
    d.rounded_rectangle([200, 250, 824, 820], radius=50, fill=W)
    d.rounded_rectangle([200, 250, 824, 400], radius=50, fill=SUN)
    d.rectangle([200, 350, 824, 400], fill=SUN)
    for x in (330, 694):
        d.rounded_rectangle([x - 28, 190, x + 28, 320], radius=28, fill=W)
    for row in range(3):
        for col in range(4):
            x, y = 270 + col * 130, 460 + row * 110
            d.rounded_rectangle([x, y, x + 84, y + 70], radius=12, fill=TOP if (row, col) != (1, 2) else BOTTOM)


def _download(d):
    d.rectangle([462, 190, 562, 520], fill=W)
    d.polygon([(320, 480), (704, 480), (512, 690)], fill=W)
    d.rounded_rectangle([212, 740, 812, 810], radius=35, fill=SUN)


def _checklist(d):
    for i, y in enumerate((260, 470, 680)):
        d.ellipse([200, y, 320, y + 120], fill=SUN if i < 2 else W)
        if i < 2:
            d.line([(228, y + 62), (256, y + 90), (296, y + 36)], fill=TOP, width=22)
        d.rounded_rectangle([380, y + 30, 830, y + 90], radius=30, fill=W)


def _stack(d):
    """Posters behind one another: a set of titles."""
    d.rounded_rectangle([390, 190, 830, 700], radius=44, fill=(250, 244, 232, 110))
    d.rounded_rectangle([290, 260, 730, 770], radius=44, fill=TOP)
    d.rounded_rectangle([306, 276, 714, 754], radius=34, fill=(250, 244, 232, 190))
    d.rounded_rectangle([190, 330, 630, 840], radius=44, fill=TOP)
    d.rounded_rectangle([206, 346, 614, 824], radius=34, fill=W)
    d.polygon([(345, 480), (345, 690), (510, 585)], fill=BOTTOM)


def _rows(d):
    """A row of posters under its heading: a row of the viewer's own."""
    d.rounded_rectangle([190, 270, 560, 340], radius=35, fill=SUN)
    for x in (190, 412, 634):
        d.rounded_rectangle([x, 420, x + 200, 760], radius=30, fill=W)


MENU = {"home": _house, "continue": _resume, "movies": _film, "tv": _tv, "favorites": _heart,
        "watchlist": _bookmark, "libraries": _shelves, "search": _search, "profile": _person,
        "settings": _gear, "report": _warning, "recent": _new, "unwatched": _unwatched,
        "genres": _tags, "nextup": _next, "sort": _sort, "signin": _key,
        "calendar": _calendar, "downloads": _download, "trakt": _checklist,
        "collections": _stack, "row": _rows}


def menu_icons():
    out_dir = os.path.join(OUT, "menu")
    os.makedirs(out_dir, exist_ok=True)
    n = 1024
    mask = Image.new("L", (n, n), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, n - 1, n - 1], radius=150, fill=255)
    for name, draw in MENU.items():
        if ONLY and name not in ONLY:
            continue
        img = gradient(n, n).convert("RGBA")
        layer = Image.new("RGBA", (n, n), (0, 0, 0, 0))
        draw(ImageDraw.Draw(layer))
        img.alpha_composite(layer)
        out = Image.new("RGBA", (n, n), (0, 0, 0, 0))
        out.paste(img, (0, 0), mask)
        out.resize((256, 256), Image.LANCZOS).save(os.path.join(out_dir, name + ".png"), optimize=True)


ONLY = sys.argv[1:]      # e.g. make_art.py trakt: just that menu icon


if __name__ == "__main__":
    if ONLY:
        menu_icons()
        sys.exit(0)
    os.makedirs(OUT, exist_ok=True)
    icon()
    fanart()
    menu_icons()
    print("wrote", OUT)
