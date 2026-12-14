"""
jacobean.py - "a la Jacobean": every part of the design in its own stitch.

Also available as `svg2pes.py --mode jacobean` and on the website.

In Jacobean crewel work every leaf, petal and scroll is worked in a different
filling: laid trellis, seeding, brick, fishbone, French knots, long-and-short,
chevrons, satin... and no two neighbouring parts share one. This mode does the
same with an SVG that has a `fills` layer (and usually an `outlines` layer):

  sectors        the drawing is cut into parts: the areas the outlines enclose,
                 split again where a large area holds big pieces of different
                 colours. Specks and thin shading streaks join the part around them.
  stitch choice  every part gets a filling that suits its size and shape (open
                 grids only where there is room, satin only where it is narrow,
                 fishbone on long leaf-like parts, knots on small round ones), and
                 parts that touch (also across an outline) never get the same
                 one: graph colouring, largest parts first, the filling used least
                 so far wins, so the whole catalogue shows up.
  colours        each part keeps the thread colour of its fills (similar shades
                 merged into --jacobean-colors threads); colours are sewn light
                 to dark, all parts of one colour in one go.
  outlines       on top: the outlines layer, by default with its bold lines filled
                 in satin (--jacobean-outline satin), or in stem stitch, or not at all.
  few trims      travel between parts runs under the outlines sewn last and under
                 parts that are covered later; at most 3 mm may show on open fillings.

The fillings (STITCHES):
  long-and-short  crewel rows along the form (crewel.py)
  satin           dense satin across a narrow part, with underlay
  stem-rows       rows of stem stitch 1.1 mm apart along the form
  knots           French knots packed 2 mm apart (round centres, berries)
  dots            French knots 3.2 mm apart, fabric showing (spotted parts)
  seeding         pairs of short stitches at random angles
  brick           small satin blocks in staggered rows
  trellis         diagonal laid grid tied with small crosses
  lattice         the grid tied with French knots
  triangles       three families of laid lines: a net of triangles
  laid            close laid lines, couched down by a sparse grid across them
  fishbone        V-shaped stitches from the edges to the middle vein
  chevron         rows of zigzag along the part
  waves           rows of wavy lines
  contour         rows of running stitch following the edge inwards

    python jacobean.py flower.svg                      # -> flower_jacobean.pes + previews
    python svg2pes.py flower.svg --mode jacobean --seed 3     # another choice of fillings
    python svg2pes.py flower.svg --mode jacobean --jacobean-stitches satin,knots,trellis,brick

Writes <out>_preview.png (thread look) and <out>_stitches.png (which filling went
where). Pure Python (numpy / scipy / scikit-image / opencv-headless / shapely /
pyembroidery). Plain geometry, no AI models.
"""
import argparse
import math
import os
import time

import numpy as np
from scipy import ndimage as ndi

import pyembroidery as pe

import common
import crewel
import handfill
import layers
import outlines
import pesio
import raster
import styles
import svg2pes

PPMM = 8                 # px per mm of the work rasters
MIN_SECTOR = 20.0        # mm2: smaller pieces join the part around them
MIN_SECTOR_PAINTED = 40.0   # the same for drawings without outlines (shading confetti)
SPLIT_FROM = 150.0       # mm2: an enclosed area this large is split by colour ...
SPLIT_PIECE = 60.0       # ... into its colour pieces of at least this many mm2
TOUCH = 2.5              # mm: parts closer than this (an outline between them) are neighbours

# name: (kind, min width mm, max width mm, min area mm2, max area mm2, min elongation, label)
# kind 'cover' hides travel under it; 'open' shows the fabric (travel would show).
# Sparse line patterns (nets, laid threads, waves, contour rows) need room: in a narrow or
# small part a few loose lines are all that fits, so it gets a denser filling instead
STITCHES = {
    'long-and-short': ('cover', 1.5, 1e9, 0, 1e9, 0, 'long-and-short'),
    'satin': ('cover', 1.0, 6.5, 0, 1e9, 0, 'satin'),
    'stem-rows': ('cover', 1.8, 1e9, 0, 1e9, 0, 'rows of stem stitch'),
    'knots': ('open', 2.0, 1e9, 0, 40, 0, 'French knots'),     # and only round, solid parts (fits)
    'dots': ('open', 4.0, 1e9, 20, 1e9, 0, 'scattered knots'),
    'seeding': ('open', 4.0, 1e9, 20, 1e9, 0, 'seeding'),
    'brick': ('open', 5.0, 1e9, 35, 1e9, 0, 'brick'),
    'trellis': ('open', 10.0, 1e9, 200, 1e9, 0, 'trellis'),
    'lattice': ('open', 10.0, 1e9, 200, 1e9, 0, 'lattice with knots'),
    'triangles': ('open', 10.0, 1e9, 200, 1e9, 0, 'triangle net'),
    'laid': ('open', 9.0, 1e9, 150, 1e9, 0, 'laid and couched'),
    'fishbone': ('open', 4.0, 1e9, 30, 1e9, 1.5, 'fishbone'),
    'chevron': ('open', 7.5, 1e9, 80, 1e9, 0, 'chevron'),
    'waves': ('open', 9.0, 1e9, 150, 1e9, 0, 'waves'),
    'contour': ('open', 9.0, 1e9, 150, 1e9, 0, 'contour rows'),
}
OUTLINES = ('satin', 'stem', 'filigree', 'none')
BY = ('colour', 'part')
MAX_VISIBLE_TRAVEL = 3.0

OPTION_DESTS = ('jacobean_colors', 'jacobean_by', 'jacobean_stitches', 'jacobean_outline')
SHARED_DESTS = ('fills_layer', 'layer', 'seed', 'outline_color')


def add_arguments(ap):
    g = ap.add_argument_group('a la Jacobean mode (--mode jacobean)')
    g.add_argument('--jacobean-colors', type=int, default=6,
                   help='number of fill thread colours in Jacobean mode (default 6)')
    g.add_argument('--jacobean-stitches', default='all',
                   help='fillings to use, comma separated, from: ' + ', '.join(STITCHES) +
                        '; all = every one (default). Neighbouring parts always get different ones; '
                        '--seed gives another choice')
    g.add_argument('--jacobean-by', choices=BY, default='colour',
                   help='colour = every area of one thread colour gets the same filling, each colour a '
                        'different one (default); part = every part of the drawing its own filling, '
                        'neighbouring parts different')
    g.add_argument('--jacobean-outline', choices=OUTLINES, default='satin',
                   help='Jacobean mode, the outlines layer on top: satin = bold lines filled with satin, thin '
                        'ones as running stitch (default); stem = stem stitch along the lines; filigree = tapered filigree satin (swells mid-line, sharp points); none = not sewn')
    return ap


def parse_stitches(spec):
    """--jacobean-stitches -> list of names (ValueError on unknown ones)"""
    spec = (spec or 'all').strip().lower()
    if spec in ('', 'all'):
        return list(STITCHES)
    names = [s.strip() for s in spec.replace(';', ',').split(',') if s.strip()]
    bad = [s for s in names if s not in STITCHES]
    if bad:
        raise ValueError(f'unknown Jacobean filling(s): {", ".join(bad)}; choose from {", ".join(STITCHES)}')
    return names


