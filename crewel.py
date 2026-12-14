"""
crewel.py - Jacobean crewel look: long-and-short stitches that follow the form.

Also available as `svg2pes.py --mode crewel` and on the website ("crewel").

What it does with an SVG that has a `fills` layer (and optionally `outlines`):

  direction field  the stitch direction everywhere comes from the drawing itself:
                   the orientation of all colour borders (outer shape + shade
                   streaks), smoothed (structure tensor / edge tangent flow).
                   Petals point to the flower centre, leaves and stems run
                   lengthwise. No angle setting.
  long-and-short   every colour area is covered with evenly spaced curved rows
                   (0.42 mm apart) along that field; each row is cut into
                   stitches of random length (2-5.5 mm) with a random start, so
                   the stitch ends interlock. Row ends reach up to 1.2 mm into
                   the neighbour colour: tone borders are ragged, like fur.
  open fillings    plain areas (one colour, not part of a shaded shape, smooth),
                   after Fitzwilliam & Hands, "Jacobean Embroidery" (1912):
                   large ones take in turn
                     trellis  diagonal grid of laid threads, each crossing tied
                              with a small cross, a cross in every other
                              square (plate 17);
                     lattice  the same grid tied with French knots at the
                              crossings, a knot in every other square
                              (plates 3 and 18);
                     brick    small satin blocks in staggered rows (plate 10);
                   middle-sized ones get seeding (pairs of short stitches at
                   random angles). Kagu-style drawings rarely have such areas.
  knots            small round solid areas (flower centres, berries) get
                   imitation French knots: double five-point stars, 1.6 mm
                   across, 2 mm apart, stitches >= 1.3 mm, no needle hole used twice.
  base (optional)  --base light|dense sews even rows along the same field first,
                   under the long-and-short (same thread, or --base-tone shade).
  outlines         the outlines layer on top in stem stitch (--line stem).
  textured         (--style textured) --crewel-flow lines: the drawing's lines steer the
                   direction too and inside a long part between lines the stitches turn to
                   its long axis (part_axes), so they run along pumpkin ribs; --outline-match
                   darker sews the lines in a deeper shade of their area (the black of the
                   line art is then no fill colour), --no-crewel-outer leaves out the line
                   round the outside, --crewel-fuzz feathers the edge.
  few trims        travel between pieces runs under colours sewn later, under
                   the outlines and over not-yet-sewn parts of its own colour;
                   at most 3 mm may show on top. Spots of the colour sewn last
                   that lie inside other colours (leopard spots) are sewn first
                   as one extra colour block, so their travel hides too.

    python crewel.py flower.svg                    # -> flower_crewel.pes + previews
    python crewel.py flower.svg out.pes --crewel-colors 6 --no-crewel-outline
    python svg2pes.py flower.svg --mode crewel     # same, through the main CLI

Writes <out>_preview.png (thread look) and <out>_directions.png (stitch
direction field). Pure Python (numpy / scipy / scikit-image / opencv-headless /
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
import handfill
import layers
import outlines
import pesio
import raster
import svg2pes

ROW_SPACING = 0.42      # mm between rows of long-and-short
STITCH_MIN, STITCH_MAX = 2.0, 5.5   # mm; Brother machines take far longer, but long floats snag
OVERSHOOT = 1.2         # mm a row may reach into the neighbour colour (ragged tone border)
KNOT_R = 0.8            # mm radius of an imitation French knot (stitches 1.3-1.5 mm)
KNOT_SPACING = 2.0      # mm between knot centres
KNOT_HOLE_GAP = 0.35    # mm: a knot's needle holes keep this far from other knots' holes
MAX_VISIBLE_TRAVEL = 3.0  # mm of travel on top of sewn work / bare fabric before a trim
FISHBONE_ANGLE = 40.0  # --crewel-leaves fishbone: degrees between the stitches and the leaf's middle
LEAF_ELONG, LEAF_AREA, LEAF_WIDTH = 1.6, 30.0, 4.0   # a leaf: this long for its width, mm2 and mm at least
LEAF_ELONG_VEIN, LEAF_VEIN = 1.15, 0.45   # with a drawn vein: this long for its width, vein along this share
ACROSS_MOST, ACROSS_RAMP = 0.9, 2.0   # --crewel-flow across: how far the rows turn across a part (share, over mm)
TATAMI_SEWN_COST = 8.0   # --crewel-tatami: travel cost over own rows sewn already (avoided)
TATAMI_VISIBLE = 2.0    # --crewel-tatami: mm of travel that may show on top before a trim
TATAMI_OVER = 0.25    # --crewel-tatami: mm every row goes over the edge of its part (no fabric between parts)

PATTERN_CHOICES = ('auto', 'trellis', 'lattice', 'brick', 'seeding', 'none')
LARGE_PATTERNS = ('trellis', 'lattice', 'brick')   # auto: large plain areas take these in turn

# options added to the svg2pes parser (dest names); the web UI shows them only in this mode
OPTION_DESTS = ('crewel_colors', 'crewel_outline', 'crewel_pattern', 'crewel_flow', 'crewel_knots', 'crewel_fuzz',
                'crewel_outer', 'crewel_rows', 'crewel_stitch', 'crewel_tatami', 'crewel_leaves', 'crewel_shade')
# options of other modes that this mode uses too
SHARED_DESTS = ('fills_layer', 'layer', 'seed', 'outline_color', 'outline_match', 'base', 'base_tone', 'base_spacing',
                'base_inset')


def add_arguments(ap):
    g = ap.add_argument_group('crewel mode (--mode crewel)')
    g.add_argument('--crewel-colors', type=int, default=8,
                   help='number of fill thread colours in crewel mode (default 8)')
    g.add_argument('--crewel-pattern', choices=PATTERN_CHOICES, default='auto',
                   help='open patterned filling for plain areas (one colour, not part of a shaded shape): '
                        'auto = trellis, lattice and brick in turn for the larger ones (every leaf a different '
                        'filling, as in Jacobean work), seeding for the smaller ones (default); '
                        'trellis / lattice / brick / seeding = that filling for every plain area; '
                        'none = long-and-short everywhere')
    g.add_argument('--no-crewel-outline', dest='crewel_outline', action='store_false',
                   help='crewel mode: do not sew the outlines layer in stem stitch on top')
    g.add_argument('--crewel-flow', choices=['colours', 'lines', 'across'], default='colours',
                   help='what the stitch direction follows: colours = the borders of the colour areas (default); '
                        'lines = the lines of the drawing too, so the stitches run along the ribs of a pumpkin and '
                        'the veins of a leaf; across = every part between the lines is filled across its length, '
                        'in gentle arcs, like the lobes of a machine-embroidered pumpkin (the "Textured fill" style)')
    g.add_argument('--no-crewel-knots', dest='crewel_knots', action='store_false',
                   help='crewel mode: small round areas get stitches along the form too, no French knots')
    g.add_argument('--no-crewel-outer', dest='crewel_outer', action='store_false',
                   help='crewel mode with --outline-match: the lines round the outside of the design are not sewn, '
                        'the edge of the stitches is the edge of the design (only the lines inside it are sewn)')
    g.add_argument('--crewel-rows', type=float, default=ROW_SPACING,
                   help=f'crewel mode: mm between the rows of long-and-short (default {ROW_SPACING}); '
                        'smaller = denser, more stitches')
    g.add_argument('--crewel-stitch', type=float, default=STITCH_MAX,
                   help=f'crewel mode: longest stitch, mm (default {STITCH_MAX}: stitches of {STITCH_MIN}-{STITCH_MAX} mm, '
                        'long-and-short); another value gives even stitches of that length to 1 mm shorter, '
                        'a regular texture like the lobes of a machine-embroidered pumpkin')
    g.add_argument('--crewel-tatami', action='store_true',
                   help='crewel mode: the rows cut into stitches of one length (--crewel-stitch) with the needle points '
                        'of neighbouring rows shifted by a third of a stitch, as in tatami: an even brick texture '
                        'instead of long-and-short. The rows are straight, one direction for each part between the '
                        'lines (across it with --crewel-flow across), clean edges; a line never jumps across bare fabric')
    g.add_argument('--crewel-leaves', choices=['off', 'fishbone'], default='off',
                   help='crewel mode: fishbone = long, wide shapes of one colour (leaves) get fishbone: the stitches '
                        'slant from both edges to the middle, towards the tip; off = like the rest (default)')
    g.add_argument('--crewel-shade', type=int, choices=[0, 2, 3], default=0,
                   help='crewel mode: shade every part in this many tones of its colour, blended in long-and-short, '
                        'as in Jacobean crewel work: 3 = a deep tone round the edge, the main tone, a light heart '
                        '(narrow parts get 2, thin ones 1); leaves deeper on one side of the vein; '
                        '0 = one flat colour per part (default)')
    g.add_argument('--crewel-fuzz', type=float, default=0.0,
                   help='crewel mode: the stitch rows may end up to this many mm outside the design, at random, '
                        'so the edge against the fabric is feathered (leaves); 0 = clean edge (default)')
    return ap


# ----------------------------------------------------------------------------
# 1. direction field
# ----------------------------------------------------------------------------
def flow_field(cl, ppmm, s_small=2.0, s_large=7.0, lines=None):
    """unit stitch direction (ty, tx) per pixel from the colour label map cl; lines (a mask of
    the drawing's lines) given, their edges steer the direction too"""
    classes = [-1] + sorted(set(np.unique(cl).tolist()) - {-1})
    Jxx = np.zeros(cl.shape); Jxy = np.zeros(cl.shape); Jyy = np.zeros(cl.shape)
    masks = [(cl == c) for c in classes]
    if lines is not None and lines.any():
        masks = [m & ~lines for m in masks] + [lines]
    for mk in masks:
        f = ndi.gaussian_filter(mk.astype(float), 0.5 * ppmm)
        gy, gx = np.gradient(f)
        Jxx += gx * gx; Jxy += gx * gy; Jyy += gy * gy

    def smooth(s):
        return [ndi.gaussian_filter(a, s * ppmm) for a in (Jxx, Jxy, Jyy)]
    a, b, d = smooth(s_small)
    A, B, D = smooth(s_large)
    # each scale normalised to its typical strength; the large one only fills in
    ns = np.percentile(a + d, 95) + 1e-12; nl = np.percentile(A + D, 95) + 1e-12
    a = a / ns + 0.25 * A / nl; b = b / ns + 0.25 * B / nl; d = d / ns + 0.25 * D / nl
    theta = 0.5 * np.arctan2(2 * b, a - d)          # orientation of the colour gradient
    return np.stack([np.cos(theta), -np.sin(theta)], -1)   # along the borders


def part_axes(T, cl, lines, ppmm, min_area=20.0, min_elong=1.4, edge=0.5, ramp=3.0, most=0.85, close=1.2,
              across=False):
    """--crewel-flow lines: inside a long part between the lines (a rib of a pumpkin, a stem) the
    stitches turn to the part's long axis away from its edges, so they run from end to end of the
    part, not round in circles; near the edges they follow the lines (the field T).
    across (--crewel-flow across): the stitches turn across the part instead, as in the lobes of a
    machine-embroidered pumpkin (rows across each lobe, bent into arcs by T near its ends)"""
    # lines grown by `close` mm so a rib that stops short of the outline still splits the shape
    near = ndi.distance_transform_edt(~lines) <= close * ppmm if lines.any() else lines
    parts = (cl >= 0) & ~near
    Jxx = T[..., 1] ** 2; Jxy = T[..., 1] * T[..., 0]; Jyy = T[..., 0] ** 2
    W = np.zeros(cl.shape); Ax = np.zeros(cl.shape); Ay = np.zeros(cl.shape)
    for c in sorted(set(np.unique(cl[parts]).tolist())):
        lab, n = ndi.label(parts & (cl == c))
        for i, sl in enumerate(ndi.find_objects(lab), 1):
            piece = lab[sl] == i
            if piece.sum() < min_area * ppmm ** 2:
                continue
            ys, xs = np.nonzero(piece)
            ev, evec = np.linalg.eigh(np.cov(np.vstack([xs, ys])) + 1e-9)
            if math.sqrt(ev[1] / ev[0]) < min_elong:
                continue
            ax, ay = evec[:, 0] if across else evec[:, 1]
            d = ndi.distance_transform_edt(np.pad(piece, 1))[1:-1, 1:-1] / ppmm
            w = np.clip((d - edge) / ramp, 0, 1) * most
            W[sl][piece] = w[piece]; Ax[sl][piece] = ax; Ay[sl][piece] = ay
    Jxx = (1 - W) * Jxx + W * Ax * Ax; Jxy = (1 - W) * Jxy + W * Ax * Ay; Jyy = (1 - W) * Jyy + W * Ay * Ay
    Jxx, Jxy, Jyy = (ndi.gaussian_filter(a, 0.7 * ppmm) for a in (Jxx, Jxy, Jyy))
    theta = 0.5 * np.arctan2(2 * Jxy, Jxx - Jyy)
    return np.stack([np.sin(theta), np.cos(theta)], -1)


def leaves(cl, ppmm, lines=None, centre=None, elong=LEAF_ELONG, min_area=LEAF_AREA, min_width=LEAF_WIDTH,
           vein=LEAF_VEIN):
    """leaves: shapes of one colour, longer than wide, with a line of the drawing down their middle
    (the vein; without lines, only shapes `elong` times as long as wide count):
    [(mask, slice, centre xy px, unit axis to the tip, unit normal)]. The tip is the end away from
    the middle of the design (centre, px)"""
    out = []
    if centre is None:
        ys, xs = np.nonzero(cl >= 0)
        centre = (xs.mean(), ys.mean()) if len(xs) else (0, 0)
    for c in sorted(set(np.unique(cl).tolist()) - {-1}):
        lab, n = ndi.label(cl == c)
        for i, sl in enumerate(ndi.find_objects(lab), 1):
            piece = lab[sl] == i
            if piece.sum() < min_area * ppmm ** 2:
                continue
            ys, xs = np.nonzero(piece)
            xs = xs + sl[1].start; ys = ys + sl[0].start
            ev, evec = np.linalg.eigh(np.cov(np.vstack([xs, ys])) + 1e-9)
            el = math.sqrt(ev[1] / ev[0])
            if el < (LEAF_ELONG_VEIN if lines is not None else elong):
                continue
            if 2 * ndi.distance_transform_edt(np.pad(piece, 1)).max() / ppmm < min_width:
                continue
            c0 = np.array([xs.mean(), ys.mean()])
            d = evec[:, 1]
            if lines is not None:
                # a vein: lines within 1 mm of the middle line along most of the leaf's length
                u = (xs - c0[0]) * d[0] + (ys - c0[1]) * d[1]
                v = (xs - c0[0]) * -d[1] + (ys - c0[1]) * d[0]
                near = np.abs(v) <= 1.0 * ppmm
                on = lines[ys[near], xs[near]]
                bins = np.floor((u[near] - u.min()) / ppmm).astype(int)
                nb = int((u.max() - u.min()) / ppmm) + 1
                covered = np.zeros(nb, bool); covered[bins[on]] = True
                if covered.mean() < vein:
                    continue
            if (c0 - np.asarray(centre, float)) @ d < 0:
                d = -d
            out.append((piece, sl, c0, d, np.array([-d[1], d[0]])))
    return out


def fishbone_field(T, cl, ppmm, lines=None, angle=FISHBONE_ANGLE):
    """T with the leaves (see leaves()) turned to fishbone: on each side of the leaf's middle line
    the stitches slant from the edge to the middle, towards the tip"""
    T = T.copy()
    a = math.radians(angle)
    for piece, sl, c0, d, n in leaves(cl, ppmm, lines if lines is not None and lines.any() else None):
        yy, xx = np.mgrid[sl[0], sl[1]]
        v = (xx - c0[0]) * n[0] + (yy - c0[1]) * n[1]
        side = np.where(v >= 0, -1.0, 1.0)              # towards the middle line
        tx = d[0] * math.cos(a) + side * n[0] * math.sin(a)
        ty = d[1] * math.cos(a) + side * n[1] * math.sin(a)
        T[sl][piece, 0] = ty[piece]; T[sl][piece, 1] = tx[piece]
    return T


def tatami_parts(cl, lines, ppmm, across=True, fishbone=True, close=1.2, min_area=3.0,
                 angle=FISHBONE_ANGLE):
    """--crewel-tatami: a machine fill made of straight rows. Every part of the design (a colour
    area, split by the drawing's lines grown by `close` mm) gets ONE stitch direction: across its
    long axis (or along it); a leaf (see leaves()) is split down its middle into two halves that
    slant 'angle' degrees to the middle line, towards the tip (fishbone).
    Returns (part label map, -1 outside; field T (ty, tx) per pixel)"""
    H, W = cl.shape
    lab = np.full(cl.shape, -1, int)
    T = np.zeros(cl.shape + (2,))
    T[..., 1] = 1.0
    has_lines = lines is not None and lines.any()
    near = (ndi.distance_transform_edt(~lines) <= close * ppmm) if has_lines else np.zeros(cl.shape, bool)
    dirs = []
    for c in sorted(set(np.unique(cl).tolist()) - {-1}):
        mc = cl == c
        core = mc & ~near
        cl_lab, n = ndi.label(core)
        if n:
            sizes = ndi.sum(core, cl_lab, np.arange(1, n + 1)) / ppmm ** 2
            keep = np.zeros(n + 1, bool); keep[1:] = sizes >= min_area
            cl_lab[~keep[cl_lab]] = 0
        if not (cl_lab > 0).any():
            cl_lab, n = ndi.label(mc)
        # pixels by the lines (and crumbs) go to the nearest part of their colour
        _, (iy, ix) = ndi.distance_transform_edt(cl_lab == 0, return_indices=True)
        own = np.where(mc, cl_lab[iy, ix], 0)
        rest = mc & (own == 0)                  # pieces of the colour with no part at all
        if rest.any():
            rl, rn = ndi.label(rest)
            own[rest] = rl[rest] + own.max()
        for k in sorted(set(np.unique(own[mc]).tolist()) - {0}):
            piece = own == k
            ys, xs = np.nonzero(piece)
            if len(xs) < 3:
                v = np.array([1.0, 0.0])
            else:
                ev, evec = np.linalg.eigh(np.cov(np.vstack([xs, ys])) + 1e-9)
                v = evec[:, 0] if across else evec[:, 1]
            lab[piece] = len(dirs)
            T[piece, 0] = v[1]; T[piece, 1] = v[0]
            dirs.append(v)
    if fishbone:
        a = math.radians(angle)
        for piece, sl, c0, d, n in leaves(cl, ppmm, lines if has_lines else None):
            yy, xx = np.mgrid[sl[0], sl[1]]
            v = (xx - c0[0]) * n[0] + (yy - c0[1]) * n[1]
            for side, half in ((-1.0, piece & (v >= 0)), (1.0, piece & (v < 0))):
                t = d * math.cos(a) + side * n * math.sin(a)
                sub_lab = lab[sl]; sub_T = T[sl]
                sub_lab[half] = len(dirs)
                sub_T[half, 0] = t[1]; sub_T[half, 1] = t[0]
                dirs.append(t)
    return lab, T


def tatami_cut(P, F, L, d_sep):
    """needle points along row P for an even tatami texture: stitches of length L, the needle points
    of each row shifted by L/3 from the row beside it (rows d_sep apart), so the stitch ends make a
    brick pattern. Falls back to even steps where the row turns back on itself"""
    P = np.asarray(P, float)
    seg = np.hypot(*np.diff(P, axis=0).T)
    cl = np.concatenate([[0], np.cumsum(seg)])
    S = cl[-1]
    if S < 0.6:
        return [P[0], P[-1]]
    mid = P[len(P) // 2]
    tx, ty = F.at(*mid)
    s = P @ np.array([tx, ty])
    if np.any(np.diff(s) * np.sign(s[-1] - s[0] or 1) < -1e-6):
        k = max(1, int(round(S / L)))
        return [_at(P, cl, t) for t in np.linspace(0, S, k + 1)]
    row = int(round(float(mid @ np.array([-ty, tx])) / d_sep))
    off = (row % 3) * L / 3.0
    if s[-1] < s[0]:
        s = -s
    g = np.arange(math.ceil((s[0] - off) / L) * L + off, s[-1], L)
    ts = [float(np.interp(v, s, cl)) for v in g]
    ts = [t for t in ts if 0.6 < t < S - 0.6]
    pos = [0.0]
    for t in ts + [S]:
        gap = t - pos[-1]
        if gap > 1.3 * L:                 # the row bends away from the stitch direction: even steps
            k = int(math.ceil(gap / L))
            pos += [pos[-1] + gap * j / k for j in range(1, k)]
        pos.append(t)
    return [_at(P, cl, t) for t in pos]


class Field:
    def __init__(self, T, ppmm):
        self.T = T; self.ppmm = ppmm; self.h, self.w = T.shape[:2]

    def at(self, x, y):
        i = min(self.h - 1, max(0, int(y * self.ppmm))); j = min(self.w - 1, max(0, int(x * self.ppmm)))
        ty, tx = self.T[i, j]
        return tx, ty

    def trace(self, x, y, L, sgn, n=6):
        pts = [(x, y)]
        px, py = self.at(x, y); px, py = sgn * px, sgn * py
        h = L / n
        for _ in range(n):
            tx, ty = self.at(x + 0.5 * h * px, y + 0.5 * h * py)
            if tx * px + ty * py < 0:
                tx, ty = -tx, -ty
            x += h * tx; y += h * ty
            px, py = tx, ty
            pts.append((x, y))
        return pts


# ----------------------------------------------------------------------------
# 2. long-and-short: evenly spaced streamlines cut into stitches
# ----------------------------------------------------------------------------
class Grid:
    def __init__(self, cell):
        self.c = cell; self.d = {}

    def add(self, x, y, lid):
        self.d.setdefault((int(x / self.c), int(y / self.c)), []).append((x, y, lid))

    def near(self, x, y, r, lid=None):
        gi, gj = int(x / self.c), int(y / self.c)
        r2 = r * r
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for qx, qy, ql in self.d.get((gi + di, gj + dj), ()):
                    if ql != lid and (qx - x) ** 2 + (qy - y) ** 2 < r2:
                        return True
        return False


def streamlines(m, allowed_end, F, ppmm, rng, d_sep=ROW_SPACING, h=0.25, max_len=80.0,
                overshoot=OVERSHOOT, jitter=True):
    """evenly spaced field lines covering region m (Jobard-Lefer). Line ends may go
    into allowed_end up to a random `overshoot` mm outside m (jitter False: exactly that far).
    Returns [(N,2) mm]."""
    H, W = m.shape
    dist_out = ndi.distance_transform_edt(~m) / ppmm
    G = Grid(d_sep)
    lines = []
    d_test = 0.55 * d_sep

    def inside(x, y, lim):
        i = int(y * ppmm); j = int(x * ppmm)
        if not (0 <= i < H and 0 <= j < W):
            return False
        return bool(m[i, j]) or (bool(allowed_end[i, j]) and dist_out[i, j] <= lim)

    def trace_dir(x, y, sgn, lid, lim):
        pts = []
        px, py = F.at(x, y); px, py = sgn * px, sgn * py
        L = 0.0
        while L < max_len / 2:
            tx, ty = F.at(x + 0.5 * h * px, y + 0.5 * h * py)
            if tx * px + ty * py < 0:
                tx, ty = -tx, -ty
            if tx * px + ty * py < 0.5:          # sharp turn (singular point): stop
                break
            nx, ny = x + h * tx, y + h * ty
            if not inside(nx, ny, lim) or G.near(nx, ny, d_test, lid):
                break
            x, y = nx, ny; px, py = tx, ty; L += h
            pts.append((x, y))
        return pts

    def try_seed(x, y):
        i = int(y * ppmm); j = int(x * ppmm)
        if not (0 <= i < H and 0 <= j < W) or not m[i, j] or G.near(x, y, d_sep * 0.95):
            return None
        lid = len(lines)
        a = trace_dir(x, y, 1, lid, rng.uniform(0, overshoot) if jitter else overshoot)
        b = trace_dir(x, y, -1, lid, rng.uniform(0, overshoot) if jitter else overshoot)
        P = np.array(b[::-1] + [(x, y)] + a)
        if len(P) < 4:
            return None
        for q in P:
            G.add(q[0], q[1], lid)
        lines.append(P)
        return P

    if not m.any():
        return lines
    cov = np.zeros_like(m)
    rpx = max(1, int(round(d_sep * ppmm)))
    for _ in range(6):
        if lines:     # pixels still far from every line get new seeds
            cov[:] = False
            for P in lines:
                cov[np.clip((P[:, 1] * ppmm).astype(int), 0, H - 1),
                    np.clip((P[:, 0] * ppmm).astype(int), 0, W - 1)] = True
            free = m & (ndi.distance_transform_edt(~cov) > rpx * 1.2)
        else:
            free = m & (ndi.distance_transform_edt(m) > 1)
            if not free.any():
                free = m
        fy, fx = np.nonzero(free)
        if len(fx) == 0:
            break
        pick = rng.permutation(len(fx))[:max(1, len(fx) // 40 + 1)]
        queue = [((fx[k] + 0.5) / ppmm, (fy[k] + 0.5) / ppmm) for k in pick]
        while queue:
            P = try_seed(*queue.pop())
            if P is None:
                continue
            for k in range(0, len(P), 3):      # seeds beside the new line
                tx, ty = F.at(*P[k])
                for s in (1, -1):
                    queue.append((P[k][0] - s * ty * d_sep, P[k][1] + s * tx * d_sep))
    return lines


def _at(P, cl, s):
    return np.array([np.interp(s, cl, P[:, 0]), np.interp(s, cl, P[:, 1])])


def cut(P, rng, Lmin=STITCH_MIN, Lmax=STITCH_MAX, tol=0.2):
    """needle points along polyline P: random lengths, random first stitch, every
    stitch close (tol mm) to the curve"""
    cl = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(P, axis=0).T))])
    S = cl[-1]
    idx = np.arange(len(P))
    if S < 0.6:
        return [P[0], P[-1]]
    pos = [0.0]
    first = max(0.8, rng.uniform(0.25, 1.0) * Lmax)
    while True:
        t = pos[-1] + (rng.uniform(Lmin, Lmax) if len(pos) > 1 else first)
        while t - pos[-1] > 0.8:           # shorten while the curve bends away from the chord
            ia = int(math.floor(np.interp(pos[-1], cl, idx))); ib = int(math.ceil(np.interp(min(t, S), cl, idx)))
            A = _at(P, cl, pos[-1]); B = _at(P, cl, min(t, S))
            mid = P[ia:ib + 1]
            ch = B - A
            dev = (np.abs((mid[:, 0] - A[0]) * ch[1] - (mid[:, 1] - A[1]) * ch[0]).max()
                   / (np.hypot(*ch) + 1e-9)) if len(mid) else 0
            if dev <= tol:
                break
            t = pos[-1] + 0.7 * (t - pos[-1])
        if S - t < 0.7:
            if S - pos[-1] > Lmax * 1.1:
                pos.append((pos[-1] + S) / 2)
            pos.append(S)
            break
        pos.append(t)
    return [_at(P, cl, p) for p in pos]


