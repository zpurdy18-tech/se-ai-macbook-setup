#!/usr/bin/env python3
"""
Generates JARVIS's icon — a small cyan reactor on dark navy, matching the
UI's theme — at every size the app bundle and the web manifest need.
Pure standard library: a hand-rolled PNG encoder plus a hand-rolled .icns
packer (macOS has accepted plain PNG data inside .icns type codes since
10.7, so no `iconutil`/Pillow/ImageMagick dependency is needed).

Run once from anywhere: `python3 mac/make_icon.py`. Deterministic — same
output every run, nothing to seed.
"""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
JARVIS_DIR = HERE.parent
ASSETS_DIR = JARVIS_DIR / "ui" / "assets"

BG = (8, 13, 22)
ACCENT = (79, 214, 255)

# (size, icns type code) - macOS's documented PNG-backed icns entries.
ICNS_SIZES = [
    (16, "icp4"),
    (32, "icp5"),
    (64, "icp6"),
    (128, "ic07"),
    (256, "ic08"),
    (512, "ic09"),
    (1024, "ic10"),
]
WEB_SIZES = {
    "icon-192.png": 192,
    "icon-512.png": 512,
    "apple-touch-icon.png": 180,
}


def render_rgba(size: int) -> bytes:
    w = h = size
    buf = bytearray(w * h * 4)
    cx, cy = w / 2, h / 2
    corner_r = size * 0.22
    ring_r = size * 0.34
    ring_w = max(1.0, size * 0.022)
    core_r = size * 0.15

    for y in range(h):
        dy_edge = corner_r - y if y < corner_r else (y - (h - corner_r) if y > h - corner_r else 0)
        row = y * w * 4
        for x in range(w):
            dx_edge = corner_r - x if x < corner_r else (x - (w - corner_r) if x > w - corner_r else 0)
            if dx_edge > 0 and dy_edge > 0 and math.hypot(dx_edge, dy_edge) > corner_r:
                idx = row + x * 4
                buf[idx:idx + 4] = b"\x00\x00\x00\x00"
                continue

            dxc, dyc = x - cx, y - cy
            dist = math.hypot(dxc, dyc)

            glow = max(0.0, 1 - dist / (size * 0.46)) ** 2 * 0.55
            ring = max(0.0, 1 - abs(dist - ring_r) / ring_w) * 0.9
            core = max(0.0, 1 - dist / core_r) ** 1.4 if dist < core_r * 1.6 else 0.0
            intensity = min(1.0, glow + ring + core)

            r = int(BG[0] + (ACCENT[0] - BG[0]) * intensity)
            g = int(BG[1] + (ACCENT[1] - BG[1]) * intensity)
            b = int(BG[2] + (ACCENT[2] - BG[2]) * intensity)
            idx = row + x * 4
            buf[idx:idx + 4] = bytes((r, g, b, 255))
    return bytes(buf)


def encode_png(size: int, rgba: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    raw = bytearray()
    stride = size * 4
    for y in range(size):
        raw.append(0)  # filter type: none
        raw.extend(rgba[y * stride:(y + 1) * stride])

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw), 9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", idat)
        + chunk(b"IEND", b"")
    )


def build_icns(renders: dict[int, bytes]) -> bytes:
    entries = bytearray()
    for size, code in ICNS_SIZES:
        png = renders[size]
        entries += code.encode("ascii") + struct.pack(">I", 8 + len(png)) + png
    body = b"icns" + struct.pack(">I", 8 + len(entries)) + bytes(entries)
    return body


def main():
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    sizes_needed = sorted(set([s for s, _ in ICNS_SIZES] + list(WEB_SIZES.values())))
    renders = {}
    print(f"Rendering {len(sizes_needed)} sizes: {sizes_needed}")
    for size in sizes_needed:
        renders[size] = encode_png(size, render_rgba(size))

    for filename, size in WEB_SIZES.items():
        path = ASSETS_DIR / filename
        path.write_bytes(renders[size])
        print(f"  wrote {path.relative_to(JARVIS_DIR)}")

    icns_path = HERE / "AppIcon.icns"
    icns_path.write_bytes(build_icns(renders))
    print(f"  wrote {icns_path.relative_to(JARVIS_DIR)} ({icns_path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