# ----------------------------------------------------------------------------
# 1. sectors
# ----------------------------------------------------------------------------
def _split_concave(r, ppmm, min_area=250.0, max_solid=0.75, h=1.2, min_piece=MIN_SECTOR):
    """a large, strongly concave area (several petals meeting where the outlines stop
    short) cut at its narrow necks: watershed of the distance to its edge, seeded by
    the clearly separate widest spots. Returns a label map of r (1..k)"""
    from skimage.morphology import convex_hull_image, h_maxima
    from skimage.segmentation import watershed
    a = r.sum() / ppmm ** 2
    if a < min_area or r.sum() / max(1, convex_hull_image(r).sum()) > max_solid:
        return r.astype(np.int32)
    dist = ndi.distance_transform_edt(r)
    pk, k = ndi.label(h_maxima(ndi.gaussian_filter(dist, 0.5 * ppmm), h * ppmm) & r)
    if k < 2:
        return r.astype(np.int32)
    ws = watershed(-dist, pk, mask=r)
    ids, cnt = np.unique(ws[ws > 0], return_counts=True)
    if (cnt / ppmm ** 2 < min_piece).all():
        return r.astype(np.int32)
    return ws


def painted_ink(ink, cl, palette, ppmm, r=1.0, max_l=30.0):
    """the wide parts of the ink (more than 2r mm across) where the fills layer has a dark
    colour of its own: dark areas of the drawing, not outlines"""
    if not ink.any():
        return np.zeros(ink.shape, bool)
    import cv2
    k = max(1, int(round(r * ppmm)))
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1))
    wide = cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_OPEN, ker) > 0
    dark = [c for c in range(len(palette)) if common.rgb_to_lab(np.array([palette[c]], float))[0][0] < max_l]
    if not dark:
        return np.zeros(ink.shape, bool)
    return wide & np.isin(cl, dark)


def spots(ink, ppmm, max_area=60.0, max_elong=3.0, min_solid=0.6):
    """the compact blobs of the ink (leopard spots, dots), not its lines"""
    from skimage.measure import regionprops
    lab, n = ndi.label(ink)
    out = np.zeros(ink.shape, bool)
    for rp in regionprops(lab):
        a = rp.area / ppmm ** 2
        if a > max_area or rp.solidity < min_solid:
            continue
        ev = rp.inertia_tensor_eigvals
        if ev[1] <= 0 or math.sqrt(ev[0] / ev[1]) > max_elong:
            continue
        sl = rp.slice
        out[sl] |= lab[sl] == rp.label
    return out


def extend_ends(ink, free, ppmm, reach=10.0, back=2.5):
    """walls: the ink plus its loose line ends drawn on along their direction until they
    meet other ink or leave the coloured area (at most `reach` mm), so that petals whose
    dividing line stops short of the centre become parts of their own"""
    from skimage.morphology import skeletonize
    sk = skeletonize(ink)
    nbr = ndi.convolve(sk.astype(np.uint8), np.ones((3, 3), np.uint8), mode='constant') - 1
    ends = np.argwhere(sk & (nbr == 1))
    walls = ink.copy()
    H, W = ink.shape
    lab, _ = ndi.label(sk, np.ones((3, 3)))
    nb_back = max(3, int(back * ppmm))
    for y, x in ends:
        # walk back along the skeleton to get the line direction at its end
        path = [(y, x)]; seen = {(y, x)}
        cy_, cx_ = y, x
        for _ in range(nb_back):
            nxt = None
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    q = (cy_ + dy, cx_ + dx)
                    if q not in seen and 0 <= q[0] < H and 0 <= q[1] < W and sk[q]:
                        nxt = q
            if nxt is None:
                break
            seen.add(nxt); path.append(nxt); cy_, cx_ = nxt
        if len(path) < nb_back // 2:
            continue                    # a speck or short dash: no direction
        dv = np.array(path[0], float) - np.array(path[-1], float)
        dv /= np.hypot(*dv) + 1e-9
        own = lab[y, x]
        pts = []
        hit = False
        for t in np.arange(1.0, reach * ppmm, 0.7):
            qy, qx = int(round(y + dv[0] * t)), int(round(x + dv[1] * t))
            if not (0 <= qy < H and 0 <= qx < W) or not free[qy, qx] and not ink[qy, qx]:
                hit = t > 0.8 * ppmm and not (0 <= qy < H and 0 <= qx < W) is False
                hit = True
                break
            if ink[qy, qx] and t > 0.6 * ppmm and lab[qy, qx] != own or (ink[qy, qx] and t > 3 * ppmm):
                hit = True
                break
            pts.append((qy, qx))
        if hit and pts:
            for qy, qx in pts:
                walls[max(0, qy - 1):qy + 1, max(0, qx - 1):qx + 1] = True
    return walls


def sectors(cl, ink, ppmm, min_sector=MIN_SECTOR, split_from=SPLIT_FROM, split_piece=SPLIT_PIECE, across=False):
    """label map of the parts (0 = none). An area enclosed by the outlines is one part
    (small gaps in the outlines are closed first; a large concave area is cut at its
    necks); when it is large, its colour pieces of at least split_piece mm2 become parts
    of their own. Smaller pieces join the neighbouring part they share most border with.
    Thin slivers of colour outside the outlines are left out."""
    import cv2
    r_ = max(1, int(round(0.6 * ppmm)))
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r_ + 1, 2 * r_ + 1))
    lines_ink = ink & ~spots(ink, ppmm)      # spots and dots lie inside a part, they do not divide it
    walls = cv2.morphologyEx(np.pad(lines_ink.astype(np.uint8), r_), cv2.MORPH_CLOSE, ker)[r_:-r_, r_:-r_] > 0
    if ink.any():
        walls = extend_ends(walls, (cl >= 0) & ~walls, ppmm)
    walls |= ink & ~lines_ink & (cl < 0)      # spot holes stay holes (when the colours do not reach under)
    inside = (cl >= 0) & ~walls
    reg, n = ndi.label(inside)
    sec = np.zeros(cl.shape, np.int32)
    nxt = 1
    for ri, sl in enumerate(ndi.find_objects(reg), 1):
        r = reg[sl] == ri
        parts = _split_concave(r, ppmm)
        sub = np.zeros(r.shape, np.int32)
        c = cl[sl]
        for pi in range(1, parts.max() + 1):
            pm = parts == pi
            if not pm.any():
                continue
            big = np.zeros(pm.shape, np.int32)
            if pm.sum() / ppmm ** 2 >= split_from:
                for col in np.unique(c[pm]):
                    lab, k = ndi.label(pm & (c == col))
                    if k == 0:
                        continue
                    sizes = np.bincount(lab.ravel())[1:] / ppmm ** 2
                    for j in np.flatnonzero(sizes >= split_piece):
                        big[lab == j + 1] = nxt; nxt += 1
            if big.any():
                # smaller colour pieces (shading, streaks) go to the nearest big piece
                _, (iy, ix) = ndi.distance_transform_edt(big == 0, return_indices=True)
                big = np.where(pm, big[iy, ix], 0)
                sub[pm] = big[pm]
            else:
                sub[pm] = nxt; nxt += 1
        sec[sl][r] = sub[r]
    sec[ink] = 0                               # nothing is sewn under the ink: the outlines cover it
    # merge small pieces into the neighbour (same enclosed area) with the longest shared border
    for _ in range(4):
        ids, cnt = np.unique(sec[sec > 0], return_counts=True)
        small = [(c, i) for i, c in zip(ids, cnt) if c < min_sector * ppmm ** 2]
        if not small:
            break
        changed = False
        for _, i in sorted(small):
            m = sec == i
            if not m.any():
                continue
            ring = ndi.binary_dilation(m, iterations=2) & ~m
            nb = sec[ring & (reg == reg[m].max())]
            nb = nb[(nb > 0) & (nb != i)]
            if len(nb):
                sec[m] = np.bincount(nb).argmax(); changed = True
        if not changed:
            break
    # colour left between the closed walls goes to the nearest part
    left = (cl >= 0) & ~ink & (sec == 0)
    if left.any():
        dist, (iy, ix) = ndi.distance_transform_edt(sec == 0, return_indices=True)
        take = left & (dist <= 1.5 * ppmm)
        sec[take] = sec[iy[take], ix[take]]
    # still small (a piece boxed in by short dark strokes): joins the neighbour across the
    # stroke it shares most border with, so the parts are shapes, not confetti
    reach = max(2, int(round(1.8 * ppmm)))
    for _ in range(3 if across else 0):
        ids, cnt = np.unique(sec[sec > 0], return_counts=True)
        small = sorted((c, i) for i, c in zip(ids, cnt) if c < min_sector * ppmm ** 2)
        if not small:
            break
        objs = ndi.find_objects(sec)
        changed = False
        for _, i in small:
            sl = objs[i - 1]
            if sl is None:
                continue
            sl2 = tuple(slice(max(0, a.start - reach), a.stop + reach) for a in sl)
            m = sec[sl2] == i
            if not m.any():
                continue
            ring = ndi.binary_dilation(m, iterations=reach) & ~m
            nb = sec[sl2][ring]
            nb = nb[(nb > 0) & (nb != i)]
            if len(nb):
                tgt = np.bincount(nb).argmax()
                sec[sl2][m] = tgt; changed = True
                t = objs[tgt - 1]
                objs[tgt - 1] = tuple(slice(min(a.start, b.start), max(a.stop, b.stop)) for a, b in zip(t, sl)) if t else sl
        if not changed:
            break
    # thin slivers along the outside of the outlines: not a part of the design
    outside = ndi.binary_dilation(cl < 0, iterations=2) & ~ndi.binary_dilation(ink, iterations=2)
    for i in np.unique(sec[sec > 0]):
        m = sec == i
        w = 2 * ndi.distance_transform_edt(np.pad(m, 1)).max() / ppmm
        if w > 2.0:
            continue
        ring = ndi.binary_dilation(m, iterations=2) & ~m
        if (outside[ring]).mean() > 0.3:
            sec[m] = 0
    # renumber 1..n
    ids = np.unique(sec[sec > 0])
    lut = np.zeros(sec.max() + 1, np.int32); lut[ids] = np.arange(1, len(ids) + 1)
    return lut[sec]