# ----------------------------------------------------------------------------
# 3. knots for small round areas
# ----------------------------------------------------------------------------
def split_compact(m, ppmm, max_area=200.0, max_elong=1.6, min_area=12.0, min_solid=0.8):
    """(long-and-short part, knot part): round solid pieces (centres, berries) get knots"""
    from skimage.morphology import convex_hull_image
    lab, _ = ndi.label(m)
    kn = np.zeros_like(m)
    for i, sl in enumerate(ndi.find_objects(lab), 1):
        piece = lab[sl] == i
        a = piece.sum() / ppmm ** 2
        if a < min_area or a > max_area:
            continue
        ys, xs = np.nonzero(piece)
        ev = np.linalg.eigvalsh(np.cov(np.vstack([xs, ys])) + 1e-9)
        if (math.sqrt(ev[1] / ev[0]) <= max_elong
                and piece.sum() / max(1, convex_hull_image(piece).sum()) >= min_solid):
            kn[sl] |= piece
    return m & ~kn, kn


def knots(m, ppmm, rng, spacing=KNOT_SPACING, r=KNOT_R):
    """imitation French knots packed in m: small double pentagrams (see _knot).
    Knots are placed so that no needle hole comes closer than KNOT_HOLE_GAP to a hole
    of a knot already placed: the fabric is never pierced twice in the same spot."""
    if not m.any():
        return []
    er = ndi.binary_erosion(m, iterations=max(1, int(0.7 * r * ppmm)))
    if not er.any():
        er = m
    H, W = er.shape
    holes = Grid(max(KNOT_HOLE_GAP, 0.5))
    out = []
    # hexagonal grid with a random offset and a little jitter: packs like French knots do
    ox, oy = rng.uniform(0, spacing, 2)
    rows = np.arange(oy, H / ppmm, spacing * math.sqrt(3) / 2)
    cand = [(x + (i % 2) * spacing / 2, y) for i, y in enumerate(rows)
            for x in np.arange(ox, W / ppmm, spacing)]
    for x, y in cand:
        x += rng.uniform(-0.03, 0.03) * spacing; y += rng.uniform(-0.03, 0.03) * spacing
        iy, ix = int(y * ppmm), int(x * ppmm)
        if not (0 <= iy < H and 0 <= ix < W and er[iy, ix]):
            continue
        for _ in range(12):                    # turn it until it keeps clear of nearby holes
            seq = _knot(x, y, r, rng)
            if not any(holes.near(px, py, KNOT_HOLE_GAP) for px, py in seq):
                break
        else:
            continue
        for px, py in seq:
            holes.add(px, py, 0)
        out.append(seq)
    return out


