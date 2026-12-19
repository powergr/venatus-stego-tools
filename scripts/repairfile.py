#!/usr/bin/env python3
"""Repair common damage in PNG, JPEG and ZIP files. The input file is never changed.

Usage:
    python repairfile.py png broken.png fixed.png
    python repairfile.py pngrows cut.png partial.png
    python repairfile.py jpeg broken.jpg fixed.jpg
    python repairfile.py zip broken.zip outdir

png      restores the signature, and finds the width and height that match the IHDR CRC
pngrows  saves whatever image rows can still be decompressed from a truncated PNG
jpeg     writes a new start over a destroyed one, choosing the largest picture in the file
zip      recovers entries from their local headers; a surviving central directory is only
         used to restore damaged header signatures

Only stored and deflate ZIP entries are recovered. Encrypted entries are skipped, as are stored
entries whose size is written only after the data. pngrows
handles 8-bit non-interlaced greyscale, RGB and RGBA. Standard library only.
"""
import argparse
import itertools
import os
import re
import struct
import sys
import zlib

PNG_SIG = b"\x89PNG\r\n\x1a\n"
JFIF_START = bytes.fromhex("FFD8FFE000104A46494600010100000100010000")
MAX_OUTPUT = 64 * 1024 * 1024
MAX_SIDE = 4096


def chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def find_size(ihdr_body, crc, limit=MAX_SIDE):
    """Return (width, height) that make the IHDR CRC correct, or None."""
    width, height = struct.unpack(">II", ihdr_body[:8])
    tail = ihdr_body[8:]

    def good(w, h):
        return zlib.crc32(b"IHDR" + struct.pack(">II", w, h) + tail) == crc

    if good(width, height):
        return width, height
    for w in range(1, limit * 4 + 1):
        if good(w, height):
            return w, height
    for h in range(1, limit * 4 + 1):
        if good(width, h):
            return width, h
    for h in range(1, limit + 1):
        for w in range(1, limit + 1):
            if good(w, h):
                return w, h
    return None


def fix_png(data):
    notes = []
    if len(data) < 33 or data[12:16] != b"IHDR":
        raise ValueError("no IHDR chunk at offset 12; this repair needs it")
    if data[:8] != PNG_SIG:
        data = PNG_SIG + data[8:]
        notes.append("restored the signature")
    if struct.unpack(">I", data[8:12])[0] != 13:
        data = data[:8] + struct.pack(">I", 13) + data[12:]
        notes.append("restored the IHDR length")
    body = data[16:29]
    (crc,) = struct.unpack(">I", data[29:33])
    size = find_size(body, crc)
    if size is None:
        notes.append("no width and height match the IHDR CRC; the header is damaged in another way")
    elif size != struct.unpack(">II", body[:8]):
        data = data[:16] + struct.pack(">II", *size) + data[24:]
        notes.append(f"width and height set to {size[0]} x {size[1]}, which matches the stored CRC")
    return data, notes


def png_chunks(data):
    at = 8
    while at + 8 <= len(data):
        (size,) = struct.unpack_from(">I", data, at)
        yield data[at + 4:at + 8], data[at + 8:at + 8 + size], at + 12 + size > len(data)
        at += 12 + size


