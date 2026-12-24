"""Draw web/icon.svg's shape as packaging/app.ico and app.icns. Needs Pillow: python packaging/make_icon.py"""
from pathlib import Path
from PIL import Image, ImageDraw

S = 32  # pixels per SVG unit
im = Image.new("RGBA", (32 * S, 32 * S))
d = ImageDraw.Draw(im)
d.rounded_rectangle((0, 0, 32 * S - 1, 32 * S - 1), 7 * S, "#0d5c75")
def dot(x, y, c): d.ellipse(((x - 1.5) * S, (y - 1.5) * S, (x + 1.5) * S, (y + 1.5) * S), c)
def line(x1, y1, x2, y2, c):
    d.rectangle((min(x1, x2) * S - (1.5 * S if x1 == x2 else 0), min(y1, y2) * S - (1.5 * S if y1 == y2 else 0),
                 max(x1, x2) * S + (1.5 * S if x1 == x2 else 0), max(y1, y2) * S + (1.5 * S if y1 == y2 else 0)), c)
    dot(x1, y1, c); dot(x2, y2, c)
d.arc((3.5 * S, 3.5 * S, 28.5 * S, 28.5 * S), 180, 360, "white", 3 * S)
line(5, 16, 5, 26, "white"); line(27, 16, 27, 26, "white")
line(11, 17, 21, 17, "#f0b429"); line(11, 22, 17, 22, "#f0b429"); dot(21, 22, "white")
im.save(Path(__file__).with_name("app.ico"), sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
im.save(Path(__file__).with_name("app.icns"))
