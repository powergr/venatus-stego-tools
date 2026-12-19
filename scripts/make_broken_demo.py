#!/usr/bin/env python3
"""Build a set of deliberately damaged files for the file repair article.

Usage: python make_broken_demo.py [outdir]

Writes three good files (scene.png, scene.jpg, notes.zip) and damaged copies of them:
  nosig.png    the 8-byte signature is zeroed
  wrongsize.png  the width and height are changed, the old CRC is left in place
  cut.png      the file stops part way through the image data
  nohead.jpg   the first 20 bytes are zeroed
  cut.jpg      the file stops part way through
  nodir.zip    the central directory is missing
  badsig.zip   the signature of the first entry is damaged
All content is made up. Needs Pillow.
"""
import io
import os
import random
import struct
import sys
import zipfile

from PIL import Image, ImageDraw

FILES = [("readme.txt", "Practice archive. Nothing here is real.\n" * 4),
         ("list/items.txt", "".join(f"item {n:02d}: crate {(n * 7) % 30}\n" for n in range(1, 41))),
         ("list/note.txt", "Practice note: the spare key is under the blue pot.\n")]


def scene():
    img = Image.new("RGB", (320, 200), (20, 30, 60))
    d = ImageDraw.Draw(img)
    rng = random.Random(5)
    for y in range(200):
        d.line((0, y, 319, y), fill=(20 + y // 3, 30 + y // 2, 60 + y // 2))
    for _ in range(120):
        x, y = rng.randrange(320), rng.randrange(110)
        d.point((x, y), fill=(240, 240, 200))
    d.ellipse((235, 20, 285, 70), fill=(245, 230, 160))
    d.polygon([(0, 200), (80, 90), (170, 200)], fill=(60, 80, 70))
    d.polygon([(100, 200), (210, 110), (320, 200)], fill=(45, 62, 56))
    d.text((12, 178), "PRACTICE SCENE", fill=(255, 255, 255), font_size=14)
    return img


def png_bytes():
    out = io.BytesIO()
    scene().save(out, "PNG")
    return out.getvalue()


def jpg_bytes():
    out = io.BytesIO()
    scene().save(out, "JPEG", quality=90)
    return out.getvalue()


def zip_bytes():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, text in FILES:
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 1, 12, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, text)
    return out.getvalue()


def build():
    png, jpg, archive = png_bytes(), jpg_bytes(), zip_bytes()
    wrong = png[:16] + struct.pack(">II", 100, 37) + png[24:]
    return {
        "scene.png": png,
        "scene.jpg": jpg,
        "notes.zip": archive,
        "nosig.png": bytes(8) + png[8:],
        "wrongsize.png": wrong,
        "cut.png": png[:len(png) * 6 // 10],
        "nohead.jpg": bytes(20) + jpg[20:],
        "cut.jpg": jpg[:len(jpg) * 6 // 10],
        "nodir.zip": archive[:archive.index(b"PK\x01\x02")],
        "badsig.zip": b"XX" + archive[2:],
    }


if __name__ == "__main__":
    folder = sys.argv[1] if len(sys.argv) > 1 else "broken_demo"
    os.makedirs(folder, exist_ok=True)
    for name, data in build().items():
        with open(os.path.join(folder, name), "wb") as handle:
            handle.write(data)
        print(f"wrote {os.path.join(folder, name)} ({len(data)} bytes)")
