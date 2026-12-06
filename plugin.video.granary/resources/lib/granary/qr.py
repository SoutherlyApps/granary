"""QR codes drawn on the device (no online QR service sees the link): the
encoder is Project Nayuki's qrcodegen (MIT, qrcodegen.py), the PNG is
written with zlib."""

import struct
import zlib

from granary.qrcodegen import QrCode


def png(text, path, scale=10, border=4):
    """Write `text` as a black-on-white QR code PNG at `path`."""
    qr = QrCode.encode_text(text, QrCode.Ecc.MEDIUM)
    n = qr.get_size()
    side = (n + 2 * border) * scale
    rows = []
    for y in range(side):
        my = y // scale - border
        line = bytearray([0])                      # filter: none
        for x in range(side):
            mx = x // scale - border
            dark = 0 <= mx < n and 0 <= my < n and qr.get_module(mx, my)
            line.append(0 if dark else 255)
        rows.append(bytes(line))
    raw = b"".join(rows)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    head = struct.pack(">IIBBBBB", side, side, 8, 0, 0, 0, 0)    # 8-bit greyscale
    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(raw, 9))
                 + chunk(b"IEND", b""))
    return path
