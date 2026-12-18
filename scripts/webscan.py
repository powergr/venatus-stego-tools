"""webscan.py: list the places in HTML, SVG and CSS files where text can hide."""
import argparse
import base64
import binascii
import bisect
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

# Each pattern is tried against CSS declarations with the spaces removed.
HIDING = [
    ("display:none", r"display:none"),
    ("visibility:hidden", r"visibility:hidden"),
    ("zero opacity", r"(?:fill-)?opacity:0(?:\.0+)?%?(?![.\d])"),
    ("zero font size", r"font-size:0(?:px|em|rem|pt|%)?(?![.\d])"),
    ("moved far away", r"(?:left|top|text-indent|margin-left):-\d{3,}"),
    ("transparent ink", r"(?:color|fill):transparent"),
    ("clipped away", r"(?:clip:rect\(0(?:px)?,?0(?:px)?,?0(?:px)?,?0(?:px)?\)"
                     r"|clip-path:inset\((?:50|100)%\))"),
]
CSS_COMMENT = r"/\*(.*?)(?:\*/|\Z)"
# url(...) with a data URI in double quotes, single quotes or none.
CSS_DATA_URI = r"""url\(\s*(?:"(data:[^"]*)(?:"|\Z)|'(data:[^']*)(?:'|\Z)|(data:[^)\s]*))"""
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
        "meta", "source", "track", "wbr"}
SVG_NOTES = {"title", "desc", "metadata", "text"}


def hiding_reasons(declarations):
    declarations = re.sub(CSS_COMMENT, " ", declarations, flags=re.S)
    packed = re.sub(r"\s+", "", declarations.lower())
    reasons = [label for label, pattern in HIDING
               if re.search(r"(?<![\w-])" + pattern, packed)]
    flat = re.search(r"(?<![\w-])(?:width|height):0(?:px)?(?![.\d])", packed)
    if flat and "overflow:hidden" in packed:
        reasons.append("zero size box")
    return reasons


def decode_base64(value):
    """Return readable text if the value is base64 for it, otherwise None."""
    if len(value) < 8:
        return None
    try:
        text = base64.b64decode(value, validate=True).decode("utf-8")
    except (binascii.Error, ValueError):
        return None
    return text if all(c.isprintable() or c in "\r\n\t" for c in text) else None


def describe_data_uri(head, body):
    """Show the text inside a data URI, or just its type and size."""
    if not head.lower().endswith(";base64"):
        return unquote(body)
    return decode_base64(body) or f"{head}, {len(body)} characters"


def css_data_uris(css):
    """Yield (position, head, body) for each data URI in some CSS."""
    for match in re.finditer(CSS_DATA_URI, css):
        head, _, body = (match[1] or match[2] or match[3]).partition(",")
        yield match.start(), head, body


def line_finder(text, first_line=1):
    """Return a function that turns a character position into a line number."""
    breaks = [match.start() for match in re.finditer("\n", text)]
    return lambda position: first_line + bisect.bisect_left(breaks, position)


def scan_css(css, first_line, report):
    """Report comments and hiding rules. Return the selectors that hide."""
    # SVG files often wrap their CSS in CDATA markers. Blank them out.
    css = re.sub(r"<!\[CDATA\[|\]\]>", lambda m: " " * len(m[0]), css)
    line_of = line_finder(css, first_line)
    for match in re.finditer(CSS_COMMENT, css, re.S):
        report(line_of(match.start()), "CSS comment", match[1])
    # Blank out comments but keep the line numbers.
    bare = re.sub(CSS_COMMENT, lambda m: re.sub(r"[^\n]", " ", m[0]), css, flags=re.S)
    for position, head, body in css_data_uris(bare):
        report(line_of(position), "data URI in CSS", describe_data_uri(head, body))
    hidden = {}
    # A selector starts after a brace or semicolon, which keeps this quick.
    for match in re.finditer(r"(?:^|(?<=[{};]))([^{};]+)\{([^{}]*)\}", bare):
        selector = match[1].strip()
        for reason in hiding_reasons(match[2]):
            report(line_of(match.start(2)), f"CSS rule, {reason}", selector)
            for single in selector.split(","):
                # Tag names ignore case. Class and id names do not.
                name = re.sub(r"^[A-Za-z][\w-]*", lambda m: m[0].lower(), single.strip())
                hidden[name] = reason
    return hidden


