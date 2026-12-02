"""pc_colour.group_rects: row budget and the protected rects."""

import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pc_colour  # noqa: E402


def _page(n, seed=1):
    """n 16x16 rects side by side, each a noisy patch of its own hue."""
    rng = np.random.RandomState(seed)
    a = np.zeros((16, 16 * n, 3), np.uint8)
    for i in range(n):
        base = rng.randint(40, 220, 3)
        spread = 4 + 6 * i                      # later rects are busier
        a[:, 16 * i:16 * i + 16] = np.clip(base + rng.randint(-spread, spread + 1, (16, 16, 3)), 8, 248)
    rects = [(16 * i, 0, 16, 16) for i in range(n)]
    return Image.fromarray(a), rects


def test_fits_keeps_one_row_per_rect():
    img, rects = _page(6)
    cfg = pc_colour.Config(rows=8, iters=2, group_iters=2)
    assert pc_colour.group_rects(rects, img, cfg, protect=3) == list(range(6))


def test_protect_at_or_over_rows_still_leaves_panel_rows():
    img, rects = _page(10)
    cfg = pc_colour.Config(rows=4, iters=2, group_iters=2)
    ids = pc_colour.group_rects(rects, img, cfg, protect=9)
    assert len(set(ids)) <= 4 and len(ids) == 10


def test_protected_busiest_rect_keeps_its_own_row():
    img, rects = _page(10)
    cfg = pc_colour.Config(rows=4, iters=2, group_iters=2)
    ids = pc_colour.group_rects(rects, img, cfg, protect=1)
    busiest = 9
    assert ids.count(ids[busiest]) == 1
    assert len(set(ids)) <= 4
