#!/usr/bin/env python3
"""List the chunks of a PNG file, check every CRC, and decode the standard ones.

Usage:
    python pngchunks.py image.png [--filters] [--quiet]

For each chunk the script prints the offset, the type, the data length, whether the CRC is
right, and a short description. It then checks the order rules from the PNG specification
(IHDR first, IEND last, PLTE before IDAT, IDAT chunks together) and reports any bytes after IEND.

  --filters  decompress the image data and count the filter type of each row (not interlaced only)
  --quiet    print only problems

Exit status: 0 when the file is well formed, 1 when a CRC or structure problem was found,
2 when the file cannot be read. Standard library only. The script never writes anything.
Chunk names that it does not know are marked as such. That does not mean they are bad.
"""
import argparse
import struct
import sys
import zlib

SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_INFLATE = 64 * 1024 * 1024

DESCRIPTIONS = {
    "IHDR": "image header", "PLTE": "palette", "IDAT": "image data", "IEND": "end of image",
    "tRNS": "transparency", "cHRM": "chromaticities", "gAMA": "gamma", "iCCP": "ICC colour profile",
    "sBIT": "significant bits", "sRGB": "sRGB rendering intent", "cICP": "coding-independent code points",
    "mDCV": "mastering display colour volume", "cLLI": "content light level", "bKGD": "background colour",
    "hIST": "palette histogram", "pHYs": "pixel dimensions", "sPLT": "suggested palette",
    "eXIf": "Exif data", "tIME": "last modification time", "tEXt": "text", "zTXt": "compressed text",
    "iTXt": "international text", "acTL": "animation control", "fcTL": "frame control", "fdAT": "frame data",
}
COLOR_TYPES = {0: "greyscale", 2: "RGB", 3: "palette", 4: "greyscale with alpha", 6: "RGB with alpha"}
UNITS = {0: "unknown unit", 1: "per metre"}


class PngError(Exception):
    pass


def parse(data):
    """Return (chunks, end_offset). Each chunk is a dict. Stops after IEND or at the first broken chunk."""
    if data[:8] != SIGNATURE:
        raise PngError("not a PNG file: the 8-byte signature is wrong")
    chunks, pos = [], 8
    while pos < len(data):
        if pos + 12 > len(data):
            chunks.append({"offset": pos, "type": None, "error": f"{len(data) - pos} bytes left, too few for a chunk"})
            break
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        end = pos + 12 + length
        if length > 0x7FFFFFFF or end > len(data):
            chunks.append({"offset": pos, "type": kind.decode("latin-1"), "length": length,
                           "error": "the length runs past the end of the file"})
            break
        body = data[pos + 8:pos + 8 + length]
        (stored,) = struct.unpack(">I", data[pos + 8 + length:end])
        computed = zlib.crc32(kind + body) & 0xFFFFFFFF
        chunks.append({"offset": pos, "type": kind.decode("latin-1"), "length": length, "data": body,
                       "crc_ok": stored == computed, "stored": stored, "computed": computed})
        pos = end
        if kind == b"IEND":
            break
    return chunks, pos


def describe(chunk):
    kind, body = chunk["type"], chunk.get("data", b"")
    try:
        if kind == "IHDR" and len(body) == 13:
            w, h, depth, ctype, comp, filt, inter = struct.unpack(">IIBBBBB", body)
            return (f"{w} x {h}, {depth}-bit {COLOR_TYPES.get(ctype, 'colour type ' + str(ctype))}, "
                    f"{'interlaced' if inter else 'not interlaced'}")
        if kind == "gAMA" and len(body) == 4:
            return f"gamma {struct.unpack('>I', body)[0] / 100000:.5f}"
        if kind == "sRGB" and len(body) == 1:
            return f"rendering intent {body[0]}"
        if kind == "pHYs" and len(body) == 9:
            x, y, unit = struct.unpack(">IIB", body)
            return f"{x} x {y} {UNITS.get(unit, 'unit ' + str(unit))}"
        if kind == "tIME" and len(body) == 7:
            y, mo, d, h, mi, s = struct.unpack(">HBBBBB", body)
            return f"{y:04d}-{mo:02d}-{d:02d} {h:02d}:{mi:02d}:{s:02d}"
        if kind == "tEXt" and b"\x00" in body:
            key, _, text = body.partition(b"\x00")
            return f"{key.decode('latin-1')} = {clean(text.decode('latin-1'))}"
        if kind == "zTXt" and b"\x00" in body:
            key, _, rest = body.partition(b"\x00")
            text = inflate(rest[1:])
            return f"{key.decode('latin-1')} = {clean(text.decode('utf-8', 'replace'))} (compressed)"
        if kind == "iTXt" and b"\x00" in body:
            key, _, rest = body.partition(b"\x00")
            flag, method = rest[0], rest[1]
            lang, _, rest2 = rest[2:].partition(b"\x00")
            _, _, text = rest2.partition(b"\x00")
            if flag:
                text = inflate(text)
            return f"{key.decode('utf-8', 'replace')} [{lang.decode('ascii', 'replace')}] = {clean(text.decode('utf-8', 'replace'))}"
    except (struct.error, zlib.error, IndexError, PngError) as err:
        return f"could not decode ({err})"
    return DESCRIPTIONS.get(kind, "not in the list of chunks this tool knows")


