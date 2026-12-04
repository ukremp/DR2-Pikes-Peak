"""Draws installer/app.ico: the orange double peak of the window's title bar (MainWindow.xaml, Path
"M0,12 L6,3 L9,7 L12,1 L18,12 Z") in the accent colour #F28C28 on a transparent background.

    python installer/make_icon.py

Each size is drawn on its own at 8x and scaled down, so the small sizes stay crisp. Our own drawing; no game art.
"""
import pathlib
from PIL import Image, ImageDraw

HERE = pathlib.Path(__file__).parent
ACCENT = (0xF2, 0x8C, 0x28, 255)
PEAKS = [(0, 12), (6, 3), (9, 7), (12, 1), (18, 12)]   # the title bar glyph, 18 x 12 units
SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]
SS = 8                                                  # supersampling factor


def draw(size):
    big = size * SS
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    margin = big * 0.06
    scale = (big - 2 * margin) / 18.0                   # fit the width
    top = (big - 12 * scale) / 2.0 + big * 0.04         # centre the height, a touch low like a mountain on a base
    pts = [(margin + x * scale, top + y * scale) for x, y in PEAKS]
    ImageDraw.Draw(img).polygon(pts, fill=ACCENT)
    return img.resize((size, size), Image.LANCZOS)


def main():
    frames = [draw(s) for s in SIZES]
    out = HERE / "app.ico"
    frames[-1].save(out, format="ICO", sizes=[(s, s) for s in SIZES], append_images=frames[:-1])
    print("wrote", out, out.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
