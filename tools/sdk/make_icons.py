"""Generate the 16x16 PNG icons used by launcher rows.

Pillow is only needed here (never at runtime). Draw at 64px, then downsample
with LANCZOS so the glyphs stay clean on high-DPI displays.
"""

import os

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "icons")
SIZE = 64

# Matches sdk/theme.py's dark palette (#00b3a4 / #00877d / #182725).
TEAL = (0, 179, 164, 255)
DARK = (0, 135, 125, 255)
LIGHT = (24, 39, 37, 255)
WHITE = (255, 255, 255, 255)


def canvas():
    image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    return image, ImageDraw.Draw(image)


def bank():
    im, d = canvas()
    d.rounded_rectangle((6, 14, 58, 50), radius=9, fill=TEAL)
    d.rounded_rectangle((14, 30, 50, 41), radius=4, fill=WHITE)
    d.polygon([(20, 31), (26, 22), (38, 22), (44, 31)], fill=WHITE)
    d.ellipse((18, 38, 28, 48), fill=DARK)
    d.ellipse((36, 38, 46, 48), fill=DARK)
    return im


def export():
    im, d = canvas()
    d.rounded_rectangle((8, 26, 38, 54), radius=5, outline=TEAL, width=6)
    d.line((28, 34, 54, 10), fill=TEAL, width=7)
    d.line((54, 10, 38, 12), fill=TEAL, width=7)
    d.line((54, 10, 52, 26), fill=TEAL, width=7)
    return im


def bake():
    im, d = canvas()
    d.polygon([(32, 5), (18, 28), (25, 28), (20, 50), (44, 28),
               (36, 28), (46, 10)], fill=TEAL)
    d.polygon([(33, 24), (27, 35), (34, 34), (31, 46), (40, 33),
               (35, 33)], fill=LIGHT)
    return im


def preview():
    im, d = canvas()
    d.ellipse((6, 6, 58, 58), fill=TEAL)
    d.polygon([(26, 20), (26, 44), (46, 32)], fill=WHITE)
    return im


def app():
    im, d = canvas()
    d.rounded_rectangle((7, 10, 57, 54), radius=6, outline=TEAL, width=6)
    d.line((7, 23, 57, 23), fill=TEAL, width=5)
    for x in (16, 26, 36):
        d.ellipse((x - 2, 14, x + 2, 18), fill=TEAL)
    return im


def console():
    im, d = canvas()
    d.line((12, 18, 28, 32, 12, 46), fill=TEAL, width=7, joint="curve")
    d.line((32, 46, 54, 46), fill=TEAL, width=7)
    return im


def doc():
    im, d = canvas()
    d.polygon([(13, 7), (40, 7), (52, 19), (52, 57), (13, 57)], fill=LIGHT)
    d.line((13, 7, 40, 7, 52, 19, 52, 57, 13, 57, 13, 7), fill=TEAL, width=5,
           joint="curve")
    d.line((40, 7, 40, 19, 52, 19), fill=TEAL, width=4, joint="curve")
    for y in (29, 38, 47):
        d.line((21, y, 44, y), fill=DARK, width=4)
    return im


def web():
    im, d = canvas()
    d.ellipse((7, 7, 57, 57), outline=TEAL, width=6)
    d.ellipse((21, 7, 43, 57), outline=TEAL, width=4)
    d.ellipse((7, 22, 57, 42), outline=TEAL, width=4)
    d.line((7, 32, 57, 32), fill=TEAL, width=4)
    return im


def tool():
    im, d = canvas()
    d.line((15, 50, 40, 25), fill=TEAL, width=10)
    d.arc((36, 8, 58, 30), start=40, end=320, fill=TEAL, width=9)
    d.ellipse((9, 46, 21, 58), fill=DARK)
    return im


def folder():
    im, d = canvas()
    d.polygon([(7, 16), (26, 16), (33, 24), (57, 24), (57, 53), (7, 53)],
              fill=TEAL)
    d.polygon([(7, 27), (57, 27), (57, 53), (7, 53)], fill=LIGHT)
    d.line((7, 27, 57, 27, 57, 53, 7, 53, 7, 27), fill=TEAL, width=4)
    return im


GLYPHS = {
    "bank": bank, "export": export, "bake": bake, "preview": preview,
    "app": app, "console": console, "doc": doc, "web": web,
    "tool": tool, "folder": folder,
}


def main():
    os.makedirs(OUT, exist_ok=True)
    for name, draw in GLYPHS.items():
        image = draw().resize((16, 16), Image.Resampling.LANCZOS)
        image.save(os.path.join(OUT, name + ".png"))
    print(f"wrote {len(GLYPHS)} icons to {OUT}")


if __name__ == "__main__":
    main()
