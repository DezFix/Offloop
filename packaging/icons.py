"""Делает все иконки из packaging/logo.png. Нужен Pillow: python packaging/icons.py"""

import math
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).parent.parent
NIGHT = (13, 16, 26)
CENTER, HALF = (545, 505), 400  # знак на картинке вместе с полями
STOPS = ((0.0, (30, 230, 216)), (0.45, (161, 59, 214)), (0.72, (242, 85, 126)), (1.0, (255, 160, 74)))


def cut() -> Image.Image:
    """Знак без фона: прозрачность из яркости, цвет очищен от примеси фона."""
    x, y = CENTER
    im = Image.open(ROOT / "packaging/logo.png").convert("RGB").crop((x - HALF, y - HALF, x + HALF, y + HALF))
    out = []
    for p in im.getdata():
        a = min(1.0, max(0.0, (max(p) - 45) / 140))
        out.append((*(min(255, max(0, round((c - n * (1 - a)) / a))) for c, n in zip(p, NIGHT)), round(a * 255)) if a else (0, 0, 0, 0))
    mark = Image.new("RGBA", im.size)
    mark.putdata(out)
    return mark


def plate(size: int, radius: float = 0.22) -> Image.Image:
    big = Image.new("RGBA", (size * 4, size * 4), (0, 0, 0, 0))
    ImageDraw.Draw(big).rounded_rectangle((0, 0, size * 4 - 1, size * 4 - 1), size * 4 * radius, fill=(*NIGHT, 255))
    return big.resize((size, size), Image.LANCZOS)


def icon(mark: Image.Image, size: int) -> Image.Image:
    base, side = plate(size), round(size * 0.94)
    at = (size - side) // 2
    base.alpha_composite(mark.resize((side, side), Image.LANCZOS), (at, at))
    return base


def small(size: int) -> Image.Image:
    """Для 16-32 точек: четыре тонких кольца слились бы в пятно, поэтому одно толстое и три луча."""
    n = size * 8
    mask = Image.new("L", (n, n), 0)
    d = ImageDraw.Draw(mask)
    k = n / 24
    cx, cy, r, w = 10.6 * k, 13.4 * k, 6.6 * k, 3.1 * k

    def dot(x, y):
        d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=255)

    d.arc((cx - r - w / 2, cy - r - w / 2, cx + r + w / 2, cy + r + w / 2), 0, 280, fill=255, width=round(w))
    for angle in (0, 280):
        dot(cx + r * math.cos(math.radians(angle)), cy + r * math.sin(math.radians(angle)))
    for x1, y1, x2, y2 in ((14.6, 6.4, 15.6, 3.4), (15.6, 8.8, 20.0, 4.4), (18.0, 9.6, 21.0, 8.6)):
        d.line((x1 * k, y1 * k, x2 * k, y2 * k), fill=255, width=round(w * 0.6))
    colors = Image.new("RGBA", (n, n))
    px = colors.load()
    for y in range(n):
        for x in range(n):
            t = min(1.0, max(0.0, (x + y * 0.5 - n * 0.36) / (n * 0.86)))
            (a, c1), (b, c2) = next((p, q) for p, q in zip(STOPS, STOPS[1:]) if t <= q[0])
            f = (t - a) / (b - a)
            px[x, y] = (*(round(u + (v - u) * f) for u, v in zip(c1, c2)), 255)
    colors.putalpha(mask)
    base = plate(size)
    base.alpha_composite(colors.resize((size, size), Image.LANCZOS))
    return base


def main() -> None:
    mark = cut()
    mark.resize((512, 512), Image.LANCZOS).save(ROOT / "offloop/web/logo.png", optimize=True)
    small(32).save(ROOT / "offloop/web/icon.png")
    pictures = [small(s) for s in (16, 24, 32)] + [icon(mark, s) for s in (48, 64, 128, 256)]
    pictures[-1].save(ROOT / "packaging/offloop.ico", sizes=[p.size for p in pictures], append_images=pictures[:-1])
    # Android обрезает иконку по-своему, знак должен уместиться в средние 66 из 108
    front = Image.new("RGBA", (432, 432), (0, 0, 0, 0))
    front.alpha_composite(mark.resize((256, 256), Image.LANCZOS), (85, 91))
    folder = ROOT / "android/app/src/main/res/drawable-xxxhdpi"
    folder.mkdir(exist_ok=True)
    front.save(folder / "mark.png", optimize=True)


if __name__ == "__main__":
    main()