# ----------------------------------------------------------------------------
# 3b. open patterned fillings: trellis and seeding
# ----------------------------------------------------------------------------
def plain_areas(cl, ppmm, mode='auto', min_area=40.0, max_area=300.0, min_width=6.0, min_bare=0.75,
                large_from=120.0, large_width=8.0, min_solid=0.75):
    """{kind: mask} for the open fillings (kinds as in PATTERN_CHOICES). A plain area is
    one piece of one colour that is not part of a shaded shape: most of its border
    touches bare fabric or the outlines, not other colours. auto: the large ones take
    trellis, lattice and brick in turn (largest first, so neighbouring leaves differ, as
    in the book's plates), the middle-sized ones seeding (smooth shapes only); any other
    mode: that filling for every plain area wide enough, whatever its size"""
    out = {k: np.zeros(cl.shape, bool) for k in PATTERN_CHOICES[1:-1]}
    if mode == 'none':
        return out
    r = max(1, int(round(0.5 * ppmm)))
    large = []
    for c in sorted(set(np.unique(cl).tolist()) - {-1}):
        lab, _ = ndi.label(cl == c)
        for i, sl in enumerate(ndi.find_objects(lab), 1):
            sl2 = tuple(slice(max(0, s.start - r - 1), s.stop + r + 1) for s in sl)
            piece = lab[sl2] == i
            a = piece.sum() / ppmm ** 2
            if a < min_area:
                continue
            width = 2 * ndi.distance_transform_edt(piece).max() / ppmm
            if width < min_width:
                continue
            if mode == 'auto':        # ragged, branchy shapes look messy with open fillings
                from skimage.morphology import convex_hull_image
                if piece.sum() / max(1, convex_hull_image(piece).sum()) < min_solid:
                    continue
            around = cl[sl2][ndi.binary_dilation(piece, iterations=r) & ~piece]
            if len(around) == 0 or (around < 0).mean() < min_bare:
                continue
            if mode != 'auto':
                out[mode][sl2] |= piece
            elif a >= large_from and width >= large_width:
                large.append((a, sl2, piece))      # large plain areas, any size
            elif a <= max_area:
                out['seeding'][sl2] |= piece
    for k, (a, sl2, piece) in enumerate(sorted(large, key=lambda t: -t[0])):
        out[LARGE_PATTERNS[k % len(LARGE_PATTERNS)]][sl2] |= piece
    return out


