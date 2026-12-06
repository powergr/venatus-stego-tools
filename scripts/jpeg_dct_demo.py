#!/usr/bin/env python3
"""Hide a short message in the DCT coefficients of a baseline JPEG, and read it back.

A teaching tool for the JPEG steganography guide. It follows the idea of JSteg: the least
significant bit of selected quantized AC coefficients carries the message. Differences from
the original JSteg: this script works on the magnitude of each coefficient and keeps its sign,
and it skips every coefficient whose magnitude is 0 or 1. Changing the lowest bit of a magnitude
of 2 or more never changes the size category, so no Huffman symbol changes and the file keeps
its length.

Usage:
    python jpeg_dct_demo.py info photo.jpg
    python jpeg_dct_demo.py embed cover.jpg stego.jpg "message"
    python jpeg_dct_demo.py extract stego.jpg
    python jpeg_dct_demo.py hist photo.jpg

Only baseline Huffman JPEGs without restart markers are supported. That is what Pillow and
most cameras' simple encoders write by default. The message is stored after a 2-byte length.
Exit codes: 0 success, 1 the message does not fit or no message was found, 2 usage or file errors.
This is not a secure or robust steganography tool. It is easy to detect, and any re-encoding
at a different quality destroys the message.
"""
import struct
import sys


class Huff:
    def __init__(self, counts, symbols):
        self.map = {}
        code = 0
        k = 0
        for length in range(1, 17):
            for _ in range(counts[length - 1]):
                self.map[(length, code)] = symbols[k]
                code += 1
                k += 1
            code <<= 1


