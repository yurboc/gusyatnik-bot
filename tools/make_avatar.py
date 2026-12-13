"""Аватарка «Гусятник»: закат, горы, река, костёр и гусь на берегу.

Pillow рисует в 3x и уменьшает — края гладкие без cairo.
Запуск из корня репозитория: python tools/make_avatar.py
Требуется только Pillow, в рантайме бота не используется.
"""

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

S = 1024
SS = 3
W = S * SS
BASE = Path(__file__).resolve().parent.parent
OUT = BASE / "docs" / "assets"

SKY_TOP = (18, 56, 60)
SKY_MID = (86, 122, 116)
SKY_LOW = (240, 168, 104)
SUN = (255, 214, 160)
MTN_FAR = (38, 86, 82)
MTN_NEAR = (20, 58, 55)
SNOW = (246, 240, 226)
RIVER = (44, 105, 100)
RIVER_LIGHT = (86, 152, 142)
RIVER_DARK = (26, 72, 69)
BANK = (12, 42, 38)
BANK_LIGHT = (28, 66, 56)
CREAM = (247, 241, 227)
CREAM_SHADE = (219, 205, 180)
BEAK = (240, 140, 58)
BEAK_DARK = (198, 100, 36)
SCARF = (211, 74, 52)
SCARF_DARK = (168, 52, 36)
STRAP = (240, 226, 196)
INK = (22, 32, 30)
WOOD = (92, 62, 40)
FLAME_OUT = (226, 92, 44)
FLAME_MID = (242, 140, 52)
FLAME_IN = (255, 206, 110)


def sc(v):
    return v * W / S


def box(x1, y1, x2, y2):
    return [sc(x1), sc(y1), sc(x2), sc(y2)]


def pt(x, y):
    return (sc(x), sc(y))


def lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def gradient(size, stops):
    """stops: [(position 0..1, color), ...]"""
    img = Image.new("RGB", (size, size), stops[0][1])
    draw = ImageDraw.Draw(img)
    for y in range(size):
        t = y / (size - 1)
        for i in range(len(stops) - 1):
            p0, c0 = stops[i]
            p1, c1 = stops[i + 1]
            if p0 <= t <= p1:
                k = (t - p0) / max(p1 - p0, 1e-6)
                draw.line([(0, y), (size, y)], fill=lerp(c0, c1, k))
                break
    return img


def poly(draw, points, fill):
    draw.polygon([pt(x, y) for x, y in points], fill=fill)


def ellipse(draw, cx, cy, rx, ry, fill):
    draw.ellipse(box(cx - rx, cy - ry, cx + rx, cy + ry), fill=fill)


def capsule(draw, p0, p1, r0, r1, fill, steps=60, bend=0.0):
    left, right = [], []
    for i in range(steps + 1):
        t = i / steps
        x = p0[0] + (p1[0] - p0[0]) * t + math.sin(math.pi * t) * bend
        y = p0[1] + (p1[1] - p0[1]) * t
        r = r0 + (r1 - r0) * t
        left.append((x - r, y))
        right.append((x + r, y))
    draw.polygon([pt(x, y) for x, y in left + right[::-1]], fill=fill)
    for (x, y), r in ((p0, r0), (p1, r1)):
        ellipse(draw, x, y, r, r, fill)


def rot_ellipse(draw, center, rx, ry, angle_deg, fill):
    pts = []
    a = math.radians(angle_deg)
    for i in range(180):
        t = 2 * math.pi * i / 180
        x, y = rx * math.cos(t), ry * math.sin(t)
        pts.append(
            (
                center[0] + x * math.cos(a) - y * math.sin(a),
                center[1] + x * math.sin(a) + y * math.cos(a),
            )
        )
    draw.polygon([pt(x, y) for x, y in pts], fill=fill)


def mountain_range(width, base_y, peaks, color):
    points = [(0, base_y)]
    for x, y in peaks:
        points.append((x, y))
    points.append((width, base_y))
    points.append((width, S + 40))
    points.append((0, S + 40))
    return points


