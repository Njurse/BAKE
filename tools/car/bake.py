#!/usr/bin/env python3
"""bake.py - bake pooled Driver 1 shapes into an engine-shaped car-data blob.

Phase 5 of the d1cars roadmap. The blob is what carhacks' cross-city import
already reads, so no new loader is needed (see docs/DRIVER1.md section 4).

Emitted file layout (measured off the engine; models.c LoadCarImport /
ProcessCarModelLump / FindLumpSegment):

    offset 0     LUMP {u32 type, u32 size}        - skipped, the table follows
    offset 8     table[8]: eight u32, [0] = DATA1 byte offset, [1] = its size
    DATA1        a container LUMP whose SEGMENTS start at +8:
       LUMP_CAR_MODELS (28)   the geometry, this bake's whole payload
    (DATA1 is zero-padded to a 2048 multiple so the engine's pageBase lands at
     the end of the file - there are no texture pages to read.)

The car-models segment body:

    +0    int32 model_count
    +4    13 x 3 int32 offsets (clean, damaged, low; -1 absent), relative +164
    +164  per model: MODEL(36) + SVECTOR vertices + the poly stream

BLOCKOUT: the poly encoder is now full GT3/GT4 - each record carries the source
(texture set, texture id, u, v) AND the normal indices, and every model ships
both normal tables, so a baked car is smooth-shaded rather than faceted. Only
the texture PAGES are still absent (Phase C). Vertices are scaled by the
D1->D2 cell ratio.

Usage:
    python bake.py --pool DIR/pool.json [--out DIR] [--first N]
"""

import damagemesh             # Driver 1 damaged vertices, mirrored across the fascia
import d1pool                 # source_file(): a city is not always named after its file
import argparse
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))
import fourbpp                 # the one 4bpp/CLUT conversion (tools/common)

LUMP_CAR_MODELS = 28
LUMP_PALLET = 25
LUMP_TEXTUREINFO = 34
LUMP_CAR_DATA = 35          # the DATA1 container's own type
LUMP_DESC = 37
# A segment Driver 2 itself never writes. It carries the source city's wheel
# models beside its car models, so an imported D1 car can wear D1 wheels instead
# of the host level's shared CLEANWHEEL/FASTWHEEL/DAMWHEEL. Unknown segment
# types are skipped by the engine's other walks, so this is additive.
LUMP_CAR_WHEELS = 200
LUMP_CAR_SIRENS = 202       # 13 flags: this model is a cop car -> use the bank's siren sample

# The one D1 city whose wheels every baked city carries (see collect_wheels).
WHEEL_SOURCE_CITY = "MIAMI"
# Cities whose own wheel art is good enough to carry, rather than MIAMI's.
# BETAMIAMI's early wheel pages are not the retail set (set 53 has no retail
# CLUT rows) and the engine's wheel draw path did not take them, so it uses
# MIAMI's known-good CLEAN/DAM/FAST wheel art like every other D1 city.
SELF_WHEEL_CITIES = ()
MAX_CAR_MODELS = 13
WHEEL_ORDER = ("CLEANWHEEL", "DAMWHEEL", "FASTWHEEL")

# Driver 2's COMPLIANT model numbers, in the order a transplant fills them: the
# four its frontend actually offers first (carNumLookup, FEmain.c:639, maps
# select-slots 0..3 onto models 1,2,3,4), then the extras its own cities ship.
#
# MEASURED: the four Driver 2 cities hold models 0,1,2,3,4,8,9,10,11,12 and NOTHING
# else (CHICAGO ships 9, the rest 10). Model 0 is the police car, at a select slot
# the stock frontend keeps locked, so a transplant leaves it alone.
D2_COMPLIANT_MODELS = (1, 2, 3, 4, 8, 9, 10, 11, 12)

# The cop car in each baked city, by Driver 2 model slot (the slot the frontend
# and engine use). The bake writes a LUMP_CAR_SIRENS flag for these, and the
# engine's CarHasSiren then treats them like Driver 2 police cars.
COP_DEST_MODELS = {
    "MIAMI": (1,), "FRISCO": (1,), "LA": (1, 9), "NEWYORK": (1, 9),
    "IVIEW": (1,), "BETAMIAMI": (8,),
}

# Models NO Driver 2 city holds data for. A car written at one of these resolves
# nothing on the engine side and the import silently falls back. Driver 1's own
# cars sit on exactly these numbers (5, 6 and 7 carry 17 of the pool's 43 shapes),
# which is the whole reason the bake remaps instead of writing at D1's numbers.
D2_GAP_MODELS = (5, 6, 7)
# D1 source model numbers left out of the baked roster. Pool files stay on disk;
# a rebake will not put them back on the list.
SHELVED_SOURCES = {"IVIEW": (6, 7, 8)}  # incomplete; the roster is police (0), two traffic (1, 2), player Buick (5)
# The first set number a bake may hand out. texture_set 0 is the engine's "no
# page" sentinel (the pin walk skips it and CarSetRemap sends it to a host slot),
# so a car page must never be numbered 0 - see build_page_plan.
PAGE_SET_BASE = 1
DATA1_OFF = 2048            # as in the real level files
MODEL_HDR = 36              # sizeof(MODEL): 9 fields, 36 bytes
FLAT_COLOR = (0x7F, 0x7F, 0x7F)

# Bonus cars: bodies that are not in the city's own level but ride in its free
# compliant slots. The pseudo-level named here has no .LEV; its page entries are
# registered in EXTRA_PAGES by add_bonus_cars (set -> page entry), and the page
# plan / palette builder read them from there instead of from a level file.
# BONUS_CITIES is the default per city; --bonus overrides it, --no-bonus clears it.
EXTRA_PAGES = {}
BONUS_CITIES = {}   # city -> {car: model; None = first free compliant slot}. The red Buick moved to PC CARS 2 (pc_bank.RED_BUICK)

# Beta Miami's early name table names 33 car paint schemes. The bake groups
# the level's named models into the 8 BODIES those schemes paint; this list is
# the level's own, checked after the model table is built so a short or mis-read
# BETAMIAMI.LEV fails the bake instead of exporting a truncated table.
BETA_MIAMI_EARLY_CAR_NAMES = (
    "0TOR0", "0TOR1", "7TOR0", "7TOR1", "2TOR0", "POLICE10", "2TOR1",
    "1COP1", "1TOR0", "5TOR0", "1TOR1", "5TOR1", "9TOR0", "8TOR0",
    "POLICE4", "6TOR0", "POLICE3", "6TOR1", "4COP1", "POLICE7", "3TOR0",
    "6COP1", "3TOR1", "POLICE9", "POLICE2", "2COP1", "7COP1", "POLICE6",
    "POLICE5", "3COP1", "5COP1", "4TOR0", "POLICE",
)
# Pin the beta bodies by source group: 2 is the COPCAR, 3 is the 2TOR0
# buick, 4 is the other player car. The cop belongs on model 8 (the extra
# compliant slot the frontend does not offer); the buick on model 3. Source 4
# stays on model 4.
BETA_MIAMI_PINS = {
    2: 8,   # COPCAR -> model 8 (beta siren; not in the four frontend slots)
    3: 3,   # 2TOR0 buick -> model 3 (a frontend car)
    4: 4,   # other player car -> model 4
}
# The early name table's index 4 is 2TOR0; the verifier below checks that.
BETA_MIAMI_SRC = 4


def _flat_555(rgb8):
    """8-bit (r,g,b) -> a PSX RGB555 word (STP bit clear, so opaque).

    The conversion itself lives in tools/common/fourbpp.py, shared with the
    pedestrian tools; this name stays because callers here use it."""
    return fourbpp.rgb555(rgb8)


def _flat_clut_row(rgb8):
    """One 32-byte CLUT row whose every entry is the same opaque colour.

    A solid-colour page is filled with index 0, so only entry 0 matters, but
    filling all 16 guards against a UV accidentally sampling another index and
    drawing transparent black instead. tools/common/fourbpp.py builds it."""
    return fourbpp.flat_clut_row(rgb8)

# Where the source levels live; set from --levels. Driver 1's data is gitignored
# / local-only, so nothing here may hard-code a machine path.
LEVELS_DIR = "src_rebuild/bin/Release_dev/DRIVER/LEVELS"


def _inward_normal(verts, v):
    """A poly's own normal in the convention its point-normals table stores.

    Driver 1 and Driver 2 wind so that `cross(u, v)` points INTO the surface
    (lev1.NORMAL_SIGN), and that inward direction is what the engine's lighting
    table holds. Checked against the measured source: FRISCO_0 poly 0's vertices
    give (-3640, 1894, -95), and its stored face normal is (-3640, 1873, -104).

    This is for a poly that carries no normal indices of its own - an FT3/FT4, or
    a flat F3/F4 panel. The bake re-encodes those as GT3/GT4, so the engine lights
    them from the table; pointing them at entry 0 (the old fallback) lit a whole
    flank from one unrelated direction, which is the black right side.
    """
    a, b, c = (verts[i] for i in v[:3])
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    nx = uy * vz - uz * vy
    ny = uz * vx - ux * vz
    nz = ux * vy - uy * vx
    L = (nx * nx + ny * ny + nz * nz) ** 0.5 or 1.0
    return (int(round(nx / L * 4096)),
            int(round(ny / L * 4096)),
            int(round(nz / L * 4096)))


MAX_POINT_NORMALS = 256         # a GT record names a point normal with ONE byte


def _normal_entry(pnorm, normal_index, n):
    """Index of normal `n` in `pnorm`, adding it while the table stays addressable.

    A GT record carries a point-normal index per vertex in a single byte (lev1:
    [8..11] for GT4), so entry 256 and beyond cannot be named at all - the byte
    wraps and the poly is lit from an unrelated direction, which is the same
    "black side" family as the index-0 fallback. Measured on the Driver 1 pool:
    IVIEW_7's damaged body has 128 source normals, and the flat + flipped copies
    this function is asked for took it to 265, leaving 4 polys pointing back at
    entries 0..3. Returns None when the table is full.
    """
    idx = normal_index.get(n)
    if idx is not None:
        return idx
    if len(pnorm) >= MAX_POINT_NORMALS:
        return None
    idx = len(pnorm)
    pnorm.append(n)
    normal_index[n] = idx
    return idx


def _nearest_entry(pnorm, n):
    """The addressable entry facing closest to `n` - a full table's last resort.

    Only reached once the table is at its 256-entry byte limit, where a fresh
    entry cannot be named. Reusing the closest existing direction keeps the
    index valid and the poly lit from roughly the right side, rather than
    silently wrapping onto entry 0.
    """
    best, best_dot = 0, None
    for i, m in enumerate(pnorm):
        dot = m[0] * n[0] + m[1] * n[1] + m[2] * n[2]
        if best_dot is None or dot > best_dot:
            best, best_dot = i, dot
    return best


