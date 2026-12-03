"""
crossstitch.py - machine cross-stitch from the *fills* layer, outlines on top.

The picture is cut into a square grid; one cell is one cross. The stair-steps
stay on purpose: the piece should look like cross-stitch.

  full cross   both diagonals of the cell
  half cross   one diagonal ("/"): the fabric shows through, so the same thread
               reads lighter on light fabric and darker on dark fabric
  knot         an area too small for the grid becomes an imitation French knot:
               a tiny star of short stitches whose needle holes sit on a circle
  outlines     the outlines layer as running stitch over the crosses, free of
               the grid (the usual svg2pes route); they carry the fine detail

No quarter or three-quarter crosses: they would put too many needle holes into
one spot.

At most --colors threads (default 4). Every thread gives two tones (full and
half cross) and the bare fabric is one more, so 4 threads give 9 tones. The
design is worked out for the fabric colour: for every colour of the picture the
program takes the thread itself (full cross), the thread mixed with the fabric (half
cross: it covers about 0.57 of what a full cross covers) or the bare fabric,
whichever comes closest;
the thread colours themselves are fitted the same way. A light and a dark fabric
therefore get different threads and a different full / half split.

Sewing order inside a thread: all "/" legs as straight diagonal lines, then all
"\\" legs on top, so every cross has the same leg on top. Moves between the
lines run along cell edges of the same thread; anything farther is a jump with
a trim.

    python crossstitch.py flower.svg                  # -> flower_cross_light.pes, flower_cross_dark.pes + previews
    python crossstitch.py flower.svg --fabric dark --cross 2.2
    python svg2pes.py flower.svg --mode cross         # same, through the main CLI

Pure Python (numpy / scipy / scikit-image / opencv-headless / pyembroidery).
"""
import argparse
import io
import itertools
import math
import os
from collections import Counter, deque

import numpy as np
from scipy import ndimage as ndi

import pyembroidery as pe

import handfill
import svg2pes

FABRICS = {'light': (244, 240, 230), 'dark': (32, 36, 44)}
OUTLINE_ON = {'light': '#1b1b1b', 'dark': '#f3efe6'}   # used when --outline-color is left at its default
THREAD_MM = 0.4            # width of one pass of 40 wt thread lying on the fabric
EXTRA_PASS = 0.6           # every further pass over the same leg widens it by this share
HALF_PENALTY = 2.0         # dE^2 added to a half cross, so equal matches fall to the full cross
BARE_DE = 8.0              # a colour this close to the fabric (dE) may stay unsewn
MAX_TRAVEL = 4             # longest move along cell edges between two lines, in cells
SPECK_MM2 = 0.4            # areas smaller than this are noise, not knots
DESIGN_COLOURS = 24        # colours of the picture kept before the threads are fitted

# options added to the svg2pes parser (dest names); the web UI shows them only in this mode
OPTION_DESTS = ('fabric', 'cross', 'cross_passes', 'knot_area')


def add_arguments(ap):
    g = ap.add_argument_group('cross-stitch mode (--mode cross)')
    g.add_argument('--fabric', choices=['light', 'dark', 'both'], default='both',
                   help='fabric the design is worked out for; both = two files (default)')
    g.add_argument('--cross', type=float, default=2.0,
                   help='size of one cross, mm (default 2.0: about 47 crosses across the 4x4" hoop)')
    g.add_argument('--cross-passes', type=int, choices=[1, 2, 3], default=2,
                   help='times every leg is sewn; 2 looks like hand floss (default 2)')
    g.add_argument('--knot-area', type=float, default=None,
                   help='areas smaller than this become a knot, mm2 (default: 1.5 cells)')


# ----------------------------------------------------------------------------
# 1. tones: thread over fabric
# ----------------------------------------------------------------------------
def _lin(rgb):
    v = np.asarray(rgb, float) / 255.0
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


