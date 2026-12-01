#!/usr/bin/env python3
"""pclev.py - read Driver 1 PC level files (Levels/*.lev), read-only.

The PC level is a flat lump list: an int count, then count x ``{int type,
int size}`` headers, then the lump bodies back to back.  The lumps we read:

    1   models           int count, then count x ``{int size, body}``
    12  model names      NUL-separated strings, one per model (many empty)
    0   textures         palettes + texture pages
    5   texture names    16-byte records: 8-char name, page, x, y, w-1, h-1

The model record is the community loader's ``dmodel_pc_t`` (dmodel_pc.h): a
56-byte header of counts, radii and file offsets, followed by float32
vertices, clip planes, float32 normals, the texture-index bytes and a
byte-typed face stream.  Face types 16..23 map to:

    16 flat triangle (16)   17 unknown       18 colour triangle (20)
    19 colour quad (22)     20 flat-textured triangle (20)
    21 flat-textured quad (24)   22 textured triangle (24)
    23 textured quad (32)

An instance model (``model_ref != -1``) borrows the parent's vertex array and
keeps only its own faces, normals and texture pages (PLAYERCAR15 ->
PLAYERCAR8).

``--obj`` writes an OBJ with UVs in file order (the loader's "UVs are
reversed" comment is wrong - measured on the data), one material per page as
``set<S>_id0`` (textured), ``set<S>_id0_ft`` (flat-textured) or ``flat``
(untextured).  ``--set-map page=set`` renumbers the raw page bytes to small
engine set ids.

Nothing is written to the level file.
"""

import argparse
import os
import struct
import sys

LUMP_TEXTURES = 0
LUMP_MODELS = 1
LUMP_ROADBOUNDS = 2
LUMP_TEXTURENAMES = 5
LUMP_MODELNAMES = 12
LUMP_EVENT_MODELS = 13

FACE_FLAT_TRI = 16
FACE_UNKNOWN = 17
FACE_COLOUR_TRI = 18
FACE_COLOUR_QUAD = 19
FACE_FLAT_TEX_TRI = 20
FACE_FLAT_TEX_QUAD = 21
FACE_TEX_TRI = 22
FACE_TEX_QUAD = 23

FACE_SIZES = {
    FACE_FLAT_TRI: 16,
    FACE_UNKNOWN: 16,          # no struct in the loader; assumed
    FACE_COLOUR_TRI: 20,
    FACE_COLOUR_QUAD: 22,
    FACE_FLAT_TEX_TRI: 20,
    FACE_FLAT_TEX_QUAD: 24,
    FACE_TEX_TRI: 24,
    FACE_TEX_QUAD: 32,
}

FACE_NAMES = {
    FACE_FLAT_TRI: "F3",
    FACE_UNKNOWN: "UNK",
    FACE_COLOUR_TRI: "F3",
    FACE_COLOUR_QUAD: "F4",
    FACE_FLAT_TEX_TRI: "FT3",
    FACE_FLAT_TEX_QUAD: "FT4",
    FACE_TEX_TRI: "GT3",
    FACE_TEX_QUAD: "GT4",
}

# (kind, verts, has_normals, has_uvs)
FACE_SHAPE = {
    FACE_FLAT_TRI: ("F3", 3, False, False),
    FACE_UNKNOWN: ("UNK", 0, False, False),
    FACE_COLOUR_TRI: ("F3", 3, False, False),
    FACE_COLOUR_QUAD: ("F4", 4, False, False),
    FACE_FLAT_TEX_TRI: ("FT3", 3, False, True),
    FACE_FLAT_TEX_QUAD: ("FT4", 4, False, True),
    FACE_TEX_TRI: ("GT3", 3, True, True),
    FACE_TEX_QUAD: ("GT4", 4, True, True),
}


def read_lumps(blob):
    """[(type, size, body_offset)] from the flat lump list."""
    if len(blob) < 4:
        raise ValueError("level too small")
    count = struct.unpack_from("<i", blob, 0)[0]
    off = 4
    lumps = []
    for _ in range(count):
        if off + 8 > len(blob):
            break
        t, s = struct.unpack_from("<ii", blob, off)
        off += 8
        lumps.append((t, s, off))
        off += s
    return lumps


def lump_of(lumps, lump_type):
    for t, s, off in lumps:
        if t == lump_type:
            return s, off
    return None