def _lines_in(m, ppmm, angle, spacing, rng, v0=None):
    """straight lines at `angle` (degrees), `spacing` mm apart, clipped to m; [(A, B)] mm.
    v0: offset of the first line along the normal (mm), else random"""
    H, W = m.shape
    a = math.radians(angle)
    d = np.array([math.cos(a), math.sin(a)]); n = np.array([-d[1], d[0]])
    ys, xs = np.nonzero(m)
    P = np.column_stack([xs, ys]) / ppmm
    v = P @ n; u = P @ d
    out = []
    if v0 is None:
        v0 = v.min() + rng.uniform(0.3, 0.7) * spacing
    else:
        v0 = v0 + math.ceil((v.min() - v0) / spacing) * spacing
    h = 0.5 / ppmm
    for vv in np.arange(v0, v.max(), spacing):
        uu = np.arange(u.min() - 1, u.max() + 1, h)
        pts = np.outer(uu, d) + vv * n
        jj = np.clip((pts[:, 0] * ppmm).astype(int), 0, W - 1); ii = np.clip((pts[:, 1] * ppmm).astype(int), 0, H - 1)
        inm = m[ii, jj] & (pts[:, 0] >= 0) & (pts[:, 1] >= 0) & (pts[:, 0] < W / ppmm) & (pts[:, 1] < H / ppmm)
        rr = np.diff(np.concatenate([[0], inm.astype(np.int8), [0]]))
        for s, e in zip(np.flatnonzero(rr == 1), np.flatnonzero(rr == -1)):
            if (e - s) * h >= 1.5:
                out.append((pts[s], pts[e - 1]))
    return out


def _grid(m, ppmm, rng, spacing, max_stitch=5.0):
    """laid threads of a diagonal grid inside m (eroded a little). Returns (laid lines
    as needle-point lists, crossings [(X, unit dir 1, unit dir 2)], square centres
    [(X, parity)]); parity alternates like a chess board"""
    er = ndi.binary_erosion(m, iterations=max(1, int(0.35 * ppmm)))
    if not er.any():
        return [], [], []
    H, W = er.shape
    base = rng.uniform(-10, 10)
    laid, fam = [], []
    for ang in (45 + base, -45 + base):
        a = math.radians(ang)
        d = np.array([math.cos(a), math.sin(a)]); n = np.array([-d[1], d[0]])
        v0 = rng.uniform(0, spacing)
        for A, B in _lines_in(er, ppmm, ang, spacing, rng, v0=v0):
            L = float(np.hypot(*(B - A)))
            k = max(1, int(math.ceil(L / max_stitch)))
            laid.append([tuple(A + (B - A) * t) for t in np.linspace(0, 1, k + 1)])
        fam.append((d, n, v0))
    (d1, n1, o1), (d2, n2, o2) = fam
    M = np.array([n1, n2]); Mi = np.linalg.inv(M)
    ys, xs = np.nonzero(er)
    P = np.column_stack([xs, ys]) / ppmm
    v1, v2 = P @ n1, P @ n2
    def ok(X):
        j, i = int(X[0] * ppmm), int(X[1] * ppmm)
        return 0 <= i < H and 0 <= j < W and er[i, j]
    cross, cent = [], []
    k1s = range(int(math.floor((v1.min() - o1) / spacing)), int(math.ceil((v1.max() - o1) / spacing)) + 1)
    k2s = range(int(math.floor((v2.min() - o2) / spacing)), int(math.ceil((v2.max() - o2) / spacing)) + 1)
    for k1 in k1s:
        for k2 in k2s:
            X = Mi @ np.array([o1 + k1 * spacing, o2 + k2 * spacing])
            if ok(X):
                cross.append((X, d1, d2))
            C = Mi @ np.array([o1 + (k1 + 0.5) * spacing, o2 + (k2 + 0.5) * spacing])
            if ok(C):
                cent.append((C, (k1 + k2) % 2))
    return laid, cross, cent


def _cross(X, d1, d2, r):
    """a small cross stitch over X along the bisectors of d1 and d2"""
    b1 = d1 + d2; b1 = b1 / np.hypot(*b1); b2 = d1 - d2; b2 = b2 / np.hypot(*b2)
    # arm 1, back to the centre over its own thread, arm 2: a clean "x" with no
    # diagonal link stitch between the arms
    return [tuple(X - b1 * r), tuple(X + b1 * r), tuple(X), tuple(X - b2 * r), tuple(X + b2 * r)]