def _srgb(lin):
    v = np.clip(np.asarray(lin, float), 0, 1)
    return np.clip(np.where(v <= 0.0031308, v * 12.92, 1.055 * v ** (1 / 2.4) - 0.055) * 255, 0, 255)


def coverage(cell, passes):
    """share of a cell hidden by the thread: (full cross, half cross)"""
    w = THREAD_MM * (1 + EXTRA_PASS * (passes - 1))
    t = min(w / math.sqrt(2) / cell, 1.0)
    half = 1 - (1 - t) ** 2
    full = min(1.0, 2 * half - (w / cell) ** 2)
    return full, half


def _tones(T, F, a_full, a_half):
    """CIELAB of every tone: full cross per thread, half cross per thread, bare fabric"""
    P = np.vstack([a_full * T + (1 - a_full) * F, a_half * T + (1 - a_half) * F, F[None]])
    return handfill._lab(_srgb(P))


def _fit(X_lab, X_lin, w, F, T, a_full, a_half):
    k = len(T)
    coef = np.r_[np.full(k, a_full), np.full(k, a_half)]
    a = None
    for _ in range(60):
        d = ((X_lab[:, None] - _tones(T, F, a_full, a_half)[None]) ** 2).sum(-1)
        d[:, k:2 * k] += HALF_PENALTY
        d[:, 2 * k] = np.where(d[:, 2 * k] <= BARE_DE ** 2, d[:, 2 * k], np.inf)
        a2 = np.argmin(d, 1)
        if a is not None and (a2 == a).all():
            break
        a = a2
        for t in range(k):
            num = np.zeros(3); den = 0.0
            for col in (t, k + t):
                m = a == col
                if m.any():
                    c = coef[col]
                    num += (w[m, None] * c * (X_lin[m] - (1 - c) * F)).sum(0)
                    den += (w[m] * c * c).sum()
            if den > 0:
                T[t] = np.clip(num / den, 0, 1)
    d = ((X_lab[:, None] - _tones(T, F, a_full, a_half)[None]) ** 2).sum(-1)
    d[:, k:2 * k] += HALF_PENALTY
    d[:, 2 * k] = np.where(d[:, 2 * k] <= BARE_DE ** 2, d[:, 2 * k], np.inf)
    a = np.argmin(d, 1)
    return float((w * d[np.arange(len(a)), a]).sum()), a, T


def _pairings(n):
    """every way to split range(n) into pairs (n even)"""
    if n == 0:
        yield []
        return
    for j in range(1, n):
        rest = [i for i in range(1, n) if i != j]
        for sub in _pairings(len(rest)):
            yield [(0, j)] + [(rest[a], rest[b]) for a, b in sub]


def choose_threads(colours, weights, fabric, k, a_full, a_half, seed=1):
    """Fit k thread colours to the colours of the picture on this fabric.
    Returns (thread rgb (k,3), state per colour): state = (thread, 'full' | 'half') or None (bare)."""
    colours = np.asarray(colours, float); w = np.asarray(weights, float)
    X_lab = handfill._lab(colours); X_lin = _lin(colours); F = _lin(fabric)
    k = max(1, min(k, len(colours)))
    starts = []
    for s in range(4):            # every thread starts as the full cross of one cluster
        _, pal = handfill.reduce_palette(colours, w, k, seed + s)
        starts.append(np.clip((_lin(pal) - (1 - a_full) * F) / a_full, 0, 1))
    if len(colours) > k:          # two clusters per thread: one as its full, one as its half cross
        for s in range(2):
            _, pal = handfill.reduce_palette(colours, w, 2 * k, seed + s)
            P = _lin(pal)
            if len(P) != 2 * k:
                continue
            best = None
            for pairs in _pairings(2 * k):
                T, cost = [], 0.0
                for p, q in pairs:
                    opts = []
                    for full, half in ((p, q), (q, p)):
                        t = np.clip((a_full * (P[full] - (1 - a_full) * F) + a_half * (P[half] - (1 - a_half) * F))
                                    / (a_full ** 2 + a_half ** 2), 0, 1)
                        err = (((a_full * t + (1 - a_full) * F - P[full]) ** 2).sum()
                               + ((a_half * t + (1 - a_half) * F - P[half]) ** 2).sum())
                        opts.append((err, t))
                    err, t = min(opts, key=lambda o: o[0])
                    T.append(t); cost += err
                if best is None or cost < best[0]:
                    best = (cost, np.array(T))
            starts.append(best[1])
    if len(colours) > k:          # every choice of k of the main colours as the threads
        top = np.argsort(-w)[:10].tolist()
        starts += [X_lin[list(combo)] for combo in itertools.combinations(top, k)]
    best = None
    for T0 in starts:
        cost, a, T = _fit(X_lab, X_lin, w, F, T0.copy(), a_full, a_half)
        if best is None or cost < best[0] - 1e-9:
            best = (cost, a, T)
    cost, a, T = best
    kk = len(T)
    used = sorted({int(c) % kk for c in a if c < 2 * kk})
    remap = {t: i for i, t in enumerate(used)}
    states = [None if c == 2 * kk else (remap[int(c) % kk], 'full' if c < kk else 'half') for c in a]
    return _srgb(T[used]).round().astype(int), states