def draw_goose(layer):
    d = ImageDraw.Draw(layer)

    # тень
    d.ellipse(box(420, 890, 780, 966), fill=(6, 26, 22, 120))

    # лапы
    for hip_x, hip_y, foot_x, foot_y in ((566, 862, 548, 944), (636, 868, 658, 950)):
        d.line(
            [pt(hip_x, hip_y), pt(foot_x, foot_y)],
            fill=BEAK_DARK,
            width=int(sc(17)),
        )
        d.polygon(
            [
                pt(foot_x - 38, foot_y + 8),
                pt(foot_x, foot_y - 10),
                pt(foot_x + 42, foot_y + 6),
                pt(foot_x + 26, foot_y + 24),
                pt(foot_x - 26, foot_y + 24),
            ],
            fill=BEAK,
        )
        for dx in (-15, 4, 23):
            d.line(
                [pt(foot_x + dx * 0.35, foot_y + 2), pt(foot_x + dx, foot_y + 22)],
                fill=BEAK_DARK,
                width=int(sc(4)),
            )

    # тело: длинное и низкое, как у гуся
    rot_ellipse(d, (602, 786), 178, 116, -6, CREAM)
    rot_ellipse(d, (602, 790), 168, 102, -6, CREAM)

    # хвост
    poly(d, [(452, 754), (382, 726), (394, 776), (458, 800)], CREAM)

    # крыло
    rot_ellipse(d, (604, 800), 104, 72, -8, CREAM_SHADE)
    for i in range(2):
        d.arc(
            box(542 + i * 22, 764 + i * 18, 680 - i * 10, 842 - i * 10),
            start=206,
            end=318,
            fill=(200, 184, 158),
            width=int(sc(5)),
        )

    # шея: длинная, тонкая, с изгибом
    capsule(d, (640, 716), (702, 424), sc(30), sc(20), CREAM, bend=-7)
    # голова
    ellipse(d, 710, 392, 35, 33, CREAM)
    ellipse(d, 727, 402, 19, 15, CREAM_SHADE)
    ellipse(d, 710, 392, 31, 29, CREAM)

    # клюв
    poly(d, [(742, 378), (818, 393), (742, 409)], BEAK)
    poly(d, [(742, 393), (800, 396), (742, 409)], BEAK_DARK)
    ellipse(d, 770, 388, 3, 2.6, BEAK_DARK)

    # глаз
    ellipse(d, 726, 381, 6.5, 6.5, INK)
    ellipse(d, 728, 378, 2.2, 2.2, (255, 255, 255))


