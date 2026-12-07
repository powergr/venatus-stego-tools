"""A 2x2 Hill cipher with two attacks. A teaching demo.

python hill.py encrypt 3 3 2 5 HELP
python hill.py decrypt 3 3 2 5 HIAT
    the four numbers are the key, row by row
"""
import sys
from itertools import product
from math import gcd
from string import ascii_uppercase as ABC

ENGLISH = dict(zip(ABC, (8.2, 1.5, 2.8, 4.3, 12.7, 2.2, 2.0, 6.1, 7.0, 0.15, 0.77, 4.0, 2.4,
                         6.7, 7.5, 1.9, 0.095, 6.0, 6.3, 9.1, 2.8, 0.98, 2.4, 0.15, 2.0, 0.074)))
COMMON_PAIRS = "TH HE IN ER AN RE ON AT EN ND TI ES OR TE OF ED IS IT AL AR ST TO NT NG SE HA".split()


def letters(text):
    """Letters only, A=0 to Z=25."""
    return [ABC.index(c) for c in text.upper() if c in ABC]


def numbers(text):
    """The same, padded with X to an even length."""
    values = letters(text)
    return values + [23] * (len(values) % 2)


def apply(key, text):
    """Multiply each pair of letters, as a column, by the key."""
    a, b, c, d = key
    n = numbers(text)
    return "".join(ABC[(a * x + b * y) % 26] + ABC[(c * x + d * y) % 26] for x, y in zip(n[::2], n[1::2]))


def inverse(key):
    a, b, c, d = key
    det = (a * d - b * c) % 26
    if gcd(det, 26) != 1:
        raise ValueError(f"determinant {det} shares a factor with 26, so this key has no inverse")
    f = pow(det, -1, 26)
    return (d * f % 26, -b * f % 26, -c * f % 26, a * f % 26)


def invertible(key):
    return gcd((key[0] * key[3] - key[1] * key[2]) % 26, 26) == 1


def keys_from_known_text(plain, cipher):
    """All keys that turn the known plaintext into the ciphertext. Solve one row at a time.

    Both strings must start where a pair starts. A spare last letter is ignored, never padded.
    """
    p, c = letters(plain), letters(cipher)
    count = min(len(p), len(c)) // 2
    if count == 0:
        raise ValueError("need at least two letters of known text")
    pairs = list(zip(p[::2], p[1::2]))[:count]
    rows = [[(a, b) for a, b in product(range(26), repeat=2)
             if all((a * x + b * y) % 26 == c[2 * i + r] for i, (x, y) in enumerate(pairs))]
            for r in (0, 1)]
    return [top + bottom for top in rows[0] for bottom in rows[1] if invertible(top + bottom)]


def crack(cipher, keep=12):
    """Ciphertext only. Each row of the decryption key can be guessed by itself."""
    n = numbers(cipher)
    pairs = list(zip(n[::2], n[1::2]))

    def score(row):  # how English-like are the letters that this row produces?
        return sum(ENGLISH[ABC[(row[0] * x + row[1] * y) % 26]] for x, y in pairs)

    best = sorted(product(range(26), repeat=2), key=score, reverse=True)[:keep]
    candidates = [top + bottom for top in best for bottom in best if invertible(top + bottom)]

    def fluency(inv):
        text = apply(inv, cipher)
        return sum(text.count(pair) for pair in COMMON_PAIRS)

    if not candidates:
        raise ValueError("no usable key found: the text is probably too short")
    winner = max(candidates, key=fluency)
    return inverse(winner), apply(winner, cipher)


if __name__ == "__main__":
    if len(sys.argv) != 7 or sys.argv[1] not in ("encrypt", "decrypt"):
        sys.exit("usage: python hill.py encrypt|decrypt a b c d TEXT")
    key = tuple(int(v) for v in sys.argv[2:6])
    print(apply(key if sys.argv[1] == "encrypt" else inverse(key), sys.argv[6]))