# ----------------------------------------------------------------------------
# 2. grid: cells and knots
# ----------------------------------------------------------------------------
def find_knots(cl, ppmm, knot_area, cell):
    """Compact areas smaller than knot_area become knots. Returns (label map without
    them, [(x_mm, y_mm, diameter_mm, colour index)])."""
    cl = cl.copy()
    knots = []
    drop = np.zeros(cl.shape, bool)
    for c in np.unique(cl[cl >= 0]):
        cc, n = ndi.label(cl == c)
        if n == 0:
            continue
        sizes = np.bincount(cc.ravel())
        for idx, sl in enumerate(ndi.find_objects(cc), 1):
            area = sizes[idx] / ppmm ** 2
            if area >= knot_area:
                continue
            piece = cc[sl] == idx
            drop[sl] |= piece
            side = max(sl[0].stop - sl[0].start, sl[1].stop - sl[1].start) / ppmm
            if area < SPECK_MM2 or side > 2 * cell:      # noise, or a thin sliver
                continue
            ys, xs = np.nonzero(piece)
            d = float(np.clip(2 * math.sqrt(area / math.pi), 1.6, 2.4))
            knots.append(((xs.mean() + sl[1].start + 0.5) / ppmm, (ys.mean() + sl[0].start + 0.5) / ppmm,
                          d, int(c)))
    if drop.any():
        # what lay under a knot takes the colour around it; a knot on bare fabric leaves it bare
        keep = (cl >= 0) & ~drop
        if keep.any():
            dist, (iy, ix) = ndi.distance_transform_edt(~keep, return_indices=True)
            near = drop & (dist <= max(2.0, 0.3 * ppmm))
            cl[drop] = -1
            cl[near] = cl[iy[near], ix[near]]
        else:
            cl[drop] = -1
    return cl, knots


def cell_votes(cl, ppmm, cell, w_mm, h_mm):
    """Label of every grid cell (the colour that covers most of it), -1 = bare.
    Returns (cells (rows, cols), x of grid column 0 in mm, y of grid row 0 in mm)."""
    cols = max(1, math.ceil(w_mm / cell - 1e-6)); rows = max(1, math.ceil(h_mm / cell - 1e-6))
    gx = 1.0 + (w_mm - cols * cell) / 2
    gy = 1.0 + (h_mm - rows * cell) / 2
    cells = np.full((rows, cols), -1, np.int32)
    h, w = cl.shape
    for j in range(rows):
        y0 = int(round((gy + j * cell) * ppmm)); y1 = int(round((gy + (j + 1) * cell) * ppmm))
        for i in range(cols):
            x0 = int(round((gx + i * cell) * ppmm)); x1 = int(round((gx + (i + 1) * cell) * ppmm))
            block = cl[max(0, y0):min(h, y1), max(0, x0):min(w, x1)]
            filled = block[block >= 0]
            if len(filled) * 2 >= (y1 - y0) * (x1 - x0) and len(filled):
                cells[j, i] = np.bincount(filled).argmax()
    return cells, gx, gy


