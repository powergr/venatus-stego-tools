# Venatus Stego Tools

Small, tested Python scripts from the guides at [venatus.me](https://venatus.me), plus the file signature dataset behind the [File Signature Reference](https://venatus.me/file-signatures/).

Every script is short enough to read in one sitting. Most use only the Python standard library. Each one is here so you can run it, change it, and see what happens, instead of copying code out of an article.

## Quick start

You need Python 3.9 or newer, because `make_mystery.py` uses `random.randbytes`. There is nothing to install for most scripts.

```text
python scripts/make_mystery.py
python scripts/sigscan.py mystery.bin --min-bytes 3
python scripts/carve_demo.py mystery.bin
python scripts/entropy_profile.py mystery.bin 512
```

Run those four commands in an empty folder. The first builds a practice file, and the other three analyze it. The scripts write their output files into the current folder, so use a scratch folder.

Some scripts need extra packages:

```text
pip install -r requirements.txt
```

## The scripts

| Script                          | What it does                                                                                                                                                                                                                                             | Article                                                                                                         |
| ------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------- |
| `scripts/make_mystery.py`       | Builds `mystery.bin`, a small firmware-like blob with a PNG, a gzip stream, and a ZIP archive hidden between padding and random bytes. Running it twice gives identical bytes on the same machine, but other zlib builds can shift the offsets slightly. | [The Complete Guide to Binwalk](https://venatus.me/blog/binwalk-complete-guide/)                                |
| `scripts/carve_demo.py`         | Finds PNG, gzip, and ZIP data inside a file, works out where each one ends by walking its real structure, validates it, and carves it out. It tries every hit and skips chance matches and damaged files.                                                | [The Complete Guide to Binwalk](https://venatus.me/blog/binwalk-complete-guide/)                                |
| `scripts/entropy_profile.py`    | Prints the Shannon entropy of every block of a file, with a text bar. An optional second argument sets the block size.                                                                                                                                   | [The Complete Guide to Binwalk](https://venatus.me/blog/binwalk-complete-guide/)                                |
| `scripts/sigscan.py`            | Scans a file for the signatures in `data/file-signatures.json` at every offset. Written for this repository.                                                                                                                                             | [File Signature Reference](https://venatus.me/file-signatures/)                                                 |
| `scripts/trailing_bytes.py`     | Reports bytes that sit after the logical end of a JPEG or PNG. Exits with code 1 when it finds any, and with code 2 when a file is unreadable or is not a whole JPEG or PNG, so it works in a pipeline.                                                  | [Insider Threats and Data Exfiltration](https://venatus.me/blog/insider-threats-and-data-exfiltration/)         |
| `scripts/evidence_log.py`       | Records what you found in a form someone else can reproduce: timestamp, hashes, offsets. Needs `trailing_bytes.py` in the same folder.                                                                                                                   | [Steganography in the Courtroom](https://venatus.me/blog/steganography-in-the-courtroom/)                       |
| `scripts/recompress_demo.py`    | Hides bits in one color channel, then shows what survives a lossless save, a JPEG re-save, and a resize. Needs numpy and Pillow.                                                                                                                         | [How Platforms Detect Hidden Data at Scale](https://venatus.me/blog/how-platforms-detect-hidden-data-at-scale/) |
| `scripts/jpeg_dct_demo.py`      | Hides a short message in the lowest bit of JPEG DCT coefficients, reads it back, and prints a coefficient histogram that shows the telltale pattern. Baseline JPEG only. Standard library only; the tests use Pillow.                                    | [JPEG Steganography](https://venatus.me/blog/jpeg-steganography-dct-jsteg-f5/)                                  |
| `scripts/toy_text_watermark.py` | A toy red and green list text watermark, for intuition only. Needs numpy.                                                                                                                                                                                | [AI Content Watermarking, C2PA and SynthID](https://venatus.me/blog/ai-content-watermarking-c2pa-synthid/)      |
| `scripts/morse.py`              | Makes Morse code audio and reads it back, working out the sending speed. Needs numpy.                                                                                                                                                                    | [SSTV, Morse and DTMF](https://venatus.me/blog/sstv-morse-dtmf-data-you-can-hear/)                              |
| `scripts/dtmf.py`               | Makes telephone keypad tones and reads them back. Needs numpy.                                                                                                                                                                                           | [SSTV, Morse and DTMF](https://venatus.me/blog/sstv-morse-dtmf-data-you-can-hear/)                              |
| `scripts/sstv.py`               | A teaching encoder and decoder for the Martin M1 SSTV mode, with optional slant correction. Not tested against other SSTV software. Needs numpy and Pillow.                                                                                              | [SSTV, Morse and DTMF](https://venatus.me/blog/sstv-morse-dtmf-data-you-can-hear/)                              |
| `scripts/crackme_demo.py`       | A small practice crackme that checks a made-up 16-character key. Standard library only.                                                                                                                                                                  | [Solving CTF Crackmes With z3](https://venatus.me/blog/solving-ctf-crackmes-with-z3/)                           |
| `scripts/crackme_solve.py`      | Solves the practice crackme and checks that the answer is the only one. Needs z3-solver.                                                                                                                                                                 | [Solving CTF Crackmes With z3](https://venatus.me/blog/solving-ctf-crackmes-with-z3/)                           |
| `scripts/enigma.py`             | A three-rotor Enigma I simulator with a crib search over rotor orders and start positions. Standard library only.                                                                                                                                        | [Enigma and the Hill Cipher](https://venatus.me/blog/enigma-and-hill-cipher-for-ctf-players/)                   |
| `scripts/hill.py`               | A 2x2 Hill cipher that recovers a key from known text, or from a long ciphertext alone. Standard library only.                                                                                                                                           | [Enigma and the Hill Cipher](https://venatus.me/blog/enigma-and-hill-cipher-for-ctf-players/)                   |
| `scripts/shares.py`             | Splits a black and white picture into XOR or visual cryptography shares, and joins them again. Needs numpy and Pillow.                                                                                                                                   | [Visual Cryptography and XOR Shares](https://venatus.me/blog/visual-cryptography-and-xor-shares/)               |
| `scripts/webscan.py`            | Lists comments, hidden elements, SVG text, data URIs and trailing whitespace in HTML, SVG and CSS files. Standard library only.                                                                                                                          | [Web Steganography](https://venatus.me/blog/web-steganography-svg-css-html-whitespace/)                         |
| `scripts/make_webdemo.py`       | Writes a practice page and logo with twelve hidden words in them. Standard library only.                                                                                                                                                                 | [Web Steganography](https://venatus.me/blog/web-steganography-svg-css-html-whitespace/)                         |
| `scripts/make_ctf_demo.py` | Writes `challenge.png`, a practice picture with a hint in a text chunk and extra bytes after the last chunk. The extra bytes decode to a made-up flag. Standard library only. | [CTF Forensics Methodology](https://venatus.me/blog/ctf-forensics-methodology-checklist/) |
| `scripts/make_av_demo.py` | Writes `av_demo.mkv`, a five-second practice video with five made-up words hidden in a single frame, a second audio track, a subtitle cue, an attachment and a chapter title. Needs ffmpeg on your PATH. | [FFmpeg for Forensics and Steganography](https://venatus.me/blog/ffmpeg-for-forensics-and-steganography/) |
| `scripts/make_img_demo.py` | Writes five practice images: a picture with a text message in its lowest colour bits, near-invisible grey text, a before and after pair with a two-level change, and a four-frame GIF. Needs Pillow and NumPy. | [Python for Image Forensics](https://venatus.me/blog/python-image-forensics-pillow-numpy/) |
| `scripts/imgrecipes.py` | Short Pillow and NumPy recipes: `info`, `channels`, `planes`, `lsb`, `stretch`, `diff` and `frames`. Each is a small function you can copy. | [Python for Image Forensics](https://venatus.me/blog/python-image-forensics-pillow-numpy/) |
| `scripts/make_tools_cover.py` | Writes `cover.png`, `cover.bmp`, `cover.jpg` and a 69-byte `secret.txt`, the files used to compare Steghide and OpenStego. Needs Pillow. | [Steganography Tools Compared](https://venatus.me/blog/steganography-tools-compared-steghide-openstego/) |
| `scripts/lsb_lab.py` | A small LSB lab for PNG pictures: `capacity`, `embed` (row order or keyed order, replacement or matching), `extract`, `detect` (chi-square test on pairs of values) and `scan` (the same test per block). Needs Pillow and NumPy. | [LSB Steganography Explained](https://venatus.me/blog/lsb-steganography-explained/) |
| `scripts/make_png_demo.py` | Writes `chunks_demo.png`, a 64 by 40 PNG built by hand with ten standard chunks (IHDR, gAMA, sRGB, pHYs, tIME, tEXt, zTXt, iTXt, IDAT, IEND) and a different row filter on each row. Standard library only. | [PNG Structure and Chunks](https://venatus.me/blog/png-structure-and-chunks/) |
| `scripts/pngchunks.py` | Lists every chunk of a PNG with offset, length and CRC status, decodes the standard ones, checks chunk order, reports bytes after IEND and counts row filters with `--filters`. Read only. Standard library only. | [PNG Structure and Chunks](https://venatus.me/blog/png-structure-and-chunks/) |
| `scripts/make_gif_demo.py` | Writes `gif_demo.gif`, a 32-frame, 16 by 16 animated GIF written by hand, with four made-up practice words in the unused palette entries, the frame delays, a comment and bytes after the trailer. Standard library only. | [GIF and Palette Image Steganography](https://venatus.me/blog/gif-and-palette-image-steganography/) |
| `scripts/gifscan.py` | Walks the blocks of a GIF and reports extensions, comments, frame delays, unused palette entries and bytes after the trailer. Read only. Standard library only. | [GIF and Palette Image Steganography](https://venatus.me/blog/gif-and-palette-image-steganography/) |
| `scripts/make_wav_demo.py` | Writes `wav_demo.wav`, a six second practice recording with tones, noise and digital silence. Standard library only. | [Audio LSB Steganography in WAV Files](https://venatus.me/blog/audio-lsb-steganography-wav/) |
| `scripts/wavlsb.py` | Hides and reads data in the low bits of 16-bit WAV samples, reports low bits inside silence and compares two files. Standard library only. | [Audio LSB Steganography in WAV Files](https://venatus.me/blog/audio-lsb-steganography-wav/) |
| `scripts/make_mp3_demo.py` | Writes `mp3_demo.mp3`, a six second practice file with text in five places. Needs ffmpeg with libmp3lame. | [MP3 Steganography](https://venatus.me/blog/mp3-steganography-mp3stego-id3-frame-bits/) |
| `scripts/mp3frames.py` | Lists ID3 tags, padding, header bits, stray bytes and `part2_3_length` statistics in an MP3. Standard library only. It does not extract MP3Stego messages. | [MP3 Steganography](https://venatus.me/blog/mp3-steganography-mp3stego-id3-frame-bits/) |
| `scripts/make_meta_demo.py` | Writes `meta_demo.jpg` with made-up notes in EXIF, XMP, IPTC, an ICC profile, a comment and a stale thumbnail. Needs Pillow. | [Image Metadata Beyond EXIF](https://venatus.me/blog/image-metadata-xmp-iptc-icc-thumbnails/) |
| `scripts/jpegmeta.py` | Lists the metadata segments of a JPEG, shows their text and saves the embedded thumbnail. Read only. Standard library only. | [Image Metadata Beyond EXIF](https://venatus.me/blog/image-metadata-xmp-iptc-icc-thumbnails/) |
| `scripts/make_dns_demo.py` | Writes a synthetic `dns_demo.pcap` with ordinary lookups, a hashed CDN look-alike and a tunnel. Sends nothing. Standard library only. | [DNS Tunneling Explained](https://venatus.me/blog/dns-tunneling-explained/) |
| `scripts/dnsscan.py` | Summarises DNS queries in a classic pcap by domain and flags names that look like a tunnel. Read only. Standard library only. | [DNS Tunneling Explained](https://venatus.me/blog/dns-tunneling-explained/) |
| `scripts/make_broken_demo.py` | Writes good PNG, JPEG and ZIP files and deliberately damaged copies. Needs Pillow. | [Repairing Corrupted Files](https://venatus.me/blog/repairing-corrupted-files-png-jpeg-zip/) |
| `scripts/repairfile.py` | Restores PNG signatures and sizes, salvages truncated PNG rows, writes a new JPEG start and recovers ZIP entries. Never changes the input. Standard library only. | [Repairing Corrupted Files](https://venatus.me/blog/repairing-corrupted-files-png-jpeg-zip/) |

## Scanning for file signatures

`sigscan.py` looks for every signature at every offset. It is a quick way to see what might be hiding inside an unknown file.

```bash
python scripts/sigscan.py mystery.bin --min-bytes 3
```

On the practice file, it reports the PNG at offset 192, the gzip stream at 2147, and the ZIP archive at 2567. Exact offsets can differ by a few bytes, because the compressed sizes depend on your zlib build. The script also reports two more ZIP hits. One is the second file's local header, and the other is the end-of-central-directory record, which a ZIP file always carries.

A hit is a candidate, not proof. Short signatures match by accident in compressed or random data. That is why the default ignores signatures shorter than four bytes, and why the output has a `risk` column. Check the bytes around each hit, or use a parser that validates the structure, as `carve_demo.py` does.

Useful options:

- `--min-bytes 3` includes short signatures such as gzip and JPEG.
- `--start-only` reports only signatures that begin at offset 0, which is how you identify a whole file.
- `--json` prints the hits as JSON.

## The signature dataset

`data/file-signatures.json` holds 95 signatures. Each entry has the header bytes with offsets, an optional trailer, extensions, a media type, a category, and a note about carving.

Three fields describe how much to trust an entry:

- `tested` is true when a real file carries the header, and the file was made by software other than ours. Where the format has listed extensions, the file used one of them.
- `trailerTested` is true when such a file also ends with the listed trailer.
- `testedWith` names the tool that made the sample file, for example "Scapy 2.8.0". It is present for newer entries and may be missing on older ones.

Entries that are not tested come from published format specifications. They are probably right, but nobody has checked them against a file here. Please verify those before you rely on them.

The same data is available as [JSON](https://venatus.me/data/file-signatures.json) and [CSV](https://venatus.me/data/file-signatures.csv) from the website. The copy in this repository can lag behind the website, so check the date on the reference page.

## Tests

```bash
python -m unittest discover -s tests -v
```

The tests build real sample files with the standard library, then check that `sigscan.py` names each one correctly. They also check the dataset for malformed entries, rebuild `mystery.bin` twice to confirm it is reproducible, and run every script. Tests that need numpy, Pillow, or z3 are skipped when those are missing. Nothing is written into the repository.

The scripts and tests passed on Python 3.15.2 with numpy 2.5.5, Pillow 13.0.0, and z3-solver 5.5.0, on Windows 11.

## Safety

Treat any file you analyze as untrusted data. Never open or run something you carved out of an unknown file on your main computer. Use a virtual machine or a throwaway folder. These scripts read files and write carved copies, and nothing more.

## Found a mistake?

Please [open an issue](https://github.com/powergr/venatus-feedback/issues). Tell us which script or signature, what you expected, and what happened. A sample file or a link to the format specification is the best evidence.

## License

The code is released under the MIT License, and the full text is in the `LICENSE` file.

The dataset in `data/` is released under the [Creative Commons Attribution 4.0 license](https://creativecommons.org/licenses/by/4.0/). Please credit "[Venatus, File Signature Reference](https://venatus.me/file-signatures/)" when you reuse it.
