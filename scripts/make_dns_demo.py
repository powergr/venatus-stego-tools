#!/usr/bin/env python3
"""Write a synthetic packet capture for the DNS tunneling article.

Usage: python make_dns_demo.py [outfile]

Writes dns_demo.pcap with DNS queries from one made-up client. Nothing is sent on a network.
The capture mixes:
  ordinary lookups       a few host names, repeated
  a cache-busting CDN    many unique hashed names (a harmless look-alike)
  a tunnel               a made-up text, compressed and base32 encoded into TXT queries
All names end in .example and all addresses come from the documentation ranges.
Standard library only. The output is the same on every run.
"""
import base64
import hashlib
import random
import struct
import sys
import zlib

CLIENT = bytes([192, 0, 2, 10])
RESOLVER = bytes([192, 0, 2, 53])
START = 1_796_800_000  # a fixed made-up time in December 2026
TUNNEL_DOMAIN = "sync-status.example"
CDN_DOMAIN = "fastcdn.example"
ORDINARY = ["www.shop.example", "mail.office.example", "api.weather.example", "news.paper.example",
            "static.shop.example", "login.office.example", "time.clock.example", "updates.vendor.example"]


def secret_text():
    lines = [f"record {n:03d}: shelf {chr(65 + n % 6)}{n % 9}, count {(n * 37) % 101}" for n in range(1, 101)]
    return ("PRACTICE DATA, NOT REAL\n" + "\n".join(lines) + "\n").encode("ascii")


def tunnel_names(data, label_len=50):
    """Split compressed, base32 encoded data into query names: <seq>.<chunk>.t.<domain>"""
    text = base64.b32encode(zlib.compress(data, 9)).decode("ascii").rstrip("=").lower()
    chunks = [text[i:i + label_len] for i in range(0, len(text), label_len)]
    return [f"{n:03d}.{chunk}.t.{TUNNEL_DOMAIN}" for n, chunk in enumerate(chunks)]


def qname(name):
    out = b""
    for label in name.split("."):
        raw = label.encode("ascii")
        if not 0 < len(raw) <= 63:
            raise ValueError("bad label length")
        out += bytes([len(raw)]) + raw
    return out + b"\x00"


def checksum(header):
    total = sum(struct.unpack(f">{len(header) // 2}H", header))
    total = (total & 0xFFFF) + (total >> 16)
    total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


def packet(ident, name, qtype, sport):
    dns = struct.pack(">HHHHHH", ident, 0x0100, 1, 0, 0, 0) + qname(name) + struct.pack(">HH", qtype, 1)
    udp = struct.pack(">HHHH", sport, 53, 8 + len(dns), 0) + dns
    ip = struct.pack(">BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), ident, 0, 64, 17, 0, CLIENT, RESOLVER)
    ip = ip[:10] + struct.pack(">H", checksum(ip)) + ip[12:]
    ethernet = bytes.fromhex("020000000053" "020000000010" "0800")
    return ethernet + ip + udp


def queries():
    """Return (seconds, name, qtype) rows, sorted by time."""
    rng = random.Random(2026)
    rows = []
    for _ in range(300):
        rows.append((rng.uniform(0, 600), rng.choice(ORDINARY), rng.choice([1, 1, 1, 28])))
    for n in range(60):
        digest = hashlib.sha256(f"asset-{n}".encode()).hexdigest()[:32]
        rows.append((rng.uniform(0, 600), f"{digest}.img.{CDN_DOMAIN}", 1))
    at = 100.0
    for name in tunnel_names(secret_text()):
        at += rng.uniform(0.8, 1.6)
        rows.append((at, name, 16))
    return sorted(rows)


def build():
    out = struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1)
    rng = random.Random(7)
    for seconds, name, qtype in queries():
        data = packet(rng.randrange(65536), name, qtype, rng.randrange(49152, 65536))
        whole = int(seconds)
        out += struct.pack("<IIII", START + whole, int((seconds - whole) * 1_000_000), len(data), len(data)) + data
    return out


if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "dns_demo.pcap"
    blob = build()
    with open(name, "wb") as handle:
        handle.write(blob)
    print(f"wrote {name} ({len(queries())} DNS queries, {len(blob)} bytes)")
