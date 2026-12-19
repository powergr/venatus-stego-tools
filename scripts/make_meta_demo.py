#!/usr/bin/env python3
"""Build a practice JPEG that carries text in six different metadata places.

Usage: python make_meta_demo.py [outfile]

Writes meta_demo.jpg (400 x 300). Every value is made up:
  EXIF       artist name
  XMP        description and a creator tool
  IPTC       caption and keyword
  ICC        the copyright line inside the colour profile
  Comment    a JPEG COM segment
  Thumbnail  a small preview that still shows a label painted out of the main picture
Needs Pillow. The metadata segments are written by hand, so ExifTool is not needed.
"""
import io
import struct
import sys

from PIL import Image, ImageCms, ImageDraw

NOTE_EXIF = "Practice Artist: R. Vale"
NOTE_XMP = "Practice XMP note: meet at the north gate"
NOTE_IPTC = "Practice IPTC caption: second floor archive"
KEYWORD_IPTC = "practice-keyword-heron"
NOTE_ICC = "Practice ICC note: amber"
NOTE_COM = "Practice comment: the kettle is on"
LABEL = "ROOM 4B"
CREATION = (2026, 12, 1, 0, 0, 0)


def picture(with_label):
    img = Image.new("RGB", (400, 300), (176, 208, 232))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 200, 400, 300), fill=(96, 132, 72))
    d.rectangle((110, 90, 290, 230), fill=(190, 150, 110))
    d.polygon([(95, 95), (200, 30), (305, 95)], fill=(140, 60, 50))
    d.rectangle((180, 165, 220, 230), fill=(90, 60, 40))
    d.rectangle((125, 110, 275, 150), fill=(240, 240, 230))
    if with_label:
        d.text((132, 112), LABEL, fill=(20, 20, 20), font_size=30)
    return img


def jpeg_bytes(img, quality=90, **extra):
    out = io.BytesIO()
    img.save(out, "JPEG", quality=quality, **extra)
    return out.getvalue()


def segment(marker, payload):
    if len(payload) > 65533:
        raise ValueError("segment too long")
    return bytes([0xFF, marker]) + struct.pack(">H", len(payload) + 2) + payload


def exif_segment(artist, thumbnail):
    """A tiny little-endian TIFF: IFD0 holds Artist, IFD1 holds the thumbnail."""
    value = artist.encode("ascii") + b"\x00"
    ifd0_at = 8
    ifd0_size = 2 + 12 + 4
    value_at = ifd0_at + ifd0_size
    ifd1_at = value_at + len(value) + (len(value) & 1)
    ifd1_size = 2 + 12 * 3 + 4
    thumb_at = ifd1_at + ifd1_size
    tiff = b"II*\x00" + struct.pack("<I", ifd0_at)
    tiff += struct.pack("<H", 1) + struct.pack("<HHII", 0x013B, 2, len(value), value_at) + struct.pack("<I", ifd1_at)
    tiff += value + b"\x00" * (len(value) & 1)
    tiff += struct.pack("<H", 3)
    tiff += struct.pack("<HHIHH", 0x0103, 3, 1, 6, 0)           # Compression: JPEG
    tiff += struct.pack("<HHII", 0x0201, 4, 1, thumb_at)        # thumbnail offset
    tiff += struct.pack("<HHII", 0x0202, 4, 1, len(thumbnail))  # thumbnail length
    tiff += struct.pack("<I", 0) + thumbnail
    return segment(0xE1, b"Exif\x00\x00" + tiff)


def xmp_segment(note):
    packet = (
        '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">\n'
        ' <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
        '  <rdf:Description rdf:about=""\n'
        '    xmlns:dc="http://purl.org/dc/elements/1.1/"\n'
        '    xmlns:xmp="http://ns.adobe.com/xap/1.0/"\n'
        '    xmp:CreatorTool="Practice Editor 1.0">\n'
        '   <dc:description><rdf:Alt><rdf:li xml:lang="x-default">' + note + '</rdf:li></rdf:Alt></dc:description>\n'
        '  </rdf:Description>\n'
        ' </rdf:RDF>\n'
        '</x:xmpmeta>\n'
        '<?xpacket end="w"?>'
    )
    return segment(0xE1, b"http://ns.adobe.com/xap/1.0/\x00" + packet.encode("utf-8"))


def iptc_segment(caption, keyword):
    def dataset(number, value):
        return bytes([0x1C, 2, number]) + struct.pack(">H", len(value)) + value

    records = dataset(0, b"\x00\x04") + dataset(120, caption.encode("ascii")) + dataset(25, keyword.encode("ascii"))
    block = b"8BIM" + struct.pack(">H", 0x0404) + b"\x00\x00" + struct.pack(">I", len(records)) + records
    if len(records) & 1:
        block += b"\x00"
    return segment(0xED, b"Photoshop 3.0\x00" + block)


def icc_profile(note):
    """The sRGB profile from Pillow with its copyright text replaced."""
    data = bytearray(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    (count,) = struct.unpack_from(">I", data, 128)
    for i in range(count):
        sig, offset, size = struct.unpack_from(">4sII", data, 132 + 12 * i)
        if sig != b"cprt":
            continue
        if data[offset:offset + 4] != b"mluc":
            raise ValueError("unexpected copyright tag type")
        length, start = struct.unpack_from(">II", data, offset + 20)
        room = length // 2
        if len(note) > room:
            raise ValueError(f"the note must be at most {room} characters")
        data[offset + start:offset + start + length] = note.ljust(room).encode("utf-16-be")
        data[24:36] = struct.pack(">6H", *CREATION)  # fixed date, so the output never changes
        return bytes(data)
    raise ValueError("no copyright tag")


def build():
    thumb = picture(True)
    thumb.thumbnail((160, 120))
    main = jpeg_bytes(picture(False), icc_profile=icc_profile(NOTE_ICC))
    if main[2:4] != b"\xff\xe0":
        raise ValueError("expected a JFIF segment first")
    cut = 4 + struct.unpack(">H", main[4:6])[0]
    extra = (exif_segment(NOTE_EXIF, jpeg_bytes(thumb, quality=75)) + xmp_segment(NOTE_XMP)
             + iptc_segment(NOTE_IPTC, KEYWORD_IPTC) + segment(0xFE, NOTE_COM.encode("ascii")))
    return main[:cut] + extra + main[cut:]


if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "meta_demo.jpg"
    data = build()
    with open(name, "wb") as handle:
        handle.write(data)
    print(f"wrote {name} ({len(data)} bytes)")
