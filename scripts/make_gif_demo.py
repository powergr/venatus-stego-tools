#!/usr/bin/env python3
"""Build a small animated GIF with four practice items hidden in four ordinary places.

Usage: python make_gif_demo.py [outfile]

Writes gif_demo.gif (or the name you give): 16 by 16 pixels, 32 frames, written by hand.
The made-up practice words sit in:
  1. unused entries of the global palette (colours that no pixel uses)
  2. the lowest bit of each frame delay (10 or 11 hundredths of a second)
  3. a comment extension
  4. bytes after the GIF trailer
Standard library only. The output is the same on every run.
"""
import struct
import sys

WIDTH = HEIGHT = 16
WORD_PALETTE = b"LANTERN"
WORD_DELAYS = b"PIER"
WORD_COMMENT = "practice comment: SPARROW"
WORD_TRAILER = b"TAIL:HERON"
MIN_CODE_SIZE = 4

USED = [(247, 249, 252), (16, 32, 80), (40, 100, 220), (220, 60, 60)]


def palette_bytes():
    """16 entries. The first four are used by the frames. Entries 4 to 6 hold the hidden word."""
    entries = list(USED)
    padded = WORD_PALETTE + b"\x00" * (9 - len(WORD_PALETTE))
    for i in range(3):
        entries.append(tuple(padded[i * 3:i * 3 + 3]))
    while len(entries) < 16:
        entries.append((0, 0, 0))
    return b"".join(bytes(e) for e in entries)


def lzw_encode(indices, min_code_size):
    clear, end = 1 << min_code_size, (1 << min_code_size) + 1
    code_size = min_code_size + 1
    table = {bytes([i]): i for i in range(clear)}
    next_code = end + 1
    out, acc, nbits = bytearray(), 0, 0

    def emit(code):
        nonlocal acc, nbits
        acc |= code << nbits
        nbits += code_size
        while nbits >= 8:
            out.append(acc & 0xFF)
            acc >>= 8
            nbits -= 8

    emit(clear)
    current = b""
    for value in indices:
        candidate = current + bytes([value])
        if candidate in table:
            current = candidate
            continue
        emit(table[current])
        if next_code < 4096:
            table[candidate] = next_code
            next_code += 1
            if next_code - 1 == (1 << code_size) and code_size < 12:
                code_size += 1
        else:
            emit(clear)
            table = {bytes([i]): i for i in range(clear)}
            next_code = end + 1
            code_size = min_code_size + 1
        current = bytes([value])
    if current:
        emit(table[current])
    emit(end)
    if nbits:
        out.append(acc & 0xFF)
    return bytes(out)


def sub_blocks(data):
    out = bytearray()
    for i in range(0, len(data), 255):
        part = data[i:i + 255]
        out.append(len(part))
        out += part
    out.append(0)
    return bytes(out)


def frame_pixels(n):
    """A blue square that moves along the diagonal on a pale background, with a navy border."""
    grid = [[0] * WIDTH for _ in range(HEIGHT)]
    for i in range(WIDTH):
        grid[0][i] = grid[HEIGHT - 1][i] = grid[i][0] = grid[i][WIDTH - 1] = 1
    x = 2 + n % 10
    y = 2 + n % 10
    for dy in range(4):
        for dx in range(4):
            grid[y + dy][x + dx] = 2 if n % 2 == 0 else 3
    return [v for row in grid for v in row]


def delay_for(bit):
    return 10 + bit


def delay_bits():
    bits = []
    for byte in WORD_DELAYS:
        bits.extend((byte >> s) & 1 for s in range(7, -1, -1))
    return bits


def build():
    out = bytearray(b"GIF89a")
    out += struct.pack("<HHBBB", WIDTH, HEIGHT, 0xF0 | 3, 0, 0)     # global table, 16 entries
    out += palette_bytes()
    out += b"\x21\xFF\x0BNETSCAPE2.0\x03\x01\x00\x00\x00"            # loop forever
    out += b"\x21\xFE" + sub_blocks(WORD_COMMENT.encode("ascii"))
    for n, bit in enumerate(delay_bits()):
        out += b"\x21\xF9\x04" + struct.pack("<BHB", 0x04, delay_for(bit), 0) + b"\x00"
        out += b"\x2C" + struct.pack("<HHHHB", 0, 0, WIDTH, HEIGHT, 0)
        out += bytes([MIN_CODE_SIZE]) + sub_blocks(lzw_encode(frame_pixels(n), MIN_CODE_SIZE))
    out += b"\x3B"
    out += WORD_TRAILER
    return bytes(out)


if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "gif_demo.gif"
    data = build()
    with open(name, "wb") as handle:
        handle.write(data)
    print(f"wrote {name} ({len(data)} bytes)")