def _knot(x, y, r, rng):
    """imitation French knot: two five-point stars ({5/2} star polygons) on a circle of
    radius r, the second turned 36 degrees. Every stitch is a chord of 1.3-1.5 mm through
    the middle, so the thread piles up in the centre while the needle only goes in on the
    circle, each hole once (the two start holes twice). The old 5-spoke star went
    in and out of the centre 6 times with 0.45 mm stitches: the top thread could not
    lock on such short stitches (loops on the back) and the same piece of thread was
    sawn back and forth in the needle eye until it frayed and broke."""
    a0 = rng.uniform(0, 2 * math.pi)
    seq = []
    for a1 in (a0, a0 + 3 * math.pi / 5):          # second star starts 108 deg on: 1.4 mm hop
        for j in range(6):
            a = a1 + j * 4 * math.pi / 5
            seq.append((x + r * math.cos(a), y + r * math.sin(a)))
    return seq


def trellis(m, ppmm, rng, spacing=3.2, tie=0.45):
    """trellis (plate 17): laid threads in a diagonal grid, each crossing tied with a
    small cross stitch, and a cross stitch in the centre of every other square.
    Returns (laid lines, ties) as needle-point lists; ties are sewn on top"""
    if not m.any():
        return [], []
    laid, cross, cent = _grid(m, ppmm, rng, spacing)
    ties = [_cross(X, a, b, tie) for X, a, b in cross]
    if cross:
        _, a, b = cross[0]
        ties += [_cross(C, a + b, a - b, 0.55) for C, par in cent if par == 0]   # upright "+" in the square
    return laid, ties


def lattice(m, ppmm, rng, spacing=3.2, r=KNOT_R):
    """lattice couched with French knots (plates 3 and 18): the trellis grid, a knot
    tying every crossing and a knot in the centre of every other square"""
    if not m.any():
        return [], []
    laid, cross, cent = _grid(m, ppmm, rng, spacing)
    tops = [_knot(X[0], X[1], r, rng) for X, _, _ in cross]
    tops += [_knot(C[0], C[1], r, rng) for C, par in cent if par == 0]
    return laid, tops


def brick(m, ppmm, rng, length=2.8, height=1.2, gap=1.0, row_gap=1.0, step=0.4):
    """open brick filling (plate 10): small satin blocks (`length` x `height` mm, short
    zigzag stitches across the height) in rows along the long axis of the area, every
    other row shifted half a brick"""
    if not m.any():
        return []
    er = ndi.binary_erosion(m, iterations=max(1, int(0.4 * ppmm)))
    if not er.any():
        return []
    H, W = er.shape
    ys, xs = np.nonzero(er)
    P = (np.column_stack([xs, ys]) + 0.5) / ppmm
    c0 = P.mean(0)
    w, V = np.linalg.eigh(np.cov((P - c0).T))
    d = V[:, 1]; n = np.array([-d[1], d[0]])          # rows along the long axis
    u = (P - c0) @ d; v = (P - c0) @ n
    pitch_u = length + gap; pitch_v = height + row_gap
    def inside(Q):
        j, i = int(Q[0] * ppmm), int(Q[1] * ppmm)
        return 0 <= i < H and 0 <= j < W and er[i, j]
    out = []
    v0 = v.min() + rng.uniform(0, pitch_v)
    u0 = rng.uniform(0, pitch_u)
    for ri, vv in enumerate(np.arange(v0, v.max(), pitch_v)):
        shift = u0 + (pitch_u / 2 if ri % 2 else 0)
        for uu in np.arange(u.min() - pitch_u + (shift % pitch_u), u.max(), pitch_u):
            k = max(4, int(round(2 * length / step)))
            # satin block: zigzag between the two long sides, one stitch per half step
            pts = [c0 + d * t + n * (vv + (-1 if j % 2 == 0 else 1) * height / 2)
                   for j, t in enumerate(np.linspace(uu, uu + length, k + 1))]
            # keep only whole bricks inside the area
            if all(inside(q) for q in pts[::3] + [pts[-1]]):
                out.append([tuple(q) for q in pts])
    return out


def seeding(m, ppmm, rng, spacing=1.7, L=1.3, gap=0.35):
    """seeding: pairs of short parallel stitches at random angles, scattered over m"""
    if not m.any():
        return []
    er = ndi.binary_erosion(m, iterations=max(1, int(0.5 * ppmm)))
    if not er.any():
        er = m
    ys, xs = np.nonzero(er)
    G = Grid(spacing)
    out = []
    for k in rng.permutation(len(xs)):
        x = (xs[k] + 0.5) / ppmm; y = (ys[k] + 0.5) / ppmm
        if G.near(x, y, spacing):
            continue
        G.add(x, y, 0)
        a = rng.uniform(0, math.pi)
        d = np.array([math.cos(a), math.sin(a)]) * L / 2; n = np.array([-d[1], d[0]]) / (L / 2) * gap / 2
        c = np.array([x, y])
        # forward, step aside, back: two side-by-side stitches, start and end close together
        out.append([tuple(c - d - n), tuple(c + d - n), tuple(c + d + n), tuple(c - d + n)])
    return out


# ----------------------------------------------------------------------------
# 4. sewing order and route
# ----------------------------------------------------------------------------
def sew_blocks(cl, order, ppmm, max_area=400.0, min_cover=0.9):
    """[(colour, mask, is_spot)] in sewing order. Pieces of the colour sewn last that
    lie inside other colours (spots) become one block sewn before the first of the
    colours around them, so the travel between spots hides under those colours."""
    pos = {c: i for i, c in enumerate(order)}
    rest = {c: (cl == c) for c in order}
    blocks = []
    if order:
        c = order[-1]
        spot = np.zeros(cl.shape, bool); first_host = None
        r = max(1, int(round(0.5 * ppmm)))
        lab, _ = ndi.label(cl == c)
        for i, sl in enumerate(ndi.find_objects(lab), 1):
            sl2 = tuple(slice(max(0, s.start - r - 1), s.stop + r + 1) for s in sl)
            piece = lab[sl2] == i
            if piece.sum() / ppmm ** 2 > max_area:
                continue
            around = cl[sl2][ndi.binary_dilation(piece, iterations=r) & ~piece]
            if len(around) == 0 or (around < 0).mean() > 1 - min_cover:
                continue
            ring = [int(v) for v in np.unique(around) if v >= 0 and v != c]
            if not ring:
                continue
            h = min(pos[v] for v in ring)
            first_host = h if first_host is None else min(first_host, h)
            spot[sl2] |= piece
            rest[c][sl2] &= ~piece
    for h in order:
        if order and spot.any() and pos[h] == first_host:
            blocks.append((order[-1], spot, True))
        blocks.append((h, rest[h], False))
    return blocks


def _chord_off(pts, a, b):
    """largest distance of the points pts (N,2) from the segment a-b"""
    if not len(pts):
        return 0.0
    d = b - a
    L2 = float(d @ d)
    t = np.clip(((pts - a) @ d) / L2, 0, 1) if L2 > 0 else np.zeros(len(pts))
    return float(np.hypot(*(pts - a - t[:, None] * d).T).max())


def _travel_points(cur, pos, path, end, step, tol, min_len=0.4):
    """travel stitches along path (cells, mm) from pos to end: about `step` long, shorter
    where the path bends, so that no stitch strays more than tol from the path"""
    last = np.asarray(pos, float)
    pts = np.vstack([path, end[None, :]])
    k0 = 0                   # path points since the last needle point
    for k in range(len(pts)):
        q = pts[k]
        if k > k0 and _chord_off(pts[k0:k], last, q) > tol:
            p = pts[k - 1]
            if np.hypot(*(p - last)) >= min_len:
                cur.append((p[0], p[1], 'travel')); last = p; k0 = k
        if k < len(pts) - 1 and np.hypot(*(q - last)) >= step:
            cur.append((q[0], q[1], 'travel')); last = q; k0 = k + 1


