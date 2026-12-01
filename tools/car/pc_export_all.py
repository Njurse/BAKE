#!/usr/bin/env python3
"""pc_export_all.py - export every Driver 1 PC car (CLEAN) from a level.

For each car it writes an OBJ (materials set<N>_id0 / flat) and the car's
texture page(s) as PNG, plus index.json. Read-only against the install.

The page layout (Miami) is 30 x 256 x 4-byte XRGB palettes, then pages 0..136
of 64 KB (8-bit) or 128 KB (16-bit). The 8-bit set is the .d3d page list minus
the four 16-bit player-car pages it wrongly lists (70, 71, 116, 117) plus the
8-bit taxi page 66 it omits.
"""
import argparse
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pclev  # noqa: E402
from PIL import Image  # noqa: E402

D3D_8BIT_SPURIOUS = {70, 71, 116, 117}
D3D_8BIT_EXTRA = {66}
CAR_PREFIX = ("PLAYERCAR", "CIVCAR", "COPCAR")


def rgb555(v):
    return ((v & 31) << 3, ((v >> 5) & 31) << 3, ((v >> 10) & 31) << 3)


def decode16(blob, off):
    img = Image.new("RGB", (256, 256))
    px = img.load()
    for y in range(256):
        base = off + y * 512
        for x in range(256):
            px[x, y] = rgb555(struct.unpack_from("<H", blob, base + x * 2)[0])
    return img


def decode8(blob, off, pal):
    img = Image.new("RGB", (256, 256))
    px = img.load()
    for y in range(256):
        base = off + y * 256
        for x in range(256):
            px[x, y] = pal[blob[base + x]]
    return img


def parse_d3d(path):
    """{page: [palette indices]} from the .d3d."""
    if not path or not os.path.exists(path):
        return {}
    d = open(path, "rb").read()
    if len(d) < 4:
        return {}
    ints = struct.unpack("<%di" % (len(d) // 4), d)
    count = ints[0]
    out = {}
    i = 1
    for _ in range(count):
        if i + 1 > len(ints):
            break
        page = ints[i]
        npal = ints[i + 1]
        out[page] = list(ints[i + 2:i + 2 + npal])
        i += 2 + npal
    return out


def load_palettes(level):
    tex = pclev.lump_of(level.lumps, pclev.LUMP_TEXTURES)
    base = tex[1] + 4
    pals = []
    for p in range(30):
        pal = []
        for k in range(256):
            b = struct.unpack_from("<I", level.blob, base + p * 1024 + k * 4)[0]
            pal.append(((b >> 16) & 255, (b >> 8) & 255, b & 255))
        pals.append(pal)
    return pals


def page_layout(level, d3d_pages):
    tex = pclev.lump_of(level.lumps, pclev.LUMP_TEXTURES)
    start = tex[1] + 4 + 30 * 1024
    eight = (set(d3d_pages) - D3D_8BIT_SPURIOUS) | D3D_8BIT_EXTRA
    offsets = {}
    off = start
    for p in range(137):
        offsets[p] = (off, p in eight)
        off += 65536 if p in eight else 131072
    return offsets


def is_clean_car(name):
    return name.startswith(CAR_PREFIX) and name.endswith("CLEAN")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("level", help="a Driver 1 PC .lev file")
    ap.add_argument("-o", "--out", required=True, help="output folder")
    ap.add_argument("--d3d", help="the matching .d3d (default: sibling guess)")
    args = ap.parse_args(argv)

    lev = pclev.Level(args.level)
    d3d_path = args.d3d
    if not d3d_path:
        guess = {"miami_01": "Miami.d3d", "frisco_01": "Frisco.d3d",
                 "la_01": "La.d3d", "NY_01": "newyork.d3d",
                 "NC_01": "NC_01.d3d", "iview": "iview.d3d",
                 "train": "train.d3d", "flat": "flat.d3d"}
        stem = os.path.basename(args.level).rsplit(".", 1)[0].lower()
        for k, v in guess.items():
            if stem.startswith(k.lower()):
                d3d_path = os.path.join(os.path.dirname(args.level), v)
                break
    d3d = parse_d3d(d3d_path)
    offsets = page_layout(lev, set(d3d))
    palettes = load_palettes(lev)

    os.makedirs(args.out, exist_ok=True)
    cars = [m for m in lev.models if is_clean_car(m.name)]
    index = []
    for m in cars:
        verts, norms, faces, _tex = lev.effective(m)
        pages = []
        for f in faces:
            if f.kind in ("GT3", "GT4", "FT3", "FT4") and f.texture \
                    and f.texture not in pages:
                pages.append(f.texture)
        setmap = {p: i + 1 for i, p in enumerate(sorted(pages))}
        obj = os.path.join(args.out, m.name + ".obj")
        pclev.write_obj(obj, verts, norms, faces, name=m.name, setmap=setmap)
        page_info = []
        for p in sorted(pages):
            off, is8 = offsets.get(p, (None, False))
            if off is None:
                continue
            if is8:
                pi = (d3d.get(p) or [1])[0]
                pal = palettes[pi % 30]
                img = decode8(lev.blob, off, pal)
                ptype = "8bit pal%d" % (pi % 30)
            else:
                img = decode16(lev.blob, off)
                ptype = "16bit"
            png = os.path.join(args.out, "%s_PAGE_%d.png" % (m.name, p))
            img.save(png)
            page_info.append({"page": p, "type": ptype,
                              "png": os.path.basename(png),
                              "offset": off})
        index.append({"name": m.name, "model_index": m.index,
                      "verts": len(verts), "faces": len(faces),
                      "pages": page_info, "obj": os.path.basename(obj)})
        print("  %-20s %3d verts %3d faces  pages %s"
              % (m.name, len(verts), len(faces),
                 ", ".join("%d(%s)" % (p["page"], p["type"]) for p in page_info)))

    with open(os.path.join(args.out, "index.json"), "w") as fh:
        json.dump({"level": os.path.basename(args.level),
                   "d3d": os.path.basename(d3d_path) if d3d_path else None,
                   "cars": index}, fh, indent=2)
    print("\nexported %d CLEAN cars to %s" % (len(cars), args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
