#!/usr/bin/env python3
"""archwheels.py - wheel positions measured from the car body's own wheel arches.

Driver 1 cars carry no wheel table the bake can trust, so the axles are read off the
MESH instead: each body has a wheel-arch notch cut (or painted flat black) into its
side, and the wheel belongs in the middle of it.

How an arch shows up in a D1 body
    * a gap in the lower edge of the outer side faces, or
    * a run of flat black F3/F4 polys (the painted wheel well) in place of body skin,
      which is dropped from the skin before the profile is taken.
Either way the LOWEST covered point of the side skin, as a function of z, jumps up
over the arch and comes back down on both sides. The two such notches give the two
axles (centre of each notch), and the body's widest x near them gives the track.

Validated against Driver 2, where the truth is known: on the 37 D2 cars (all four
cities) where exactly two notches are found, the notch centres are within a few
units of the raw LCF wheelDisp z (mean |error| ~5, ordinary cars <= 12). The
engine's FixCarCos shifts wheels AND body together (wheelDisp.vz and cog.vz move by
the same delta), so raw arch z is what the record must hold - no re-centring.

Pure Python (no numpy): the bake only guarantees Pillow.
"""

import math

RES = 2.0                      # z column width, in model units
SIDE_FRAC = 0.6                # a poly is "outer side skin" when every x > this * half-width
BLACK_MAX = 48                 # flat polys no brighter than this are the painted well
LEVELS = (0.22, 0.30, 0.38, 0.16, 0.12)   # notch depth, as a share of body height
SIDE_AGREE = 12.0              # the two sides' notch centres may differ by this much
TRACK_INSET = 4.0              # tyre outer face sits this far inside the body at the arch
TYRE_HALF = 17.0               # engine: x = +/-17 - vx puts the tyre centre 17 in from vx
NEAR_Z = 50.0                  # body width is read within this of each axle


def _poly_columns(pts, z0, bottom, top):
    """Fold one convex polygon's (z, y) cross-section into per-column bottom/top.

    Uses the hull: for every column z the y extent is the min/max over all point
    pairs that straddle it, which is exact for a convex poly and a fair bound for
    the near-planar quads these meshes use.
    """
    zs = [p[0] for p in pts]
    i0 = int(math.ceil((min(zs) - z0) / RES))
    i1 = int(math.floor((max(zs) - z0) / RES))
    n = len(pts)
    for i in range(max(i0, 0), min(i1, len(bottom) - 1) + 1):
        z = z0 + i * RES
        lo = hi = None
        for a in range(n):
            za, ya = pts[a]
            for b in range(a, n):
                zb, yb = pts[b]
                if za == zb:
                    if za == z:
                        cand = (ya, yb)
                    else:
                        continue
                elif (za - z) * (zb - z) <= 0:
                    cand = (ya + (yb - ya) * (z - za) / (zb - za),)
                else:
                    continue
                for y in cand:
                    if lo is None or y < lo:
                        lo = y
                    if hi is None or y > hi:
                        hi = y
        if lo is None:
            continue
        if bottom[i] is None or hi > bottom[i]:
            bottom[i] = hi
        if top[i] is None or lo < top[i]:
            top[i] = lo


def _profile(verts, polys, side):
    hw = max(abs(v[0]) for v in verts)
    zs = [v[2] for v in verts]
    z0 = min(zs) - 10.0
    n = int((max(zs) - z0 + 20.0) / RES) + 1
    bottom = [None] * n
    top = [None] * n
    for p in polys:
        if p.kind in ("F3", "F4") and max(p.color) <= BLACK_MAX:
            continue            # the painted wheel well, not body skin
        pv = [verts[i] for i in p.v]
        if all(side * q[0] > SIDE_FRAC * hw for q in pv):
            _poly_columns([(q[2], q[1]) for q in pv], z0, bottom, top)
    return hw, z0, bottom, top


