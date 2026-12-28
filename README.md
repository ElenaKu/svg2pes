# Embry Stitch: SVG to PES embroidery converter (online)

Turn pictures into embroidery. (`svg2pes` is the name of the repository and of the command-line tool.)

Convert SVG line art into a PES embroidery file for Brother and Baby Lock machines: running-stitch outlines with no jumps, plus line styles, fills, hand-style colour fill, machine cross-stitch, crewel, à la Jacobean (every part of the drawing in its own filling stitch) and lace with pearl borders. Hand cross-stitch charts from Pattern Maker (`.xsd`) are turned into machine cross-stitch too, or into satin and tatami, or stem stitch with a light fill. The website also opens ready PES files to look at them: embroidery and route preview, size, stitches, threads with their names, colour changes, trims and jumps. After a conversion (or on an opened PES) tap a thread colour above the result to pick another one: the preview and the file to download change at once, with no new conversion; with a thread brand the nearest thread of that brand is used. The choices are kept when the same drawing is converted again with other settings.

**Use it online, no install:** https://elenaku.github.io/svg2pes/ (runs entirely in your browser, works on a phone too; your files are never uploaded).

**Stitch legend:** https://elenaku.github.io/svg2pes/legend.html shows every stitch the converter can sew (line styles, fills, hand-stitch looks, Jacobean fillings, lace, cross stitch), each on a small sample sewn by the converter. `python legend.py out_folder` makes the same page locally; the site build makes it at every deploy.

## Ready-made styles (`--style`)

The easiest way: pick a style, a tested set of options that work well together. On the website these are the picture buttons under "2. Style" (each shows the style on a test flower, made at every build), and "Try every style on my drawing" converts the loaded SVG in all of them and shows the results side by side; in à la Jacobean, "More variants" (in the result toolbar) converts again with another choice of fillings for the colours (the same as `--seed`) and keeps every variant to pick from; everything else is under "Fine-tune the style (advanced)". On the command line:

```
py svg2pes.py flower.svg --style fluffy                  # fluffy fill with chain outline
py svg2pes.py flower.svg --style fluffy --colors 6       # options given by hand win over the style
py presets.py                                            # list the styles and their options
```

| Style | What it looks like |
|---|---|
| `lines` | Line drawing: Running stitch along the black lines, no jumps. Light and quick, like a pen drawing. |
| `bold-lines` | Bold lines (redwork): Every line sewn exactly twice in the same holes, so all lines are equally bold. |
| `lines-filled` | Lines and solid black: Running-stitch lines; wide black areas filled with satin or tatami. |
| `filigree` | Filigree: Airy open satin along the lines, small dots as star pearls. For scrolls and thin line art. |
| `painted` | Painted, with outline: Soft long-and-short colour over a light base, then the black lines in running stitch. |
| `fluffy` | Fluffy fill, chain outline: Dense fluffy satin colour with ragged fur-like edges, outlined in chain stitch; black areas in fluffy black satin. |
| `colour-only` | Colour only, no outline: Soft long-and-short colour over a light base; the black lines and spots are covered by the colour around them. |
| `crewel` | Crewel: Long-and-short stitches following the shapes, French knots in round centres, stem-stitch outlines. Takes a minute or two. |
| `textured` | Textured fill, darker ribs: Tatami and fishbone, like shop-bought autumn pumpkin designs: every part between the lines (each lobe of a pumpkin) in machine tatami, straight rows across it, 3 mm stitches whose ends make an even brick texture, clean edges; leaves with a vein down the middle in fishbone, the stitches slanting from both edges to the vein, towards the tip; the lines inside as a fine running stitch in a darker shade of the colour they lie on (bold strokes as one centre line); no line round the outside. |
| `jacobean-shaded` | Jacobean, shaded: Like machine Jacobean crewel work: every part in dense long-and-short of two or three tones of its colour blended into each other (a deep, ragged edge on a petal, the main tone, a light heart), leaves deeper on one side of the vein, the stitches slanting to the vein; the lines inside as stem stitch in a darker shade of their colour, no black outline round the outside. Takes a minute or two. |
| `jacobean` | Decorative fillings (à la Jacobean): Every thread colour in its own filling (trellis, seeding, brick, waves, knots...): all areas of one colour look the same, the colours differ. Satin outlines. |
| `cross` | Cross-stitch: The colours as a grid of bold machine crosses, 2 mm each. |
| `cross-big` | Big crosses: Machine cross-stitch with 3 mm crosses: bold and simple, quick to sew. |
| `cross-small` | Small crosses: Machine cross-stitch with 1.5 mm crosses: more detail, lighter crosses. |
| `cross-outline` | Cross-stitch with outline: Crosses first, then the black lines in running stitch on top. |
| `cross-lines` | Lines of crosses: Only the lines of the drawing, one cross wide. |
| `lace` | Lace: See-through tied diamond net in the colour areas, cord along the lines, big and small pearls round the edge. Sew on water-soluble stabiliser. |
| `chart-cross` | Cross-stitch (.xsd charts): One bold machine cross per chart cell. |
| `chart-satin` | Satin and tatami (.xsd charts): Cells of one colour merged into smooth areas, sewn as a dense machine fill. |
| `chart-stem` | Stem stitch, hand look (.xsd charts): Stem-stitch lines and a light sparse fill, like hand embroidery. |

## Quality criteria built into the program

| Parameter | Industry norm | What the program does |
|---|---|---|
| 4×4" hoop field | Brother: 100×100 mm | The design is scaled to 95 mm on its long side, with a margin |
| Running stitch length | 2–3 mm on straights, 1–1.5 mm on small details and curves | Up to 3 mm. The length is chosen per stitch: long on smooth runs, shorter only on sharp bends, so the thread never strays more than 0.15 mm from the line |
| Minimum stitch length | Under about 1 mm: risk of thread breaks and knots; under 0.3–0.5 mm: a defect | Short stitches are merged when this does not spoil the shape; no stitch is shorter than 0.2 mm. 0.6–1 mm remain only on very tight bends of small blobs |
| Corners | The needle must pierce exactly at the corner, otherwise the corner gets "cut" | Corners are detected automatically and each gets a needle point |
| Jumps and trims | The fewer the better: every trim adds time, tails and tie-offs | The route is an Euler path over the line graph, re-running lines that are already stitched. Separate pieces are joined by the shortest bridges. Result: 0 jumps |
| Double run | Must go through the same holes so the line looks neat | The second pass hits exactly the same holes |
| Tie-in / tie-off | At the start and end of every continuous run | 2 tiny back-and-forth stitches (0.7 mm) at the start and the end |
| Order | Start near the centre so the fabric shifts less | Starts at the node closest to the centre |
| Density | Lines that are too close pull the fabric | Specks under 0.35 mm and skeleton spurs under 1 mm are dropped |
| Filled areas | A running stitch cannot cover an area | Black blobs wider than 0.9 mm are stitched around their outline, 0.2 mm inside the edge (half the thread width) |
| Pull compensation | Needed for satin and fills | Not needed for running stitch |
| Stitch count | Usually up to 10–20k for 4×4 | About 2–2.5k; sewing takes about 4–6 minutes |
| Format | PES (Brother) | PES version 6 (opens in PE-Design, Embrilliance, Ink/Stitch). The file is read back to verify it. DST, JEF, EXP, VP3, XXX and PEC on request (`--format`) |

## Results on two test drawings

| File | Stitches | Jumps/trims | Size, mm |
|---|---|---|---|
| flower1_no_jumps.pes | 2417 | 0 | 80.6 × 94.7 |
| flower2_no_jumps.pes | 2006 | 0 | 69.7 × 94.3 |
| flower1_bridges1.5mm.pes | 2464 | 12 | 80.6 × 94.7 |
| flower2_bridges1.5mm.pes | 1930 | 13 | 69.7 × 94.3 |
| flower1 with `--fill auto` | 4732 | 0 | 80.6 × 94.7 |
| flower2 with `--fill auto` | 3101 | 0 | 69.7 × 94.3 |

The `_no_jumps` variants have no jumps at all: every piece is connected by stitches. The price is that a few bridges longer than 1.5 mm show as short extra dashes between blobs.
The `_bridges1.5mm` variants only bridge gaps up to 1.5 mm, which the eye does not see. Everything else is a jump with a trim.

In the preview: on the left, the embroidery drawn with a 0.4 mm thread; on the right, the route. Colour shows the sewing order, pink is a double pass, green is a bridge, red is a jump.

## Colour hand-style fill from the fills layer (`--mode handfill`)

A separate mode: only the coloured areas of the `fills` layer are embroidered, without outlines. Instead of a dense machine fill, the areas are covered with sparse slanted straight stitches that look like hand embroidery.

```
py svg2pes.py flower.svg --mode handfill                 # -> flower_hand.pes and flower_hand_preview.png
py svg2pes.py flower.svg --mode handfill --hand-style hatch --angle 60 --colors 4
py handfill.py flower.svg                                # the same, directly
```