def build_model_record(vertices, polys, face_normals, point_normals, scale,
                       stats=None, flip_normals=False):
    """One MODEL + vertices + BOTH normal tables + a GT3/GT4 poly stream.

    The table order is the models' own and is load-bearing: the offsets are
    cumulative, so vertices -> normals (one per poly) -> point_normals (the table
    the GT indices resolve in) -> the poly stream.
    """
    verts = [(int(round(x * scale)), int(round(y * scale)), int(round(z * scale)))
             for x, y, z in vertices]
    nv = len(verts)

    # Keep TEXTURED polys AND the flat F3/F4 polys. Driver 1's cabin glass and
    # interior are flat untextured polys carrying a colour, and the engine's car
    # reader has no flat path Driver 2 ever exercises. build_page_plan gives the
    # flat polys a synthesized solid-colour page (their `set`/`id` name the CLUT
    # row holding their colour), so they are re-encoded here as GT3/GT4 with a
    # NEUTRAL grey tint - the CLUT row supplies the real colour, and grey is what
    # a D1 GT poly carries so the texture is not darkened.
    kept_polys = []
    kept_fnorm = []
    for k, p in enumerate(polys):
        if p.get("kind") not in ("F3", "F4", "FT3", "FT4", "GT3", "GT4"):
            continue
        kept_polys.append(p)
        if face_normals and k < len(face_normals):
            kept_fnorm.append(face_normals[k])
    polys = kept_polys

    fnorm = [tuple(n) for n in kept_fnorm]
    pnorm = [tuple(n) for n in (point_normals or [])]
    npol = len(polys)

    # A poly with no normal indices of its own (FT3/FT4, and the flat F3/F4
    # panels) still has to name a table entry: the stream is GT, and the engine
    # lights every GT vertex from point_normals. The old encoder fell back to
    # index 0 for each such vertex, so a whole flank was lit from ONE unrelated
    # direction - black on whichever side faces away from it. Give each such poly
    # its own flat normal instead, reusing an identical entry so coplanar panels
    # cost nothing.
    normal_index = {}
    for i, n in enumerate(pnorm):
        normal_index.setdefault(n, i)

    flat_of = {}
    fallback_polys = 0
    overflowed = 0
    for k, p in enumerate(polys):
        v = p["v"]
        ns = list(p.get("n") or [])
        if len(ns) >= len(v):
            continue
        n = _inward_normal(verts, v)
        idx = _normal_entry(pnorm, normal_index, n)
        if idx is None:
            idx = _nearest_entry(pnorm, n)
            overflowed += 1
        flat_of[k] = idx
        fallback_polys += 1

    # SECOND PASS - a handful of source entries point the OTHER way: measured,
    # 10 of the pool's 7864 polys - 2 in each of FRISCO_7, IVIEW_5, MIAMI_5,
    # MIAMI_8 and TRAIN_5 - name a normal that faces into the surface, which
    # lights that panel from inside the car. The table is stored INWARD, so a
    # valid entry has dot(entry, inward) > 0. Flip only this poly's reference to
    # a negated copy - a shared entry another poly uses correctly is never
    # rewritten.
    resolved = {}
    flipped_polys = 0
    for k, p in enumerate(polys):
        v = p["v"]
        ns = list(p.get("n") or [])
        if k in flat_of:
            ns = ns + [flat_of[k]] * (len(v) - len(ns))
        assert len(ns) >= len(v), "poly %d left without a normal index" % k
        inward = _inward_normal(verts, v)
        out_ns = []
        flipped = False
        for i in ns[:len(v)]:
            n = pnorm[i]
            if n[0] * inward[0] + n[1] * inward[1] + n[2] * inward[2] < 0:
                neg = (-n[0], -n[1], -n[2])
                j = _normal_entry(pnorm, normal_index, neg)
                if j is None:
                    j = _nearest_entry(pnorm, neg)
                    overflowed += 1
                out_ns.append(j)
                flipped = True
            else:
                out_ns.append(i)
        resolved[k] = out_ns
        if flipped:
            flipped_polys += 1

    if stats is not None:
        stats["fallback_normals"] = stats.get("fallback_normals", 0) + fallback_polys
        stats["flipped_normals"] = stats.get("flipped_normals", 0) + flipped_polys
        stats["normal_table_full"] = stats.get("normal_table_full", 0) + overflowed

    # One byte per normal index: anything past the cap cannot be named by the
    # record, so refuse to encode it rather than let it wrap to entry 0..3.
    assert len(pnorm) <= MAX_POINT_NORMALS, (
        "%d point normals - a GT index is one byte and holds %d"
        % (len(pnorm), MAX_POINT_NORMALS))
    assert all(i < MAX_POINT_NORMALS for ns in resolved.values() for i in ns), (
        "a GT normal index is past the byte-addressable table")

    stream = bytearray()
    npolys = 0
    for k, p in enumerate(polys):
        v = list(p["v"])
        uv = [tuple(u) for u in p.get("uv", [])]
        ns = resolved[k]
        setid = p.get("set", 0) & 0xFF
        texid = p.get("id", 0) & 0xFF
        col = tuple(p.get("color", FLAT_COLOR))

        # Emit the poly's OWN kind, not GT3/GT4 for everything. The record
        # layouts are lev1's (draw.c PolySizes), measured off the donor bank:
        #   F3  code 0,  8 bytes: [0] code, [1..3] verts, [5..7] colour
        #   FT3 code 20, 20 bytes: [4..6] verts, [8..13] uv, [16..18] colour
        #   GT3 code 22, 24 bytes: [8..10] normals, [12..17] uv, [20..22] colour
        #   GT4 code 23, same with four of each
        # A non-GT record carries NO normal indices, which is why an F3 read as
        # GT3 sampled garbage UVs and an FT3 read as GT3 got smoothed normals.
        kind = p.get("kind")
        if kind == "F3" and len(v) == 3:
            rec = bytearray(8)
            rec[0] = 0
            rec[1:4] = bytes(x & 0xFF for x in v)
            rec[5:8] = bytes(col)
        elif kind == "FT3" and len(v) == 3:
            rec = bytearray(20)
            rec[0] = 20
            rec[1], rec[2] = setid, texid
            rec[4:7] = bytes(x & 0xFF for x in v)
            for i in range(3):
                u = uv[i] if i < len(uv) else (0, 0)
                rec[8 + i * 2] = u[0] & 0xFF
                rec[9 + i * 2] = u[1] & 0xFF
            rec[16:19] = bytes(col)
        elif len(v) == 3:
            rec = bytearray(24)
            rec[0] = 22                                  # GT3
            rec[1], rec[2] = setid, texid
            rec[4:7] = bytes(x & 0xFF for x in v[:3])
            rec[8:11] = bytes(ns[i] & 0xFF for i in range(3))
            for i in range(3):
                u = uv[i] if i < len(uv) else (0, 0)
                rec[12 + i * 2] = u[0] & 0xFF
                rec[13 + i * 2] = u[1] & 0xFF
            rec[20:23] = bytes(col)
        elif len(v) == 4:
            rec = bytearray(24)
            rec[0] = 23                                  # GT4
            rec[1], rec[2] = setid, texid
            rec[4:8] = bytes(x & 0xFF for x in v[:4])
            rec[8:12] = bytes(ns[i] & 0xFF for i in range(4))
            for i in range(4):
                u = uv[i] if i < len(uv) else (0, 0)
                rec[12 + i * 2] = u[0] & 0xFF
                rec[13 + i * 2] = u[1] & 0xFF
            rec[20:23] = bytes(col)
        else:
            continue

        stream += rec
        npolys += 1

    if flip_normals:
        # Both tables are stored INWARD (see _inward_normal): a valid entry has
        # dot(entry, inward) > 0, and the engine lights a GT vertex from it. A
        # mesh exported with the opposite winding convention therefore shades
        # inside-out on every panel. Negating each entry keeps the index space
        # identical - the poly stream is already built and is untouched - and
        # only changes which way the entries point.
        fnorm = [(-n[0], -n[1], -n[2]) for n in fnorm]
        pnorm = [(-n[0], -n[1], -n[2]) for n in pnorm]

    vofs = MODEL_HDR
    nofs = vofs + nv * 8
    pnoffs = nofs + len(fnorm) * 8
    poly_block = pnoffs + len(pnorm) * 8

    bound = 0
    if verts:
        bound = int(max(max(abs(x), abs(y), abs(z)) for x, y, z in verts)) + 1

    hdr = struct.pack("<HHhBBhHHHiiiii",
                      0x8001,            # shape_flags. CONSTANT in Driver 2: all 57 of
                                        # its records across CHICAGO and HAVANA read
                                        # 32769, and our 0 was the last field that
                                        # differed on every variant. Not guessed - measured.
                                        # (tri_verts and npn DO vary there, including 0, so
                                        # ours are left alone.)
                      0,                 # flags2
                      0,                 # instance_number
                      0,                 # tri_verts
                      0,                 # zBias
                      bound,             # bounding_sphere
                      len(pnorm),        # num_point_normals
                      nv,                # num_vertices
                      npolys,            # num_polys
                      vofs, poly_block, nofs, pnoffs,
                      0)                 # collision_block
    out = bytearray(hdr)
    for x, y, z in verts:
        out += struct.pack("<hhhh", x, y, z, 0)
    for n in fnorm:
        out += struct.pack("<hhhh", n[0], n[1], n[2], 0)
    for n in pnorm:
        out += struct.pack("<hhhh", n[0], n[1], n[2], 0)
    out += stream
    return bytes(out)


def build_damaged_record(vertices, scale, clean):
    """A damaged block is MODEL + its own vertices ONLY - its polys are the clean
    model's, which is why num_polys and poly_block must be CARRIED OVER from it
    rather than zeroed. Zeroing them does not fail a load: the block sits inside
    the lump, the offsets are valid, and the engine then builds a car whose
    damaged model has no polygons at all - which is an access violation, not an
    error. Measured against Driver 2's own damaged blocks: num_polys equals the
    clean model's there (248 for CHICAGO model 1), while ours read 0."""
    verts = [(int(round(x * scale)), int(round(y * scale)), int(round(z * scale)))
             for x, y, z in vertices]
    nv = len(verts)
    bound = 0
    if verts:
        bound = int(max(max(abs(x), abs(y), abs(z)) for x, y, z in verts)) + 1
    # EVERY structural field comes from the clean block; only the four the dented
    # vertices own are replaced. Writing zeros here is what crashed: the offsets
    # stayed in range so the load succeeded, and the engine then read a normals
    # table at offset 0. Driver 2's own damaged blocks keep the clean's nofs and
    # pnoffs (1052 and 3036 for CHICAGO model 1) and their real flags (32769) and
    # tri_verts (3); ours had all four as zero.
    (flags, flags2, inst, tri_verts, pad, _cbound, _cnpn, _cnv, npol,
     vofs, pblock, nofs, pnoffs, _last) = struct.unpack_from("<HHhBBhHHHiiiii", clean, 0)
    hdr = struct.pack("<HHhBBhHHHiiiii",
                      flags, flags2, inst, tri_verts, pad, bound, 0, nv, npol,
                      vofs, pblock, nofs, pnoffs, _last)
    out = bytearray(hdr)
    for x, y, z in verts:
        out += struct.pack("<hhhh", x, y, z, 0)
    return bytes(out)


