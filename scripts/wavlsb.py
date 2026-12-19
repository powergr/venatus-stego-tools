#!/usr/bin/env python3
"""Hide, read and examine data in the low bits of 16-bit WAV samples.

Usage:
    python wavlsb.py info file.wav
    python wavlsb.py embed cover.wav out.wav "message" [--bits 1] [--mode sequential|keyed] [--key N]
    python wavlsb.py extract stego.wav [--bits 1] [--mode sequential|keyed] [--key N]
    python wavlsb.py stats file.wav [--window 0.5]
    python wavlsb.py diff before.wav after.wav

The payload is a 4-byte length followed by the message. Stereo samples are treated as one
interleaved stream. Only 16-bit PCM is read. Standard library only.
"""
import argparse
import array
import math
import random
import struct
import sys
import wave


def fail(message, code=2):
    print(f"error: {message}", file=sys.stderr)
    sys.exit(code)


def read(path):
    try:
        with wave.open(path, "rb") as handle:
            params = handle.getparams()
            if params.sampwidth != 2:
                raise ValueError(f"only 16-bit PCM is supported, this file uses {params.sampwidth * 8} bits")
            data = array.array("h")
            data.frombytes(handle.readframes(params.nframes))
    except (OSError, EOFError, wave.Error, ValueError) as err:
        fail(f"cannot read {path}: {err}")
    if sys.byteorder == "big":
        data.byteswap()
    return params, data


def write(path, params, data):
    out = array.array("h", data)
    if sys.byteorder == "big":
        out.byteswap()
    with wave.open(path, "wb") as handle:
        handle.setnchannels(params.nchannels)
        handle.setsampwidth(2)
        handle.setframerate(params.framerate)
        handle.writeframes(out.tobytes())


def capacity(n_samples, bits):
    return max(0, n_samples * bits // 8 - 4)


def positions(n_samples, count, mode, key):
    if mode == "sequential":
        return range(count)
    return random.Random(key).sample(range(n_samples), count)


def embed(samples, message, bits=1, mode="sequential", key=0):
    if not 1 <= bits <= 4:
        raise ValueError("bits must be between 1 and 4")
    payload = struct.pack(">I", len(message)) + message
    stream = [(byte >> (7 - i)) & 1 for byte in payload for i in range(8)]
    stream += [0] * (-len(stream) % bits)
    need = len(stream) // bits
    if need > len(samples):
        raise ValueError(f"the message is {len(message)} bytes and this file holds {capacity(len(samples), bits)}")
    out = array.array("h", samples)
    mask = (1 << bits) - 1
    for n, pos in enumerate(positions(len(samples), need, mode, key)):
        chunk = 0
        for bit in stream[n * bits:(n + 1) * bits]:
            chunk = chunk << 1 | bit
        out[pos] = (out[pos] & ~mask) | chunk
    return out


def extract(samples, bits=1, mode="sequential", key=0):
    if not 1 <= bits <= 4:
        raise ValueError("bits must be between 1 and 4")

    def read_bytes(count):
        need = -(-count * 8 // bits)
        if need > len(samples):
            raise ValueError("the length field points past the end of the file")
        mask = (1 << bits) - 1
        stream = []
        for pos in positions(len(samples), need, mode, key):
            value = samples[pos] & mask
            stream.extend((value >> s) & 1 for s in range(bits - 1, -1, -1))
        return bytes(int("".join(map(str, stream[i:i + 8])), 2) for i in range(0, count * 8, 8))

    (length,) = struct.unpack(">I", read_bytes(4))
    if length > capacity(len(samples), bits):
        raise ValueError(f"the length field says {length} bytes, which cannot fit; wrong settings or no message")
    return read_bytes(4 + length)[4:]


def window_stats(samples, size):
    """For each block: start index, peak, share of samples whose lowest bit is 1."""
    rows = []
    for start in range(0, len(samples), size):
        block = samples[start:start + size]
        if len(block) < size // 2:
            break
        peak = max(abs(v) for v in block)
        ones = sum(v & 1 for v in block) / len(block)
        rows.append((start, peak, ones))
    return rows


def compare(a, b):
    if len(a) != len(b):
        raise ValueError(f"the files have {len(a)} and {len(b)} samples")
    changed, largest, noise, signal = 0, 0, 0, 0
    for x, y in zip(a, b):
        d = y - x
        if d:
            changed += 1
            largest = max(largest, abs(d))
            noise += d * d
        signal += x * x
    snr = 10 * math.log10(signal / noise) if noise and signal else None
    return changed, largest, snr


def cmd_info(args):
    params, data = read(args.file)
    seconds = params.nframes / params.framerate
    print(f"{params.framerate} Hz, {params.nchannels} channel(s), 16-bit, {seconds:.2f} s, {len(data)} samples")
    for bits in (1, 2, 4):
        print(f"{bits} bit(s) per sample: {capacity(len(data), bits)} bytes "
              f"({params.framerate * params.nchannels * bits / 8:.0f} bytes per second)")


def cmd_embed(args):
    params, data = read(args.cover)
    message = args.message.encode("utf-8")
    try:
        out = embed(data, message, args.bits, args.mode, args.key)
    except ValueError as err:
        fail(str(err))
    write(args.out, params, out)
    changed, largest, _ = compare(data, out)
    print(f"wrote {args.out}: {len(message)} bytes, {changed} samples changed, largest change {largest}")


def cmd_extract(args):
    _, data = read(args.file)
    try:
        print(extract(data, args.bits, args.mode, args.key).decode("utf-8", errors="replace"))
    except ValueError as err:
        fail(str(err), 1)


def cmd_stats(args):
    params, data = read(args.file)
    size = int(args.window * params.framerate) * params.nchannels
    if size < 1:
        fail("the window is too small")
    print(f"{'from':>6} {'to':>6} {'peak':>6} {'low bit = 1':>12}")
    for start, peak, ones in window_stats(data, size):
        rate = params.framerate * params.nchannels
        note = "  silent" if peak == 0 else "  near silent, low bits set" if peak <= 15 else ""
        print(f"{start / rate:6.2f} {min(start + size, len(data)) / rate:6.2f} {peak:6d} {ones:12.3f}{note}")


def cmd_diff(args):
    _, a = read(args.before)
    _, b = read(args.after)
    try:
        changed, largest, snr = compare(a, b)
    except ValueError as err:
        fail(str(err))
    if not changed:
        print("identical samples")
        return
    ratio = f"{snr:.1f} dB" if snr is not None else "not defined (the first file is silent)"
    print(f"{changed} of {len(a)} samples differ, largest change {largest}, signal to change ratio {ratio}")


def build_parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)

    def common(s):
        s.add_argument("--bits", type=int, default=1, choices=(1, 2, 3, 4))
        s.add_argument("--mode", choices=("sequential", "keyed"), default="sequential")
        s.add_argument("--key", type=int, default=0)

    s = sub.add_parser("info"); s.add_argument("file"); s.set_defaults(func=cmd_info)
    s = sub.add_parser("embed"); s.add_argument("cover"); s.add_argument("out"); s.add_argument("message"); common(s)
    s.set_defaults(func=cmd_embed)
    s = sub.add_parser("extract"); s.add_argument("file"); common(s); s.set_defaults(func=cmd_extract)
    s = sub.add_parser("stats"); s.add_argument("file"); s.add_argument("--window", type=float, default=0.5)
    s.set_defaults(func=cmd_stats)
    s = sub.add_parser("diff"); s.add_argument("before"); s.add_argument("after"); s.set_defaults(func=cmd_diff)
    return p


if __name__ == "__main__":
    args = build_parser().parse_args()
    args.func(args)
