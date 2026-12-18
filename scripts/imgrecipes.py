#!/usr/bin/env python3
"""Image forensics recipes with Pillow and NumPy.

Usage:
    python imgrecipes.py info image
    python imgrecipes.py channels image [outdir]
    python imgrecipes.py planes image [outdir] [--bits 0,1,2]
    python imgrecipes.py lsb image [--channels RGB] [--bits 1] [--limit 64]
    python imgrecipes.py stretch image out.png [--equalize]
    python imgrecipes.py diff a.png b.png out.png [--gain 0]
    python imgrecipes.py frames anim.gif [outdir]

Each recipe is a short function you can copy into your own script. Needs Pillow and NumPy.
Palette images (mode P) are treated as one channel of palette indices, not as colours.
"""
import argparse
import hashlib
import os
import sys

import numpy as np
from PIL import Image, ImageOps, ImageSequence


def fail(message, code=2):
    print(f"error: {message}", file=sys.stderr)
    sys.exit(code)


def open_image(path):
    try:
        img = Image.open(path)
        img.load()
    except (OSError, ValueError) as err:
        fail(f"cannot open {path}: {err}")
    return img


def to_array(img):
    """Return (array, channel letters). Palette images give one channel of indices."""
    if img.mode == "P":
        return np.asarray(img), "L"
    if img.mode not in ("1", "L", "LA", "RGB", "RGBA"):
        img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
    if img.mode == "1":
        img = img.convert("L")
    arr = np.asarray(img)
    if arr.ndim == 2:
        arr = arr[:, :, None]
    return arr, "".join(img.getbands()) if img.mode != "P" else "L"


def safe_text(value, width=60):
    text = str(value).replace("\r", " ").replace("\n", " ")
    text = "".join(ch if ch.isprintable() else "?" for ch in text)
    return text if len(text) <= width else text[:width] + "..."


def cmd_info(args):
    img = open_image(args.image)
    print(f"format  : {img.format}")
    print(f"mode    : {img.mode}")
    print(f"size    : {img.width} x {img.height}")
    print(f"frames  : {getattr(img, 'n_frames', 1)}")
    if img.mode == "P":
        palette = img.getpalette() or []
        used = len(np.unique(np.asarray(img)))
        print(f"palette : {len(palette) // 3} entries, {used} used")
    for key, value in img.info.items():
        if key in ("exif", "icc_profile", "transparency"):
            print(f"info    : {key} ({len(value) if hasattr(value, '__len__') else value} bytes)")
        else:
            print(f"info    : {key} = {safe_text(value)}")
    exif = img.getexif()
    print(f"exif    : {len(exif)} tags")


def cmd_channels(args):
    img = open_image(args.image)
    arr, names = to_array(img)
    os.makedirs(args.outdir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(args.image))[0]
    for i, name in enumerate(names):
        plane = Image.fromarray(arr[:, :, i])
        path = os.path.join(args.outdir, f"{stem}_{name}.png")
        ImageOps.autocontrast(plane).save(path)
        print(path)


def cmd_planes(args):
    img = open_image(args.image)
    arr, names = to_array(img)
    try:
        bits = sorted({int(b) for b in args.bits.split(",") if b != ""})
    except ValueError:
        fail("--bits must be a comma-separated list of numbers such as 0,1,2")
    if not bits or min(bits) < 0 or max(bits) > 7:
        fail("--bits values must be between 0 and 7")
    os.makedirs(args.outdir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(args.image))[0]
    for i, name in enumerate(names):
        for bit in bits:
            plane = (((arr[:, :, i] >> bit) & 1) * 255).astype(np.uint8)
            path = os.path.join(args.outdir, f"{stem}_{name}_bit{bit}.png")
            Image.fromarray(plane).save(path)
            print(path)


def extract_bits(arr, names, channels, nbits):
    """Take the lowest nbits of each chosen channel, in row order, and pack them into bytes."""
    order = []
    for letter in channels.upper():
        if letter not in names:
            fail(f"the image has no channel {letter} (it has {names})")
        order.append(names.index(letter))
    values = arr[:, :, order].reshape(-1)
    bits = np.unpackbits(values[:, None].astype(np.uint8), axis=1)[:, 8 - nbits:].reshape(-1)
    usable = len(bits) // 8 * 8
    return np.packbits(bits[:usable]).tobytes()


