#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Icona di «Onde gravitazionali da ascoltare»: due buchi neri che si avvicinano a spirale,
increspature dello spazio-tempo e un «chirp» dorato che diventa suono. © 2026 Edoardo Battistel"""
import math
import random
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter

N = 1024
QUI = Path(__file__).resolve().parent


def crea():
    img = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    fondo = Image.new("RGBA", (N, N))
    d = ImageDraw.Draw(fondo)
    for y in range(N):                                   # blu notte, più chiaro al centro
        for_x = 0
        t = y / N
        d.line([(0, y), (N, y)], fill=(int(10 + 14 * (1 - abs(t - 0.45) * 2)), int(14 + 20 * (1 - abs(t - 0.45) * 2)),
                                       int(46 + 40 * (1 - abs(t - 0.45) * 2)), 255))
    rng = random.Random(7)
    for _ in range(260):                                 # stelle
        x, y, r = rng.uniform(0, N), rng.uniform(0, N), rng.choice([1, 1, 1.5, 2, 2.5])
        a = rng.randint(120, 255)
        d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 240, a))
    # increspature dello spazio-tempo (anelli azzurri attorno ai buchi neri)
    onde = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    do = ImageDraw.Draw(onde)
    cx, cy = N * 0.5, N * 0.42
    for k in range(1, 9):
        R = 95 + k * 58
        do.ellipse([cx - R, cy - R * 0.62, cx + R, cy + R * 0.62], outline=(120, 190, 255, max(25, 150 - k * 15)),
                   width=7)
    onde = onde.filter(ImageFilter.GaussianBlur(2.5))
    fondo = Image.alpha_composite(fondo, onde)
    # due buchi neri con alone dorato, sulla spirale
    bh = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    db = ImageDraw.Draw(bh)
    for (x, y, r) in ((cx - 92, cy + 18, 62), (cx + 86, cy - 16, 52)):
        for k in range(28, 0, -1):
            a = int(10 + 8 * (28 - k))
            db.ellipse([x - r - k * 2.6, y - r - k * 2.6, x + r + k * 2.6, y + r + k * 2.6], fill=(255, 190, 80, min(a, 120)))
    bh = bh.filter(ImageFilter.GaussianBlur(14))
    fondo = Image.alpha_composite(fondo, bh)
    d = ImageDraw.Draw(fondo)
    # spirale di avvicinamento (tratteggio chiaro)
    pts = []
    for i in range(400):
        th = i / 400 * 4.2 * math.pi
        rr = 210 * (1 - i / 430)
        pts.append((cx + rr * math.cos(th), cy + 0.62 * rr * math.sin(th)))
    d.line(pts, fill=(200, 225, 255, 120), width=4)
    for (x, y, r) in ((cx - 92, cy + 18, 62), (cx + 86, cy - 16, 52)):
        d.ellipse([x - r - 6, y - r - 6, x + r + 6, y + r + 6], outline=(255, 214, 120, 255), width=8)
        d.ellipse([x - r, y - r, x + r, y + r], fill=(0, 0, 0, 255))
    # il chirp dorato: ampiezza e frequenza che crescono verso destra, poi lo smorzamento
    chirp = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    dc = ImageDraw.Draw(chirp)
    y0 = N * 0.80
    pts = []
    t_c = 0.80
    for i in range(1600):
        u = i / 1599
        x = N * 0.06 + u * N * 0.88
        if u < t_c:
            tau = t_c - u + 0.004
            f = 6 * tau ** (-3 / 8)
            fase = 2 * math.pi * 7.5 * (tau ** (5 / 8)) / (5 / 8) * -1
            amp = 26 + 95 * (0.012 / (tau + 0.012)) ** 0.55
        else:
            fase = 2 * math.pi * 40 * (u - t_c) + math.pi * 0.2
            amp = 120 * math.exp(-(u - t_c) / 0.035)
        pts.append((x, y0 - amp * math.sin(fase)))
    dc.line(pts, fill=(255, 200, 70, 255), width=11, joint="curve")
    alone = chirp.filter(ImageFilter.GaussianBlur(9))
    fondo = Image.alpha_composite(fondo, alone)
    fondo = Image.alpha_composite(fondo, chirp)
    # piccolo altoparlante dorato in basso a destra con due archi di suono
    d = ImageDraw.Draw(fondo)
    ax, ay = N * 0.80, N * 0.17
    d.polygon([(ax - 46, ay - 22), (ax - 20, ay - 22), (ax + 14, ay - 52), (ax + 14, ay + 52), (ax - 20, ay + 22),
               (ax - 46, ay + 22)], fill=(255, 205, 90, 255))
    for k, R in enumerate((40, 70)):
        d.arc([ax + 10 - R, ay - R, ax + 10 + R, ay + R], -50, 50, fill=(255, 205, 90, 255 - k * 60), width=10)
    # angoli arrotondati
    maschera = Image.new("L", (N, N), 0)
    ImageDraw.Draw(maschera).rounded_rectangle([0, 0, N - 1, N - 1], radius=170, fill=255)
    img.paste(fondo, (0, 0), maschera)
    return img


def main():
    img = crea()
    png = img.resize((512, 512), Image.LANCZOS)
    png.save(QUI / "onde_gravitazionali.png")
    img.save(QUI / "onde_gravitazionali.ico", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("Icona scritta:", QUI / "onde_gravitazionali.png")


if __name__ == "__main__":
    main()