| Option | Default | What it does |
|---|---|---|
| `--colors` | 4 | Number of thread colours. Similar shades of the fills layer are merged (area-weighted k-means in CIELAB) |
| `--pick-colors` | (empty) | Your own thread colours instead of the automatic choice, e.g. `"#f4a03c,#6a4c9c,#1f1d3a"`: every colour area takes the nearest of them (CIELAB). Works in every colour mode (hand fill, cross, crewel, à la Jacobean, lace, sketch styles); `--colors` is then not used and cross stitch makes no blends. On the site: **💧 Pick thread colours** under the picture (eyedropper) |
| `--hand-style` | `longshort` | `longshort`: long-and-short, 0.6 mm rows, stitch about 4.5 mm with uneven ends. `hatch`: hatching, 1 mm rows, 3 mm stitch, the lightest. `satin`: hand satin, 0.45 mm rows, stitch up to 6 mm |
| `--angle` | 60 | Stitch angle from horizontal. Plus: right to left, the top end of the stitch on the left (like `\`). Minus: the other way (`/`) |
| `--spacing`, `--hand-stitch`, `--jitter` | by style | Row spacing, stitch length, random length irregularity (0–0.6) |
| `--min-area` | 3 mm² | Colour specks smaller than this merge into the neighbouring colour; holes that small inside a colour are closed |
| `--fit-jobs` | cores − 1, up to 4 | When a design is over `--max-trims`, it is built again with small pieces merged. The command line starts those tries at the same time on other processor cores and keeps the same one as before, so the result does not change, only the wait. `1` = one try after another (the folder batch uses 1) |
| `--grow` | 0.3 mm | Narrow gaps between colours (where the outlines were) are closed |
| `--max-connect` | 2 mm | Separate pieces closer than this are joined by a stitch; further apart: a jump with a trim |
| `--seed` | 1 | A different number gives a different pattern of irregularities |
| `--base` | `none` | Base layer sewn first under the hand stitches of each colour, so the fabric does not show between them (painterly look: smooth base, textured stitches on top). `light`: rows 0.55 mm, `dense`: rows 0.35 mm, like tatami. Rows follow the stitch angle, stitch 3 mm with a random stagger |
| `--base-tone` | `same` | `same`: the base is sewn in the same thread right before the hand stitches, joined by hidden travel (no extra thread change, no extra trim). `lighter` / `darker`: the base gets its own shade, one more thread change per colour |
| `--base-angle`, `--base-spacing`, `--base-inset` | angle, by base, 0.3 mm | Direction and row spacing of the base; the base stays this far inside each colour so the hand stitches cover its edge. Pieces under 4 mm² get no base |
| `--white-inside` | `empty` | colour modes (handfill, both, cross, cross-outline, lace): white paper showing inside the design (between painterly strokes, a white petal) is left as bare fabric. `sew`: it is sewn in white thread, so the stitching is even instead of scattered specks. White open to the outside is never sewn. The painted, fluffy, colour-only, cross and lace styles turn it on |
| `--under-lines` | `empty` | `--mode handfill` only: the black lines and spots of the outlines layer (`--layer`) are not sewn and leave bare fabric. `fill`: the colours around them grow in (up to 1.5 mm, and every enclosed spot fully), so the whole shape is stitched; the design keeps the size of the full drawing |

### Decorative fillings, à la Jacobean (`--mode jacobean`)

Like Jacobean crewel work, every thread colour is sewn in its own filling: all areas of one colour get the same filling, different colours get different ones (colours that touch always do; when there are more colours than fillings that suit them, a far-away colour may repeat one). A colour gets the filling that fits most of its area, open decorative ones (trellis, brick, waves...) where there is room, covering ones (satin, long-and-short, stem-rows) for thin streaks and leaves. With `--jacobean-by part` every part of the drawing gets its own filling instead, and parts that touch (also across an outline) never get the same one. The parts are the areas the outlines enclose (outline lines that stop short are drawn on until they meet another line; big areas are also split by colour; spots inside a part do not divide it). Painterly drawings without an outlines layer (the outlines are then made from their dark colours) are handled differently: the parts are the petals and leaves, wide dark areas are parts with fillings of their own, each part is sewn in one thread (its main colour) and gets an outline along its border, so every part is clearly a shape of its own. Each part gets a filling that suits its size and shape, the one used least so far, so the whole catalogue shows up: long-and-short, satin, stem-rows, knots, dots, seeding, brick, trellis, lattice, triangles, laid (laid and couched), fishbone, chevron, waves, contour. Colours are sewn light to dark, the outlines on top; travel hides under the outlines and under parts covered later.

| Option | Default | Meaning |
|---|---|---|
| `--jacobean-colors` | 6 | Fill thread colours (similar shades merged) |
| `--jacobean-by` | `colour` | `colour`: one filling per thread colour; `part`: one filling per part, neighbouring parts different |
| `--jacobean-stitches` | `all` | Fillings to use, comma separated, e.g. `satin,knots,trellis,brick,fishbone` |
| `--jacobean-outline` | `satin` | Outlines layer on top: `satin` (bold lines filled with satin), `stem`, `none` |
| `--seed` | 1 | Another number gives another choice of fillings |

The command line also writes `<out>_stitches.png`, a map of which filling went where. One hooping only.

```
py svg2pes.py flower.svg --mode jacobean
py svg2pes.py flower.svg --mode jacobean --seed 4 --jacobean-outline stem
py svg2pes.py flower.svg --mode jacobean --jacobean-by part
```

`--mode crewel` also takes `--crewel-flow lines` (the stitches follow the lines of the drawing too, and turn to the long axis of every part between the lines: along the ribs of a pumpkin) or `--crewel-flow across` (every part between the lines filled across its length in gentle arcs, like the lobes of a machine-embroidered pumpkin), `--crewel-stitch` (longest stitch; another value than 5.5 gives even stitches of that length to 1 mm shorter), `--crewel-tatami` (machine tatami: straight rows, one direction per part between the lines, stitches of one length, needle points of neighbouring rows a third of a stitch apart, clean edges; a line never jumps across bare fabric, a trim there), `--crewel-leaves fishbone` (leaves, shapes with a drawn vein down the middle, in fishbone), `--no-crewel-knots`, `--crewel-rows` (mm between rows, default 0.42), `--crewel-fuzz` (rows may end up to this many mm outside the design: a feathered edge), `--outline-match same|darker` (the lines in the colour of their area, or a deeper shade; the black of a traced drawing is then no colour of its own, the areas grow in under it) and `--no-crewel-outer` (with `--outline-match`: the lines round the outside are left out). `--style textured` uses them all, with `--line run` and `--blob-width 4`. `--crewel-shade 3` (or 2) shades every part in tones of its colour blended in long-and-short, as in Jacobean crewel work: a deep ragged edge, the main tone and a light heart (narrow parts 2 tones, thin ones 1); with `--crewel-leaves fishbone` a leaf is deeper on one side of its vein. Tones close to a thread already in the design reuse that thread. `--style jacobean-shaded` uses it.

The same `--base`, `--base-tone`, `--base-spacing` and `--base-inset` work in `--mode crewel`: the base rows follow the crewel direction field (no angle), even 2.5–3.5 mm stitches, no ragged overshoot; knots and open fillings get no base.

```
py svg2pes.py flower.svg --mode both --base light                    # base in the same threads
py svg2pes.py flower.svg --mode both --base dense --base-tone darker  # darker base, shading
```

How it is sewn:
- Each thread colour is a separate PES block; the machine stops for a thread change. Order: light to dark, so dark details go on top.
- Within a colour, rows are sewn back and forth with no jumps. Where a row cannot continue, the thread moves to the next row with short stitches along the edge of the area, not across the middle.
- Separate pieces of one colour are joined by travel stitches that run under areas of later colours (the embroidery covers them later) or through narrow gaps up to `--max-connect`. Travel goes over already sewn colours only when there is no other way. On the test flowers this gives 0–2 trims within colours instead of 19–35. Turn off with `--no-hidden-travel`.
- No underlay and no pull compensation: the fill is sparse, the fabric shows through and stays soft. Use `--base` when the fabric should be covered.
- Tie-in and tie-off at the start and end of each piece; needle points closer than 0.3 mm are removed.

## Filling blobs (`--fill` option)

By default (`--fill none`) everything is sewn in running stitch, and black blobs are only outlined.
With `--fill`, solid black areas are filled:

- **satin** for narrow areas, up to `--satin-max` mm (7 by default). Stitches run across the narrow side. Density 0.4 mm, pull compensation 0.2 mm on each side;
- **tatami** for wide areas: rows of 3 mm stitches offset by 1/3 in every row so the needle points do not line up.

Underlay goes below the fill: first an outline 0.3 mm inside the edge, then a sparse zigzag (under satin) or sparse cross rows (under tatami).
Each area is sewn completely and returns to the same point of the outline where it started, so there are still no jumps. Travel inside an area runs before the fill (the satin covers it) or along the edge (the outline covers it).

```
py svg2pes.py drawing.svg --fill auto            # satin where narrow, tatami where wide
py svg2pes.py drawing.svg --fill satin           # satin wherever possible
py svg2pes.py drawing.svg --fill tatami          # tatami only
```

Fill options: `--satin-max 7`, `--density 0.4`, `--tatami-stitch 3`, `--pull-comp 0.2`, `--no-underlay`.

Limitation: satin is laid at one angle for the whole area. That suits blobs. A long curved band wider than `--satin-max` in that direction gets tatami.

### Random satin

`--random-satin light|medium|strong` (website: "Random satin") makes every satin look organic, like hand embroidery, fur or feathers, in the spirit of the Ink/Stitch random satin effect:

- **ragged edges**: each stitch ends a random distance outside or inside the edge of the satin;
- **uneven spacing**: the distance between neighbouring stitches varies;
- **split stitches**: stitches longer than 4 / 3.5 / 3 mm (light / medium / strong) are split at random places, so wide satin gets a soft brushed texture instead of long loose floats. That is why, with random satin, wide areas stay satin even when `--satin-max` is smaller: up to 12 mm with light, any width with medium and strong (a wide area becomes a soft split satin, like fur, instead of tatami).

It works on every satin: satin line styles (`satin`, `satin-var`, `filigree`), satin fills, satin areas (`--area-style`, "Stitch styles" on the website), charts in `--chart-style satin`, the satin border of lace and the colour hand-style fill (`--mode handfill` / `both`: the row ends reach a random way over the borders between colours, up to 2.5 mm, and the rows are unevenly spaced; past the outer edge of the design only 0.4 mm, so it keeps its size). The fur shows where the stitches cross a border: change `--angle` if the borders run along the stitches. Underlay, the hand-fill base and the appliqué cover satin stay even (the cover must hide the raw fabric edge). The result is repeatable; `--random-satin-seed N` gives another variant of the irregularities.

```
py svg2pes.py drawing.svg --fill satin --random-satin medium
py svg2pes.py chart.xsd --chart-style satin --random-satin strong
```

## Even line thickness (`--passes` option)

By default (`--passes 1`) each line is sewn once, and a second pass appears only where the jump-free route needs it. So some lines end up one thread thick and some two, which is visible on fabric.

`--passes 2` sews every line exactly twice, there and back through the same holes, as in redwork. All lines come out equally bold, using about 15–35% more thread. The route works like hand redwork: the needle goes out along a line, finishes everything beyond it, and only then comes back along the same line. So each region is finished completely before the needle moves on to the next one. Bridges are sewn twice too.

## Pearls (`--pearl` option)

Small round dots (up to 3.5 mm in diameter by default) are sewn as a star: stitches cross through the centre, like the pearls in filigree designs. Large and irregular blobs are still outlined. `--pearl 0` turns this off. With a fill (`--fill`) the dots are filled as before.

Example: `py svg2pes.py drawing.svg --passes 2`

## Line styles (`--line` option)

| Value | Result |
|---|---|
| `run` (default) | running stitch |
| `triple` | triple (bean) stitch: each stitch forward-back-forward, a thick crisp line |
| `stem` | stem stitch: 2 steps forward, 1 back, like a twisted cord |
| `chain` | chain stitch: a row of small oval loops `--line-width` wide (1–1.2 mm looks best), each loop starting inside the one before, like hand chain stitch. A bold, textured outline that does not get lost next to a hand-style fill |
| `filigree` | filigree: sparse satin (stitches every 0.45 mm, no underlay); the width follows the line thickness, about 2.5 × `--line-width`, with tapered ends. Best with `--passes 2`: the first running-stitch pass hides under the satin |
| `satin` | narrow satin `--line-width` wide (1 mm by default), tapered ends |
| `taper` | filigree satin: dense satin about `--line-width` wide (wider where the drawn line is thicker) that swells in the middle of every line and narrows to sharp points at free ends and sharp corners, like hand-digitised filigree scrolls; thick ink spots are filled. Best with `--passes 2` (first pass = underlay, travel hidden) |
| `satin-var` | variable-width satin, like the source drawing: thick parts thicker, thin parts thinner, free ends tapered (calligraphy) |
| `zigzag` | open zigzag |
| `feather` | feather stitch: branches alternately left and right |
| `blanket` | blanket stitch: teeth on one side |
| `wave` | a wave around the line |

`--line-width` sets the width, `--deco-step` the pattern step.
Lines that the route passes twice are sewn in plain running stitch on the first pass. It acts as underlay, and the pattern goes on the last pass. That is why no jumps appear.
Outlines of black blobs stay in running (or triple) stitch; the blobs themselves are filled with `--fill`.

## Other fills (`--fill` option)

Besides `auto`, `satin` and `tatami` there are:
- `contour`: concentric lines follow the shape of the blob;
- `spiral`: one continuous spiral; where the shape splits, contour rings continue;
- `waves`, `grid`, `circles`: pattern fills with waves, a grid or circles. `--pattern-spacing` sets the step (1.5 mm);
- `light`: a light sparse tatami fill, softer on fabric;
- `applique`: appliqué. The order is: placement line → **stop** (place the fabric) → tack-down → **stop** (trim the excess fabric) → satin edge. The stops are written to the PES as colour changes, so the machine stops by itself. Only for areas from `--applique-min` mm² (25); smaller ones are sewn in satin.

Example: `py svg2pes.py drawing.svg --line satin-var --fill contour`

### Fill and outline together (`--mode both`)

First the coloured areas are embroidered (as in `handfill`), then the outlines layer on top in a separate `--outline-color` thread (black by default). All the usual options apply to the outlines: `--line` (running, triple, satin…), `--stitch`, `--bridge` and so on.

```
py svg2pes.py flower.svg --mode both                       # -> flower_both.pes
py svg2pes.py flower.svg --mode both --line triple --outline-color #4a2f27
```

- Both layers are scaled by a common bounding box, so they match exactly.
- Fill colours are grown under the outlines (up to 1.5 mm) so the fabric does not show along the lines.
- Fill travel can also hide under the future outlines. A long visible travel stitch (over 3 mm across sewn areas or bare fabric) is replaced by a jump with a trim.

Outline in the colour of its area: `--outline-match same` sews every piece of a line in the thread of the colour area it lies in or borders (green on the green leaf, pink on the pink petal) instead of one black thread, right after that colour with the same thread, so there is no extra thread change. A line on the border of two colours takes the colour sewn later, so that area cannot cover it. A bold `--line` (triple, chain) makes a same-colour line stand out. `--outline-match darker` uses a deeper shade of the thread instead, sewn after all the areas, so the machine can be stopped there to leave the outline out. In `cross-outline` a thread of the design that is a close darker shade is used again and alike new shades are one thread; nothing is sewn after it to hide a bridge under, so every bridge over 3 mm is a trim (more trims than `same`; the crosses are made again with fewer trims to make room). The lines of each colour are joined by bridges, and the longest of those become trims while `--max-trims` allows. In `cross-outline` no bridge is a straight line across the design: a bridge longer than 3 mm, and the way from a colour's last cross to its outline, run like the travel between crosses, along the arms of crosses sewn later (they cover the thread); where there are none it is a trim instead. Works in `both` and `cross-outline` (the "Cross-stitch with outline" style uses `darker` with triple stitch: dark green on green, dark pink on pink). On crosses smaller than 2 mm (`--cross 1.5`) the outline of `cross-outline` is sewn in `--cross-small-line` (default `stem`: a fine line for fine crosses) instead of `--line`; `--cross-small-line same` keeps `--line`..

```
py svg2pes.py flower.svg --mode cross-outline --outline-match darker --line triple
```

## Pictures (PNG, JPG) as input

A raster picture is traced into a layered SVG (background / fills / outlines) by the
[lineart](https://github.com/ElenaKu/lineart) vectorizer ("detailed" style, lines and fills in one pass), made ready to be
sewn at the size of the design, and then converted like any SVG:

```
py svg2pes.py flower.png --mode both --fit-hoop 5x7   # flower_lineart.svg, flower_lineart_130x180.svg, flower_lineart_130x180.pes
py svg2pes.py flower.png --style fluffy         # any mode or style, as with an SVG
py svg2pes.py flower.png --as-drawn             # every line and speck of the picture, even too small to sew
py svg2pes.py flower.png --upscayl "D:\Upscayl" # Upscayl folder for small pictures (default C:\Program Files\Upscayl)
py svg2pes.py flower.png --retrace              # trace again instead of using flower_lineart.svg
```

- **Sketch embroidery** (`py svg2pes.py flower.png --sketch-lines --fit-hoop 4x4`; on the local page the checkbox under the picture):
  the picture straight as stitch lines and zigzag hatching for this size, in 6 threads (`--colors N` for another number). Every line
  is sewn as it is drawn (`strokes.py`), so modes and styles do not matter. The SVG (`<name>_sketch_100x100.svg`,
  `data-sew="lines"`) can be converted again, on the published site too.
- **Tracing** takes seconds (the first run after an installation about two minutes more). The SVG is kept next to the picture
  (`<name>_lineart.svg`) and used again while it is newer than the picture; open it in Inkscape to tidy it before converting.
  Upscayl is optional. The number of colours follows the picture; `--trace-colors N` fixes it, with the older engine (minutes).
- **Made ready for the size** (`--fit-hoop`, otherwise `--size`): lines keep a thread of fabric between them and are as wide
  as the thread, colour pieces too small for the needle join a neighbour, colours overlap by 0.4 mm. The thresholds are in mm,
  so every size gets its own file. The outline thread takes the colour most lines have in the picture unless you or the style
  choose one (`--outline-color`). `--cf-pack`, a pack of many sizes, takes the drawing as it is.

The local web page does the same: started on a computer with lineart installed
(`pip install -r web/requirements.txt`, then `uvicorn web.app:app`), it opens PNG, JPG and WebP files. The published site runs
in the browser, where lineart does not run: it takes SVG only and says so when a picture is dropped there.

lineart is installed by `pip install -r requirements.txt` from a fixed commit; to update it, change the commit in
requirements.txt. The repo is private, so pip needs git signed in to GitHub.
lineart may start worker processes: a script that calls `picture.vectorize()` / `lineart.vectorize()` must keep its
entry point under `if __name__ == "__main__":`, or on Windows it starts itself over and over.

## SVGs without the standard layers

The converter works with three layers: `background` (ignored), `fills` (colour areas) and `outlines` (line art drawn as thin filled shapes, or as strokes: a centre line and its width, as Line Art's "Embroidery" page saves it). When a layer that the chosen mode needs is missing, the SVG is reorganized automatically (`layers.py`), in the command line and on the website alike:

- **background**: the `background` layer, plus any filled shape that covers most of the canvas (a page-sized white rectangle), so it never ends up in the embroidery. One exception: when the picture fills its whole rectangle (the colours reach the edge along at least half of it) and the background is a real colour of it (not white, cream or pale grey) that shows in more than 2 % of the picture, it is sewn like a fill. Traced pictures often keep their largest colour there (a dark silhouette, the ground) with the other colours cut out on top. Code: `handfill.sewn_background`.
- **fills**: if there is no `fills` layer, every other filled shape. `rect`, `circle`, `ellipse`, `polygon`, `polyline` and `line` are supported along with `path`; transforms are applied.
- **outlines**: if there is no `outlines` layer, it is made according to `--outline-source`:
  - `strokes`: stroked lines (a typical line drawing); every line is sewn once along its centre;
  - `ink`: near-black fills, i.e. the black lines and spots of a coloured drawing traced into flat colours (they stay in the fills too, so the colour modes still sew them);
  - `edges`: the borders between colour areas and around the drawing;
  - `auto` (default): strokes if there are any, otherwise ink, otherwise edges.

What was done is printed (`layers: ...`) and shown on the website. `--save-layers out.svg` saves the reorganized SVG so you can check or fix it in Inkscape. SVGs that already have the layers are not changed.

## Grouping a traced SVG by parts (`parts.py`)

A traced flat-colour SVG groups its shapes by colour: one group holds every pink patch of the
whole picture. `parts.py` regroups it so that every part of the drawing (a petal, a leaf, a stem,
a bird) is one group with all its colour patches, as you would group it by hand in Inkscape:

```
py parts.py rose.svg                  -> rose_parts.svg
py parts.py rose.svg -o out.svg
py parts.py "D:\my svgs"              -> every SVG in the folder, NAME_parts.svg
batch\parts_folder.bat               (drag a folder or one SVG onto it)
```

The black line art (an `outlines` layer, stroked lines, or the near-black fills) divides the
picture into closed areas; each area becomes a part, and each colour patch goes to the part that
covers most of it. Small gaps in the lines are closed (`--gap`, a share of the picture size,
default 0.004; bigger = fewer, larger parts). Areas smaller than `--min-part` (default 0.0015 of
the drawing) join their nearest part. The result keeps the `background` layer and has a `fills`
layer with groups `part-01`, `part-02`... (Inkscape labels "part 1 (4 colours)", top to bottom),
plus the line art: a group `ink` inside `fills` (as in the traced file) or, if the input had one,
the `outlines` layer. Colours and shapes do not change: the picture looks the same.
Parts that touch without a black line between them (a bird's head and body) stay one part.

On the website the same is the **🧩 Group into parts** button under the drawing (next to
"Remove parts"): the grouped drawing becomes the file that is converted, **⬇ SVG** saves
it, **Undo** goes back. In the editor, **Select same part** then adds the whole part (all
colour patches of a petal) to the selection, e.g. to give it a stitch style of its own.

## Tidying a traced SVG for embroidery (`cleanup.py`)

`cleanup.py` fixes, at the size the design will be sewn, what sews badly in a traced picture:

- **specks**: colour patches smaller than `--min-area` mm² (default 1.5) take the colour of the
  neighbour they share the longest border with (an island inside one neighbour disappears into
  it); a lone speck is removed. A small patch that stands out strongly from everything around it
  (an eye highlight) is kept unless it is under 0.5 mm².
- **slivers**: patches narrower than `--min-width` mm everywhere (default 1.0) are joined to their
  neighbour the same way. A strip lying mostly between black lines (the rolled edge of a petal), or
  one that stands out from its neighbour, is a drawn detail and is kept.
- **threads**: every colour becomes its nearest real thread (`--threads`, Madeira Polyneon by
  default); shades that would be the same thread merge, and each path carries the thread number
  and name (`data-thread`, Inkscape label). The black line art keeps its colour.

Shapes are not redrawn (a patch only changes colour or disappears) and groups are kept, so a
drawing grouped with `parts.py` stays grouped.

```
py cleanup.py rose.svg --size 95       -> rose_clean.svg
py cleanup.py "D:\my svgs"             -> every SVG in the folder
batch\cleanup_folder.bat              (drag a folder or one SVG onto it)
```

On the website: **🧹 Clean up for embroidery** next to "Group into parts" (it uses the Size and
Thread brand fields). The converter itself already joins pieces under 30 mm² of a thread colour
to keep within the trim limit, so the stitch count changes little (on the test rose and birds:
3-7 % fewer stitches, trims ±3); the tidy SVG is mainly a cleaner, honest picture of what will be
sewn, and a better start for other digitizing programs.

## Machine cross-stitch from the fills layer (`--mode cross`)

The coloured areas of the fills layer are cut into a square grid (2 mm by default); every cell becomes one cross in the colour that covers most of it. The stair-steps are on purpose: it should look like cross-stitch.

```
py svg2pes.py flower.svg --mode cross                     # -> flower_cross.pes and flower_cross_preview.png
py svg2pes.py flower.svg --mode cross --cross 2.5 --colors 6
py crossstitch.py flower.svg                              # the same, directly
```

The thread follows the structure of classic machine cross-stitch files:

- every half-arm of every cross (grid corner to cell centre) is covered exactly 4 times (`--cross-passes 4`): each leg is sewn as three full diagonal stitches, the fourth pass is the thread travelling to the next cross. `--cross-passes 2` gives lighter crosses;
- all crosses, of every colour, are sewn exactly on one grid: neighbouring crosses share their corner holes and the passes of each leg go into the same holes (default). `--cross-overlap 0.2` makes every bold cross reach 0.2 mm past its grid cell on each side instead, so neighbouring crosses overlap a little (each cross gets its own holes, which helps if thin bare lines open along the cell edges when dense crosses pull the fabric in). Light crosses (2 passes, crosses under 2 mm) are always sewn exactly on the grid;
- no stitch inside the crosses is shorter than `--cross-min-stitch` mm (default 0.5): a step from one cross's needle hole to its neighbour's is joined into the stitch before it, and the tie-in and tie-off stitches go back and forth along the first / last arm instead of into the corner hole (0 keeps the old short steps);
- `--cross-background auto` (default): crosses in white or in the colour of the drawing's background layer (they look like the fabric) are sewn only where crosses of other colours enclose them (a white eye, a highlight); white that touches bare fabric or the edge of the design is left as fabric. `sew` sews them all;
- `--cross-underlay` sews a small "+" (edge middle to edge middle) under every cross in the same colour: an "x" leaves the fabric bare only at the middles of the cell edges, and the "+" covers exactly those spots (about 45% more stitches). `--cross-spread 0.3` lays the three passes of each leg side by side instead of in the same holes, so the legs are wider and less fabric shows (off by default: crisp legs in shared holes);
- `--cross-order rows` (default): crosses are sewn row by row, as in hand cross-stitch: along a row the `/` legs of all its crosses, then straight back along the same row the `\` legs that close them; the next row starts where this one ended. The fabric is pulled evenly row after row and the crosses stay on the grid. `--cross-order cells` finishes each cross before the next (a branching walk over the piece, the old order). Pieces with half crosses, an underlay, blends or shifted holes are always sewn cross by cross;
- touching crosses of one colour (sharing an edge or a corner) are sewn in one continuous run that travels only along the arms of those crosses: no travel line is ever visible next to a cross and there are no jumps inside a piece;
- every cross has the `\` leg on top;
- separate pieces of one colour are joined by travel hidden under crosses of a colour sewn later, up to `--cross-travel` mm (10); farther pieces get a jump with a trim. The colour order is chosen to need as few trims as possible (light to dark on a tie);
- pieces of fewer than `--cross-min-piece` crosses (2, i.e. single crosses) take the colour around them, so they need no trim.
- colour clean-up on the grid before routing (drawings): colours closer than `--cross-merge-de` (Delta E 5) become one thread; a colour with fewer than `--cross-min-colour` (15) crosses takes the most alike colour touching it; groups of fewer than `--cross-min-island` (4) crosses alone on the fabric (nothing within 2 cells) are left out, a small piece of one colour inside other colours takes the colour around it, and a speck on the edge of the motif is left out unless it is part of a thin line (a stem drawn in two greys becomes one grey instead of breaking). 0 turns each of them off;
- with more than 6 colours the sewing order is chosen greedily for the fewest trims (the most broken-up colours first, their travel hidden under the rest) when that beats light to dark;
- the command line prints a readability score: the share of the drawing's colour edges that the crosses keep (under 0.8: details are lost at this size, try a bigger hoop or smaller crosses). `--preview-plain` makes the preview without the line of text and the swatches, cut to the design (a listing picture);
- at most `--cross-max-trims` (10) jumps with trims: when a design needs more, the hidden travel gets longer (up to 4x `--cross-travel`, in a drawing then up to 8x, at least 10 mm) and then the cheapest pieces are sewn in the colour next to them, step by step, until it fits. A piece is cheap when it is small and the colour next to it looks almost the same (cost = crosses x colour difference ΔE, limits 25, 50, 100, 200, 400); the last piece of a colour always stays;
- fewer threads with `--cross-as "#from=#to:style"` (several separated by `;`): the colour `#from` gives up its own thread and is sewn by the thread `#to` of the design, in the same go as that thread's own crosses (no extra stop). `full` = whole crosses (the colour becomes that thread), `light` = whole crosses with each arm covered half as often (2 passes instead of 4: a lighter tone; crosses under 2 mm are light already, so there it looks like `full`), `half` = only the `/` leg of each cross, the lightest tone; travel runs only along that leg. Works for SVG drawings and `.xsd` charts. On the website: under the result, **Thread colours → Sew a colour with another thread…**, tap the colour, then the thread, then the kind of cross;
- the fills layer usually has thin gaps where the drawing has lines. In a grid they would turn into stair-steps of missing crosses, which sew out as light lines of bare fabric, so the colours are grown under the outlines layer first (even when the outlines are not sewn), and single empty cells inside an area get the colour around them.

### Cross-stitch with outlines on top (`--mode cross-outline`)

The crosses first, then the outlines layer on top in a separate `--outline-color` thread (black by default), as running stitch or any `--line` style. Both layers share one frame, and the colours are grown under the lines before the grid is cut, so the cells along a line get a cross instead of a gap.

```
py svg2pes.py flower.svg --mode cross-outline
py svg2pes.py flower.svg --mode cross-outline --passes 2 --outline-color #3b2a25
```

Also used: `--fills-layer`, `--colors` (4), `--min-area`, `--grow`, `--size`. `--cross-cover` (0.5) is the share of a cell that must be coloured to get a cross.

### Outlines only, as lines of crosses (`--mode cross-lines`)

Only the outlines layer, no fills and no running stitch: every line of the drawing becomes a line of crosses one cross wide, in one `--outline-color` thread (black by default), like a back line drawn on a hand cross-stitch chart.

```
py svg2pes.py flower.svg --mode cross-lines                 # -> flower_cross_lines.pes
py svg2pes.py flower.svg --mode cross-lines --cross 1.5     # smaller crosses: more of the drawing's detail
```

- the lines are reduced to their centre line; every grid cell the centre line runs through gets a cross, then the staircase is thinned so the line is one cross wide (crosses touching at the corners). Solid ink areas wider than `--blob-width` get a cross in every cell they cover;
- the crosses are sewn like in `--mode cross` (`--cross`, `--cross-passes`): touching crosses in one continuous run along their arms;
- with one colour there is nothing to hide travel under, so every separate piece needs a trim. While there are more than `--cross-max-trims` (10), the closest pieces are joined with a short staircase of extra crosses across the gap (up to `--cross-travel` mm, 10);
- works with `--hoopings` too. A fine, detailed drawing looks coarse in 2 mm crosses: try `--cross 1.5` or a bigger `--size`.

### Botanical sketch (`--style botanical-sketch`, `--mode botanical`, botanical.py)

An airy botanical drawing in thread, without the Sketch clean-up: every shape of the SVG keeps its
own geometry and the painting order, holes and inner lines stay. The colours become light hatching
along the form of each part (leaves at 45 degrees to their vein, petals fanned out from the flower
centre, other parts along their own axis), with the density of the drawing's tone: rows 1.8 mm in
light parts, 1.2 mm in half-tones, 0.6 mm in shadows, a second layer at 75 degrees in the deepest
shadows, the lit side of every form left open. The lines are one running stitch, 0.6 to 2.5 mm by the
curve, simplified to 0.1 mm and smoothed with a centripetal Catmull-Rom curve (sharp leaf tips stay),
each in the next darker thread of the colour it lies on (local outline colour). Threads: her six rose
threads by default (Burgundy #873D46, Antique Rose #C87679, Powder Pink #DDA6A0, Dark Olive #62694D,
Pale Sage #A5A88A, Warm Taupe #948271; `--bs-threads auto` picks them from the drawing).
`--bs-tone picture.png`: the original picture the SVG was traced from as the tone map.
Options `--bs-light --bs-mid --bs-dark --bs-cross-angle --bs-thin --bs-open --bs-outline`.

### Sketch style for engraving-and-watercolour drawings (`--style sketch`, `--clean-svg`)

Drawings made for print (fine hatching, hair-thin shadow dashes, white highlights, watercolour
roses with no ink line) give 20 000+ stitches and tiny stitches at 10 cm. `--clean-svg`
(sketchprep.py) cleans the drawing first, every threshold in mm of the embroidery:
white / light cream areas removed (L* > 88), dark grey areas join the lines (L* < 45), dense
hatching closed into one shape (`--clean-close` 0.45 mm), ink bits under `--clean-ink-area`
1.5 mm2 or `--clean-ink-size` 2.5 mm dropped, colours reduced to `--colors` (k-means in Lab,
colour counts twice lightness), colour areas smoothed (gaps < 0.8 mm closed, tails < 0.6 mm cut),
specks under `--clean-speck` 6 mm2 merged, and a line added round red / pink buds where the
drawing has none (`--clean-rose-lines`). `py sketchprep.py in.svg out.svg --size 95` saves the
cleaned SVG.

`--clean-ink keep` leaves the lines exactly as drawn (the SVG's own shapes, no closing; only ink bits
under the area / size limits go, and a stroke lying mostly within 0.6 mm of a longer one, so dense
hatching does not clump into a bar). `--clean-dark ink|fill|drop`: dark grey areas join the lines
(default), stay colour areas, or are left out (the colours stay as with `ink`). `--line-curve` sews
the lines close to the drawing: a light 0.3 mm smoothing, `--simplify`, then a smooth centripetal
Catmull-Rom curve through the points, instead of the strong `--smooth`.

The `sketch` style: cleaned drawing, 5 colours as light hatching (0.75 mm rows, 2.5 mm stitches,
no underlay; colour thread never travels over other colours, only short hops of up to 8 mm under
one line of the outline, `--travel-under short`, else a trim; a darker thread never crosses a clearly lighter colour sewn before it, such as brown over cream icing, not even for a few mm; the outline's own bridges over 1.5 mm become trims while the trim budget lasts), then all lines in one dark graphite
running stitch (2.2 mm, shorter on bends so the thread stays within 0.07 mm of the curve; the lines
are the drawing's own: `--clean-ink keep --clean-dark drop --line-curve`, ink bits under 0.6 mm2 /
1.5 mm dropped; thin strokes along their middle, ink wider than 0.9 mm along its edge; no pearls), with extra lines along the shade borders inside the
roses (petals), ties of 1 mm, no stitch under 0.9 mm. Earlier the dark areas and merged hatching
were sewn along their skeleton (neither a stroke nor an outline); now the lines follow the SVG.

Two variants of the sketch: `sketch-tatami` adds a soft tatami under the hatching (rows 0.55 mm,
`--base light --base-spacing 0.55`): solid velvety colours, no stripes in the roses, about 1.5x the
stitches. `sketch-crosshatch` hatches the colours twice, +45 and -45 degrees, rows 1.1 mm apart
(`--angle 45 --spacing 1.1 --base light --base-angle -45 --base-spacing 1.1`): like light
cross-stitch with smooth edges. With a base layer every colour piece gets its base and then its
hatching before the next piece (base everywhere first would cross every piece twice and double the trims). Petal lines are added to every warm flower colour (red, pink, pale
pink, peach: a* > 8, chroma > 12, hue -30 to 75 degrees).

`--fabric light|dark|#rrggbb` (every mode): on light fabric (default) white areas of the drawing are
paper and stay bare fabric; on dark fabric they are sewn in white, as a thread of their own
(`--clean-svg` keeps them, `--cross-drop-white` and `--cross-background auto` leave them in), and a
dark outline thread (L* < 40) becomes cream (#efe6d2), else it would vanish into the fabric.

### Cross-stitch files for sale (styles `cross-sale`, `cross-sale-outline`, `cross-sale-half`)

Limits for files sold to people with a home single-needle machine and a 4x4" hoop: 6 000 - 12 000
stitches, 5 - 7 threads, few trims, no stitch shorter than 0.8 mm. The three "for sale" styles
set these options (each also works on its own):

| option | sale value | what it does |
|---|---|---|
| `--cross` | 2.2 | crosses of 2.2 mm: detail in 4x4 without a "pixel mess" |
| `--cross-passes` | 2 | a double cross: each arm once, 30 - 40% fewer stitches than the bold 4-pass cross |
| `--cross-overlap` | 0 | crosses in shared holes: no 0.4 mm hops between neighbours |
| `--shades` | merge | fewer threads take the nearest kept thread, no blends |
| `--cross-merge-de` | 12 | thread colours closer than Delta E 12 (Lab) become one thread |
| `--cross-drop-white` | on | no crosses in white / light cream (L* > 88, almost no colour): the fabric shows |
| `--cross-cover` | 0.6 | a cell gets a cross only when the drawing covers 60% of it: no corners sticking out of leaves |
| `--cross-min-island` | 4 | pieces of fewer than 4 crosses (8-connected): left out on the edge, else the colour around them |
| `--cross-max-trims` | 12 | trim budget of the crosses |
| `--tie-len` | 1.0 | tie-in / tie-off stitches of 1 mm |
| `--drop-short` | 0.9 | needle points that would make a stitch shorter than 0.9 mm are left out |
| outline (`-outline`, `-half`) | `--outline-match off --outline-color #3b3230 --line run --stitch 2.5 --simplify 0.5` | all lines in one dark graphite running stitch, sewn last, smoothed (Douglas-Peucker 0.5 mm, then the corners rounded) |
| `--cross-half` (`-half` only) | auto | light, pastel and grey colours as half crosses (one leg, along the top leg "\\" of the full crosses, 2 passes), the strong colours as full crosses |

`qc.py design.pes [--hoop 4x4] [--csv qc.csv]` measures any embroidery file and says PASS or FAIL:
size against the hoop, stitches (13 000), colours (8), trims (20; the cut of a thread change does not
count), shortest stitch (0.8 mm; the tie-in / tie-off stitches at both ends of a run are left out; up to
10 shorter stitches are fine, a few do no harm),
longest stitch (12.1 mm), most stitches into one needle hole (8), and for machine cross-stitch the
cross size, crosses off the design's common grid (0) and grid cells with whole crosses of two threads
(0: a blend, or one colour sewn over another). Travel of a thread along the arms under a later
colour is not a second colour.

### Hand cross-stitch charts (Pattern Maker `.xsd`)

A chart saved by Pattern Maker for Cross Stitch (`.xsd`) can be given instead of an SVG, on the command line and on the website. By default it is sewn as machine cross-stitch: one cross per chart cell, in the chart's own thread colours (the threads are listed with their numbers and names).

```
py svg2pes.py chart.xsd                        # -> chart_cross.pes and chart_cross_preview.png
py svg2pes.py chart.xsd --chart-colors 6       # sew with 6 threads, lost colours as blends of them
py svg2pes.py chart.xsd --size 175             # 5x7" hoop: crosses up to --cross (2 mm)
py svg2pes.py chart.xsd --chart-region 10,0,47,47   # only a 47 x 47 part in 2 mm crosses (fills a 4x4" hoop)
py svg2pes.py chart.xsd --chart-erase "0,0,20,10;c3;c5/l"   # leave out a 20 x 10 corner, colour 3, back stitches of colour 5
py svg2pes.py chart.xsd --chart-style satin    # not crosses: satin and tatami (chartstyles.py)
py svg2pes.py chart.xsd --chart-style stem     # not crosses: stem-stitch lines and a light fill
```

- other styles (`--chart-style`, on the website "Stitch style for the chart"): touching cells of one colour are merged into areas and the stairs of the grid are smoothed. Lines one cell wide are sewn along their middle, wider areas are outlined and filled, single cells become round dots, back stitches and french knots are sewn in their colour. `satin`: narrow satin lines, satin or tatami in wider areas; `stem`: stem-stitch lines and a light sparse fill. Each colour is sewn on its own, light to dark; every separate motif of a colour needs a trim. Cells can be as small as 0.6 mm (the whole chart is fitted to `--size`, a `--chart-region` part uses `--cross` mm per cell). Several hoopings and separate squares are cross-stitch only;
- parts of a chart can be left out with `--chart-erase`: items separated by `;`, each `X,Y,W,H` (a rectangle of cells) or `cN` (thread colour N, counted from 0 as `python xsdpattern.py chart.xsd` lists them), optionally followed by `/x` (crosses), `/l` (back stitches) or `/k` (french knots) to erase only those. Back stitches are cut where they cross erased cells; one lying along the border of an erased area stays. On the website the "✂ Remove parts…" button under the chart opens an editor that writes this option: an eraser (1 to 9 cells wide), a box, "Whole colour" (tap a cross or a back stitch), a list of the thread colours to untick, and "Restore" to paint erased cells back, with undo;

- crosses are `--cross` mm (2), made smaller when the chart would not fit `--size` (95 mm, the 4x4" hoop): a 74-cell-tall chart gets 1.3 mm crosses in a 4x4" hoop and 2 mm crosses in a 5x7" hoop. Below 1 mm the program asks for a bigger size;
- a chart bigger than the hoop can be sewn in parts: `--chart-region X,Y,W,H` (column and row of the top-left cell, counted from 0, width and height in cells) sews only that part, with crosses of exactly `--cross` mm. On the website a frame the size of the hoop appears over the chart picture when the chart does not fit at the chosen cross size; drag it to the part you want (arrow keys move it one cell, Shift+arrow ten). Its corner handle (or the mouse wheel, a two-finger pinch, the + and − keys, the "Bigger part" / "Smaller part" buttons) changes the size of the part: the part always fills the hoop, so a bigger part gets smaller crosses, from the cross size setting (2 mm) down to 1 mm. Or choose "Sew the whole chart with smaller crosses";
- blends (two threads in one needle, e.g. DMC 310 + 3799) are sewn with both threads: every blended cross is sewn once with each thread, with 2 passes each instead of 4, so both colours show in every cross like in a hand blend. The colour of each thread comes from the plain colour with the same number in the chart. `--chart-blends mixed` sews one thread of the blend's mixed colour instead (one thread change less per blend). Every thread is sewn once: its plain crosses and its share of the blends together, so a blend adds no thread change;
- half, quarter and petite stitches become full crosses (machine crosses can not be split);
- back stitches are sewn as running stitch, one continuous run per connected group of lines. The back stitches of a colour follow its own crosses in the same thread (no thread change) as soon as every cross under them is sewn; the colour order is chosen for that too (a thread change counts as 2 trims). Only back stitches that would lie under later crosses wait until the end, in their own thread change; french knots become two small five-point stars (1.6 mm across, no needle hole used twice);
- every cross is kept (no merging of single crosses, they are usually eyes and highlights). A chart with many colours can need many trims; `--chart-colors N` sews it with N of its threads, chosen so that every colour of the chart stays as close as possible. Fewer threads does not mean fewer colours: a colour that loses its thread is made as a blend of two kept threads (both over the same crosses, 2 passes each) or, for a shade close to one thread, a mix of crosses (every other cross that thread alone, the others the blend). `--shades merge` gives such a colour the nearest kept thread instead. The same applies to `--colors` in `--mode cross` for SVG drawings (the fills are reduced to twice as many shades first). A thread the chart lists several times (crosses, half crosses, one strand) counts once. With 6 threads or fewer the sewing order is also optimised for the fewest trims;
- only Pattern Maker v4 and newer files are read. The layout of the format follows the reverse-engineered description by the [Embroiderly](https://github.com/embroidery-space/embroiderly) project. `.saga` files from the Cross Stitch Saga app are encrypted and can not be read.

## Lace: tied net with pearl borders (`--mode lace`)

An airy, see-through style: every colour area of the fills layer gets an open
diamond net of running stitches, the outlines go on top as a cord, and the outer
edge of the design is framed with big and small star-stitch pearls in turn.

- **Net**: two sets of straight lines at plus and minus `--lace-angle` (default 45°,
  square diamonds; 60 = tall), `--lace-spacing` mm apart (default 1.8). The needle
  goes in exactly at the crossings, and every other crossing (checkerboard) is tied
  with a small bar across it (`--no-lace-ties` to leave them out). The thread moves
  between lines along the edge of the area, where the border covers it later.
- **Border** (`--lace-border`): `filigree` = dense satin that swells in the middle of
  every line and ends in sharp points (`--lace-border-width` = widest part, default 0.9 mm),
  `beads` = every line as a string of star-stitch beads (`--lace-border-width` = bead size, default 1.5 mm),
  `triple` = bold triple-stitch cord, `satin` = narrow
  satin of `--lace-border-width` mm, `run`, `none`. `auto` (default): triple for a
  simple frame, beads for drawings.
- **Pearls** (`--pearl-rows`, default outer): a row of star-stitch pearls just outside
  the border in `--pearl-color` (default taupe #6e6253); `both` / `inner` add a row
  inside in `--outline-color`. `--pearl-pattern alternate` (default) = big
  (`--pearl-size` 2.4 mm) and small (60 %) in turn, `even` = all the same.
  The design is shrunk so the outer pearls still fit `--size`.
- Pieces of one colour are joined by stitches hidden under the outlines; a trim
  only when that is impossible.
- **Ready-made frames**: give `oval`, `square`, `rhombus` or `circle` instead of an SVG
  file (on the site: the "Lace frame" buttons). 0 trims, 6 to 13 thousand stitches at 95 mm.

    python svg2pes.py oval.svg --mode lace --outline-color "#d9d0bb"
    python svg2pes.py rhombus --outline-color "#c9bda4"     # ready-made frame, no SVG needed
    python svg2pes.py flower.svg --mode lace --lace-angle 60 --pearl-pattern even

## Lettering: embroider text in a font (`--text`, lettering.py)

Write words, choose a font, and the letters become the drawing: `lettering.py` turns the
text into an SVG (the letters as filled shapes, in the `fills` layer in the thread colour and in
the `outlines` layer), and the converter sews it like any drawing.

```
python svg2pes.py --text "Happy birthday\nAnna" --font great-vibes          (Satin letters)
python svg2pes.py --text "Love" --font pacifico --style text-line love.pes
python svg2pes.py --text "Anna" --font C:/Windows/Fonts/georgia.ttf --style text-outline
python lettering.py "Anna" anna.svg --font montserrat --text-weight 700   (only the SVG)
python lettering.py --list                                                  (the fonts)
```

- 18 free fonts come with the program (folder `fonts/`, SIL Open Font License, see
  `fonts/README.md`): scripts (Great Vibes, Allura, Dancing Script, Pacifico, Lobster, Marck
  Script, Sacramento), sans serif (Montserrat, Oswald, Bebas Neue, Fredoka, Comfortaa), serif
  (Playfair Display, Abril Fatface, Cinzel) and handwriting (Caveat, Amatic SC, Patrick Hand).
  Any other `.ttf` / `.otf` file can be given by its path (on the site: "⬆ Upload your font…" next to
  the font list; the font stays on the device, it is read in the browser).
- `--text-weight` makes a variable font thinner or bolder (100-900), `--text-align` aligns several
  lines, `--line-gap` and `--letter-space` change the spacing, `--text-color` is the thread colour
  of the colour styles. `\n` starts a new line. Kerning pairs of the font are used. Letters the
  font does not have are left out and named in a note.
- Three lettering styles: **Satin letters** (`text-satin`, `--line letter`: every stroke is a
  satin column exactly as wide as the stroke, following it round the curves, so the edges are smooth
  and the font keeps its thick and thin; hairlines become a fine 0.55 mm satin cord, dots of i and j
  a small satin; a running-stitch pass underneath is the underlay. Bold fonts, whose strokes are
  wider than 1.4 mm on average, are too wide for columns round their curves: their letters are filled
  with satin or tatami instead), **Outlined letters** (`text-outline`: running stitch round every
  letter, sewn twice) and **One line through the letters** (`text-line`: one smooth running line
  along the middle of each stroke, best with thin scripts such as Sacramento). Letters that touch
  (script fonts) are sewn in one go; a gap between letters or words becomes a trim, so print fonts
  need about one trim per letter. Every drawing style works on text too (cross-stitch words...).
- On the site: "✍ Write text…" under the file box: type the text (Enter = new line), pick a
  font (the text is shown in it at once), thread colour, weight and letter spacing, then
  "Use this text". The words become the file, the lettering styles appear first.

## Patches (`--patch`, "Make it a patch" tick on the site)

Any design, in any style (and `.xsd` charts too), becomes an embroidered patch: a tatami
background (with underlay) is sewn first, then the design, then a 3 mm satin border round it that
covers the cut edge. The background is left out under the parts the design already covers
densely (fills, crosses, satin), so the patch stays soft. Walks between background blocks go along
the edge, under the border or the design, so no travel line shows and no trims are added.

    python svg2pes.py drawing.svg --style painted --patch --patch-shape circle

- `--patch-shape`: `outline` (follows the design, rounded corners; default), `circle`, `oval`, `rectangle`.
- `--patch-base`: `stitched` (tatami background, default); `fabric` = appliqué: placement line, stop
  (lay the fabric), tack-down, stop (trim the fabric close to it), then the design and the border;
  `hooped` = the patch fabric is in the hoop, only the design and the border are sewn.
- `--patch-back`: cover the back: the machine stops before the border, a piece of felt or fabric goes under
  the hoop, the border sews through it (trim it along the border afterwards).
- `--patch-color`: background thread or fabric colour `#rrggbb`; `auto` = cream under a dark design, navy
  under a light one; `none` = the same as `--patch-base hooped`.
- `--patch-border-color`: `auto` = the darkest thread of the design. When it is the design's last thread,
  the border follows without a thread change.
- `--patch-margin` (2.5 mm) and `--patch-border` (3 mm).
- `--size` is the size of the whole patch, border included: the design is made smaller to fit.
- A patch is sewn in one hooping (not with `--hoopings` / `--tiles`). Code: `patch.py`.

## Designs bigger than the hoop (`--hoopings`)

A design larger than the hoop is cut into parts, one PES file per hooping, plus a printable plan
(`<name>_hoopings.png` and `.txt`): the whole design with the numbered parts in sewing order, where the
hoop centre goes for each part (in mm from the top-left corner of the design) and how to check the position.

    python svg2pes.py chart.xsd --hoopings                      # 4x4" hoop, crosses of --cross mm (2)
    python svg2pes.py flower.svg --mode both --size 180 --hoopings --hoop 5x7

- `--size` is the size of the whole design; the number of parts follows from it and the hoop.
- `--hoop` (4x4, 5x7, 6x8, 6x10, 8x8, 8x12 or a field like `100x100` mm), `--hoop-margin` (free space on every
  side of each part, default 5 mm, so the design can be moved on the machine screen onto the marks).
- Cross-stitch (charts, `--mode cross`, `cross-outline`): the parts meet along an irregular staircase of
  cells that prefers colour borders. Seam crosses are shared: the earlier hooping sews only the "/" leg,
  the later one closes them with "\\". Every later part starts with a check: the "\\" leg of two seam crosses
  far apart, no lock stitches, then a stop. Back stitches and outlines near a seam go to the later part.
- Other modes: rectangles that reach `--hoop-overlap` mm (1) past the seam. The earlier part ends with two
  "+" marks without lock stitches inside the next part; the next file starts by sewing the same marks, then stops.
- On the website: tick "Bigger than the hoop" (for charts: "Sew the whole chart in several hoopings"),
  download everything as one ZIP.

## Separate squares sewn together by hand (`--tiles`)

The other way to sew a big design or chart on a small hoop: it is cut by straight lines into equal squares,
each embroidered on its own piece of fabric, then the squares are cut out and joined by hand like a quilt.
Nothing has to line up in the hoop. Output: one PES per square (`<name>_tileA1.pes`, `_tileA2.pes`, ...) and
a printable assembly plan (`<name>_tiles.png` and `.txt`).

    python svg2pes.py chart.xsd --tiles                         # 4x4" hoop: squares of up to 84 mm
    python svg2pes.py flower.svg --mode both --size 200 --tiles --tile-seam 6

- Labels: a letter for the row (A at the top, no I and O), a number for the column. A1 is top left.
- Every file ends, in its last (darkest) thread, with a running-stitch guide: the label in the seam allowance
  above the square, the cut line `--tile-seam` mm (7) outside and the seam line on the edge of the square.
- Charts keep crosses of `--cross` mm and the cuts go between rows and columns of crosses; the design is
  placed in the grid of squares so the seams cut as few same-colour areas as possible. Back stitches are cut
  at the seams. Other modes are clipped to each square.
- On the website: tick "Bigger than the hoop: separate squares" (for charts: "Sew the whole chart as
  separate squares"), download everything as one ZIP.

## Thread brands (`--threads` option)

By default the PES keeps the exact design colours. With a brand, every colour is replaced by the nearest
thread of that brand's colour card (CIEDE2000 difference), the PES thread list gets the brand, the colour
number and its name, and the program prints the list of spools to buy:

```
py svg2pes.py flower.svg --mode both --threads madeira-polyneon    # Madeira Polyneon 40 (polyester)
py svg2pes.py flower.svg --mode both --threads madeira-rayon       # Madeira Classic Rayon 40
py svg2pes.py flower.svg --mode both --threads floriani            # Floriani Polyester
py svg2pes.py flower.svg --mode both --threads brother             # Brother Embroidery Thread
py svg2pes.py flower.svg --mode both --threads isacord             # Isacord Polyester 40
py svg2pes.py flower.svg --mode both --threads dmc                 # DMC floss numbers (hand embroidery)
```

Every file also carries the design's name, made from the file name without the seed, variant, style,
colour count and hoop (`rose27_006_romeo_balcony_v02_seed_20330217_cross-small_12col_4x4` ->
`006 Romeo Balcony`): the machine and the software show it, and a DST has it as its label (16
characters) instead of "Untitled".

Works in every mode and with `--hoopings` (the plan lists the threads of each part). Embroidery software
(PE-Design, Embrilliance, Ink/Stitch) shows the brand numbers; the machine screen may still show the
nearest colour of its own Brother chart, so use the printed list. The colour values are screen
approximations from the Ink/Stitch thread palettes (GPL-3.0): check a real shade card before buying.

## Sewing order of the thread colours (`--thread-order` option)

The converter chooses the order of the colours itself (fills first, outlines last, and it hides some thread moves under colours sewn later). To sew them in another order: `--thread-order "#000000,3"` names threads by number (as the converter lists them) or by colour; those are sewn first, in that order, and the others follow in their own order. The stitches of every colour stay exactly as they were, so the trims do not change; the program warns when lines or thread moves that a later colour covered now lie on top, and when lines are now sewn first and covered by a fill or crosses (`sewingorder.py`). On the website: under the result, **Thread colours → Change sewing order…**, move colours with the arrows, then **Sew in this order** (**Original order** puts it back). The order is kept for the drawing when you convert it again with other settings, and it works for an opened PES file too. Not for designs in several hoopings or squares.

## Other machine formats (`--format` option)

Every mode makes a PES first; `--format` rewrites it for another machine brand (with pyembroidery,
explicit trims like Ink/Stitch). The output file's extension works too: `out.dst` means `--format dst`.

| Format | Machines | Thread colours |
|---|---|---|
| `pes` (default) | Brother, Baby Lock | kept, with brand names (`--threads`) |
| `dst` | Tajima, and read by almost every machine | not stored: choose the threads on the machine in the preview's order |
| `jef` | Janome, Elna | rounded to the nearest Janome thread |
| `exp` | Melco, Bernina | not stored |
| `vp3` | Husqvarna Viking, Pfaff | kept |
| `xxx` | Singer | kept |
| `pec` | older Brother machines that ask for PEC | kept (Brother chart) |

```
py svg2pes.py flower.svg --mode both --format dst
py svg2pes.py flower.svg flower.jef --mode cross
py svg2pes.py big.svg --hoopings --format vp3     # one VP3 per hooping
```

Each format was checked by reading the file back: stitches, colour changes (thread changes and the
stops of appliqué and hoopings) and trims are kept. Trims right at a colour change are dropped, because
the machine cuts the thread there anyway. Bernina's ART and the old Husqvarna HUS/VIP formats are closed
and can not be written. On the website, pick the format next to the Download button; changing it needs
no new conversion.

## Realistic preview (`--realistic`, "Realistic" view on the site)

A photo-like picture of the sewn design: every stitch is drawn as shiny thread lying on woven fabric, with a soft shadow, a darker rim, ends that go down into the fabric and a sheen that depends on the stitch direction (thread shines most where it lies across the light, so satin and fill areas shimmer as on a real piece). On the site press "Realistic" above the preview and pick the fabric ("as converted" follows `--fabric`; or white, linen, black, denim, red, sage green or any colour); zoom in to see the twist of the thread, and "PNG" downloads the picture. On the command line:

```
py svg2pes.py flower.svg --realistic linen       # also flower_realistic.png on linen
py realistic.py design.pes --fabric black --size 2000   # any PES (or DST, JEF ...) -> design_realistic.png
```

From Python: `realistic.render_png(pes_bytes_or_pattern, size_px=1600, fabric='white')` gives PNG bytes (`realistic.render` a PIL image). The site's `web/static/realistic.js` and `realistic.py` draw the same way; keep them in step.

## Creative Fabrica listing pack (`--cf-pack` option)

One ZIP with everything a product page on [Creative Fabrica](https://www.creativefabrica.com/embroidery/)
needs. Pick the hoop sizes and the file formats; the design is converted again for every hoop at the size
that fills it (as `--fit-hoop` does, so the stitches are made for that size, not scaled), then written in
every format.

```
py svg2pes.py rose.svg --style painted --cf-pack 4x4,5x7,6x10 --cf-formats pes,dst,jef,exp,vp3,xxx --cf-title "Romantic Rose"
```

```
rose_creative_fabrica/
  embroidery_files/rose_4x4.pes, rose_4x4.dst, ...   drag them all into the upload field
  rose_sewing_info.pdf     the "sewing machine PDF": per size width x height (in and mm), stitch count,
                           a picture of the stitching, colours, colour order, shortest/longest stitch
  previews/01_cover.jpg    1200 x 800 (3:2, Creative Fabrica's recommended product picture)
  previews/02_sizes.jpg    every size side by side, to scale, with inches, mm and stitch counts
  previews/03_colours.jpg  the design with its threads in sewing order
  listing.txt              title, description (sizes, stitch counts, colours, formats) and tags
  README.txt               the upload steps
```

It follows Creative Fabrica's guidelines: product pictures 3:2 (1200 x 800); embroidery files uploaded one
by one, not zipped; one sewing PDF with the sizes, the total stitch count and a picture of the stitching.
Creative Fabrica lists the formats and sizes on the page by itself and asks not to repeat them by hand, so
`listing.txt` ends with a note on which lines to delete if a reviewer asks. When `realistic.py` is present
the pictures show the embroidered look on fabric, otherwise a plain drawing of the threads.

On the website, open "Creative Fabrica listing pack" under the result, tick the sizes and formats and press
"Make the pack". It uses the style and options of the result shown (one conversion per size: a crewel or
lace design takes a while). A pack is made from SVG drawings in one hooping (not from charts, several
hoopings or separate squares). Colours changed on the result with the swatches are not carried over:
the pack is converted from the drawing again.

## Web interface

In the browser: load an SVG, choose the hoop and settings, view the preview and the route, download the PES.

**Removing parts before embroidering:** the "✂ Remove parts…" button under the file picture opens an editor (it works on phones too). For an SVG: tap shapes to select them or drag a box around them, then delete them; "Select same colour" and the colour list pick every shape of a colour, "Show layer" works on one layer alone, "Tap to delete" deletes at once. The converter then gets the drawing without those shapes. For a cross-stitch chart: see `--chart-erase` above. Undo, redo, "Restore all" and "Use original" bring parts back; pinch or the mouse wheel zooms, two fingers or "Move" pan. Code: `web/static/editor.js`.

**A stitch style for chosen areas (appliqué, satin, tatami):** on the website, after a conversion, press "✎ Stitch styles" above the preview. In place of the stitches it shows the drawing **in the thread colours**, as the design sews it: the fill colours merged into the threads (the same label map the colour modes sew from: k-means colours, gaps under the lines closed, specks merged), one flat block per area of one thread, the outlines on top (`areas.thread_svg`, sent with every conversion of an SVG). Tap blocks to select them (blue; tap again to unselect), "Whole colour" (one round swatch per thread) selects or unselects every block of that thread at once, "Same thread" adds every block of the threads already selected, then "Appliqué", "Satin" or "Tatami"; "As the rest" takes the style off, "⬇ Thread SVG" downloads this drawing. The style is written into the thread SVG (`data-stitch` on the block), and from then on that thread SVG is converted instead of the original, so the blocks chosen are exactly the areas sewn; the rest of the design is sewn in the chosen mode, on top of them. "Use original" goes back to the original drawing. On the command line, by fill colour: `--area-style "#f12570=applique;#ffbb01=satin"` (styles `applique`, `satin`, `tatami`); shapes with a `data-stitch` attribute are styled too (a thread SVG saved from the site can be converted as it is).
- appliqué: every piece of a colour gets its placement line, then the machine stops (lay the fabric), tack-down lines, a stop (trim the fabric), and a 2.2 mm satin border. Fragments of a colour less than 0.8 mm apart are cut as one piece of fabric and holes under 12 mm² are covered (the outlines and spots sewn on top go over them). Areas under `--applique-min` (25 mm²) get satin instead;
- satin: across the narrow side of each area, with underlay; parts wider than `--satin-max` (7 mm) are sewn in tatami;
- tatami: rows of short staggered stitches (`--density`, `--tatami-stitch`);
- "More stitches…" (a list next to the buttons) has every decorative filling of the other modes, for chosen areas (`areafill.py`):
  - hand-stitch look: `fluffy` (ragged random satin over a light base, like the Fluffy style), `hand-satin`, `hand-longshort`, `hatch`, `cross-hatch` (the rows of the Sketch styles); rows run along the length of each piece (pine needles, petals); `textured` (the fill of the Textured fill style: dense curved rows from end to end of each piece, random stitch lengths, feathered edge);
  - Jacobean fillings (`--mode jacobean`): `long-and-short` (follows the shape), `stem-rows`, `knots`, `dots`, `seeding`, `brick`, `trellis`, `lattice`, `triangles`, `laid`, `fishbone`, `chevron`, `waves`, `contour`; pieces too small or thin for an open pattern get satin;
  - lace (`--mode lace`): `lace-net` (the tied diamond net with a triple cord round its edge), `lace-beads` (edged with beads), `lace-satin` (edged with a narrow satin cord), `pearls` (rows of big and small pearls);
  - cross stitch: `cross` (2 mm grid, one grid for every area of the design, so the crosses of neighbouring areas line up), `half-cross` (one leg only, lighter);
- the areas are sewn first, appliqué first, then the covering fills, then the open fillings (lace, knots, trellis...), light colours before dark, then the design; both are placed in the frame of the whole drawing, so they register. Pieces of one colour are joined by travel hidden under the lines of the design sewn on top (and under areas sewn later); where no such way shows less than 3 mm of thread, a jump with trim. Over `--max-trims` (counted with the rest of the design), the areas are made again with up to 6, then 10 mm of travel allowed to show;
- taps are turned into SVG units through the frame every conversion reports (`stats.frame`: the SVG point at the centre and mm per SVG unit, set by `rasterize` and `handfill.label_map`; the page also gets the preview offset);
- outlines and background shapes keep their place (only coloured areas take a style); in lace mode the pearl border goes round the styled areas too; one hooping only (not with `--hoopings` or `--tiles`). Code: `areas.py`.

- **Online:** https://elenaku.github.io/svg2pes/ — the converter runs right in the browser (Pyodide), nothing is uploaded. Republished automatically on every push to `main`.
- **On your own computer** (server version):

```
py -m pip install -r web\requirements.txt
py -m uvicorn web.app:app --port 8000
```

then open http://localhost:8000. Hosting options: [DEPLOY.md](DEPLOY.md).

## Code layout and tests

Plain Python modules in the repository root, loaded the same way by the command line, the server (`web/app.py`) and the browser version (Pyodide, `web/static/worker.js`):

| File | What it does |
|---|---|
| `svg2pes.py` | command line and `convert()`, the library entry point; picks the module of each `--mode` (`mode_module`, `MODE_SUFFIX`) |
| `raster.py` | reads the shapes of an SVG layer and rasterises them; the design frame |
| `realistic.py` | photo-like picture of a finished design (thread on fabric); `web/static/realistic.js` is its twin on the site |
| `outlines.py` | the default mode: skeleton, line graph, route without jumps, running stitch, preview |
| `pesio.py` | tie stitches, writing PES and the other formats, statistics of a finished file |
| `common.py` | small shared helpers: colours, SVG tags, resampling |
| `fills.py`, `styles.py` | fills (`--fill`) and line styles (`--line`) of the outline mode |
| `handfill.py`, `crossstitch.py`, `crewel.py`, `jacobean.py`, `lace.py` | the colour modes |
| `chart.py`, `xsdpattern.py`, `chartstyles.py` | Pattern Maker charts: reading, region / erase / colours, other styles |
| `hooping.py`, `tiles.py` | designs bigger than the hoop |
| `areas.py`, `layers.py`, `threads.py` | per-area stitch styles, missing SVG layers, thread brands |
| `parts.py`, `cleanup.py` | regroup a traced SVG by parts of the drawing (petals, leaves...) instead of by colour; tidy it for embroidery (specks, slivers, thread colours) |
| `cfpack.py` | Creative Fabrica listing pack: every hoop size x format, pictures, sewing PDF, listing text (`--cf-pack`) |
| `web/core.py` | what the website calls (server and browser alike); `web/build_pages.py` builds the GitHub Pages site and lists the Python files it loads |

Tests:

```
py -m pip install pytest
py -m pytest tests                       # fast checks
py tests/golden.py check                 # every mode on the test drawings: the files must not change
py tests/golden.py record --extra DIR    # the same for your own .svg / .xsd files (kept out of git)
py tests/golden.py check  --extra DIR
```

`tests/golden.py` keeps a fingerprint of every file the program makes (PES, other formats, website data, command-line files) for the synthetic drawings in `tests/fixtures`. A change that should not alter the embroidery (a clean-up) must leave all of them the same. On every pull request GitHub runs the fast checks and lists the cases whose output differs from `main`.

## Command line

Windows (one install command, no external libraries such as cairo needed):

```
py -m pip install -r requirements.txt
py svg2pes.py 019_2.svg
```

`019_2.pes` and `019_2_preview.png` appear next to it. You can name the output explicitly: `py svg2pes.py 019_2.svg my.pes`.
Variant with invisible bridges: `py svg2pes.py 019_2.svg 019_2_b15.pes --bridge 1.5`.

Linux/macOS: the same with `python3` instead of `py`.

Useful options:
- `--size 95`: long side, mm
- `--bridge 1000`: longest stitched bridge, mm. Unlimited by default, i.e. no jumps. `--bridge 1.5` keeps only invisible bridges
- `--stitch 3`, `--min-stitch 1.0`, `--tol 0.15`: stitch length and accuracy on curves
- `--blob-width 0.9`: blobs wider than this are stitched around their outline
- `--speck 0.35`, `--spur 1.0`, `--min-piece 1.5`: junk filters
- `--layer outlines`: which SVG layer to use
- `--outline-source auto|strokes|ink|edges`: how to make the outlines when the SVG has no `outlines` layer
- `--save-layers out.svg`: also save the reorganized SVG

## Converting a whole folder on Windows

`batch/cross_folder.bat` converts every SVG in a folder to machine cross-stitch in all five
cross-stitch styles (`cross`, `cross-big`, `cross-small`, `cross-outline`, `cross-lines`), for each
number of thread colours you type (e.g. `3 4 6`), for the 4x4" and 5x7" hoops, in every format
(PES, DST, JEF, EXP, VP3, XXX, PEC). The results of `drawing.svg` go into a folder `drawing` next to
it, one subfolder per format plus `preview`:

```
drawing\PES\drawing_cross_4col_5x7.pes
drawing\DST\drawing_cross_4col_5x7.dst
drawing\preview\drawing_cross_4col_5x7.png
```

"Lines of crosses" is sewn in one colour, so it is made once per hoop. Run the bat in the folder
with the SVGs (it asks for the numbers of colours), drag a folder onto it, or give the folder and
colours as arguments: `cross_folder.bat "D:\my svgs" 3 4 6`. The bat calls `batch/cross_batch.py`,
which runs several conversions at once.

Every batch (`cross_folder.bat`, `sale_folder.bat`, `sketch_folder.bat`, `sketch_mixed_folder.bat`) makes each design twice:
for light fabric and for dark fabric (`--fabric light dark`, the FABRIC line at the top of each bat).
On dark fabric the white areas are sewn in white and dark outlines become cream; those files end in
`_dark_<hoop>` (`drawing_cross-sale_5col_dark_4x4.pes`) and their previews are on charcoal. Set
`FABRIC=light` for light fabric only; `view_results.bat` has a Fabric filter.

Every batch (`cross_folder.bat`, `sale_folder.bat`, `sketch_folder.bat`, `sketch_mixed_folder.bat`) writes real thread
numbers and names into the files: each colour becomes the nearest Madeira Polyneon 40 thread
(`--threads madeira-polyneon`). Change the `THREADS` line at the top of the bat to
`madeira-rayon`, `floriani`, or `design` (exact design colours, no thread numbers).

Each design is fitted to its hoop with `--fit-hoop` (4x4, 5x7, 6x8, 6x10, 8x8, 8x12 or a field in
mm): the size is set so the drawing fills the field, its long side along the long side of the
hoop, 2.5 mm free on every side.

### Files for sale with a quality check (`sale_folder.bat`)

`batch/sale_folder.bat` (or `cross_batch.py FOLDER --sale`) makes the six "for sale" styles in
5 colours for the 4x4 hoop (other colours: `sale_folder.bat "D:\my svgs" 4 6`) and checks every
design: one within the limits goes into `drawing\ready\<FORMAT>\`, one that is not into
`drawing\review\<FORMAT>\`; previews stay in `drawing\preview\`. `qc.csv` in the folder lists
every design with its numbers and the reason it is in review. Limits: `--qc-stitches 13000` (the 4x4 hoop; bigger hoops get more by field area) `
--qc-colors 8 --qc-trims 20 --qc-min-stitch 0.8 --qc-max-short 10` (up to 10 stitches under the
shortest stitch are fine); `--qc` adds the check to any batch.
`--styles` keeps only some styles. The check also tests the size against the hoop, the longest
stitch, needle holes hit more than 8 times (`--qc-needle-hits`) and, for crosses, crosses off the
grid and two-colour cells; `qc.csv` has all those numbers and the readability.

`--pack` (any batch) adds one ZIP per design for buyers, in `drawing\ready\ZIP\` (or `drawing\ZIP\`
without the check): the design in every format with clean names (`006_Romeo_Balcony_4x4.pes`, the
design name inside the files), `006_Romeo_Balcony_4x4_colour_chart.pdf` (size in mm and inches,
stitches, hoop, colour order with thread numbers and stitches per colour) and
`006_Romeo_Balcony_4x4_preview.png` (drawn from the stitches, on the fabric, no text).
`--hoops auto` makes every design for 4x4, or for 5x7 when the 4x4 crosses keep less than 0.8 of
the drawing (readability).

### Regression set (`regress_folder.bat`, `batch/regress.py`)

After a change of the program, `batch/regress_folder.bat` (drag a folder of test drawings onto it)
makes the same 6 designs again (the first 6 SVGs, kept in `_regression\set.txt`), in cross-small,
12 colours, 4x4 (change the lines at the top of the bat), measures them as `qc.py` does and prints
every number next to its change against the last run, marking what got worse with `!`. The files
of every run are in `_regression\<date_time>\`, the numbers of all runs in `_regression\runs.json`.
`--converter D:\old\svg2pes.py` runs another copy of the program, to compare two versions.

`batch/sketch_folder.bat` is the same for the Sketch styles "soft tatami" and "cross-hatching"
only (`--sale --styles sketch-tatami sketch-crosshatch`); the STYLES and FABRIC lines at its top
change the styles and the fabric.

`batch/sketch_mixed_folder.bat` makes one file per design instead of those two: the style
"Sketch, small crosses and soft tatami" (`--style sketch-mixed`), where the big areas of one
colour (a teapot, a staircase, a big wash) are machine cross stitch with 1.5 mm crosses as in
"Small crosses" (`--crosshatch-cross 1.5`; 0 = cross-hatching rows instead) and the small ones (flowers, leaves,
vines) are soft tatami, in the hoops 4x4, 5x7 and 6x8. One colour always gets one look: a colour
with a big area is in crosses everywhere, also in its small pieces (the steps of a staircase cut
apart by the lines). What counts as big: a piece of one colour whose part wider than 5 % of the
design's long side (5 mm in a 4x4 hoop) covers at least 3.5 % of the design (`--crosshatch-area 3.5 --crosshatch-width 5`; shares, so every hoop splits the design
the same way). With `--crosshatch-cross 0` the rows are `--crosshatch-spacing` apart (default 1.1 mm).

### Looking through the results and deleting variants

`batch/view_results.bat` (run in the same folder, or drag the folder onto it) opens a page in the
browser with every drawing's variants as a grid of previews, filters by style, number of colours
and hoop, and a size slider. Click a preview to see it big (arrow keys go to the next one). The ×
button or the Del key deletes a variant: its files of every format and its preview are moved to
`drawing\_deleted\`, and "Undo delete" puts the last one back. The page only runs on this
computer (127.0.0.1); close the window to stop it.

The **CF** button on a preview (or "Creative Fabrica pack" in the big view) exports that variant
for Creative Fabrica: tick the hoop sizes and formats, check the thread brand (read from the
variant's file) and fabric, choose the pictures ("Like the previews here", the default: thread
lines on plain fabric as in the viewer, or "Realistic"), optionally type the product title and file name, and press "Make pack".
The drawing is converted again in the same style and number of colours to fill each hoop, as
`--cf-pack` does (embroidery files, preview picture, sewing PDF, listing text). The files are saved
in `drawing\creative_fabrica\<variant>\`; the page shows that path and "Open folder" opens it.
A variant with a pack shows "CF ✓". Deleting a variant leaves its pack where it is.

## Developer tools (not part of the site)

- `python devtools/variants_ui.py` opens a local page: pick drawings (files or a folder), tick the variants,
  add extra options, Run. Each result is a row with the preview on the left and every option used on the right.
  Results are kept in `devtools/output/<run>/` with the input's folder structure.
- `python devtools/variants.py drawing.svg` does the same from the command line and writes `index.html`.