# ----------------------------------------------------------------------------
# 3. stitch route of one thread
# ----------------------------------------------------------------------------
def diag_runs(M, back):
    """Straight lines of legs through mask M (rows, cols) as lists of grid corners (i, j).
    back=False: "/" legs (bottom-left to top-right), back=True: "\\" legs."""
    rows, cols = M.shape
    out = []
    if not back:
        for s in range(rows + cols - 1):
            run = None
            for i in range(max(0, s - rows + 1), min(cols - 1, s) + 2):
                on = i <= min(cols - 1, s) and M[s - i, i]
                if on:
                    run = (run or []) + [(i, s - i + 1)]
                elif run:
                    out.append(run + [(run[-1][0] + 1, run[-1][1] - 1)]); run = None
    else:
        for d in range(-(rows - 1), cols):
            run = None
            for j in range(max(0, -d), min(rows - 1, cols - 1 - d) + 2):
                on = j <= min(rows - 1, cols - 1 - d) and M[j, j + d]
                if on:
                    run = (run or []) + [(j + d, j)]
                elif run:
                    out.append(run + [(run[-1][0] + 1, run[-1][1] + 1)]); run = None
    return out


def _edge_ok(own, a, b):
    """the cell edge a-b (grid corners one step apart) borders a cell of this thread"""
    rows, cols = own.shape
    (i0, j0), (i1, j1) = a, b
    if j0 == j1:                                   # horizontal edge: cells above and below
        i = min(i0, i1)
        return any(0 <= j < rows and 0 <= i < cols and own[j, i] for j in (j0 - 1, j0))
    j = min(j0, j1)                                # vertical edge: cells left and right
    return any(0 <= j < rows and 0 <= i < cols and own[j, i] for i in (i0 - 1, i0))


def _travel(own, start, ends):
    """shortest walk along own cell edges from start to any corner in ends, at most MAX_TRAVEL steps"""
    if start in ends:
        return [start]
    seen = {start: None}
    queue = deque([(start, 0)])
    while queue:
        p, n = queue.popleft()
        if n == MAX_TRAVEL:
            continue
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            q = (p[0] + dx, p[1] + dy)
            if q in seen or not _edge_ok(own, p, q):
                continue
            seen[q] = p
            if q in ends:
                path = [q]
                while seen[path[-1]] is not None:
                    path.append(seen[path[-1]])
                return path[::-1]
            queue.append((q, n + 1))
    return None


def route_runs(runs, own, pos, passes, fresh=False):
    """Order the lines. Returns ([('jump' | 'travel' | 'leg', [corners])], last corner).
    fresh: a new thread, so the first line always starts with a jump."""
    todo = list(range(len(runs)))
    out = []
    while todo:
        ends = {}
        for r in todo:
            ends.setdefault(runs[r][0], (r, False))
            ends.setdefault(runs[r][-1], (r, True))
        path = _travel(own, pos, ends) if pos is not None and not fresh else None
        fresh = False
        if path:
            r, flip = ends[path[-1]]
            if len(path) > 1:
                out.append(('travel', path))
        else:
            key = min(ends, key=lambda p: (0 if pos is None else (p[0] - pos[0]) ** 2 + (p[1] - pos[1]) ** 2, p))
            r, flip = ends[key]
            out.append(('jump', [key]))
        pts = runs[r][::-1] if flip else runs[r]
        leg = list(pts)
        for n in range(1, passes):
            leg += (pts[::-1] if n % 2 else pts)[1:]
        out.append(('leg', leg))
        pos = leg[-1]
        todo.remove(r)
    return out, pos


