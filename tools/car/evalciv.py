#!/usr/bin/env python3
"""evalciv.py - measure pc_bank's colour reduction on the real PC pages, no bake.

Runs the same calls build_assets makes and scores every page against the
original art, in Oklab x100 (1 ~ a just-visible step):

    civ     the shared 8-bit traffic pages, all CIV_PALETTES paints
            (Miami 64/65, Newcastle 9/10), via civ_variant_images
    cop     the Miami cop pages, palette 0, via rect_rows + prequantize
    player  a few 16-bit player-car pages, via _keep_clear

Columns: px = per texel vs the original; blur = both blurred with a
gaussian of sigma 1 texel first, so a dither counts as the colour it
averages to; view = output vs the original seen through a [1 2 1] tent
(what the PC game's bilinear filter shows), mean / p95 / % of texels over 5.

px and blur are the gate. view is reported only: it scores an exact copy of
the original at about 5.8 on the civ pages, so it rewards blurring the art.

    python evalciv.py                       # table to stdout
    python evalciv.py --out DIR --tag base  # + DIR/<tag>_<level>_<kind>_p<page>_paint<k>.png
    python evalciv.py --json base.json      # keep the rows
    python evalciv.py --gate base.json      # exit 1 if px or blur got worse on any page,
                                            # a row went over 16 colours or lost 1:1
"""

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "common"))

import numpy as np                 # noqa: E402
from PIL import Image              # noqa: E402

import pclev                       # noqa: E402
import pc_export_all as pcx        # noqa: E402
import pc_bank as pb               # noqa: E402

DEFAULT_LEVELS = pb.DEFAULT_LEVELS
# NC_01.lev's pages sit 11286 bytes later than page_layout assumes (measured
# by aligning pages 8 and 27 with their texture rects); used only when
# pc_export_all does not carry the shift itself
NC_PAGE_SHIFT = 11286
LEVELS = [("miami", "miami_01.lev", "Miami.d3d", {"civ": (64, 65), "cop": (29, 64, 65),
                                                  "player": (66, 134)}),
          ("nc", "NC_01.lev", "NC_01.d3d", {"civ": (9, 10), "player": (8, 27)})]

_M = np.array([[.4122214708, .5363325363, .0514459929], [.2119034982, .6806995451, .1073969566],
               [.0883024619, .2817188376, .6299787005]])
_K = np.array([[.2104542553, .7936177850, -.0040720468], [1.9779984951, -2.4285922050, .4505937099],
               [.0259040371, .7827717662, -.8086757660]])


def oklab(rgb):
    """sRGB 0-255 (..., 3) -> Oklab x100."""
    c = np.asarray(rgb, float) / 255
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    return np.cbrt(c @ _M.T) @ _K.T * 100


def tent(a):
    p = np.pad(a, ((1, 1), (1, 1), (0, 0)), mode="edge")
    h = (p[:, :-2] + 2 * p[:, 1:-1] + p[:, 2:]) / 4
    return (h[:-2] + 2 * h[1:-1] + h[2:]) / 4


_G1 = np.exp(-np.arange(-3, 4) ** 2 / 2.0)
_G1 /= _G1.sum()


def gauss1(a):
    """(h, w, 3) blurred with a separable gaussian, sigma 1 texel, edges held."""
    p = np.pad(a, ((3, 3), (3, 3), (0, 0)), mode="edge")
    h = sum(g * p[:, i:i + a.shape[1]] for i, g in enumerate(_G1))
    return sum(g * h[i:i + a.shape[0]] for i, g in enumerate(_G1))


def score(orig, quant, mask):
    """(px, blur, view mean, view p95, view % > 5) over the masked texels."""
    a = np.array(orig.convert("RGB"), float)
    b = np.array(quant.convert("RGB"), float)
    la, lb = oklab(a), oklab(b)
    px = np.sqrt(((la - lb) ** 2).sum(-1))[mask].mean()
    blur = np.sqrt(((oklab(gauss1(a)) - oklab(gauss1(b))) ** 2).sum(-1))[mask].mean()
    v = np.sqrt(((tent(la) - lb) ** 2).sum(-1))[mask]
    return px, blur, v.mean(), np.percentile(v, 95), (v > 5).mean() * 100


def row_check(imgs, rects, ids):
    """(max colours in any row of paint 0, every paint maps paint-0 colours 1:1)."""
    arr = [np.array(i.convert("RGB")).astype(int) for i in imgs]
    most, ok = 0, True
    for gid in sorted(set(ids)):
        rs = [r for r, g in zip(rects, ids) if g == gid]
        keys = [np.concatenate([(a[y:y + h, x:x + w] * [65536, 256, 1]).sum(-1).ravel()
                                for x, y, w, h in rs]) for a in arr]
        u, inv = np.unique(keys[0], return_inverse=True)
        most = max(most, len(u))
        for k in keys[1:]:
            pairs = np.unique(inv * (1 << 24) + k)
            ok &= len(pairs) == len(u)
    return most, bool(ok)


def page_offsets(lev, d3d, level_file):
    offs = pcx.page_layout(lev, set(d3d))
    if level_file.lower() == "nc_01.lev" and not getattr(pcx, "LEVEL_PAGE_SHIFT", None):
        offs = {p: (o + NC_PAGE_SHIFT, e) for p, (o, e) in offs.items()}
    return offs