def neighbours(sec, ppmm, touch=TOUCH):
    """{part: set of parts} that touch, also across an outline up to `touch` mm wide"""
    dist, (iy, ix) = ndi.distance_transform_edt(sec == 0, return_indices=True)
    near = np.where(dist <= touch / 2 * ppmm, sec[iy, ix], 0)
    nb = {int(i): set() for i in np.unique(sec[sec > 0])}
    for a, b in ((near[:, :-1], near[:, 1:]), (near[:-1, :], near[1:, :])):
        d = (a != b) & (a > 0) & (b > 0)
        for p, q in set(zip(a[d].tolist(), b[d].tolist())):
            nb[p].add(q); nb[q].add(p)
    return nb


def features(m, ppmm):
    """area mm2, width mm (twice the largest inscribed radius), width with the spots inside
    the part filled in (how long a satin stitch across it gets), elongation"""
    a = m.sum() / ppmm ** 2
    w = 2 * ndi.distance_transform_edt(np.pad(m, 1)).max() / ppmm
    wf = 2 * ndi.distance_transform_edt(np.pad(ndi.binary_fill_holes(m), 1)).max() / ppmm
    ys, xs = np.nonzero(m)
    if len(xs) < 3:
        return a, w, wf, 1.0
    ev = np.linalg.eigvalsh(np.cov(np.vstack([xs, ys])) + 1e-9)
    return a, w, wf, math.sqrt(ev[1] / max(ev[0], 1e-9))


def fits(name, a, w, wf, e):
    _, wmin, wmax, amin, amax, emin, _ = STITCHES[name]
    if name == 'knots' and (e > 1.8 or a > 0.0 and w * w < 0.4 * a):    # round parts only
        return False
    return wmin <= w and wf <= wmax and amin <= a <= amax and e >= emin


def assign(sec, nb, allowed, rng, ppmm):
    """{part: filling}: neighbours always differ (when any allowed filling fits);
    largest parts first, the filling used least so far wins"""
    feats = {i: features(sec == i, ppmm) for i in nb}
    used = {s: 0 for s in allowed}
    out = {}
    jitter = {s: rng.uniform(0, 0.5) for s in allowed}
    for i in sorted(nb, key=lambda i: -feats[i][0]):
        a, w, wf, e = feats[i]
        taken = {out[j] for j in nb[i] if j in out}
        cand = [s for s in allowed if fits(s, a, w, wf, e) and s not in taken]
        if not cand:          # nothing fits and differs: something that differs, then anything
            cand = [s for s in allowed if s not in taken] or list(allowed)
            fall = [s for s in ('satin', 'long-and-short', 'knots') if s in cand and fits(s, a, w, wf, e)]
            cand = fall or [s for s in ('satin', 'long-and-short') if s in cand] or cand
        out[i] = min(cand, key=lambda s: used[s] + jitter[s])
        used[out[i]] += 1
    return out, feats


def part_colours(sec, cl):
    """{part: its main thread colour}"""
    out = {}
    for i, sl in enumerate(ndi.find_objects(sec), 1):
        if sl is None:
            continue
        v = cl[sl][sec[sl] == i]; v = v[v >= 0]
        out[i] = int(np.bincount(v).argmax()) if len(v) else 0
    return out


def assign_by_colour(sec, nb, cl, allowed, rng, ppmm):
    """{part: filling} with one filling per thread colour: every part of a colour gets the
    colour's filling, colours get different ones (while there are enough). A colour takes
    the filling that fits most of its area (open, decorative fillings preferred); largest
    colours choose first. Returns (choice, feats, {colour: filling})"""
    feats = {i: features(sec == i, ppmm) for i in nb}
    pcol = part_colours(sec, cl)
    cols = sorted(set(pcol.values()), key=lambda c: -sum(feats[i][0] for i in nb if pcol[i] == c))
    touch = {c: set() for c in cols}
    for i in nb:
        for j in nb[i]:
            if pcol[i] != pcol[j]:
                touch[pcol[i]].add(pcol[j])
    jitter = {s: rng.uniform(0, 0.15) for s in allowed}
    used, by_col = {s: 0 for s in allowed}, {}
    for c in cols:
        parts = [i for i in nb if pcol[i] == c]
        total = sum(feats[i][0] for i in parts) or 1.0
        near = {by_col[d] for d in touch[c] if d in by_col}
        fresh = [s for s in allowed if used[s] == 0 and s not in near]
        cand = fresh or [s for s in allowed if s not in near] or list(allowed)

        def score(s):
            share = sum(feats[i][0] for i in parts if fits(s, *feats[i])) / total
            # an open filling only when most of the colour has room for it: a colour of thin
            # streaks and leaves gets a covering stitch instead, the same on all its pieces
            bonus = 0.3 if STITCHES[s][0] == 'open' and share >= 0.6 else 0.0
            return share + bonus + jitter[s] - 0.5 * used[s]
        best = max(cand, key=score)
        if score(best) - jitter[best] + 0.5 * used[best] < 0.3:
            # nothing new fits this colour: a filling already in use that fits it, if no
            # touching colour has it
            again = [s for s in allowed if used[s] and s not in near]
            if again and max(score(s) + 0.5 * used[s] for s in again) >= 0.6:
                best = max(again, key=lambda s: score(s) + 0.5 * used[s])
        by_col[c] = best
        used[by_col[c]] += 1
    return {i: by_col[pcol[i]] for i in nb}, feats, by_col