def build_car_models_lump(items, stats=None):
    """items: list of {'geom': <geom.json record> or None, 'scale': k}.

    A None geom is a slot the city has no car in. It still occupies its position -
    the .LCF's record for that slot has to line up with it - and gets -1 offsets,
    which is what an empty slot looks like in Driver 2's own files (and what
    lev1.decode_model tests for).

    `stats` (optional dict) collects the normal-resolution counts (how many
    polys were given a flat normal and how many source normals were flipped) so
    the bake can report them.
    """
    blocks = []          # (clean_bytes, dam_bytes) or None
    for it in items:
        g = it["geom"]
        if g is None:
            blocks.append(None)
            continue
        clean = build_model_record(g["vertices"], g["polys"],
                                   g.get("face_normals"), g.get("point_normals"),
                                   it["scale"], stats=stats)
        dverts = g["vertices"]
        if g.get("damaged_vertices") and len(g["damaged_vertices"]) == len(g["vertices"]):
            # Driver 1's own dent, with the fascia dent copied across to the side
            # it left clean. Without damaged_vertices (a pool from before this
            # existed) the damaged block stays the clean mesh, as it used to.
            dverts, filled = damagemesh.mirror_fascia(
                [tuple(v) for v in g["vertices"]],
                [tuple(v) for v in g["damaged_vertices"]])
            if stats is not None:
                stats["damaged_models"] = stats.get("damaged_models", 0) + 1
                stats["mirrored_vertices"] = stats.get("mirrored_vertices", 0) + filled
        elif stats is not None:
            stats["clean_copy_damaged"] = stats.get("clean_copy_damaged", 0) + 1
        dam = build_damaged_record(dverts, it["scale"], clean)
        # A THIRD block is not optional, however little it is used: the engine's
        # GetCarImportModels rejects a model outright unless all three offsets are
        # present AND strictly increasing (clean < damaged < low). Writing only two
        # is why every transplanted city reported "has no such model" for cars its
        # blob demonstrably held. Driver 1's own low-detail model is not carried
        # through the bake yet, so the clean record is repeated for it - the car is
        # then undamaged at distance rather than dented, which is the safer way to
        # be wrong.
        blocks.append((clean, dam, clean))

    body = bytearray()
    body += struct.pack("<i", len(items))                     # model count @ +0
    entries_at = len(body)                                    # +4
    body += b"\x00" * (MAX_CAR_MODELS * 12)                   # 13 x 3 int32
    body += b"\x00" * (164 - len(body))                       # pad to +164

    offsets = []
    for blk in blocks:
        if blk is None:
            offsets.append((-1, -1, -1))
            continue
        clean, dam, low = blk
        clean_ofs = len(body) - 164
        body += clean
        dam_ofs = len(body) - 164
        body += dam
        low_ofs = len(body) - 164
        body += low
        offsets.append((clean_ofs, dam_ofs, low_ofs))

    for i, (c, d, l) in enumerate(offsets):
        struct.pack_into("<3i", body, entries_at + i * 12, c, d, l)
    return bytes(body)


def build_wheel_record(geom, scale):
    """One wheel MODEL + vertices + an FT4 poly stream.

    Wheels are drawn by DrawWheelObject, which reads POLYFT4 records directly and
    never uses normals, so this deliberately differs from build_model_record:
    FT4 (20 bytes) instead of GT3/GT4 (24), and no normal tables. The returned
    block is exactly `poly_block` bytes - what GetCarModel copies.
    """
    verts = [(int(round(x * scale)), int(round(y * scale)), int(round(z * scale)))
             for x, y, z in geom["vertices"]]
    nv = len(verts)

    stream = bytearray()
    npolys = 0
    # Driver 1's untextured marker is set 255. A wheel still carries real UVs on
    # those quads (the edge-on faces), and the offline renderer draws them with
    # the wheel's own sprite. Do the same here: they share the wheel's textured
    # set, which is the only one the page plan can resolve.
    sprite_set = None
    for p in geom["polys"]:
        if p.get("kind") == "FT4" and p.get("set", 0) != 255:
            sprite_set = p.get("set", 0) & 0xFF
            break

    for p in geom["polys"]:
        if p.get("kind") != "FT4":
            raise SystemExit("wheel %s carries a %s poly; wheel records are FT4 only"
                             % (geom.get("name", "?"), p.get("kind")))
        v = list(p["v"])
        uv = [tuple(u) for u in (p.get("uv") or [(0, 0)] * 4)]
        setid = p.get("set", 0) & 0xFF
        if setid == 255 and sprite_set is not None:
            setid = sprite_set
        rec = bytearray(20)
        rec[0] = 21                                   # FT4
        rec[1] = setid
        rec[2] = p.get("id", 0) & 0xFF
        rec[4:8] = bytes(x & 0xFF for x in v[:4])
        for i in range(4):
            u = uv[i] if i < len(uv) else (0, 0)
            rec[8 + i * 2] = u[0] & 0xFF
            rec[9 + i * 2] = u[1] & 0xFF
        rec[16:19] = bytes(p.get("color", FLAT_COLOR))
        stream += rec
        npolys += 1

    vofs = MODEL_HDR
    poly_block = vofs + nv * 8
    bound = 0
    if verts:
        bound = int(max(max(abs(x), abs(y), abs(z)) for x, y, z in verts)) + 1

    hdr = struct.pack("<HHhBBhHHHiiiii",
                      0x8001,             # same shape_flags as the car records
                      0,                  # flags2
                      0,                  # instance_number
                      0,                  # tri_verts
                      0,                  # zBias
                      bound,              # bounding_sphere
                      0,                  # num_point_normals
                      nv,                 # num_vertices
                      npolys,             # num_polys
                      vofs, poly_block, 0, 0,
                      0)                  # collision_block
    out = bytearray(hdr)
    for x, y, z in verts:
        out += struct.pack("<hhhh", x, y, z, 0)
    out += stream
    return bytes(out)


def build_wheel_lump(wheels):
    """LUMP_CAR_WHEELS body: count, 3 offsets, then the wheel blocks.

    `wheels` is a 3-entry list of geom records (or None). Offsets are relative to
    the segment body start, and -1 means that variant is absent - the engine then
    keeps the host level's wheel for it.
    """
    if len(wheels) > MAX_CAR_MODELS:
        raise SystemExit("too many wheel variants")
    body = bytearray()
    body += struct.pack("<i", len(wheels))          # count @ +0
    offsets_at = len(body)
    body += b"\x00" * (len(wheels) * 4)             # offsets @ +4

    offsets = []
    for g in wheels:
        if g is None:
            offsets.append(-1)
            continue
        offsets.append(len(body))                   # relative to the segment body
        body += build_wheel_record(g, g.get("scale", d1pool.SCALE))

    for i, ofs in enumerate(offsets):
        struct.pack_into("<i", body, offsets_at + i * 4, ofs)
    return bytes(body)


# A v1 LUMP_CAR_WHEELS body starts with a count of 1..3, so this tag cannot be
# mistaken for one - the engine reads v2 only when it sees the tag.
WHEEL_LUMP_MAGIC = b"WHL2"


def build_wheel_lump_v2(slots):
    """LUMP_CAR_WHEELS2 body: a wheel set per MODEL slot, not per import.

    v1 is `[count][offsets][models]` and the engine applies it to every car the
    import brings. A bank may now carry a set per car, so v2 names the model::

        [4s "WHL2"][i32 nslots]
        nslots x {[i32 model][i32 count][i32 slot_bytes][count x i32 offset]
                  [MODEL blocks]}

    `slot_bytes` is the length of that whole slot record, so a reader walks from
    one slot header to the next without having to measure a MODEL block - the
    blocks are variable-length (a wheel is a bare MODEL + FT4 stream, but the
    next slot starts immediately after it).

    Offsets are relative to the segment body start, exactly as in v1, and -1
    still means "this variant is absent - keep the host level's wheel".

    `slots` is [(model, [geom | None, ...]), ...]; a model may appear once.
    """
    if not slots:
        raise SystemExit("a wheel segment needs at least one model slot")

    body = bytearray(WHEEL_LUMP_MAGIC)
    body += struct.pack("<i", len(slots))
    seen = set()

    for model, geoms in slots:
        if not isinstance(model, int) or not 0 <= model < MAX_CAR_MODELS:
            raise SystemExit("wheel slot %r is not a model slot 0..%d"
                             % (model, MAX_CAR_MODELS - 1))

        if model in seen:
            raise SystemExit("wheel slot %d is listed twice" % model)

        seen.add(model)

        if not geoms or len(geoms) > MAX_CAR_MODELS:
            raise SystemExit("wheel slot %d names %d variants, not 1..%d"
                             % (model, len(geoms) if geoms else 0,
                                MAX_CAR_MODELS))

        slot = bytearray(struct.pack("<iii", model, len(geoms), 0))
        slot += b"\x00" * (len(geoms) * 4)

        offsets = []
        for g in geoms:
            if g is None:
                offsets.append(-1)
                continue
            offsets.append(len(slot))
            slot += build_wheel_record(g, g.get("scale", d1pool.SCALE))

        # offsets are from the segment BODY, not this slot: the reader hands the
        # engine an absolute body pointer, exactly as it does for v1
        base = len(body)
        for i, ofs in enumerate(offsets):
            struct.pack_into("<i", slot, 12 + i * 4, -1 if ofs < 0 else base + ofs)

        struct.pack_into("<i", slot, 8, len(slot))
        body += slot

    return bytes(body)


def _wheel_is_car_scale(model, scale):
    """A wheel from a car level, not a menu/credits display asset.

    CREDITS and IVIEW name CLEANWHEEL/FASTWHEEL too, at radii 10-20x the car
    levels'. Taking one of those would fit a car with a wheel larger than itself.
    """
    if model is None or not model.vertices or not model.polys:
        return False
    import wheelgeom
    radius = wheelgeom.wheel_radius(model, scale)
    return 20.0 <= radius <= 120.0


def _wheel_slot(levels_dir, level, name, model):
    """The model-table slot a named wheel occupies in a level (0 when unknown)."""
    import wheels1
    blob = open(os.path.join(levels_dir, level + ".LEV"), "rb").read()
    for slot, n, _m in wheels1.wheels_in(blob):
        if n == name:
            return slot
    return 0