def model_records(blob, off, size):
    """[(body_offset, size)] of each model record in the models lump."""
    count = struct.unpack_from("<i", blob, off)[0]
    p = off + 4
    end = off + size
    records = []
    for _ in range(count):
        if p + 4 > end:
            break
        msize = struct.unpack_from("<i", blob, p)[0]
        p += 4
        records.append((p, msize))
        p += msize
    return records


def model_names(blob, off, size, count):
    """count NUL-separated names from the names lump."""
    names = []
    p = off
    end = off + size
    for _ in range(count):
        j = p
        while j < end and blob[j] != 0:
            j += 1
        names.append(blob[p:j].decode("latin1", "replace"))
        p = j + 1
    return names


def texture_names(blob, off, size):
    """[(name, page, x, y, w, h)] from the texture-name records.

    Lump 5 is ``int count`` then count x 16-byte records:
    8-char NUL-padded name, page (u8), x (u8), y (u8), width-1 (u8),
    height-1 (u8), then 3 bytes padding.
    """
    if size < 4:
        return []
    count = struct.unpack_from("<i", blob, off)[0]
    p = off + 4
    recs = []
    for i in range(count):
        raw = blob[p + i * 16:p + i * 16 + 16]
        name = raw[0:8].split(b"\0", 1)[0].decode("latin1", "replace")
        page = raw[8]
        x, y = raw[9], raw[10]
        w, h = raw[11], raw[12]
        recs.append((name, page, x, y, w, h))
    return recs


class Face(object):
    __slots__ = ("type", "kind", "texture", "v", "n", "uv", "color", "size")

    def __init__(self, ftype, kind, texture, v, n, uv, color, size):
        self.type = ftype
        self.kind = kind
        self.texture = texture          # byte: the page this face samples
        self.v = v                      # vertex indices
        self.n = n                      # normal indices ([] for flat kinds)
        self.uv = uv                    # [(u, v)] byte pairs ([] for colour)
        self.color = color              # (r, g, b) or None
        self.size = size


class Model(object):
    __slots__ = ("index", "name", "usage", "model_ref", "modelflags",
                 "radius1", "radius2", "num_verts", "num_faces",
                 "num_normals", "num_textures", "texindex", "vertices",
                 "normals", "clip", "faces", "errors", "base", "size",
                 "offsets")

    def __init__(self):
        self.index = -1
        self.name = ""
        self.usage = 0
        self.model_ref = 0
        self.modelflags = 0
        self.radius1 = self.radius2 = 0.0
        self.num_verts = self.num_faces = self.num_normals = self.num_textures = 0
        self.texindex = b""
        self.vertices = []
        self.normals = []
        self.clip = []
        self.faces = []
        self.errors = []
        self.base = 0
        self.size = 0
        self.offsets = {}


def decode_faces(blob, base, faces_ofs, nf):
    """Walk the typed face stream. Field offsets follow dmodel_pc.h."""
    faces = []
    errors = []
    off = base + faces_ofs
    for i in range(nf):
        if off >= len(blob):
            errors.append((i, "eof"))
            break
        ftype = blob[off]
        size = FACE_SIZES.get(ftype)
        if size is None:
            errors.append((i, "type %d" % ftype))
            break
        rec = blob[off:off + size]
        kind, nverts, has_n, has_uv = FACE_SHAPE[ftype]
        texture = rec[1]
        v, n, uv, color = [], [], [], None
        if ftype == FACE_FLAT_TRI:              # 16: flat colour tri
            v = struct.unpack_from("<3H", rec, 2)
            color = (rec[12], rec[13], rec[14])
        elif ftype == FACE_COLOUR_TRI:          # 18: colour tri + 3 normals
            v = struct.unpack_from("<3H", rec, 2)
            n = struct.unpack_from("<3H", rec, 10)
            color = (rec[16], rec[17], rec[18])
        elif ftype == FACE_COLOUR_QUAD:         # 19: colour quad + 4 normals
            v = struct.unpack_from("<4H", rec, 2)
            n = struct.unpack_from("<4H", rec, 10)
            color = (rec[18], rec[19], rec[20])
        elif ftype == FACE_FLAT_TEX_TRI:        # 20: flat-textured tri
            v = struct.unpack_from("<3H", rec, 2)
            uv = [(rec[10], rec[11]), (rec[12], rec[13]), (rec[14], rec[15])]
            color = (rec[16], rec[17], rec[18])
        elif ftype == FACE_FLAT_TEX_QUAD:       # 21: flat-textured quad
            v = struct.unpack_from("<4H", rec, 2)
            uv = [(rec[12], rec[13]), (rec[14], rec[15]),
                  (rec[16], rec[17]), (rec[18], rec[19])]
            color = (rec[20], rec[21], rec[22])
        elif ftype == FACE_TEX_TRI:             # 22: textured tri + 3 normals
            v = struct.unpack_from("<3H", rec, 2)
            n = struct.unpack_from("<3H", rec, 8)
            uv = [(rec[14], rec[15]), (rec[16], rec[17]), (rec[18], rec[19])]
            color = (rec[20], rec[21], rec[22])
        elif ftype == FACE_TEX_QUAD:            # 23: textured quad + 4 normals
            v = struct.unpack_from("<4H", rec, 2)
            n = struct.unpack_from("<4H", rec, 12)
            uv = [(rec[20], rec[21]), (rec[22], rec[23]),
                  (rec[24], rec[25]), (rec[26], rec[27])]
            color = (rec[28], rec[29], rec[30])
        faces.append(Face(ftype, kind, texture, list(v), list(n), uv, color, size))
        off += size
    return faces, errors