# ----------------------------------------------------------------------------
# 2. the fillings: each returns (lines, tops) as lists of needle-point lists (mm);
#    tops are sewn after all lines of the colour (ties over laid threads)
# ----------------------------------------------------------------------------
def _axis(m, ppmm):
    ys, xs = np.nonzero(m)
    if len(xs) < 3:
        ys, xs = np.array([0, 0, 1]), np.array([0, 1, 0])
    P = (np.column_stack([xs, ys]) + 0.5) / ppmm
    c0 = P.mean(0)
    _, V = np.linalg.eigh(np.cov((P - c0).T) + 1e-9 * np.eye(2))
    d = V[:, 1]
    return c0, d, np.array([-d[1], d[0]]), P


def _clip(pts, m, ppmm, min_len=1.2):
    """pieces of the dense polyline pts (N,2 mm) that lie inside mask m"""
    H, W = m.shape
    pts = np.asarray(pts, float)
    j = (pts[:, 0] * ppmm).astype(int); i = (pts[:, 1] * ppmm).astype(int)
    ok = (i >= 0) & (i < H) & (j >= 0) & (j < W)
    ok[ok] = m[i[ok], j[ok]]
    rr = np.diff(np.concatenate([[0], ok.astype(np.int8), [0]]))
    out = []
    for s, e in zip(np.flatnonzero(rr == 1), np.flatnonzero(rr == -1)):
        q = pts[s:e]
        if len(q) >= 2 and np.hypot(*np.diff(q, axis=0).T).sum() >= min_len:
            out.append(q)
    return out


def _needles(q, step, keep_corners=False):
    """needle points along polyline q, stitches about `step` mm (even split);
    keep_corners: every vertex of q is a needle point too"""
    q = np.asarray(q, float)
    if keep_corners:
        out = [q[0]]
        for a, b in zip(q[:-1], q[1:]):
            L = float(np.hypot(*(b - a)))
            k = max(1, int(math.ceil(L / step)))
            out += [a + (b - a) * t for t in np.linspace(0, 1, k + 1)[1:]]
        return [tuple(p) for p in out]
    seg = np.hypot(*np.diff(q, axis=0).T)
    s = np.concatenate([[0], np.cumsum(seg)])
    k = max(1, int(round(s[-1] / step)))
    t = np.linspace(0, s[-1], k + 1)
    return [(float(np.interp(v, s, q[:, 0])), float(np.interp(v, s, q[:, 1]))) for v in t]


def _erode(m, ppmm, mm):
    e = ndi.binary_erosion(m, iterations=max(1, int(round(mm * ppmm))))
    return e if e.any() else m


def _straight(m, ppmm, rng, angle, spacing, step, v0=None):
    return [_needles(np.array([A, B]), step) for A, B in crewel._lines_in(m, ppmm, angle, spacing, rng, v0=v0)]


def st_long_and_short(m, ctx):
    F, ppmm, rng = ctx['F'], ctx['ppmm'], ctx['rng']
    lines = crewel.streamlines(m, m | ctx['ink'], F, ppmm, rng)
    return [[tuple(q) for q in crewel.cut(P, rng)] for P in lines], []


def st_stem_rows(m, ctx):
    F, ppmm, rng = ctx['F'], ctx['ppmm'], ctx['rng']
    e = _erode(m, ppmm, 0.3)
    lines = crewel.streamlines(e, e, F, ppmm, rng, d_sep=1.1, overshoot=0.0)
    out = []
    for P in lines:
        if np.hypot(*np.diff(P, axis=0).T).sum() >= 2.0:
            out.append([tuple(P[0])] + [tuple(q) for q in styles.stem(P, step=2.2, twist=0.25)])
    return out, []


def st_satin(m, ctx):
    import fills
    import lace
    out = []
    for poly in lace.mask_polygons(m, ctx['ppmm'], simplify=0.1, min_area=0.8):
        entry = np.array(poly.exterior.coords[0])
        # satin across the part; a part too wide for satin stitches gets tatami
        pts, _ = fills.region_fill(poly, entry, mode='auto', satin_max=7.0, density=0.4,
                                   pull_comp=0.15, underlay=poly.area > 6)
        if len(pts) > 1:
            out.append([(x, y) for x, y, _k in pts])
    return out, []


def st_knots(m, ctx, spacing=crewel.KNOT_SPACING):
    return [list(k) for k in crewel.knots(m, ctx['ppmm'], ctx['rng'], spacing=spacing)], []


def st_dots(m, ctx):
    return st_knots(m, ctx, spacing=3.2)


def st_seeding(m, ctx):
    return crewel.seeding(m, ctx['ppmm'], ctx['rng'], spacing=2.0), []


def st_brick(m, ctx):
    return crewel.brick(m, ctx['ppmm'], ctx['rng']), []


def st_trellis(m, ctx):
    laid, ties = crewel.trellis(m, ctx['ppmm'], ctx['rng'])
    return laid, ties


def st_lattice(m, ctx):
    laid, tops = crewel.lattice(m, ctx['ppmm'], ctx['rng'])
    return laid, tops


def st_triangles(m, ctx, spacing=3.4):
    ppmm, rng = ctx['ppmm'], ctx['rng']
    e = _erode(m, ppmm, 0.35)
    c0, d, n, _ = _axis(e, ppmm)
    base = math.degrees(math.atan2(d[1], d[0]))
    o = c0 + rng.uniform(0, spacing, 2)
    out = []
    for k in range(3):
        ang = base + 60 * k
        a = math.radians(ang)
        nn = np.array([-math.sin(a), math.cos(a)])
        out += _straight(e, ppmm, rng, ang, spacing, 4.0, v0=float(o @ nn))   # all families meet at o
    return out, []


def st_laid(m, ctx):
    """laid work: close parallel threads across the part, couched by a sparse grid on top"""
    ppmm, rng = ctx['ppmm'], ctx['rng']
    e = _erode(m, ppmm, 0.3)
    c0, d, n, _ = _axis(e, ppmm)
    base = math.degrees(math.atan2(d[1], d[0])) + 45 + rng.uniform(-10, 10)
    laid = _straight(e, ppmm, rng, base, 0.8, 4.5)
    tops = _straight(_erode(e, ppmm, 0.4), ppmm, rng, base + 90, 3.5, 2.5)
    return laid, tops


def st_fishbone(m, ctx, pitch=1.4, rise=1.8):
    """open fishbone: V stitches from both edges to the middle vein along the long axis"""
    ppmm = ctx['ppmm']
    e = _erode(m, ppmm, 0.3)
    c0, d, n, P = _axis(e, ppmm)
    u = (P - c0) @ d; v = (P - c0) @ n
    span = float(np.abs(v).max()) + 1.0
    out = []
    for uu in np.arange(u.min() + 0.5, u.max() - 0.3, pitch):
        apex = c0 + d * (uu + rise)
        for side in (-1, 1):
            far = c0 + d * uu + n * side * span
            dense = np.array([far + (apex - far) * t for t in np.linspace(0, 1, int(span * ppmm * 2) + 2)])
            for q in _clip(dense, e, ppmm, 1.0):
                out.append(_needles(q, 3.5))
    # the vein down the middle, sewn on top
    vein = np.array([c0 + d * t for t in np.linspace(u.min() - 1, u.max() + 1, int((np.ptp(u) + 2) * ppmm))])
    tops = [_needles(q, 2.0) for q in _clip(vein, e, ppmm, 2.0)]
    return out, tops


