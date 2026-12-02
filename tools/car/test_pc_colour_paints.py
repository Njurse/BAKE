"""pc_colour.quantize_paints: one index map shared by every paint of a page."""

import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pc_colour  # noqa: E402


def _paints(seed=2, n=3):
    """A 32x32 page, two rects; paint k is a hue-shifted copy (body) with a
    shared grey trim, plus some noise so a row needs reducing."""
    rng = np.random.RandomState(seed)
    base = rng.randint(30, 230, (32, 32, 3))
    out = []
    for k in range(n):
        a = np.roll(base, k, axis=-1).copy()
        a[:, 28:] = 128                       # trim, the same in every paint
        out.append(Image.fromarray(np.clip(a, 4, 255).astype(np.uint8)))
    return out, [(0, 0, 16, 32), (16, 0, 16, 32)], [0, 1]


def _rows(imgs, rects, ids):
    arr = [np.array(i).astype(int) for i in imgs]
    for gid in sorted(set(ids)):
        sel = [r for r, g in zip(rects, ids) if g == gid]
        keys = [np.concatenate([(a[y:y + h, x:x + w] * [65536, 256, 1]).sum(-1).ravel()
                                for x, y, w, h in sel]) for a in arr]
        yield keys


def test_rows_fit_and_paints_map_one_to_one():
    imgs, rects, ids = _paints()
    out = pc_colour.quantize_paints(imgs, rects, ids)
    for keys in _rows(out, rects, ids):
        u, inv = np.unique(keys[0], return_inverse=True)
        assert len(u) <= 16
        for k in keys[1:]:
            assert len(np.unique(inv * (1 << 24) + k)) == len(u)


def test_key_texels_go_to_black_and_nothing_else_does():
    imgs, rects, ids = _paints()
    key = np.zeros((32, 32), bool)
    key[3:6, 3:6] = True
    out = pc_colour.quantize_paints(imgs, rects, ids, key=key)
    for o in out:
        a = np.array(o)
        black = (a == 0).all(-1)
        assert black[key].all()
        assert not black[~key].any()
        assert (a[~key] >= 8).all()             # 5-bit steps, off 0x0000
    for keys in _rows(out, rects, ids):
        assert len(np.unique(keys[0])) <= 16    # the key took one of the 16


def test_row_that_already_fits_is_kept_exactly():
    a = np.full((8, 8, 3), 40, np.uint8)
    a[:, 4:] = (200, 100, 50)
    imgs = [Image.fromarray(a), Image.fromarray(a[..., ::-1].copy())]
    out = pc_colour.quantize_paints(imgs, [(0, 0, 8, 8)], [0])
    assert all((np.array(o) == np.array(i)).all() for o, i in zip(out, imgs))


def test_soften_keeps_coherent_patches_and_key():
    rng = np.random.RandomState(4)
    a = rng.randint(20, 235, (24, 24, 3)).astype(np.uint8)     # dither noise
    a[8:14, 8:14] = (200, 30, 30)                              # a lamp
    imgs = [Image.fromarray(a), Image.fromarray(a[..., ::-1].copy())]
    key = np.zeros((24, 24), bool)
    key[0, 0] = True
    raw = pc_colour.oklab(np.stack([np.array(i) for i in imgs])).transpose(1, 2, 0, 3).reshape(24, 24, -1)
    t = pc_colour.soften_paints(imgs, keep=key)
    d = np.sqrt(((t - raw) ** 2).sum(-1))
    assert d[10:12, 10:12].max() < 1e-6                        # lamp centre untouched
    assert d[0, 0] == 0                                        # key untouched
    assert np.median(d[16:, 16:]) > 5                          # noise smoothed


def test_refine_lowers_mean_paint_distance():
    rng = np.random.RandomState(6)
    X = np.concatenate([rng.normal(0, 2, (200, 6)), rng.normal(40, 2, (6, 6))])  # bulk + far lamp
    w = np.ones(len(X))
    cent = np.array([X.mean(0), X[:200].mean(0) + 15])
    before = pc_colour._paint_dist(X, cent, 2).min(1).mean()
    after = pc_colour._paint_dist(X, pc_colour._refine_paints(X, w, cent, 2, 10), 2).min(1).mean()
    assert after < before


def test_salience_weights_lamps_and_highlights_only():
    rgb = np.array([[[90, 90, 90]] * 2, [[200, 30, 30]] * 2, [[250, 250, 250]] * 2, [[90, 90, 90], [200, 30, 30]]])
    X = pc_colour.oklab(rgb).reshape(4, 6)
    s = pc_colour.salience(X, 2, (2.0, 10.0, 20.0, 1.0, 70.0, 20.0))
    assert s[0] == 1                         # dull grey: count alone
    assert s[1] > 1.9 and s[2] > 1.9         # red lamp, white highlight
    assert s[3] == s[1]                      # red in any paint counts