def collect_wheels(levels_dir, city=None):
    """The three wheel models an import blob should carry, in WHEEL_ORDER.

    A city's own wheels win when they are car-scale. A missing or display-scale
    variant falls back to wheelgeom.canonical_wheel() - the median car-scale wheel
    across the D1 cities - so MIAMI's missing DAMWHEEL and NEWCASTLE's CREDITS
    source still get a real D1 wheel instead of the host level's.

    Returns a 3-entry list of {'level','slot','name','geom'} or None per variant.
    """
    import lev1
    import wheels1
    import wheelgeom

    source = d1pool.source_file(city, levels_dir) if city else None
    own = {}
    if source:
        blob = open(os.path.join(levels_dir, source + ".LEV"), "rb").read()
        for slot, name, model in wheels1.wheels_in(blob):
            own[name] = (source, slot, model)

    out = []
    for name in WHEEL_ORDER:
        picked = None
        got = own.get(name)

        if got and _wheel_is_car_scale(got[2], d1pool.SCALE):
            picked = got
        else:
            level, model = wheelgeom.canonical_wheel(levels_dir, name)

            if level is not None and model is not None:
                picked = (level, _wheel_slot(levels_dir, level, name, model), model)

        if picked is None:
            out.append(None)
            continue

        level, slot, model = picked
        geom = wheels1.wheel_record(level, slot, name, model)
        geom["sources"] = [[level, slot]]
        geom["scale"] = d1pool.SCALE * d1pool.WHEEL_SIZE
        out.append({"level": level, "slot": slot, "name": name, "geom": geom})

    return out


def _geom_records(items, wheels):
    """Every geometry record a page plan has to see: cars first, then wheels."""
    out = []
    for it in items:
        if it.get("geom") is not None:
            out.append(it["geom"])
    for w in (wheels or []):
        if w is not None:
            out.append(w["geom"])
    return out


def apply_page_plan(items, wheels, remap, tex_remap, flat_set, flat_index,
                    grey_fallback=False):
    """Rewrite every car and wheel poly onto the baked set/id numbers.

    Driver 1 marks an UNTEXTURED poly with texture set 255 (lev1's wheel builder
    names the same marker). A car model made only of those - TRAIN's train bodies -
    used to keep 255, which no page plan can map: the engine found no page for it
    and 164 of 188 polys drew nothing. They are flat polys in every way that
    matters, so give them the same synthesized solid-colour page as F3/F4. Wheels
    keep their own rule (build_wheel_record shares the sprite set).
    """
    car_ids = set(id(it["geom"]) for it in items if it.get("geom") is not None)

    for g in _geom_records(items, wheels):
        level = g["sources"][0][0]
        for p in g["polys"]:
            if id(g) in car_ids and _solid_fallback(p, level, remap, grey_fallback):
                p["set"] = flat_set
                p["id"] = flat_index.get(
                    FLAT_COLOR if grey_fallback else tuple(p.get("color", (0, 0, 0))), 0)
                p["color"] = list(FLAT_COLOR)
                continue
            key = (level, p["set"])
            if key in remap:
                p["set"] = remap[key]
            if key in tex_remap:
                p["id"] = tex_remap[key].get(p["id"], p["id"])


def build_textureinfo(perms, specs):
    """LUMP_TEXTUREINFO for the pool, in the layout ProcessTextureInfo and
    ParseImportedTextureInfoForCity both walk:

        [int tpage_amount][int texamount]
        [TP tpage_position[tpage_amount + 1]]
        per page: [int texamount][TEXINF x texamount]
        [int nperms][XYPAIR permlist[16-slot reserved region]]
        [int nspecpages][XYPAIR speclist[nspecpages]]

    tpage_amount is 0: the pool's pages need no TEXINF detail lists, because the
    bake has no name table. The generated sets are the two lists.
    """
    body = bytearray()
    body += struct.pack("<ii", 0, 0)                 # tpage_amount, texamount
    body += b"\x00" * 8 * (0 + 1)                    # tpage_position[tpage_amount+1]
    body += struct.pack("<i", len(perms))            # nperms
    for new_set, _lvl, _old, _bytes, size in perms:
        body += struct.pack("<ii", new_set, size)    # XYPAIR {int x; int y}
    # The permanent list occupies a FIXED 16-entry region - the engine reaches the
    # special list via &permlist[16], not &permlist[nperms] (texture.c:1220), so
    # the slots nperms does not use are padding, not extra bytes.
    body += b"\x00" * (16 - len(perms)) * 8
    body += struct.pack("<i", len(specs))            # nspecpages
    for new_set, _lvl, _old, _bytes, size in specs:
        body += struct.pack("<ii", new_set, size)
    return bytes(body)


def _used_palette_pairs(items, wheels=None):
    """Every (texture set, texture id) pair the baked geometry actually names.

    This is the packing key for LUMP_PALLET. The source city's lump covers every id of
    every page it ships, but a car model draws from a handful, and the ids are COMPACTED
    onto 0..N-1 when a page carries more rows than the engine holds (build_page_plan). An
    unused source record must therefore be dropped before it is remapped: the old
    `tex_remap.get(texnum, texnum)` kept the source id for unused rows, so an unused id
    could land on a compacted id some model DOES use and overwrite its colours.

    Call this AFTER apply_page_plan, when polys carry the baked set/id numbers.
    """
    used = set()

    for g in _geom_records(items, wheels):
        for p in g["polys"]:
            if p["kind"] not in ("F3", "F4", "FT3", "FT4", "GT3", "GT4"):
                continue
            s = p.get("set", 0)
            if s == 255:
                continue                    # untextured marker: no page, no palette row
            used.add((s, p.get("id", 0) & 0xFF))

    return used


def build_pallet(page_list, levels_dir, remap, tex_remap, items=None, wheels=None,
                 page_patch=None):
    """LUMP_PALLET for the pool, in the ENGINE's record shape.

    Driver 1's own LUMP_PALLET is a 44-byte record (three ints + an inline CLUT,
    count exact, no terminator) carrying the COLOUR-VARIANT CLUTs - its palette
    field is already the 0..5 variety index. The engine's ProcessPalletLumpForRows
    wants Driver 2's shape: four ints whose fourth is clut_number, -1 the inline
    form, the run ended by a lone -1. So the bake translates rather than copies.

    The earlier version read the page's base CLUT rows (pages1.read_page) and wrote
    palette=k (the texture id, 0..32). The engine treats palette as a 0..4 variant
    index and clamps slot=palette+1 to 5, so every texture id >= 5 piled its CLUT
    into slot 5 and slots 1..4 stayed empty - the draw then fell back to a
    NEIGHBOURING texture's colours, which is exactly "some surfaces correct, some
    wrong". Reading D1's real pallet fixes the field and the source in one move.

    PACKING (2026-10): only the (set, id) pairs the baked cars and wheels actually
    name are emitted. Every colour variant of a used pair is kept; an unused pair is
    dropped rather than remapped onto a used id. The flat-colour page is emitted
    separately, and the fill pass below still supplies a used pair the source lump
    has no record for.

    Page CLUT rows the geometry does not name can still be body colours of a row
    it does. Those fill civ_clut slots 1..5 (LUMP_PALLET palette 0..4, which
    ProcessPalletLump stores at column palette+1). cp->ap.palette cycles them.
    Slot 0 stays the page row. A car with more than five extras keeps the first
    five; the rest are reported and not emitted.
    """
    import pages1
    import carbank_palette

    used = _used_palette_pairs(items, wheels) if items is not None else None
    emitted = []
    have = set()
    packed = set()                                   # unused (set, id) pairs dropped
    records = 0                                      # source palette records walked

    def _emit(palette, texnum, tpage, clut):
        emitted.append({"palette": palette, "texnum": texnum,
                        "tpageindex": tpage, "clut_number": -1, "clut": bytes(clut)})
        have.add((tpage, texnum))

    by_level = {}
    for new_set, level, old_set, _bytes, _size in page_list:
        if level is None:                        # the synthesized flat-colour page
            continue
        by_level.setdefault(level, []).append((new_set, old_set))

    for level in by_level:
        if level in EXTRA_PAGES:
            continue        # a bonus car's page: its rows are filled from the page below
        with open(os.path.join(levels_dir, d1pool.source_file(level, levels_dir) + ".LEV"), "rb") as handle:
            blob = handle.read()
        pal = pages1.pallet_lump(blob)
        if not pal:
            continue
        pbody, psize = pal
        _n, recs = pages1.parse_pallet(pbody, psize)
        for r in recs:
            key = (level, r["tpageindex"])
            if key not in remap:
                continue                        # a set this city's cars do not use
            records += 1
            new_set = remap[key]
            texnum = r["texnum"]
            tm = tex_remap.get(key)

            if tm is not None:
                if texnum not in tm:
                    packed.add((new_set, texnum))
                    continue                    # unused id: must not overwrite a compacted one
                texnum = tm[texnum]

            if used is not None and (new_set, texnum) not in used:
                packed.add((new_set, texnum))
                continue

            _emit(r["palette"], texnum, new_set, r["row"])

    # The flat-colour page: one palette record per CLUT row. Its colours are not
    # read from any source level, so emit them straight from the page entry the
    # planner synthesized.
    for new_set, level, old_set, entry, _size in page_list:
        if level is not None:
            continue
        npal = int.from_bytes(entry[:4], "little")
        for i in range(npal):
            _emit(0, i, new_set, entry[4 + i * 32:4 + i * 32 + 32])

    # Fill the used ids the source PALLET does not cover from the page's own CLUT
    # row. The EURO-43 beta has no palette records for its set 31 (the clean
    # model's low-detail page), and those rows otherwise stay empty and draw the
    # page CLUT by fallback. The compacted entry is already indexed by the new
    # texture id, so this is the exact row the poly names.
    if used is not None:
        page_entries = {}
        for new_set, level, _old_set, entry, _size in page_list:
            if level is not None:
                page_entries[new_set] = entry

        for g in _geom_records(items, wheels):
            if not g:
                continue
            for p in g["polys"]:
                if p["kind"] not in ("FT3", "FT4", "GT3", "GT4"):
                    continue
                s = p.get("set", 0)
                tid = p.get("id", 0) & 0xFF
                if s == 255 or (s, tid) in have:
                    continue
                entry = page_entries.get(s)
                if entry is None:
                    continue
                npal = int.from_bytes(entry[:4], "little")
                if tid < npal:
                    row = entry[4 + tid * 32:4 + tid * 32 + 32]
                elif npal > 0:
                    row = entry[4:4 + 32]
                else:
                    row = b"\x00" * 32
                _emit(0, tid, s, row)

        # Body-colour CLUT rows the mesh does not reference. The source lump's
        # own palette 0..N records are already in `emitted` and are kept; a
        # palette 0 that only repeats the page row gives its civ slot to the
        # first real extra. A page with no such row keeps its records, and
        # their order, so a bake that had nothing to add stays byte-identical.
        grouped = {}

        for record in emitted:
            grouped.setdefault(record["tpageindex"], []).append(record)

        page_rows = {}

        for new_set, level, _old_set, entry, _size in page_list:
            if level is None:
                continue

            page_rows[new_set] = carbank_palette.clut_rows_from_entry(entry)

        changed = {}
        body_notes = []

        for page_set, recs in grouped.items():
            rows = page_rows.get(page_set) or []
            used_here = {tid for (s, tid) in used if s == page_set}
            updated, notes = carbank_palette.apply_body_colour_slots(
                recs, rows, used_here, page_set)
            body_notes.extend(notes)

            if updated != recs:
                changed[page_set] = updated

        if changed:
            rebuilt = []
            seen = set()

            for record in emitted:
                page_set = record["tpageindex"]

                if page_set not in changed:
                    rebuilt.append(record)
                    continue

                if page_set in seen:
                    continue

                seen.add(page_set)
                rebuilt.extend(changed[page_set])

            emitted[:] = rebuilt
            have.clear()

            for record in emitted:
                have.add((record["tpageindex"], record["texnum"]))

        for line in body_notes:
            print("   palette: " + line)

        # A body texture id's civ slot 0 is its page CLUT, and the lump's palette
        # 0..N-1 go to slots 1..N. Driver 1's page CLUT for a body id is a near
        # copy of its lump palette 0 that never matches it (a few entries off), and
        # Driver 1 itself only ever draws the lump's colours - so the bank offered
        # N+1 palettes where the original has N, and the first one was the stray.
        # Make the page CLUT BE palette 0 (page_patch, applied to the page entry by
        # build_file) and shift the lump down one, so the columns are exactly the
        # source's. Ids with a single record, or with extras added above, are left.
        if page_patch is not None:
            by_key = {}

            for record in emitted:
                by_key.setdefault((record["tpageindex"], record["texnum"]), []).append(record)

            drop = set()

            for (page_set, tid), recs in by_key.items():
                pals = sorted(r["palette"] for r in recs)

                if len(recs) < 2 or pals[0] != 0 or len(set(pals)) != len(pals):
                    continue

                if any("paint" in r for r in recs):
                    continue

                zero = next(r for r in recs if r["palette"] == 0)
                page_patch.setdefault(page_set, {})[tid] = bytes(zero["clut"])
                drop.add(id(zero))

                for r in recs:
                    if r["palette"] > 0:
                        r["palette"] -= 1

            if drop:
                emitted[:] = [r for r in emitted if id(r) not in drop]
                print("   palette: %d body texture id(s) had a stray page-CLUT column; "
                      "palette 0 now is the page CLUT" % len(drop))

    count = len(emitted)

    # PACKING INVARIANT: every record emitted must belong to a pair the geometry names.
    # If this fails, the bake has just written a colour no poly can read (or, worse, one
    # that shadows a used id after compaction) - fail here, where the city name is known,
    # rather than leaving it to be rediscovered as "some panels are wrong".
    if used is not None:
        stray = sorted(have - used)

        if stray:
            raise SystemExit("palette packing: %d emitted (set,id) pair(s) no geometry names: %s"
                             % (len(stray), ", ".join("%d/%d" % p for p in stray[:8])))

        print("   palette: %d record(s) for %d used (set,id) pair(s); "
              "%d unused pair(s) packed away (%d source record(s) walked)"
              % (count, len(used), len(packed), records))

        # civ_clut has one row per carTpages slot (8 on the stock engine). The
        # bake still emits every set — dropping one would change a bank that
        # already loads — and names the sets a slot past the budget will draw
        # with the first page's palette.
        import carbank_page
        seen_sets = []
        for new_set, _level, _old, _entry, _size in page_list:
            if new_set not in seen_sets:
                seen_sets.append(new_set)
        overflow = [m for m in carbank_page.civ_row_map(seen_sets)
                    if m["overflow"]]
        if overflow:
            print("   palette: note - %d set(s) past the %d civ_clut rows a host "
                  "level binds (an import gives each its own row): %s"
                  % (len(overflow), carbank_page.CIV_CLUT_ROWS,
                     ", ".join(str(m["set"]) for m in overflow)))

        missing = sorted(used - have)
        if missing:
            print("   palette: WARNING %d used pair(s) have no emitted row (they draw the "
                  "page CLUT): %s"
                  % (len(missing), ", ".join("%d/%d" % p for p in missing[:8])))

    body = bytearray(struct.pack("<i", count))

    for record in emitted:
        body += struct.pack("<4i", record["palette"], record["texnum"],
                            record["tpageindex"], -1)
        body += record["clut"]

    body += struct.pack("<i", -1)                    # the lone terminator
    return bytes(body)