def st_chevron(m, ctx, row=2.6, amp=1.0, period=3.2):
    ppmm, rng = ctx['ppmm'], ctx['rng']
    e = _erode(m, ppmm, 0.35)
    c0, d, n, P = _axis(e, ppmm)
    u = (P - c0) @ d; v = (P - c0) @ n
    out = []
    ph = rng.uniform(0, period)
    for vv in np.arange(v.min() + rng.uniform(0.3, 1.0) * row / 2, v.max(), row):
        us = np.arange(u.min() - period + ph % period, u.max() + period, period / 2)
        zz = np.array([c0 + d * uu + n * (vv + (amp if k % 2 else -amp)) for k, uu in enumerate(us)])
        dense = np.vstack([zz[k] + (zz[k + 1] - zz[k]) * t for k in range(len(zz) - 1)
                           for t in np.linspace(0, 1, 12, endpoint=False)] + [zz[-1:]])
        for q in _clip(dense, e, ppmm, 1.5):
            # needle points on the zigzag corners and in the middle of long arms
            out.append(_needles(_corners(q, zz), 2.2, keep_corners=True))
    return out, []


def _corners(q, zz, tol=0.05):
    """reduce a clipped dense zigzag to its end points and the corners it passes"""
    keep = [q[0]]
    for p in q[1:-1]:
        if np.min(np.hypot(*(zz - p).T)) < tol:
            keep.append(p)
    keep.append(q[-1])
    return np.array(keep)


def st_waves(m, ctx, row=1.8, amp=0.7, period=5.0):
    ppmm, rng = ctx['ppmm'], ctx['rng']
    e = _erode(m, ppmm, 0.35)
    c0, d, n, P = _axis(e, ppmm)
    u = (P - c0) @ d; v = (P - c0) @ n
    out = []
    ph = rng.uniform(0, 2 * math.pi)
    uu = np.arange(u.min() - 1, u.max() + 1, 0.1)
    for vv in np.arange(v.min() + rng.uniform(0.3, 1.0) * row / 2, v.max(), row):
        dense = c0 + np.outer(uu, d) + np.outer(vv + amp * np.sin(2 * math.pi * uu / period + ph), n)
        for q in _clip(dense, e, ppmm, 1.5):
            out.append(_needles(q, 1.6))
    return out, []


def st_contour(m, ctx, first=0.5, spacing=1.3):
    from skimage import measure
    ppmm = ctx['ppmm']
    dist = ndi.distance_transform_edt(np.pad(m, 1))
    out = []
    for lev in np.arange(first, dist.max() / ppmm - 0.3, spacing):
        for c in measure.find_contours(dist, lev * ppmm):
            q = (c[:, ::-1] - 1 + 0.5) / ppmm
            L = np.hypot(*np.diff(q, axis=0).T).sum()
            if L >= 2.5:
                out.append(_needles(q, 2.0))
    return out, []


FILLERS = {
    'long-and-short': st_long_and_short, 'satin': st_satin, 'stem-rows': st_stem_rows,
    'knots': st_knots, 'dots': st_dots, 'seeding': st_seeding, 'brick': st_brick,
    'trellis': st_trellis, 'lattice': st_lattice, 'triangles': st_triangles, 'laid': st_laid,
    'fishbone': st_fishbone, 'chevron': st_chevron, 'waves': st_waves, 'contour': st_contour,
}


# ----------------------------------------------------------------------------
# 3. build
# ----------------------------------------------------------------------------
def _outline_block(svg, args, bbox, fill_blobs=True, layer=None):
    """the outlines layer as one thread block: (pattern of stitches, preview points, stats).
    fill_blobs=False: wide dark areas are parts with fillings of their own, so they are
    only outlined, never covered with satin"""
    o = svg2pes.default_options()
    o.update(bbox=bbox, size=args.size, layer=layer or args.layer, pearl=0)
    if args.jacobean_outline == 'filigree':
        # tapered filigree satin (styles.taper_satin); the first pass is its underlay
        o.update(line='taper', passes=2, line_width=0.9, tip_pearls=getattr(args, 'tip_pearls', 0.0), bridge_cuts=0)
    elif not fill_blobs:     # thin borders made by border_svg: a cord along them
        o.update(line='stem', deco_step=2.5) if args.jacobean_outline == 'stem' else \
            o.update(line='satin', line_width=0.7, blob_width=2.0)
    elif args.jacobean_outline == 'stem':
        o.update(line='stem', deco_step=2.5)
    else:
        o.update(fill='auto', no_underlay=False)
    a2 = argparse.Namespace(input=svg, output=None, preview=None, no_preview=True, **o)
    return outlines.build(a2)


def _under_stitches(sp, shape, ppmm, half=0.25):
    """pixels right under the stitches sp (preview points in mm, 'jump' starts a new run),
    up to `half` mm from the thread: where travel of a colour sewn before is hidden"""
    import cv2
    m = np.zeros(shape, np.uint8)
    t = max(1, int(round(2 * half * ppmm)))
    for a, b in zip(sp[:-1], sp[1:]):
        if b[2] == 'jump':
            continue
        cv2.line(m, (int(a[0] * ppmm), int(a[1] * ppmm)), (int(b[0] * ppmm), int(b[1] * ppmm)), 1, t)
    return m > 0


def _no_thin(sec, ppmm, r_mm=0.7, rounds=2):
    """parts without thin tongues: a strip of a part narrower than 2 r_mm goes to the part
    beside it. The borders of such a strip are too close to be sewn as two outlines (they
    merge into one line, leaving gaps), and no filling fits it anyway"""
    import cv2
    r = max(1, int(round(r_mm * ppmm)))
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    for _ in range(rounds):
        thin = np.zeros(sec.shape, bool)
        for i, sl in enumerate(ndi.find_objects(sec), 1):
            if sl is None:
                continue
            sl2 = tuple(slice(max(0, a.start - r - 1), a.stop + r + 1) for a in sl)
            m = (sec[sl2] == i).astype(np.uint8)
            op = cv2.morphologyEx(m, cv2.MORPH_OPEN, ker) > 0
            if not op.any():
                continue                    # a part thin all over: left as it is
            thin[sl2] |= (m > 0) & ~op
        if not thin.any():
            break
        keep = (sec > 0) & ~thin
        _, (iy, ix) = ndi.distance_transform_edt(~keep, return_indices=True)
        sec = np.where(thin, sec[iy, ix], sec)
    return sec


def _borders(sec):
    """pixels on a border between two parts, or between a part and the fabric around the
    design (not around holes inside it: bare spots there are left without a ring)"""
    zero = sec == 0
    lab, n = ndi.label(zero)
    edge = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    outside = np.isin(lab, edge[edge > 0])
    v = np.where(zero & ~outside, -1, sec)         # holes: not a border
    B = np.zeros(sec.shape, bool)
    for a, b, sa, sb in ((v[:, :-1], v[:, 1:], (slice(None), slice(None, -1)), (slice(None), slice(1, None))),
                         (v[:-1, :], v[1:, :], (slice(None, -1), slice(None)), (slice(1, None), slice(None)))):
        d = (a != b) & (a >= 0) & (b >= 0) & ((a > 0) | (b > 0))
        B[sa] |= d; B[sb] |= d
    return B