def clean(text, width=60):
    text = "".join(ch if ch.isprintable() else "?" for ch in text)
    return text if len(text) <= width else text[:width] + "..."


def inflate(data):
    d = zlib.decompressobj()
    out = d.decompress(data, MAX_INFLATE)
    if d.unconsumed_tail:
        raise PngError("the compressed data is larger than the safety limit")
    return out


def check_order(chunks):
    problems, kinds = [], [c["type"] for c in chunks if c.get("type")]
    if not kinds or kinds[0] != "IHDR":
        problems.append("the first chunk is not IHDR")
    if kinds.count("IHDR") > 1:
        problems.append("more than one IHDR")
    if "IEND" not in kinds:
        problems.append("no IEND chunk")
    elif kinds[-1] != "IEND":
        problems.append("IEND is not the last chunk")
    if "IDAT" not in kinds:
        problems.append("no IDAT chunk")
    else:
        first = kinds.index("IDAT")
        last = len(kinds) - 1 - kinds[::-1].index("IDAT")
        if any(k != "IDAT" for k in kinds[first:last + 1]):
            problems.append("IDAT chunks are not consecutive")
        if "PLTE" in kinds and kinds.index("PLTE") > first:
            problems.append("PLTE comes after IDAT")
    return problems


def filter_counts(chunks):
    ihdr = next((c for c in chunks if c["type"] == "IHDR"), None)
    if ihdr is None or len(ihdr.get("data", b"")) != 13:
        raise PngError("no usable IHDR")
    w, h, depth, ctype, _, _, inter = struct.unpack(">IIBBBBB", ihdr["data"])
    if inter:
        raise PngError("row filters are listed for non-interlaced images only")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ctype)
    if channels is None:
        raise PngError("unknown colour type")
    stride = 1 + (w * channels * depth + 7) // 8
    raw = inflate(b"".join(c["data"] for c in chunks if c["type"] == "IDAT"))
    if len(raw) != stride * h:
        raise PngError(f"the image data is {len(raw)} bytes and {stride * h} were expected")
    counts = [0] * 5
    for y in range(h):
        kind = raw[y * stride]
        if kind > 4:
            raise PngError(f"row {y} has an invalid filter type {kind}")
        counts[kind] += 1
    return counts


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("image")
    p.add_argument("--filters", action="store_true")
    p.add_argument("--quiet", action="store_true")
    args = p.parse_args(argv)
    try:
        with open(args.image, "rb") as handle:
            data = handle.read()
        chunks, end = parse(data)
    except (OSError, PngError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    bad = 0
    for c in chunks:
        if c.get("error"):
            bad += 1
            print(f"{c['offset']:>7}  {c['type'] or '----'}  ERROR: {c['error']}")
            continue
        status = "ok" if c["crc_ok"] else f"BAD (stored {c['stored']:08x}, computed {c['computed']:08x})"
        bad += 0 if c["crc_ok"] else 1
        if not args.quiet or not c["crc_ok"]:
            print(f"{c['offset']:>7}  {c['type']}  {c['length']:>6} bytes  CRC {status}  {describe(c)}")
    for problem in check_order(chunks):
        bad += 1
        print(f"structure: {problem}")
    if end < len(data):
        print(f"after the last chunk: {len(data) - end} bytes starting at offset {end}")
    if args.filters:
        try:
            counts = filter_counts(chunks)
            print("row filters: " + ", ".join(f"type {i}: {n}" for i, n in enumerate(counts)))
        except (PngError, zlib.error) as err:
            print(f"filters: {err}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