def _compact_page_entry(entry, texmap):
    """Reorder a page entry's CLUT rows so texture id `old` sits at row `new`.

    texmap is {old_id: new_id}. Rows not in the map are dropped; the decomp stream
    (the page image) that follows the rows is carried through unchanged - only the
    CLUT row ORDER changes. That is safe because the id selects the CLUT row only
    (cars.c:1075 texture_cluts[set][id]); the tile image comes from the poly's UVs.
    """
    npal = struct.unpack_from("<i", entry, 0)[0]
    rows = [entry[4 + i * 32:4 + i * 32 + 32] for i in range(npal)]
    page = entry[4 + npal * 32:]
    by_new = sorted((new, old) for old, new in texmap.items())
    out = struct.pack("<i", len(by_new))
    for _new, old in by_new:
        out += rows[old] if old < len(rows) else b"\x00" * 32
    out += page
    return out


def _solid_fallback(p, level, remap, grey):
    """True when this car poly must draw from the synthesized solid page.

    F3/F4 flats and the 255 untextured marker always did. With `grey` (the
    Beta Miami bake) anything that still has no usable page - set 0, the 255
    marker, or a set the source level does not list - joins them, so the engine
    never sees a car poly pointing at set 0 or at a page the blob does not carry.
    """
    if p["kind"] in ("F3", "F4"):
        return True
    setid = p.get("set", 0)
    if setid == 255:
        return True
    return bool(grey and (setid == 0 or (level, setid) not in remap))


def build_page_plan(items, levels_dir, wheels=None, grey_fallback=False):
    """Assign every distinct (source level, texture set) a fresh set number.

    Set numbers are per-level, so the same number means a different page in
    another level - a pool that flattens seven levels must renumber, or two
    cities' cars would share a page.

    A set can live in EITHER of a level's two page lists, and the car pages are
    almost always the SPECIAL ones (FRISCO's car polys paint with sets 61..66 and
    3/4, its special list; only 67/68 are permanent). The engine resolves the two
    lists separately (gCarImportPerms vs gCarImportSpecs) and layers their page
    data one after the other, so the plan keeps them apart too.

    `wheels` (optional) adds the wheel models' pages to the same plan, so an
    imported car's wheels carry their own texture rather than borrowing the host
    level's shared wheel sprite.

    `grey_fallback` is the Beta Miami rule: every poly that still has no usable
    page (F3/F4 flats, set 255, set 0, or a set the level does not list) is drawn
    from one neutral-grey solid page instead of its own colour or set 0. Other
    cities keep their existing flat colours.

    Also compacts each set's texture ids to 0..N-1 when a page carries an id the
    engine cannot hold: Driver 1 pages have up to 33 CLUT rows (texture ids
    0..32), but texture_cluts and civ_clut are [..][32], so id 32 reads out of
    bounds. The ids are remapped and the CLUT rows reordered to match (the tile
    image is untouched - it comes from the UVs). The blanket rule, not a one-off.

    SET NUMBERS START AT 1, NEVER 0. The engine reserves texture_set 0 as "no
    page": the pin walk skips it (texture.c `if (set == 0 ...) continue`) and
    CarSetRemap re-indexes it onto a HOST/world slot - so a car page numbered 0
    is never paged in and every poly on it draws the level's own page instead.
    That is the "the hood is invisible on car 1, and models 1 and 2 are half
    broken" report: the first used page of a bake took 0. Driver 2 never names a
    car page 0 for the same reason. PAGE_SET_BASE keeps the reservation.

    Returns (remap, tex_remap, perms, specs, (flat_set, flat_index)).
    """
    import pages1

    geoms = _geom_records(items, wheels)

    # First pass: every texture id each (level, set) actually uses, across all the
    # city's models, so the compaction is the union of what the cars reference.
    used_ids = {}
    for g in geoms:
        level = g["sources"][0][0]
        for p in g["polys"]:
            if p["kind"] not in ("FT3", "FT4", "GT3", "GT4"):
                continue
            setid = p.get("set", 0)
            if setid == 255 or (grey_fallback and setid == 0):
                continue                    # untextured/flat: the solid page handles it
            used_ids.setdefault((level, setid), set()).add(p["id"])

    tex_remap = {}
    for key, ids in used_ids.items():
        if max(ids) < 32:
            continue                    # already fits in the engine's 32 rows
        tex_remap[key] = {old: new for new, old in enumerate(sorted(ids))}

    remap = {}
    perms = []
    specs = []
    listed = {}
    for g in geoms:
        level = g["sources"][0][0]
        for p in g["polys"]:
            if p["kind"] not in ("FT3", "FT4", "GT3", "GT4"):
                continue
            setid = p.get("set", 0)
            if setid == 255 or (grey_fallback and setid == 0):
                continue                    # untextured/flat: the solid page handles it
            key = (level, setid)
            if key in remap:
                continue
            if level in EXTRA_PAGES:
                entry = EXTRA_PAGES[level].get(setid)
                if entry is None:
                    continue
                remap[key] = PAGE_SET_BASE + len(perms) + len(specs)
                tm = tex_remap.get(key)
                if tm:
                    entry = _compact_page_entry(entry, tm)
                # The special list: the permanent list is a fixed 16-slot region and
                # a city's own pages already use most of it.
                specs.append((remap[key], level, setid, entry, len(entry)))
                continue
            if level not in listed:
                blob = open(os.path.join(levels_dir, d1pool.source_file(level, levels_dir) + ".LEV"), "rb").read()
                ofs, entries, ti = pages1.level_pages(blob)
                # The special pages carry no offset of their own: their data runs
                # on from the end of the permanent pages, sector-aligned, in
                # speclist order (LoadPermanentTPages loads the two lists in that
                # sequence). So build their offsets here.
                off = sum((z + 2047) & ~2047 for _s, _o, z in entries)
                spec = {}
                for s, z in (ti["speclist"] if ti else []):
                    spec[s] = (ofs + off, z)
                    off += (z + 2047) & ~2047
                listed[level] = (blob, {s: (o, z) for s, o, z in entries}, spec)
            blob, perm, spec = listed[level]
            if p["set"] in perm:
                o, z = perm[p["set"]]
                target = perms
            elif p["set"] in spec:
                o, z = spec[p["set"]]
                target = specs
            else:
                continue
            remap[key] = PAGE_SET_BASE + len(perms) + len(specs)
            entry = blob[o:o + z]
            tm = tex_remap.get(key)
            if tm:
                entry = _compact_page_entry(entry, tm)
            target.append((remap[key], level, p["set"], entry, len(entry)))

    # Flat F3/F4 polys (the cabin glass/interior) and any car poly Driver 1 marks
    # UNTEXTURED (set 255, as TRAIN's train bodies do) get ONE synthesized
    # solid-colour page: its CLUT holds one row per distinct flat colour, the page
    # image is all index 0, and each flat poly's `id` selects its colour's row. It
    # rides in the permanent list with `level is None`, which build_pallet keys on
    # to emit the flat colours' palette records directly (there is no source level
    # to read). Set-255 wheels are not here: build_wheel_record shares their sprite.
    flat_colours = []
    flat_index = {}
    for it in items:
        g = it.get("geom")

        if g is None:
            continue

        level = g["sources"][0][0]
        for p in g["polys"]:
            if not _solid_fallback(p, level, remap, grey_fallback):
                continue
            c = FLAT_COLOR if grey_fallback else tuple(p.get("color", (0, 0, 0)))
            if c not in flat_index:
                flat_index[c] = len(flat_colours)
                flat_colours.append(c)

    flat_set = 0
    if flat_colours:
        if len(flat_colours) > 32:
            raise SystemExit("a city's flat polys use %d distinct colours; the "
                             "engine holds 32 CLUT rows" % len(flat_colours))
        flat_set = PAGE_SET_BASE + len(perms) + len(specs)
        rows = b"".join(_flat_clut_row(c) for c in flat_colours)
        page = pages1.encode_literal(b"\x00" * 0x8000)      # 256x256 4bpp, all index 0
        entry = struct.pack("<i", len(flat_colours)) + rows + page
        perms.append((flat_set, None, None, entry, len(entry)))

    return remap, tex_remap, perms, specs, (flat_set, flat_index)


