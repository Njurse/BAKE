# PC civ / Newcastle colour reduction - work log

Branch `jer/pc-civ-colour`. One step per commit. Every number comes from
`tools/car/evalciv.py` run against the real PC levels (Miami `miami_01.lev`,
Newcastle `NC_01.lev`); no bake is involved.

Units are Oklab x100 (about 1 = a just-visible step):

- **px**: each texel against the original art.
- **blur**: both images blurred first, so a dither counts as the colour it averages to. Steps a-f
  used a 2x2 box decimation; from step g it is a gaussian of sigma 1 texel over every texel.
- **view**: the output against the original seen through a [1 2 1] tent, which is roughly what
  the PC game's bilinear filter showed. An exact copy of the original scores about 5.8 on the civ
  pages, so view rewards blurring the art. From step g it is reported only; px and blur gate.
- **cols<=16**: every texture-id row of paint 0 has at most 16 colours.
- **1:1 paints**: on civ pages, each paint-0 colour in a row maps to exactly one colour in every
  other paint. The bake keys CLUT entries on the paint-0 page, so a NO here means two entries
  merge and one paint's recolour is lost.

Pages: civ = the shared 8-bit traffic pages with all six `CIV_PALETTES` (Miami 64/65,
Newcastle 9/10). cop = the Miami cop pages, palette 0, via `rect_rows` + `prequantize`.
player = sample 16-bit player-car pages via `_keep_clear`.

The Newcastle pages are decoded with the 11286-byte page shift (`evalciv.NC_PAGE_SHIFT`), used
only when `pc_export_all` does not carry it yet.

