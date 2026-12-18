#!/usr/bin/env python3
"""Build the cover images and message used to compare steganography tools.

Usage: python make_tools_cover.py [outdir]

Writes cover.png, cover.bmp, cover.jpg (400 by 300 pixels, a smooth pattern with
light noise) and secret.txt (a 69-byte practice message). The PNG and BMP files are
identical on every run. The JPEG bytes can differ between Pillow versions.
Needs Pillow.
"""
import math
import os
import random
import sys

from PIL import Image

WIDTH, HEIGHT = 400, 300
MESSAGE = "Practice message: the lantern is by the pier. Nothing here is real.\n"


def cover():
    rng = random.Random(3)
    img = Image.new("RGB", (WIDTH, HEIGHT))
    px = img.load()
    for y in range(HEIGHT):
        for x in range(WIDTH):
            n = rng.randint(-6, 6)
            r = int(110 + 80 * math.sin(x / 37) + n)
            g = int(120 + 70 * math.cos(y / 29) + n)
            b = int(150 + 60 * math.sin((x + y) / 51) + n)
            px[x, y] = tuple(max(0, min(255, v)) for v in (r, g, b))
    return img


def build(outdir="."):
    os.makedirs(outdir, exist_ok=True)
    img = cover()
    img.save(os.path.join(outdir, "cover.png"))
    img.save(os.path.join(outdir, "cover.bmp"))
    img.save(os.path.join(outdir, "cover.jpg"), quality=90)
    with open(os.path.join(outdir, "secret.txt"), "w", newline="\r\n") as handle:
        handle.write(MESSAGE)
    return ["cover.png", "cover.bmp", "cover.jpg", "secret.txt"]


if __name__ == "__main__":
    for name in build(sys.argv[1] if len(sys.argv) > 1 else "."):
        print("wrote", name)