def build_file(items, perms, specs, levels_dir, remap, tex_remap, wheels=None,
               siren_models=None, stats=None):
    car = build_car_models_lump(items, stats=stats)

    segs = bytearray()
    tex = build_textureinfo(perms, specs)
    segs += struct.pack("<ii", LUMP_TEXTUREINFO, len(tex)) + tex
    segs += b"\x00" * ((4 - len(segs) % 4) % 4)
    page_patch = {}
    pal = build_pallet(perms + specs, levels_dir, remap, tex_remap, items, wheels,
                       page_patch)

    for page_list in (perms, specs):
        for i, (new_set, lvl, old, entry, size) in enumerate(page_list):
            fix = page_patch.get(new_set) if lvl is not None else None

            if not fix:
                continue

            entry = bytearray(entry)
            npal = int.from_bytes(entry[:4], "little")

            for tid, clut in fix.items():
                if tid < npal:
                    entry[4 + tid * 32:4 + tid * 32 + 32] = clut

            page_list[i] = (new_set, lvl, old, bytes(entry), size)
    segs += struct.pack("<ii", LUMP_PALLET, len(pal)) + pal
    segs += b"\x00" * ((4 - len(segs) % 4) % 4)

    seg = struct.pack("<ii", LUMP_CAR_MODELS, len(car)) + car
    seg += b"\x00" * ((4 - len(seg) % 4) % 4)

    # The optional wheel models ride beside the car models. An engine that does
    # not know this type skips it by its size, exactly like any other segment.
    wheel_geoms = [w["geom"] if w is not None else None for w in (wheels or [])]
    if any(g is not None for g in wheel_geoms):
        wheel = build_wheel_lump(wheel_geoms)
        seg += struct.pack("<ii", LUMP_CAR_WHEELS, len(wheel)) + wheel
        seg += b"\x00" * ((4 - len(seg) % 4) % 4)

    # Cop flags for the engine's CarHasSiren: a 13-byte table (padded to 16).
    # Unknown segment types are skipped by every other walk, so this is additive.
    if siren_models:
        flags = bytes(1 if m in siren_models else 0 for m in range(MAX_CAR_MODELS)) + b"\x00" * 3
        seg += struct.pack("<ii", LUMP_CAR_SIRENS, len(flags)) + flags
        seg += b"\x00" * ((4 - len(seg) % 4) % 4)

    # Per-model damage zones and levels (LUMP_CAR_DENTING). Without it the engine
    # gives an imported car an EMPTY table (denting.c), so nothing dents at all.
    # Never blocks a bake: a failure leaves the cars undented, as before.
    try:
        import dentgen
        dent, dent_report = dentgen.build_dent_body(
            car, {s: e for s, _l, _o, e, _z in perms + specs}, strict=True)
    except Exception as e:
        print("   damage table: not written (%s)" % e)
        dent, dent_report = None, {}
    if dent:
        seg += struct.pack("<ii", dentgen.LUMP_CAR_DENTING, len(dent)) + dent
        seg += b"\x00" * ((4 - len(seg) % 4) % 4)
        if stats is not None:
            stats["dent_models"] = len(dent_report)

    seg += segs

    data1 = struct.pack("<ii", LUMP_CAR_DATA, len(seg) + 8) + seg
    data1 += b"\x00" * ((2048 - len(data1) % 2048) % 2048)     # pad to 2048

    out = bytearray()
    out += struct.pack("<ii", LUMP_DESC, DATA1_OFF - 8)        # mimic the header
    table = [DATA1_OFF, len(data1)] + [0] * 6
    out += struct.pack("<8I", *table)
    out += b"\x00" * (DATA1_OFF - len(out))
    out += data1
    # The permanent page data sits here: pageBase is
    # (data1Off/2048 + data1Size/2048)*2048 (models.c:391), i.e. the sector after
    # DATA1. Each entry is sector-aligned and they run in permlist order, which
    # is exactly how ProcessTextureInfo's callers carve them.
    for _new_set, _lvl, _old, entry, _size in perms + specs:
        # A D1 page entry is [int npalettes][npalettes*32-byte CLUT rows][decomp_asm
        # stream]. Driver 1 legitimately ships pages with 33 rows, but the engine's
        # texture_cluts table holds 32 (texture.c texture_cluts[128][32]), so a 33rd
        # row would be rejected as corrupt and leave the whole set untextured - the
        # "NEWCASTLE set 4 looks corrupt (33)" failure. Cap at 32 by dropping the last
        # row; the decomp stream that follows is unchanged.
        npal = int.from_bytes(entry[:4], "little")
        if npal > 32:
            entry = struct.pack("<I", 32) + entry[4:4 + 32 * 32] + entry[4 + npal * 32:]
        out += entry
        out += b"\x00" * ((2048 - len(entry) % 2048) % 2048)
    return bytes(out)


def _data1_segment(blob, want):
    """(body_offset, size) of one DATA1 segment, or (None, 0)."""
    d1_off = struct.unpack_from("<I", blob, 8)[0]
    off = d1_off + 8
    while off + 8 <= len(blob):
        t, s = struct.unpack_from("<ii", blob, off)
        if t == 0xFF or s < 0 or off + 8 + s > len(blob):
            break
        if t == want:
            return off + 8, s
        off = off + 8 + ((s + 3) & ~3)
    return None, 0


def verify_wheels(blob):
    """Re-read the optional wheel segment: real FT4 models the engine can draw."""
    import lev1

    body, size = _data1_segment(blob, LUMP_CAR_WHEELS)
    if body is None:
        return None, 0

    n = struct.unpack_from("<i", blob, body)[0]
    if n < 1 or n > len(WHEEL_ORDER):
        return "wheel segment says %d entries (expected 1..%d)" % (n, len(WHEEL_ORDER)), 0

    got = 0
    for i in range(n):
        ofs = struct.unpack_from("<i", blob, body + 4 + i * 4)[0]
        if ofs == -1:
            continue
        if ofs < 0 or ofs >= size:
            return "wheel %d offset %d is outside the segment (%d)" % (i, ofs, size), 0

        model = lev1.decode_model(blob, body + ofs)
        if model.errors:
            return "wheel %d decoded with %d poly errors" % (i, len(model.errors)), 0
        if not model.vertices or not model.polys:
            return "wheel %d is empty" % i, 0
        if len(model.vertices) > 24:
            return "wheel %d has %d vertices (the draw path copies at most 24)" \
                % (i, len(model.vertices)), 0
        for p in model.polys:
            if p.kind != "FT4":
                return "wheel %d carries a %s poly (only FT4 is drawable)" % (i, p.kind), 0
        got += 1

    if got == 0:
        return "wheel segment carries no models", 0
    return None, got


def verify(blob):
    """Re-read the blob the way the engine's D2 reader would (scalemodels'), and
    check the normal half of it: every GT index must resolve inside the model's
    point_normals table, and the table must face the same way as the geometry.

    Returns (problem_or_None, stats).
    """
    import math
    import lev1
    import scalemodels as sm

    got = sm.d2_car_lump(blob)
    if not got:
        return "no car-models segment found", {}
    body, _size = got
    n = 0
    ngt = 0
    same = 0

    # THE THREE-OFFSET RULE. The engine takes a model only if clean, damaged and
    # low are all present and strictly increasing; a blob that fails this loads,
    # reports its size, and then every model in it is refused - which is exactly
    # how a missing third offset hid for so long. Checked here rather than only in
    # the writer so the self-check keeps saying it.
    for m in range(MAX_CAR_MODELS):
        c, d, l = struct.unpack_from("<3i", blob, body + 4 + m * 12)
        if c == -1:
            continue
        if not (c < d < l):
            return ("model %d has offsets (clean %d, damaged %d, low %d) - the engine "
                    "needs all three strictly increasing, or it refuses the model"
                    % (m, c, d, l)), {}
        if l >= _size:
            return "model %d low offset %d is outside the block (%d)" % (m, l, _size), {}
    for m in range(MAX_CAR_MODELS):
        st = sm.d2_model_stats(blob, body, m)
        if not st:
            continue
        n += 1
        if st["npol"] == 0 or st["nv"] == 0:
            return "model %d decoded but is empty" % m, {}

        model = lev1.decode_model(blob, body + 164 +
                                  struct.unpack_from("<i", blob, body + 4 + m * 12)[0])
        if model.errors:
            return "model %d decoded with %d poly errors" % (m, len(model.errors)), {}
        if not model.normals:
            return "model %d ships no point_normals table" % m, {}
        table = model.normals
        for p in model.polys:
            # Only GT3/GT4 carry per-vertex normal indices. FT3/FT4/F3/F4
            # are written without them (cars.c:2743 sorts codes 0/20/22 into
            # its own F3/FT3/GT3 lists). A non-GT poly must carry none; a GT
            # poly must carry one per vertex, inside the table, facing the
            # geometry.
            is_gt = p.kind in ("GT3", "GT4")
            if is_gt:
                if not p.n or len(p.n) != len(p.v):
                    return ("model %d: a %s poly carries %d normal index(es) for %d vertices"
                            % (m, p.kind, len(p.n), len(p.v))), {}
                if any(i >= len(table) for i in p.n):
                    return "model %d: a GT normal index is outside the table" % m, {}
                g = model._geo_normal(p)
                if g[0] == 0 and g[1] == 0 and g[2] == 0:
                    continue                    # zero-area poly: no face normal to test
                ngt += 1
                ns = model.poly_normals(p)
                tx = sum(x[0] for x in ns) / len(ns)
                ty = sum(x[1] for x in ns) / len(ns)
                tz = sum(x[2] for x in ns) / len(ns)
                tl = math.sqrt(tx * tx + ty * ty + tz * tz) or 1.0
                if (tx * g[0] + ty * g[1] + tz * g[2]) / tl > 0:
                    same += 1
                else:
                    return ("model %d: a %s poly's normals face into its geometry "
                            "(indices %s)" % (m, p.kind, p.n)), {}
            else:
                if p.n:
                    return ("model %d: a %s poly carries %d normal index(es); "
                            "non-GT polys must carry none" % (m, p.kind, len(p.n))), {}
    if not n:
        return "no models decoded", {}

    wheel_problem, wheel_count = verify_wheels(blob)
    if wheel_problem:
        return wheel_problem, {}

    return None, {"models": n, "gt": ngt, "hemisphere": same, "wheels": wheel_count}