Screenshots live on Babou in `C:\Users\Jaret\Documents\Projects\JERICHO\tmp\colorcomp\out\steps\`,
laid out as original | before | after.

## a. Baseline (current code, 7fb7421)

| a level | kind | page | rects/rows | px | blur | view | view p95 | view >5 | cols<=16 | 1:1 paints |
|---|---|---|---|---|---|---|---|---|---|---|
| miami | civ | 64 | 27/27 | 7.33 | 4.96 | 5.28 | 16.52 | 38.1% | yes | yes |
| miami | civ | 65 | 24/24 | 9.35 | 5.95 | 5.99 | 17.18 | 43.8% | yes | yes |
| miami | cop | 29 | 21/12 | 1.77 | 0.77 | 3.97 | 14.00 | 23.6% | yes | yes |
| miami | cop | 64 | 27/12 | 1.87 | 0.72 | 5.07 | 19.47 | 26.0% | yes | yes |
| miami | cop | 65 | 24/12 | 2.04 | 0.95 | 6.21 | 22.77 | 36.2% | yes | yes |
| miami | player | 66 | 15/12 | 4.47 | 3.20 | 5.24 | 13.69 | 38.2% | yes | yes |
| miami | player | 134 | 14/12 | 5.70 | 4.59 | 6.27 | 17.12 | 42.7% | yes | yes |
| nc | civ | 9 | 25/25 | 7.22 | 4.88 | 5.09 | 17.03 | 35.0% | yes | NO |
| nc | civ | 10 | 20/20 | 9.11 | 6.03 | 6.07 | 17.43 | 45.1% | yes | NO |
| nc | player | 8 | 15/12 | 4.14 | 2.89 | 4.75 | 13.15 | 32.7% | yes | yes |
| nc | player | 27 | 14/12 | 5.42 | 4.13 | 6.23 | 16.76 | 44.6% | yes | yes |


Findings:

- Newcastle civ pages 9 and 10 already fail **1:1 paints**. `civ_variant_images` snaps its
  centroids to existing page indices, and two of those indices can share a paint-0 colour while
  differing in the other paints. Miami happens to pass.
- `CIV_ROWS` (27) is at least the rect count on every civ page (27, 24, 25, 20). Each rect
  already gets its own row, so `CIV_PROTECT` has nothing to protect: `group_rects` returns
  before it looks at `protect`.
- `prequantize` and `rect_rows` are each defined twice in `pc_bank.py`, and the later
  definition wins (see step b).

## b. One copy each of prequantize, rect_rows, make_idfn, _opaque

`pc_bank.py` defined each of these twice. Python keeps the last definition, so the live copies
were: `rect_rows` (pc_colour grouping), the second `make_idfn` and `_opaque` (byte-identical to
the first), and the **second** `prequantize`, the old RGB k-means with a 4x4 Bayer dither. The
first `prequantize`, a wrapper round `pc_colour.quantize_page` (the one `Config` was meant to
tune), never ran.

Before deleting anything, I measured the `pc_colour` copy in place of the live one. Only the cop
pages go through `prequantize`; the sample player pages all have cut-outs and use
`pc_colour.quantize_page` directly through `_keep_clear`.

| cop page | live (old k-means + Bayer) px / blur / view / >5 | pc_colour copy px / blur / view / >5 |
|---|---|---|
| 29 | 1.77 / 0.77 / 3.97 / 23.6% | 2.08 / 0.85 / 4.34 / 26.2% |
| 64 | 1.87 / 0.72 / 5.07 / 26.0% | 2.13 / 0.77 / 5.35 / 30.0% |
| 65 | 2.04 / 0.95 / 6.21 / 36.2% | 2.27 / 0.99 / 6.42 / 39.0% |

The `pc_colour` copy is worse on every cop page and every column, so I kept the live behaviour
and deleted the dead copies: the first `rect_rows` with its `_rect_colours`/`_pal_err` helpers,
the duplicate `make_idfn` and `_opaque`, and the `pc_colour` `prequantize` wrapper. The kept
`prequantize` now says it is not tuned by `pc_colour.Config`.

evalciv after the change: every page is identical to step a (all deltas 0.00, and the output PNGs
are byte-identical), so I made no screenshot for this step.
## c. group_rects: protect honoured and capped

`protect` is a count of **rects** (the busiest panels keep a CLUT row each), not a list of colours.
On the civ pages `CIV_ROWS` = 27 is at least the rect count (27/24/25/20), so every rect already
has a row of its own and the early return at the old `pc_colour.py:200-201` gave the right
answer. `CIV_PROTECT` simply has nothing to do there. The real defect was the other path: with
`protect >= rows`, the merge loop was left with zero rows for the panels and crashed (`min()` of
an empty sequence).

Change: `protect` is capped at `rows - 1` (and at the rect count) before either path, and the
docstring says what happens when every rect fits. New test `tools/car/test_pc_colour_group.py`
(3 tests): one row per rect when everything fits; `protect` 9 with 4 rows no longer crashes; the
busiest rect keeps a solo row. The second test fails on the old code.

evalciv: identical to step a on every page (civ pages re-run, same numbers), so no screenshot.
Pinning protected **colours** (transparent key, lamps) belongs to the reduction itself (step d).
## d. Joint Oklab k-means across the paints (`CIV_JOINT`, off in this step; on from step f)

New `pc_colour.quantize_paints(images, rects, ids, cfg, key=None, target=None)`, used by
`pc_bank.civ_variant_images` when `pc_bank.CIV_JOINT` is true. The old reduction is still
there as `_civ_variant_images_indexed`.

- One index map for all six paints. Each texture-id row gets at most 16 **joint** entries: a
  k-means over every paint of a texel together in Oklab (best of 3 seeds, count-weighted over
  the unique joint colours). Centroids are free; they are not snapped to colours the page
  already has, which is what used to collapse entries (9 to 14 of 16 used) and broke Newcastle's
  1:1.
- Each paint's entry is snapped to 5-bit steps in 8..248. Nothing opaque can land on 0x0000; the
  darkest is (8,8,8) = 0x0421, the same floor fourbpp uses.
- The entries are distinct in paint 0, so the bake cannot merge two of them.
- Transparent key: the civ pages declare `"transparent": "000000"`. A texel black in **every**
  paint becomes exact (0,0,0) in every paint (CLUT 0x0000) and takes one entry of its row. Black
  in only some paints is a real dark colour and stays opaque. Measured: 0 key texels on Miami
  64/65 and NC 9/10, so this is plumbing for other pages. The PC banks' handling.json declares no
  `protect`/`paint_body`; the paints are images, and they are the joint feature. So the key is
  the only pin handling.json provides here.
- A row whose texels already fit is kept exactly.
- New test `tools/car/test_pc_colour_paints.py` (3 tests): rows fit and paints map 1:1, key to
  black and nothing else to black, a fitting row is kept exactly.
- evalciv now puts the kind in output file names. Before this, civ and cop page 64 overwrote
  each other's PNG.

Flag on, fitting the raw pages:

| d flag on level | kind | page | rects/rows | px | blur | view | view p95 | view >5 | cols<=16 | 1:1 paints |
|---|---|---|---|---|---|---|---|---|---|---|
| miami | civ | 64 | 27/27 | 3.73 | 2.56 | 6.11 | 19.82 | 40.5% | yes | yes |
| miami | civ | 65 | 24/24 | 4.43 | 2.77 | 7.38 | 22.13 | 48.9% | yes | yes |
| nc | civ | 9 | 25/25 | 3.64 | 2.49 | 6.38 | 22.43 | 39.7% | yes | yes |
| nc | civ | 10 | 20/20 | 3.85 | 2.60 | 7.39 | 22.34 | 49.4% | yes | yes |

Against step a: px and blur roughly halve on every civ page, and Newcastle 9/10 go from 1:1 NO to
yes. **view gets worse** (Miami 64: 5.28 to 6.11; NC 10: 6.07 to 7.39). The joint palette
faithfully reproduces the source's index-dither noise in glass, lamps and grilles, which the old
code partly smoothed away. That fails the gate (no regression in any column on any page), so
`CIV_JOINT` ships **off** in this commit, and default output is unchanged (evalciv identical to
step a).

For the record, the same joint k-means fitted to the old code's own lowpass (noise > 40 Lab,
two box passes) was better on blur and view everywhere but still 0.15 / 0.09 worse on px for
Miami 64 / NC 9. A tent-filtered target passed every column on every page (step f).

Screenshot (original | a baseline | d flag on, paints 0 and 2):
`tmp\colorcomp\out\steps\step_d_joint_flag_on_miami_civ_p64.png`,
`tmp\colorcomp\out\steps\step_d_joint_flag_on_nc_civ_p9.png`.
Flag on looks almost like the original, noise included. No black crush, and lamps and badges are
intact.
## e. Dead FIXED/VARIABLE split removed from the old civ reduction

`_civ_variant_images_indexed` (the default while `CIV_JOINT` is off) split each row into FIXED
indices (all paints within `T_FIXED` = 5 Lab) and VARIABLE ones. On the PC civ pages the closest
any index comes to agreeing across the six paints is 24 Lab (median 62), so `F` was always 0 and
only the variable branch ran. Removed: `T_FIXED`, the spread/`fixed_ix`/`Lm` computation, and the
F/V loop, plus the unused `MEDIAN_PASSES`, `DITHER_MAX`, `BAYER`, `NOISE_T`, `DITHER_BODY`. What
is left is the variable branch on its own.

evalciv: identical to step a, and the civ PNGs are byte-identical (checked Miami 64/65 and NC
9/10), so no screenshot. On a palette set where some index does agree across paints, that index
now joins the joint k-means instead of getting a reserved slot. That is a behaviour change, but
only for inputs this bank never sees.
## f. Soft tent denoise as the joint target; `CIV_JOINT` on

New `pc_colour.soften_paints(images, keep, t0, t1)` builds the Oklab target `quantize_paints`
fits. A texel's noise is its mean joint distance to its 8 neighbours:

- noise at or below `t0` (10): the texel is kept as drawn;
- noise at or above `t1` (40): it becomes its [1 2 1] tent;
- in between, the two blend.

Coherent detail (a lamp, a badge, a trim line) is a patch of like texels, so it scores low and
is kept. Key texels are never touched. `pc_bank.CIV_DENOISE = (10.0, 40.0)`; setting it to
`None` fits the raw page as in step d.

Candidates I measured on the four civ pages (px / blur / view, Miami 64):

| target | Miami 64 | worst page vs a |
|---|---|---|
| a baseline | 7.33 / 4.96 / 5.28 | - |
| raw (step d) | 3.73 / 2.56 / 6.11 | view worse everywhere |
| old lowpass (noise > 40 Lab, 2 box passes) | 7.48 / 4.61 / 4.17 | px worse on Miami 64, NC 9 |
| tent everywhere | 6.98 / 3.97 / 3.32 | px NC 9 7.21 vs 7.22 (no margin) |
| tent, keeping texels saturated in all paints | same as tent | the grey paint (palette 14) makes almost nothing count as saturated |
| **soft tent 10-40 (chosen)** | **6.52 / 3.83 / 3.60** | better in every column on every page |
| soft tent 20-60 | 5.66 / 3.42 / 3.99 | better everywhere, less smoothing |

Chosen run, all pages (cop and player pages do not use this path and are unchanged from step a):

| f level | kind | page | rects/rows | px | blur | view | view p95 | view >5 | cols<=16 | 1:1 paints |
|---|---|---|---|---|---|---|---|---|---|---|
| miami | civ | 64 | 27/27 | 6.52 | 3.83 | 3.60 | 9.90 | 24.1% | yes | yes |
| miami | civ | 65 | 24/24 | 8.07 | 4.27 | 3.83 | 9.93 | 27.2% | yes | yes |
| miami | cop | 29 | 21/12 | 1.77 | 0.77 | 3.97 | 14.00 | 23.6% | yes | yes |
| miami | cop | 64 | 27/12 | 1.87 | 0.72 | 5.07 | 19.47 | 26.0% | yes | yes |
| miami | cop | 65 | 24/12 | 2.04 | 0.95 | 6.21 | 22.77 | 36.2% | yes | yes |
| miami | player | 66 | 15/12 | 4.47 | 3.20 | 5.24 | 13.69 | 38.2% | yes | yes |
| miami | player | 134 | 14/12 | 5.70 | 4.59 | 6.27 | 17.12 | 42.7% | yes | yes |
| nc | civ | 9 | 25/25 | 6.61 | 3.74 | 3.52 | 10.14 | 24.4% | yes | yes |
| nc | civ | 10 | 20/20 | 7.61 | 4.18 | 3.81 | 9.86 | 26.8% | yes | yes |
| nc | player | 8 | 15/12 | 4.14 | 2.89 | 4.75 | 13.15 | 32.7% | yes | yes |
| nc | player | 27 | 14/12 | 5.42 | 4.13 | 6.23 | 16.76 | 44.6% | yes | yes |

Gate: every civ page improves in every column against step a. Miami 64 px 7.33 to 6.52, blur
4.96 to 3.83, view 5.28 to 3.60, texels over 5 38% to 24%. NC 10 view 6.07 to 3.81. Newcastle
1:1 goes from NO to yes, and no cop or player page regresses. So `CIV_JOINT` is now **on** by
default.

New test in `test_pc_colour_paints.py`: a lamp patch and the key are left alone, and the noise
around them is smoothed.

Screenshots (original | a baseline | f):

- `tmp\colorcomp\out\steps\step_f_joint_softtent_default_on_miami_civ_p64.png`
- `tmp\colorcomp\out\steps\step_f_joint_softtent_default_on_nc_civ_p9.png`
- `tmp\colorcomp\out\steps\step_f_lamp_strip_orig_a_tent_soft.png`: the Miami 64 lamp strip,
  original | a | tent | soft tent. The baseline turns two of the red lamps dark; tent and soft
  tent keep all of them, and soft tent is the crisper of the two.
- `tmp\colorcomp\out\steps\step_f_nc_p9_lamp_crops_orig_a_f.png`

No black crush and no garbage. Known limit: on Newcastle 9, yellow and red detail that exists only
as scattered dither speckles (not a solid patch) averages to tan, as it did in the baseline.

Speed: a civ page now takes 7-9 s in evalciv (decode, reduction and scoring), against about 3 s for the old path.
## Real bake check (Miami PC TRAFFIC)

This used the normal converter path, writing into the worktree only (nothing installed):

    python tools/car/pc_bank.py --assets bakeout/pccars --out bakeout/banks \
        --d2 <JERICHO>/src_rebuild/bin/Release_dev/DRIVER2/LEVELS --groups "PC TRAFFIC" --bake

Result: `bank ok: PC TRAFFIC.LEV (860160 bytes, 10 cars, 6 sets)`, and the report's `checks` say
`ok: true, problems: []`. The `warnings` list is identical to the installed tree's PC TRAFFIC
report (47: D2 donor slots, sound levelling). Against that report, the bake warnings differ only
by 2 more informational "new leftover island" texture moves (1730 to 1732), and there are 177
palette records against 167 (the civ rows no longer collapse entries). The bank was not installed
or launched.

## g. Gate on px; denoise off; mean-distance fit; salience

Bake Lenny's review: the civ source rects have about 96 colours each (median) against 16 in the
format, and on Miami 64 a 5-bit snap alone costs px 0.8, 16 colours per paint with no 1:1
constraint 2.4, and shared 1:1 about 3.7. Step f was at 6.52 because it was tuned on view, and
view scores an exact copy at 5.84. Floyd-Steinberg made px worse (7.12). Four commits:

1. **evalciv gate.** blur is now a sigma-1 gaussian. `--gate BASE.json` exits 1 if px or blur is
   more than 0.02 worse than a saved `--json` run on any page, a row goes over 16 colours, or 1:1
   paints break. view is printed and never gates.
2. **`CIV_DENOISE = None`.** No soft-tent ramp lowers px on any civ page. On the plain joint fit,
   Miami 64 / 65 / NC 9 / 10 px is 3.73 / 4.43 / 3.64 / 3.85 with denoise off, 4.68 / 5.83 /
   5.03 / 5.24 at 40-80, 4.17 / 5.03 / 4.37 / 4.50 at 60-90, and 6.52 / 8.07 / 6.61 / 7.61 at
   10-40 (f). Off also has the lowest blur. `soften_paints` stays in the code.
3. **Mean-distance fit.** k-means minimises squared error, but px is a mean distance.
   `quantize_paints` now takes 10 Weiszfeld steps after k-means (`_refine_paints`: each entry moves,
   paint by paint, towards the weighted geometric median of what it serves). Texels then go to the
   entry nearest by summed per-paint distance (`_paint_dist`).
4. **Salience.** `pc_colour.salience` weights each joint colour by 1 + 4 * ramp(chroma 10..30) + 2 *
   ramp(lightness 70..90), using the most of any paint (`pc_bank.CIV_SALIENCE`). This is per texel:
   nothing in tools/car labels rects as lamp, glass or sign. The LEV's texture names do on Miami
   (TAXION, FWINDOW, BACK), but Newcastle's are numbered (0CAR3, 1BOX5), so the names are not used.
   A 2/1 weighting was too weak to bring back the orange lamp-box trim in the green paint. 8/2 cost
   more px for no visible gain.

Civ pages, px / blur (sigma 1) / view:

| page | 92afd47 (f) | 1+2 denoise off | 3 mean-distance | 4 salience (HEAD) |
|---|---|---|---|---|
| Miami 64 | 6.52 / 2.47 / 3.60 | 3.73 / 1.90 / 6.11 | 3.48 / 1.88 / 6.21 | **3.61 / 1.94 / 6.34** |
| Miami 65 | 8.07 / 2.56 / 3.83 | 4.43 / 1.93 / 7.38 | 4.04 / 1.90 / 7.57 | **4.18 / 2.02 / 7.74** |
| NC 9 | 6.61 / 2.36 / 3.52 | 3.64 / 1.86 / 6.38 | 3.37 / 1.87 / 6.46 | **3.66 / 2.06 / 6.70** |
| NC 10 | 7.61 / 2.51 / 3.81 | 3.85 / 1.90 / 7.39 | 3.52 / 1.89 / 7.48 | **3.79 / 2.01 / 7.58** |

Every page keeps rows <= 16 and 1:1 paints, and `evalciv --gate` against 92afd47 passes. view gets
worse, as expected: the output now keeps the source's dither instead of smoothing it. Cop pages
29/64/65 and player pages 66/134/8/27 are byte-identical to 92afd47 (evalciv PNGs hashed).

The target was px <= ~3.8. Miami 64, NC 9 and NC 10 make it. Miami 65 does not (4.18; 4.04
without salience). Each of its 24 rects already has a row of its own, and the best variant tried
(Weiszfeld plus a 5-bit neighbour search after snapping) only reached 4.01. Getting
under 3.8 there needs more than 16 entries for the busiest rects, and a face takes one CLUT row,
so that is not a palette change.

Screenshots (paints 0 and 2):

- `tmp\colorcomp\out\steps\step_g_miami_civ_p64_orig_head_new.png`: original | 92afd47 | g.
- `tmp\colorcomp\out\steps\step_g_nc_civ_p9_orig_head_new.png`: the same for Newcastle 9.
- `tmp\colorcomp\out\steps\step_g_miami_p64_lamp_strip.png`: the Miami 64 tail-lamp strip,
  original | 92afd47 | mean-distance only | g. In 92afd47 the lamps are brown and smeared. Steps
  3 and 4 both give red lamps with their black centres. Salience also brings back the orange
  trim round the lamp boxes in the green paint.

The pages are crisp again, and the TAXI sign, plates and glass match the original. There is no
black crush.

Real bake (Miami PC TRAFFIC, into `bakeout/px/banks`, nothing installed): `bank ok: PC
TRAFFIC.LEV (860160 bytes, 10 cars, 6 sets)`, `checks` ok with no problems. The `warnings` list
(47) is identical to step f's bake and to the installed report. There are 177 palette records,
the same as f (the installed bank has 167). Of the 1732 bake warnings, 3 differ from f, all
informational "new leftover island" texture moves with different rect extents. The cop pages
(sets 3-6) and the `cop_page*.png` textures are byte-identical to f's bake. Only the civ sets 1/2
change. The Newcastle bake was not run; it needs the page shift in `pc_export_all`.
