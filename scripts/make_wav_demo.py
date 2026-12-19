#!/usr/bin/env python3
"""Build a short practice recording for the WAV LSB article.

Usage: python make_wav_demo.py [outfile]

Writes wav_demo.wav (or the name you give): 6 seconds, 44,100 Hz, 16-bit mono, made of
  0.0 to 1.5 s  a soft tone
  1.5 to 2.5 s  digital silence (every sample is exactly zero)
  2.5 to 4.5 s  a tone with light random noise
  4.5 to 5.0 s  digital silence
  5.0 to 6.0 s  a second soft tone
Standard library only. The output is the same on every run.
"""
import array
import math
import random
import sys
import wave

RATE = 44100
PARTS = [("tone", 1.5, 440), ("silence", 1.0, 0), ("noisy", 2.0, 330), ("silence", 0.5, 0), ("tone", 1.0, 554)]


def samples():
    rng = random.Random(11)
    out = array.array("h")
    for kind, seconds, freq in PARTS:
        count = int(RATE * seconds)
        for i in range(count):
            if kind == "silence":
                out.append(0)
                continue
            fade = min(1.0, i / 2000, (count - i) / 2000)
            value = 6000 * fade * math.sin(2 * math.pi * freq * i / RATE)
            if kind == "noisy":
                value += rng.randint(-40, 40)
            out.append(int(round(value)))
    return out


def build(path="wav_demo.wav"):
    data = samples()
    if sys.byteorder == "big":
        data.byteswap()
    with wave.open(path, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes(data.tobytes())
    return len(data)


if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "wav_demo.wav"
    count = build(name)
    print(f"wrote {name} ({count} samples, {count / RATE:.1f} s)")