def route(lines, cost, ppmm_c, start, max_hop=1.0, step=2.0, own=None, sewn_cost=3.0,
          visible=None, max_visible=MAX_VISIBLE_TRAVEL, join=False, sewn_vis=0.2, covered=None,
          chord_tol=None):
    """chain the stitch lines of one block into runs (a trim between runs).
    Greedy nearest free end; a longer hop follows the cheapest path through `cost`
    (inf = never) and is taken when at most max_visible mm of it shows.
    join=True: the thread is already at `start` (end of an earlier run); the first
    run then starts with travel from there when possible, and route() returns
    (runs, pos, joined) where joined says whether runs[0] continues that run.
    sewn_vis: how much of travel over own stitches sewn already shows (1.0: all of it);
    covered: cells where travel stays hidden even over own stitches (under the lines sewn on top);
    chord_tol (mm): a travel stitch never strays more than this from the path it follows
    (shorter stitches on curves), so travel under a thin line stays under it."""
    from skimage.graph import MCP_Geometric
    if not lines:
        return ([], start, False) if join else ([], start)
    cost = cost.copy()
    joined = None
    E = np.array([[l[0], l[-1]] for l in lines], float)
    free = np.ones(len(lines), bool)
    pos = np.array(start, float)
    runs, cur = [], []
    H, W = cost.shape
    _, (NI, NJ) = ndi.distance_transform_edt(~np.isfinite(cost), return_indices=True)

    def cell(p):     # nearest cell that travel may use
        i, j = min(H - 1, max(0, int(p[1] * ppmm_c))), min(W - 1, max(0, int(p[0] * ppmm_c)))
        return int(NI[i, j]), int(NJ[i, j])

    while free.any():
        d0 = np.hypot(*(E[:, 0] - pos).T); d1 = np.hypot(*(E[:, 1] - pos).T)
        d0[~free] = np.inf; d1[~free] = np.inf
        i = int(np.argmin(np.minimum(d0, d1)))
        rev = d1[i] < d0[i]
        path = None
        hop_ok = bool(cur) or (join and joined is None)
        if not hop_ok:
            pass
        elif min(d0[i], d1[i]) > max_hop:
            mcp = MCP_Geometric(cost, fully_connected=True)
            acc, _ = mcp.find_costs([cell(pos)])
            best = None
            for k in np.flatnonzero(free):
                for e in (0, 1):
                    cc = acc[cell(E[k, e])]
                    if np.isfinite(cc) and (best is None or cc < best[0]):
                        best = (cc, k, e)
            if best is not None:
                _, k, e = best
                tb = np.array(mcp.traceback(cell(E[k, e])))
                vis = 0.0
                if visible is not None:
                    on_sewn = cost[tb[:, 0], tb[:, 1]] == sewn_cost     # along own stitches: barely shows
                    vis = ((visible[tb[:, 0], tb[:, 1]] & ~on_sewn).sum() + sewn_vis * on_sewn.sum()) / ppmm_c
                if vis <= max_visible:
                    path = tb.astype(float)[:, ::-1] / ppmm_c + 0.5 / ppmm_c
                    i, rev = k, (e == 1)
            if path is None:
                if cur:
                    runs.append(cur)
                cur = []
                if joined is None:
                    joined = False
        l = lines[i][::-1] if rev else lines[i]
        free[i] = False
        if joined is None:
            joined = join
        if path is not None:
            if chord_tol:
                _travel_points(cur, pos, path[1:], np.asarray(l[0][:2], float), step, chord_tol)
            else:
                last = pos
                for q in path[1:]:
                    if np.hypot(*(q - last)) >= step:
                        cur.append((q[0], q[1], 'travel')); last = q
        cur.append((l[0][0], l[0][1], 'stitch'))
        for q in l[1:]:
            cur.append((q[0], q[1], 'stitch'))
        pos = np.array(l[-1], float)
        if own is not None and len(l) > 1:     # own colour now sewn here: travel on it would show a bit
            P = np.asarray(l, float)[:, :2]
            t = np.linspace(0, 1, max(2, int(np.hypot(*np.diff(P, axis=0).T).sum() * ppmm_c * 2)))
            Q = (P[:-1, None, :] + (P[1:] - P[:-1])[:, None, :] * t[None, :, None]).reshape(-1, 2)
            qi = np.clip((Q[:, 1] * ppmm_c).astype(int), 0, H - 1); qj = np.clip((Q[:, 0] * ppmm_c).astype(int), 0, W - 1)
            ci, cj = NI[qi, qj], NJ[qi, qj]
            hit = own[ci, cj]
            if covered is not None:
                hit &= ~covered[ci, cj]
            cost[ci[hit], cj[hit]] = sewn_cost
    runs.append(cur)
    return (runs, tuple(pos), bool(joined)) if join else (runs, tuple(pos))


