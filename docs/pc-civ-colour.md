# PC civ / Newcastle colour reduction - work log

Branch `jer/pc-civ-colour`. One step per commit. Every number comes from
`tools/car/evalciv.py` run against the real PC levels (Miami `miami_01.lev`,
Newcastle `NC_01.lev`); no bake is involved.

Units are Oklab x100 (about 1 = a just-visible step):

- **px**: each texel against the original art.
- **blur**: both images 2x2 box-blurred first, so a dither counts as the colour it averages to.
- **view**: the output against the original seen through a [1 2 1] tent, which is roughly what
  the PC game's bilinear filter showed. This is the "is it watchable" number. It favours a smooth
  output by construction, so read it next to px and blur.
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