def border_svg(sec, ppmm, bbox, size_mm, path, width_mm=0.45):
    """an SVG whose "outlines" layer holds the borders between the parts (and around the
    design) as thin filled shapes, in the frame of bbox: for drawings without outlines of
    their own, so that every part gets a clean outline like in Jacobean work"""
    import cv2
    x0, y0, x1, y1 = bbox
    scale = size_mm / max(x1 - x0, y1 - y0)
    pad = 1.0 / scale
    sp = scale * ppmm
    B = _borders(sec)
    # smooth the pixel steps a little, keep the line thin. A border one pixel wide (a
    # diagonal one) blurs below the threshold in places: the border itself always stays,
    # so the line never breaks into pieces joined by straight bridges
    B = (ndi.gaussian_filter(B.astype(float), 0.6 * ppmm) > 0.12) | B
    k = max(1, int(round(width_mm / 2 * ppmm)))
    from skimage.morphology import skeletonize
    B = ndi.binary_dilation(skeletonize(B), iterations=k)
    cs, hier = cv2.findContours(B.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in cs:
        if len(c) < 3:
            continue
        q = (c[:, 0, :] + 0.5) / sp + np.array([x0 - pad, y0 - pad])
        out.append('M' + ' L'.join(f'{x:.2f},{y:.2f}' for x, y in q) + ' Z')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0 - pad} {y0 - pad} '
                f'{x1 - x0 + 2 * pad} {y1 - y0 + 2 * pad}"><g id="outlines">'
                f'<path fill="#000" fill-rule="evenodd" d="{" ".join(out)}"/></g></svg>')
    return bool(out)


