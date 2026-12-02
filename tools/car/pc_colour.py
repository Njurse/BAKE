#!/usr/bin/env python3
"""pc_colour.py - turn a full-colour PC car page into <= 16 colours per CLUT row.

One small, swappable module (pc_bank.py only calls `group_rects` and
`quantize_page`). Everything you might want to tune is in `Config`; the scorer
at the bottom measures any change in seconds, without a bake:

    python pc_colour.py --assets JERICHO/MODS/carhacks/assets/pccars
    python pc_colour.py --assets ... --set dither=bayer --set count_power=0.4

The job, in order:
  1. `group_rects`   pages are cut into the PC texture-name rects (panels); rects
                     are merged into at most `rows` groups, always joining the two
                     whose shared row loses the least. A group = one texture id =
                     one CLUT row in the bank.
  2. `build_palette` the group's `colours` colours (k-means, in Lab, rare colours
                     softened-in so glass tints, lights and trim are kept).
  3. `quantize_page` each rect is mapped to its group's palette with error
                     diffusion (or ordered dither, or none).
Palette entries are 5-bit steps and never (0,0,0): exact black is the engine's
transparent texel.
"""

import argparse
import dataclasses
import glob
import os
import sys

import numpy as np
from PIL import Image


@dataclasses.dataclass
class Config:
    rows: int = 12              # CLUT rows (texture ids) per page; the engine copes with 27 (Firebird bank)
    colours: int = 16           # entries per row
    count_power: float = 0.7    # 1 = pixel-count weighted, 0 = every colour equal
    space: str = "lab"          # "lab" (perceptual) or "rgb"
    iters: int = 20             # k-means steps for the final palette
    group_iters: int = 8        # k-means steps when scoring a merge (speed)
    dither: str = "fs"          # "fs" (error diffusion), "bayer", "none"
    fs_strength: float = 0.7    # 0..1 share of the error that is diffused
    bayer_strength: float = 14.0
    seed: int = 5
    rescue: int = 4             # accent colours rescued per row (0 = off)
    rescue_de: float = 14.0     # a colour this far (dE) from its palette is rescued
    rescue_px: int = 6          # ...if at least this many pixels use it

    def override(self, text):
        for item in text:
            key, _, val = item.partition("=")
            cur = getattr(self, key)
            setattr(self, key, type(cur)(val))
        return self


DEFAULT = Config()


# --------------------------------------------------------------------------- colour
def _lin(c):
    c = c / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def rgb_to_lab(rgb):
    """(..., 3) 0..255 -> (..., 3) CIE Lab (D65)."""
    rgb = np.asarray(rgb, float)
    lin = _lin(rgb)
    m = np.array([[0.4124564, 0.3575761, 0.1804375],
                  [0.2126729, 0.7151522, 0.0721750],
                  [0.0193339, 0.1191920, 0.9503041]])
    xyz = lin @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16.0 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]),
                     200 * (f[..., 1] - f[..., 2])], -1)


def lab_to_rgb(lab):
    lab = np.asarray(lab, float)
    fy = (lab[..., 0] + 16) / 116
    fx = fy + lab[..., 1] / 500
    fz = fy - lab[..., 2] / 200
    f = np.stack([fx, fy, fz], -1)
    xyz = np.where(f ** 3 > 0.008856, f ** 3, (f - 16.0 / 116) / 7.787)
    xyz = xyz * np.array([0.95047, 1.0, 1.08883])
    m = np.linalg.inv(np.array([[0.4124564, 0.3575761, 0.1804375],
                                [0.2126729, 0.7151522, 0.0721750],
                                [0.0193339, 0.1191920, 0.9503041]]))
    lin = np.clip(xyz @ m.T, 0, 1)
    c = np.where(lin <= 0.0031308, lin * 12.92, 1.055 * lin ** (1 / 2.4) - 0.055)
    return np.clip(c * 255.0, 0, 255)


def _feat(rgb, cfg):
    """Colour -> the space distances are measured in."""
    if cfg.space == "lab":
        return rgb_to_lab(rgb)
    return np.asarray(rgb, float) * np.array([0.6, 1.0, 0.45])