def thread_route(full, half, pos, passes):
    """All crosses of one thread: piece by piece, "/" legs first, "\\" legs on top."""
    own = full | half
    comp, n = ndi.label(own)
    left = list(range(1, n + 1))
    centres = {c: tuple(np.argwhere(comp == c).mean(0)[::-1]) for c in left}
    out = []
    fresh = True
    while left:
        c = min(left, key=lambda c: 0 if pos is None else
                (centres[c][0] - pos[0]) ** 2 + (centres[c][1] - pos[1]) ** 2)
        left.remove(c)
        piece = comp == c
        for back, mask in ((False, own & piece), (True, full & piece)):
            runs = diag_runs(mask, back)
            if runs:
                part, pos = route_runs(runs, own, pos, passes, fresh)
                out += part
                fresh = False
    return out, pos


def knot_points(x, y, d):
    """imitation French knot: a small triangle underneath, then two five-point stars turned
    against each other; ten needle holes on a circle of diameter d, none in the centre"""
    r = d / 2
    pts = [(x + 0.45 * r * math.cos(a), y + 0.45 * r * math.sin(a))
           for a in (math.radians(90 + 120 * n) for n in range(3))]
    for turn in (0.0, 36.0):
        ring = [(x + r * math.cos(math.radians(turn + 72 * n)), y + r * math.sin(math.radians(turn + 72 * n)))
                for n in range(5)]
        pts += [ring[n] for n in (0, 2, 4, 1, 3, 0)]
    return pts


# ----------------------------------------------------------------------------
# 4. build
# ----------------------------------------------------------------------------
def _ties(pts, at_start):
    """two short stitches on the first / last leg that tie the thread without a second
    needle hole in the grid corner"""
    a, b = (pts[0], pts[1]) if at_start else (pts[-1], pts[-2])
    d = math.hypot(b[0] - a[0], b[1] - a[1])
    if d < 1.2:
        return []
    u = ((b[0] - a[0]) / d, (b[1] - a[1]) / d)
    return [(a[0] + u[0] * s, a[1] + u[1] * s) for s in (0.9, 0.45)]


