#!/usr/bin/env python3
"""Build av_demo.mkv: a small practice video for the FFmpeg forensics article.

Usage: python make_av_demo.py [output.mkv]

Needs ffmpeg (with libx264) on your PATH. Everything else is the standard library.

The video is five seconds of a moving square. Five made-up practice words are hidden in it,
one in each of these places:
  1. a single frame (number 61) that shows text for one fortieth of a second,
  2. the digits of a second audio track, sent as telephone keypad tones,
  3. a subtitle cue that is on screen for 0.2 seconds,
  4. a text file attached to the container,
  5. a chapter title.
The container also carries a comment tag. Nothing here is a real secret.
The exact bytes change with the ffmpeg version, but the contents do not.
"""
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import wave

W, H, FPS, SECONDS = 160, 90, 25, 5
ODD_FRAME = 61
ODD_TEXT = "LANTERN"
DTMF_DIGITS = "4821"
SUBTITLE_WORD = "ORCHID"
ATTACHMENT_WORD = "CEDAR"
CHAPTER_WORD = "PELICAN"

FONT = {
    "L": ["#....", "#....", "#....", "#....", "#....", "#....", "#####"],
    "A": [".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "N": ["#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#", "#...#"],
    "T": ["#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."],
    "E": ["#####", "#....", "#....", "####.", "#....", "#....", "#####"],
    "R": ["####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"],
}

LOW = {"1": 697, "2": 697, "3": 697, "4": 770, "5": 770, "6": 770, "7": 852, "8": 852, "9": 852,
       "*": 941, "0": 941, "#": 941}
HIGH = {"1": 1209, "2": 1336, "3": 1477, "4": 1209, "5": 1336, "6": 1477, "7": 1209, "8": 1336,
        "9": 1477, "*": 1209, "0": 1336, "#": 1477}


def normal_frame(n):
    """A blue-grey gradient with a bright square that moves across the picture."""
    left = (n * 3) % (W - 20)
    top = 35 + int(15 * math.sin(n / 8))
    rows = bytearray()
    for y in range(H):
        base = bytes((40 + y, 60 + y // 2, 110 + y // 3))
        row = bytearray(base * W)
        if top <= y < top + 20:
            row[left * 3:(left + 20) * 3] = bytes((240, 200, 60)) * 20
        rows += row
    return bytes(rows)


def text_frame(text, scale=3):
    """A dark frame with big block letters, centred."""
    width = len(text) * 6 * scale - scale
    x0, y0 = (W - width) // 2, (H - 7 * scale) // 2
    pixels = bytearray(bytes((15, 20, 45)) * (W * H))
    for index, letter in enumerate(text):
        for r, line in enumerate(FONT[letter]):
            for c, mark in enumerate(line):
                if mark != "#":
                    continue
                for dy in range(scale):
                    for dx in range(scale):
                        x = x0 + (index * 6 + c) * scale + dx
                        y = y0 + r * scale + dy
                        pixels[(y * W + x) * 3:(y * W + x) * 3 + 3] = bytes((255, 230, 90))
    return bytes(pixels)


def write_dtmf(path, digits, rate=8000, on=0.1, off=0.06, length=SECONDS):
    samples = [0.0] * int(off * rate)
    for key in digits:
        for i in range(int(on * rate)):
            t = i / rate
            samples.append(0.4 * math.sin(2 * math.pi * LOW[key] * t)
                           + 0.4 * math.sin(2 * math.pi * HIGH[key] * t))
        samples += [0.0] * int(off * rate)
    samples += [0.0] * max(0, int(length * rate) - len(samples))
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(s * 32767)) for s in samples))


def srt():
    return ("1\n00:00:00,500 --> 00:00:02,000\nThis is a practice file.\n\n"
            f"2\n00:00:03,000 --> 00:00:04,000\nNothing to see here.\n\n"
            f"3\n00:00:04,600 --> 00:00:04,800\n{SUBTITLE_WORD}\n")


def ffmetadata():
    return (";FFMETADATA1\ncomment=Practice file. No real secrets inside.\n"
            "[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1800\ntitle=Opening\n"
            f"[CHAPTER]\nTIMEBASE=1/1000\nSTART=1800\nEND=3600\ntitle=Interlude: {CHAPTER_WORD}\n"
            "[CHAPTER]\nTIMEBASE=1/1000\nSTART=3600\nEND=5000\ntitle=Closing\n")


def build(out):
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg was not found on your PATH")
    out = os.path.abspath(out)
    with tempfile.TemporaryDirectory() as tmp:
        dtmf, subs, meta, note = (os.path.join(tmp, n) for n in ("keys.wav", "subs.srt", "meta.txt", "notes.txt"))
        write_dtmf(dtmf, DTMF_DIGITS)
        for path, text in ((subs, srt()), (meta, ffmetadata()),
                           (note, f"Practice note. The attached word is {ATTACHMENT_WORD}.\n")):
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
        cmd = ["ffmpeg", "-y", "-v", "error",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
               "-f", "lavfi", "-i", f"sine=frequency=330:duration={SECONDS}",
               "-i", dtmf, "-i", subs, "-f", "ffmetadata", "-i", meta,
               "-map", "0:v", "-map", "1:a", "-map", "2:a", "-map", "3:s",
               "-map_metadata", "4", "-map_chapters", "4",
               "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-g", "50",
               "-c:a:0", "aac", "-b:a:0", "64k", "-c:a:1", "flac", "-c:s", "srt",
               "-metadata:s:a:0", "title=Main", "-metadata:s:a:0", "language=eng",
               "-metadata:s:a:1", "title=Commentary", "-metadata:s:a:1", "language=eng",
               "-metadata:s:s:0", "language=eng",
               "-attach", note, "-metadata:s:t:0", "mimetype=text/plain",
               "-metadata:s:t:0", "filename=notes.txt",
               out]
        frames = b"".join(text_frame(ODD_TEXT) if n == ODD_FRAME else normal_frame(n)
                          for n in range(FPS * SECONDS))
        result = subprocess.run(cmd, input=frames, capture_output=True, timeout=300)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.decode("utf-8", "replace"))
    return out


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "av_demo.mkv"
    try:
        print(f"wrote {build(target)}")
    except RuntimeError as err:
        print(f"error: {err}", file=sys.stderr)
        sys.exit(1)
