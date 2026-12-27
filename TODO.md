# SVG to PES to-do

Repo: ElenaKu/svg2pes. Input: an SVG from Kagu / Line Art with the layers `outlines` and `fills`.
New ideas are dictated by voice and written here; the shared priorities are in the task queue doc
(https://claude.ai/artifact/HbcVm8wQpjEbRcd1N7RvUo).

## 1. Waiting for Elena

- [ ] Sew the current files on the machine (planned 2026-12-03) and report what is wrong. Look at: fabric pulled
      together on fills, spots where the needle hits one point many times, the number of jumps between areas.
- [ ] Check `--mode handfill` (never checked on the machine or closely on screen yet).

## 2. Crewel mode: hand long-and-short like Jacobean crewel work (Elena 2026-12-03)

Goal: the look of hand embroidery where stitches of different length lie along the form and run into each other
like fur. `handfill.py --hand-style longshort` is not this yet: its rows go at ONE angle for the whole area
(`--angle`), only the stitch ends are ragged.

Reference: Fitzwilliam and Hands, "Jacobean Embroidery" (public domain),
https://www.gutenberg.org/files/18971/18971-h/18971-h.htm. Read it first and take the stitch plans from its
plates; check the list of filling patterns below against the book.

Read 2026-12-04. The text names stitches per plate but gives no spacing or lengths (the diagrams are images).
Fillings it shows: trellis with a cross in the centre (plate 17), a lattice of laid threads couched with French
knots at the crossings (plate 18 II), a diaper with a French knot in every other square (plate 3), brick stitch
(plate 10), French knot masses (plates 17, 23), long-and-short / shading stitch for large leaves and animals,
stem stitch for outlines and veins. Seeding, burden, cloud and honeycomb are NOT in this book (they are later
names); left out for now.

Mapping from the SVG:

- [x] Outlines layer: stem stitch or back stitch (the outline of flowers and leaves in this style).
- [x] Large fills: long-and-short stitch that follows the form (first version: `crewel.py`).
      - Direction field inside every shape instead of one angle: stitches run along the shape (from the base of
        a petal or leaf to its tip, along a stem), computed from the shape itself, no setting.
      - Random stitch length inside limits; rows shifted so that the ends go into each other.
      - Shade shapes that lie on a base fill become tone bands of the same area: the border between two bands
        is ragged (stitches of both colours go into each other), not a clean edge. This gives the fur effect.
      - [x] Machine limit: no stitch longer than about 10 mm (set the real limit of the Brother machine); a longer
        one is split, and no needle hole is used too many times. Done: every mode writes with a 12.1 mm limit
        (machine heads move 12.1-12.7 mm per stitch; Brother publishes no figure), crewel stitches stay
        <= 5.5 mm (+ overshoot). Stats `needle_hits_max` / `spots_hit_6plus` show needle holes used many
        times. 2026-12-06: Elena's sew test broke the thread in a knot centre and the knots looped on the
        back: knots are now double five-point stars (stitches >= 1.3 mm, no hole used twice) and every
        crewel run has a tie-in and a tie-off.
- [x] Middle-sized fills with no shade shapes: a patterned filling (`--crewel-pattern`): trellis with crosses at
      the crossings and in every other square (plate 17), lattice tied with French knots (plates 3, 18), brick
      (plate 10), seeding. Auto gives the large plain areas trellis, lattice and brick in turn, so neighbouring
      leaves get different fillings as in the plates. Burden, cloud, honeycomb: not in the book, not done.
- [x] Small areas: imitation French knots (already in `crossstitch.py`; reuse).
- [x] Preview that shows stitch direction clearly, so the result can be judged before sewing.

Status 2026-12-03: `crewel.py` (standalone command) does the direction field, long-and-short with ragged tone
borders, knots in round centres, stem-stitch outlines, at most 10 trims (Elena's limit). Still to do: read the
book (Gutenberg was down), set the real Brother stitch limit (now 6 mm max), sew a test.
Done since: `svg2pes.py --mode crewel` and the website (PR #16), trellis and seeding (2026-12-04), the book read,
lattice and brick fillings, stitch limit and needle-hole check (2026-12-04). Left: sew a test (Elena).

Rules: plain math, no AI models. A minimum of settings: the program picks the stitch type by the size and kind
of the area. Analysis and a small test on 2-3 Kagu SVGs first, judged by eye, then the full code.

## 3. Bugs found during the refactoring (2026-12-07, fixed the same day)

- [x] The same file can give a slightly different route from run to run: the outline graph has nodes
      `('s', x, y)` (split points) whose hash changes with every Python start, and some steps visit sets of
      nodes in hash order. Seen on the test drawing with `--format dst` (1 run in 6). Fix: sort those sets
      or use numeric node keys. Fixed: split nodes are `(-1.0, x, y)`; a unit test runs two hash seeds.
- [x] `--fill auto` (and charts in `--chart-style satin` / `stem`) stop with "'MultiPolygon' object has no attribute
      'exterior'" on some drawings: `fills.region_fill` -> `classify` -> `principal_angle` gets a MultiPolygon.
      Fixed: an area that falls apart is filled piece by piece, each with its own angle and stitch type.
- [x] `handfill.py` (hatch rows, `prev` undefined) and `outlines.py` build (`prev_pts` undefined): names that do
      not exist, on rarely used paths; they raise NameError if reached. Fixed: an empty outlines layer
      says "nothing to embroider"; hand-fill drops too-short runs before it starts a thread block.

## 4. Open from the task queue

- [x] Cross-stitch mode (done: PR #12 and #13, `--mode cross`, `--mode cross-outline`): first version in pull request #8 (branch `cross-stitch`, `crossstitch.py`); check whether
      it is fully in main, run it with the real libraries, sew it.
- [x] Take apart the reference file (done: PR #7) with the filigree Christmas tree (stitch density, direction, how the pearls
      are built) and compare with svg2pes output. Needs the file from Elena.
- [x] Short-stitch check is calmer (Elena 2026-12-18, "1 stitches shorter than 0.8 mm - what is bad about it?"):
      qc.py, the batch sort and the results viewer flag short stitches only when there are more than 10
      (`--qc-max-short`), and say "1 stitch", not "1 stitches".

## 5. Large picture on the small hoop: multi-hooping (Elena 2026-12-03)

Copied from the task queue doc on 2026-12-05; it was missing here. A cross-stitch picture bigger than the
4x4 inch hoop is split into blocks (for example 2 x 2), one PES file per block, and the program tells Elena in
which order to sew them and how to move the hoop. Open problem: how to re-hoop accurately.

Decisions:

- Blocks are cut strictly along cell borders, so the seam falls between crosses. Each block is smaller than the
  hoop field (margin on every side).
- The seam is an irregular staircase, not a straight line, and where possible it runs along a colour change.
- Seam crosses are shared between two blocks: the first block sews only the bottom diagonal (half cross) on its
  seam cells; after re-hooping the next block sews the top diagonal and closes those crosses. Nothing is sewn
  twice, and the closing shows at once whether the blocks match.
- Registration marks: at the end of a block the machine sews two small marks, far apart, inside the area of the
  next block (one shows the shift, the second shows the rotation). The next file starts by going to the same
  two points.
- Accuracy does not come from the hooping itself: after rough hooping the design is moved on the machine screen
  until the needle stands over the first mark. This does not fix rotation, so the weave of the fabric is lined
  up with the hoop grid template.
- The next block starts with a few closing diagonals at the top and at the bottom of the seam, sewn without lock
  stitches so the thread pulls out in one move, then the machine stops. Match: go on. No match: unpick, correct
  the position, repeat.
- Outlines (running stitch) near the seam are sewn last, over the seam, and cover it.

Status 2026-12-05: done in PR #31 (`--hoopings`, `hooping.py`, website option "Bigger than the hoop" / "Sew the
whole chart in several hoopings", ZIP with one PES per hooping and the plan). The same splitting works for the
SVG modes without crosses (rectangles with 1 mm overlap and "+" marks). The "+" marks are used for cross-stitch
only where a seam has no crosses; elsewhere the closing legs (2 at each end of the seam) are the check.

Tasks:

- [x] Split a large design into blocks along cell borders, each with a margin inside the 4x4 inch field; the
      block count is worked out from the picture size, not set by hand.
- [x] Seam builder: irregular staircase that prefers colour borders; seam cells get the bottom diagonal in the
      first block and the top diagonal in the next one, in the same thread colour.
- [x] Registration marks: two per neighbour block, sewn at the end of a block and used as the first two needle
      points of the next file, with a stop so the needle drop can be checked.
- [x] Check step at the start of every next block: a few closing diagonals at both ends of the seam, no lock
      stitches, then a stop.
- [x] Sewing order inside a block so that the seam diagonals of the next colour passes are not sewn before the
      check is passed.
- [x] Hooping guide for each design: picture of the whole piece with numbered blocks, sewing order, where the
      hoop centre goes for each block, where the marks are, the check step and what to do when the crosses do
      not close.
- [ ] Check on Elena's Brother model: step of the design shift on the screen and whether it can rotate the
      design by small angles.
- [ ] Test: a 2 x 1 picture sewn in two hoopings to measure the real error at the seam.
- [x] Fabric tension differs between hoopings (Elena's concern): the hooping guide should tell the user to fuse
      one piece of iron-on stabilizer to the whole fabric before the first block. Elena is still looking for a
      good fusible stabilizer for cotton.
- [ ] Outlines (cross-outline) are cut at the middle of the staircase with 1 mm overlap, not given whole to the
      later part; change if the seam shows.

Alternative (Elena 2026-12-06): separate squares, each on its own fabric, sewn together by hand. Done:
`--tiles` (`tiles.py`): equal squares, straight cuts between crosses, stitched label + cut line + seam line in
the last thread, assembly plan, ZIP on the website.

- [ ] Elena sews a 2 x 2 test and says whether the 7 mm allowance and the guide in the darkest thread suit her.

## 5. Paid launch (dictated 2026-12-07, prices are a draft)

Goal: on sale before New Year 2027, sold separately from Line Art and Pattern Composer. Full plan with all three
apps: https://claude.ai/artifact/HbcVm8wQpjEbRcd1N7RvUo

- [ ] Prices to confirm with Elena: file packs (for example 50 files for $10), $6 per month, and a one-time
      $39 lifetime option with a daily cap of about 100 files. Free trial: not decided.
- [ ] The paid site computes on the server only. The free browser version on GitHub Pages
      (https://elenaku.github.io/svg2pes/, Pyodide, described in DEPLOY.md) stays online for now: Elena is
      still developing and testing there and calls the app very raw (decided 2026-12-07). She removes it
      before the paid launch; until then the converter runs for everyone without payment.
- [ ] Hosting: Elena thinks the decision was Hugging Face. To check: a free Space sleeps when idle, and the
      Space must be private so the code is not public. No GPU is needed.
- [ ] Stripe, preferably Managed Payments; own Stripe product and payment link. Elena applies for the account.
- [ ] How the site recognises a paying user: license key by email or sign-in by email.
- [ ] Server-side access check and usage counters (pack balance, daily cap for the lifetime option).

## 6. Cross-stitch files for sale: audit of `ready/` (58 designs, cross-small, 12 colours, 4x4; Elena 2026-12-12, again 2026-12-17)

Measured with `qc.py` on 6 rose drawings (`batch/regress.py`, cross-small, 12 colours, merge, 4x4).

P0 - blocks selling
- [x] One grid per design: all colours share one grid (PR #91, #126). `qc.py` measures it: 0.0% of the crosses
      off the grid (the old `ready/` files with overlap 0.2 / spread 0.3: 85-90%).
- [x] One colour per cell: two-colour cells came from `--shades blend`; with `merge` (the batch default) 0.0%.
      `qc.py` counts cells with whole crosses of two threads (travel along the arms under a later colour is not
      counted). Needle hits: 7-9 per hole (limit 8; light 2-pass crosses share their corner holes, 4 crosses x 2).
- [x] Background skip: `--cross-background auto` (PR #91), dark fabric keeps white (`--fabric dark`).
- [x] Short travel stitches: none under 0.5 mm except tie-in / tie-off (`--cross-min-stitch 0.5`, PR #91);
      shortest in the middle of a run 0.78 mm.

P1 - quality
- [x] Readability score (stats, command line, `qc.csv`); `--hoops auto` in the batch (5x7 under 0.8).
- [x] Colour reduction: `--cross-merge-de 5`, `--cross-min-colour 15`, `--cross-min-island 4` on by default
      (a speck goes, a piece of a thin line takes the line's colour instead of breaking it).
- [x] Stitch order: greedy order for more than 6 colours, kept when it needs fewer trims than light to dark.
      Trims were 19-36 with 12 colours at 1.5 mm: the crosses of many colours lie in many separate pieces.
      Now the trim loop also hides travel up to 80 mm and sews the cheapest pieces (small, colour almost the
      same as next to it) in the neighbour colour: 8-17 trims on the 6 regression roses (QC limit 20).
- [ ] Elena's hard limit of 10 trims is still not reached on every rose at 12 colours (018, 047, 065: 14-17);
      8 colours or bigger crosses get there.
- [x] Listing preview: `--preview-plain`, and the preview in the buyer ZIP (drawn from the stitches, on the fabric).

P2 - buyer package
- [x] Real threads: `--threads` Madeira (default in the batch), Floriani, Brother, Isacord, DMC.
- [x] Colour chart PDF per design (in the ZIP): size mm / inch, stitches, hoop, colour order, thread numbers,
      stitches per colour.
- [x] Design name in the files (DST label, PES name) from the file name without seed / variant tags; clean names
      in the ZIP.
- [x] ZIP per design: `cross_batch.py --pack` (`sale_folder.bat` has it on).

P3 - validation
- [x] QA report after every export: `qc.py` / `qc.csv` (size vs hoop, stitches, colours, trims, min / max stitch,
      off-grid crosses, two-colour cells, needle hits, readability); FAIL files go to `review/`.
- [x] Regression set: `batch/regress.py` / `regress_folder.bat` (6 designs, numbers compared with the last run).
- [ ] Physical test (Elena): 2-3 designs on Aida 14 and on cotton with stabiliser; thread breaks, puckering,
      photos for the listing.
- [x] 6x8 hoop in the batch bats (Elena 2026-12-18): `6x8` was not a known hoop, so `--fit-hoop 6x8` read it as a
      6 x 8 mm field and every design failed. Now 6x8 = 150 x 200 mm field (hooping.py, qc.py, site CF pack, viewer);
      `cross_batch.py` checks the hoops once before the run and stops with a clear message for an unknown one.
- [x] Stitch limit of the sale check grows with the hoop field area (Elena 2026-12-18): 13000 in 4x4, 30400 in
      5x7, 39000 in 6x8 (`qc.stitch_limit`, used by the batch check, `qc.py --hoop` and the viewer).
- [x] Batch out of memory (Elena 2026-12-18, 16 sketch conversions at once in 5x7 / 6x8): `--jobs 0` now runs no
      more conversions than the free memory holds (about 1.2 GB each in 4x4, more in bigger hoops), and a design
      that still runs out of memory is made again at the end, one at a time.
- [x] Sale check: sketch cross-hatching was taken for crosses (diagonal stitches) and sent to review as "off the
      grid"; the cross grid check is now only for cross styles.
- [x] One Sketch file with both fills (Elena 2026-12-18): style `sketch-mixed` "Sketch, small crosses and soft
      tatami" (`--crosshatch-area`, `--crosshatch-cross 1.5`): colours with a big area in 1.5 mm machine crosses (all their pieces: one colour, one look), the others soft tatami;
      `batch/sketch_mixed_folder.bat` makes it for a folder (4x4 5x7 6x8, light and dark fabric).
- [ ] Elena: sew one `sketch-mixed` file and say whether the split between big and small areas is right
      (default 3.5 % of the design with a part 5 % wide).

## Site name: Embry Stitch (Elena 2026-12-27)

- [x] The site is called "Embry Stitch" ("turn pictures into embroidery"): header, page title, search description,
      share picture, stitch legend, README. The address and the repository name stay `svg2pes` for now.
- [ ] Elena: check trademarks (https://tmsearch.uspto.gov/), then buy embrystitch.com.
- [ ] After the domain is bought: connect it to GitHub Pages; change `SITE_URL`, canonical and share links, sitemap,
      Search Console.