def build(args):
    """returns pattern, preview points, thread index per point, palette hex, stats,
    colour label map, part map, {part: filling}"""
    t0 = time.time()
    ppmm = PPMM
    allowed = parse_stitches(getattr(args, 'jacobean_stitches', 'all'))
    outline = getattr(args, 'jacobean_outline', 'satin')
    by = getattr(args, 'jacobean_by', 'colour') or 'colour'
    svg = args.input
    groups = handfill.fill_groups(svg, args.fills_layer)
    if not groups:
        raise SystemExit('the fills layer is empty: Jacobean mode needs coloured areas')
    opolys = None
    if layers.has_layer(svg, args.layer):
        opolys, _ = raster.outline_polygons(svg, args.layer)
        opolys = opolys or None
    bbox = getattr(args, 'bbox', None)
    if bbox is None:
        allp = np.vstack([p for _, ps in groups for p in ps] + (list(opolys) if opolys else []))
        bbox = (*allp.min(0), *allp.max(0))
    cl, palette, w_mm, h_mm, under = handfill.label_map(groups, args.size, ppmm, max(1, args.jacobean_colors),
                                                        6.0, 0.3, args.seed, bbox, opolys)
    ink = under if under is not None else np.zeros(cl.shape, bool)
    # wide dark areas that the fills paint too (drawings without an outlines layer: the
    # outlines are made from the dark fill colours) are parts of the design with their own
    # fillings, not outlines: only the thin dark lines divide the parts
    painted = painted_ink(ink, cl, palette, ppmm)
    own_borders = bool(painted.sum() > 0.05 * max(1, ink.sum()))
    if own_borders:
        # a drawing without real outlines (they were made from its dark colours): the dark
        # areas and strokes are parts of the design, sewn with the fillings; the thin dark
        # strokes only divide the parts, and the parts get outlines along their borders
        walls = ink & ~painted
        sec = sectors(cl, walls, ppmm, min_sector=MIN_SECTOR_PAINTED, across=True)
        # the dark strokes and the bare spots inside the flower's silhouette go to the
        # nearest part: the fillings cover the whole shape, each part keeps a clean border
        import cv2
        k_ = int(round(1.2 * ppmm))
        ker_ = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k_ + 1, 2 * k_ + 1))
        sil = cv2.morphologyEx(np.pad((cl >= 0).astype(np.uint8), k_), cv2.MORPH_CLOSE, ker_)[k_:-k_, k_:-k_] > 0
        sil = ndi.binary_fill_holes(sil) & (ndi.binary_fill_holes(cl >= 0) | (cl >= 0) | sil)
        left = sil & (sec == 0)
        if left.any() and (sec > 0).any():
            _, (iy, ix) = ndi.distance_transform_edt(sec == 0, return_indices=True)
            sec[left] = sec[iy[left], ix[left]]
        sec = _no_thin(sec, ppmm)
        # one thread per part, its main colour, as in hand Jacobean work (the shading
        # streaks of a painterly drawing would only scatter trims over the parts)
        objs = ndi.find_objects(sec)
        for i, sl in enumerate(objs, 1):
            if sl is None:
                continue
            m = sec[sl] == i
            v = cl[sl][m]; v = v[v >= 0]
            if len(v):
                cl[sl][m] = np.bincount(v).argmax()
        ink = np.zeros(cl.shape, bool)
        if outline != 'none':
            ink = ndi.binary_dilation(_borders(sec), iterations=max(1, int(0.6 * ppmm)))
    else:
        ink = ink & ~painted
        if by == 'colour':      # the parts are the pieces of one colour (specks join a neighbour)
            sec = sectors(cl, ink, ppmm, min_sector=8.0, split_from=0.0, split_piece=8.0)
        else:
            sec = sectors(cl, ink, ppmm)
    # the outlines go on top: travel under them hides
    sewn_ink = ink if outline != 'none' else np.zeros(cl.shape, bool)
    # the outline block is made first: travel hides only right under its stitches (a
    # thin cord or a running line covers far less than the ink or border band it follows)
    outline_block = None
    outline_src, tmp_b = svg, None
    if own_borders and outline != 'none':
        import tempfile
        fd, tmp_b = tempfile.mkstemp(suffix='.svg'); os.close(fd)
        if not border_svg(sec, ppmm, bbox, args.size, tmp_b):
            os.remove(tmp_b); tmp_b = None
        outline_src = tmp_b
    if opolys and outline != 'none' and outline_src:
        try:
            outline_block = _outline_block(outline_src, args, bbox, fill_blobs=not own_borders,
                                           layer='outlines' if own_borders else args.layer)
        finally:
            if tmp_b:
                os.remove(tmp_b)
    cover = _under_stitches(outline_block[1], cl.shape, ppmm) if outline_block else np.zeros(cl.shape, bool)
    if own_borders:     # a cord along the part borders: travel keeps to its inner side, where a
        cover &= sec > 0    # chord of travel stitches along a curve cannot peek out past it
    else:               # the outline sewn over the drawing's own lines: under both of them
        cover &= sewn_ink
    # the design ends at the parts and their outlines: colour outside every part (bits of
    # a fill that stick out past the outline, dropped slivers) is fabric, never a path
    beyond = (sec == 0) & ~cover
    nb = neighbours(sec, ppmm)
    rng = np.random.default_rng(args.seed)
    if by == 'colour':
        choice, feats, by_col = assign_by_colour(sec, nb, cl, allowed, rng, ppmm)
    else:
        choice, feats = assign(sec, nb, allowed, rng, ppmm)
        by_col = None
    # direction field from the parts and the colours: rows follow each part's shape
    key = np.where(sec > 0, sec * 64 + np.maximum(cl, 0), -1)
    T = crewel.flow_field(key, ppmm)
    F = crewel.Field(T, ppmm)
    ctx = dict(F=F, ppmm=ppmm, rng=rng, ink=sewn_ink)
    kind_of = {i: STITCHES[s][0] for i, s in choice.items()}
    def colour_of(item):
        q = np.asarray(item, float)
        j = np.clip((q[:, 0] * ppmm).astype(int), 0, cl.shape[1] - 1)
        i_ = np.clip((q[:, 1] * ppmm).astype(int), 0, cl.shape[0] - 1)
        v = cl[i_, j]; v = v[v >= 0]
        return int(np.bincount(v).argmax()) if len(v) else -1

    open_items = {}
    for i in sorted(choice):
        if kind_of[i] != 'open':
            continue
        m = sec == i
        if ndi.binary_erosion(m, iterations=int(0.5 * ppmm)).sum() < 2 * ppmm ** 2:
            choice[i] = 'satin'; kind_of[i] = 'cover'     # too thin for an open pattern after all
            continue
        ln, tp = FILLERS[choice[i]](m, ctx)
        # an open filling is one thread, the part's main colour, as in hand work: one
        # colour per filling, and no trims for stray items of other shades
        main = int(np.bincount(cl[m & (cl >= 0)]).argmax()) if (m & (cl >= 0)).any() else 0
        open_items[i] = ([(l, main) for l in ln if len(l) >= 2], [(t, main) for t in tp if len(t) >= 2])

    open_all = np.isin(sec, [i for i, k in kind_of.items() if k == 'open'])

    import cv2
    r = int(round(1.0 * ppmm))
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    gap = (cv2.morphologyEx(np.pad((cl >= 0).astype(np.uint8), r), cv2.MORPH_CLOSE, ker)[r:-r, r:-r] > 0) & (cl < 0)
    if own_borders:     # the parts already cover the whole silhouette: a gap left is outside it
        gap &= ~beyond
    pc = 4; f = ppmm // pc

    def small(a):
        return a[::f, ::f]

    order = sorted(range(len(palette)), key=lambda c: -common.rgb_to_lab(palette[c])[0][0])   # light to dark
    U = 10.0
    cx, cy = w_mm / 2 + 1.0, h_mm / 2 + 1.0
    pat = pe.EmbPattern()
    sp, ti_, pal_hex = [], [], []
    stats = dict(trims=0, blocks=0, width_mm=w_mm, height_mm=h_mm, travel_mm=0.0, travel_hidden_mm=0.0, palette=[],
                 parts=len(choice), fillings={})
    for i, s in choice.items():
        stats['fillings'][s] = stats['fillings'].get(s, 0) + 1
    if by_col is not None:
        stats['colour_fillings'] = {common.hex_color(palette[c]): f for c, f in by_col.items()}

    def emit(runs, col, hidden=None):
        if pal_hex:
            pat.add_command(pe.COLOR_CHANGE)
        pat.add_thread({'color': (col[0] << 16) | (col[1] << 8) | col[2], 'hex': common.hex_color(col),
                        'name': f'Thread {len(pal_hex) + 1}'})
        pal_hex.append(common.hex_color(col)); idx = len(pal_hex) - 1
        for ri, run in enumerate(runs):
            if ri > 0:
                pat.add_command(pe.TRIM)
            clean = [run[0]]
            for q in run[1:]:
                if math.hypot(q[0] - clean[-1][0], q[1] - clean[-1][1]) >= 0.3:
                    clean.append(q)
            pat.add_stitch_absolute(pe.JUMP, (clean[0][0] - cx) * U, (clean[0][1] - cy) * U)
            sp.append((clean[0][0], clean[0][1], 'jump')); ti_.append(idx)
            xy = np.array([q[:2] for q in clean], float)
            clean = ([(q[0], q[1], 'lock') for q in pesio.lock(xy, True)[:-1]] + clean
                     + [(q[0], q[1], 'lock') for q in pesio.lock(xy, False)])
            for x, y, k in clean:
                pat.add_stitch_absolute(pe.STITCH, (x - cx) * U, (y - cy) * U)
                sp.append((x, y, k)); ti_.append(idx)
            for a, b in zip(run[:-1], run[1:]):
                if b[2] != 'travel':
                    continue
                d = math.hypot(b[0] - a[0], b[1] - a[1])
                stats['travel_mm'] += d
                py_ = min(cl.shape[0] - 1, int((a[1] + b[1]) / 2 * ppmm))
                px_ = min(cl.shape[1] - 1, int((a[0] + b[0]) / 2 * ppmm))
                if hidden is not None and hidden[py_, px_]:
                    stats['travel_hidden_mm'] += d
        stats['palette'].append(dict(hex=common.hex_color(col), runs=len(runs)))
        stats['trims'] += len(runs) - 1
        stats['blocks'] += 1

    done = np.zeros(cl.shape, bool)
    pos = (cx, cy)
    for ci, c in enumerate(order):
        mine = cl == c
        own = mine & (sec > 0)
        if not own.any():
            continue
        lines, tops = [], []
        for i in sorted(choice):
            m = own & (sec == i)
            if m.sum() < 0.6 * ppmm ** 2:
                continue
            if kind_of[i] == 'cover':       # per colour: rows follow and overlap the colour's own shape
                ln, tp = FILLERS[choice[i]](m, ctx)
            else:                           # one pattern over the whole part, each item in its colour
                ln, tp = [l for l, k in open_items[i][0] if k == c], [t for t, k in open_items[i][1] if k == c]
            lines += [l for l in ln if len(l) >= 2]
            tops += [t for t in tp if len(t) >= 2]
        if not lines and not tops:
            continue
        later = (cl >= 0) & ~done & ~mine
        cost = np.full(small(cl).shape, np.inf)
        cost[small(done)] = 6.0                                # on top of sewn colours: shows
        cost[small(gap)] = 40.0
        cost[small(later & ~open_all)] = 1.0                   # under parts covered later
        cost[small(later & open_all)] = 30.0                   # open fillings later: shows
        cost[small(own & ~open_all)] = 1.5
        cost[small(own & open_all)] = 30.0
        cost[small(cover)] = 1.0                               # under the outlines sewn last
        cost[small(beyond & ~gap)] = np.inf                    # outside the outlines: never
        vis = small(done | gap | open_all) & ~small(cover)
        best = None
        E = np.array([q for l in lines + tops for q in (l[0], l[-1])])
        for s0 in [pos] + [tuple(E[rng.integers(len(E))]) for _ in range(2)]:
            runs, p_ = crewel.route(lines, cost, pc, s0, own=small(own), visible=vis, chord_tol=0.15) if lines else ([], s0)
            if tops:
                tcost = cost.copy()             # ties travel along the laid threads under them
                for l in lines:
                    L_ = np.asarray(l, float)[:, :2]
                    t_ = np.linspace(0, 1, 16)
                    Q = (L_[:-1, None, :] + (L_[1:] - L_[:-1])[:, None, :] * t_[None, :, None]).reshape(-1, 2)
                    qi = np.clip((Q[:, 1] * pc).astype(int), 0, tcost.shape[0] - 1)
                    qj = np.clip((Q[:, 0] * pc).astype(int), 0, tcost.shape[1] - 1)
                    tcost[qi, qj] = np.minimum(tcost[qi, qj], 3.0)
                truns, p_, joined = crewel.route(tops, tcost, pc, p_, own=small(own), visible=vis, join=bool(runs),
                                                chord_tol=0.15)
                if joined and runs and truns:
                    runs = runs[:-1] + [runs[-1] + truns[0]]; truns = truns[1:]
                runs = runs + truns
            key_ = (len(runs), sum(1 for rr in runs for q in rr if q[2] == 'travel'))
            if best is None or key_ < best[0]:
                best = (key_, runs, p_)
            if key_[0] == 1:
                break
        _, runs, pos = best
        if runs:
            emit(runs, tuple(int(v) for v in palette[c]), cover | ((later | own) & ~open_all & (sec > 0)))
        done |= mine
    if not pal_hex:
        raise SystemExit('nothing to embroider in the fills layer')

    stats['outline_trims'] = 0
    if outline_block:
        pat_o, sp_o, st_o, _ = outline_block
        col = common.parse_hex(args.outline_color)
        last = common.parse_hex(pal_hex[-1])
        lab2 = common.rgb_to_lab(np.array([col, last], float))
        same = float(np.linalg.norm(lab2[0] - lab2[1])) < 8.0
        if same:      # the last fill thread is the outline colour already: go on with it
            pat.add_command(pe.TRIM)
            k = len(pal_hex) - 1
            stats['trims'] += 1
        else:
            pat.add_command(pe.COLOR_CHANGE)
            pat.add_thread({'color': (col[0] << 16) | (col[1] << 8) | col[2], 'hex': common.hex_color(col),
                            'name': 'Outline'})
            pal_hex.append(common.hex_color(col)); k = len(pal_hex) - 1
        body = [s_ for s_ in pat_o.stitches if (s_[2] & pe.COMMAND_MASK) != pe.END]
        f0 = next(s_ for s_ in body if (s_[2] & pe.COMMAND_MASK) == pe.STITCH)
        pat.add_stitch_absolute(pe.JUMP, f0[0], f0[1])
        for x, y, cmd in body:
            pat.stitches.append([x, y, cmd])
        sp.append((sp_o[0][0], sp_o[0][1], 'jump')); ti_.append(k)
        sp.extend(sp_o); ti_.extend([k] * len(sp_o))
        stats['outline_trims'] = st_o['trims']
        stats['trims'] += st_o['trims']
        if same:
            stats['palette'][-1]['outline'] = True
        else:
            stats['palette'].append(dict(hex=common.hex_color(col), runs=st_o['runs'], outline=True))
            stats['blocks'] += 1
    pat.add_command(pe.END)
    stats['seconds'] = round(time.time() - t0, 1)
    stats['jumps'] = stats['trims']
    stats['colors'] = stats['blocks']
    stats['part_list'] = [dict(filling=choice[i], area_mm2=round(float(feats[i][0]), 1)) for i in sorted(choice)]
    return pat, sp, ti_, pal_hex, stats, cl, sec, choice, palette


