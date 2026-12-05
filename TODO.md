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
        times: only knot centres (5-6 hits by design, up to 9 where knots touch).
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

## 3. Open from the task queue

- [x] Cross-stitch mode (done: PR #12 and #13, `--mode cross`, `--mode cross-outline`): first version in pull request #8 (branch `cross-stitch`, `crossstitch.py`); check whether
      it is fully in main, run it with the real libraries, sew it.
- [x] Take apart the reference file (done: PR #7) with the filigree Christmas tree (stitch density, direction, how the pearls
      are built) and compare with svg2pes output. Needs the file from Elena.

## 4. Large designs in several hoopings (Elena 2026-12-03, task queue)

- [x] Split a design bigger than the hoop into parts, one PES per hooping, part count from the size
      (`--hoopings`, `hooping.py`, website option). Cross-stitch: irregular staircase seam that prefers colour
      borders, shared seam crosses ("/" in the earlier part, "\\" in the later one), a check of closing legs
      at both ends of each seam (2 at each end, no lock stitches) and a stop at the start of every later part. Other modes: rectangles with overlap and "+" marks.
- [x] Printable plan: numbered parts, order, hoop centre per part, checks.
- [ ] Elena: sew a 2 x 1 test in two hoopings and measure the real error at the seam.
- [ ] Check on the Brother: step of the design shift on the screen, small rotation possible?
- [ ] Outlines (cross-outline) are cut at the middle of the staircase with 1 mm overlap, not given whole to the
      later part; change if the seam shows.