def _notches(z0, bottom, top, frac):
    """[(z_lo, z_hi, centre)] for every supported notch at one depth level."""
    cols = [i for i, b in enumerate(bottom) if b is not None]
    if not cols:
        return []
    vals = sorted(bottom[i] for i in cols)
    sill = vals[int(0.85 * (len(vals) - 1))]
    roof = min(top[i] for i in cols)
    thr = frac * (sill - roof)
    raised = [bottom[i] is not None and bottom[i] < sill - thr for i in range(len(bottom))]
    out = []
    i = 0
    n = len(bottom)
    while i < n:
        if not raised[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and raised[j + 1]:
            j += 1
        inside = [bottom[k] for k in range(i, j + 1) if bottom[k] is not None]
        nb = max(inside)
        left = [bottom[k] for k in range(0, i) if bottom[k] is not None]
        right = [bottom[k] for k in range(j + 1, n) if bottom[k] is not None]
        need = nb + 0.35 * thr
        if left and right and max(left) >= need and max(right) >= need:
            a, b = z0 + i * RES, z0 + j * RES
            out.append((a, b, (a + b) / 2.0))
        i = j + 1
    return out


def side_notches(verts, polys, side):
    """(notches, half_width) for one side of the car. Tries the depth levels in turn
    and keeps the first that yields exactly two notches, else the best found."""
    hw, z0, bottom, top = _profile(verts, polys, side)
    best = []
    for frac in LEVELS:
        found = _notches(z0, bottom, top, frac)
        if len(found) == 2:
            return found, hw
        if len(best) < len(found) <= 2:
            best = found
    return best, hw


def find_arches(verts, polys):
    """The measured axles for one body, in the body's own units.

    Returns None when the arches are ambiguous (not exactly two notches on a side,
    or the two sides disagree) - the caller keeps its estimate then. Otherwise a dict:
        front_z, rear_z   axle z (front is -z)
        hw_arch           widest |x| of the body within NEAR_Z of either axle
        notches           [(lo, hi), (lo, hi)] of the left/right average
    """
    sides = []
    for side in (1, -1):
        n, _hw = side_notches(verts, polys, side)
        if len(n) != 2:
            return None
        sides.append(n)
    for k in range(2):
        if abs(sides[0][k][2] - sides[1][k][2]) > SIDE_AGREE:
            return None
    front = (sides[0][0][2] + sides[1][0][2]) / 2.0
    rear = (sides[0][1][2] + sides[1][1][2]) / 2.0
    if not front < rear:
        return None
    hw = []
    for z in (front, rear):
        near = [abs(v[0]) for v in verts if abs(v[2] - z) <= NEAR_Z]
        hw.append(max(near) if near else max(abs(v[0]) for v in verts))
    # one track for all four wheels: the mean of the two axles' body widths, or the
    # wider when they differ a lot (a tapered tail must not pull the whole track in)
    hw_arch = (hw[0] + hw[1]) / 2.0 if abs(hw[0] - hw[1]) <= 12.0 else max(hw)
    return {"front_z": front, "rear_z": rear, "hw_arch": hw_arch,
            "notches": [((sides[0][k][0] + sides[1][k][0]) / 2.0,
                         (sides[0][k][1] + sides[1][k][1]) / 2.0) for k in range(2)]}


def centre_x(hw_arch):
    """Tyre CENTRE |x| that puts the tyre's outer face TRACK_INSET inside the body.

    The engine's wheel model spans +/-17 about its centre and wheelDisp.vx is the
    OUTER face (x = +/-17 - vx), so Driver 2's own records satisfy vx ~ hw - 3.5
    (median over its ordinary cars, measured the same way)."""
    return max(0.0, hw_arch - TRACK_INSET - TYRE_HALF)


# A body with no cut in its side skin over the axle (the D1 slab sides) hides the tyre
# only if the painter's sort agrees; the wheel quads are sorted by their own depth, so a
# tyre whose outer face is buried in, or flush with, the panel flickers through it. The
# tyre's outer face is held SKIN_CLEAR beyond the panel that covers the axle instead.
SKIN_CLEAR = 4.0


def _in_poly(pt, pts):
    """True when pt lies inside the (convex) polygon pts, by triangle fan."""
    def side(a, b, c):
        return (pt[0] - c[0]) * (b[1] - c[1]) - (b[0] - c[0]) * (pt[1] - c[1])
    for i in range(1, len(pts) - 1):
        d1, d2, d3 = side(pts[0], pts[i], pts[i + 1]), side(pts[i], pts[i + 1], pts[0]), \
            side(pts[i + 1], pts[0], pts[i])
        if not ((d1 < 0 or d2 < 0 or d3 < 0) and (d1 > 0 or d2 > 0 or d3 > 0)):
            return True
    return False


def skin_x(verts, polys, hw, z, y, spread=(-15.0, 0.0, 15.0)):
    """|x| of the outermost side-skin panel covering the point (z, y), or None when
    the point is open (no skin: a real arch cut). `spread` also samples nearby z."""
    best = None
    for p in polys:
        if p.kind in ("F3", "F4") and max(p.color) <= BLACK_MAX:
            continue                 # the painted wheel well, not a panel
        pv = [verts[i] for i in p.v]
        if not all(q[0] > SIDE_FRAC * hw for q in pv):
            continue
        flat = [(q[2], q[1]) for q in pv]
        if any(_in_poly((z + dz, y), flat) for dz in spread):
            x = sum(q[0] for q in pv) / len(pv)
            if best is None or x > best:
                best = x
    return best
