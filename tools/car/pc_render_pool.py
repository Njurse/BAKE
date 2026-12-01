#!/usr/bin/env python3
"""Build pool.json + geom records + TGA pages for textured.py from the PC cars.

--uv-order reversed swaps each face's UV list (tri uv2,uv1,uv0; quad
uv3..uv0) to match the loader struct's 'texcoord1 = vertex N' note.
"""
import argparse
import json
import os
import struct
import sys

sys.path.insert(0, "C:/Users/Jaret/Documents/Projects/JERICHO/JERICHO/MODS/bake/tools/car")
import pclev
from PIL import Image
from pc_export_all import parse_d3d, page_layout, decode16, is_clean_car

LEV = "F:/Games/Driver You Are The Wheelman/Levels/miami_01.lev"
D3D = "F:/Games/Driver You Are The Wheelman/Levels/Miami.d3d"
BASE = "C:/Users/Jaret/Documents/Projects/JERICHO/tmp/pc_d1"
SCALE = 0.68267
PAGE_KINDS = ("GT3", "GT4", "FT3", "FT4")


def write_tga(path, img):
    w, h = img.size
    px = img.load()
    header = struct.pack("<BBBHHBHHHHBB", 0, 0, 2, 0, 0, 0, 0, 0, w, h, 24, 0x20)
    data = bytearray()
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y][:3]
            data += bytes((b, g, r))
    with open(path, "wb") as fh:
        fh.write(header + bytes(data))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--uv-order", choices=("forward", "reversed"), default="forward")
    ap.add_argument("--uv-flip", choices=("none", "v", "u", "both"), default="none")
    ap.add_argument("--uv-offset", default="0,0", help="du,dv added to every uv")
    ap.add_argument("--out", default=os.path.join(BASE, "render_all"))
    args = ap.parse_args(argv)
    out = args.out
    lev = pclev.Level(LEV)
    d3d = parse_d3d(D3D)
    offsets = page_layout(lev, set(d3d))
    pages_root = os.path.join(out, "pages")
    geom_dir = os.path.join(out, "geom")
    os.makedirs(pages_root, exist_ok=True)
    os.makedirs(geom_dir, exist_ok=True)
    cars = [m for m in lev.models if is_clean_car(m.name)]
    manifest = {"version": 1, "items": []}
    for m in cars:
        verts, _n, faces, _t = lev.effective(m)
        pages = sorted(set(f.texture for f in faces
                           if f.kind in PAGE_KINDS and f.texture))
        setmap = {p: i + 1 for i, p in enumerate(pages)}
        polys = []
        for f in faces:
            if f.kind not in PAGE_KINDS or not f.uv:
                continue
            uv = [list(q) for q in f.uv]
            ofu, ofv = [int(x) for x in args.uv_offset.split(",")]
            out_uv = []
            for (u, v) in uv:
                uu, vv = u, v
                if args.uv_flip in ("v", "both"):
                    vv = 255 - vv
                if args.uv_flip in ("u", "both"):
                    uu = 255 - uu
                out_uv.append([(uu + ofu) & 0xFF, (vv + ofv) & 0xFF])
            uv = out_uv
            if args.uv_order == "reversed":
                uv = uv[::-1]
            polys.append({"v": list(f.v), "uv": uv,
                          "set": setmap[f.texture], "id": 0})
        geom = {"name": m.name, "scale": SCALE,
                "sources": [[m.name, m.index, "clean"]],
                "vertices": [list(v) for v in verts], "polys": polys}
        with open(os.path.join(geom_dir, m.name + "_geom.json"), "w") as fh:
            json.dump(geom, fh)
        manifest["items"].append({"geom": "geom/%s_geom.json" % m.name})
        td = os.path.join(pages_root, m.name + "_textures")
        os.makedirs(td, exist_ok=True)
        for p in pages:
            off, _is8 = offsets[p]
            img = decode16(lev.blob, off)
            write_tga(os.path.join(td, "PAGE_%d.tga" % setmap[p]), img)
    with open(os.path.join(out, "pool.json"), "w") as fh:
        json.dump(manifest, fh)
    print("wrote %s/pool.json (%d cars, uv-order=%s)" % (out, len(cars), args.uv_order))


if __name__ == "__main__":
    main()