def _unfeat(f, cfg):
    if cfg.space == "lab":
        return lab_to_rgb(f)
    return np.asarray(f, float) / np.array([0.6, 1.0, 0.45])


def snap_palette(rgb):
    """5-bit steps, kept off (0,0,0), duplicates dropped."""
    p = np.clip(np.round(np.asarray(rgb, float) / 8.0) * 8, 8, 248).astype(np.uint8)
    return np.unique(p, axis=0)


# --------------------------------------------------------------------------- palette
def _unique(px):
    """Unique 5-bit-snapped colours of a pixel block + counts."""
    s = px.reshape(-1, 3).astype(int) >> 3
    keys = s[:, 0] * 1024 + s[:, 1] * 32 + s[:, 2]
    u, c = np.unique(keys, return_counts=True)
    col = np.stack([u // 1024, (u // 32) % 32, u % 32], 1) * 8.0 + 4
    return col, c.astype(float)


def _kmeans(feat, w, k, iters, seed):
    """Weighted k-means (kmeans++ start). Returns (centres, total weighted error)."""
    n = len(feat)
    if n <= k:
        return feat.copy(), 0.0
    rng = np.random.RandomState(seed)
    cent = [feat[rng.choice(n, p=w / w.sum())]]
    for _ in range(k - 1):
        d = np.min([((feat - c) ** 2).sum(1) for c in cent], axis=0)
        pr = d * w
        cent.append(feat[rng.choice(n, p=pr / pr.sum())] if pr.sum() else feat[0])
    cent = np.array(cent)
    for _ in range(iters):
        lab = (((feat[:, None, :] - cent[None]) ** 2).sum(-1)).argmin(1)
        for j in range(k):
            m = lab == j
            if m.any():
                cent[j] = (feat[m] * w[m, None]).sum(0) / w[m].sum()
    err = float((((feat[:, None, :] - cent[None]) ** 2).sum(-1).min(1) * w).sum())
    return cent, err


def build_palette(col, cnt, cfg=DEFAULT, iters=None):
    """(palette uint8 (<=colours, 3), error) for colours `col` with counts `cnt`."""
    feat = _feat(col, cfg)
    w = cnt ** cfg.count_power
    cent, err = _kmeans(feat, w, cfg.colours,
                        cfg.iters if iters is None else iters, cfg.seed)
    if cfg.rescue and len(feat) > cfg.colours:
        cent = _rescue(feat, cnt, w, cent, cfg)
    return snap_palette(_unfeat(cent, cfg)), err


def _rescue(feat, cnt, w, cent, cfg):
    """Give lights, glass tints and trim a palette entry of their own.

    k-means follows pixel counts, so a small saturated patch (an amber
    indicator, a red tail light, a blue badge) lands in the nearest body
    colour. Repeatedly: find the colour the palette serves worst (delta-E above
    `rescue_de`, used by >= `rescue_px` pixels), and swap it in for the entry
    that carries the least weight. The entries are then settled with a few
    k-means steps that keep the rescued colours fixed.
    """
    cent = cent.copy()
    pinned = np.zeros(len(cent), bool)
    for _ in range(cfg.rescue):
        d = (((feat[:, None, :] - cent[None]) ** 2).sum(-1))
        near = d.argmin(1)
        de = np.sqrt(d.min(1))
        bad = np.where((de > cfg.rescue_de) & (cnt >= cfg.rescue_px))[0]
        if not len(bad):
            break
        # the worst-served colour, weighted a little by how many pixels it is
        pick = bad[np.argmax(de[bad] * np.sqrt(cnt[bad]))]
        use = np.bincount(near, weights=w, minlength=len(cent))
        use[pinned] = np.inf
        victim = int(use.argmin())
        cent[victim] = feat[pick]
        pinned[victim] = True
        for _ in range(2):          # settle the free entries only
            lab = (((feat[:, None, :] - cent[None]) ** 2).sum(-1)).argmin(1)
            for j in range(len(cent)):
                if pinned[j]:
                    continue
                m = lab == j
                if m.any():
                    cent[j] = (feat[m] * w[m, None]).sum(0) / w[m].sum()
    return cent


# --------------------------------------------------------------------------- grouping
def group_rects(rects, image, cfg=DEFAULT, protect=0):
    """One id per rect, at most cfg.rows ids, merging the cheapest pair first.

    The `protect` busiest rects (glass, grille, lights) keep a row each and the
    plain panels share what is left. At least one row is always left for the
    panels, so `protect` is capped at cfg.rows - 1. When every rect fits in a
    row of its own (n <= cfg.rows, e.g. the civ pages with CIV_ROWS 27) every
    rect, protected or not, already has one, and the ids are 0..n-1."""
    px = np.array(image.convert("RGB"))
    n = len(rects)
    protect = max(0, min(protect, cfg.rows - 1, n))
    if n <= cfg.rows:
        return list(range(n))
    cols = [_unique(px[y:y + h, x:x + w]) for x, y, w, h in rects]
    gcol = dict(enumerate(cols))
    # `protect` busiest rects (glass, grille, lights) keep a row each; the plain
    # panels share the remaining rows
    groups = {i: [i] for i in range(n)}
    rows = cfg.rows

    def merged(a, b):
        ca, na = gcol[a]
        cb, nb = gcol[b]
        allc = np.concatenate([ca, cb])
        alln = np.concatenate([na, nb])
        keys = allc[:, 0] * 1e6 + allc[:, 1] * 1e3 + allc[:, 2]
        u, inv = np.unique(keys, return_inverse=True)
        cnt = np.bincount(inv, weights=alln)
        col = np.zeros((len(u), 3))
        col[inv] = allc
        return col, cnt

    def cost(colcnt):
        col, cnt = colcnt
        if len(col) <= cfg.colours:
            return 0.0
        return _kmeans(_feat(col, cfg), cnt ** cfg.count_power, cfg.colours,
                       cfg.group_iters, cfg.seed)[1]

    err = {i: cost(gcol[i]) for i in groups}
    prot = sorted(groups, key=lambda i: -err[i])[:protect]
    for i in prot:
        del groups[i]
    rows = cfg.rows - len(prot)
    pair = {}
    while len(groups) > rows:
        ids = sorted(groups)
        for ai, a in enumerate(ids):
            for b in ids[ai + 1:]:
                if (a, b) not in pair:
                    pair[(a, b)] = cost(merged(a, b)) - err[a] - err[b]
        (a, b) = min((ab for ab in pair if ab[0] in groups and ab[1] in groups),
                     key=lambda ab: pair[ab])
        gcol[a] = merged(a, b)
        err[a] = cost(gcol[a])
        groups[a] += groups.pop(b)
        for key in [q for q in pair if a in q or b in q]:
            del pair[key]
    out = [0] * n
    for gi, g in enumerate(sorted(groups)):
        for r in groups[g]:
            out[r] = gi
    for j, r in enumerate(prot):
        out[r] = len(groups) + j
    return out


# --------------------------------------------------------------------------- dither
_BAYER4 = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], float)