def decode_model(blob, base, size):
    m = Model()
    m.base = base
    m.size = size
    if size < 56:
        m.errors.append(("header", "size %d < 56" % size))
        return m
    m.usage, m.model_ref, m.modelflags = struct.unpack_from("<iii", blob, base)
    m.radius1, m.radius2 = struct.unpack_from("<ff", blob, base + 12)
    (m.num_verts, m.num_faces, m.num_normals,
     m.num_textures) = struct.unpack_from("<HHHH", blob, base + 20)
    (texindex_ofs, verts_ofs, clipnorms_ofs, norms_ofs,
     faces_ofs) = struct.unpack_from("<5i", blob, base + 28)
    unknown_ofs, boxes_ofs = struct.unpack_from("<ii", blob, base + 48)
    m.offsets = {"texindex": texindex_ofs, "verts": verts_ofs,
                 "clipnorms": clipnorms_ofs, "norms": norms_ofs,
                 "faces": faces_ofs, "unknown": unknown_ofs, "boxes": boxes_ofs}

    if verts_ofs:
        p = base + verts_ofs
        m.vertices = [struct.unpack_from("<3f", blob, p + i * 12)
                      for i in range(m.num_verts)]
    if norms_ofs:
        p = base + norms_ofs
        m.normals = [struct.unpack_from("<3f", blob, p + i * 12)
                     for i in range(m.num_normals)]
    if clipnorms_ofs:
        p = base + clipnorms_ofs
        m.clip = [struct.unpack_from("<4f", blob, p + i * 16)
                  for i in range(m.num_faces)]
    if texindex_ofs:
        m.texindex = blob[base + texindex_ofs:
                          base + texindex_ofs + m.num_textures]
    if faces_ofs:
        m.faces, m.errors = decode_faces(blob, base, faces_ofs, m.num_faces)
    return m


class Level(object):
    def __init__(self, path):
        self.path = path
        self.blob = open(path, "rb").read()
        self.lumps = read_lumps(self.blob)
        mrec = lump_of(self.lumps, LUMP_MODELS)
        nrec = lump_of(self.lumps, LUMP_MODELNAMES)
        trec = lump_of(self.lumps, LUMP_TEXTURENAMES)
        self.models = []
        if mrec:
            size, off = mrec
            self.records = model_records(self.blob, off, size)
            names = []
            if nrec:
                names = model_names(self.blob, nrec[1], nrec[0], len(self.records))
            for i, (bo, ms) in enumerate(self.records):
                m = decode_model(self.blob, bo, ms)
                m.index = i
                m.name = names[i] if i < len(names) else ""
                self.models.append(m)
        self.texnames = []
        if trec:
            self.texnames = texture_names(self.blob, trec[1], trec[0])

    def resolve(self, model):
        """Return the model whose vertex/normal arrays this model uses."""
        m = model
        seen = set()
        while m is not None and m.model_ref != -1 and m.model_ref != 0 \
                and m.model_ref not in seen:
            seen.add(m.model_ref)
            if 0 <= m.model_ref < len(self.models):
                m = self.models[m.model_ref]
            else:
                break
        return m

    def effective(self, model):
        """(vertices, normals, faces, texindex) with instance arrays resolved.

        An instance (model_ref >= 0) borrows its parent's vertex array when it
        carries none of its own, and its parent's normals likewise; it keeps its
        own faces and texture pages.
        """
        parent = self.resolve(model)
        verts = model.vertices if model.vertices else \
            (parent.vertices if parent is not None else [])
        norms = model.normals if model.normals else \
            (parent.normals if parent is not None else [])
        return verts, norms, model.faces, model.texindex