def build(args, fabric):
    cell = float(args.cross)
    if not 1.5 <= cell <= 4.0:
        raise SystemExit('--cross must be between 1.5 and 4 mm')
    passes = int(args.cross_passes)
    ppmm = min(float(args.ppmm), 12.0)
    groups = getattr(args, 'groups', None) or handfill.fill_groups(args.input, args.fills_layer)
    opolys = getattr(args, 'opolys', None)
    if opolys is None:
        try:
            opolys, _ = svg2pes.outline_polygons(args.input, args.layer)
        except SystemExit:
            opolys = []
    allp = np.vstack([p for _, ps in groups for p in ps] + list(opolys))
    bbox = (*allp.min(0), *allp.max(0))
    cl, colours, w_mm, h_mm, _ = handfill.label_map(groups, args.size, ppmm, DESIGN_COLOURS, 0.0, args.grow,
                                                    args.seed, bbox, list(opolys) or None)
    knot_area = args.knot_area if args.knot_area is not None else 1.5 * cell * cell
    cl, knots = find_knots(cl, ppmm, knot_area, cell)
    cells, gx, gy = cell_votes(cl, ppmm, cell, w_mm, h_mm)
    used, counts = np.unique(cells[cells >= 0], return_counts=True)
    if len(used) == 0 and not knots:
        raise SystemExit('nothing to embroider in the fills layer')

    a_full, a_half = coverage(cell, passes)
    F = FABRICS[fabric]
    # the knots are part of the picture too: they weigh like one cell each
    weight = Counter(dict(zip(used.tolist(), counts.tolist())))
    for *_, c in knots:
        weight[c] += 1
    ids = sorted(weight)
    # a full cross is read as the thread colour itself; a half cross shows the thread on
    # a_half / a_full of that and the fabric on the rest
    # small details matter more than their share of the area: weight = cells ** 0.6
    threads, states = choose_threads([colours[c] for c in ids], [weight[c] ** 0.6 for c in ids], F,
                                     max(1, args.colors), 1.0, a_half / a_full, args.seed)
    state = dict(zip(ids, states))
    k = len(threads)
    full = np.zeros((k,) + cells.shape, bool); half = np.zeros_like(full)
    for c in used.tolist():
        if state[c] is not None:
            t, kind = state[c]
            (full if kind == 'full' else half)[t][cells == c] = True
    # a knot is dense: it takes the thread whose own colour is closest
    t_lab = handfill._lab(threads)
    knots_of = [[] for _ in range(k)]
    for x, y, d, c in knots:
        t = int(np.argmin(((t_lab - handfill._lab(colours[c])[0]) ** 2).sum(-1)))
        knots_of[t].append((x, y, d))

    cx, cy = w_mm / 2 + 1.0, h_mm / 2 + 1.0
    U = 10.0
    pat = pe.EmbPattern()
    stats = dict(total_mm=0.0, travel_mm=0.0, jumps=0, trims=0, colors=0, runs=0, width_mm=w_mm, height_mm=h_mm,
                 palette=[], fabric=fabric, fabric_hex=handfill._hex(F), cross_mm=cell, passes=passes,
                 grid=[int(cells.shape[1]), int(cells.shape[0])], full=0, half=0, knots=0,
                 cover_full=round(a_full, 2), cover_half=round(a_half, 2))
    stitch_pts = []; thread_idx = []
    holes = Counter()

    def mm(p):
        return (gx + p[0] * cell, gy + p[1] * cell)

    def sew(piece, ti):
        """one unbroken piece of thread: [(x_mm, y_mm, kind)]"""
        xy = [(x, y) for x, y, _ in piece]
        head, tail = _ties(xy, True), _ties(xy, False)
        if stitch_pts:
            pat.add_stitch_absolute(pe.JUMP, (xy[0][0] - cx) * U, (xy[0][1] - cy) * U)
            stitch_pts.append((xy[0][0], xy[0][1], 'jump')); thread_idx.append(ti)
        pat.add_stitch_absolute(pe.STITCH, (xy[0][0] - cx) * U, (xy[0][1] - cy) * U)
        stitch_pts.append((xy[0][0], xy[0][1], 'start')); thread_idx.append(ti)
        for q in head:
            pat.add_stitch_absolute(pe.STITCH, (q[0] - cx) * U, (q[1] - cy) * U)
        prev = xy[0]
        for x, y, kind in piece[1:]:
            pat.add_stitch_absolute(pe.STITCH, (x - cx) * U, (y - cy) * U)
            stitch_pts.append((x, y, kind)); thread_idx.append(ti)
            d = math.hypot(x - prev[0], y - prev[1])
            stats['total_mm'] += d
            if kind == 'travel':
                stats['travel_mm'] += d
            prev = (x, y)
        for q in tail:
            pat.add_stitch_absolute(pe.STITCH, (q[0] - cx) * U, (q[1] - cy) * U)
        pat.add_command(pe.TRIM)
        stats['trims'] += 1; stats['jumps'] += 1

    # light to dark (CIELAB L), like the hand-stitch mode
    order = sorted(range(k), key=lambda t: -t_lab[t][0])
    pos = None
    for t in order:
        n_full, n_half = int(full[t].sum()), int(half[t].sum())
        if not (n_full or n_half or knots_of[t]):
            continue
        col = tuple(int(v) for v in threads[t])
        if stats['colors']:
            pat.add_command(pe.COLOR_CHANGE)
        ti = stats['colors']
        pat.add_thread({'color': (col[0] << 16) | (col[1] << 8) | col[2], 'name': f'Thread {ti + 1}',
                        'hex': handfill._hex(col)})
        steps, pos = thread_route(full[t], half[t], pos, passes)
        piece = []
        pieces = 0
        for kind, pts in steps:
            if kind == 'jump':
                if len(piece) > 1:
                    sew(piece, ti); pieces += 1
                piece = [mm(pts[0]) + ('start',)]
                holes[pts[0]] += 1
            else:
                piece += [mm(p) + (kind,) for p in pts[1:]]
                for p in pts[1:]:
                    holes[p] += 1
        if len(piece) > 1:
            sew(piece, ti); pieces += 1
        rest = list(knots_of[t])
        at = mm(pos) if pos is not None else (cx, cy)
        while rest:                                  # nearest knot next
            kn = min(rest, key=lambda q: (q[0] - at[0]) ** 2 + (q[1] - at[1]) ** 2)
            rest.remove(kn)
            sew([(x, y, 'knot') for x, y in knot_points(*kn)], ti); pieces += 1
            at = kn[:2]
        stats['palette'].append(dict(hex=handfill._hex(col), area_mm2=round((n_full + n_half) * cell * cell, 1),
                                     runs=pieces, full=n_full, half=n_half, knots=len(knots_of[t])))
        stats['colors'] += 1; stats['runs'] += pieces
        stats['full'] += n_full; stats['half'] += n_half; stats['knots'] += len(knots_of[t])
    stats['max_holes'] = max(holes.values()) if holes else 0
    stats['jumps'] = max(0, stats['jumps'] - stats['colors'])      # the first piece of a colour starts at the change
    mask = cl >= 0

    # the outlines on top, as the last thread (same frame: same bbox)
    if len(opolys):
        a2 = argparse.Namespace(**vars(args)); a2.bbox = bbox
        pat_o, sp_o, st_o, mask_o = svg2pes.build(a2)
        if sp_o:
            import cv2
            hexcol = OUTLINE_ON[fabric] if args.outline_color == '#000000' else args.outline_color
            col = handfill._hexrgb(hexcol)
            pat.add_command(pe.COLOR_CHANGE)
            pat.add_thread({'color': (col[0] << 16) | (col[1] << 8) | col[2], 'name': 'Outline',
                            'hex': handfill._hex(col)})
            body = [s for s in pat_o.stitches if (s[2] & pe.COMMAND_MASK) != pe.END]
            first = next(s for s in body if (s[2] & pe.COMMAND_MASK) == pe.STITCH)
            pat.add_stitch_absolute(pe.JUMP, first[0], first[1])
            for x, y, c in body:
                pat.stitches.append([x, y, c])
            ti = stats['colors']
            stitch_pts.append((sp_o[0][0], sp_o[0][1], 'jump')); thread_idx.append(ti)
            stitch_pts.extend(sp_o); thread_idx.extend([ti] * len(sp_o))
            stats['palette'].append(dict(hex=handfill._hex(col), area_mm2=0.0, runs=st_o['runs'], outline=True,
                                         full=0, half=0, knots=0))
            stats['colors'] += 1
            stats['outline_mm'] = st_o['total_mm']
            stats['outline_jumps'] = st_o['jumps']
            stats['jumps'] += st_o['jumps']; stats['trims'] += st_o['trims']
            mask = mask | (cv2.resize(mask_o.astype(np.uint8), (mask.shape[1], mask.shape[0])) > 0)
    pat.add_command(pe.END)
    return pat, stitch_pts, thread_idx, stats, mask