def salvage_rows(data):
    """Return (PNG bytes, rows recovered, rows expected) from a truncated PNG."""
    idat, header = b"", None
    for kind, body, _ in png_chunks(data):
        if kind == b"IHDR":
            header = body
        elif kind == b"IDAT":
            idat += body
    if header is None or len(header) < 13:
        raise ValueError("no usable IHDR chunk")
    width, height, depth, colour, _, _, interlace = struct.unpack(">IIBBBBB", header[:13])
    channels = {0: 1, 2: 3, 6: 4}.get(colour)
    if depth != 8 or channels is None or interlace:
        raise ValueError("only 8-bit non-interlaced greyscale, RGB or RGBA is supported")
    stride = width * channels + 1
    if not 0 < stride * height <= MAX_OUTPUT:
        raise ValueError("the image is too large")
    raw = zlib.decompressobj().decompress(idat, stride * height) if idat else b""
    rows = min(len(raw) // stride, height)
    if rows == 0:
        raise ValueError("no complete row could be recovered")
    # Missing rows become filter 0 and zero bytes: black, or transparent when there is alpha.
    full = raw[:rows * stride] + bytes(stride * (height - rows))
    fixed = PNG_SIG + chunk(b"IHDR", header[:13]) + chunk(b"IDAT", zlib.compress(full, 9)) + chunk(b"IEND", b"")
    return fixed, rows, height


def walk_jpeg(data, at):
    """Follow segment lengths from `at` to the start of scan. Return details, or None if that fails."""
    found = {"size": None, "ids": b"", "needed": set(), "defined": set(), "adobe": False, "jfif": False}
    while at + 4 <= len(data) and data[at] == 0xFF:
        marker = data[at + 1]
        if marker == 0xFF:
            at += 1
            continue
        if marker < 0xC0 or 0xD0 <= marker <= 0xD9:
            return None
        (length,) = struct.unpack_from(">H", data, at + 2)
        if length < 2 or at + 2 + length > len(data):
            return None
        body = data[at + 4:at + 2 + length]
        if marker == 0xDA:
            return found if found["size"] else None
        if marker in (0xC0, 0xC1, 0xC2) and len(body) >= 6:
            height, width = struct.unpack_from(">HH", body, 1)
            found["size"] = (width, height)
            found["ids"] = body[6::3][:body[5]]
            found["needed"] = set(body[8::3][:body[5]])
        elif marker == 0xDB:
            i = 0
            while i < len(body):
                found["defined"].add(body[i] & 15)
                i += 1 + 64 * ((body[i] >> 4) + 1)
        elif marker == 0xEE and body.startswith(b"Adobe"):
            found["adobe"] = True
        elif marker == 0xE0 and body.startswith(b"JFIF\x00"):
            found["jfif"] = True
        at += 2 + length
    return None


def fix_jpeg(data):
    """Write a new start in front of the surviving segments of the largest picture in the file.

    A camera JPEG holds a second, small JPEG (the thumbnail), so the first table found is not
    necessarily the right one. Every possible segment chain is followed and the largest wins.
    Surviving metadata segments are kept.
    """
    if data[:2] == b"\xff\xd8" and walk_jpeg(data, 2):
        raise ValueError("the start looks intact")
    best = None
    starts = re.finditer(rb"\xff[\xc0-\xc2\xc4\xdb\xe0-\xef\xfe]", data)
    for match in itertools.islice(starts, 10_000):
        found = walk_jpeg(data, match.start())
        if found and found["needed"] <= found["defined"]:
            area = found["size"][0] * found["size"][1]
            if best is None or area > best[0]:
                best = (area, match.start(), found)
    if best is None:
        raise ValueError("no frame header with all of its quantisation tables survived")
    _, first, found = best
    # A JFIF header tells decoders the colours are YCbCr, so it must not be added to an RGB file.
    plain = found["adobe"] or found["jfif"] or found["ids"] == b"RGB"
    return (b"\xff\xd8" if plain else JFIF_START) + data[first:], first


def safe_path(folder, name):
    parts = [p for p in name.replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or any(p == ".." or ":" in p or "\x00" in p for p in parts):
        return None
    return os.path.join(folder, *parts)


def fix_local_signatures(data):
    """Restore damaged local header signatures, using the offsets in the central directory.

    A header is only rewritten when the file name stored there matches the directory entry.
    """
    out, restored = bytearray(data), []
    at = data.find(b"PK\x01\x02")
    while 0 <= at <= len(data) - 46:
        name_len = struct.unpack_from("<H", data, at + 28)[0]
        (offset,) = struct.unpack_from("<I", data, at + 42)
        name = data[at + 46:at + 46 + name_len]
        if offset + 30 + name_len <= len(data) and data[offset:offset + 4] != b"PK\x03\x04" \
                and name and data[offset + 30:offset + 30 + name_len] == name:
            out[offset:offset + 4] = b"PK\x03\x04"
            restored.append(offset)
        at = data.find(b"PK\x01\x02", at + 4)
    return bytes(out), restored


def zip_entries(data):
    """Yield (offset, name, content or None, note) for every local header found."""
    at = data.find(b"PK\x03\x04")
    total = 0
    while at >= 0:
        if at + 30 > len(data):
            break
        flags, method = struct.unpack_from("<HH", data, at + 6)
        crc, csize, _, name_len, extra_len = struct.unpack_from("<IIIHH", data, at + 14)
        start = at + 30 + name_len + extra_len
        name = data[at + 30:at + 30 + name_len].decode("utf-8" if flags & 0x800 else "cp437", "replace")
        content, note = None, ""
        if flags & 1:
            note = "encrypted, skipped"
        elif method not in (0, 8):
            note = f"compression method {method}, skipped"
        elif method == 0 and flags & 8 and not csize:
            note = "stored, size written after the data, skipped"
        else:
            try:
                if method == 8:
                    engine = zlib.decompressobj(-15)
                    content = engine.decompress(data[start:], MAX_OUTPUT - total + 1)
                    finished = engine.eof
                else:
                    content = data[start:start + csize]
                    finished = len(content) == csize
                if len(content) + total > MAX_OUTPUT:
                    content, note = None, "over the size limit, skipped"
                elif not finished:
                    note = "incomplete"
                elif not flags & 8 and zlib.crc32(content) != crc:
                    note = "CRC does not match"
                else:
                    note = "CRC ok" if not flags & 8 else "complete, CRC not in header"
            except zlib.error as err:
                content, note = None, f"cannot decompress: {err}"
        total += len(content or b"")
        yield at, name, content, note
        at = data.find(b"PK\x03\x04", at + 4)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("kind", choices=("png", "pngrows", "jpeg", "zip"))
    p.add_argument("source")
    p.add_argument("target")
    args = p.parse_args(argv)
    try:
        if os.path.exists(args.target) and os.path.samefile(args.source, args.target):
            raise ValueError("the output must not be the input file")
        with open(args.source, "rb") as handle:
            data = handle.read()
        if args.kind == "zip":
            data, restored = fix_local_signatures(data)
            for offset in restored:
                print(f"restored the local signature at offset {offset}")
            saved = 0
            for offset, name, content, note in zip_entries(data):
                path = safe_path(args.target, name)
                shown = "".join(c if c.isprintable() else "?" for c in name)
                if path is None:
                    note, content = "unsafe name, skipped", None
                if content is not None:
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    with open(path, "wb") as handle:
                        handle.write(content)
                    saved += 1
                print(f"offset {offset:6d}  {shown:24} {note}")
            print(f"saved {saved} file(s) to {args.target}")
            return 0 if saved else 1
        if args.kind == "png":
            fixed, notes = fix_png(data)
            print("\n".join(notes) or "nothing to change")
        elif args.kind == "pngrows":
            fixed, rows, height = salvage_rows(data)
            print(f"recovered {rows} of {height} rows")
        else:
            fixed, start = fix_jpeg(data)
            print(f"wrote a new start and kept the data from offset {start}")
        with open(args.target, "wb") as handle:
            handle.write(fixed)
        return 0
    except (OSError, ValueError, zlib.error) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