def parse(data):
    """Split a baseline JPEG into its header, its entropy-coded data, and its tail."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG file")
    pos = 2
    dc, ac, comps, sel = {}, {}, [], {}
    width = height = 0
    scan_start = None
    while pos + 4 <= len(data):
        if data[pos] != 0xFF:
            raise ValueError(f"expected a marker at offset {pos}")
        marker = data[pos + 1]
        length = struct.unpack(">H", data[pos + 2:pos + 4])[0]
        seg = data[pos + 4:pos + 2 + length]
        if marker == 0xC4:
            i = 0
            while i < len(seg):
                tc_th = seg[i]
                counts = list(seg[i + 1:i + 17])
                n = sum(counts)
                syms = list(seg[i + 17:i + 17 + n])
                i += 17 + n
                (ac if tc_th >> 4 else dc)[tc_th & 15] = Huff(counts, syms)
        elif marker == 0xC0:
            height, width = struct.unpack(">HH", seg[1:5])
            comps = [dict(id=seg[6 + 3 * j], h=seg[7 + 3 * j] >> 4, v=seg[7 + 3 * j] & 15)
                     for j in range(seg[5])]
        elif marker in (0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB):
            raise ValueError("only baseline JPEG is supported (progressive or arithmetic found)")
        elif marker == 0xDD:
            raise ValueError("restart markers are not supported")
        elif marker == 0xDA:
            sel = {seg[1 + 2 * j]: (seg[2 + 2 * j] >> 4, seg[2 + 2 * j] & 15) for j in range(seg[0])}
            scan_start = pos + 2 + length
            break
        pos += 2 + length
    if scan_start is None or not comps:
        raise ValueError("no baseline scan found")
    i = scan_start
    raw = bytearray()
    while i < len(data):
        b = data[i]
        if b == 0xFF:
            if i + 1 < len(data) and data[i + 1] == 0x00:
                raw.append(0xFF)
                i += 2
                continue
            break
        raw.append(b)
        i += 1
    return dict(head=data[:scan_start], tail=data[i:], raw=bytes(raw), dc=dc, ac=ac,
                comps=comps, sel=sel, width=width, height=height)


def decode(info):
    """Return the entropy bit list and every nonzero AC coefficient as (bit position, size, value)."""
    bits = [(byte >> (7 - k)) & 1 for byte in info["raw"] for k in range(8)]
    comps, sel = info["comps"], info["sel"]
    hmax = max(c["h"] for c in comps)
    vmax = max(c["v"] for c in comps)
    mcus = -(-info["width"] // (8 * hmax)) * -(-info["height"] // (8 * vmax))
    pos = 0

    def symbol(table):
        nonlocal pos
        code = 0
        for length in range(1, 17):
            code = (code << 1) | bits[pos]
            pos += 1
            found = table.map.get((length, code))
            if found is not None:
                return found
        raise ValueError("bad Huffman code")

    coefs = []
    for _ in range(mcus):
        for c in comps:
            dct, act = sel[c["id"]]
            for _block in range(c["h"] * c["v"]):
                dc_size = symbol(info["dc"][dct])
                pos += dc_size                           # skip the DC difference bits
                k = 1
                while k < 64:
                    s = symbol(info["ac"][act])
                    run, size = s >> 4, s & 15
                    if size == 0:
                        if run == 15:
                            k += 16
                            continue
                        break
                    k += run
                    amp = 0
                    for j in range(size):
                        amp = (amp << 1) | bits[pos + j]
                    value = amp if amp >= (1 << (size - 1)) else amp - (1 << size) + 1
                    coefs.append((pos, size, value))
                    pos += size
                    k += 1
    return bits, coefs


def rebuild(info, bits):
    out = bytearray()
    for i in range(0, len(bits), 8):
        v = 0
        for b in bits[i:i + 8]:
            v = (v << 1) | b
        out.append(v)
        if v == 0xFF:
            out.append(0)
    return info["head"] + bytes(out) + info["tail"]


def usable(coefs):
    return [c for c in coefs if abs(c[2]) >= 2]


def to_bits(data):
    return [(byte >> (7 - i)) & 1 for byte in data for i in range(8)]


def from_bits(bits):
    return bytes(int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits) - 7, 8))


def embed(data, message):
    info = parse(data)
    bits, coefs = decode(info)
    slots = usable(coefs)
    payload = to_bits(len(message).to_bytes(2, "big") + message)
    if len(payload) > len(slots):
        raise OverflowError(f"message needs {len(payload)} bits, the image offers {len(slots)}")
    bits = list(bits)
    for (pos, size, value), b in zip(slots, payload):
        last = pos + size - 1
        bits[last] = b if value > 0 else 1 - b   # negative values store the complement
    return rebuild(info, bits)


def extract(data):
    info = parse(data)
    bits, coefs = decode(info)
    slots = usable(coefs)

    def read(n, start=0):
        out = []
        for pos, size, value in slots[start:start + n]:
            last = bits[pos + size - 1]
            out.append(last if value > 0 else 1 - last)
        return out

    if len(slots) < 16:
        raise LookupError("too few usable coefficients")
    length = int.from_bytes(from_bits(read(16)), "big")
    if (length + 2) * 8 > len(slots):
        raise LookupError(f"the length field says {length} bytes, which cannot fit: no message found")
    return from_bits(read(length * 8, 16))


def histogram(coefs):
    counts = {}
    for _, _, value in coefs:
        if abs(value) <= 9:
            counts[abs(value)] = counts.get(abs(value), 0) + 1
    return counts


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    cmd = argv[1]
    try:
        data = open(argv[2], "rb").read()
        if cmd == "info":
            info = parse(data)
            _, coefs = decode(info)
            slots = usable(coefs)
            print(f"{argv[2]}: {info['width']}x{info['height']}, {len(data)} bytes")
            print(f"  nonzero AC coefficients: {len(coefs)}")
            print(f"  usable (magnitude 2 or more): {len(slots)}")
            print(f"  capacity: {max(0, len(slots) // 8 - 2)} bytes after the 2-byte length")
        elif cmd == "embed" and len(argv) == 5:
            out = embed(data, argv[4].encode("utf-8"))
            with open(argv[3], "wb") as f:
                f.write(out)
            print(f"wrote {argv[3]} ({len(out)} bytes)")
        elif cmd == "extract":
            print(extract(data).decode("utf-8", errors="replace"))
        elif cmd == "hist":
            _, coefs = decode(parse(data))
            counts = histogram(coefs)
            print("magnitude  count")
            for v in range(1, 10):
                print(f"{v:>9} {counts.get(v, 0):>6}")
            for k in range(1, 5):
                a, b = counts.get(2 * k, 0), counts.get(2 * k + 1, 0)
                print(f"pair ({2 * k},{2 * k + 1}) gap {abs(a - b) / max(1, a + b):.3f}")
        else:
            print(__doc__)
            return 2
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except (OverflowError, LookupError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
