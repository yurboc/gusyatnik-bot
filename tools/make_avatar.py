"""Генератор аватарки бота «Гусятник» (Pillow, без cairo).

Рисуем в 3x и уменьшаем — края остаются гладкими без cairo.
Палитра: хвойный зелёный (лес/поход), кремовый (гусь), оранжевый (подарок).

Запуск из корня репозитория: python tools/make_avatar.py
"""

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

S = 1024
SS = 3
W = S * SS

BG_TOP = (16, 58, 50)
BG_BOTTOM = (7, 33, 28)
CREAM = (246, 239, 224)
CREAM_SHADE = (226, 214, 192)
ORANGE = (240, 133, 58)
ORANGE_DARK = (205, 96, 32)
INK = (24, 34, 31)
SCARF = (214, 78, 54)
SCARF_DARK = (176, 56, 38)

BASE = Path(__file__).resolve().parent.parent
OUT = BASE / "docs" / "assets"


def scale(v: float) -> float:
    return v * W / S


def box(x1, y1, x2, y2):
    return [scale(x1), scale(y1), scale(x2), scale(y2)]


def lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def vertical_gradient(size, top, bottom):
    img = Image.new("RGB", (size, size), top)
    draw = ImageDraw.Draw(img)
    for y in range(size):
        draw.line([(0, y), (size, y)], fill=lerp(top, bottom, y / (size - 1)))
    return img


def capsule(draw, p0, p1, r0, r1, fill, steps=56, bend=-0.18):
    """Толстая «капсула» с переменным радиусом — шея гуся."""
    pts_left, pts_right = [], []
    for i in range(steps + 1):
        t = i / steps
        x = p0[0] + (p1[0] - p0[0]) * t + math.sin(math.pi * t) * (p1[0] - p0[0]) * bend
        y = p0[1] + (p1[1] - p0[1]) * t
        r = r0 + (r1 - r0) * t
        pts_left.append((x - r, y))
        pts_right.append((x + r, y))
    draw.polygon(pts_left + pts_right[::-1], fill=fill)
    for point, radius in ((p0, r0), (p1, r1)):
        draw.ellipse(
            [point[0] - radius, point[1] - radius, point[0] + radius, point[1] + radius],
            fill=fill,
        )


def rot_ellipse(draw, center, rx, ry, angle_deg, fill):
    pts = []
    a = math.radians(angle_deg)
    for i in range(160):
        t = 2 * math.pi * i / 160
        x, y = rx * math.cos(t), ry * math.sin(t)
        pts.append(
            (
                center[0] + x * math.cos(a) - y * math.sin(a),
                center[1] + x * math.sin(a) + y * math.cos(a),
            )
        )
    draw.polygon(pts, fill=fill)


def spt(x, y):
    return (scale(x), scale(y))