def _map_block(blk, pal_f, pal_rgb, x0, y0, cfg):
    """Map one rect (h, w, 3 rgb) onto the palette; returns uint8 rgb."""
    h, w, _ = blk.shape
    if cfg.dither == "none" or len(pal_rgb) < 2:
        f = _feat(blk.reshape(-1, 3), cfg)
        idx = (((f[:, None, :] - pal_f[None]) ** 2).sum(-1)).argmin(1)
        return pal_rgb[idx].reshape(h, w, 3)
    if cfg.dither == "bayer":
        yy, xx = np.mgrid[y0:y0 + h, x0:x0 + w]
        bay = (_BAYER4[yy % 4, xx % 4] / 16.0 - 0.5) * cfg.bayer_strength
        f = _feat((blk.astype(float) + bay[..., None]).reshape(-1, 3), cfg)
        idx = (((f[:, None, :] - pal_f[None]) ** 2).sum(-1)).argmin(1)
        return pal_rgb[idx].reshape(h, w, 3)
    # Floyd-Steinberg, serpentine, error carried in the working space
    f = _feat(blk.reshape(-1, 3), cfg).reshape(h, w, -1).copy()
    out = np.zeros((h, w), int)
    s = cfg.fs_strength
    for y in range(h):
        xs = range(w) if y % 2 == 0 else range(w - 1, -1, -1)
        d = 1 if y % 2 == 0 else -1
        for x in xs:
            v = f[y, x]
            i = int((((pal_f - v) ** 2).sum(1)).argmin())
            out[y, x] = i
            e = (v - pal_f[i]) * s
            if 0 <= x + d < w:
                f[y, x + d] += e * 7 / 16
            if y + 1 < h:
                if 0 <= x - d < w:
                    f[y + 1, x - d] += e * 3 / 16
                f[y + 1, x] += e * 5 / 16
                if 0 <= x + d < w:
                    f[y + 1, x + d] += e * 1 / 16
    return pal_rgb[out]