def destination_slots(city, src_slots):
    """D2 model slots for a city's ascending source models, in order.

    BETAMIAMI pins source 2 (the COPCAR) to model 8 and source 3 (the 2TOR0
    buick) to model 3; source 4 stays on 4. The frontend offers models 1..4,
    so the cop sits on the extra slot and the buick on a visible one. The
    other sources fill the remaining compliant slots in order, so a pin never
    displaces a body.
    """
    dst = list(D2_COMPLIANT_MODELS[:len(src_slots)])
    if city != "BETAMIAMI":
        return dst

    pins = {src: d for src, d in BETA_MIAMI_PINS.items()
            if src in src_slots and d in dst}
    if not pins:
        return dst

    free = [d for d in dst if d not in pins.values()]
    return [pins[src] if src in pins else free.pop(0) for src in src_slots]


def _beta_miami_body_base(name):
    """The body a beta paint name belongs to.

    The early table names textures (0TOR0, POLICE10, 1COP1), not level models;
    the body token is TOR (Torino) or COP/POLICE (the cop car).
    """
    if "TOR" in name:
        return "TORINO"
    if "COP" in name or "POLICE" in name:
        return "COPCAR"
    return None


def _source_car_group_bases(blob):
    """The car groups in the order lev1.car_models yields them."""
    import euro43
    import lev1
    order = []
    for _slot, name, _model in lev1.level_models(blob):
        if not name:
            continue
        base = next((b for b in euro43.CAR_BASES if name.startswith(b)), None)
        if base is not None and base not in order:
            order.append(base)
    return order


def _beta_miami_name_groups(blob):
    """{paint name: {source group index}} from the polys that draw it."""
    import euro43
    import lev1
    import pages1

    rows = euro43.texture_rows(blob)
    by_row = {}
    for page, detail in pages1.details(blob):
        name = detail.get("name")
        if not name:
            continue
        row = rows.get(page, {}).get(detail.get("id"))
        if row is not None:
            by_row.setdefault((page, row), set()).add(name)

    out = {}
    for m, variants in lev1.car_models(blob):
        clean = variants.get("clean")
        if clean is None:
            continue
        for p in clean.polys:
            if p.kind not in ("FT3", "FT4", "GT3", "GT4"):
                continue
            for name in by_row.get((p.texture_set, p.texture_id), ()):
                out.setdefault(name, set()).add(m)
    return out


def verify_beta_miami_cars(blob, items, baked, perms, specs):
    """Assert every beta car name and the 4 -> 4 pin survive the bake.

    The early names are paint/texture names, not level-model names; each is
    resolved to the source car group(s) that draw it (or, for a paint name no
    baked model uses, to its body by the TOR/COP token). A name fails when it is
    absent from the level, or when none of its bodies is baked with a non-empty
    clean record. Also checks the pin and that no baked car poly still names set
    0, 255, or a page the blob does not carry.
    """
    import lev1
    import pages1
    import scalemodels as sm

    names = [s.decode("ascii", "replace")
             for s in pages1.texture_names(blob).split(b"\x00") if s]
    if not names:
        raise SystemExit("BETAMIAMI: the early name table is empty")
    present = set(names)

    problems = []
    if BETA_MIAMI_EARLY_CAR_NAMES[BETA_MIAMI_SRC] != "2TOR0":
        problems.append("pin: car-list index %d is %s, not 2TOR0"
                        % (BETA_MIAMI_SRC,
                           BETA_MIAMI_EARLY_CAR_NAMES[BETA_MIAMI_SRC]))

    group_bases = _source_car_group_bases(blob)
    name_groups = _beta_miami_name_groups(blob)
    src_to_dst = {it["d1_slot"]: dst for dst, it in enumerate(items)
                  if it.get("geom") is not None}

    got = sm.d2_car_lump(baked)
    if not got:
        raise SystemExit("BETAMIAMI: the baked blob has no car-models segment")
    body, _size = got

    def clean_model(dst):
        c, _d, _l = struct.unpack_from("<3i", baked, body + 4 + dst * 12)
        if c == -1:
            return None
        model = lev1.decode_model(baked, body + 164 + c)
        if not model.vertices or not model.polys:
            return None
        return model

    for name in BETA_MIAMI_EARLY_CAR_NAMES:
        if name not in present:
            problems.append("%s: not in BETAMIAMI's early name table" % name)
            continue
        groups = set(name_groups.get(name, ()))
        if not groups:
            base = _beta_miami_body_base(name)
            if base in group_bases:
                groups.add(group_bases.index(base))
        if not groups:
            problems.append("%s: no car body in the source level" % name)
            continue
        if not any(src_to_dst.get(src) is not None and
                   clean_model(src_to_dst[src]) is not None
                   for src in groups):
            problems.append("%s: car body %s has no non-empty clean record"
                            % (name, ", ".join(str(src) for src in sorted(groups))))

    for src, dst in sorted(BETA_MIAMI_PINS.items()):
        pin_item = items[dst]
        if pin_item.get("d1_slot") != src:
            problems.append("pin: destination %d is source %s, expected %d"
                            % (dst, pin_item.get("d1_slot"), src))
        elif clean_model(dst) is None:
            problems.append("pin: destination %d has no non-empty clean record"
                            % dst)

    allowed = {s for s, _l, _o, _b, _z in perms + specs}
    for dst, it in enumerate(items):
        if it.get("geom") is None:
            continue
        model = clean_model(dst)
        if model is None:
            problems.append("model %d: no non-empty clean record" % dst)
            continue
        # Only textured records name a page. F3/F4 are emitted untextured
        # (F3 code 0 carries no set byte, so it decodes as set 0) and the
        # engine draws them flat in the B3 pass, so they are not unloadable.
        bad = [p for p in model.polys
               if p.kind in lev1.TEXTURED and (
                   p.texture_set == 0 or p.texture_set == 255
               or p.texture_set not in allowed)]
        if bad:
            problems.append("model %d: %d car poly(s) name set 0/255 or a missing page"
                            % (dst, len(bad)))

    if problems:
        raise SystemExit("BETAMIAMI: the bake would leave cars unloadable:\n  "
                         + "\n  ".join(problems))
    print("   beta check: %d car names, %d models, %d baked page sets, no untextured polys"
          % (len(BETA_MIAMI_EARLY_CAR_NAMES),
             sum(1 for it in items if it.get("geom") is not None), len(allowed)))


def bonus_request(city, bonus=None, no_bonus=False):
    """{car name: destination model or None} for the bonus cars a city should carry.

    `bonus` is the --bonus text ("REDBUICK" or "REDBUICK:2", comma separated); with
    none given the city's BONUS_CITIES default applies (Beta Miami carries the red
    Buick in its first free compliant model). `no_bonus` clears it."""
    if no_bonus:
        return {}
    if bonus is None:
        return dict(BONUS_CITIES.get(city, {}))
    out = {}
    for part in bonus.split(","):
        part = part.strip()
        if not part:
            continue
        name, _sep, dst = part.partition(":")
        name = name.strip().upper()
        out[name] = int(dst) if dst.strip() else BONUS_CITIES.get(city, {}).get(name)
    return out


def bonus_geoms(city, levels_dir, bonus=None, no_bonus=False, taken=()):
    """[(name, destination model, geom)] the bonus cars that CAN be built here.

    The .LCF writer calls this too, so the cosmetics record and the model it
    describes always agree on which cars exist and in which slot."""
    import bonus_car
    out = []
    for name, dest in sorted(bonus_request(city, bonus, no_bonus).items()):
        if name != bonus_car.NAME:
            continue
        if dest is None:
            free = [m for m in D2_COMPLIANT_MODELS if m not in taken]
            if not free:
                continue
            dest = free[0]
        built = bonus_car.build(levels_dir)
        if built is not None:
            out.append((name, dest, built))
    return out


def add_bonus_cars(items, city, levels_dir, bonus=None, no_bonus=False):
    """Put each bonus car in its free slot; returns the built cars (for reporting).

    A slot that already holds a car, or PC art that is not on this machine, skips
    that bonus with a message and never fails the bake."""
    import bonus_car
    done = []
    for name, dest in sorted(bonus_request(city, bonus, no_bonus).items()):
        if name != bonus_car.NAME:
            print("   bonus car: %s is not a known bonus car" % name)
            continue
        if dest is None:
            free = [m for m in D2_COMPLIANT_MODELS if items[m]["geom"] is None]
            if not free:
                print("   bonus car %s: no free model slot" % name)
                continue
            dest = free[0]
        if not 0 <= dest < MAX_CAR_MODELS or dest in D2_GAP_MODELS:
            print("   bonus car %s: model %d is not addressable by the engine" % (name, dest))
            continue
        if items[dest]["geom"] is not None:
            print("   bonus car %s: model %d is already a car; skipped" % (name, dest))
            continue
        built = bonus_car.build(levels_dir)
        if built is None:
            print("   bonus car %s: its PC art (DRIVERPC/Levels/redbuick) is not beside "
                  "this install; %s is baked without it" % (name, city))
            continue
        EXTRA_PAGES[name] = dict(built["pages"])
        items[dest] = {"pool_index": dest, "geom": built["geom"],
                       "scale": built["geom"]["scale"], "d1_slot": -1, "bonus": name}
        done.append((dest, built))
    return done


def remove_bonus_cars(items, done):
    for dest, built in done:
        items[dest] = {"pool_index": dest, "geom": None, "scale": d1pool.SCALE}
        EXTRA_PAGES.pop(built["name"], None)