def main():
    base = vertical_gradient(W, BG_TOP, BG_BOTTOM).convert("RGB")

    # мягкое свечение за гусем
    glow = Image.new("L", (W, W), 0)
    ImageDraw.Draw(glow).ellipse(box(150, 120, 900, 880), fill=80)
    glow = glow.filter(ImageFilter.GaussianBlur(scale(90)))
    base = Image.composite(Image.new("RGB", (W, W), (56, 120, 102)), base, glow)

    layer = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    # тень под гусём
    d.ellipse(box(170, 800, 900, 950), fill=(4, 20, 17, 150))

    # тело и хвост
    rot_ellipse(d, spt(455, 690), scale(245), scale(190), -10, CREAM)
    d.polygon([spt(240, 640), spt(150, 700), spt(240, 748)], fill=CREAM)

    # крыло
    rot_ellipse(d, spt(430, 705), scale(150), scale(110), -12, CREAM_SHADE)
    for i in range(2):
        d.arc(
            box(320 + i * 34, 642 + i * 34, 596 - i * 12, 828 - i * 14),
            start=208,
            end=316,
            fill=(208, 194, 170),
            width=int(scale(5)),
        )

    # шея и голова
    capsule(d, spt(560, 620), spt(652, 372), scale(62), scale(50), CREAM)
    d.ellipse(box(652 - 84, 330 - 84, 652 + 84, 330 + 84), fill=CREAM)

    # клюв
    d.polygon([spt(718, 296), spt(822, 334), spt(718, 374)], fill=ORANGE)
    d.polygon([spt(718, 336), spt(806, 341), spt(718, 374)], fill=ORANGE_DARK)

    # глаз
    d.ellipse(box(633, 296, 661, 324), fill=INK)
    d.ellipse(box(637, 300, 646, 309), fill=(255, 255, 255))

    # шарф: обхватывает шею, узел слева, два хвоста на груди
    d.line([spt(572, 500), spt(664, 536)], fill=SCARF, width=int(scale(50)))
    d.ellipse(box(572 - 25, 500 - 25, 572 + 25, 500 + 25), fill=SCARF)
    d.ellipse(box(664 - 25, 536 - 25, 664 + 25, 536 + 25), fill=SCARF)
    d.line([spt(574, 518), spt(662, 552)], fill=SCARF_DARK, width=int(scale(11)))
    d.ellipse(box(536, 484, 596, 544), fill=SCARF)
    # дальний хвост
    d.polygon([spt(560, 520), spt(512, 632), spt(556, 640), spt(590, 534)], fill=SCARF_DARK)
    # ближний хвост
    d.polygon([spt(552, 512), spt(482, 604), spt(520, 618), spt(588, 532)], fill=SCARF)
    # светлая кромка ближнего хвоста, чтобы он не сливался с телом
    d.line([spt(492, 598), spt(528, 610)], fill=CREAM_SHADE, width=int(scale(6)))

    # подарок
    bx, by, bw, bh = 700, 716, 186, 146
    d.rounded_rectangle(
        box(bx, by, bx + bw, by + bh), radius=int(scale(16)), fill=ORANGE
    )
    d.rectangle(box(bx, by, bx + bw, by + 26), fill=ORANGE_DARK)
    d.rectangle(
        box(bx + bw / 2 - 13, by, bx + bw / 2 + 13, by + bh), fill=CREAM
    )
    # бант: две петли под углом, узел и хвостики ленты
    cx = bx + bw / 2
    rot_ellipse(d, spt(cx - 52, by - 30), scale(44), scale(23), -28, CREAM)
    rot_ellipse(d, spt(cx + 52, by - 30), scale(44), scale(23), 28, CREAM)
    d.polygon([spt(cx - 16, by - 16), spt(cx - 58, by + 16), spt(cx - 34, by + 26), spt(cx - 6, by - 2)], fill=CREAM_SHADE)
    d.polygon([spt(cx + 16, by - 16), spt(cx + 52, by + 22), spt(cx + 28, by + 28), spt(cx + 4, by - 2)], fill=CREAM_SHADE)
    d.rounded_rectangle(box(cx - 17, by - 44, cx + 17, by - 6), radius=int(scale(12)), fill=CREAM)

    # снежинки
    for x, y, radius, alpha in (
        (176, 300, 9, 90),
        (252, 214, 6, 70),
        (862, 182, 7, 60),
        (826, 622, 5, 50),
        (118, 520, 5, 45),
    ):
        d.ellipse(box(x - radius, y - radius, x + radius, y + radius),
                  fill=(240, 239, 228, alpha))

    # содержимое чуть уменьшаем: аватарка обрезается в круг, подарок не должен
    # упираться в край
    shrink = 0.86
    scaled = layer.resize((int(W * shrink), int(W * shrink)), Image.LANCZOS)
    offset = ((W - scaled.width) // 2, (W - scaled.height) // 2)
    result = base.convert("RGBA")
    result.alpha_composite(scaled, offset)

    # виньетка
    vig = Image.new("L", (W, W), 0)
    ImageDraw.Draw(vig).ellipse(box(-120, -120, 1144, 1144), fill=255)
    vig = vig.filter(ImageFilter.GaussianBlur(scale(110)))
    dark = Image.new("RGB", (W, W), (4, 18, 15))
    result = Image.composite(result.convert("RGB"), dark, vig)

    OUT.mkdir(parents=True, exist_ok=True)
    result.resize((S, S), Image.LANCZOS).save(OUT / "bot-avatar-1024.png")
    result.resize((512, 512), Image.LANCZOS).save(OUT / "bot-avatar-512.png")
    print("saved:", OUT / "bot-avatar-512.png")


if __name__ == "__main__":
    main()