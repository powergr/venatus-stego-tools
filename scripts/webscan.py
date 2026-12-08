"""webscan.py: list the places in HTML, SVG and CSS files where text can hide."""
import argparse
import base64
import binascii
import bisect
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

# Each pattern is tried against CSS declarations with the spaces removed.
HIDING = [
    ("display:none", r"display:none"),
    ("visibility:hidden", r"visibility:hidden"),
    ("zero opacity", r"(?:fill-)?opacity:0(?:\.0+)?%?(?![.\d])"),
    ("zero font size", r"font-size:0(?:px|em|rem|pt|%)?(?![.\d])"),
    ("moved far away", r"(?:left|top|text-indent|margin-left):-\d{3,}"),
    ("transparent ink", r"(?:color|fill):transparent"),
]
CSS_DATA_URI = r"url\(\s*[\"']?(data:[^,\"')]*),([^\"')]*)"
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
        "meta", "source", "track", "wbr"}
SVG_NOTES = {"title", "desc", "metadata", "text"}


def hiding_reasons(declarations):
    packed = re.sub(r"\s+", "", declarations.lower())
    return [label for label, pattern in HIDING
            if re.search(r"(?<![\w-])" + pattern, packed)]


def decode_base64(value):
    """Return readable text if the value is base64 for it, otherwise None."""
    if len(value) < 8:
        return None
    try:
        text = base64.b64decode(value, validate=True).decode("utf-8")
    except (binascii.Error, ValueError):
        return None
    return text if text.isprintable() else None


def describe_data_uri(head, body):
    """Show the text inside a data URI, or just its type and size."""
    return decode_base64(body) or f"{head}, {len(body)} characters"


def line_finder(text, first_line=1):
    """Return a function that turns a character position into a line number."""
    breaks = [match.start() for match in re.finditer("\n", text)]
    return lambda position: first_line + bisect.bisect_left(breaks, position)


def scan_css(css, first_line, report):
    """Report comments and hiding rules. Return the selectors that hide."""
    line_of = line_finder(css, first_line)
    for match in re.finditer(r"/\*(.*?)(?:\*/|\Z)", css, re.S):
        report(line_of(match.start()), "CSS comment", match[1])
    # Blank out comments but keep the line numbers.
    bare = re.sub(r"/\*.*?(?:\*/|\Z)", lambda m: re.sub(r"[^\n]", " ", m[0]),
                  css, flags=re.S)
    for match in re.finditer(CSS_DATA_URI, bare):
        report(line_of(match.start()), "data URI in CSS", describe_data_uri(match[1], match[2]))
    hidden = {}
    # A selector starts after a brace or semicolon, which keeps this quick.
    for match in re.finditer(r"(?:^|(?<=[{};]))([^{};]+)\{([^{}]*)\}", bare):
        selector = match[1].strip()
        for reason in hiding_reasons(match[2]):
            report(line_of(match.start(2)), f"CSS rule, {reason}", selector)
            for single in selector.split(","):
                hidden[single.strip()] = reason
    return hidden