# ----------------------------------------------------------------------------
# 5. build
# ----------------------------------------------------------------------------
def build(args):
    """returns pattern, preview points, thread index per point, palette hex, stats, label map, field"""
    import cv2
    t0 = time.time()
    ppmm = 8
    svg = args.input
    groups = handfill.fill_groups(svg, args.fills_layer)
    opolys = None
    if args.crewel_outline and layers.has_layer(svg, args.layer):
        opolys, _ = raster.outline_polygons(svg, args.layer)
    bbox = getattr(args, 'bbox', None)      # set for one hooping of a large design (hooping.py)
    if bbox is None:
        allp = np.vstack([p for _, ps in groups for p in ps] + (list(opolys) if opolys else []))
        bbox = (*allp.min(0), *allp.max(0))
    match = getattr(args, 'outline_match', 'off') or 'off'
    close_under = False
    if opolys and match != 'off':
        # the lines are sewn in the colours of their areas: the black of the line art (kept in the
        # fills of a traced drawing) is no colour of its own, the areas round it grow in under it
        ink = layers.ink_colours([g[0] for g in groups])
        if ink and len(ink) < len({g[0] for g in groups}):
            groups = [g for g in groups if g[0] not in ink]
            close_under = True
    cl, palette, w_mm, h_mm, under = handfill.label_map(groups, args.size, ppmm, max(1, args.crewel_colors), getattr(args, 'crewel_min_area', None) or 6.0, 0.3,
                                                        args.seed, bbox, opolys, close_under=close_under)
    if under is None:
        under = np.zeros(cl.shape, bool)
    r = int(round(1.0 * ppmm))
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    gap = (cv2.morphologyEx(np.pad((cl >= 0).astype(np.uint8), r), cv2.MORPH_CLOSE, ker)[r:-r, r:-r] > 0) & (cl < 0)
    flow = getattr(args, 'crewel_flow', 'colours')
    if flow == 'lines':
        T = part_axes(flow_field(cl, ppmm, lines=under), cl, under, ppmm)
    elif flow == 'across' and under is not None:
        # the colour borders bend the rows into arcs at the ends of a part; the lines only split
        # the shape into parts, the rows cross them
        T = part_axes(flow_field(cl, ppmm), cl, under, ppmm, edge=0.0, ramp=ACROSS_RAMP, most=ACROSS_MOST, across=True)
    else:
        T = flow_field(cl, ppmm)
    tat = getattr(args, 'crewel_tatami', False)
    part_lab = None
    if tat:
        # a machine tatami: straight rows, one direction per part (not a flowing field)
        part_lab, T = tatami_parts(cl, under, ppmm, across=(flow == 'across'),
                                   fishbone=getattr(args, 'crewel_leaves', 'off') == 'fishbone')
    elif getattr(args, 'crewel_leaves', 'off') == 'fishbone':
        T = fishbone_field(T, cl, ppmm, under)
    F = Field(T, ppmm)
    inside = cl >= 0
    fuzz = max(0.0, float(getattr(args, 'crewel_fuzz', 0.0) or 0.0))
    rows = float(getattr(args, 'crewel_rows', ROW_SPACING) or ROW_SPACING)
    s_max = float(getattr(args, 'crewel_stitch', STITCH_MAX) or STITCH_MAX)
    s_max = min(max(s_max, 1.5), 8.0)
    # a set longest stitch evens the stitches out (1 mm shorter at most): a regular, tatami-like texture
    s_min = STITCH_MIN if s_max == STITCH_MAX else max(1.0, s_max - 1.0)
    if rows < 0.25:
        raise SystemExit('--crewel-rows must be >= 0.25 mm')
    if fuzz > 0:
        # feathered edge: rows may end in a band of bare fabric round the design
        band = (ndi.distance_transform_edt(~inside) <= fuzz * ppmm) & ~inside
        end_ok = inside | band
    else:
        end_ok = inside
    rng = np.random.default_rng(args.seed)
    open_m = plain_areas(cl, ppmm, getattr(args, 'crewel_pattern', 'auto'))
    open_all = np.zeros(cl.shape, bool)     # open fillings: fabric shows, no overshoot into them
    for v_ in open_m.values():
        open_all |= v_
    shade = int(getattr(args, 'crewel_shade', 0) or 0)
    shade_info = {}
    if shade >= 2:
        # tones inside every part (Jacobean shading); the directions above come from the flat
        # colours, so the stitches cross the tone borders as in long-and-short shading
        import shading
        lv = leaves(cl, ppmm, under if under.any() else None) if getattr(args, 'crewel_leaves', 'off') == 'fishbone' else None
        cl, palette, shade_info = shading.bands(cl, palette, ppmm, under, shade, args.seed, keep=open_all, leaves=lv,
                                                    min_piece=max(shading.MIN_PIECE, getattr(args, 'crewel_min_area', None) or 0))
        for k_ in list(open_m):
            open_m[k_] = open_m[k_] & (cl >= 0)
    order = sorted(range(len(palette)), key=lambda c: -common.rgb_to_lab(palette[c])[0][0])   # light to dark
    blocks = sew_blocks(cl, order, ppmm)

    pc = 4; f = ppmm // pc
    def small(a):
        return a[::f, ::f]

    U = 10.0
    cx, cy = w_mm / 2 + 1.0, h_mm / 2 + 1.0
    pat = pe.EmbPattern()
    sp, ti_, pal_hex = [], [], []
    stats = dict(stitches_planned=0, trims=0, travel_stitches=0, knot_mm2=0, blocks=0,
                 spot_block=any(b[2] for b in blocks), width_mm=w_mm, height_mm=h_mm,
                 travel_mm=0.0, travel_hidden_mm=0.0, palette=[],
                 **{k + '_mm2': round(float(v_.sum()) / ppmm ** 2) for k, v_ in open_m.items()})
    if shade_info.get('tones'):
        stats['shade_tones'] = shade_info['tones']; stats['shade_new_threads'] = shade_info['new_threads']
    def emit(runs, col, m, hidden, is_spot, base=False):
        """one thread colour block: runs joined by tie-off + trim + jump"""
        if pal_hex:
            pat.add_command(pe.COLOR_CHANGE)
        pat.add_thread({'color': (col[0] << 16) | (col[1] << 8) | col[2], 'hex': common.hex_color(col),
                        'name': f'Thread {len(pal_hex) + 1}' + (' base' if base else '')})
        pal_hex.append(common.hex_color(col)); idx = len(pal_hex) - 1
        for ri, run in enumerate(runs):
            if ri > 0:
                pat.add_command(pe.TRIM)           # between pieces; a colour change cuts anyway
            clean = [run[0]]
            for q in run[1:]:                      # needle points closer than 0.3 mm break thread
                if math.hypot(q[0] - clean[-1][0], q[1] - clean[-1][1]) >= 0.3:
                    clean.append(q)
            pat.add_stitch_absolute(pe.JUMP, (clean[0][0] - cx) * U, (clean[0][1] - cy) * U)
            sp.append((clean[0][0], clean[0][1], 'jump')); ti_.append(idx)
            xy = np.array([q[:2] for q in clean], float)
            # tie-in and tie-off: without them the trim pulls the tail of the last stitch out
            clean = ([(q[0], q[1], 'lock') for q in pesio.lock(xy, True)[:-1]] + clean
                     + [(q[0], q[1], 'lock') for q in pesio.lock(xy, False)])
            for x, y, k in clean:
                pat.add_stitch_absolute(pe.STITCH, (x - cx) * U, (y - cy) * U)
                sp.append((x, y, k)); ti_.append(idx)
        for rr in runs:
            for a, b in zip(rr[:-1], rr[1:]):
                d = math.hypot(b[0] - a[0], b[1] - a[1])
                if b[2] == 'base':
                    stats['base_mm'] += d
                if b[2] == 'travel':
                    stats['travel_mm'] += d
                    py_ = min(cl.shape[0] - 1, int((a[1] + b[1]) / 2 * ppmm))
                    px_ = min(cl.shape[1] - 1, int((a[0] + b[0]) / 2 * ppmm))
                    if hidden[py_, px_]:
                        stats['travel_hidden_mm'] += d
        entry = dict(hex=common.hex_color(col), area_mm2=round(float(m.sum()) / ppmm ** 2, 1),
                     runs=len(runs), spots=bool(is_spot))
        if base:
            entry['base'] = True
        stats['palette'].append(entry)
        stats['travel_stitches'] += sum(1 for rr in runs for q in rr if q[2] == 'travel')
        stats['trims'] += len(runs) - 1
        stats['blocks'] += 1

    base = getattr(args, 'base', 'none') or 'none'
    if base != 'none':
        b_spacing = getattr(args, 'base_spacing', None) or handfill.BASES[base]['spacing']
        if b_spacing < 0.2:
            raise SystemExit('base spacing must be >= 0.2 mm')
        b_tone = handfill.BASE_TONES[getattr(args, 'base_tone', 'same') or 'same']
        b_inset = max(0.0, float(getattr(args, 'base_inset', 0.3) or 0.0))
        stats.update(base=base, base_spacing=b_spacing)
    stats['base_mm'] = 0.0
    pos = (cx, cy)
    for bi, (c, m, is_spot) in enumerate(blocks):
        later = np.zeros(cl.shape, bool); earlier = np.zeros(cl.shape, bool)
        spots_done = np.zeros(cl.shape, bool); same_done = np.zeros(cl.shape, bool)
        for bj, (cj, mj, sj) in enumerate(blocks):
            if bj > bi:
                later |= mj
            elif bj < bi:
                earlier |= mj
                if sj:
                    spots_done |= mj
                if cj == c:
                    same_done |= mj
        if getattr(args, 'crewel_knots', True):
            mlines, mknots = split_compact(m & ~open_all, ppmm)
        else:
            mlines, mknots = m & ~open_all, np.zeros_like(m)
        st_parts = None
        if tat and mlines.any():
            # each part on its own: its rows stay straight and end at its edge (a little over
            # it, so no fabric shows between parts)
            st, st_parts = [], []
            grow = int(round(TATAMI_OVER * ppmm)) + 1
            for p_ in sorted(set(np.unique(part_lab[mlines]).tolist()) - {-1}):
                sub = mlines & (part_lab == p_)
                ys_, xs_ = np.nonzero(sub)
                y0 = max(0, ys_.min() - grow); y1 = ys_.max() + grow + 1
                x0 = max(0, xs_.min() - grow); x1 = xs_.max() + grow + 1
                win = (slice(y0, y1), slice(x0, x1))
                okw = np.zeros(cl.shape, bool)
                okw[win] = (end_ok & ~spots_done & ~open_all)[win]
                one = [[tuple(q) for q in tatami_cut(P, F, s_max, rows)]
                       for P in streamlines(sub, okw, F, ppmm, rng, d_sep=rows, overshoot=TATAMI_OVER,
                                            jitter=False)]
                if one:
                    st += one; st_parts.append(one)
        else:
            st = [[tuple(q) for q in (tatami_cut(P, F, s_max, rows) if tat else cut(P, rng, s_min, s_max))]
                  for P in streamlines(mlines, end_ok & ~spots_done & ~open_all, F, ppmm, rng,
                                       d_sep=rows, overshoot=max(OVERSHOOT, fuzz))] if mlines.any() else []
        st += knots(mknots, ppmm, rng)
        laid, ties = trellis(m & open_m['trellis'], ppmm, rng)
        laid2, tops2 = lattice(m & open_m['lattice'], ppmm, rng)
        laid += laid2; ties += tops2
        st += laid + seeding(m & open_m['seeding'], ppmm, rng) + brick(m & open_m['brick'], ppmm, rng)
        stats['knot_mm2'] += round(mknots.sum() / ppmm ** 2)
        base_lines = []
        if base != 'none' and mlines.any():
            # base under the long-and-short: even rows along the same direction field, kept
            # b_inset inside the edge, no ragged overshoot; small pieces get none
            bm = ndi.distance_transform_edt(np.pad(mlines, 1))[1:-1, 1:-1] > b_inset * ppmm if b_inset > 0 else mlines
            lb, nb = ndi.label(bm)
            if nb:
                sizes = ndi.sum(bm, lb, np.arange(1, nb + 1)) / ppmm ** 2
                bm = np.isin(lb, 1 + np.flatnonzero(sizes >= 4.0))
            if bm.any():
                base_lines = [[tuple(q) for q in cut(P, rng, 2.5, 3.5)]
                              for P in streamlines(bm, bm, F, ppmm, rng, d_sep=b_spacing, overshoot=0.0)]
        if not st and not ties and not base_lines:
            continue
        cost = np.full(small(cl).shape, np.inf)
        cost[small(earlier)] = 6.0                 # on top of sewn colours: visible
        cost[small(gap)] = 40.0                    # narrow bare gaps only
        cost[small(later)] = 1.0                   # under colours sewn later: hidden
        cost[small(m)] = 1.5                       # own area, not sewn yet: covered later
        cost[small(m & open_all)] = 30.0           # open filling: bare fabric shows between stitches
        cost[small(under) & ~small(earlier)] = 1.0     # under the outlines sewn last
        cost[small(under) & small(earlier)] = 1.5
        cost[small(same_done)] = 3.0               # same thread already sewn
        vis = small((earlier & ~same_done) | gap | (m & open_all)) & ~small(under)
        col = tuple(int(v) for v in palette[c])
        later_hide = later | under | (m & ~open_all)
        if base_lines:
            # the base goes first; travel over it is covered by the stitches on top (same colour)
            bcost = cost.copy()
            bcost[small(m & ~open_all)] = 1.0
            bruns, pos = route(base_lines, bcost, pc, pos, visible=vis)
            for rr in bruns:
                rr[:] = [(x, y, 'base' if k == 'stitch' else k) for x, y, k in rr]
            if b_tone:
                lab = common.rgb_to_lab(np.array([col], float))
                lab[0][0] = float(np.clip(lab[0][0] + b_tone, 5, 97))
                bcol = tuple(int(v) for v in np.clip(common.lab_to_rgb(lab)[0], 0, 255))
                emit(bruns, bcol, m, later_hide, False, base=True)
                bruns = []
        else:
            bruns = []
        runs = []
        if st and st_parts:
            # tatami: part after part (nearest next), the rows of a part in turn; travel never
            # crosses rows already sewn (it would show on the flat machine fill): a trim instead
            left = list(st_parts)
            while left:
                E_ = [np.array([q[:2] for l in sp_ for q in (l[0], l[-1])]) for sp_ in left]
                k_ = int(np.argmin([np.hypot(*(e_ - np.array(pos)).T).min() for e_ in E_]))
                part = left.pop(k_)
                kw_ = dict(own=small(m), visible=vis, sewn_cost=TATAMI_SEWN_COST, sewn_vis=1.0, max_visible=TATAMI_VISIBLE,
                           covered=small(under))
                if runs or bruns:
                    prs, pos, joined = route(part, cost, pc, pos, join=True, **kw_)
                else:
                    (prs, pos), joined = route(part, cost, pc, pos, **kw_), False
                if joined and prs:
                    if runs:
                        runs[-1] = runs[-1] + prs[0]
                    else:
                        bruns[-1] = bruns[-1] + prs[0]
                    prs = prs[1:]
                runs += prs
        elif st:
            if bruns:
                runs, pos, joined = route(st, cost, pc, pos, own=small(m), visible=vis, join=True)
                if joined and runs:
                    bruns[-1] = bruns[-1] + runs[0]; runs = runs[1:]
            else:
                # a few start points; keep the route with the fewest trims
                E = np.array([q for l in st for q in (l[0], l[-1])])
                best = None
                for s0 in [pos] + [tuple(E[rng.integers(len(E))]) for _ in range(4)]:
                    runs, p_ = route(st, cost, pc, s0, own=small(m), visible=vis)
                    key = (len(runs), sum(1 for rr in runs for q in rr if q[2] == 'travel'))
                    if best is None or key < best[0]:
                        best = (key, runs, p_)
                    if key[0] == 1:
                        break
                _, runs, pos = best
        runs = bruns + runs
        if ties:     # trellis ties / lattice knots go on top of the laid threads; travel along those threads
            tcost = cost.copy()
            for l in laid:
                for a_, b_ in zip(l[:-1], l[1:]):
                    for u_ in np.linspace(0, 1, 12):
                        q = (np.array(a_) + (np.array(b_) - np.array(a_)) * u_) * pc
                        tcost[min(tcost.shape[0] - 1, int(q[1])), min(tcost.shape[1] - 1, int(q[0]))] = 3.0
            truns, pos, joined = route(ties, tcost, pc, pos, own=small(m), visible=vis, join=bool(runs))
            if joined and runs and truns:
                runs[-1] = runs[-1] + truns[0]; truns = truns[1:]
            runs = runs + truns
        if runs:
            emit(runs, col, m, later_hide, is_spot)
        stats['stitches_planned'] += sum(len(x) - 1 for x in st)
        stats['stitches_planned'] += sum(len(x) - 1 for x in base_lines)
    if not pal_hex:
        raise SystemExit('nothing to embroider in the fills layer')

    if opolys and match != 'off':
        # every piece of a line in (a deeper shade of) the thread of the area it lies in
        import outlinecolour
        o = svg2pes.default_options()
        line = getattr(args, 'line', 'run')
        o.update(line='stem' if line == 'run' else line, deco_step=2.5, bbox=bbox, pearl=0, size=args.size,
                 layer=args.layer, outline_match=match, line_width=getattr(args, 'line_width', 1.0),
                 blob_width=getattr(args, 'blob_width', o['blob_width']))
        a2 = argparse.Namespace(input=svg, output=None, preview=None, no_preview=True, **o)
        a2.outline_skip_outer = not getattr(args, 'crewel_outer', True)
        a2.outline_reuse = True        # a darker thread of the design itself where one is close: fewer spools
        a2.outline_fabric_trim = True  # a line never jumps across bare fabric on top: a trim there
        stats['colors'] = stats['blocks']
        stats['jumps'] = stats['trims']
        rgb = _rgb(cl, palette)
        # after all the areas, one block per thread (same: the area's own thread again)
        cuts = max(0, args.max_trims - stats['trims']) if getattr(args, 'max_trims', 0) else 0
        _, st_o = outlinecolour.append(a2, pat, sp, ti_, stats, rgb, cl >= 0, cuts)
        while pat.stitches and (pat.stitches[-1][2] & pe.COMMAND_MASK) == pe.END:
            pat.stitches.pop()
        pal_hex[:] = [p_['hex'] for p_ in stats['palette']]
        stats['outline_trims'] = st_o['trims']
        if st_o.get('forced_trims'):
            stats['outline_forced_trims'] = st_o['forced_trims']
        stats['trims'] += st_o['trims']
        stats['blocks'] = len(stats['palette'])
    elif opolys:
        o = svg2pes.default_options()
        o.update(line='stem', deco_step=2.5, bbox=bbox, pearl=0, size=args.size, layer=args.layer)
        a2 = argparse.Namespace(input=svg, output=None, preview=None, no_preview=True, **o)
        if getattr(args, 'max_trims', 0):     # long outline bridges over the colours -> trims, within budget
            a2.bridge_cuts = max(0, args.max_trims - stats['trims'])
        pat_o, sp_o, st_o, _ = outlines.build(a2)
        col = common.parse_hex(args.outline_color)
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
        stats['palette'].append(dict(hex=common.hex_color(col), area_mm2=0.0, runs=st_o['runs'], outline=True))
        stats['trims'] += st_o['trims']
        stats['blocks'] += 1
    pat.add_command(pe.END)
    stats['seconds'] = round(time.time() - t0, 1)
    stats['jumps'] = stats['trims']          # same keys as the other colour modes
    stats['colors'] = stats['blocks']
    return pat, sp, ti_, pal_hex, stats, cl, palette, T


