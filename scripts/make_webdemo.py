"""make_webdemo.py: write a practice page and picture with hidden words in them."""
import base64
from pathlib import Path

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Harbour Notices</title>
<style>
  /* word 2 is COPPER */
  body { font-family: sans-serif; background: #ffffff; }
  .archived { display: none; }
</style>
</head>
<body>
<h1>Harbour Notices</h1>
<!-- word 1 is LANTERN -->
<p>The ferry runs every hour.</p>
<p class="archived">Word 3 is MARBLE</p>
<p style="position: absolute; left: -9999px">Word 4 is THISTLE</p>
<p style="color: #ffffff">Word 5 is ORCHARD</p>
<p data-note="NOTE">Tide tables are posted weekly.</p>
<img src="logo.svg" alt="Harbour logo">
<p>Lost property is kept at the office.</p>
</body>
</html>
"""

LOGO = """<svg xmlns="http://www.w3.org/2000/svg" width="320" height="120" viewBox="0 0 320 120">
  <title>Harbour logo</title>
  <desc>Word 8 is BEACON</desc>
  <!-- word 9 is PEBBLE -->
  <text x="20" y="30" font-size="16">Word 10 is WALNUT</text>
  <rect width="320" height="120" fill="#1d4e89"/>
  <circle cx="60" cy="60" r="30" fill="#f4d35e"/>
  <text x="110" y="68" font-size="26" fill="#ffffff">HARBOUR</text>
  <text x="20" y="150" font-size="16">Word 11 is GINGER</text>
  <text x="20" y="105" font-size="14" fill="#ffffff" opacity="0">Word 12 is HAZEL</text>
</svg>
"""


def add_trailing_space(text, secret):
    """Hide one byte at the end of each line: a space is 0 and a tab is 1."""
    lines = text.split("\n")
    carriers = [number for number, line in enumerate(lines) if line.strip()]
    if len(secret.encode()) > len(carriers):
        raise ValueError("the secret needs one non-blank line for each byte")
    for number, byte in zip(carriers, secret.encode()):
        lines[number] += "".join("\t" if bit == "1" else " " for bit in f"{byte:08b}")
    return "\n".join(lines)


def build(folder="."):
    note = base64.b64encode(b"Word 6 is QUARRY").decode()
    page = add_trailing_space(PAGE.replace("NOTE", note), "Word 7 is FERN")
    folder = Path(folder)
    (folder / "page.html").write_bytes(page.encode())
    (folder / "logo.svg").write_bytes(LOGO.encode())


if __name__ == "__main__":
    build()
    print("wrote page.html and logo.svg")
