#!/usr/bin/env python3
"""pc_bank.py - turn the Driver 1 PC cars into declared car banks (bank.json).

Reads the PC level (read-only), and writes, for each car:

    <assets>/<NAME>/<NAME>.obj + .mtl     the mesh, PC units (bank scale 0.68267)
    <assets>/<NAME>/page<N>.png           the full-colour 256x256 page(s)
    <assets>/<NAME>/paint<k>_page<N>.png  civ colour variants (8-bit palettes)

and a ready-to-bake bank folder per group with bank.json and
cars/<id>/handling.json (cosmetics derived from the nearest Driver 2 car, the
same rule exportd2 uses for Driver 1 cars). The bake (carbank_bake.py) does
the colour reduction to 16-colour rows.

    python pc_bank.py --assets JERICHO/MODS/carhacks/assets/pccars \
        --out JERICHO/MODS/pcdriver1cars/banks

Page decode: see pc_export_all.page_layout (the layout is measured, Miami only).
Nothing is written to the Driver install.
"""

import argparse
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import pclev                      # noqa: E402
import pc_export_all as pcx       # noqa: E402
import cosmetics1                 # noqa: E402
import wheelgeom                  # noqa: E402
import exportd2                   # noqa: E402
import pc_colour                  # noqa: E402

SHARED_IDS = {}                   # shared page file -> (rects, ids)
COLOUR = pc_colour.DEFAULT        # tune the colour reduction in pc_colour.Config

DEFAULT_LEVELS = "F:/Games/Driver You Are The Wheelman/Levels"
LEVEL, D3D = "miami_01.lev", "Miami.d3d"
SCALE = cosmetics1.SCALE            # 0.68267 = 2048/3000
WHEEL_RADIUS = 73 * SCALE           # the shared D1 CLEANWHEEL: 25 x 73 x 73
PAGE_KINDS = ("GT3", "GT4", "FT3", "FT4")

# palettes that read as distinct car colours on the civ pages (the others in
# the .d3d are tints for the cop / taxi / trucks sharing the page)
CIV_PALETTES = [4, 6, 8, 10, 12, 18]
CIV_PAGES = (64, 65)

# the fast bonus cars: 17 = the red Ferrari, 18 = the blue Thunderbird
BONUS_POWER = {"PLAYERCAR17CLEAN": 1.45, "PLAYERCAR18CLEAN": 1.3}

PLAYER_ORDER = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 17, 18]
GROUPS = [
    ("PC CARS 1", ["PLAYERCAR%dCLEAN" % n for n in PLAYER_ORDER[:12]]),
    ("PC CARS 2", ["PLAYERCAR%dCLEAN" % n for n in PLAYER_ORDER[12:]]),
    ("PC TRAFFIC", ["CIVCAR%dCLEAN" % n for n in range(1, 10)] + ["COPCARCLEAN"]),
]


def nice(name):
    return name[:-5].lower() if name.endswith("CLEAN") else name.lower()


def donor_context(d2_levels, donor_city="CHICAGO"):
    donors = cosmetics1.load_donors(d2_levels)
    recs = donors[donor_city]
    bb = cosmetics1.donor_bodies(os.path.join(d2_levels, donor_city + ".LEV"))
    order = sorted(bb)
    halves = [cosmetics1.halves_from_bbox(bb[m]) for m in order]
    return recs, bb, order, halves


def derive_handling(verts, ctx, is_cop=False):
    recs, bb, order, halves = ctx
    bmin, bmax = wheelgeom.body_bbox(verts)
    half = [(bmax[i] - bmin[i]) / 2.0 * SCALE for i in range(3)]
    di = order[cosmetics1.donor_index(half, halves)]
    drec = recs[di]
    dcentres = cosmetics1.engine_wheel_positions(drec["wheelDisp"], drec["sA"][5])
    centres = wheelgeom.placement_from_donor(verts, bb[di], dcentres, SCALE)
    # a donor's wheelbase is a Driver 2 proportion (~0.49 of the body here);
    # real cars of this era sit at ~0.60: axles at -0.305 L and +0.29 L
    length = (bmax[2] - bmin[2]) * SCALE
    zc = (bmin[2] + bmax[2]) / 2.0 * SCALE
    centres = [(x, y, zc + (-0.305 if z < zc else 0.29) * length)
               for x, y, z in centres]
    rec = cosmetics1.build_record(verts, SCALE, centres, WHEEL_RADIUS, drec,
                                  bb[di], is_cop=is_cop)
    return exportd2.cosmetics_fields(rec), di


