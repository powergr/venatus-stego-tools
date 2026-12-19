#!/usr/bin/env python3
"""Build a practice MP3 with text in five places, for the MP3 steganography article.

Usage: python make_mp3_demo.py [outfile]

Writes mp3_demo.mp3 (or the name you give): a six second tune with notes in an ID3v2 tag,
in the padding of that tag, in the private bit of the frame headers, after the last frame
and in an ID3v1 tag. It does not use MP3Stego. Needs ffmpeg built with libmp3lame.
"""
import array
import math
import os
import shutil
import subprocess
import sys
import tempfile
import wave

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mp3frames  # noqa: E402

RATE = 44100
TITLE = "Practice Tone"
NOTE_COMMENT = "Practice comment: the ferry leaves at six"
NOTE_CUSTOM = "Practice custom field: copper"
NOTE_PADDING = "Practice padding note: under the stairs"
NOTE_PRIVATE = "MAGPIE"
NOTE_TAIL = "Practice tail note: blue door"
NOTE_V1 = "Practice v1 note: lamp"


def tune(path):
    notes = [392, 440, 494, 587, 494, 440]
    out = array.array("h")
    for freq in notes:
        for i in range(RATE):
            fade = min(1.0, i / 2000, (RATE - i) / 2000)
            out.append(int(round(7000 * fade * math.sin(2 * math.pi * freq * i / RATE))))
    if sys.byteorder == "big":
        out.byteswap()
    with wave.open(path, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes(out.tobytes())


def encode_audio():
    """Return the bare MPEG frames of the tune, without any tags."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("ffmpeg was not found. Install it and try again.")
    with tempfile.TemporaryDirectory() as folder:
        source, target = os.path.join(folder, "tune.wav"), os.path.join(folder, "tune.mp3")
        tune(source)
        subprocess.run([ffmpeg, "-v", "error", "-i", source, "-codec:a", "libmp3lame", "-b:a", "128k",
                        "-id3v2_version", "0", "-write_id3v1", "0", target], check=True)
        with open(target, "rb") as handle:
            return handle.read()


def frame(name, body):
    return name + len(body).to_bytes(4, "big") + b"\x00\x00" + body


def id3v2():
    body = (frame(b"TIT2", b"\x00" + TITLE.encode("latin-1"))
            + frame(b"COMM", b"\x00eng\x00" + NOTE_COMMENT.encode("latin-1"))
            + frame(b"TXXX", b"\x00note\x00" + NOTE_CUSTOM.encode("latin-1"))
            + bytes(64) + NOTE_PADDING.encode("latin-1") + bytes(64))
    size = bytes(len(body) >> shift & 0x7F for shift in (21, 14, 7, 0))
    return b"ID3\x03\x00\x00" + size + body


def set_private_bits(audio, text):
    """Write `text` into the private bit of successive frame headers, high bit first."""
    out = bytearray(audio)
    frames = mp3frames.parse(audio)["frames"]
    bits = [byte >> (7 - i) & 1 for byte in text.encode("latin-1") for i in range(8)]
    if len(bits) > len(frames):
        raise ValueError("not enough frames for this text")
    for info, bit in zip(frames, bits):
        out[info["offset"] + 2] = out[info["offset"] + 2] & 0xFE | bit
    return bytes(out)


def build():
    audio = set_private_bits(encode_audio(), NOTE_PRIVATE)
    v1 = (b"TAG" + TITLE.encode().ljust(30, b"\x00") + bytes(30) + bytes(30) + bytes(4)
          + NOTE_V1.encode().ljust(30, b"\x00") + b"\xff")
    return id3v2() + audio + NOTE_TAIL.encode("latin-1") + v1


if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "mp3_demo.mp3"
    data = build()
    with open(name, "wb") as handle:
        handle.write(data)
    print(f"wrote {name} ({len(data)} bytes)")