def _rgb(cl, palette_rgb):
    rgb = np.full(cl.shape + (3,), 255, np.uint8)
    for c in range(len(palette_rgb)):
        rgb[cl == c] = palette_rgb[c]
    return rgb


def convert(svg_path, **options):
    """library entry point (same shape as crewel.convert)"""
    opts, args = svg2pes.mode_args(svg_path, options)
    try:
        parse_stitches(opts.get('jacobean_stitches'))
    except ValueError as e:
        raise SystemExit(str(e))
    pat, sp, ti_, pal_hex, stats, cl, sec, choice, palette = build(args)
    data = pesio.pes_bytes(pat, stats, opts['threads'])
    return dict(pes=data, stats=stats, stitch_pts=sp, thread_idx=ti_, palette=pal_hex,
                mask=cl >= 0, rgb=_rgb(cl, palette), ppmm=PPMM)


def stitches_png(sec, choice, ppmm, path, scale=8):
    """map of the parts: each filling its own tint, its name written in the part"""
    from PIL import Image, ImageDraw
    names = list(STITCHES)
    pal = [(244, 166, 150), (150, 220, 160), (190, 160, 230), (250, 220, 120), (140, 210, 240),
           (240, 150, 200), (200, 230, 120), (120, 140, 220), (250, 190, 130), (120, 210, 200),
           (230, 120, 120), (220, 220, 220), (170, 200, 120), (250, 240, 170), (190, 140, 120)]
    rgb = np.full(sec.shape + (3,), 255, np.uint8)
    for i, s in choice.items():
        rgb[sec == i] = pal[names.index(s) % len(pal)]
    edge = (ndi.grey_dilation(sec, 3) != sec) & (sec > 0)
    rgb[edge] = (90, 90, 90)
    im = Image.fromarray(rgb).resize((sec.shape[1] * scale // ppmm, sec.shape[0] * scale // ppmm), Image.NEAREST)
    d = ImageDraw.Draw(im)
    for i, s in choice.items():
        ys, xs = np.nonzero(sec == i)
        if len(xs) < 4 * ppmm ** 2:
            continue
        dist = ndi.distance_transform_edt(np.pad(sec == i, 1))[1:-1, 1:-1]
        y, x = np.unravel_index(np.argmax(dist), dist.shape)
        d.text((x * scale // ppmm - 3 * len(s), y * scale // ppmm - 5), s, fill=(30, 30, 30))
    used = sorted(set(choice.values()), key=names.index)
    out = Image.new('RGB', (im.width + 150, max(im.height, 20 * len(used) + 20)), (255, 255, 255))
    out.paste(im, (0, 0))
    d = ImageDraw.Draw(out)
    for k, s in enumerate(used):
        y = 10 + 20 * k
        d.rectangle([im.width + 8, y, im.width + 24, y + 14], fill=pal[names.index(s)], outline=(90, 90, 90))
        d.text((im.width + 30, y + 2), s, fill=(30, 30, 30))
    out.save(path)


def run_cli(args):
    """svg2pes.py --mode jacobean and jacobean.py: write the PES and the two previews"""
    try:
        parse_stitches(args.jacobean_stitches)
    except ValueError as e:
        raise SystemExit(str(e))
    out = args.output or os.path.splitext(args.input)[0] + '_jacobean.pes'
    pat, sp, ti_, pal_hex, stats, cl, sec, choice, _ = build(args)
    pesio.save_pes(pat, stats, out, args.threads)
    print(f'wrote {out}')
    print(f"  size {stats['bbox_mm'][0]:.1f} x {stats['bbox_mm'][1]:.1f} mm, {stats['stitches']} stitches, "
          f"{stats['blocks']} colour blocks {' '.join(pal_hex)}")
    print(f"  parts: {stats['parts']}, fillings: " + ', '.join(f'{k} {v}' for k, v in sorted(stats['fillings'].items())))
    print(f"  trims (besides colour changes): {stats['trims']}, max stitch {stats['max_len']:.1f} mm, "
          f"{stats['seconds']} s")
    pesio.print_threads(stats)
    if not args.no_preview:
        base = os.path.splitext(args.preview or out)[0]
        if base.endswith('_preview'):
            base = base[:-8]
        handfill.preview(sp, ti_, pal_hex, cl.shape, PPMM, base + '_preview.png', fabric=common.fabric_rgb(getattr(args, 'fabric', 'light')),
                         title=f"{os.path.basename(out)}: {stats['stitches']} st, {stats['blocks']} colour blocks, "
                               f"{stats['trims']} trims")
        stitches_png(sec, choice, PPMM, base + '_stitches.png')
        print(f'previews {base}_preview.png, {base}_stitches.png')


def main():
    ap = svg2pes.build_parser()
    ap.description = __doc__
    args = ap.parse_args()
    args.mode = 'jacobean'
    tmp = svg2pes.prepare_layers(args)
    try:
        run_cli(args)
    finally:
        if tmp:
            os.remove(tmp)


if __name__ == '__main__':
    main()
