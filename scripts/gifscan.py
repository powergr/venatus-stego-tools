#!/usr/bin/env python3
"""Read the structure of a GIF file and point out the usual hiding places.

Usage:
    python gifscan.py image.gif [--delays]

The script walks the blocks of the file and prints:
  * the header, the screen size and the global palette size
  * every extension block (graphic control, comment, application, plain text)
  * every frame: position, size, local palette, interlace flag and delay
  * which palette entries no pixel uses, with their colour values
  * the lowest bit of each delay, written as a bit string (--delays)
  * bytes after the trailer

These are places where a message can sit. The script does not decide that a message is there.
It reports facts, and you read them. It never writes to the file.
Exit status: 0 on success, 2 when the file cannot be read as a GIF. Standard library only.
"""
import argparse
import struct
import sys

MAX_FRAMES = 10000
MAX_PIXELS = 4096 * 4096


class GifError(Exception):
    pass


def read_sub_blocks(data, pos):
    out = bytearray()
    while True:
        if pos >= len(data):
            raise GifError("the file ends inside a data block")
        size = data[pos]
        pos += 1
        if size == 0:
            return bytes(out), pos
        if pos + size > len(data):
            raise GifError("a data block runs past the end of the file")
        out += data[pos:pos + size]
        pos += size


def lzw_decode(data, min_code_size, limit):
    """Decode GIF LZW data. Stops after limit pixels."""
    if not 2 <= min_code_size <= 8:
        raise GifError(f"bad minimum code size {min_code_size}")
    clear, end = 1 << min_code_size, (1 << min_code_size) + 1
    code_size = min_code_size + 1
    table = {i: bytes([i]) for i in range(clear)}
    next_code = end + 1
    out = bytearray()
    acc = nbits = 0
    previous = None
    for byte in data:
        acc |= byte << nbits
        nbits += 8
        while nbits >= code_size:
            code = acc & ((1 << code_size) - 1)
            acc >>= code_size
            nbits -= code_size
            if code == clear:
                table = {i: bytes([i]) for i in range(clear)}
                next_code = end + 1
                code_size = min_code_size + 1
                previous = None
                continue
            if code == end:
                return bytes(out[:limit])
            if previous is None:
                if code not in table:
                    raise GifError("the picture data starts with a bad code")
                entry = table[code]
            else:
                if code in table:
                    entry = table[code]
                elif code == next_code:
                    entry = previous + previous[:1]
                else:
                    raise GifError("the picture data contains a bad code")
                if next_code < 4096:
                    table[next_code] = previous + entry[:1]
                    next_code += 1
                    if next_code == (1 << code_size) and code_size < 12:
                        code_size += 1
            out += entry
            previous = entry
            if len(out) >= limit:
                return bytes(out[:limit])
    return bytes(out[:limit])


