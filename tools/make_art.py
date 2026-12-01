"""Draw the add-on icon (512x512) and fanart (1920x1080): a granary barn and
silo on a dusk gradient. Run: python3 tools/make_art.py"""

import os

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


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    icon()
    fanart()
    print("wrote", OUT)
