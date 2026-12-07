"""Make and read Morse code audio.

python morse.py make "MEET AT DAWN" morse.wav 20 600    (speed in WPM, tone in Hz)
python morse.py read morse.wav
"""
import sys
import wave

import numpy as np

RATE = 8000
CODE = dict(zip(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
    ".- -... -.-. -.. . ..-. --. .... .. .--- -.- .-.. -- -. --- .--. --.- .-. ... - "
    "..- ...- .-- -..- -.-- --.. ----- .---- ..--- ...-- ....- ..... -.... --... ---.. ----.".split(),
))
BACK = {v: k for k, v in CODE.items()}


def make(text, out, wpm=20, tone=600):
    unit = 1.2 / float(wpm)  # seconds per dot, from the "PARIS" convention
    tone = float(tone)
    pattern = [(False, 2)]
    for w, word in enumerate(text.upper().split()):
        if w:
            pattern.append((False, 7))
        for i, letter in enumerate(word):
            if i:
                pattern.append((False, 3))
            for j, mark in enumerate(CODE[letter]):
                if j:
                    pattern.append((False, 1))
                pattern.append((True, 1 if mark == "." else 3))
    pattern.append((False, 2))
    gate = np.concatenate([np.full(int(round(n * unit * RATE)), float(on)) for on, n in pattern])
    ramp = np.ones(int(0.005 * RATE)) / int(0.005 * RATE)  # soften edges to avoid clicks
    audio = 0.6 * np.convolve(gate, ramp, mode="same") * np.sin(2 * np.pi * tone * np.arange(len(gate)) / RATE)
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((audio * 32767).astype("<i2").tobytes())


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
    # find the tone, then measure its strength over time
    spectrum = np.abs(np.fft.rfft(x))
    spectrum[: int(200 * len(x) / rate)] = 0
    tone = np.argmax(spectrum) * rate / len(x)
    mixed = x * np.exp(-2j * np.pi * tone * np.arange(len(x)) / rate)
    window = int(0.012 * rate)
    envelope = np.abs(np.convolve(mixed, np.ones(window) / window, mode="same"))
    on = envelope > 0.5 * np.percentile(envelope, 95)

    edges = np.flatnonzero(np.diff(on.astype(int))) + 1
    bounds = np.concatenate([[0], edges, [len(on)]])
    runs = [(bool(on[a]), (b - a) / rate) for a, b in zip(bounds[:-1], bounds[1:])]
    while runs and not runs[0][0]:  # drop silence before the first beep
        runs.pop(0)
    while runs and not runs[-1][0]:  # and after the last one
        runs.pop()
    if not runs:
        return "no tone found"
    # the unit is the shortest thing sent: a dot, or the gap inside a letter
    lengths = sorted(d for _, d in runs)
    unit = np.median([d for d in lengths if d < 2 * lengths[0]])
    if unit < 0.01:
        return "no stable dot length found: too much noise or fading"

    text, symbol = "", ""
    for state, length in runs:
        if state:
            symbol += "." if length < 2 * unit else "-"
        elif length > 2 * unit:
            text += BACK.get(symbol, "?")
            symbol = ""
            if length > 5 * unit:
                text += " "
    if symbol:
        text += BACK.get(symbol, "?")
    print(f"tone {tone:.0f} Hz, dot {unit * 1000:.0f} ms, about {1.2 / unit:.0f} WPM")
    return text.strip()


if __name__ == "__main__":
    if sys.argv[1] == "make":
        make(*sys.argv[2:6])
    else:
        print(read(sys.argv[2]))