def quantize_page(image, rects, ids, cfg=DEFAULT):
    """The page with every rect mapped to its group's palette."""
    a = np.array(image.convert("RGB"))
    out = a.copy()
    for gid in sorted(set(ids)):
        rs = [r for r, i in zip(rects, ids) if i == gid]
        px = np.concatenate([a[y:y + h, x:x + w].reshape(-1, 3) for x, y, w, h in rs])
        col, cnt = _unique(px)
        pal, _ = build_palette(col, cnt, cfg)
        pal_f = _feat(pal.astype(float), cfg)
        for x, y, w, h in rs:
            out[y:y + h, x:x + w] = _map_block(a[y:y + h, x:x + w], pal_f, pal,
                                                x, y, cfg)
    return Image.fromarray(out)


# --------------------------------------------------------------------------- shared paints
_OK_M = np.array([[.4122214708, .5363325363, .0514459929],
                  [.2119034982, .6806995451, .1073969566],
                  [.0883024619, .2817188376, .6299787005]])
_OK_K = np.array([[.2104542553, .7936177850, -.0040720468],
                  [1.9779984951, -2.4285922050, .4505937099],
                  [.0259040371, .7827717662, -.8086757660]])


def oklab(rgb):
    """(..., 3) sRGB 0..255 -> Oklab x100."""
    return np.cbrt(_lin(np.asarray(rgb, float)) @ _OK_M.T) @ _OK_K.T * 100


def oklab_to_rgb(lab):
    lms = (np.asarray(lab, float) / 100) @ np.linalg.inv(_OK_K).T
    lin = np.clip(lms ** 3 @ np.linalg.inv(_OK_M).T, 0, 1)
    c = np.where(lin <= 0.0031308, lin * 12.92, 1.055 * lin ** (1 / 2.4) - 0.055)
    return np.clip(c * 255.0, 0, 255)


def soften_paints(images, keep=None, t0=10.0, t1=40.0):
    """Oklab target for quantize_paints with the index-dither noise taken out.

    The PC civ pages are 8-bit and heavily dithered (glass, grilles); the PC
    game showed them bilinear-filtered, so they read smooth. A texel's noise
    is its mean joint distance to its 8 neighbours: at or below `t0` it is
    kept as drawn, at or above `t1` it becomes its [1 2 1] tent, in between
    it blends. Coherent detail - a lamp, a badge, a trim line - is a patch of
    like texels, so it scores low and survives; `keep` texels (the
    transparent key) are never touched.
    """
    arr = np.stack([np.array(i.convert("RGB")) for i in images])
    f = oklab(arr).transpose(1, 2, 0, 3).reshape(arr.shape[1], arr.shape[2], -1)
    p = np.pad(f, ((1, 1), (1, 1), (0, 0)), mode="edge")
    h, w = f.shape[:2]
    nbs = [p[dy:dy + h, dx:dx + w] for dy in range(3) for dx in range(3)]
    noise = sum(np.sqrt(((f - q) ** 2).sum(-1)) for q in nbs) / 8
    t = (p[:, :-2] + 2 * p[:, 1:-1] + p[:, 2:]) / 4
    t = (t[:-2] + 2 * t[1:-1] + t[2:]) / 4
    wgt = np.clip((noise - t0) / (t1 - t0), 0, 1)
    if keep is not None:
        wgt[keep] = 0
    return (1 - wgt[..., None]) * f + wgt[..., None] * t