def _rgb(cl, palette):
    rgb = np.full(cl.shape + (3,), 255, np.uint8)
    for c in range(len(palette)):
        rgb[cl == c] = palette[c]
    return rgb


def build_fit(args):
    """build() within the trim budget (--max-trims): small colour pieces merged when needed"""
    import budget
    # (a line never crosses bare fabric on top: trims between pieces of a line that lie apart on the
    # fabric are made whatever the budget; merging the design's small pieces would not save them)
    res, _ = budget.fit(build, args, lambda r: r[4]['trims'] - r[4].get('outline_forced_trims', 0),
                        attr='crewel_min_area', start=6.0)
    return res


def convert(svg_path, **options):
    """library entry point (same shape as handfill.convert)"""
    opts, args = svg2pes.mode_args(svg_path, options)
    pat, sp, ti_, pal_hex, stats, cl, palette, T = build_fit(args)
    data = pesio.pes_bytes(pat, stats, opts['threads'])
    return dict(pes=data, stats=stats, stitch_pts=sp, thread_idx=ti_, palette=pal_hex,
                mask=cl >= 0, rgb=_rgb(cl, palette), ppmm=8)


def run_cli(args):
    """svg2pes.py --mode crewel and crewel.py: write the PES and the two previews"""
    out = args.output or os.path.splitext(args.input)[0] + '_crewel.pes'
    pat, sp, ti_, pal_hex, stats, cl, palette, T = build_fit(args)
    pesio.save_pes(pat, stats, out, args.threads)
    print(f'wrote {out}')
    print(f"  size {stats['bbox_mm'][0]:.1f} x {stats['bbox_mm'][1]:.1f} mm, {stats['stitches']} stitches, "
          f"{stats['blocks']} colour blocks {' '.join(pal_hex)}")
    print(f"  trims (besides colour changes): {stats['trims']}, knots {stats['knot_mm2']} mm2, "
          f"max stitch {stats['max_len']:.1f} mm, {stats['seconds']} s")
    print(f"  open fillings mm2: " + ', '.join(f"{k} {stats[k + '_mm2']}" for k in PATTERN_CHOICES[1:-1]))
    print(f"  needle: at most {stats['needle_hits_max']} hits in one 0.3 mm spot, "
          f"{stats['spots_hit_6plus']} spots hit 6+ times (knot centres)")
    pesio.print_threads(stats)
    if not args.no_preview:
        base = os.path.splitext(args.preview or out)[0]
        if base.endswith('_preview'):
            base = base[:-8]
        handfill.preview(sp, ti_, pal_hex, cl.shape, 8, base + '_preview.png', fabric=common.fabric_rgb(getattr(args, 'fabric', 'light')),
                         title=f"{os.path.basename(out)}: {stats['stitches']} st, {stats['blocks']} colour blocks, "
                               f"{stats['trims']} trims")
        directions_png(cl, palette, T, 8, base + '_directions.png')
        print(f'previews {base}_preview.png, {base}_directions.png')


def directions_png(cl, palette, T, ppmm, path, step_mm=1.6, scale=10):
    """stitch direction preview: short dark field lines on a pale colour map"""
    import cv2
    h, w = cl.shape
    rgb = np.full(cl.shape + (3,), 255, np.uint8)
    for c in range(len(palette)):
        rgb[cl == c] = (np.array(palette[c]) * 0.35 + 255 * 0.65).astype(np.uint8)
    img = cv2.resize(rgb[:, :, ::-1], (int(w / ppmm * scale), int(h / ppmm * scale)),
                     interpolation=cv2.INTER_NEAREST)
    F = Field(T, ppmm)
    for y in np.arange(step_mm / 2, h / ppmm, step_mm):
        for x in np.arange(step_mm / 2, w / ppmm, step_mm):
            if cl[int(y * ppmm), int(x * ppmm)] < 0:
                continue
            pts = F.trace(x, y, 0.7 * step_mm, 1, 3)[::-1] + F.trace(x, y, 0.7 * step_mm, -1, 3)[1:]
            cv2.polylines(img, [(np.array(pts) * scale * 16).astype(np.int32)], False, (40, 40, 40), 1,
                          cv2.LINE_AA, 4)
    cv2.imwrite(path, img)


def main():
    ap = svg2pes.build_parser()
    ap.description = __doc__
    args = ap.parse_args()
    args.mode = 'crewel'
    tmp = svg2pes.prepare_layers(args)
    try:
        run_cli(args)
    finally:
        if tmp:
            os.remove(tmp)


if __name__ == '__main__':
    main()