def obj_setmap(faces, setmap=None):
    """{page: set} for the pages the textured faces sample."""
    pages = []
    for f in faces:
        if f.kind in ("GT3", "GT4", "FT3", "FT4") and f.texture not in pages:
            pages.append(f.texture)
    if setmap:
        out = dict(setmap)
        nxt = 1
        for p in pages:
            if p not in out:
                while nxt in out.values():
                    nxt += 1
                out[p] = nxt
        return out
    return {p: i + 1 for i, p in enumerate(pages)}


def _face_normal(verts, f):
    a = verts[f.v[0]]
    b = verts[f.v[1]]
    c = verts[f.v[2]]
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    nx = uy * vz - uz * vy
    ny = uz * vx - ux * vz
    nz = ux * vy - uy * vx
    L = (nx * nx + ny * ny + nz * nz) ** 0.5 or 1.0
    return (nx / L, ny / L, nz / L)


def write_obj(path, verts, norms, faces, name="model", scale=1.0, setmap=None,
              idfn=None):
    """Write an OBJ for a decoded PC model.

    UVs are written in file order (u/255, 1-v/255).  Textured faces become
    ``set<S>_id0``, flat-textured ``set<S>_id0_ft`` and untextured ``flat``.
    ``idfn(face)`` (optional) returns the texture id M to write instead of 0,
    which is how a caller decides which faces share a CLUT row.
    """
    smap = obj_setmap(faces, setmap)
    vt, vn = [], []
    vt_index, vn_index = {}, {}

    def norm_key(n):
        return (round(n[0], 6), round(n[1], 6), round(n[2], 6))

    def get_vt(u, v):
        key = (round(u / 255.0, 6), round(1.0 - v / 255.0, 6))
        if key not in vt_index:
            vt_index[key] = len(vt) + 1
            vt.append(key)
        return vt_index[key]

    def get_vn(n):
        key = norm_key(n)
        if key not in vn_index:
            vn_index[key] = len(vn) + 1
            vn.append(key)
        return vn_index[key]

    records = []
    for f in faces:
        if len(f.v) < 3:
            continue
        tid = idfn(f) if idfn else 0
        if f.kind in ("GT3", "GT4"):
            mat = "set%d_id%d" % (smap[f.texture], tid)
        elif f.kind in ("FT3", "FT4"):
            mat = "set%d_id%d_ft" % (smap[f.texture], tid)
        else:
            mat = "flat"
        toks = []
        for i, vi in enumerate(f.v):
            tok = str(vi + 1)
            if f.kind in ("GT3", "GT4", "FT3", "FT4") and f.uv \
                    and len(f.uv) == len(f.v):
                tok += "/%d" % get_vt(*f.uv[i])
            else:
                tok += "/"
            if f.kind in ("GT3", "GT4") and f.n and len(f.n) == len(f.v) \
                    and f.n[i] < len(norms):
                nn = norms[f.n[i]]
            else:
                nn = _face_normal(verts, f)
            tok += "/%d" % get_vn(nn)
            toks.append(tok)
        records.append((mat, " ".join(toks)))

    with open(path, "w") as fh:
        fh.write("# pclev: %s\n" % name)
        fh.write("o %s\n" % name)
        for x, y, z in verts:
            fh.write("v %.6f %.6f %.6f\n" % (x * scale, y * scale, z * scale))
        for u, v in vt:
            fh.write("vt %.6f %.6f\n" % (u, v))
        for nx, ny, nz in vn:
            fh.write("vn %.6f %.6f %.6f\n" % (nx, ny, nz))
        cur = None
        for mat, tok in records:
            if mat != cur:
                fh.write("usemtl %s\n" % mat)
                cur = mat
            fh.write("f %s\n" % tok)


CAR_PREFIXES = ("PLAYERCAR", "CIVCAR", "COPCAR", "HELICOPTER")


def is_car(name):
    return name.startswith(CAR_PREFIXES)