def _paint_dist(X, C, n):
    """(N, k) distance from each joint colour in X to each entry in C, summed
    paint by paint (Oklab, one 3-vector per paint): what evalciv's px averages."""
    d = (X[:, None, :] - C[None]) ** 2
    return np.sqrt(d.reshape(len(X), len(C), n, 3).sum(-1)).sum(-1)


def _refine_paints(X, w, cent, n, iters):
    """Weiszfeld steps on the k-means entries: each entry moves, paint by
    paint, towards the weighted geometric median of the colours it serves.
    k-means minimises squared error, which lets a few far texels (lamps,
    speckle) drag an entry off the bulk; px is a mean distance, and this
    minimises that."""
    cent = cent.copy()
    for _ in range(iters):
        lab = _paint_dist(X, cent, n).argmin(1)
        for j in range(len(cent)):
            m = lab == j
            if not m.any():
                continue
            pts, c = X[m].reshape(-1, n, 3), cent[j].reshape(n, 3)
            a = w[m, None] / np.maximum(np.sqrt(((pts - c) ** 2).sum(-1)), 0.5)
            cent[j] = ((pts * a[..., None]).sum(0) / a.sum(0)[:, None]).ravel()
    return cent


def salience(X, n, sal):
    """Per joint colour weight >= 1 for quantize_paints: 1 + cg * ramp(chroma)
    + lg * ramp(lightness), each ramp 0..1 from its start over its span, where
    chroma and lightness (Oklab x100) are the most of any paint. sal =
    (cg, c0, cspan, lg, l0, lspan). Lamps, sign lettering and highlights then
    pull an entry of their own instead of being averaged into the panel."""
    cg, c0, cs, lg, l0, ls = sal
    lab = X.reshape(len(X), n, 3)
    chroma = np.sqrt((lab[..., 1:] ** 2).sum(-1)).max(1)
    light = lab[..., 0].max(1)
    return 1 + cg * np.clip((chroma - c0) / cs, 0, 1) + lg * np.clip((light - l0) / ls, 0, 1)


def quantize_paints(images, rects, ids, cfg=DEFAULT, key=None, target=None, tries=3,
                    refine=10, sal=None):
    """Every paint of a shared page reduced with ONE index map.

    `images` holds one picture per paint (same texels, another palette). The
    bake keys CLUT entries on paint 0 and gives paint k the colour image k
    has on those texels, so each texture-id row gets <= cfg.colours JOINT
    entries: k-means over all the paints of a texel together, in Oklab, with
    free centroids (not snapped to colours the page already has). Each
    paint's entry is snapped to 5-bit steps and kept off (0,0,0); entries
    stay distinct in paint 0 so no two merge in the bake. A row whose texels
    already fit is left exactly as it is.

    `key`: bool mask of transparent texels. They become exact (0,0,0) in
    every paint (CLUT 0x0000) and take one entry of their row.
    `target`: optional (h, w, paints*3) Oklab picture to fit instead of the
    images (a denoised page).
    `refine`: Weiszfeld steps after k-means (_refine_paints); texels then go
    to the entry nearest by summed per-paint distance.
    `sal`: weight the fit by salience(); None = by texel count alone.
    """
    arr = np.stack([np.array(i.convert("RGB")) for i in images])     # n,h,w,3
    n = len(images)
    feat = oklab(arr).transpose(1, 2, 0, 3).reshape(arr.shape[1], arr.shape[2], n * 3)
    tgt = feat if target is None else target
    key = np.zeros(arr.shape[1:3], bool) if key is None else key
    out = arr.copy()
    for gid in sorted(set(ids)):
        m = np.zeros(key.shape, bool)
        for (x, y, w, h), g in zip(rects, ids):
            if g == gid:
                m[y:y + h, x:x + w] = True
        clear, live = m & key, m & ~key
        out[:, clear] = 0
        if not live.any():
            continue
        k = cfg.colours - (1 if clear.any() else 0)
        u = np.unique(arr[:, live].transpose(1, 0, 2).reshape(-1, n * 3), axis=0)
        if target is None and len(u) <= k and len(np.unique(u[:, :3], axis=0)) == len(u):
            continue
        X = tgt[live]
        uq, inv, cnt = np.unique(X.round(2), axis=0, return_inverse=True, return_counts=True)
        wt = cnt.astype(float) * (1 if sal is None else salience(uq, n, sal))
        if len(uq) <= k:
            cent = uq
        else:
            cent = min((_kmeans(uq, wt, k, cfg.iters, cfg.seed + t)
                        for t in range(tries)), key=lambda ce: ce[1])[0]
            cent = _refine_paints(uq, wt, cent, n, refine)
        rgb = np.clip(np.round(oklab_to_rgb(cent.reshape(-1, n, 3)) / 8.0) * 8, 8, 248)
        rgb = rgb[np.sort(np.unique(rgb[:, 0], axis=0, return_index=True)[1])]
        pf = oklab(rgb).reshape(len(rgb), n * 3)
        pick = _paint_dist(uq, pf, n).argmin(1)[inv.ravel()]
        out[:, live] = rgb[pick].transpose(1, 0, 2).astype(np.uint8)
    return [Image.fromarray(o) for o in out]


