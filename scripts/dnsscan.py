#!/usr/bin/env python3
"""Summarise the DNS queries in a capture and rank domains that look like tunnels.

Usage:
    python dnsscan.py capture.pcap
    python dnsscan.py capture.pcap --names example.org
    python dnsscan.py capture.pcap --min-unique 20 --min-length 30 --min-entropy 3.5

Reads classic pcap files with Ethernet, IPv4 and UDP port 53. It does not read pcapng, TCP or
IPv6. It never sends anything. A flagged domain is a lead to check, not proof. Standard library only.
"""
import argparse
import collections
import math
import struct
import sys

TYPES = {1: "A", 2: "NS", 5: "CNAME", 10: "NULL", 12: "PTR", 15: "MX", 16: "TXT", 28: "AAAA", 33: "SRV",
         65: "HTTPS"}
MAX_PACKETS = 500_000


def packets(data):
    if len(data) < 24 or data[:4] not in (b"\xd4\xc3\xb2\xa1", b"\xa1\xb2\xc3\xd4"):
        raise ValueError("not a classic pcap file (pcapng is not supported)")
    e = "<" if data[:4] == b"\xd4\xc3\xb2\xa1" else ">"
    if struct.unpack_from(e + "I", data, 20)[0] != 1:
        raise ValueError("only Ethernet captures are supported")
    at, count = 24, 0
    while at + 16 <= len(data) and count < MAX_PACKETS:
        seconds, micro, size, _ = struct.unpack_from(e + "IIII", data, at)
        if at + 16 + size > len(data):
            raise ValueError("truncated packet record")
        yield seconds + micro / 1_000_000, data[at + 16:at + 16 + size]
        at += 16 + size
        count += 1


def parse_query(frame):
    """Return (name, type number) for a DNS query in this frame, or None."""
    if len(frame) < 14 + 20 + 8 + 12 or frame[12:14] != b"\x08\x00":
        return None
    ihl = (frame[14] & 0x0F) * 4
    if frame[14] >> 4 != 4 or ihl < 20 or frame[23] != 17:
        return None
    udp = 14 + ihl
    if len(frame) < udp + 20 or struct.unpack_from(">H", frame, udp + 2)[0] != 53:
        return None
    dns = frame[udp + 8:]
    flags, questions = struct.unpack_from(">HH", dns, 2)
    if flags & 0x8000 or questions < 1:
        return None
    labels, at = [], 12
    while at < len(dns) and dns[at]:
        size = dns[at]
        if size > 63 or at + 1 + size > len(dns):
            return None
        labels.append(dns[at + 1:at + 1 + size].decode("ascii", "replace").lower())
        at += 1 + size
    if at + 5 > len(dns) or not labels:
        return None
    return ".".join(labels), struct.unpack_from(">H", dns, at + 1)[0]


def registered_domain(name):
    """The last two labels. A real tool uses the Public Suffix List, so co.uk style names group wrongly here."""
    return ".".join(name.split(".")[-2:])


def entropy(text):
    if not text:
        return 0.0
    counts = collections.Counter(text)
    return -sum(c / len(text) * math.log2(c / len(text)) for c in counts.values())


def read_queries(data):
    rows = []
    for when, frame in packets(data):
        found = parse_query(frame)
        if found:
            rows.append((when, *found))
    return rows


def summarise(rows):
    groups = collections.defaultdict(list)
    for when, name, qtype in rows:
        groups[registered_domain(name)].append((when, name, qtype))
    out = []
    for domain, items in groups.items():
        subs = {name[:-len(domain) - 1] for _, name, _ in items if name != domain}
        joined = [s.replace(".", "") for s in subs]
        out.append({
            "domain": domain,
            "queries": len(items),
            "unique": len(subs),
            "length": sum(map(len, joined)) / len(joined) if joined else 0.0,
            "entropy": sum(map(entropy, joined)) / len(joined) if joined else 0.0,
            "types": collections.Counter(TYPES.get(t, str(t)) for _, _, t in items),
        })
    return sorted(out, key=lambda r: (-r["unique"] * r["length"], r["domain"]))


def flags(row, min_unique, min_length, min_entropy):
    found = []
    if row["unique"] >= min_unique:
        found.append("many-names")
    if row["length"] >= min_length:
        found.append("long")
    if row["entropy"] >= min_entropy:
        found.append("random-looking")
    odd = row["types"]["TXT"] + row["types"]["NULL"]
    if row["queries"] >= min_unique and odd / row["queries"] > 0.5:
        found.append("mostly-TXT/NULL")
    return found


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file")
    p.add_argument("--names", help="print the query names under this domain, in time order")
    p.add_argument("--min-unique", type=int, default=20)
    p.add_argument("--min-length", type=float, default=30)
    p.add_argument("--min-entropy", type=float, default=3.5)
    args = p.parse_args(argv)
    try:
        with open(args.file, "rb") as handle:
            rows = read_queries(handle.read())
    except (OSError, ValueError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    clean = lambda s: "".join(c if c.isprintable() else "?" for c in s)
    if args.names:
        for _, name, qtype in rows:
            if registered_domain(name) == args.names.lower():
                print(f"{TYPES.get(qtype, qtype)!s:5} {clean(name)}")
        return 0
    print(f"{len(rows)} queries")
    print(f"{'domain':24} {'queries':>7} {'unique':>6} {'avg len':>7} {'entropy':>7}  {'types':16} flags")
    for r in summarise(rows):
        types = " ".join(f"{k}:{v}" for k, v in sorted(r["types"].items()))
        marks = ", ".join(flags(r, args.min_unique, args.min_length, args.min_entropy)) or "-"
        print(f"{clean(r['domain'])[:24]:24} {r['queries']:7d} {r['unique']:6d} {r['length']:7.1f} "
              f"{r['entropy']:7.2f}  {types:16} {marks}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