class Scanner(HTMLParser):
    def __init__(self, report, hidden_selectors):
        super().__init__()
        self.report = report
        self.hidden_selectors = hidden_selectors
        self.stack = []  # open elements: (tag, label, line, collected text)
        self.svg_depth = 0
        self.view_box = None

    def handle_comment(self, data):
        self.report(self.getpos()[0], "comment", data)

    def handle_starttag(self, tag, attrs):
        line = self.getpos()[0]
        attributes = {name: value or "" for name, value in attrs}
        if tag == "svg":
            self.svg_depth += 1
            numbers = re.findall(r"-?\d+(?:\.\d+)?", attributes.get("viewbox", ""))
            self.view_box = [float(n) for n in numbers] if len(numbers) == 4 else None

        declarations = attributes.get("style", "")
        for name in ("display", "visibility", "opacity", "fill-opacity", "font-size", "fill"):
            if name in attributes:
                declarations += f";{name}:{attributes[name]}"
        reasons = hiding_reasons(declarations)
        if "hidden" in attributes:
            reasons.append("hidden attribute")
        names = [tag] + [f".{c}" for c in attributes.get("class", "").split()]
        names += [f"{tag}{n}" for n in names[1:]]
        if "id" in attributes:
            names += ["#" + attributes["id"], f"{tag}#{attributes['id']}"]
        reasons += [self.hidden_selectors[n] for n in names if n in self.hidden_selectors]
        if tag == "text" and self.outside(attributes):
            reasons.append("starts outside the viewBox")

        for match in re.finditer(CSS_DATA_URI, attributes.get("style", "")):
            self.report(line, "data URI in style", describe_data_uri(match[1], match[2]))
        for name, value in attributes.items():
            if name.startswith("data-") and decode_base64(value):
                self.report(line, f"base64 in {name}", decode_base64(value))
            if value.startswith("data:"):
                head, _, body = value.partition(",")
                self.report(line, f"data URI in {name}", describe_data_uri(head, body))

        label = None
        if reasons:
            label = f"hidden <{tag}>, " + ", ".join(dict.fromkeys(reasons))
        elif self.svg_depth and tag in SVG_NOTES:
            label = f"SVG <{tag}>"
        if tag not in VOID:
            self.stack.append((tag, label, line, []))

    def outside(self, attributes):
        if not self.view_box:
            return False
        try:
            x, y = float(attributes.get("x", 0)), float(attributes.get("y", 0))
        except ValueError:
            return False
        left, top, width, height = self.view_box
        return not (left <= x <= left + width and top <= y <= top + height)

    def handle_data(self, data):
        for _, label, _, text in self.stack:
            if label:
                text.append(data)

    def handle_endtag(self, tag):
        if tag not in [entry[0] for entry in self.stack]:
            return
        while self.stack:
            name = self.close_top()
            if name == tag:
                return

    def close_top(self):
        tag, label, line, text = self.stack.pop()
        if label and "".join(text).strip():
            self.report(line, label, "".join(text))
        if tag == "svg":
            self.svg_depth -= 1
        return tag

    def finish(self):
        self.close()
        while self.stack:
            self.close_top()


def trailing_whitespace(text):
    """Return (number of lines, decoded guesses) for spaces and tabs at line ends."""
    tails = [line[len(line.rstrip(" \t")):] for line in text.split("\n") if line.strip()]
    marks = "".join(tails)
    guesses = []
    for zero, one in ((" ", "\t"), ("\t", " ")):
        bits = "".join("1" if mark == one else "0" for mark in marks)
        raw = bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits) - 7, 8))
        if raw and all(32 <= byte < 127 for byte in raw):
            name = "space=0 tab=1" if zero == " " else "tab=0 space=1"
            guesses.append((name, raw.decode()))
    return sum(1 for tail in tails if tail), guesses


def scan_text(text, suffix):
    """Return a list of (line, kind, value) findings."""
    text = text.replace("\r\n", "\n")
    found = []

    def report(line, kind, value):
        found.append((line, kind, " ".join(value.split())))

    if suffix == ".css":
        scan_css(text, 1, report)
    else:
        hidden = {}
        page_line = line_finder(text)
        for match in re.finditer(r"<style\b[^>]*>(.*?)</style>", text, re.S | re.I):
            hidden.update(scan_css(match[1], page_line(match.start(1)), report))
        for match in re.finditer(r"<script\b[^>]*>(.*?)</script>", text, re.S | re.I):
            line_of = line_finder(match[1], page_line(match.start(1)))
            pattern = r"/\*(.*?)(?:\*/|\Z)|^[ \t]*//([^\n]*)"
            for note in re.finditer(pattern, match[1], re.S | re.M):
                report(line_of(note.start()), "script comment", note[1] or note[2] or "")
        scanner = Scanner(report, hidden)
        scanner.feed(text)
        scanner.finish()

    found.sort(key=lambda item: item[0])
    lines, guesses = trailing_whitespace(text)
    if lines:
        found.append((0, "trailing spaces or tabs", f"on {lines} lines"))
        found += [(0, f"read as {name}", value) for name, value in guesses]
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+")
    args = parser.parse_args(argv)
    for name in args.files:
        path = Path(name)
        try:
            text = path.read_bytes().decode("utf-8", errors="replace")
        except OSError as error:
            sys.exit(f"error: {error}")
        print(f"== {name}")
        for line, kind, value in scan_text(text, path.suffix.lower()):
            where = f"line {line:>3}" if line else "whole   "
            # ascii() keeps control characters from reaching your terminal.
            print(f"  {where}  {kind}: {ascii(value)}")


if __name__ == "__main__":
    main()