def verify(lev):
    car_bad = []
    other_types = {}
    other_models = 0
    ncar = 0
    for m in lev.models:
        if is_car(m.name):
            ncar += 1
            if m.errors:
                car_bad.append((m.index, m.name, m.errors))
            if m.model_ref not in (-1, 0):
                parent = lev.resolve(m)
                if parent is m or parent is None or parent.num_verts == 0:
                    car_bad.append((m.index, m.name,
                                    "unresolved ref %d" % m.model_ref))
        elif m.errors:
            other_models += 1
            for e in m.errors:
                msg = e[1] if isinstance(e, (tuple, list)) and len(e) > 1 else str(e)
                other_types[msg] = other_types.get(msg, 0) + 1
    print("%s: %d car models, %d with problems" % (lev.path, ncar, len(car_bad)))
    for i, name, err in car_bad:
        print("  car model %d %r : %s" % (i, name, err))
    if other_models:
        print("  (%d non-car models use other face types: %s)"
              % (other_models, dict(sorted(other_types.items()))))
    return len(car_bad)


def dump_model(lev, m):
    print("== model %d %r" % (m.index, m.name))
    print("   usage=%d model_ref=%d flags=%d r=%.3f/%.3f" %
          (m.usage, m.model_ref, m.modelflags, m.radius1, m.radius2))
    print("   verts=%d faces=%d normals=%d textures=%d" %
          (m.num_verts, m.num_faces, m.num_normals, m.num_textures))
    print("   offsets=%s" % m.offsets)
    print("   texindex=%s" % list(m.texindex))
    kinds = {}
    tex = {}
    for f in m.faces:
        kinds[f.kind] = kinds.get(f.kind, 0) + 1
        tex[f.texture] = tex.get(f.texture, 0) + 1
    print("   face kinds=%s" % dict(sorted(kinds.items())))
    print("   face texture bytes=%s" % dict(sorted(tex.items())))
    if m.model_ref != -1 and m.model_ref != 0 and 0 <= m.model_ref < len(lev.models):
        parent = lev.models[m.model_ref]
        print("   instance -> model %d %r (verts=%d)" %
              (parent.index, parent.name, parent.num_verts))
    if m.errors:
        print("   ERRORS=%s" % m.errors)


def show_lumps(lev):
    print("%s: %d lumps, %d bytes" % (lev.path, len(lev.lumps), len(lev.blob)))
    for i, (t, s, off) in enumerate(lev.lumps):
        label = {LUMP_TEXTURES: "textures", LUMP_MODELS: "models",
                 LUMP_ROADBOUNDS: "roadbounds", LUMP_TEXTURENAMES: "texnames",
                 LUMP_MODELNAMES: "modelnames",
                 LUMP_EVENT_MODELS: "eventmodels"}.get(t, "")
        print("  lump #%-2d type %-2d size %-9d%s" % (i, t, s,
                                                      "  (%s)" % label if label else ""))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("level", help="a Driver 1 PC .lev file")
    ap.add_argument("--lumps", action="store_true", help="print the lump table")
    ap.add_argument("--names", action="store_true", help="print the named models")
    ap.add_argument("--models", help="dump the model(s) whose name matches (substring)")
    ap.add_argument("--verify", action="store_true", help="walk every car model's faces")
    ap.add_argument("--obj", help="write one model (exact name) as OBJ")
    ap.add_argument("-o", "--out", help="OBJ output path (with --obj)")
    ap.add_argument("--scale", type=float, default=1.0, help="vertex multiplier for --obj")
    ap.add_argument("--set-map", help="page=set[,page=set] renumbering for --obj")
    args = ap.parse_args(argv)

    lev = Level(args.level)
    if args.lumps:
        show_lumps(lev)
    if args.names:
        for i, m in enumerate(lev.models):
            if m.name:
                print("%d %s" % (i, m.name))
    if args.verify:
        return 1 if verify(lev) else 0
    if args.models:
        for m in lev.models:
            if args.models.lower() in m.name.lower():
                dump_model(lev, m)
    if args.obj:
        m = None
        for mm in lev.models:
            if mm.name == args.obj:
                m = mm
                break
        if m is None:
            ap.error("model %r not found" % args.obj)
        verts, norms, faces, _tex = lev.effective(m)
        smap = None
        if args.set_map:
            smap = {}
            for pair in args.set_map.split(","):
                p, s = pair.split("=")
                smap[int(p)] = int(s)
        out = args.out or (os.path.basename(args.level) + "_" + m.name + ".obj")
        write_obj(out, verts, norms, faces, name=m.name, scale=args.scale,
                  setmap=smap)
        print("wrote %s (%d verts, %d faces, scale %.5f)"
              % (out, len(verts), len(faces), args.scale))
    return 0


if __name__ == "__main__":
    sys.exit(main())
