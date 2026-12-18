#!/usr/bin/env python3
"""Build practice images for the Python image forensics article.

Usage: python make_img_demo.py [outdir]

Writes five files:
  lsb_demo.png  a smooth picture whose lowest colour bits carry a text message
  faint.png     grey text that is almost the same shade as its background
  before.png    a smooth picture
  after.png     the same picture with one small patch changed by 2 levels in blue
  anim.gif      four frames with different delays, and frame 2 repeats frame 0

Needs Pillow and NumPy. The output is the same on every run.
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

MESSAGE = ("Practice memo. Nothing here is real. The recipes in this guide read the lowest bit of each "
           "colour value, in row order, and pack the bits into bytes. If you can read this sentence, the "
           "recipe worked. The rest of the text only pads the message so that the noisy band in the lowest "
           "bit plane is tall enough to see. Padding padding padding padding padding padding padding "
           "padding padding padding padding padding padding padding padding padding.")


def scene(width, height):
    """A smooth blue and orange gradient with soft ripples. No noise, so low bit planes are tidy."""
    y, x = np.mgrid[0:height, 0:width].astype(float)
    r = 60 + 120 * x / width + 20 * np.sin(y / 9.0)
    g = 90 + 80 * y / height + 15 * np.sin(x / 13.0)
    b = 200 - 100 * x / width + 25 * np.cos(y / 11.0)
    return np.clip(np.stack([r, g, b], axis=2), 0, 255).astype(np.uint8)


def hide_lsb(arr, message):
    """Write the message, then a zero byte, into the lowest bit of every value, in row order."""
    payload = np.frombuffer(message.encode("ascii") + b"\x00", dtype=np.uint8)
    bits = np.unpackbits(payload)
    flat = arr.reshape(-1).copy()
    if len(bits) > len(flat):
        raise ValueError("the message is too long for this image")
    flat[:len(bits)] = (flat[:len(bits)] & 0xFE) | bits
    return flat.reshape(arr.shape)


def faint_text():
    img = Image.new("L", (300, 120), 100)
    draw = ImageDraw.Draw(img)
    draw.text((20, 35), "FAINT TEXT", fill=103, font=ImageFont.load_default(44))
    rng = np.random.default_rng(5)
    noise = rng.integers(0, 2, size=(120, 300), dtype=np.uint8)
    return Image.fromarray(np.clip(np.asarray(img).astype(int) + noise, 0, 255).astype(np.uint8))


def build(outdir="."):
    os.makedirs(outdir, exist_ok=True)
    Image.fromarray(hide_lsb(scene(200, 120), MESSAGE)).save(os.path.join(outdir, "lsb_demo.png"))
    faint_text().save(os.path.join(outdir, "faint.png"))
    base = scene(160, 100)
    Image.fromarray(base).save(os.path.join(outdir, "before.png"))
    changed = base.copy()
    changed[40:48, 70:90, 2] += 2
    Image.fromarray(changed).save(os.path.join(outdir, "after.png"))
    colours = [(220, 60, 60), (60, 160, 90), (220, 60, 60), (60, 90, 220)]
    frames = [Image.new("RGB", (80, 50), c) for c in colours]
    frames[0].save(os.path.join(outdir, "anim.gif"), save_all=True, append_images=frames[1:],
                   duration=[100, 100, 300, 100], loop=0)
    return ["lsb_demo.png", "faint.png", "before.png", "after.png", "anim.gif"]


if __name__ == "__main__":
    for name in build(sys.argv[1] if len(sys.argv) > 1 else "."):
        print("wrote", name)
