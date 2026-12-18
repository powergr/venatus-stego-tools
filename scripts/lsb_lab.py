#!/usr/bin/env python3
"""A small lab for least-significant-bit (LSB) steganography in PNG pictures.

Usage:
    python lsb_lab.py capacity image.png
    python lsb_lab.py embed cover.png "message" stego.png [--mode sequential|keyed] [--method replace|match] [--key N]
    python lsb_lab.py extract stego.png [--mode sequential|keyed] [--key N]
    python lsb_lab.py detect image.png
    python lsb_lab.py scan image.png [--window 20000]

Each colour value carries one bit, in row order (R, G, B for each pixel).
The payload is stored as a 4-byte length followed by the message bytes.

  replace  overwrite the lowest bit with the message bit
  match    when the bit differs, add or subtract 1 at random (LSB matching)
  keyed    visit the values in an order shuffled by a number (the key)

The detect command runs the chi-square test on pairs of values (Westfeld and Pfitzmann).
A score near 1.0 means the counts of 2k and 2k+1 are suspiciously equal, as they are
after replacement. It is a weak signal on small messages and on matching, and it is not proof.
Needs Pillow and NumPy.
"""
import argparse
import math
import struct
import sys

import numpy as np
from PIL import Image


def fail(message, code=2):
    print(f"error: {message}", file=sys.stderr)
    sys.exit(code)


def load_values(path):
    try:
        img = Image.open(path)
        img.load()
    except (OSError, ValueError) as err:
        fail(f"cannot open {path}: {err}")
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    arr = np.asarray(img)
    return arr, arr.reshape(-1).copy()


def save_values(values, shape, path):
    if not path.lower().endswith(".png"):
        fail("write the stego picture as a .png file, because a lossy format destroys the bits")
    Image.fromarray(values.reshape(shape)).save(path)


