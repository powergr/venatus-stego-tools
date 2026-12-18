#!/usr/bin/env python3
"""Build a small PNG that uses many of the standard chunk types.

Usage: python make_png_demo.py [outfile]

Writes chunks_demo.png (or the name you give): 64 by 40 pixels, 8-bit RGB, with the chunks
IHDR, gAMA, sRGB, pHYs, tIME, tEXt, zTXt, iTXt, IDAT and IEND. Each row of the image uses a
different PNG filter type, so the filter bytes are easy to see. Standard library only.
The output is the same on every run.
"""
import struct
import sys
import zlib

WIDTH, HEIGHT = 64, 40


def chunk(kind, data):
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


def pixel_rows():
    rows = []
    for y in range(HEIGHT):
        row = bytearray()
        for x in range(WIDTH):
            row += bytes((40 + x * 3 % 200, 60 + y * 4 % 180, 200 - (x + y) % 120))
        rows.append(bytes(row))
    return rows


def paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def apply_filter(kind, row, prior, bpp=3):
    out = bytearray([kind])
    for i, value in enumerate(row):
        left = row[i - bpp] if i >= bpp else 0
        up = prior[i]
        upleft = prior[i - bpp] if i >= bpp else 0
        if kind == 0:
            predicted = 0
        elif kind == 1:
            predicted = left
        elif kind == 2:
            predicted = up
        elif kind == 3:
            predicted = (left + up) // 2
        else:
            predicted = paeth(left, up, upleft)
        out.append((value - predicted) & 0xFF)
    return bytes(out)


def image_data():
    rows = pixel_rows()
    prior = bytes(WIDTH * 3)
    raw = bytearray()
    for y, row in enumerate(rows):
        raw += apply_filter(y % 5, row, prior)
        prior = row
    return zlib.compress(bytes(raw), 9)


def build():
    ihdr = struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 2, 0, 0, 0)
    parts = [
        b"\x89PNG\r\n\x1a\n",
        chunk(b"IHDR", ihdr),
        chunk(b"gAMA", struct.pack(">I", 45455)),
        chunk(b"sRGB", b"\x00"),
        chunk(b"pHYs", struct.pack(">IIB", 2835, 2835, 1)),
        chunk(b"tIME", struct.pack(">HBBBBB", 2026, 12, 16, 9, 30, 0)),
        chunk(b"tEXt", b"Title\x00Chunk demo"),
        chunk(b"zTXt", b"Comment\x00\x00" + zlib.compress(b"Compressed text lives here.")),
        chunk(b"iTXt", b"Author\x00\x00\x00en\x00Autor\x00" + "Venatus practice file".encode("utf-8")),
        chunk(b"IDAT", image_data()),
        chunk(b"IEND", b""),
    ]
    return b"".join(parts)


if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "chunks_demo.png"
    data = build()
    with open(name, "wb") as handle:
        handle.write(data)
    print(f"wrote {name} ({len(data)} bytes)")