def run(levels_dir, out=None, tag="run", only=None):
    rows = []
    for lname, lfile, dfile, kinds in LEVELS:
        lev = pclev.Level(os.path.join(levels_dir, lfile))
        d3d = pcx.parse_d3d(os.path.join(levels_dir, dfile))
        offs = page_offsets(lev, d3d, lfile)
        pals = pcx.load_palettes(lev)
        ts, to = pclev.lump_of(lev.lumps, 5)
        names = pclev.texture_names(lev.blob, to, ts)
        for kind, pages in kinds.items():
            if only and kind not in only:
                continue
            for p in pages:
                t = time.time()
                off, _is8 = offs[p]
                rects = [(x, y, w + 1, h + 1) for _n, pp, x, y, w, h in names if pp == p]
                if kind == "civ":
                    v = pb.CIV_PALETTES
                    raws = [pb._opaque(pcx.decode8(lev.blob, off, pals[i % 30])) for i in v]
                    rects, ids = pb.rect_rows(names, p, raws[0], rows=pb.CIV_ROWS,
                                              protect=pb.CIV_PROTECT)
                    outs = pb.civ_variant_images(lev.blob, off, pals, v, rects, ids)
                elif kind == "cop":
                    raws = [pb._opaque(pcx.decode8(lev.blob, off, pals[0]))]
                    rects, ids = pb.rect_rows(names, p, raws[0])
                    outs = [pb.prequantize(raws[0], rects, ids)]
                else:
                    raw = pcx.decode16(lev.blob, off)
                    raws = [pb._opaque(raw)]
                    rects, ids = pb.rect_rows(names, p, raws[0])
                    outs = [pb._keep_clear(raw, raws[0], rects, ids)]
                mask = np.zeros((256, 256), bool)
                for x, y, w, h in rects:
                    mask[y:y + h, x:x + w] = True
                s = np.mean([score(r, o, mask) for r, o in zip(raws, outs)], 0)
                most, ok = row_check(outs, rects, ids)
                rows.append({"level": lname, "kind": kind, "page": p, "paints": len(raws),
                             "rects": len(rects), "rows": len(set(ids)),
                             "px": s[0], "blur": s[1], "view": s[2], "p95": s[3],
                             "over5": s[4], "max_cols": most, "consistent": ok,
                             "secs": time.time() - t})
                if out:
                    os.makedirs(out, exist_ok=True)
                    for k in sorted({0, min(2, len(outs) - 1)}):
                        outs[k].convert("RGB").save(os.path.join(
                            out, "%s_%s_%s_p%d_paint%d.png" % (tag, lname, kind, p, k)))
                        raws[k].convert("RGB").save(os.path.join(
                            out, "orig_%s_%s_p%d_paint%d.png" % (lname, kind, p, k)))
    return rows


GATE_TOL = 0.02     # px / blur may move this much (k-means seeds, rounding)


def gate(rows, base):
    """Problems against a --json run: px or blur worse than GATE_TOL, a row over
    16 colours, or paints that were 1:1 and are not. view never gates."""
    old = {(r["level"], r["kind"], r["page"]): r for r in base}
    bad = []
    for r in rows:
        name = "%s %s %d" % (r["level"], r["kind"], r["page"])
        o = old.get((r["level"], r["kind"], r["page"]))
        if r["max_cols"] > 16:
            bad.append("%s: a row has %d colours" % (name, r["max_cols"]))
        if o is None:
            continue
        for col in ("px", "blur"):
            if r[col] > o[col] + GATE_TOL:
                bad.append("%s: %s %.2f -> %.2f" % (name, col, o[col], r[col]))
        if o["consistent"] and not r["consistent"]:
            bad.append("%s: paints no longer 1:1" % name)
    return bad


def table(rows, tag=""):
    lines = ["| %s level | kind | page | rects/rows | px | blur s1 | view | view p95 | view >5 | cols<=16 | 1:1 paints |" % tag,
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append("| %s | %s | %d | %d/%d | %.2f | %.2f | %.2f | %.2f | %.1f%% | %s | %s |" % (
            r["level"], r["kind"], r["page"], r["rects"], r["rows"], r["px"], r["blur"],
            r["view"], r["p95"], r["over5"], "yes" if r["max_cols"] <= 16 else "NO %d" % r["max_cols"],
            "yes" if r["consistent"] else "NO"))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--levels", default=DEFAULT_LEVELS)
    ap.add_argument("--out", help="write each page's output (and the original) as PNG here")
    ap.add_argument("--tag", default="run")
    ap.add_argument("--json", help="also write the rows as JSON")
    ap.add_argument("--only", help="comma list of civ,cop,player")
    ap.add_argument("--gate", help="a --json run to hold px and blur against")
    args = ap.parse_args(argv)
    rows = run(args.levels, args.out, args.tag, args.only and args.only.split(","))
    print(table(rows, args.tag))
    if args.json:
        json.dump(rows, open(args.json, "w"), indent=1)
    if args.gate:
        bad = gate(rows, json.load(open(args.gate)))
        print("gate: " + ("ok" if not bad else "FAIL\n  " + "\n  ".join(bad)))
        return 1 if bad else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
