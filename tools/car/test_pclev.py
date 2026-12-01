#!/usr/bin/env python3
"""Unit tests for pclev.py (no game data - synthetic model bytes)."""
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pclev


def build_model(nv=4, ftype=23):
    """A one-face model record; nv verts/normals, face stream starts at faces_ofs."""
    header = struct.pack("<iii ff HHHH", 0, -1, 0, 0.0, 0.0, nv, 1, nv, 1)
    verts_ofs = 56
    norms_ofs = verts_ofs + nv * 12
    texindex_ofs = norms_ofs + nv * 12
    faces_ofs = (texindex_ofs + 1 + 3) & ~3
    header += struct.pack("<5i ii", texindex_ofs, verts_ofs, 0, norms_ofs,
                          faces_ofs, 0, 0)
    assert len(header) == 56
    body = b"".join(struct.pack("<3f", i, 0, 0) for i in range(nv))
    body += b"".join(struct.pack("<3f", 0, 0, 1) for _ in range(nv))
    body += b"\x7b" + b"\0\0\0"                       # texindex byte 123
    if ftype == 23:                                    # textured quad
        face = (bytes([23, 123]) + struct.pack("<4H", 0, 1, 2, 3)
                + struct.pack("<H", 0) + struct.pack("<4H", 0, 1, 2, 3)
                + bytes([10, 11, 12, 13, 14, 15, 16, 17])
                + bytes([255, 255, 255, 0]))
        assert len(face) == 32
    elif ftype == 22:                                  # textured tri
        face = (bytes([22, 123]) + struct.pack("<3H", 0, 1, 2)
                + struct.pack("<3H", 0, 1, 2)
                + bytes([10, 11, 12, 13, 14, 15])
                + bytes([255, 255, 255, 0]))
        assert len(face) == 24
    elif ftype == 20:                                  # flat-textured tri
        face = (bytes([20, 123]) + struct.pack("<3H", 0, 1, 2)
                + struct.pack("<H", 0)
                + bytes([10, 11, 12, 13, 14, 15])
                + bytes([255, 255, 255, 0]))
        assert len(face) == 20
    else:
        raise ValueError(ftype)
    body += face
    blob = header + body
    assert len(blob) == faces_ofs + len(face)
    return blob


class TestPclev(unittest.TestCase):
    def test_face_sizes(self):
        self.assertEqual(pclev.FACE_SIZES[16], 16)
        self.assertEqual(pclev.FACE_SIZES[18], 20)
        self.assertEqual(pclev.FACE_SIZES[19], 22)
        self.assertEqual(pclev.FACE_SIZES[20], 20)
        self.assertEqual(pclev.FACE_SIZES[21], 24)
        self.assertEqual(pclev.FACE_SIZES[22], 24)
        self.assertEqual(pclev.FACE_SIZES[23], 32)

    def test_read_lumps(self):
        blob = (struct.pack("<i", 2) + struct.pack("<ii", 1, 4) + b"aaaa"
                + struct.pack("<ii", 12, 3) + b"b\0c")
        lumps = pclev.read_lumps(blob)
        self.assertEqual(lumps, [(1, 4, 12), (12, 3, 24)])

    def test_model_names(self):
        blob = b"CAR1\0\0CAR2\0"
        self.assertEqual(pclev.model_names(blob, 0, len(blob), 3),
                         ["CAR1", "", "CAR2"])

    def test_texture_names(self):
        rec = b"NAME\0\0\0\0" + bytes([134, 10, 20, 31, 31]) + b"\0\0\0"
        self.assertEqual(len(rec), 16)
        blob = struct.pack("<i", 1) + rec          # int count + 1 record
        self.assertEqual(pclev.texture_names(blob, 0, len(blob)),
                         [("NAME", 134, 10, 20, 31, 31)])

    def test_decode_textured_quad(self):
        m = pclev.decode_model(build_model(4, 23), 0, len(build_model(4, 23)))
        self.assertEqual((m.num_verts, m.num_faces, m.num_normals), (4, 1, 4))
        self.assertEqual(m.texindex, b"\x7b")
        f = m.faces[0]
        self.assertEqual(f.kind, "GT4")
        self.assertEqual(f.v, [0, 1, 2, 3])
        self.assertEqual(f.n, [0, 1, 2, 3])
        self.assertEqual(f.uv, [(10, 11), (12, 13), (14, 15), (16, 17)])
        self.assertEqual(f.color, (255, 255, 255))

    def test_decode_textured_tri(self):
        m = pclev.decode_model(build_model(3, 22), 0, len(build_model(3, 22)))
        f = m.faces[0]
        self.assertEqual(f.kind, "GT3")
        self.assertEqual(f.uv, [(10, 11), (12, 13), (14, 15)])

    def test_decode_flat_textured_tri(self):
        m = pclev.decode_model(build_model(3, 20), 0, len(build_model(3, 20)))
        f = m.faces[0]
        self.assertEqual(f.kind, "FT3")
        self.assertEqual(f.uv, [(10, 11), (12, 13), (14, 15)])

    def test_write_obj(self):
        verts = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
        norms = [(0, 0, 1)] * 3
        faces = [pclev.Face(22, "GT3", 134, [0, 1, 2], [0, 1, 2],
                            [(0, 0), (128, 128), (255, 255)], None, 24)]
        p = os.path.join(tempfile.mkdtemp(), "t.obj")
        pclev.write_obj(p, verts, norms, faces, name="t")
        with open(p) as f:
            txt = f.read()
        self.assertIn("usemtl set1_id0", txt)       # page 134 -> set 1
        self.assertIn("vt 0.000000 1.000000", txt)  # (0,0) -> (0, 1-v/255)


if __name__ == "__main__":
    unittest.main()
