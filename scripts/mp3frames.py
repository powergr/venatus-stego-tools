"""List the places in an MP3 file where data can sit: tags, frame header bits, gaps and side information.

    python mp3frames.py song.mp3                  summary of tags, frames and leftover bytes
    python mp3frames.py song.mp3 --bits private   read one header bit from every frame as text
    python mp3frames.py song.mp3 --compare b.mp3  count how many frame fields differ between two files

Reads MPEG-1, MPEG-2 and MPEG-2.5 Layer III only. It cannot extract MP3Stego messages, and
no number it prints proves that a file does or does not hide one.
"""
import argparse
import struct
import sys

BITRATES = {1: (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
            2: (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160)}
RATES = {3: (44100, 48000, 32000), 2: (22050, 24000, 16000), 0: (11025, 12000, 8000)}
HEADER_BITS = {"private": (2, 0x01), "copyright": (3, 0x08), "original": (3, 0x04)}


def synchsafe(data):
    """Read an ID3v2 size field, which uses seven bits of each byte."""
    value = 0
    for byte in data:
        value = value << 7 | byte & 0x7F
    return value


def decode_text(data, encoding):
    codec = {0: "latin-1", 1: "utf-16", 2: "utf-16-be", 3: "utf-8"}.get(encoding, "latin-1")
    text = data.decode(codec, "replace")
    return " | ".join(part.lstrip("\ufeff") for part in text.split("\x00") if part.strip("\ufeff"))


def printable(text, limit=60):
    """Make untrusted text safe to print on one line."""
    clean = "".join(ch if ch.isprintable() else "." for ch in text)
    return clean if len(clean) <= limit else clean[:limit] + "..."


def describe_frame(name, body):
    """Return a short readable form of one ID3v2 frame."""
    if not body:
        return ""
    if name in ("COMM", "USLT") and len(body) > 4:
        return decode_text(body[4:], body[0])
    if name.startswith("T"):
        return decode_text(body[1:], body[0])
    return f"{len(body)} bytes of binary data"


def read_id3v2(data, start=0):
    """Return the tag that starts at `start`, or None. Frames are listed for versions 2.3 and 2.4."""
    head = data[start:start + 10]
    if len(head) < 10 or head[:3] != b"ID3" or head[3] == 0xFF or any(b & 0x80 for b in head[6:10]):
        return None
    major, flags, size = head[3], head[5], synchsafe(head[6:10])
    total = 10 + size + (10 if flags & 0x10 else 0)
    body = data[start + 10:start + 10 + size]
    frames, at, padding = [], 0, b""
    if major in (3, 4) and not flags & 0x80:  # unsynchronised tags are not unpacked
        if flags & 0x40 and len(body) >= 4:  # skip the extended header
            at = synchsafe(body[:4]) if major == 4 else 4 + struct.unpack(">I", body[:4])[0]
        while at + 10 <= len(body):
            name = body[at:at + 4]
            if not (name.isalnum() and name.isupper()):
                break
            length = synchsafe(body[at + 4:at + 8]) if major == 4 else struct.unpack(">I", body[at + 4:at + 8])[0]
            if at + 10 + length > len(body):
                break
            frames.append((name.decode(), body[at + 10:at + 10 + length]))
            at += 10 + length
        padding = body[at:]
    return {"version": f"2.{major}", "offset": start, "size": total, "frames": frames, "padding": padding}


def parse_header(data, at):
    """Decode the four-byte frame header at `at`, or return None."""
    if at + 4 > len(data) or data[at] != 0xFF or data[at + 1] & 0xE0 != 0xE0:
        return None
    version, layer = data[at + 1] >> 3 & 3, data[at + 1] >> 1 & 3
    br_index, sr_index = data[at + 2] >> 4, data[at + 2] >> 2 & 3
    if version == 1 or layer != 1 or br_index in (0, 15) or sr_index == 3:
        return None
    mpeg1 = version == 3
    bitrate = BITRATES[1 if mpeg1 else 2][br_index]
    rate = RATES[version][sr_index]
    channels = 1 if data[at + 3] >> 6 == 3 else 2
    length = (144 if mpeg1 else 72) * bitrate * 1000 // rate + (data[at + 2] >> 1 & 1)
    side = (17 if channels == 1 else 32) if mpeg1 else (9 if channels == 1 else 17)
    crc = 0 if data[at + 1] & 1 else 2
    return {"offset": at, "length": length, "bitrate": bitrate, "rate": rate, "channels": channels,
            "mpeg1": mpeg1, "side_start": at + 4 + crc, "side_size": side,
            "key": (version, sr_index)}


def part2_3_lengths(data, frame):
    """Read part2_3_length for every granule and channel of one frame."""
    side = data[frame["side_start"]:frame["side_start"] + frame["side_size"]]
    if len(side) < frame["side_size"]:
        return []
    bits, total = int.from_bytes(side, "big"), len(side) * 8
    nch = frame["channels"]
    if frame["mpeg1"]:
        at = 9 + (5 if nch == 1 else 3) + 4 * nch
        count, step = 2 * nch, 59
    else:
        at = 8 + (1 if nch == 1 else 2)
        count, step = nch, 63
    return [bits >> (total - at - i * step - 12) & 0xFFF for i in range(count)]


def find_frames(data, start, end):
    """Return the frames between `start` and `end`, and the byte ranges that are not frames."""
    frames, gaps, at, gap_from = [], [], start, start
    while at + 4 <= end:
        frame = parse_header(data, at)
        if frame:
            after = at + frame["length"]
            follower = parse_header(data, after)
            # A real frame is followed by a matching header, or it ends the data.
            if after == end or (follower and follower["key"] == frame["key"] and after < end) \
                    or (frames and after <= end and gap_from == at):
                if at > gap_from:
                    gaps.append((gap_from, at))
                frames.append(frame)
                at = gap_from = after
                continue
        at += 1
    if end > gap_from:
        gaps.append((gap_from, end))
    return frames, gaps


def parse(data):
    """Split a whole file into tags, frames and leftover bytes."""
    start, tags = 0, []
    while True:
        tag = read_id3v2(data, start)
        if not tag:
            break
        tags.append(tag)
        start += tag["size"]
    end, id3v1 = len(data), None
    if end - start >= 128 and data[-128:-125] == b"TAG":
        id3v1, end = data[-128:], end - 128
    frames, gaps = find_frames(data, start, end)
    info = None
    if frames:
        first = frames[0]
        at = first["side_start"] + first["side_size"]
        if data[at:at + 4] in (b"Xing", b"Info"):
            info = data[at:at + 4].decode()
    return {"tags": tags, "id3v1": id3v1, "frames": frames, "gaps": gaps, "info": info}


def header_bits(data, frames, name):
    """Collect one header bit from every frame and pack it into bytes, first frame as the high bit."""
    offset, mask = HEADER_BITS[name]
    bits = [1 if data[f["offset"] + offset] & mask else 0 for f in frames]
    packed = bytes(sum(bit << (7 - i) for i, bit in enumerate(bits[n:n + 8])) for n in range(0, len(bits) - 7, 8))
    return bits, packed


def audio_lengths(data, parsed):
    """All part2_3_length values, leaving out the Xing or Info frame."""
    frames = parsed["frames"][1:] if parsed["info"] else parsed["frames"]
    return [value for frame in frames for value in part2_3_lengths(data, frame)]


def spread(values):
    """Return the standard deviation and the mean change from one value to the next."""
    if len(values) < 2:
        return 0.0, 0.0
    mean = sum(values) / len(values)
    deviation = (sum((v - mean) ** 2 for v in values) / len(values)) ** 0.5
    step = sum(abs(a - b) for a, b in zip(values, values[1:])) / (len(values) - 1)
    return deviation, step


def report(data, parsed, out=print):
    for tag in parsed["tags"]:
        out(f"ID3v{tag['version']} tag at offset {tag['offset']}, {tag['size']} bytes")
        for name, body in tag["frames"]:
            out(f"  {name}  {printable(describe_frame(name, body))}")
        used = tag["padding"].strip(b"\x00")
        if tag["padding"]:
            note = f"NOT all zero: {printable(used.decode('latin-1'))}" if used else "all zero"
            out(f"  padding: {len(tag['padding'])} bytes, {note}")
    frames = parsed["frames"]
    if frames:
        rates = sorted({f["bitrate"] for f in frames})
        out(f"{len(frames)} frames from offset {frames[0]['offset']}, {rates[0]}"
            + (f" to {rates[-1]}" if len(rates) > 1 else "") + f" kbit/s, {frames[0]['rate']} Hz, "
            + ("mono" if frames[0]["channels"] == 1 else "stereo"))
        out(f"Xing/Info frame: {parsed['info'] or 'none'}")
        counts = {name: sum(header_bits(data, frames, name)[0]) for name in HEADER_BITS}
        out("header bits set: " + ", ".join(f"{name} {n}" for name, n in counts.items()))
        lengths = audio_lengths(data, parsed)
        if lengths:
            odd = sum(v & 1 for v in lengths)
            deviation, step = spread(lengths)
            out(f"part2_3_length: {len(lengths)} values, {lengths.count(0)} zero, {100 * odd / len(lengths):.1f}% odd, "
                f"standard deviation {deviation:.0f}, mean step {step:.0f}")
    else:
        out("no Layer III frames found")
    for first, last in parsed["gaps"]:
        chunk = data[first:last]
        out(f"{last - first} bytes outside any frame or tag at offset {first}: {printable(chunk.decode('latin-1'))}")
    if parsed["id3v1"]:
        tag = parsed["id3v1"]
        fields = (("title", 3, 33), ("artist", 33, 63), ("album", 63, 93), ("comment", 97, 127))
        out("ID3v1 tag in the last 128 bytes")
        for label, first, last in fields:
            text = tag[first:last].split(b"\x00")[0].decode("latin-1").strip()
            if text:
                out(f"  {label}  {printable(text)}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file")
    parser.add_argument("--bits", choices=sorted(HEADER_BITS), help="print one header bit per frame as text")
    parser.add_argument("--compare", metavar="OTHER", help="compare frame fields with another MP3")
    args = parser.parse_args(argv)
    try:
        with open(args.file, "rb") as f:
            data = f.read()
        parsed = parse(data)
        if args.bits:
            _, packed = header_bits(data, parsed["frames"], args.bits)
            print(printable(packed.rstrip(b"\x00").decode("latin-1"), 500))
        elif args.compare:
            with open(args.compare, "rb") as f:
                other = f.read()
            a, b = audio_lengths(data, parsed), audio_lengths(other, parse(other))
            differ = sum(x != y for x, y in zip(a, b))
            print(f"file sizes: {len(data)} and {len(other)}")
            print(f"part2_3_length values: {len(a)} and {len(b)}, {differ} differ")
        else:
            report(data, parsed)
    except OSError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