def capacity_bytes(n_values):
    """Whole bytes that fit, after the 4-byte length header."""
    return max(0, n_values // 8 - 4)


def order(n_values, n_bits, mode, key):
    if mode == "sequential":
        return np.arange(n_bits)
    if mode == "keyed":
        return np.random.default_rng(key).permutation(n_values)[:n_bits]
    raise ValueError(f"unknown mode {mode!r}")


def embed_bits(values, bits, mode="sequential", method="replace", key=0):
    """Return a copy of values with the bits written. The rng for matching is seeded by the key."""
    if len(bits) > len(values):
        raise ValueError("the message does not fit in this picture")
    out = values.copy()
    pos = order(len(values), len(bits), mode, key)
    bits = np.asarray(bits, dtype=np.uint8)
    if method == "replace":
        out[pos] = (out[pos] & 0xFE) | bits
    elif method == "match":
        rng = np.random.default_rng(key + 1)
        wrong = (out[pos] & 1) != bits
        idx = pos[wrong]
        step = rng.choice([-1, 1], size=len(idx))
        step[out[idx] == 0] = 1
        step[out[idx] == 255] = -1
        out[idx] = (out[idx].astype(int) + step).astype(np.uint8)
    else:
        raise ValueError(f"unknown method {method!r}")
    return out


def embed_message(values, message, mode="sequential", method="replace", key=0):
    payload = struct.pack(">I", len(message)) + message
    if len(payload) * 8 > len(values):
        raise ValueError(f"the message is {len(message)} bytes and this picture holds {capacity_bytes(len(values))}")
    bits = np.unpackbits(np.frombuffer(payload, dtype=np.uint8))
    return embed_bits(values, bits, mode, method, key)


def extract_message(values, mode="sequential", key=0):
    if len(values) < 32:
        raise ValueError("the picture is too small to hold a length")
    head = np.packbits(values[order(len(values), 32, mode, key)] & 1).tobytes()
    (length,) = struct.unpack(">I", head)
    if length > capacity_bytes(len(values)):
        raise ValueError(f"the length field says {length} bytes, which cannot fit; wrong mode or key, or no message")
    pos = order(len(values), 32 + length * 8, mode, key)[32:]
    return np.packbits(values[pos] & 1).tobytes()


def gammaq(a, x):
    """Regularized upper incomplete gamma function Q(a, x), by series and continued fraction."""
    if x <= 0:
        return 1.0
    if x < a + 1:
        term = total = 1.0 / a
        ap = a
        for _ in range(2000):
            ap += 1
            term *= x / ap
            total += term
            if abs(term) < abs(total) * 1e-14:
                break
        return 1.0 - total * math.exp(-x + a * math.log(x) - math.lgamma(a))
    b = x + 1 - a
    c = 1e300
    d = 1.0 / b
    h = d
    for i in range(1, 2000):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = d if abs(d) > 1e-300 else 1e-300
        c = b + an / c
        c = c if abs(c) > 1e-300 else 1e-300
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-14:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def chi2_sf(x, dof):
    """Probability that a chi-square variable with dof degrees of freedom is at least x."""
    return gammaq(dof / 2.0, x / 2.0)


def pairs_test(values):
    """Chi-square test on pairs of values (2k, 2k+1). Returns (score, chi2, dof).

    The score is the probability of a statistic at least this large being due to chance
    under the hypothesis that the pair counts are equal. Near 1.0 means they are almost equal.
    """
    hist = np.bincount(values, minlength=256).astype(float)
    even, odd = hist[0::2], hist[1::2]
    expected = (even + odd) / 2.0
    keep = expected >= 5
    dof = int(keep.sum()) - 1
    if dof < 1:
        return None, 0.0, 0
    chi = float((((even - expected) ** 2)[keep] / expected[keep]).sum())
    return chi2_sf(chi, dof), chi, dof


def window_scan(values, window):
    scores = []
    for start in range(0, len(values) - window + 1, window):
        score, _, _ = pairs_test(values[start:start + window])
        scores.append((start, score))
    return scores


def cmd_capacity(args):
    arr, values = load_values(args.image)
    print(f"{arr.shape[1]} x {arr.shape[0]} pixels, {len(values)} colour values")
    print(f"1 bit per value: {capacity_bytes(len(values))} bytes after the 4-byte length")


def cmd_embed(args):
    arr, values = load_values(args.image)
    message = args.message.encode("utf-8")
    try:
        out = embed_message(values, message, args.mode, args.method, args.key)
    except ValueError as err:
        fail(str(err))
    save_values(out, arr.shape, args.out)
    changed = int((out != values).sum())
    print(f"wrote {args.out}: {len(message)} bytes, {changed} of {len(values)} values changed")


def cmd_extract(args):
    _, values = load_values(args.image)
    try:
        data = extract_message(values, args.mode, args.key)
    except ValueError as err:
        fail(str(err), 1)
    print(data.decode("utf-8", errors="replace"))


def cmd_detect(args):
    _, values = load_values(args.image)
    score, chi, dof = pairs_test(values)
    if score is None:
        fail("not enough distinct values for the test")
    print(f"chi-square {chi:.1f} with {dof} degrees of freedom, score {score:.4f}")


def cmd_scan(args):
    _, values = load_values(args.image)
    if len(values) < args.window:
        fail("the window is larger than the picture")
    for start, score in window_scan(values, args.window):
        bar = "#" * int(round((score if score is not None else 0) * 20))
        print(f"values {start:>7} to {start + args.window - 1:>7}: {score:.3f} {bar}")


def build_parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)

    def common(s):
        s.add_argument("--mode", choices=("sequential", "keyed"), default="sequential")
        s.add_argument("--key", type=int, default=0)

    s = sub.add_parser("capacity"); s.add_argument("image"); s.set_defaults(func=cmd_capacity)
    s = sub.add_parser("embed"); s.add_argument("image"); s.add_argument("message"); s.add_argument("out")
    s.add_argument("--method", choices=("replace", "match"), default="replace"); common(s)
    s.set_defaults(func=cmd_embed)
    s = sub.add_parser("extract"); s.add_argument("image"); common(s); s.set_defaults(func=cmd_extract)
    s = sub.add_parser("detect"); s.add_argument("image"); s.set_defaults(func=cmd_detect)
    s = sub.add_parser("scan"); s.add_argument("image"); s.add_argument("--window", type=int, default=20000)
    s.set_defaults(func=cmd_scan)
    return p


if __name__ == "__main__":
    args = build_parser().parse_args()
    args.func(args)