def drawing_area(attributes):
    """The part of an SVG that is shown: its viewBox, or else its size."""
    numbers = re.findall(r"-?\d+(?:\.\d+)?", attributes.get("viewbox", ""))
    if len(numbers) == 4:
        return [float(number) for number in numbers]
    sizes = [re.fullmatch(r"\s*(\d+(?:\.\d+)?)(?:px)?\s*", attributes.get(name, ""))
             for name in ("width", "height")]
    return [0.0, 0.0, float(sizes[0][1]), float(sizes[1][1])] if all(sizes) else None


class Scanner(HTMLParser):
    def __init__(self, report, hidden_selectors):
        super().__init__()
        self.report = report
        self.hidden_selectors = hidden_selectors
        self.stack = []  # open elements: (tag, label, line, collected text)
        self.view_boxes = []  # one entry for each open <svg>

    def handle_comment(self, data):
        self.report(self.getpos()[0], "comment", data)

    def handle_starttag(self, tag, attrs):
        line = self.getpos()[0]
        attributes = {name: value or "" for name, value in attrs}
        if tag == "svg":
            self.view_boxes.append(drawing_area(attributes))

        style = attributes.get("style", "")
        declarations = style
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
            reasons.append("starts outside the picture")

        for match in re.finditer(CSS_COMMENT, style, re.S):
            self.report(line, "CSS comment in style", match[1])
        for _, head, body in css_data_uris(style):
            self.report(line, "data URI in style", describe_data_uri(head, body))
        for name, value in attributes.items():
            if name.startswith("data-") and (text := decode_base64(value)):
                self.report(line, f"base64 in {name}", text)
            if value.startswith("data:"):
                head, _, body = value.partition(",")
                self.report(line, f"data URI in {name}", describe_data_uri(head, body))

        label = None
        if reasons:
            label = f"hidden <{tag}>, " + ", ".join(dict.fromkeys(reasons))
        elif self.view_boxes and tag in SVG_NOTES:
            label = f"SVG <{tag}>"
        if tag not in VOID:
            self.stack.append((tag, label, line, []))

    def outside(self, attributes):
        if not self.view_boxes or not self.view_boxes[-1]:
            return False
        try:
            x, y = float(attributes.get("x", 0)), float(attributes.get("y", 0))
        except ValueError:
            return False
        left, top, width, height = self.view_boxes[-1]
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
            self.view_boxes.pop()
        return tag

    def finish(self):
        self.close()
        while self.stack:
            self.close_top()


def trailing_whitespace(text):
    """Return (number of lines, decoded guesses) for spaces and tabs at line ends."""
    tails = [line[len(line.rstrip(" \t")):] for line in text.split("\n") if line.strip()]
    # Read everything, then only the lines holding whole bytes, which
    # skips a stray space or two left on some other line.
    streams = ["".join(tails), "".join(t for t in tails if len(t) % 8 == 0)]
    guesses = []
    for marks in dict.fromkeys(streams):
        for zero, one in ((" ", "\t"), ("\t", " ")):
            bits = "".join("1" if mark == one else "0" for mark in marks)
            raw = bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits) - 7, 8))
            if raw and all(32 <= byte < 127 for byte in raw):
                name = "space=0 tab=1" if zero == " " else "tab=0 space=1"
                guesses.append((name, raw.decode()))
    return sum(1 for tail in tails if tail), list(dict.fromkeys(guesses))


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
            pattern = CSS_COMMENT + r"|^[ \t]*//([^\n]*)"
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
