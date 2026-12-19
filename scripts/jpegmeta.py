#!/usr/bin/env python3
"""List the metadata segments of a JPEG and show the text in each.

Usage:
    python jpegmeta.py photo.jpg
    python jpegmeta.py photo.jpg --thumbnail thumb.jpg

Reads EXIF (including the embedded thumbnail), XMP, IPTC, ICC profile text and comments, and
reports bytes after the end-of-image marker. Read only. Standard library only. It covers the
common layouts, not every vendor extension. Use ExifTool for a fuller view.
"""
import argparse
import re
import struct
import sys

SOI, EOI, SOS = 0xD8, 0xD9, 0xDA
STANDALONE = {0x01, *range(0xD0, 0xD8)}
TIFF_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8}
EXIF_TEXT = {0x010E: "ImageDescription", 0x010F: "Make", 0x0110: "Model", 0x0131: "Software",
             0x0132: "ModifyDate", 0x013B: "Artist", 0x8298: "Copyright"}
IPTC_NAMES = {5: "ObjectName", 25: "Keywords", 55: "DateCreated", 80: "By-line", 90: "City",
              105: "Headline", 116: "Copyright", 120: "Caption"}
XMP_HEADER = b"http://ns.adobe.com/xap/1.0/\x00"


def segments(data):
    """Yield (marker, offset, payload). Stops at the start of the image data."""
    if data[:2] != bytes([0xFF, SOI]):
        raise ValueError("not a JPEG file")
    i = 2
    while i + 1 < len(data):
        if data[i] != 0xFF:
            raise ValueError(f"expected a marker at offset {i}")
        marker = data[i + 1]
        if marker == 0xFF:
            i += 1
            continue
        if marker in STANDALONE:
            i += 2
            continue
        if marker == EOI:
            return
        if i + 4 > len(data):
            raise ValueError("truncated segment")
        (length,) = struct.unpack_from(">H", data, i + 2)
        if length < 2 or i + 2 + length > len(data):
            raise ValueError(f"segment at offset {i} has a bad length")
        yield marker, i, data[i + 4:i + 2 + length]
        if marker == SOS:
            return
        i += 2 + length


def end_of_image(data):
    """Offset just past the end marker of the main picture, or None."""
    i = 2
    in_scan = False
    while i + 1 < len(data):
        if data[i] != 0xFF:
            if not in_scan:
                return None
            i += 1
            continue
        marker = data[i + 1]
        if marker == EOI:
            return i + 2
        if marker == 0xFF:
            i += 1
        elif marker == 0x00 or marker in STANDALONE:
            i += 2
        else:
            if i + 4 > len(data):
                return None
            i += 2 + struct.unpack_from(">H", data, i + 2)[0]
            in_scan = in_scan or marker == SOS
    return None


def parse_exif(tiff):
    """Return (text tags, thumbnail bytes or None) from the TIFF block of an EXIF segment."""
    if tiff[:2] not in (b"II", b"MM"):
        raise ValueError("bad TIFF header")
    e = "<" if tiff[:2] == b"II" else ">"
    tags, thumb, seen = {}, {}, set()
    (offset,) = struct.unpack_from(e + "I", tiff, 4)
    for index in range(2):  # IFD0, then IFD1
        if not offset or offset in seen or offset + 2 > len(tiff):
            break
        seen.add(offset)
        (count,) = struct.unpack_from(e + "H", tiff, offset)
        if offset + 2 + 12 * count + 4 > len(tiff):
            break
        for n in range(count):
            at = offset + 2 + 12 * n
            tag, kind, number = struct.unpack_from(e + "HHI", tiff, at)
            size = TIFF_SIZES.get(kind, 1) * number
            start = at + 8 if size <= 4 else struct.unpack_from(e + "I", tiff, at + 8)[0]
            raw = tiff[start:start + size]
            if index == 0 and tag in EXIF_TEXT and kind == 2:
                tags[EXIF_TEXT[tag]] = raw.split(b"\x00")[0].decode("utf-8", "replace")
            elif index == 1 and tag in (0x0201, 0x0202) and kind in (3, 4):
                thumb[tag] = struct.unpack_from(e + ("H" if kind == 3 else "I"), tiff, at + 8)[0]
        (offset,) = struct.unpack_from(e + "I", tiff, offset + 2 + 12 * count)
    picture = None
    if 0x0201 in thumb and 0x0202 in thumb:
        picture = tiff[thumb[0x0201]:thumb[0x0201] + thumb[0x0202]] or None
    return tags, picture


def parse_xmp(packet):
    """Pull readable values out of an XMP packet with plain text matching, not a full XML parser."""
    text = packet.decode("utf-8", "replace")
    found = [f"{m[0]} = {m[1]}" for m in re.findall(r'\s((?!xmlns|rdf:|xml:|x:)\w+:\w+)="([^"]*)"', text)]
    found += [f"{m[0]} = {m[1].strip()}" for m in re.findall(
        r"<(\w+:\w+)[^>]*>\s*<rdf:(?:Alt|Seq|Bag)>\s*<rdf:li[^>]*>([^<]*)</rdf:li>", text)]
    return found