# ----------------------------------------------------------------------------
# 5. preview and entry points
# ----------------------------------------------------------------------------
def preview(stitch_pts, thread_idx, stats, shape, ppmm, path, title):
    """the stitches as thread on the fabric colour, with the threads listed underneath"""
    from PIL import Image, ImageDraw
    pal = [p['hex'] for p in stats['palette']]
    handfill.preview(stitch_pts, thread_idx, pal, shape, ppmm, path, fabric=FABRICS[stats['fabric']])
    im = Image.open(path).convert('RGB')
    line = 26
    out = Image.new('RGB', (im.width, im.height + 34 + line * len(pal)), (238, 238, 238))
    out.paste(im, (0, 34))
    d = ImageDraw.Draw(out)
    d.text((10, 10), title, fill=(40, 40, 40))
    for n, p in enumerate(stats['palette']):
        y = im.height + 34 + line * n
        d.rectangle([10, y + 3, 30, y + 21], fill=p['hex'], outline=(90, 90, 90))
        what = 'outlines, running stitch' if p.get('outline') else \
            f"full cross {p['full']}, half cross {p['half']}, knots {p['knots']}"
        d.text((40, y + 6), f"{p['hex']}  {what}", fill=(40, 40, 40))
    out.save(path)


def _fabrics(choice):
    return ['light', 'dark'] if choice == 'both' else [choice]


