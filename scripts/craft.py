"""Rewrites a Matroska file made by ffmpeg to use features ffmpeg does not write.

usage: craft.py lace IN OUT KIND GROUP   lace the second track (1 Xiph, 2 fixed, 3 EBML)
       craft.py zlib IN OUT              zlib-compress every subtitle track and the second one
       craft.py strip IN OUT             strip the first two bytes of every packet of the second track
"""
import sys, zlib

TOP_KEPT = (0x1549A966, 0x1654AE6B, 0x1043A770)


def vint(raw, at, keep):
    width = 9 - raw[at].bit_length()
    value = int.from_bytes(raw[at:at + width], "big")
    return value if keep else value & (1 << 7 * width) - 1, at + width


def element(raw, at):
    kind, at = vint(raw, at, True)
    size, at = vint(raw, at, False)
    return kind, size, at


def children(raw, at, end):
    while at < end:
        kind, size, body = element(raw, at)
        yield kind, at, body, body + size
        at = body + size


def coded(kind, body):
    return kind.to_bytes((kind.bit_length() + 7) // 8, "big") + (1 << 56 | len(body)).to_bytes(8, "big") + body


def size_vint(value):
    width = next(w for w in range(1, 9) if value < (1 << 7 * w) - 1)
    return (1 << 7 * width | value).to_bytes(width, "big")


def signed_vint(value):
    width = next(w for w in range(1, 9) if abs(value) < (1 << 7 * w - 1) - 1)
    return (1 << 7 * width | value + (1 << 7 * width - 1) - 1).to_bytes(width, "big")


def laced(frames, kind):
    sizes = [len(f) - 4 for f in frames]
    out = frames[0][:3] + bytes([frames[0][3] | kind << 1, len(frames) - 1])
    if kind == 1:
        out += b"".join(b"\xff" * (n // 255) + bytes([n % 255]) for n in sizes[:-1])
    if kind == 3:
        out += size_vint(sizes[0]) + b"".join(signed_vint(b - a) for a, b in zip(sizes[:-2], sizes[1:-1]))
    return out + b"".join(f[4:] for f in frames)


def lace_cluster(raw, at, end, kind, group):
    out, waiting = b"", []
    for name, start, body, stop in children(raw, at, end):
        if name == 0xA3 and raw[body] == 0x82:
            if kind == 2 and waiting and len(waiting[0]) != stop - body:
                out += coded(0xA3, laced(waiting, 2) if len(waiting) > 1 else waiting[0])
                waiting = []
            waiting.append(raw[body:stop])
            if len(waiting) == group:
                out += coded(0xA3, laced(waiting, kind))
                waiting = []
        else:
            if name == 0xA0:  # keeps the blocks of the track in order
                out += b"".join(coded(0xA3, frame) for frame in waiting)
                waiting = []
            out += raw[start:stop]
    return out + b"".join(coded(0xA3, frame) for frame in waiting)


def encoded_tracks(raw, at, end, mode, chosen):
    out = b""
    for name, start, body, stop in children(raw, at, end):
        entry = raw[body:stop]
        if name == 0xAE:
            parts = {k: raw[b:e] for k, _, b, e in children(raw, body, stop)}
            number, kind = parts[0xD7][0], parts[0x83][0]
            if number == 2 or mode == "zlib" and kind == 0x11:
                chosen[number] = b"" if mode == "zlib" else b"\x0b\x77"
                settings = b"" if mode == "zlib" else coded(0x4255, chosen[number])
                compression = coded(0x4254, b"\x00" if mode == "zlib" else b"\x03") + settings
                entry += coded(0x6D80, coded(0x6240, coded(0x5034, compression)))
        out += coded(name, entry)
    return out


def encode(block, chosen):
    number, at = vint(block, 0, False)
    if number not in chosen:
        return block
    head, data = block[:at + 3], block[at + 3:]
    if not chosen[number]:
        return head + zlib.compress(data)
    assert data.startswith(chosen[number])
    return head + data[len(chosen[number]):]


def encode_cluster(raw, at, end, chosen):
    out = b""
    for name, start, body, stop in children(raw, at, end):
        if name == 0xA3:
            out += coded(name, encode(raw[body:stop], chosen))
        elif name == 0xA0:
            out += coded(name, b"".join(coded(k, encode(raw[b:e], chosen) if k == 0xA1 else raw[b:e]) for k, _, b, e in children(raw, body, stop)))
        else:
            out += raw[start:stop]
    return out


def main():
    mode, source, target = sys.argv[1:4]
    raw = open(source, "rb").read()
    _, size, at = element(raw, 0)
    at += size
    out, chosen, body = raw[:at], {}, b""
    _, size, at = element(raw, at)
    for name, start, inner, stop in children(raw, at, at + size):
        if name == 0x1654AE6B and mode != "lace":
            body += coded(name, encoded_tracks(raw, inner, stop, mode, chosen))
        elif name in TOP_KEPT:
            body += raw[start:stop]
        elif name == 0x1F43B675 and mode == "lace":
            body += coded(name, lace_cluster(raw, inner, stop, int(sys.argv[4]), int(sys.argv[5])))
        elif name == 0x1F43B675:
            body += coded(name, encode_cluster(raw, inner, stop, chosen))
    open(target, "wb").write(out + coded(0x18538067, body))


main()