def parse(data):
    if data[:6] not in (b"GIF87a", b"GIF89a"):
        raise GifError("not a GIF file: the header is not GIF87a or GIF89a")
    if len(data) < 13:
        raise GifError("the file is too short for a GIF header")
    width, height, packed, background, aspect = struct.unpack("<HHBBB", data[6:13])
    info = {"version": data[3:6].decode("ascii"), "width": width, "height": height, "background": background,
            "aspect": aspect, "events": [], "frames": [], "trailing": b""}
    pos = 13
    global_palette = b""
    if packed & 0x80:
        n = 3 * (2 << (packed & 7))
        global_palette = data[pos:pos + n]
        if len(global_palette) < n:
            raise GifError("the global palette is cut short")
        pos += n
    info["global_palette"] = global_palette
    pending = {}
    while True:
        if pos >= len(data):
            info["no_trailer"] = True
            break
        marker = data[pos]
        pos += 1
        if marker == 0x3B:
            info["trailing"] = data[pos:]
            info["trailer_offset"] = pos - 1
            break
        if marker == 0x21:
            if pos >= len(data):
                raise GifError("the file ends inside an extension")
            label = data[pos]
            pos += 1
            if label == 0xF9:
                payload, pos = read_sub_blocks(data, pos)
                if len(payload) >= 4:
                    flags, delay, tindex = struct.unpack("<BHB", payload[:4])
                    pending = {"disposal": (flags >> 2) & 7, "transparent": bool(flags & 1),
                               "delay": delay, "transparent_index": tindex}
                    info["events"].append(("graphic control", f"delay {delay} (x 10 ms), disposal {(flags >> 2) & 7}"))
            elif label == 0xFE:
                payload, pos = read_sub_blocks(data, pos)
                info["events"].append(("comment", payload.decode("latin-1")))
            elif label == 0xFF:
                if pos >= len(data):
                    raise GifError("the file ends inside an extension")
                size = data[pos]
                ident = data[pos + 1:pos + 1 + size]
                pos += 1 + size
                payload, pos = read_sub_blocks(data, pos)
                info["events"].append(("application", f"{ident.decode('latin-1')} ({len(payload)} bytes)"))
            elif label == 0x01:
                if pos >= len(data):
                    raise GifError("the file ends inside an extension")
                size = data[pos]
                pos += 1 + size
                payload, pos = read_sub_blocks(data, pos)
                info["events"].append(("plain text", payload.decode("latin-1")))
            else:
                if pos >= len(data):
                    raise GifError("the file ends inside an extension")
                payload, pos = read_sub_blocks(data, pos)
                info["events"].append((f"extension 0x{label:02x}", f"{len(payload)} bytes"))
            continue
        if marker == 0x2C:
            if pos + 9 > len(data):
                raise GifError("the file ends inside an image descriptor")
            left, top, w, h, flags = struct.unpack("<HHHHB", data[pos:pos + 9])
            pos += 9
            local = b""
            if flags & 0x80:
                n = 3 * (2 << (flags & 7))
                local = data[pos:pos + n]
                if len(local) < n:
                    raise GifError("a local palette is cut short")
                pos += n
            if pos >= len(data):
                raise GifError("the file ends before the picture data")
            min_code = data[pos]
            pos += 1
            lzw, pos = read_sub_blocks(data, pos)
            if len(info["frames"]) >= MAX_FRAMES:
                raise GifError("too many frames")
            if w * h > MAX_PIXELS:
                raise GifError("a frame is larger than the safety limit")
            pixels = lzw_decode(lzw, min_code, w * h)
            info["frames"].append({"left": left, "top": top, "width": w, "height": h,
                                   "interlaced": bool(flags & 0x40), "local_palette": local,
                                   "pixels": pixels, "complete": len(pixels) == w * h, **pending})
            pending = {}
            continue
        raise GifError(f"unknown block type 0x{marker:02x} at offset {pos - 1}")
    return info


def unused_entries(info):
    used = set()
    for frame in info["frames"]:
        if not frame["local_palette"]:
            used.update(frame["pixels"])
    palette = info["global_palette"]
    entries = len(palette) // 3
    if any(not f["local_palette"] for f in info["frames"]):
        return [(i, tuple(palette[i * 3:i * 3 + 3])) for i in range(entries) if i not in used]
    return []


def printable(raw):
    return "".join(chr(b) if 32 <= b < 127 else "." for b in raw)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("image")
    p.add_argument("--delays", action="store_true")
    args = p.parse_args(argv)
    try:
        with open(args.image, "rb") as handle:
            data = handle.read()
        info = parse(data)
    except (OSError, GifError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    print(f"{info['version']}, {info['width']} x {info['height']}, "
          f"global palette {len(info['global_palette']) // 3} entries, {len(info['frames'])} frames")
    for kind, text in info["events"]:
        if kind != "graphic control":
            print(f"{kind}: {text}")
    unused = unused_entries(info)
    if unused:
        black = [e for e in unused if e[1] == (0, 0, 0)]
        shown = [e for e in unused if e[1] != (0, 0, 0)]
        print(f"palette entries that no pixel uses: {len(unused)}")
        for index, rgb in shown:
            print(f"  entry {index:>3}: {rgb[0]:>3} {rgb[1]:>3} {rgb[2]:>3}  {printable(bytes(rgb))}")
        if black:
            print(f"  {len(black)} more entries are 0 0 0, which is common padding")
        if shown:
            print(f"  as text: {printable(b''.join(bytes(rgb) for _, rgb in shown))}")
    delays = [f.get("delay") for f in info["frames"]]
    if delays:
        print(f"delays (x 10 ms): {sorted(set(d for d in delays if d is not None))} across {len(delays)} frames")
    if args.delays and delays and None not in delays:
        bits = "".join(str(d & 1) for d in delays)
        print(f"lowest bit of each delay: {bits}")
        if len(bits) % 8 == 0:
            raw = bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8))
            print(f"  read as bytes: {printable(raw)}")
    for i, f in enumerate(info["frames"]):
        if f["local_palette"] or f["interlaced"] or not f["complete"]:
            print(f"frame {i}: local palette {len(f['local_palette']) // 3}, interlaced {f['interlaced']}, "
                  f"complete {f['complete']}")
    if info.get("no_trailer"):
        print("no GIF trailer byte (0x3B) was found")
    elif info["trailing"]:
        print(f"after the trailer: {len(info['trailing'])} bytes starting at offset {info['trailer_offset'] + 1}")
        print(f"  as text: {printable(info['trailing'][:80])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
