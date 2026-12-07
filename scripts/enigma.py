"""A three-rotor Enigma I simulator with a crib search. A teaching demo.

python enigma.py I II III AAA AAAAA
    rotors left to right, start positions, then the text
"""
import sys
from itertools import permutations, product
from string import ascii_uppercase as ABC

ROTORS = {  # wiring, and the window letter that makes the rotor to the left step
    "I": ("EKMFLGDQVZNTOWYHXUSPAIBRCJ", "Q"),
    "II": ("AJDKSIRUXBLHWTMCQGZNPYFVOE", "E"),
    "III": ("BDFHJLCPRTXVZNYEIWGAKMUSQO", "V"),
    "IV": ("ESOVPZJAYQUIRHXLNFTGKDCMWB", "J"),
    "V": ("VZBRGITYUPSDNHLXAWMJQOFECK", "Z"),
}
REFLECTOR_B = "YRUHQSLDPXNGOKMIEBFZCWVJAT"

# each wiring as numbers, forward and backward
FORWARD = {name: [ABC.index(c) for c in wiring] for name, (wiring, _) in ROTORS.items()}
BACKWARD = {name: [table.index(i) for i in range(26)] for name, table in FORWARD.items()}


def step(order, window):
    """Move the rotors as one key press does, before the letter is encrypted."""
    left, middle, right = window
    if ABC[middle] == ROTORS[order[1]][1]:  # the double step
        left, middle = left + 1, middle + 1
    elif ABC[right] == ROTORS[order[2]][1]:
        middle += 1
    return left % 26, middle % 26, (right + 1) % 26


def plugboard(plugs):
    """Turn cable pairs such as "AB CD" into a table of swaps."""
    pairs = plugs.upper().split()
    used = "".join(pairs)
    if any(len(pair) != 2 for pair in pairs) or len(set(used)) != len(used) or set(used) - set(ABC):
        raise ValueError("write plugs as pairs such as 'AB CD', with no letter used twice")
    board = {c: c for c in ABC}
    for a, b in pairs:
        board[a], board[b] = b, a
    return board


def stream(text, order, start="AAA", rings="AAA", plugs=""):
    """Yield one output letter per input letter."""
    board = plugboard(plugs)
    window = tuple(ABC.index(c) for c in start)
    ring = [ABC.index(c) for c in rings]
    for letter in text:
        window = step(order, window)
        shift = [w - r for w, r in zip(window, ring)]
        c = ABC.index(board[letter])
        for i in (2, 1, 0):  # right to left
            c = (FORWARD[order[i]][(c + shift[i]) % 26] - shift[i]) % 26
        c = ABC.index(REFLECTOR_B[c])
        for i in (0, 1, 2):  # and back again
            c = (BACKWARD[order[i]][(c + shift[i]) % 26] - shift[i]) % 26
        yield board[ABC[c]]


def encrypt(text, order, start="AAA", rings="AAA", plugs=""):
    """Encrypt or decrypt: with the same settings it is the same operation."""
    letters = "".join(c for c in text.upper() if c in ABC)
    return "".join(stream(letters, order, start, rings, plugs))


def crib_positions(cipher, crib):
    """Places where the crib could sit. Enigma never turns a letter into itself."""
    return [i for i in range(len(cipher) - len(crib) + 1)
            if all(a != b for a, b in zip(cipher[i:], crib))]


def search(cipher, crib, offset, orders=None, rings="AAA", plugs=""):
    """Try rotor orders and start positions. Rings and plugboard must already be known."""
    for order in orders or permutations(ROTORS, 3):
        for start in ("".join(p) for p in product(ABC, repeat=3)):
            out = stream(cipher[: offset + len(crib)], order, start, rings, plugs)
            for _ in range(offset):
                next(out)
            if all(next(out) == c for c in crib):  # stops at the first wrong letter
                yield order, start


if __name__ == "__main__":
    if len(sys.argv) != 6:
        sys.exit("usage: python enigma.py LEFT MIDDLE RIGHT START TEXT")
    print(encrypt(sys.argv[5], sys.argv[1:4], sys.argv[4].upper()))