def _rect_colours(px):
    """Unique 5-bit-snapped colours of a pixel block and how often each occurs."""
    import numpy as np
    snap = px.reshape(-1, 3).astype(int) >> 3
    keys = snap[:, 0] * 1024 + snap[:, 1] * 32 + snap[:, 2]
    u, c = np.unique(keys, return_counts=True)
    col = np.stack([u // 1024, (u // 32) % 32, u % 32], 1) * 8.0 + 4
    return col, c.astype(float)


def _pal_err(col, cnt, k=16, iters=6):
    """Squared error of the best k colours for (col, cnt): the cost of putting
    all of those pixels in one CLUT row. Counts are softened (^0.6) so glass
    tints, lights and trim are not drowned by the body colour."""
    import numpy as np
    w = np.array([2.0, 4.0, 3.0])
    if len(col) <= k:
        return 0.0
    cw = cnt ** 0.6
    rng = np.random.RandomState(3)
    cent = [col[rng.choice(len(col), p=cw / cw.sum())]]
    for _ in range(k - 1):
        d = np.min([(((col - c) * w) ** 2).sum(1) for c in cent], axis=0)
        pr = d * cw
        cent.append(col[rng.choice(len(col), p=pr / pr.sum())]
                    if pr.sum() else col[0])
    cent = np.array(cent)
    for _ in range(iters):
        d = (((col[:, None, :] - cent[None]) * w) ** 2).sum(-1)
        lab = d.argmin(1)
        for j in range(k):
            m = lab == j
            if m.any():
                cent[j] = (col[m] * cw[m, None]).sum(0) / cw[m].sum()
    d = (((col[:, None, :] - cent[None]) * w) ** 2).sum(-1).min(1)
    return float((d * cw).sum())


def rect_rows(names, page, image, k=8):
    """Texture id per named rect on `page`, at most `k` ids.

    The engine draws a page with at most 8 CLUT rows of 16 colours. Rects are
    merged greedily, always joining the two groups whose shared 16-colour row
    loses the least, so a glass panel or a lights strip is not forced into a
    body-colour row unless nothing cheaper exists.
    Returns ([(x, y, w, h)], [id per rect]).
    """
    import numpy as np
    rects = [(x, y, w + 1, h + 1) for _n, p, x, y, w, h in names if p == page]
    px = np.array(image.convert("RGB"))
    n = len(rects)
    if n <= k:
        return rects, list(range(n))
    cols = [_rect_colours(px[y:y + h, x:x + w]) for x, y, w, h in rects]
    groups = {i: [i] for i in range(n)}
    gcol = {i: cols[i] for i in range(n)}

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

    err = {i: _pal_err(*gcol[i]) for i in groups}
    pair = {}
    while len(groups) > k:
        ids = sorted(groups)
        for ai, a in enumerate(ids):
            for b in ids[ai + 1:]:
                if (a, b) not in pair:
                    pair[(a, b)] = _pal_err(*merged(a, b)) - err[a] - err[b]
        (a, b), _ = min(((ab, pair[ab]) for ab in pair
                         if ab[0] in groups and ab[1] in groups),
                        key=lambda t: t[1])
        gcol[a] = merged(a, b)
        err[a] = _pal_err(*gcol[a])
        groups[a] += groups.pop(b)
        for key in [q for q in pair if a in q or b in q]:
            del pair[key]
    out = [0] * n
    for gi, g in enumerate(sorted(groups)):
        for r in groups[g]:
            out[r] = gi
    return rects, out


def make_idfn(page_rects, page):
    """Face -> texture id from the rect holding the face's UV centre."""
    rects, ids = page_rects

    def idfn(f):
        if f.texture != page or not f.uv:
            return 0
        us = [u for u, _v in f.uv]
        vs = [v for _u, v in f.uv]
        cu, cv = sum(us) / len(us), sum(vs) / len(vs)
        best, bd = 0, 1e9
        for i, (x, y, w, h) in enumerate(rects):
            dx = max(x - cu, 0, cu - (x + w))
            dy = max(y - cv, 0, cv - (y + h))
            d = dx * dx + dy * dy
            if d < bd:
                best, bd = ids[i], d
        return best
    return idfn


def _opaque(img):
    """Exact black (0,0,0) is the engine's transparent texel: on a body or a
    tyre it punches a hole. Make real black the darkest OPAQUE shade (4,4,4 ->
    CLUT 0x0421). Transparency in a bank is declared with the magenta key."""
    import numpy as np
    from PIL import Image
    a = np.array(img.convert("RGB"))
    black = (a == 0).all(-1)
    a[black] = (4, 4, 4)
    return Image.fromarray(a)


SOUND_FILES = {"idle.wav": "idle.wav", "incar.wav": "incar.wav", "horn1.wav": "HORN1.WAV",
               "horn2.wav": "horn2.wav", "horn3.wav": "horn3.wav",
               "siren.wav": "PERFECTSIREN.WAV"}


def export_sounds(audio_dir, assets_dir):
    """Copy the PC game's car sounds. The PC game has ONE engine/idle loop
    (idle.wav, pitched with the revs), three horns and a siren loop, so every
    car shares them; the horns are spread over the cars."""
    out = os.path.join(assets_dir, "_sounds")
    os.makedirs(out, exist_ok=True)
    for dst, src in SOUND_FILES.items():
        shutil.copy(os.path.join(audio_dir, src), os.path.join(out, dst))


def export_wheels(lev, d3d, assets_dir):
    """The PC wheel pictures (page 1, bottom row): clean, fast blur, damaged.

    Each is a 64x64 tyre on black; the black outside the tyre is turned into
    the magenta key the bank uses for wheel sprites.
    """
    import numpy as np
    from PIL import Image
    offs = pcx.page_layout(lev, set(d3d))
    page = pcx.decode16(lev.blob, offs[1][0])
    out = os.path.join(assets_dir, "_wheels")
    os.makedirs(out, exist_ok=True)
    # CLEANWHEEL samples u 65-127, FASTWHEEL u 129-191, DAMWHEEL u 1-63
    for name, x0 in (("clean", 64), ("fast", 128), ("damaged", 0)):
        spr = page.crop((x0, 192, x0 + 64, 256)).convert("RGB")
        px = spr.load()
        # the tyre rubber is black and fills the whole circle, so the backdrop
        # is whatever lies outside it (a flood fill from the border would eat
        # the tyre)
        for y in range(64):             # stray specks outside the tyre
            for x in range(64):
                if (x - 31.5) ** 2 + (y - 31.5) ** 2 > 31.5 ** 2:
                    px[x, y] = (255, 0, 255)
        a = np.array(spr)
        key = (a == (255, 0, 255)).all(-1)
        # black rubber -> dark grey, clear of the darkest-shade slot the
        # bake and the engine special-case (the working Firebird wheels have
        # a dark grey tyre too)
        lo = np.maximum(a, 34)
        a[~key] = lo[~key]
        Image.fromarray(a).save(os.path.join(out, "wheel%s.png" % name))


def rect_rows(names, page, image):
    """([(x, y, w, h)] panels of `page`, texture id per panel) - see pc_colour."""
    rects = [(x, y, w + 1, h + 1) for _n, p, x, y, w, h in names if p == page]
    return rects, pc_colour.group_rects(rects, image, COLOUR)


def prequantize(img, rects, ids):
    """The page reduced to <= 16 colours per texture id (see pc_colour)."""
    return pc_colour.quantize_page(img, rects, ids, COLOUR)


def make_idfn(page_rects, page):
    """Face -> texture id from the rect holding the face's UV centre."""
    rects, ids = page_rects

    def idfn(f):
        if f.texture != page or not f.uv:
            return 0
        us = [u for u, _v in f.uv]
        vs = [v for _u, v in f.uv]
        cu, cv = sum(us) / len(us), sum(vs) / len(vs)
        best, bd = 0, 1e9
        for i, (x, y, w, h) in enumerate(rects):
            dx = max(x - cu, 0, cu - (x + w))
            dy = max(y - cv, 0, cv - (y + h))
            d = dx * dx + dy * dy
            if d < bd:
                best, bd = ids[i], d
        return best
    return idfn


def _opaque(img):
    """Exact black (0,0,0) is the engine's transparent texel: on a body or a
    tyre it punches a hole. Make real black the darkest OPAQUE shade (4,4,4 ->
    CLUT 0x0421). Transparency in a bank is declared with the magenta key."""
    import numpy as np
    from PIL import Image
    a = np.array(img.convert("RGB"))
    black = (a == 0).all(-1)
    a[black] = (4, 4, 4)
    return Image.fromarray(a)


SOUND_FILES = {"idle.wav": "idle.wav", "incar.wav": "incar.wav", "horn1.wav": "HORN1.WAV",
               "horn2.wav": "horn2.wav", "horn3.wav": "horn3.wav",
               "siren.wav": "PERFECTSIREN.WAV"}


def export_sounds(audio_dir, assets_dir):
    """Copy the PC game's car sounds. The PC game has ONE engine/idle loop
    (idle.wav, pitched with the revs), three horns and a siren loop, so every
    car shares them; the horns are spread over the cars."""
    out = os.path.join(assets_dir, "_sounds")
    os.makedirs(out, exist_ok=True)
    for dst, src in SOUND_FILES.items():
        shutil.copy(os.path.join(audio_dir, src), os.path.join(out, dst))


def export_wheels(lev, d3d, assets_dir):
    """The PC wheel pictures (page 1, bottom row): clean, fast blur, damaged.

    Each is a 64x64 tyre on black; the black outside the tyre is turned into
    the magenta key the bank uses for wheel sprites.
    """
    import numpy as np
    from PIL import Image
    offs = pcx.page_layout(lev, set(d3d))
    page = pcx.decode16(lev.blob, offs[1][0])
    out = os.path.join(assets_dir, "_wheels")
    os.makedirs(out, exist_ok=True)
    # CLEANWHEEL samples u 65-127, FASTWHEEL u 129-191, DAMWHEEL u 1-63
    for name, x0 in (("clean", 64), ("fast", 128), ("damaged", 0)):
        spr = page.crop((x0, 192, x0 + 64, 256)).convert("RGB")
        px = spr.load()
        # the tyre rubber is black and fills the whole circle, so the backdrop
        # is whatever lies outside it (a flood fill from the border would eat
        # the tyre)
        for y in range(64):             # stray specks outside the tyre
            for x in range(64):
                if (x - 31.5) ** 2 + (y - 31.5) ** 2 > 31.5 ** 2:
                    px[x, y] = (255, 0, 255)
        a = np.array(spr)
        key = (a == (255, 0, 255)).all(-1)
        # black rubber -> dark grey, clear of the darkest-shade slot the
        # bake and the engine special-case (the working Firebird wheels have
        # a dark grey tyre too)
        lo = np.maximum(a, 34)
        a[~key] = lo[~key]
        Image.fromarray(a).save(os.path.join(out, "wheel%s.png" % name))


BAYER4 = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]


def _kmeans_palette(px, k=16, iters=14):
    """k colours for the pixels `px` (N x 3), weighted by how often each
    5-bit-snapped colour occurs. kmeans++ start, Lloyd steps, perceptual
    channel weights."""
    import numpy as np
    snap = (px.astype(int) >> 3)
    keys = snap[:, 0] * 1024 + snap[:, 1] * 32 + snap[:, 2]
    uniq, cnt = np.unique(keys, return_counts=True)
    cnt = cnt.astype(float) ** 0.6        # keep glass tints / lights / trim
    col = np.stack([uniq // 1024, (uniq // 32) % 32, uniq % 32], 1) * 8.0 + 4
    if len(col) <= k:
        pal = col
    else:
        w = np.array([2.0, 4.0, 3.0])
        rng = np.random.RandomState(7)
        cent = [col[rng.choice(len(col), p=cnt / cnt.sum())]]
        for _ in range(k - 1):
            d = np.min([(((col - c) * w) ** 2).sum(1) for c in cent], axis=0)
            pr = d * cnt
            cent.append(col[rng.choice(len(col), p=pr / pr.sum())] if pr.sum()
                        else col[0])
        cent = np.array(cent)
        for _ in range(iters):
            d = (((col[:, None, :] - cent[None]) * w) ** 2).sum(-1)
            lab = d.argmin(1)
            for j in range(k):
                m = lab == j
                if m.any():
                    cent[j] = (col[m] * cnt[m, None]).sum(0) / cnt[m].sum()
        pal = cent
    pal = np.clip(np.round(pal / 8.0) * 8, 8, 248)      # 5-bit steps, never 0
    return np.unique(pal.astype(np.uint8), axis=0)


def prequantize(img, rects, ids, k=16, strength=14.0):
    """Reduce a full-colour page to <= k colours per texture id, nicely.

    Every id (= one CLUT row in the bank) gets its own k-means palette over all
    its rects, then each rect is mapped to it with a 4x4 ordered dither, so
    gradients stay smooth instead of banding. The bake then sees <= 16 colours
    per row and keeps them exactly.
    """
    import numpy as np
    from PIL import Image
    a = np.array(img.convert("RGB"))
    out = a.copy()
    w = np.array([2.0, 4.0, 3.0])
    bay = (np.array(BAYER4, float) / 16.0 - 0.5) * strength
    for gid in sorted(set(ids)):
        rs = [r for r, i in zip(rects, ids) if i == gid]
        px = np.concatenate([a[y:y + h, x:x + wd].reshape(-1, 3)
                             for x, y, wd, h in rs])
        pal = _kmeans_palette(px, k).astype(float)
        for x, y, wd, h in rs:
            blk = a[y:y + h, x:x + wd].astype(float)
            yy, xx = np.mgrid[y:y + h, x:x + wd]
            blk = blk + bay[yy % 4, xx % 4][..., None]
            d = (((blk[:, :, None, :] - pal[None, None]) * w) ** 2).sum(-1)
            out[y:y + h, x:x + wd] = pal[d.argmin(-1)].astype(np.uint8)
    return Image.fromarray(out)


def build_assets(lev, d3d, models, assets_dir, palettes):
    """Write OBJ + PNGs for every wanted model. Returns {name: info}.

    16-bit player-car pages live beside the car's OBJ. The civ pages (64/65,
    8-bit) are one pair for every civ car, so they are written once into
    <assets>/_shared (the cop's own palette variants get a "cop_" prefix).
    """
    offsets = pcx.page_layout(lev, set(d3d))
    pals = pcx.load_palettes(lev)
    ts, to = pclev.lump_of(lev.lumps, 5)
    texnames = pclev.texture_names(lev.blob, to, ts)
    shared = os.path.join(assets_dir, "_shared")
    info = {}
    for m in models:
        verts, norms, faces, _t = lev.effective(m)
        pages = sorted(set(f.texture for f in faces
                           if f.kind in PAGE_KINDS and f.texture))
        d = os.path.join(assets_dir, m.name[:-5])
        os.makedirs(d, exist_ok=True)
        civ = m.name.startswith(("CIVCAR", "COPCAR"))
        cop = m.name.startswith("COPCAR")
        files = {}          # page -> (folder, [png names: base, paint1..])
        idfns16 = {}
        for p in pages:
            off, is8 = offsets[p]
            names = []
            if is8:
                os.makedirs(shared, exist_ok=True)
                if cop:
                    # the cop is black and white: palette 0 on all its pages
                    variants = [0]
                else:
                    variants = palettes if civ else [palettes[0]]
                pre = "cop_" if cop else ""
                for k, pi in enumerate(variants):
                    fn = pre + (("page%d.png" % p) if k == 0 else
                                ("paint%d_page%d.png" % (k, p)))
                    path = os.path.join(shared, fn)
                    if os.path.exists(path) and k == 0 and fn not in SHARED_IDS:
                        # a re-run: the page is already written, but its row ids
                        # are still needed to place the faces
                        img = _opaque(pcx.decode8(lev.blob, off, pals[pi % 30]))
                        SHARED_IDS[fn] = rect_rows(texnames, p, img)
                    if not os.path.exists(path):
                        img = _opaque(pcx.decode8(lev.blob, off, pals[pi % 30]))
                        if k == 0:
                            # the base page is reduced; paint variants stay
                            # full colour (the bake takes their colours per index)
                            rects, rid = rect_rows(texnames, p, img)
                            SHARED_IDS[fn] = (rects, rid)
                            img = prequantize(img, rects, rid)
                        img.save(path)
                    names.append(fn)
                files[p] = (shared, names)
            else:
                fn = "page%d.png" % p
                full = _opaque(pcx.decode16(lev.blob, off))
                full.save(os.path.join(d, "full_" + fn))      # untouched art
                rects, rid = rect_rows(texnames, p, full)
                prequantize(full, rects, rid).save(os.path.join(d, fn))
                files[p] = (d, [fn])
                idfns16[p] = make_idfn((rects, rid), p)
        setmap = {p: i + 1 for i, p in enumerate(pages)}
        # 8-bit (civ / cop) pages: ids chosen here so a page needs <= 8 rows
        from PIL import Image
        idfns = dict(idfns16)
        for p in pages:
            folder, fns = files[p]
            if p in idfns:
                continue
            if os.path.basename(folder) == "_shared":
                idfns[p] = make_idfn(SHARED_IDS[fns[0]], p)
        idfn = (lambda f: idfns[f.texture](f) if f.texture in idfns else 0)
        obj = os.path.join(d, m.name[:-5] + ".obj")
        pclev.write_obj(obj, verts, norms, faces, name=m.name, setmap=setmap,
                        idfn=idfn)
        info[m.name] = {"dir": d, "obj": os.path.basename(obj), "pages": pages,
                        "setmap": setmap, "files": files, "verts": verts,
                        "nverts": len(verts), "nfaces": len(faces)}
    return info


def write_bank(out_dir, name, models, info, ctx, assets_dir):
    """bank.json + cars/<id>/{handling.json, obj} + shared/textures for a group.

    A bank is self-contained: the assets are COPIED in. Pages used by more than
    one car (the civ pair) are written once under shared/textures and every car
    names the same set id, so the bake carries them once.
    """
    if os.path.isdir(out_dir):
        for sub in ("cars", "build", "shared"):
            shutil.rmtree(os.path.join(out_dir, sub), ignore_errors=True)
    os.makedirs(os.path.join(out_dir, "cars"), exist_ok=True)
    shared = os.path.join(out_dir, "shared", "textures")
    os.makedirs(shared, exist_ok=True)
    for fn in ("wheelclean.png", "wheelfast.png", "wheeldamaged.png"):
        shutil.copy(os.path.join(assets_dir, "_wheels", fn),
                    os.path.join(shared, fn))

    snd = os.path.join(out_dir, "shared", "sounds")
    os.makedirs(snd, exist_ok=True)
    for fn in SOUND_FILES:
        shutil.copy(os.path.join(assets_dir, "_sounds", fn), snd)

    next_set = 1
    set_of = {}                 # (folder, tuple(names)) -> set id
    order, cars = [], {}
    first = True
    for slot, mname in enumerate(models, start=1):
        i = info[mname]
        car_id = "%s_model%d" % (name, slot)
        cdir = os.path.join(out_dir, "cars", car_id)
        os.makedirs(cdir, exist_ok=True)
        textures, setmap = {}, {}
        for p in i["pages"]:
            folder, names = i["files"][p]
            key = (folder, tuple(names))
            is_shared = os.path.basename(folder) == "_shared"
            if key not in set_of:
                set_of[key] = next_set
                next_set += 1
                dst = shared if is_shared else cdir
                for fn in names:
                    shutil.copy(os.path.join(folder, fn), os.path.join(dst, fn))
            sid = set_of[key]
            setmap[p] = sid
            rel = "../../shared/textures/" if is_shared else ""
            entry = {"png": rel + names[0]}
            # split stays "auto": the bake joins UV islands whose colours fit
            # one row, and our pages already hold <= 16 colours per texture id
            if len(names) > 1:
                entry["paints"] = {"c%d" % k: {"image": rel + fn}
                                   for k, fn in enumerate(names[1:], start=1)}
            textures[str(sid)] = entry
        _copy_obj_renumbered(os.path.join(i["dir"], i["obj"]),
                             os.path.join(cdir, i["obj"]),
                             {i["setmap"][p]: setmap[p] for p in i["pages"]})
        is_cop = mname.startswith("COPCAR")
        handling, di = derive_handling(i["verts"], ctx, is_cop=is_cop)
        if mname in BONUS_POWER:      # the two fast bonus cars
            handling["powerRatio"] = int(handling["powerRatio"] * BONUS_POWER[mname])
            handling["traction"] = int(handling["traction"] * 1.1)
        sp = "../../shared/sounds/"
        # 22050 Hz kept (the default 16000 cap muffles it); incar.wav is 4.6 s
        # but the SPU holds ~16 KB a sample, so cut a seamless
        # loop (best-matching end point) out of the steady part
        sounds = {"engine": {"wav": sp + "incar.wav", "loop": True,
                             "rate": 22050, "trim": [1.0, 2.2576]},
                  "idle": {"wav": sp + "idle.wav", "loop": True,
                           "rate": 22050},
                  "max_rate": 22050}
        if is_cop:
            sounds["siren"] = {"wav": sp + "siren.wav", "loop": True,
                               "rate": 11025}
            sounds["cop"] = True
        else:
            sounds["horn"] = {"wav": sp + "horn%d.wav" % (1 + (slot - 1) % 3),
                              "loop": False, "rate": 11025}
        h = {"model": slot, "clean": i["obj"], "textures": textures,
             "sounds": sounds, "handling": handling}
        if first:
            # one wheel set for the whole bank: a page of its own (magenta
            # backdrop, keyed out) that the three sprites are composited into
            wset = next_set
            next_set += 1
            _wheel_page(os.path.join(cdir, "wheelpage.png"))
            textures[str(wset)] = {"png": "wheelpage.png",
                                   "transparent": "ff00ff",
                                   "transparent_tolerance": 0}
            h["textures"]["wheels"] = {
                k: {"png": "../../shared/textures/wheel%s.png" % src,
                    "set": wset, "island": isl,
                    "transparent": "ff00ff", "transparent_tolerance": 0}
                for k, src, isl in (("clean", "clean", [0, 0, 64, 64]),
                                    ("damaged", "damaged", [64, 0, 128, 64]),
                                    ("fast", "fast", [128, 0, 192, 64]))}
            first = False
        json.dump(h, open(os.path.join(cdir, "handling.json"), "w"), indent=2)
        order.append({"slot": slot, "car": car_id})
        cars[car_id] = "cars/%s/handling.json" % car_id
        print("  %-14s -> %s slot %d  sets %s  D2 donor model %d"
              % (mname, name, slot, sorted(setmap.values()), di))
    bank = {
        "city": name, "lev": "build/%s.LEV" % name,
        "lcf": "build/%s.LCF" % name, "build_dir": "build",
        "manifest": "%s.json" % name,
        "declare": {"schema": 1, "name": name, "scale": SCALE,
                    "order": order, "palette_from_pages": True,
                    "auto_textures": True, "cars": cars},
    }
    json.dump(bank, open(os.path.join(out_dir, "bank.json"), "w"), indent=2)


def bake_and_install(bank_dir, name):
    """Bake bank.json into build/, copy the loadable pair beside it, write the
    stage scripts (rebake.bat, playtest.bat, preview.bat, wizard.bat)."""
    import subprocess
    import make_write_scripts
    out = os.path.join(bank_dir, "build")
    log = os.path.join(bank_dir, "bake.log")
    with open(log, "w") as fh:
        rc = subprocess.call([sys.executable,
                              os.path.join(HERE, "carbank_bake.py"),
                              os.path.join(bank_dir, "bank.json"), "-o", out],
                             stdout=fh, stderr=subprocess.STDOUT)
    text = open(log, errors="replace").read()
    ok = [ln.strip() for ln in text.splitlines() if "bank ok" in ln]
    if rc or not ok:
        print("  BAKE FAILED for %s - see %s" % (name, log))
        return False
    print("  " + ok[0])
    for ext in (".LEV", ".LCF"):
        shutil.copy(os.path.join(out, name + ext), bank_dir)
    for ext in (".RAW",):
        if os.path.exists(os.path.join(out, name + ext)):
            shutil.copy(os.path.join(out, name + ext), bank_dir)
    make_write_scripts.write(bank_dir, name, force=True)
    os.remove(log)
    return True


def _copy_obj_renumbered(src, dst, renum):
    """Copy an OBJ + MTL, renaming material setN_ -> set<renum[N]>_."""
    import re
    base = os.path.splitext(src)[0]

    def fix(text):
        return re.sub(r"set(\d+)_", lambda m: "set%d_" % renum.get(
            int(m.group(1)), int(m.group(1))), text)
    s = open(src).read()
    open(dst, "w").write(fix(s))
    if os.path.exists(base + ".mtl"):
        open(os.path.splitext(dst)[0] + ".mtl", "w").write(
            fix(open(base + ".mtl").read()))


def _wheel_page(path):
    from PIL import Image
    Image.new("RGB", (256, 256), (255, 0, 255)).save(path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--levels", default=DEFAULT_LEVELS)
    ap.add_argument("--audio", help="PC Audio/sounds folder (default: beside Levels)")
    ap.add_argument("--assets", required=True, help="pccars assets folder")
    ap.add_argument("--out", required=True, help="folder to hold the bank folders")
    ap.add_argument("--d2", help="Driver 2 LEVELS folder (*.LCF donors)")
    ap.add_argument("--bake", action="store_true",
                    help="also bake each bank, install the LEV/LCF and write the .bat scripts")
    ap.add_argument("--groups", help="comma list of 'PC CARS 1','PC CARS 2','PC TRAFFIC' (default all)")
    args = ap.parse_args(argv)

    d2 = args.d2 or exportd2.d1_donor_levels(os.path.join(args.levels, LEVEL))
    if not d2:
        print("no Driver 2 LEVELS folder with .LCF donors; pass --d2")
        return 1
    ctx = donor_context(d2)
    lev = pclev.Level(os.path.join(args.levels, LEVEL))
    d3d = pcx.parse_d3d(os.path.join(args.levels, D3D))
    want = {n for _g, ms in GROUPS for n in ms}
    models = [m for m in lev.models if m.name in want]
    print("decoding %d cars" % len(models))
    palettes = list(CIV_PALETTES)
    export_wheels(lev, d3d, args.assets)
    export_sounds(args.audio or os.path.join(os.path.dirname(args.levels.rstrip("/\\")), "Audio", "sounds"), args.assets)
    info = build_assets(lev, d3d, models, args.assets, palettes)
    by_name = {m.name: m for m in models}
    sel = set(g.strip() for g in args.groups.split(",")) if args.groups else None
    for gname, ms in GROUPS:
        if sel and gname not in sel:
            continue
        print(gname)
        write_bank(os.path.join(args.out, gname.lower().replace(" ", "")), gname,
                   [n for n in ms if n in info], info, ctx, args.assets)
        if args.bake:
            bake_and_install(os.path.join(args.out, gname.lower().replace(" ", "")), gname)
    return 0


if __name__ == "__main__":
    sys.exit(main())