def build():
    img = gradient(
        W,
        [
            (0.0, SKY_TOP),
            (0.34, SKY_TOP),
            (0.58, SKY_MID),
            (0.63, SKY_LOW),
            (0.70, (150, 118, 92)),
            (1.0, RIVER_DARK),
        ],
    )
    layer = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    # солнце и свечение
    glow = Image.new("L", (W, W), 0)
    ImageDraw.Draw(glow).ellipse(box(560, 470, 960, 700), fill=140)
    glow = glow.filter(ImageFilter.GaussianBlur(sc(60)))
    img = Image.composite(
        Image.new("RGB", (W, W), SUN), img, glow.point(lambda v: v // 2)
    )
    d.ellipse(box(716, 560, 796, 640), fill=SUN)

    # дальние горы
    far = mountain_range(
        S,
        632,
        [(0, 560), (96, 486), (168, 540), (258, 438), (352, 528),
         (452, 470), (560, 552), (648, 500), (748, 566), (860, 508), (952, 576), (1024, 540)],
        MTN_FAR,
    )
    d.polygon([pt(x, y) for x, y in far], fill=MTN_FAR)
    for peak_x, peak_y, half in ((258, 438, 54), (452, 470, 42), (860, 508, 40)):
        poly(
            d,
            [
                (peak_x - half, peak_y + half * 1.1),
                (peak_x - half * 0.45, peak_y + half * 0.2),
                (peak_x, peak_y),
                (peak_x + half * 0.4, peak_y + half * 0.25),
                (peak_x + half, peak_y + half * 1.15),
            ],
            SNOW,
        )

    # ближние горы
    near = mountain_range(
        S,
        648,
        [(0, 610), (120, 520), (232, 600), (340, 486), (470, 596),
         (600, 528), (720, 608), (840, 548), (948, 616), (1024, 590)],
        MTN_NEAR,
    )
    d.polygon([pt(x, y) for x, y in near], fill=MTN_NEAR)

    # река
    d.rectangle(box(0, 636, S, S), fill=RIVER)
    for i in range(11):
        y = 664 + i * 30
        offset = (i % 4) * 34
        start_x = 48 + offset
        end_x = start_x + 96 + (i % 3) * 38
        d.line(
            [pt(start_x, y), pt(end_x, y + 3)],
            fill=RIVER_LIGHT,
            width=int(sc(5 - i * 0.15)),
        )
    # отражение солнца
    refl = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    rd = ImageDraw.Draw(refl)
    for i in range(3):
        w = 120 - i * 26
        rd.ellipse(box(872 - w / 2, 650 + i * 40, 872 + w / 2, 664 + i * 40), fill=(255, 196, 140, 60))
    layer.alpha_composite(refl.filter(ImageFilter.GaussianBlur(sc(9))))
    d = ImageDraw.Draw(layer)

    # берега
    poly(d, [(0, 806), (120, 792), (300, 820), (430, 806), (520, 836), (520, S), (0, S)], BANK)
    poly(d, [(520, 836), (700, 856), (880, 828), (1024, 852), (1024, S), (520, S)], BANK)
    poly(d, [(0, 806), (140, 792), (300, 824), (0, 842)], BANK_LIGHT)

    # трава
    for x, y, h in ((150, 812, 26), (188, 806, 20), (860, 838, 24), (900, 846, 18)):
        d.line([pt(x, y), pt(x + 8, y - h)], fill=(46, 96, 78), width=int(sc(5)))

    # костёр
    fire_glow = Image.new("L", (W, W), 0)
    ImageDraw.Draw(fire_glow).ellipse(box(180, 730, 440, 940), fill=90)
    fire_glow = fire_glow.filter(ImageFilter.GaussianBlur(sc(70)))
    layer.alpha_composite(
        Image.merge(
            "RGBA",
            (
                Image.new("L", (W, W), 255),
                Image.new("L", (W, W), 160),
                Image.new("L", (W, W), 70),
                fire_glow,
            ),
        )
    )
    d = ImageDraw.Draw(layer)
    # брёвна
    d.line([pt(196, 902), pt(372, 856)], fill=WOOD, width=int(sc(26)))
    d.line([pt(200, 854), pt(376, 900)], fill=(72, 48, 32), width=int(sc(24)))
    # пламя
    poly(d, [(288, 892), (250, 800), (282, 822), (312, 734), (336, 830), (366, 810), (338, 894)], FLAME_OUT)
    poly(d, [(292, 886), (270, 818), (296, 838), (314, 776), (332, 846), (344, 834), (326, 888)], FLAME_MID)
    poly(d, [(298, 880), (288, 840), (306, 850), (316, 808), (326, 858), (318, 882)], FLAME_IN)

    draw_goose(layer)

    # снежинки/пылинки
    for x, y, r, a in ((120, 240, 6, 70), (300, 180, 5, 50), (900, 300, 5, 40), (980, 420, 6, 45)):
        d.ellipse(box(x - r, y - r, x + r, y + r), fill=(255, 244, 226, a))

    result = Image.alpha_composite(img.convert("RGBA"), layer)

    # виньетка
    vig = Image.new("L", (W, W), 0)
    ImageDraw.Draw(vig).ellipse(box(-140, -140, 1164, 1164), fill=255)
    vig = vig.filter(ImageFilter.GaussianBlur(sc(100)))
    dark = Image.new("RGB", (W, W), (6, 22, 19))
    result = Image.composite(result.convert("RGB"), dark, vig)

    # круглый кроп: содержимое внутрь
    shrink = 0.9
    content = result.convert("RGBA")
    scaled = content.resize((int(W * shrink), int(W * shrink)), Image.LANCZOS)
    canvas = Image.new("RGB", (W, W), (10, 34, 30))
    canvas.paste(scaled, ((W - scaled.width) // 2, (W - scaled.height) // 2))

    OUT.mkdir(parents=True, exist_ok=True)
    final = canvas.resize((S, S), Image.LANCZOS)
    final.save(OUT / "bot-avatar-1024.png")
    final.resize((512, 512), Image.LANCZOS).save(OUT / "bot-avatar-512.png")

    mask = Image.new("L", (512, 512), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, 511, 511], fill=255)
    circle = Image.new("RGB", (512, 512), (245, 245, 245))
    circle.paste(final.resize((512, 512), Image.LANCZOS), (0, 0), mask)
    circle.save(OUT / "preview-circle.png")
    print("saved", OUT / "bot-avatar-512.png")


if __name__ == "__main__":
    build()