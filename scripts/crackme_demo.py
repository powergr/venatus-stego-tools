"""A practice crackme for the z3 guide. It checks a made-up 16-character key.

python crackme_demo.py YOUR_KEY_HERE_16
"""
import struct
import sys

MIX = [198, 110, 64, 103, 138, 109, 167, 64, 163, 117, 90, 79, 137, 95, 119, 103]


def rotate_left(value, bits):
    return ((value << bits) | (value >> (32 - bits))) & 0xFFFFFFFF


def check(key):
    k = key.encode()
    if len(k) != 16 or any(c < 0x21 or c > 0x7E for c in k):
        return False
    # check 1: each byte is mixed with the one three places along
    for i in range(16):
        if (k[i] * 5 + k[(i + 3) % 16]) & 0xFF != MIX[i]:
            return False
    # check 2: the key again, as four little-endian 32-bit words
    a, b, c, d = struct.unpack("<4I", k)
    if a ^ rotate_left(c, 5) != 0x88F23DF1:
        return False
    if (b + d) & 0xFFFFFFFF != 0xC7E7C6DC:
        return False
    # check 3: the sum of all the bytes
    return sum(k) == 1632


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python crackme_demo.py KEY")
    print("accepted" if check(sys.argv[1]) else "wrong key")