# --------------------------------------------------------------------------- scoring
def score(orig, quant, rects):
    """Perceptual error over the panels: mean and 95th percentile delta-E, each
    measured after a 2x2 box blur (what the eye sees of a dither)."""
    def blur(im):
        a = np.array(im.convert("RGB"), float)
        a = (a[:-1:2, :-1:2] + a[1::2, :-1:2] + a[:-1:2, 1::2] + a[1::2, 1::2]) / 4
        return rgb_to_lab(a)
    lo, lq = blur(orig), blur(quant)
    de = np.sqrt(((lo - lq) ** 2).sum(-1))
    mask = np.zeros(de.shape, bool)
    for x, y, w, h in rects:
        mask[y // 2:(y + h) // 2, x // 2:(x + w) // 2] = True
    v = de[mask]
    return float(v.mean()), float(np.percentile(v, 95)), float((v > 12).mean() * 100)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--assets", required=True, help="pccars assets folder")
    ap.add_argument("--levels", default="F:/Games/Driver You Are The Wheelman/Levels")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VAL",
                    help="override a Config field (repeatable)")
    ap.add_argument("--out", help="write the quantised pages here as PNG")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args(argv)
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, here)
    import pclev
    lev = pclev.Level(os.path.join(args.levels, "miami_01.lev"))
    ts, to = pclev.lump_of(lev.lumps, 5)
    names = pclev.texture_names(lev.blob, to, ts)
    cfg = Config().override(args.set)
    files = sorted(glob.glob(os.path.join(args.assets, "PLAYERCAR*", "full_page*.png")))
    if args.limit:
        files = files[:args.limit]
    tot = []
    for f in files:
        page = int(os.path.basename(f)[9:-4])
        img = Image.open(f)
        rects = [(x, y, w + 1, h + 1) for _n, p, x, y, w, h in names if p == page]
        ids = group_rects(rects, img, cfg)
        q = quantize_page(img, rects, ids, cfg)
        m, p95, bad = score(img, q, rects)
        tot.append((m, p95, bad))
        print("%-12s page %3d  mean dE %.2f  p95 %.2f  >12: %.1f%%  rows %d"
              % (os.path.basename(os.path.dirname(f)), page, m, p95, bad,
                 len(set(ids))))
        if args.out:
            os.makedirs(args.out, exist_ok=True)
            q.save(os.path.join(args.out, "q_page%d.png" % page))
    if tot:
        print("ALL  mean dE %.2f  p95 %.2f  >12: %.2f%%   (%s)" % (
            np.mean([t[0] for t in tot]), np.mean([t[1] for t in tot]),
            np.mean([t[2] for t in tot]),
            " ".join("%s=%s" % kv for kv in dataclasses.asdict(cfg).items())))


if __name__ == "__main__":
    main()
