#!/usr/bin/env python3
"""pc_paint.py - colour reduction for the Driver 1 PC civ / cop pages (8-bit pages
with one palette per paint).

The bake (carbank_page.plan_islands) does not look at texture rects. It plans rows
from the texels the faces' UV polygons actually cover: polys that share a texel
(including the one-texel bleed an axis-aligned quad gets) are LINKED and must read
one row, and a linked set with more than 16 snapped colours is re-quantised by the
bake from paint 0 alone, which throws the paint columns away (page 64: 10 dE ->
30 dE, glass colours on the hood). So the reduction here is done on the same cover:

  1. cover      the texels each face poly covers (carbank_page._cover_poly, the
                bake's own rasteriser); polys that share a texel are one component.
  2. group      components are merged (cheapest joint 16-colour error first) into at
                most `rows` groups; a group is one texture id = one CLUT row.
  3. quantise   per group, 16 entries by k-means over the texel's colours in ALL
                paints at once (CIELAB, one 3-vector per paint), so one index
                means one colour per paint. Entries are 5-bit snapped, distinct in
                paint 0 (the bake tells indices apart by their paint-0 colour).
  4. backdrop   texels no face covers are painted the backdrop colour (texel 0,0),
                so the bake finds no leftover art and no dent-shadow texels to add
                to a row.

`BODY_SPLIT` keeps separate entries for body-paint texels (palette indices whose hue
swings across paints 0-3) and for the rest (glass, lamps, trim). Measured on pages
64/65/29 it does not lower the body error (the joint k-means already keeps them
apart), so it is off; set it to re-test.
"""

import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import carbank_page            # noqa: E402
import pc_colour               # noqa: E402

ROWS = 27            # CLUT rows (texture ids) per page the engine copes with
COUNT_POWER = 0.8    # texel counts are softened so lamps and trim keep entries
LOWPASS = 1          # box passes over noisy texels (0 = keep the original dither)
LOWPASS_T = 40.0     # mean Lab distance (all paints) that marks a texel as noise
RING = 0             # uncovered texels this close to a poly take the neighbour's colour (edge sampling)
BODY_SPLIT = False   # see the module docstring
BODY_AB = 25.0       # hue spread (Lab a,b) over paints 0-3 that marks a body index
DITHER = 0.0         # 0 = off; 1 = full ordered dither between the two nearest entries
DITHER_MAX = 30.0    # only dither between entries this close (Lab, per paint)
BODY_MIN = 3         # fewest entries either side of a body split
GROUP_ITERS = 8      # k-means steps when scoring a merge
FINAL_ITERS = 25


def lab(rgb):
    """sRGB 0-255 (..., 3) -> CIELAB (D65)."""
    c = np.asarray(rgb, float) / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    m = np.array([[.4124, .3576, .1805], [.2126, .7152, .0722], [.0193, .1192, .9505]])
    xyz = c @ m.T / np.array([.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]),
                     200 * (f[..., 1] - f[..., 2])], -1)