def bake_one_city(args, levels_dir):
    """Bake ONE Driver 1 city's own car models, in its own SLOT order.

    An .LCF describes a city's thirteen model slots, so the .LEV beside it must
    carry that city's cars in the SAME slots - a deduped pool would put model 0's
    description on whatever car happened to sort first, and every car in the city
    would then get the wrong colours, wheels and collision box. Slots the city has
    no car in stay empty (-1 offsets), because the .LCF has a record for them too.

    Writes out/d1cities/<CITY>.LEV.
    """
    import lev1
    import d1pool

    src_blob = open(os.path.join(levels_dir, d1pool.source_file(args.city, levels_dir) + ".LEV"), "rb").read()
    blob = src_blob

    by_slot = {}
    for m, variants in lev1.car_models(blob):
        model = variants.get("clean")
        if model is None and variants:
            model = next(iter(variants.values()))
        if model is None or not model.vertices:
            continue

        # The pool's own non-car test, so a level that ships a prop in its car
        # table (CREDITS slot 0 is a 52x49x48 box) does not get it offered as a car.
        # Reusing MIN_LENGTH_RAW rather than a second threshold is what keeps the .LEV
        # and the .LCF describing the same set of cars.
        _bb = model.bbox()
        if _bb is None or (_bb[5] - _bb[2]) < d1pool.MIN_LENGTH_RAW:
            continue
        g = d1pool.geom_record(m, [(args.city, m)], model, variants.get("damaged"))
        by_slot[m] = {"pool_index": m, "geom": g, "scale": g["scale"]}

    # REMAP onto Driver 2's compliant models - do not write at Driver 1's numbers.
    # Driver 1's cars sit on models 0,1,2,5,6,7,8(,9), and 5/6/7 are exactly the
    # three models NO Driver 2 city holds data for: a car written there resolves
    # nothing, the import silently falls back, and the player keeps their own car.
    # So take the city's cars in their own ascending order and lay them on D2's
    # compliant models - the four its frontend offers first, then the extras.
    src_slots = [s for s in sorted(by_slot) if s not in SHELVED_SOURCES.get(args.city, ())]
    if len(src_slots) > len(D2_COMPLIANT_MODELS):
        raise SystemExit("%s ships %d cars but only %d D2-compliant models exist"
                         % (args.city, len(src_slots), len(D2_COMPLIANT_MODELS)))

    empty = {"pool_index": 0, "geom": None, "scale": d1pool.SCALE}
    dst_slots = destination_slots(args.city, src_slots)
    items = [dict(empty, pool_index=s) for s in range(MAX_CAR_MODELS)]
    for d1_slot, d2_slot in zip(src_slots, dst_slots):
        it = dict(by_slot[d1_slot])
        it["pool_index"] = d2_slot
        it["d1_slot"] = d1_slot          # provenance: where the car really came from
        items[d2_slot] = it

    # The rule, asserted rather than assumed.
    for gap in D2_GAP_MODELS:
        if items[gap]["geom"] is not None:
            raise SystemExit("%s would write model %d, which no Driver 2 city holds "
                             "data for - the engine could never address it"
                             % (args.city, gap))

    # Every D1 city wears MIAMI's wheel art: its own city's fast/damaged sprites
    # are not all usable (FRISCO's FASTWHEEL drew its sprite background).
    wheels = collect_wheels(levels_dir,
                            args.city if args.city in SELF_WHEEL_CITIES
                            else WHEEL_SOURCE_CITY)
    grey = (args.city == "BETAMIAMI")
    EXTRA_PAGES.clear()
    bonus = add_bonus_cars(items, args.city, levels_dir, getattr(args, "bonus", None),
                           getattr(args, "no_bonus", False))
    remap, tex_remap, perms, specs, (flat_set, flat_index) = build_page_plan(
        items, levels_dir, wheels, grey_fallback=grey)
    if bonus and len(perms) > 16:        # (only the city's own pages can overflow it)
        # The permanent list is a fixed 16-slot region; a bonus page that does not
        # fit would corrupt the special list, so the city keeps its own cars only.
        print("   bonus car: %d permanent pages would not fit the 16-slot list; "
              "baking %s without it" % (len(perms), args.city))
        remove_bonus_cars(items, bonus)
        bonus = []
        remap, tex_remap, perms, specs, (flat_set, flat_index) = build_page_plan(
            items, levels_dir, wheels, grey_fallback=grey)
    for w in wheels:
        if w is None:
            continue
        for p in w["geom"]["polys"]:
            if p["set"] == 255:              # untextured marker: shares the wheel sprite
                continue
            if (w["level"], p["set"]) not in remap:
                raise SystemExit("%s wheel %s names set %d, which is not in that "
                                 "level's page lists" % (args.city, w["name"], p["set"]))

    apply_page_plan(items, wheels, remap, tex_remap, flat_set, flat_index,
                    grey_fallback=grey)
    siren_models = set(COP_DEST_MODELS.get(args.city, ()))
    bake_stats = {}
    out = build_file(items, perms, specs, levels_dir, remap, tex_remap, wheels,
                     siren_models, bake_stats)
    if grey:
        verify_beta_miami_cars(src_blob, items, out, perms, specs)

    if not os.path.isdir(args.out):
        os.makedirs(args.out)
    name = args.name if args.name != "D1POOL.LEV" else args.city + ".LEV"
    path = os.path.join(args.out, name)
    with open(path, "wb") as f:
        f.write(out)

    filled = [it for it in items if it["geom"]]
    print("baked %s: %d of %d slots have a car -> %s (%d bytes)"
          % (args.city, len(filled), MAX_CAR_MODELS, path, len(out)))
    for n, it in enumerate(items):
        g = it["geom"]
        if g is None:
            print("   slot %2d: empty" % n)
            continue
        print("   slot %2d: %d verts, %d tris, normals %s"
              % (n, g["verts"], g["tris"], g.get("normals_source")))
    for dest, built in bonus:
        import bonus_car
        print("   bonus car in model %d: %s" % (dest, bonus_car.describe(built)))
    print("   wheels: %s" % ", ".join(
        ("%s from %s" % (w["name"], w["level"])) if w else "absent" for w in wheels))
    print("   texture sets: %d permanent + %d special" % (len(perms), len(specs)))
    print("   normal resolution: %d poly(s) got a flat normal, %d had a source normal flipped"
          % (bake_stats.get("fallback_normals", 0),
             bake_stats.get("flipped_normals", 0)))
    if bake_stats.get("normal_table_full"):
        print("   normal table: at the %d-entry byte limit, %d reference(s) reused "
              "the closest entry" % (MAX_POINT_NORMALS,
                                     bake_stats["normal_table_full"]))
    print("   damage: %d model(s) with Driver 1's dented mesh (%d fascia vertices mirrored), "
          "%d with a clean copy, damage table for %d model(s)"
          % (bake_stats.get("damaged_models", 0), bake_stats.get("mirrored_vertices", 0),
             bake_stats.get("clean_copy_damaged", 0), bake_stats.get("dent_models", 0)))
    problem, stats = verify(out)
    if stats:
        print("   normals: %d GT polys, table faces the geometry in %.1f%%"
              % (stats["gt"], 100.0 * stats["hemisphere"] / max(stats["gt"], 1)))
    print("   self-check: %s" % (problem if problem else "the blob re-reads cleanly"))
    return 1 if problem else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pool", default=os.path.join(os.path.dirname(
                        os.path.abspath(__file__)), "out", "pool.json"),
                    help="a pool.json from d1pool.py (not needed with --city)")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(
                        os.path.abspath(__file__)), "out", "bake"),
                    help="output directory (gitignored)")
    ap.add_argument("--first", type=int, default=MAX_CAR_MODELS,
                    help="how many pool items to bake (max %d)" % MAX_CAR_MODELS)
    ap.add_argument("--name", default="D1POOL.LEV", help="output file name")
    ap.add_argument("--levels", default=LEVELS_DIR,
                    help="directory of the source DRIVER/LEVELS/*.LEV files")
    ap.add_argument("--bonus", default=None, metavar="CAR[:MODEL]",
                    help="bonus car(s) to bake into the city's free slots, e.g. "
                         "REDBUICK:2 (Beta Miami carries REDBUICK in model 2 by default)")
    ap.add_argument("--no-bonus", action="store_true",
                    help="bake without any bonus car, even Beta Miami's default")
    ap.add_argument("--city", default=None,
                    help="bake ONE Driver 1 city's own car models, in SLOT order - "
                         "what that city's .LCF describes (see SPOOFED_CITIES.md)")
    args = ap.parse_args(argv)
    levels_dir = args.levels

    if args.city:
        return bake_one_city(args, levels_dir)

    index = json.load(open(args.pool))
    keep = index["items"][:args.first]
    if not keep:
        print("pool has no items")
        return 1

    # the pool items carry geometry in their geom.json, not inline (pool.json is
    # the index) - load it
    items = []
    pooldir = os.path.dirname(args.pool)
    for it in keep:
        g = json.load(open(os.path.join(pooldir, it["geom"])))
        items.append({"pool_index": it["pool_index"], "geom": g,
                      "scale": g["scale"]})

    # One set number means a different page in another level, so a pool that
    # flattens seven levels has to renumber - otherwise two cities' cars would
    # share a page. Do it before anything reads the polys.
    wheels = collect_wheels(levels_dir)
    remap, tex_remap, perms, specs, (flat_set, flat_index) = build_page_plan(items, levels_dir, wheels)
    for w in wheels:
        if w is None:
            continue
        for p in w["geom"]["polys"]:
            if p["set"] == 255:              # untextured marker: shares the wheel sprite
                continue
            if (w["level"], p["set"]) not in remap:
                raise SystemExit("pool wheel %s names set %d, which is not in that "
                                 "level's page lists" % (w["name"], p["set"]))

    apply_page_plan(items, wheels, remap, tex_remap, flat_set, flat_index)
    bake_stats = {}
    blob = build_file(items, perms, specs, levels_dir, remap, tex_remap, wheels,
                      stats=bake_stats)

    if not os.path.isdir(args.out):
        os.makedirs(args.out)
    path = os.path.join(args.out, args.name)
    with open(path, "wb") as f:
        f.write(blob)

    print("baked %d shapes -> %s (%d bytes)" % (len(items), path, len(blob)))
    for n, it in enumerate(items):
        g = it["geom"]
        print("   model %2d <- pool %2d (%s): %d verts, %d tris, normals %s"
              % (n, it["pool_index"], g["sources"][0][0], g["verts"], g["tris"],
                 g.get("normals_source")))
    print("   texture sets: %d permanent + %d special, from %d source levels"
          % (len(perms), len(specs),
             len({lvl for _s, lvl, _o, _b, _z in perms + specs})))
    print("   normal resolution: %d poly(s) got a flat normal, %d had a source normal flipped"
          % (bake_stats.get("fallback_normals", 0),
             bake_stats.get("flipped_normals", 0)))
    if bake_stats.get("normal_table_full"):
        print("   normal table: at the %d-entry byte limit, %d reference(s) reused "
              "the closest entry" % (MAX_POINT_NORMALS,
                                     bake_stats["normal_table_full"]))
    problem, stats = verify(blob)
    if stats:
        print("   normals: %d GT polys, table faces the geometry in %.1f%%"
              % (stats["gt"], 100.0 * stats["hemisphere"] / max(stats["gt"], 1)))
    print("   self-check: %s" % (problem if problem else "the blob re-reads cleanly"))
    return 1 if problem else 0


if __name__ == "__main__":
    sys.exit(main())