def cmd_lsb(args):
    if not 1 <= args.bits <= 4:
        fail("--bits must be between 1 and 4")
    img = open_image(args.image)
    arr, names = to_array(img)
    data = extract_bits(arr, names, args.channels, args.bits)
    if not data:
        fail("the image is too small to hold a byte")
    shown = data[:args.limit]
    print(f"{len(data)} bytes available from {args.channels.upper()}, lowest {args.bits} bit(s) per value")
    print("hex  :", shown.hex(" "))
    print("text :", "".join(chr(b) if 32 <= b < 127 else "." for b in shown))
    cut = data.find(b"\x00")
    if cut > 0:
        print(f"first zero byte at offset {cut}")
        print("until zero:", "".join(chr(b) if 32 <= b < 127 else "." for b in data[:min(cut, 400)]))


def cmd_stretch(args):
    img = open_image(args.image)
    if img.mode not in ("L", "RGB"):
        img = img.convert("RGB")
    out = ImageOps.equalize(img) if args.equalize else ImageOps.autocontrast(img)
    out.save(args.out)
    print(f"wrote {args.out}")


def cmd_diff(args):
    a, b = open_image(args.a).convert("RGB"), open_image(args.b).convert("RGB")
    if a.size != b.size:
        fail(f"the images differ in size: {a.size} and {b.size}")
    delta = np.abs(np.asarray(a).astype(int) - np.asarray(b).astype(int))
    changed = delta.max(axis=2) > 0
    count = int(changed.sum())
    if count == 0:
        print("identical pixels")
    else:
        ys, xs = np.nonzero(changed)
        print(f"{count} pixels differ, largest change {int(delta.max())}")
        print(f"bounding box: x {xs.min()} to {xs.max()}, y {ys.min()} to {ys.max()}")
    peak = int(delta.max())
    gain = args.gain if args.gain > 0 else (255 / peak if peak else 1)
    Image.fromarray(np.clip(delta * gain, 0, 255).astype(np.uint8)).save(args.out)
    print(f"wrote {args.out} (gain {gain:.1f})")


def cmd_frames(args):
    img = open_image(args.image)
    os.makedirs(args.outdir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(args.image))[0]
    print(f"loop    : {img.info.get('loop', 'not set')}")
    seen = {}
    for index, frame in enumerate(ImageSequence.Iterator(img)):
        rgba = frame.convert("RGBA")
        digest = hashlib.sha1(rgba.tobytes()).hexdigest()[:8]
        note = f"  same pixels as frame {seen[digest]}" if digest in seen else ""
        seen.setdefault(digest, index)
        path = os.path.join(args.outdir, f"{stem}_frame_{index:03d}.png")
        rgba.save(path)
        print(f"frame {index}: {frame.size[0]}x{frame.size[1]}, delay {frame.info.get('duration', 0)} ms, "
              f"hash {digest}{note}")


def build_parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("info"); s.add_argument("image"); s.set_defaults(func=cmd_info)
    s = sub.add_parser("channels"); s.add_argument("image"); s.add_argument("outdir", nargs="?", default=".")
    s.set_defaults(func=cmd_channels)
    s = sub.add_parser("planes"); s.add_argument("image"); s.add_argument("outdir", nargs="?", default=".")
    s.add_argument("--bits", default="0,1,2"); s.set_defaults(func=cmd_planes)
    s = sub.add_parser("lsb"); s.add_argument("image"); s.add_argument("--channels", default="RGB")
    s.add_argument("--bits", type=int, default=1); s.add_argument("--limit", type=int, default=64)
    s.set_defaults(func=cmd_lsb)
    s = sub.add_parser("stretch"); s.add_argument("image"); s.add_argument("out")
    s.add_argument("--equalize", action="store_true"); s.set_defaults(func=cmd_stretch)
    s = sub.add_parser("diff"); s.add_argument("a"); s.add_argument("b"); s.add_argument("out")
    s.add_argument("--gain", type=float, default=0); s.set_defaults(func=cmd_diff)
    s = sub.add_parser("frames"); s.add_argument("image"); s.add_argument("outdir", nargs="?", default=".")
    s.set_defaults(func=cmd_frames)
    return p


if __name__ == "__main__":
    args = build_parser().parse_args()
    args.func(args)
