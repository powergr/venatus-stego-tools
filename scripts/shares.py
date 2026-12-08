"""shares.py: split a black and white picture into shares, and put it back."""
import argparse
import secrets
import sys
from functools import reduce
from pathlib import Path

import numpy as np
from PIL import Image

# The six ways to ink exactly two of the four cells in a 2x2 block.
# 1 is white and 0 is black.
PATTERNS = np.array([
    [[0, 0], [1, 1]], [[1, 1], [0, 0]],
    [[0, 1], [0, 1]], [[1, 0], [1, 0]],
    [[0, 1], [1, 0]], [[1, 0], [0, 1]],
], dtype=np.uint8)


def load_bits(path):
    """Read a picture as 1 (white) and 0 (black). Transparent counts as white."""
    with Image.open(path) as opened:
        image = opened.convert("RGBA")
    paper = Image.new("RGBA", image.size, "white")
    flat = Image.alpha_composite(paper, image)
    colours = np.array(flat.convert("RGB"))
    plain = (colours < 64).all(axis=2) | (colours > 192).all(axis=2)
    if plain.mean() < 0.99:
        print(f"warning: {path} has grey or colour pixels, "
              "which are forced to black or white", file=sys.stderr)
    return (np.array(flat.convert("L")) >= 128).astype(np.uint8)


def save_bits(bits, path):
    if Path(path).suffix.lower() not in (".png", ".bmp"):
        raise ValueError("save shares as .png or .bmp, because JPEG changes pixels")
    Image.fromarray((bits * 255).astype(np.uint8)).save(path)


def random_bits(shape):
    count = shape[0] * shape[1]
    raw = np.frombuffer(secrets.token_bytes((count + 7) // 8), dtype=np.uint8)
    return np.unpackbits(raw)[:count].reshape(shape)


def check_shares(pictures):
    if len(pictures) < 2:
        raise ValueError("give at least 2 shares")
    if len({picture.shape for picture in pictures}) != 1:
        sizes = ", ".join(f"{p.shape[1]}x{p.shape[0]}" for p in pictures)
        raise ValueError(f"the pictures differ in size: {sizes}")


def split(secret, count=2):
    """XOR sharing: all of the shares are needed to get the secret back."""
    if count < 2:
        raise ValueError("you need at least 2 shares")
    shares = [random_bits(secret.shape) for _ in range(count - 1)]
    shares.append(reduce(np.bitwise_xor, shares, secret))
    return shares


def combine(shares):
    check_shares(shares)
    return reduce(np.bitwise_xor, shares)


def visual(secret):
    """Naor and Shamir style 2-of-2 shares, twice as wide and twice as tall."""
    height, width = secret.shape
    first = np.zeros((height * 2, width * 2), dtype=np.uint8)
    second = np.zeros_like(first)
    for y in range(height):
        for x in range(width):
            block = PATTERNS[secrets.randbelow(len(PATTERNS))]
            other = block if secret[y, x] else 1 - block
            first[2 * y:2 * y + 2, 2 * x:2 * x + 2] = block
            second[2 * y:2 * y + 2, 2 * x:2 * x + 2] = other
    return first, second


def stack(shares):
    """What your eye sees with printed transparencies: ink from either one."""
    check_shares(shares)
    return reduce(np.bitwise_and, shares)


def blocks(bits):
    """Cut a picture into 2x2 blocks, counting the white cells in each."""
    height, width = bits.shape[0] // 2 * 2, bits.shape[1] // 2 * 2
    trimmed = bits[:height, :width]
    return trimmed.reshape(height // 2, 2, width // 2, 2).sum(axis=(1, 3))


def inspect(bits):
    counts = blocks(bits)
    if not counts.size:
        raise ValueError("a picture must be at least 2x2 to inspect")
    return {
        "size": f"{bits.shape[1]}x{bits.shape[0]}",
        "white": float(bits.mean()),
        "half_blocks": float((counts == 2).mean()),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("split", help="make XOR shares")
    p.add_argument("secret")
    p.add_argument("--shares", type=int, default=2)
    p = commands.add_parser("visual", help="make two stackable shares")
    p.add_argument("secret")
    for name in ("combine", "stack"):
        p = commands.add_parser(name, help=f"{name} two or more shares")
        p.add_argument("shares", nargs="+")
        p.add_argument("-o", "--out", default=f"{name}.png")
    p = commands.add_parser("inspect", help="look for the marks of a share")
    p.add_argument("pictures", nargs="+")
    args = parser.parse_args(argv)

    try:
        if args.command in ("split", "visual"):
            secret = load_bits(args.secret)
            made = split(secret, args.shares) if args.command == "split" else visual(secret)
            for number, share in enumerate(made, 1):
                name = f"{args.command}_share{number}.png"
                save_bits(share, name)
                print("wrote", name)
        elif args.command in ("combine", "stack"):
            action = combine if args.command == "combine" else stack
            save_bits(action([load_bits(path) for path in args.shares]), args.out)
            print("wrote", args.out)
        else:
            for path in args.pictures:
                found = inspect(load_bits(path))
                print(f"{path}: {found['size']}, {found['white']:.1%} white, "
                      f"{found['half_blocks']:.1%} of 2x2 blocks half and half")
    except (OSError, ValueError) as error:
        sys.exit(f"error: {error}")


if __name__ == "__main__":
    main()