def convert(svg_path, **options):
    """library entry point (same shape as handfill.convert). fabric='both' returns the
    light-fabric design and puts the dark one under 'variants'."""
    opts = svg2pes.default_options()
    opts.update(options)
    args = argparse.Namespace(input=svg_path, output=None, preview=None, no_preview=True, **opts)
    results = {}
    for fabric in _fabrics(opts['fabric']):
        pat, sp, ti, stats, mask = build(args, fabric)
        buf = io.BytesIO()
        pe.write_pes(pat, buf, {'pes version': 6})
        data = buf.getvalue()
        stats.update(svg2pes.stitch_stats(pe.read_pes(io.BytesIO(data))))
        results[fabric] = dict(pes=data, stats=stats, stitch_pts=sp, thread_idx=ti,
                               palette=[p['hex'] for p in stats['palette']], mask=mask,
                               ppmm=min(float(opts['ppmm']), 12.0))
    first = _fabrics(opts['fabric'])[0]
    res = results.pop(first)
    if results:
        res['variants'] = results
    return res


def run_cli(args):
    base = os.path.splitext(args.output or args.input)[0]
    if args.output and args.fabric != 'both':
        targets = {args.fabric: args.output}
    else:
        targets = {f: f'{base}_cross_{f}.pes' for f in _fabrics(args.fabric)}
    for fabric, out in targets.items():
        pat, sp, ti, stats, mask = build(args, fabric)
        pe.write_pes(pat, out, {'pes version': 6})
        stats.update(svg2pes.stitch_stats(pe.read_pes(out)))
        print(f'wrote {out}  (for {fabric} fabric {stats["fabric_hex"]})')
        print(f"  size {stats['bbox_mm'][0]:.1f} x {stats['bbox_mm'][1]:.1f} mm, grid {stats['grid'][0]} x "
              f"{stats['grid'][1]} crosses of {stats['cross_mm']:g} mm, every leg sewn {stats['passes']}x")
        print(f"  {stats['stitches']} stitches, {stats['colors']} threads, jumps+trims {stats['jumps']}, "
              f"full crosses {stats['full']}, half crosses {stats['half']}, knots {stats['knots']}")
        print(f"  thread covers {stats['cover_full']:.0%} of a full-cross cell and {stats['cover_half']:.0%} of a "
              f"half-cross cell; most needle holes in one grid corner: {stats['max_holes']}")
        for p in stats['palette']:
            what = 'outlines' if p.get('outline') else f"full {p['full']}, half {p['half']}, knots {p['knots']}"
            print(f"    {p['hex']}  {what}")
        if not args.no_preview:
            png = args.preview if (args.preview and len(targets) == 1) else os.path.splitext(out)[0] + '_preview.png'
            preview(sp, ti, stats, mask.shape, min(float(args.ppmm), 12.0), png,
                    f"{os.path.basename(out)}: {fabric} fabric, {stats['stitches']} stitches, "
                    f"{stats['colors']} threads, {stats['jumps']} trims")
            print(f'  preview {png}')


def main():
    ap = svg2pes.build_parser()
    ap.description = __doc__
    args = ap.parse_args()
    args.mode = 'cross'
    run_cli(args)


if __name__ == '__main__':
    main()
