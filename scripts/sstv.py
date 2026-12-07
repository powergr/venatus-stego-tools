"""A small Martin M1 SSTV encoder and decoder. A teaching demo, not a full receiver.

python sstv.py encode picture.png out.wav
python sstv.py decode in.wav picture.png
python sstv.py decode in.wav picture.png fix    (correct a slant from the line syncs)
"""
import sys
import wave

import numpy as np
from PIL import Image

RATE = 44100
WIDTH, LINES = 320, 256
SYNC, GAP, SCAN = 0.004862, 0.000572, 0.146432  # seconds
VIS_M1 = 44


def header():
    """Calibration header and VIS code as (seconds, frequency) pairs."""
    bits = [(VIS_M1 >> i) & 1 for i in range(7)]  # least significant bit first
    bits.append(sum(bits) % 2)  # even parity
    parts = [(0.3, 1900), (0.01, 1200), (0.3, 1900), (0.03, 1200)]
    parts += [(0.03, 1100 if b else 1300) for b in bits]
    parts.append((0.03, 1200))  # stop bit
    return parts


def encode(picture, out):
    img = np.asarray(Image.open(picture).convert("RGB").resize((WIDTH, LINES)), dtype=float)
    parts = header()
    for y in range(LINES):
        parts += [(SYNC, 1200), (GAP, 1500)]
        for channel in (1, 2, 0):  # green, blue, red
            parts += [(SCAN / WIDTH, 1500 + 800 * v / 255) for v in img[y, :, channel]]
            parts.append((GAP, 1500))
    ends = np.cumsum([p[0] for p in parts])  # running time avoids rounding drift
    t = np.arange(int(ends[-1] * RATE)) / RATE
    freq = np.array([p[1] for p in parts])[np.searchsorted(ends, t, side="right")]
    audio = 0.8 * np.sin(2 * np.pi * np.cumsum(freq) / RATE)
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((audio * 32767).astype("<i2").tobytes())
    print(f"wrote {out}: {len(audio) / RATE:.1f} seconds")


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


def frequency_track(path):
    """Instantaneous frequency of a WAV file, from the analytic signal."""
    x, rate = load(path)
    spec = np.fft.fft(x)
    n = len(x)
    mask = np.zeros(n)
    mask[0] = 1
    mask[1:(n + 1) // 2] = 2
    if n % 2 == 0:
        mask[n // 2] = 1
    phase = np.unwrap(np.angle(np.fft.ifft(spec * mask)))
    freq = np.diff(phase) * rate / (2 * np.pi)
    return np.convolve(freq, np.ones(11) / 11, mode="same"), rate


def fit_syncs(freq, rate, start, line_time):
    """Find each line's 1,200 Hz sync and fit a straight line through their times."""
    pulse = int(SYNC * rate)
    score = np.convolve(freq < 1350, np.ones(pulse) / pulse, mode="valid")
    found = [(0, start)]
    for y in range(1, LINES):  # line 0 follows the 1,200 Hz stop bit, so skip it
        last_y, last_t = found[-1]
        a = int((last_t + (y - last_y) * line_time - 0.004) * rate)  # look 4 ms each way
        window = score[a:a + int(0.008 * rate)]
        if len(window) and window.max() > 0.8:
            best = np.flatnonzero(window > window.max() - 0.001)
            found.append((y, (a + best.mean()) / rate))
    if len(found) < 20:
        sys.exit("too few sync pulses found, so no correction is possible")
    numbers, times = zip(*found[1:])
    slope, first = np.polyfit(numbers, times, 1)
    print(f"{len(numbers)} syncs found, speed is {100 * (line_time / slope - 1):+.3f}% off")
    return first, slope


def decode(path, out, fix=""):
    freq, rate = frequency_track(path)

    def median(start, length):
        a, b = int(start * rate), int((start + length) * rate)
        if a >= len(freq):
            return 1500.0  # past the end of a short or cut file: leave it black
        return float(np.median(freq[a:b]))

    # find the first stretch of leader tone
    near = (np.abs(freq - 1900) < 40).astype(float)
    window = int(0.1 * rate)
    run = np.convolve(near, np.ones(window) / window, mode="valid")
    rough = int(np.argmax(run > 0.95)) / rate  # can be a few milliseconds out
    # time the header from the 10 ms break at 1,200 Hz, 300 ms after the leader starts
    pulse = int(0.01 * rate)
    a = int((rough + 0.28) * rate)
    low = np.convolve(freq[a:a + 4 * pulse] < 1550, np.ones(pulse), mode="valid")
    t0 = (a + int(np.argmax(low))) / rate - 0.3
    first_bit = t0 + 0.3 + 0.01 + 0.3 + 0.03
    bits = [1 if median(first_bit + i * 0.03 + 0.005, 0.02) < 1200 else 0 for i in range(8)]
    vis = sum(b << i for i, b in enumerate(bits[:7]))
    print(f"VIS code {vis}, parity {'ok' if sum(bits) % 2 == 0 else 'bad'}")
    if vis != VIS_M1:
        sys.exit("this decoder only knows Martin M1 (VIS 44)")

    start = first_bit + 9 * 0.03  # first line begins after the stop bit
    line_time = SYNC + GAP + 3 * (SCAN + GAP)
    scale = 1.0  # real seconds per published second
    if fix == "fix":
        start, measured = fit_syncs(freq, rate, start, line_time)
        line_time, scale = measured, measured / line_time
    img = np.zeros((LINES, WIDTH, 3), dtype=np.uint8)
    for y in range(LINES):
        base = start + y * line_time + (SYNC + GAP) * scale
        for i, channel in enumerate((1, 2, 0)):
            scan_start = base + i * (SCAN + GAP) * scale
            for x in range(WIDTH):
                f = median(scan_start + x * SCAN * scale / WIDTH, SCAN * scale / WIDTH)
                img[y, x, channel] = int(np.clip((f - 1500) * 255 / 800, 0, 255))
    Image.fromarray(img).save(out)
    print(f"wrote {out}")


if __name__ == "__main__":
    {"encode": encode, "decode": decode}[sys.argv[1]](*sys.argv[2:])
