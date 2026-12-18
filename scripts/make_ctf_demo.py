#!/usr/bin/env python3
"""Build challenge.png: a small practice challenge for the CTF forensics checklist article.

Usage: python make_ctf_demo.py [output.png]

The file is a plain PNG picture with two things to find. A text chunk holds a hint. After the
last chunk (IEND) sit extra bytes: a gzip stream holding a line of text and a hex string. The
hex string decodes to the practice flag. Nothing is hidden in the pixels.

Standard library only. The output is the same on every run (the gzip header time is fixed).
"""
import gzip
import struct
import sys
import zlib

FLAG = "PRACTICE{the_end_is_not_the_end}"
HINT = "Not everything is in the pixels."
WIDTH, HEIGHT = 200, 120


def chunk(kind: bytes, data: bytes) -> bytes:
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))


def scene() -> bytes:
    """A flat landscape: a sky that darkens toward the top, a sun, and a green ground."""
    rows = []
    for y in range(HEIGHT):
        row = bytearray([0])  # filter type 0 (none)
        for x in range(WIDTH):
            if y >= 84:
                r, g, b = 40, 110 + (y - 84) * 2, 50
            else:
                r, g, b = 90 + y, 150 + y // 2, 235 - y // 3
                if (x - 150) ** 2 + (y - 28) ** 2 <= 14 * 14:
                    r, g, b = 250, 220, 90
            row += bytes((r, g, b))
        rows.append(bytes(row))
    return b"".join(rows)


def build() -> bytes:
    ihdr = struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 2, 0, 0, 0)  # 8-bit RGB
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"tEXt", b"Comment\x00" + HINT.encode("ascii"))
        + chunk(b"IDAT", zlib.compress(scene(), 9))
        + chunk(b"IEND", b"")
    )
    note = "Almost there. The rest is hex:\n" + FLAG.encode("ascii").hex() + "\n"
    return png + gzip.compress(note.encode("ascii"), mtime=0)


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "challenge.png"
    with open(out, "wb") as f:
        f.write(build())
    print(f"wrote {out}")
