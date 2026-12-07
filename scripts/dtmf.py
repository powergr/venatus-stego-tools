"""Make and read DTMF (telephone keypad) tones.

python dtmf.py make 5550123 keys.wav
python dtmf.py read keys.wav
"""
import sys
import wave

import numpy as np

RATE = 8000
LOW, HIGH = (697, 770, 852, 941), (1209, 1336, 1477, 1633)
KEYS = ("123A", "456B", "789C", "*0#D")


def make(digits, out, on=0.1, off=0.06):
    t = np.arange(int(on * RATE)) / RATE
    chunks = [np.zeros(int(off * RATE))]
    for key in digits:
        row = next(i for i, r in enumerate(KEYS) if key in r)
        col = KEYS[row].index(key)
        tone = 0.4 * np.sin(2 * np.pi * LOW[row] * t) + 0.4 * np.sin(2 * np.pi * HIGH[col] * t)
        chunks += [tone, np.zeros(int(off * RATE))]
    pcm = (np.concatenate(chunks) * 32767).astype("<i2")
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())


def power(block, freq, rate):
    """Energy at one frequency (the same quantity the Goertzel algorithm computes)."""
    n = np.arange(len(block))
    return abs(np.dot(block, np.exp(-2j * np.pi * freq * n / rate))) ** 2


def load(path):
    """Samples and sample rate of a mono 16-bit WAV."""
    try:
        with wave.open(path) as w:
            if w.getnchannels() == 1 and w.getsampwidth() == 2:
                data = w.readframes(w.getnframes())
                return np.frombuffer(data, dtype="<i2") / 32768, w.getframerate()
    except wave.Error:
        pass
    sys.exit("need a mono 16-bit WAV, try: sox in.wav -b 16 -e signed-integer out.wav channels 1")


def read(path):
    x, rate = load(path)
    x = x * 0.8 / (np.max(np.abs(x)) or 1)  # so a quiet recording is not skipped
    size = int(0.03 * rate)  # 30 ms blocks
    keys, last, count = [], None, 0
    for start in range(0, len(x) - size + 1, size // 2):
        block = x[start:start + size] * np.hamming(size)
        energy = np.sum(block ** 2)
        key = None
        if energy > 0.05:
            low = [power(block, f, rate) for f in LOW]
            high = [power(block, f, rate) for f in HIGH]
            r, c = int(np.argmax(low)), int(np.argmax(high))
            # both tones must carry a large share of the block's energy
            if min(low[r], high[c]) > 0.15 * energy * np.sum(np.hamming(size)):
                key = KEYS[r][c]
        count = count + 1 if key == last else 1
        if key and count == 3:  # stable for three blocks, so count it once
            keys.append(key)
        last = key
    return "".join(keys)


if __name__ == "__main__":
    if sys.argv[1] == "make":
        make(sys.argv[2], sys.argv[3])
    else:
        print(read(sys.argv[2]) or "no keys found")
