"""Solve crackme_demo.py with z3, and check whether the answer is the only one.

python crackme_solve.py
"""
from z3 import UGE, ULE, BitVec, Concat, Or, RotateLeft, Solver, ZeroExt, sat

from crackme_demo import MIX, check

key = [BitVec(f"k{i}", 8) for i in range(16)]  # one 8-bit unknown per character
s = Solver()

for c in key:
    s.add(UGE(c, 0x21), ULE(c, 0x7E))  # printable, using unsigned comparisons

for i in range(16):
    s.add(key[i] * 5 + key[(i + 3) % 16] == MIX[i])  # already 8 bits wide, so no & 0xFF is needed

# little-endian: the first byte of each group is the lowest, so it goes last in Concat
a, b, c, d = (Concat(key[i + 3], key[i + 2], key[i + 1], key[i]) for i in (0, 4, 8, 12))
s.add(a ^ RotateLeft(c, 5) == 0x88F23DF1)
s.add(b + d == 0xC7E7C6DC)

s.add(sum(ZeroExt(8, k) for k in key) == 1632)  # widen first, or the sum wraps at 256

found = 0
result = s.check()
while result == sat and found < 5:
    model = s.model()
    answer = "".join(chr(model[k].as_long()) for k in key)
    print(answer, "->", "accepted" if check(answer) else "REJECTED by the real check")
    found += 1
    s.add(Or(*[k != model[k] for k in key]))  # forbid this answer and ask again
    result = s.check()
print("answers found:", found)
print("last result:", result)  # only unsat proves that there are no more