def parse_iptc(payload):
    found = []
    i = payload.find(b"8BIM\x04\x04")
    if i < 0:
        return found
    name_len = payload[i + 6]
    i += 6 + 1 + name_len + (1 if (name_len + 1) % 2 else 0)
    (size,) = struct.unpack_from(">I", payload, i)
    block = payload[i + 4:i + 4 + size]
    at = 0
    while at + 5 <= len(block) and block[at] == 0x1C:
        record, number = block[at + 1], block[at + 2]
        (length,) = struct.unpack_from(">H", block, at + 3)
        value = block[at + 5:at + 5 + length]
        if record == 2 and number in IPTC_NAMES:
            found.append(f"{IPTC_NAMES[number]} = {value.decode('utf-8', 'replace')}")
        at += 5 + length
    return found


def parse_icc(profile):
    found = []
    if len(profile) < 132:
        return found
    (count,) = struct.unpack_from(">I", profile, 128)
    for n in range(min(count, 100)):
        if 132 + 12 * (n + 1) > len(profile):
            break
        sig, offset, size = struct.unpack_from(">4sII", profile, 132 + 12 * n)
        if sig not in (b"desc", b"cprt"):
            continue
        body = profile[offset:offset + size]
        name = "Description" if sig == b"desc" else "Copyright"
        if body[:4] == b"mluc" and len(body) >= 28:
            length, start = struct.unpack_from(">II", body, 20)
            found.append(f"{name} = {body[start:start + length].decode('utf-16-be', 'replace').rstrip()}")
        elif body[:4] == b"desc" and len(body) >= 12:
            (length,) = struct.unpack_from(">I", body, 8)
            found.append(f"{name} = {body[12:12 + length].split(bytes(1))[0].decode('latin-1')}")
        elif body[:4] == b"text":
            found.append(f"{name} = {body[8:].split(bytes(1))[0].decode('latin-1')}")
    return found


def inspect(data):
    rows, thumbnail, icc_parts = [], None, {}
    for marker, offset, payload in segments(data):
        name = f"APP{marker - 0xE0}" if 0xE0 <= marker <= 0xEF else {0xFE: "COM"}.get(marker)
        if name is None:
            continue
        kind, values = "other", []
        if marker == 0xE0 and payload.startswith(b"JFIF\x00"):
            kind = "JFIF"
        elif marker == 0xE1 and payload.startswith(b"Exif\x00\x00"):
            kind = "EXIF"
            try:
                tags, thumbnail = parse_exif(payload[6:])
                values = [f"{k} = {v}" for k, v in tags.items()]
                if thumbnail:
                    values.append(f"embedded thumbnail, {len(thumbnail)} bytes")
            except (ValueError, struct.error) as err:
                values = [f"unreadable: {err}"]
        elif marker == 0xE1 and payload.startswith(XMP_HEADER):
            kind, values = "XMP", parse_xmp(payload[len(XMP_HEADER):])
        elif marker == 0xE2 and payload.startswith(b"ICC_PROFILE\x00") and len(payload) >= 14:
            kind = "ICC"
            icc_parts[payload[12]] = payload[14:]
            if len(icc_parts) == payload[13]:
                values = parse_icc(b"".join(icc_parts[k] for k in sorted(icc_parts)))
        elif marker == 0xED and payload.startswith(b"Photoshop 3.0\x00"):
            kind = "IPTC"
            try:
                values = parse_iptc(payload)
            except (IndexError, struct.error) as err:
                values = [f"unreadable: {err}"]
        elif marker == 0xFE:
            kind, values = "Comment", [payload.decode("utf-8", "replace").rstrip("\x00")]
        rows.append({"name": name, "offset": offset, "size": len(payload) + 4, "kind": kind, "values": values})
    end = end_of_image(data)
    return rows, thumbnail, (len(data) - end if end else None)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file")
    p.add_argument("--thumbnail", help="save the embedded thumbnail to this file")
    args = p.parse_args(argv)
    try:
        with open(args.file, "rb") as handle:
            data = handle.read()
        rows, thumbnail, trailing = inspect(data)
    except (OSError, ValueError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    print(f"{'offset':>7} {'bytes':>6}  marker  kind")
    for row in rows:
        print(f"{row['offset']:7d} {row['size']:6d}  {row['name']:<6}  {row['kind']}")
        for value in row["values"]:
            print(f"{'':23}{''.join(c if c.isprintable() else '?' for c in value)}")
    if trailing is None:
        print("no end-of-image marker found")
    elif trailing:
        print(f"bytes after end of image: {trailing}")
    if args.thumbnail:
        if not thumbnail:
            print("no thumbnail to save")
        else:
            with open(args.thumbnail, "wb") as handle:
                handle.write(thumbnail)
            print(f"thumbnail saved to {args.thumbnail}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
