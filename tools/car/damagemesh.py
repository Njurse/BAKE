#!/usr/bin/env python3
"""damagemesh.py - a Driver 1 car's damaged vertices, made usable on both sides.

A Driver 1 damaged block is the clean model's polygons with its own, dented
vertices (lev1.decode_model polys_from=clean). Driver 1 only authored the dent
on the panels it expected to be hit, so a fascia (the front or rear band of the
car) is often crumpled on one side and left clean on the other. The engine
dents a hit zone by moving its vertices toward the damaged model, and the
zones are split left/right (dentgen.zone_of), so a hit on the undented side
would move nothing.

mirror_fascia() fixes that: in the front and rear bands, a vertex whose mirror
partner (-x, y, z) in the CLEAN mesh was dented but whose own damaged position
equals its clean one takes the partner's offset, mirrored in x. Vertices the
original dented on both sides keep Driver 1's own numbers, and the middle band
(doors, roof) is not touched.
"""

BAND = 0.38           # same share of the half-length dentgen.zone_of calls front/rear
PARTNER_TOL = 2       # model units: how far a mirror partner may sit from -x
MOVED_TOL = 1         # an offset this small (per axis) counts as "not dented"


def _moved(c, d):
    return max(abs(d[0] - c[0]), abs(d[1] - c[1]), abs(d[2] - c[2])) > MOVED_TOL


def _partners(clean, half):
    """{vertex index: mirror partner index} for vertices in the front/rear bands."""
    by_cell = {}
    for i, v in enumerate(clean):
        by_cell.setdefault((v[0] // 4, v[1] // 4, v[2] // 4), []).append(i)
    out = {}
    for i, v in enumerate(clean):
        if abs(v[2]) <= BAND * half or abs(v[0]) <= PARTNER_TOL:
            continue            # middle band, or on the centre line (its own partner)
        tx, ty, tz = -v[0], v[1], v[2]
        best, best_d = None, None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for j in by_cell.get(((tx // 4) + dx, (ty // 4) + dy, (tz // 4) + dz), ()):
                        if j == i:
                            continue
                        w = clean[j]
                        d = max(abs(w[0] - tx), abs(w[1] - ty), abs(w[2] - tz))
                        if d <= PARTNER_TOL and (best_d is None or d < best_d):
                            best, best_d = j, d
        if best is not None:
            out[i] = best
    return out


def mirror_fascia(clean, damaged):
    """(new damaged vertices, count of vertices filled in). Inputs: lists of xyz.

    Returns `damaged` unchanged when the two lists differ in length."""
    if not clean or len(clean) != len(damaged):
        return [tuple(v) for v in damaged], 0
    half = max(abs(v[2]) for v in clean) or 1
    out = [tuple(v) for v in damaged]
    filled = 0
    for i, j in _partners(clean, half).items():
        if _moved(clean[i], damaged[i]) or not _moved(clean[j], damaged[j]):
            continue            # this side is dented already, or the partner is not
        dx = damaged[j][0] - clean[j][0]
        dy = damaged[j][1] - clean[j][1]
        dz = damaged[j][2] - clean[j][2]
        out[i] = (clean[i][0] - dx, clean[i][1] + dy, clean[i][2] + dz)
        filled += 1
    return out, filled