def snap(rgb):
    """The engine's colour: nearest 5-bit step, never black."""
    return np.clip(((np.asarray(rgb, float) + 4) // 8) * 8, 8, 248)


# ----------------------------------------------------------------------- cover
def components(polys):
    """([poly], [texel index array per component]) - polys that share a texel are
    one component. A poly is a tuple of (u, v) page texels, as the bake sees it."""
    polys = sorted(polys)
    owner = np.full(65536, -1, np.int32)
    parent = list(range(len(polys)))

    def root(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    cover = []
    for i, pts in enumerate(polys):
        m = bytearray(65536)
        carbank_page._cover_poly(m, 256, 256, [tuple(p) for p in pts])
        ix = np.flatnonzero(np.frombuffer(m, np.uint8))
        cover.append(ix)
        o = owner[ix]
        for j in np.unique(o[o >= 0]):
            parent[root(i)] = root(int(j))
        owner[ix] = i
    comp = {}
    for i, ix in enumerate(cover):
        comp.setdefault(root(i), []).append(ix)
    comps = [np.unique(np.concatenate(v)) for v in comp.values()]
    return polys, [c for c in comps if len(c)], cover, root


# --------------------------------------------------------------------- k-means
def _uniq(F, step=1.0):
    q = np.round(F / step).astype(np.int32)
    u, inv, c = np.unique(q, axis=0, return_inverse=True, return_counts=True)
    return u.astype(float) * step, inv.ravel(), c.astype(float)


def kmeans(X, w, k, iters=FINAL_ITERS):
    """(centres, weighted error). Seeded with the lightest and darkest point, then
    farthest-first, so large dark glass cannot pull the chrome dark."""
    n = len(X)
    if n <= k:
        return X.copy(), 0.0
    lum = X[:, 0::3].sum(1)
    cent = [X[lum.argmax()], X[lum.argmin()]][:k]
    while len(cent) < k:
        d = np.min([((X - c) ** 2).sum(1) for c in cent], axis=0) * w
        cent.append(X[d.argmax()])
    cent = np.array(cent, float)
    for _ in range(iters):
        lab_ = ((X[:, None] - cent[None]) ** 2).sum(-1).argmin(1)
        new = cent.copy()
        for j in range(k):
            m = lab_ == j
            if m.any():
                new[j] = (X[m] * w[m, None]).sum(0) / w[m].sum()
        if np.allclose(new, cent, atol=.05):
            break
        cent = new
    d = ((X[:, None] - cent[None]) ** 2).sum(-1)
    return cent, float((d.min(1) * w).sum())


def group_components(comps, feat, rows=ROWS, k=16):
    """[[component index]] - at most `rows` groups, merging the pair whose joint
    k-colour error grows least."""
    n = len(comps)
    if n <= rows:
        return [[i] for i in range(n)]
    data = {}
    for i, c in enumerate(comps):
        u, _inv, cnt = _uniq(feat[c], 2.0)
        data[i] = (u, cnt)
    groups = {i: [i] for i in range(n)}

    def err(d):
        return kmeans(d[0], d[1] ** COUNT_POWER, k, GROUP_ITERS)[1]

    def merged(a, b):
        X = np.concatenate([data[a][0], data[b][0]])
        W = np.concatenate([data[a][1], data[b][1]])
        u, inv = np.unique(X, axis=0, return_inverse=True)
        return u, np.bincount(inv.ravel(), weights=W)

    e = {i: err(data[i]) for i in groups}
    pair = {}
    while len(groups) > rows:
        ids = sorted(groups)
        for ai, a in enumerate(ids):
            for b in ids[ai + 1:]:
                if (a, b) not in pair:
                    pair[(a, b)] = err(merged(a, b)) - e[a] - e[b]
        a, b = min((q for q in pair if q[0] in groups and q[1] in groups),
                   key=lambda q: pair[q])
        data[a] = merged(a, b)
        e[a] = err(data[a])
        groups[a] += groups.pop(b)
        data.pop(b)
        for q in [q for q in pair if a in q or b in q]:
            del pair[q]
    return [groups[g] for g in sorted(groups)]


def _quantise(Xt, body, k=16, xy=None):
    """(entries (k, V*3), entry index per texel) for the texels' joint features.
    `xy` (n, 2) page texels: with DITHER > 0 a texel between its two nearest entries
    takes the second on an ordered-dither (Bayer 4x4) threshold, so a smooth
    gradient is not posterised into contour blotches."""
    u, inv, cnt = _uniq(Xt, 1.0)
    w = cnt ** COUNT_POWER
    isb = None
    if BODY_SPLIT and body is not None:
        bsum = np.zeros(len(u))
        np.add.at(bsum, inv, body.astype(float))
        isb = bsum * 2 > cnt
    if isb is None or isb.all() or not isb.any():
        cent, _e = kmeans(u, w, k)
        if DITHER and xy is not None and len(cent) > 1:
            return cent, _dither(Xt, cent, xy)
        a = ((u[:, None] - cent[None]) ** 2).sum(-1).argmin(1)
        return cent, a[inv]
    best = None
    for kb in range(BODY_MIN, k - BODY_MIN + 1):
        cb, eb = kmeans(u[isb], w[isb], kb)
        cn, en = kmeans(u[~isb], w[~isb], k - kb)
        if best is None or eb + en < best[0]:
            best = (eb + en, kb, cb, cn)
    _e, kb, cb, cn = best
    cent = np.concatenate([cb, cn])
    a = np.empty(len(u), int)
    a[isb] = ((u[isb][:, None] - cb[None]) ** 2).sum(-1).argmin(1)
    a[~isb] = kb + ((u[~isb][:, None] - cn[None]) ** 2).sum(-1).argmin(1)
    return cent, a[inv]


BAYER4 = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) / 16.0


def _dither(X, cent, xy):
    """entry per texel: nearest, or the 2nd nearest on a Bayer threshold when the
    two are close in colour (DITHER_MAX Lab units over all paints)."""
    d = np.sqrt(((X[:, None] - cent[None]) ** 2).sum(-1))
    order = np.argsort(d, axis=1)
    i1, i2 = order[:, 0], order[:, 1]
    r = np.arange(len(X))
    d1, d2 = d[r, i1], d[r, i2]
    gap = np.sqrt(((cent[i1] - cent[i2]) ** 2).sum(-1))
    # projection of the texel on the segment between the two entries (0 = first)
    seg = cent[i2] - cent[i1]
    t = np.clip(((X - cent[i1]) * seg).sum(-1) / np.maximum((seg ** 2).sum(-1), 1e-9), 0, 1)
    thr = BAYER4[xy[:, 1] % 4, xy[:, 0] % 4]
    use2 = (t * DITHER > thr) & (gap < DITHER_MAX * np.sqrt(X.shape[1] / 3.0))
    return np.where(use2, i2, i1)


def _entries_rgb(cent, V):
    """(k, V, 3) snapped RGB per entry; entries made distinct in paint 0."""
    rgb = np.stack([snap(np.round(pc_colour.lab_to_rgb(cent[:, 3 * v:3 * v + 3])))
                    for v in range(V)], 1)
    seen = set()
    for j in range(len(rgb)):
        key = tuple(rgb[j, 0])
        step = 0
        while key in seen and step < 12:
            c = list(key)
            ch = (2, 0, 1)[step % 3]          # blue first, then red, then green
            c[ch] = min(248, c[ch] + 8) if c[ch] < 240 else c[ch] - 8
            key = tuple(c)
            step += 1
        rgb[j, 0] = key
        seen.add(key)
    return rgb


# ----------------------------------------------------------------------- pages
def features(blob, off, pals, variants, label=None):
    """(indices (256,256), per-paint RGB table (V,256,3), Lab features (256,256,V*3)).
    With LOWPASS > 0 the noisy texels are box-filtered as the PC game's bilinear
    sampling would (nearest sampling shows the page's dither as speckle). `label`
    (256,256) holds each texel's component (-1 = uncovered): a texel is averaged
    only with neighbours of its own component, so panels do not bleed into each
    other."""
    idx = np.frombuffer(bytes(blob[off:off + 65536]), np.uint8).reshape(256, 256).copy()
    P = np.array([[pals[v % 30][i] for i in range(256)] for v in variants], float)
    L = lab(P)
    Ft = L.transpose(1, 0, 2).reshape(256, -1)[idx]
    if LOWPASS:
        lab_ = np.full((256, 256), -1) if label is None else label
        lp = np.pad(lab_, 1, mode="constant", constant_values=-2)
        same = [(lp[dy:dy + 256, dx:dx + 256] == lab_) & (lab_ >= 0)
                for dy in range(3) for dx in range(3)]

        def box(F):
            pad = np.pad(F, ((1, 1), (1, 1), (0, 0)), mode="edge")
            num = np.zeros_like(F)
            den = np.zeros((256, 256, 1))
            for i, (dy, dx) in enumerate((y, x) for y in range(3) for x in range(3)):
                m = same[i][..., None]
                num += np.where(m, pad[dy:dy + 256, dx:dx + 256], 0)
                den += m
            return np.where(den > 0, num / np.maximum(den, 1), F)

        pad = np.pad(Ft, ((1, 1), (1, 1), (0, 0)), mode="edge")
        noise = np.zeros((256, 256))
        cnt = np.zeros((256, 256))
        for i, (dy, dx) in enumerate((y, x) for y in range(3) for x in range(3)):
            if (dy, dx) == (1, 1):
                continue
            m = same[i]
            noise += np.where(m, np.sqrt(((Ft - pad[dy:dy + 256, dx:dx + 256]) ** 2).sum(-1)), 0)
            cnt += m
        noisy = ((noise / np.maximum(cnt, 1)) > LOWPASS_T)[..., None]
        for _ in range(LOWPASS):
            Ft = np.where(noisy, box(Ft), Ft)
    return idx, P, Ft


def body_indices(P):
    """bool per palette index: the hue swings across paints 0-3 (body paint)."""
    ab = lab(P[:4])[:, :, 1:]
    sp = np.zeros(256)
    for i in range(len(ab)):
        for j in range(i + 1, len(ab)):
            sp = np.maximum(sp, np.sqrt(((ab[i] - ab[j]) ** 2).sum(-1)))
    return sp > BODY_AB


def plan_page(polys, blob, off, pals, variants, rows=ROWS):
    """One page, every paint.

    Returns (images [PIL per variant], gid {poly: texture id}, report dict).
    """
    from PIL import Image
    V = len(variants)
    polys, comps, cover, root = components(polys)
    label = np.full(65536, -1)
    for ci, c in enumerate(comps):
        label[c] = ci
    idx, P, Ft = features(blob, off, pals, variants, label.reshape(256, 256))
    feat = Ft.reshape(-1, V * 3)
    groups = group_components(comps, feat, rows)
    body = body_indices(P)[idx].ravel() if (BODY_SPLIT and V >= 4) else None
    rep = np.zeros((65536, V, 3))
    covered = np.zeros(65536, bool)
    for g in groups:
        tx = np.concatenate([comps[i] for i in g])
        cent, a = _quantise(feat[tx], None if body is None else body[tx],
                            xy=np.stack([tx % 256, tx // 256], 1))
        ent = _entries_rgb(cent, V)
        rep[tx] = ent[a]
        covered[tx] = True
    # the backdrop: what the bake takes as "nothing here" (texel 0,0)
    if covered[0]:
        back = rep[0].copy()
    else:
        back = np.stack([snap(P[v][idx[0, 0]]) for v in range(V)])
    rep[~covered] = back
    for _ in range(RING):
        cv = covered.reshape(256, 256)
        r3 = rep.reshape(256, 256, V, 3)
        ring = np.zeros((256, 256), bool)
        src = np.zeros((256, 256, V, 3))
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            sh = np.roll(np.roll(cv, dy, 0), dx, 1)
            take = sh & ~cv & ~ring
            if take.any():
                src[take] = np.roll(np.roll(r3, dy, 0), dx, 1)[take]
                ring |= take
        r3[ring] = src[ring]
    comp_of = {}
    for gi, g in enumerate(groups):
        for ci in g:
            for t in comps[ci][:1]:
                comp_of[int(t)] = gi
    gid = {}
    texel_group = np.full(65536, -1, np.int32)
    for gi, g in enumerate(groups):
        for ci in g:
            texel_group[comps[ci]] = gi
    for pts, ix in zip(polys, cover):
        if len(ix):
            gid[pts] = int(texel_group[ix[0]])
    images = []
    for v in range(V):
        a = rep[:, v, :].reshape(256, 256, 3).astype(np.uint8)
        images.append(Image.fromarray(a))
    return images, gid, {"components": len(comps), "groups": len(groups),
                         "covered": int(covered.sum())}
