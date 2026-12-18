"""
hooping.py - a design bigger than the hoop, sewn in several hoopings.

The design is cut into parts that each fit the hoop field with a free margin on every
side (--hoop-margin), one PES file per hooping, plus a printable plan: the whole design
with the numbered parts, the sewing order and where the hoop centre goes for each part.

    python svg2pes.py chart.xsd --hoopings                   # 4x4" hoop (100 x 100 mm field)
    python svg2pes.py flower.svg --size 180 --hoopings --hoop 5x7

How the parts are joined

  * Cross-stitch (charts and --mode cross / cross-outline / cross-lines). The parts meet along an
    irregular staircase of cells, not a straight line, and the staircase prefers the
    borders between colours, so a small shift is hard to see. The crosses on the seam
    are shared: the first hooping sews only their bottom leg "/", the next hooping sews
    the top leg "\\" and closes them. Nothing is sewn twice.
    Every next hooping starts with a check: the top leg of two seam crosses far apart
    (one shows a shift, both together a turn), without lock stitches so the thread
    pulls out in one move, then the machine stops. Crosses closed exactly: go on.
    Not closed: pull the check out, move the design on the machine screen, start again.
    Back stitches, knots and outlines near a seam are sewn by the later hooping, over
    the seam, so they cover it.
  * Other modes (outlines, fills, crewel). The parts are rectangles that reach
    --hoop-overlap mm past the seam into each other. At the end of a hooping the
    machine sews two small "+" marks without lock stitches inside the next part; the
    next file starts by sewing the same marks, then stops. Marks on top of each other:
    pull them all out and go on.
    A seam of crosses with no crosses on it (empty fabric) uses the marks too.

Pure Python, used by the CLI (svg2pes.py --hoopings) and the website (web/core.py).
"""
import argparse
import io
import math
import os
import sys
import tempfile
import zipfile

import numpy as np

import pyembroidery as pe

import common
import outlines
import pesio
import raster
import svg2pes

OPTION_DESTS = ('hoopings', 'hoop', 'hoop_margin', 'hoop_overlap', 'tiles', 'tile_seam')
HOOPS = {'4x4': (100.0, 100.0), '5x7': (130.0, 180.0), '6x8': (150.0, 200.0), '6x10': (160.0, 260.0),
         '8x8': (200.0, 200.0), '8x12': (200.0, 300.0)}
MARK_ARM = 2.0          # mm, arm of a "+" registration mark
MARK_IN = 2.0           # mm, how far past the overlap a mark sits inside the next part
U = 10.0                # mm -> PES units (0.1 mm)
CROSS_MODES = ('cross', 'cross-outline', 'cross-lines')


def add_arguments(ap):
    g = ap.add_argument_group('designs bigger than the hoop (several hoopings)')
    g.add_argument('--hoopings', action='store_true',
                   help='cut a design bigger than the hoop into parts, one PES file per hooping, plus a '
                        'printable plan (sewing order, where the hoop goes, how to check the position). '
                        '--size is then the size of the whole design; charts keep crosses of --cross mm')
    g.add_argument('--hoop', default='4x4',
                   help='hoop for --hoopings: 4x4, 5x7, 6x8, 6x10, 8x8, 8x12 or the field in mm, e.g. 100x100 '
                        '(default 4x4)')
    g.add_argument('--hoop-margin', type=float, default=5.0,
                   help='--hoopings: free space left on every side of each part inside the hoop field, mm, '
                        'so the design can be moved on the machine screen onto the marks (default 5)')
    g.add_argument('--hoop-overlap', type=float, default=1.0,
                   help='--hoopings, modes without crosses: how far each part reaches past the seam into '
                        'the next one, mm (default 1)')
    g.add_argument('--tiles', action='store_true',
                   help='instead of re-hooping one fabric: cut a big design or chart into equal squares, each '
                        'embroidered on its own piece of fabric (one PES file per square, labelled A1, A2 ... with '
                        'a stitched cut line and seam line), then joined by hand like a quilt; plus a printable '
                        'assembly plan. Squares fit --hoop; --size is the size of the whole design')
    g.add_argument('--tile-seam', type=float, default=7.0,
                   help='--tiles: seam allowance around every square, mm: the cut line is stitched this far outside '
                        'the seam line, and the label sits in it (default 7)')
    return ap


def parse_hoop(text):
    """'4x4' (inches, a standard hoop) or '100x100' (field, mm) -> (width, height) mm"""
    t = str(text).strip().lower().replace('×', 'x').replace('"', '').replace('mm', '').replace(' ', '')
    if t in HOOPS:
        return HOOPS[t]
    try:
        w, h = (float(v) for v in t.split('x'))
    except ValueError:
        raise SystemExit(f'--hoop must be one of {", ".join(HOOPS)} or a field in mm like 100x100, not {text!r}')
    if w < 20 or h < 20:
        raise SystemExit(f'--hoop {text}: not a hoop known here ({", ".join(HOOPS)}); give its sewing field '
                         f'in mm instead, e.g. 150x200 (the field must be at least 20 x 20 mm)')
    return w, h


FIT_MARGIN = 2.5        # mm left free on every side when a design is fitted to one hoop (95 mm in 4x4)


def fit_size(args, src, hoop):
    """--fit-hoop: the --size (longest side, mm) that makes the drawing fill the hoop field,
    its long side along the long side of the hoop, FIT_MARGIN mm free on every side.
    The frame is the one the mode scales by: the layers it sews."""
    import handfill
    import layers
    field = sorted(parse_hoop(hoop), reverse=True)
    polys = []
    for name in layers.needed_layers(args.mode, args.layer, args.fills_layer, getattr(args, 'outline_match', 'off')):
        if name == args.fills_layer:
            polys += [p for _, ps in handfill.fill_groups(src, name) for p in ps]
        else:
            try:
                polys += list(raster.outline_polygons(src, name)[0])
            except SystemExit:
                pass
    if not polys:
        return args.size
    allp = np.vstack(polys)
    w, h = allp.max(0) - allp.min(0)
    long_, short = max(w, h), max(min(w, h), 1e-9)
    return float(min(field[0] - 2 * FIT_MARGIN, (field[1] - 2 * FIT_MARGIN) * long_ / short))


# ----------------------------------------------------------------------------
# PES helpers
# ----------------------------------------------------------------------------
def _body(pat):
    return [list(s) for s in pat.stitches if (s[2] & pe.COMMAND_MASK) != pe.END]


def mark_points(x, y):
    """a "+" mark around (x, y) mm, one run without lock stitches"""
    a = MARK_ARM
    return [(x - a, y), (x, y), (x + a, y), (x, y), (x, y - a), (x, y + a)]


def finish_part(pat, centre, prelude=(), marks_after=()):
    """The PES pattern of one hooping: pat (coordinates in 0.1 mm around `centre`, mm)
    with the check step in front and marks for the next hooping at the end.
    prelude: [(rgb, [run of (x, y) mm, ...])], sewn without lock stitches, each colour
    its own thread, then a stop. marks_after: [(x, y)] mm, sewn last in the last thread."""
    cx, cy = centre
    out = pe.EmbPattern()

    def put(cmd, x, y):
        out.add_stitch_absolute(cmd, (x - cx) * U, (y - cy) * U)

    n_pre = 0
    for ci, (rgb, runs) in enumerate(prelude):
        if ci:
            out.add_command(pe.COLOR_CHANGE)
        out.add_thread({'color': common.rgb_int(rgb), 'name': f'Check {ci + 1}', 'hex': common.hex_color(rgb)})
        n_pre += 1
        for run in runs:
            put(pe.JUMP, *run[0])
            for q in run:
                put(pe.STITCH, *q)
            out.add_command(pe.TRIM)
    body = _body(pat)
    if n_pre:
        out.add_command(pe.COLOR_CHANGE)      # the machine stops here: check before sewing on
        first = next((s for s in body if (s[2] & pe.COMMAND_MASK) == pe.STITCH), None)
        if first is not None:
            out.add_stitch_absolute(pe.JUMP, first[0], first[1])
    for th in pat.threadlist:
        out.add_thread(th)
    out.stitches.extend(body)
    if marks_after:
        out.add_command(pe.TRIM)
        for x, y in marks_after:
            run = mark_points(x, y)
            put(pe.JUMP, *run[0])
            for q in run:
                put(pe.STITCH, *q)
            out.add_command(pe.TRIM)
    out.add_command(pe.END)
    return out, n_pre


def append_pattern(dst, src, dx, dy):
    """src after dst as new thread colour(s), src shifted by (dx, dy) mm"""
    body = _body(src)
    if not body:
        return
    while dst.stitches and (dst.stitches[-1][2] & pe.COMMAND_MASK) == pe.END:
        dst.stitches.pop()
    dst.add_command(pe.COLOR_CHANGE)
    for th in src.threadlist:
        dst.add_thread(th)
    first = next(s for s in body if (s[2] & pe.COMMAND_MASK) == pe.STITCH)
    dst.add_stitch_absolute(pe.JUMP, first[0] + dx * U, first[1] + dy * U)
    for x, y, c in body:
        dst.stitches.append([x + dx * U, y + dy * U, c])


def pattern_info(pat, brand='design'):
    """stitches, trims, colours, size (mm), threads (--threads brand) of a finished pattern"""
    buf = io.BytesIO()
    threads = pesio.write_pes(pat, buf, brand)
    data = buf.getvalue()
    back = pe.read_pes(io.BytesIO(data))
    st = pesio.stitch_stats(back)
    trims = sum(1 for s in back.stitches if (s[2] & pe.COMMAND_MASK) == pe.TRIM)
    colours = 1 + sum(1 for s in back.stitches if (s[2] & pe.COMMAND_MASK) == pe.COLOR_CHANGE)
    return data, dict(stitches=st['stitches'], trims=trims, colors=colours, bbox_mm=st['bbox_mm'],
                      max_len=st['max_len'], min_len=st['min_len'], median_len=st['median_len'], threads=threads)


# ----------------------------------------------------------------------------
# cross-stitch: staircase seams on the cell grid
# ----------------------------------------------------------------------------
def staircase_seams(cells, n, limit, rng, max_amp=3):
    """Vertical seams that cut the grid into n column blocks: for every seam the column
    where the right block starts, per row. Irregular, prefers cutting between different
    colours (or through empty fabric), each block at most `limit` columns wide."""
    rows, cols = cells.shape
    if n <= 1:
        return []
    nominal = math.ceil(cols / n)
    amp = max(0, min(max_amp, (limit - nominal) // 2))
    seams = []
    for k in range(1, n):
        p = int(round(k * cols / n))
        cand = np.arange(max(1, p - amp), min(cols - 1, p + amp) + 1)
        left = cells[:, cand - 1]
        right = cells[:, cand]
        cost = np.where((left < 0) & (right < 0), 0.0, np.where(left != right, 0.15, 1.0))
        cost = cost + rng.random(cost.shape) * 0.5          # irregular: the eye must not read a line
        m = len(cand)
        step = np.abs(cand[:, None] - cand[None, :]).astype(float)
        trans = np.where(step <= 2, 0.2 * step, np.inf)       # trans[from, to]
        acc = cost[0].copy()
        back = np.zeros((rows, m), int)
        for j in range(1, rows):
            tot = acc[:, None] + trans
            back[j] = np.argmin(tot, axis=0)
            acc = tot[back[j], np.arange(m)] + cost[j]
        b = np.zeros(rows, int)
        b[-1] = int(np.argmin(acc))
        for j in range(rows - 1, 0, -1):
            b[j - 1] = back[j][b[j]]
        seams.append(cand[b])
    return seams


def cross_blocks(cells, cell, field, margin, seed=1):
    """Cut a grid of crosses into hoopings. Returns (block index per cell in sewing
    order, nbx, nby) or None when the grid fits one hooping."""
    rows, cols = cells.shape
    W, H = field
    # the region of a block, plus one ring of shared half crosses, fits the field minus the margins
    lim_c = int(math.floor((W - 2 * margin) / cell + 1e-6)) - 1
    lim_r = int(math.floor((H - 2 * margin) / cell + 1e-6)) - 1
    if lim_c < 4 or lim_r < 4:
        raise SystemExit(f'--hoop-margin {margin:g} mm leaves too little of the {W:g} x {H:g} mm hoop')
    if cols <= lim_c + 1 and rows <= lim_r + 1:
        return None
    nbx = max(1, math.ceil(cols / lim_c - 1e-9))
    nby = max(1, math.ceil(rows / lim_r - 1e-9))
    rng = np.random.default_rng(seed)
    vs = staircase_seams(cells, nbx, lim_c, rng)            # per row
    hs = staircase_seams(cells.T, nby, lim_r, rng)          # per column
    jj, ii = np.mgrid[0:rows, 0:cols]
    bx = np.zeros((rows, cols), int)
    for s in vs:
        bx += ii >= s[:, None]
    by = np.zeros((rows, cols), int)
    for s in hs:
        by += jj >= s[None, :]
    return by * nbx + bx, nbx, nby


def shared_cells(cells, block):
    """Crosses on a seam: a cross 4-next to a cross region sewn earlier. Returns
    first[j, i] = the earliest neighbouring block (it sews the "/" leg), -1 elsewhere."""
    rows, cols = cells.shape
    first = np.full((rows, cols), -1, int)
    big = 1 << 30
    best = np.full((rows, cols), big)
    for dj, di in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        nb = np.full((rows, cols), big)
        src = block[max(0, -dj):rows - max(0, dj), max(0, -di):cols - max(0, di)]
        nb[max(0, dj):rows - max(0, -dj), max(0, di):cols - max(0, -di)] = src
        best = np.minimum(best, np.where(nb < block, nb, big))
    has = (best < big) & (cells >= 0)
    first[has] = best[has]
    return first


def _far_pair(pts):
    """the two points farthest apart (indices)"""
    P = np.asarray(pts, float)
    d = ((P[:, None] - P[None]) ** 2).sum(-1)
    a, b = np.unravel_index(np.argmax(d), d.shape)
    return int(a), int(b)


def check_cells(cells, block, first, b, a):
    """Seam crosses of hooping b next to hooping a for the check: the two ends as far apart
    as possible (one shows a shift, both a turn), of one colour (one thread) when that keeps
    2/3 of the distance, and next to each end one more seam cross (2 legs at each end)"""
    js, is_ = np.nonzero((block == b) & (first == a))
    if len(js) < 2:
        return []
    pts = list(zip(is_.tolist(), js.tolist()))
    col = cells[js, is_]
    p, q = _far_pair(pts)
    far = math.dist(pts[p], pts[q])
    best = None
    for c in np.unique(col).tolist():
        idx = np.flatnonzero(col == c)
        if len(idx) < 2:
            continue
        sub = [pts[i] for i in idx]
        p2, q2 = _far_pair(sub)
        d = math.dist(sub[p2], sub[q2])
        if best is None or d > best[0]:
            best = (d, sub[p2], sub[q2])
    ends = [best[1], best[2]] if best is not None and best[0] >= 0.66 * far else [pts[p], pts[q]]
    # "a few closing legs at both ends of the seam": the nearest seam cross to each end as well
    out = []
    for e in ends:
        out.append(e)
        rest = [t for t in pts if t not in ends and t not in out and math.dist(t, e) <= 3]
        if rest:
            same = [t for t in rest if cells[t[1], t[0]] == cells[e[1], e[0]]]
            out.append(min(same or rest, key=lambda t: math.dist(t, e)))
    return out


def seam_mark_cells(block, a, b):
    """Empty seam: two cells of b next to a, far apart, where the "+" marks go"""
    rows, cols = block.shape
    pts = []
    for j in range(rows):
        for i in range(cols):
            if block[j, i] != b:
                continue
            if any(0 <= j + dj < rows and 0 <= i + di < cols and block[j + dj, i + di] == a
                   for dj, di in ((-1, 0), (1, 0), (0, -1), (0, 1))):
                pts.append((i, j))
    if len(pts) < 2:
        return []
    p, q = _far_pair(pts)
    return [pts[p], pts[q]]


def _assign_line(block, x1, y1, x2, y2):
    """block of a back stitch (cell units): the latest block among the cells it touches,
    so a line near a seam is sewn after the seam and covers it"""
    rows, cols = block.shape
    best = -1
    for x, y in ((x1, y1), (x2, y2), ((x1 + x2) / 2, (y1 + y2) / 2)):
        for i in {int(math.floor(x - 1e-6)), int(math.floor(x + 1e-6))}:
            for j in {int(math.floor(y - 1e-6)), int(math.floor(y + 1e-6))}:
                if 0 <= i < cols and 0 <= j < rows:
                    best = max(best, int(block[j, i]))
    if best < 0:
        i = min(cols - 1, max(0, int((x1 + x2) / 2))); j = min(rows - 1, max(0, int((y1 + y2) / 2)))
        best = int(block[j, i])
    return best


def split_cross(args, cells, palette, cell, lines=(), knots=(), outline=None, blends=None):
    """Sew a grid of crosses (colour per cell, -1 empty) in several hoopings.
    lines / knots: back stitches and knots in cell units (charts).
    blends: {colour: [(rgb, name), ...]} sewn with each thread in turn (see crossstitch.sew_cells).
    outline: function(rect_mm) -> (pattern, centre_mm) or None, for --mode cross-outline:
    the outlines of one part, clipped to rect (x0, y0, x1, y1) in grid mm.
    Returns a list of parts, see split()."""
    import crossstitch
    field = parse_hoop(args.hoop)
    margin = float(args.hoop_margin)
    res = cross_blocks(cells, cell, field, margin, int(getattr(args, 'seed', 1) or 1))
    rows, cols = cells.shape
    if res is None:
        block, nbx, nby = np.zeros(cells.shape, int), 1, 1
    else:
        block, nbx, nby = res
    first = shared_cells(cells, block)
    passes = common.cross_passes(args, cell)
    ppmm = min(float(args.ppmm), 12.0)
    a = argparse.Namespace(**vars(args))
    a.cross_min_piece = 1        # small pieces were merged before the split: the same in every part
    line_block = [_assign_line(block, *l[:4]) for l in lines]
    knot_block = [_assign_line(block, k[0], k[1], k[0], k[1]) for k in knots]
    nb = nbx * nby
    parts = []
    raw = []
    for b in range(nb):
        mine = (block == b) & (cells >= 0)
        half_fwd = first == b                      # "/" of the next hooping's seam crosses
        incl = mine | half_fwd
        kinds_full = np.where(mine & (first >= 0), crossstitch.BACK,
                              np.where(half_fwd, crossstitch.FWD, crossstitch.FULL))
        pl = [l for l, lb in zip(lines, line_block) if lb == b]
        pk = [k for k, kb in zip(knots, knot_block) if kb == b]
        # the region of the block (also where it is empty): for the outlines and the plan
        js, is_ = np.nonzero(block == b)
        if not len(js):
            continue
        region = (is_.min(), js.min(), is_.max() + 1, js.max() + 1)
        raw.append(dict(b=b, incl=incl, kinds=kinds_full, lines=pl, knots=pk, region=region))
    # checks and marks between neighbouring blocks
    for r in raw:
        b = r['b']
        r['checks'], r['marks_in'], r['marks_out'] = [], [], []
    by_b = {r['b']: r for r in raw}
    for r in raw:
        b = r['b']
        # seams with crosses on them get a check of 2 closing legs (chosen when the part is sewn,
        # away from travel of the earlier part), the others "+" marks
        side = [a_ for a_ in (b - 1 if b % nbx else None, b - nbx if b >= nbx else None)
                if a_ is not None and a_ in by_b]       # neighbours sharing a side (not just a corner)
        r['check_from'] = [a_ for a_ in side if ((block == b) & (first == a_)).sum() >= 2]
        for a_ in side:
            if a_ in r['check_from']:
                continue
            pair = seam_mark_cells(block, a_, b)
            if pair:
                pts = [((i + 0.5) * cell, (j + 0.5) * cell) for i, j in pair]
                r['marks_in'].append((a_, pts))
                by_b[a_]['marks_out'] += pts
    travelled = np.zeros(cells.shape, bool)     # half crosses an earlier part travelled over
    for k, r in enumerate(raw):
        b = r['b']
        incl = r['incl']
        for a_ in r['check_from']:
            pair = check_cells(np.where(travelled, -1, cells), block, np.where(travelled, -1, first), b, a_) \
                or check_cells(cells, block, first, b, a_)
            if pair:
                r['checks'].append((a_, pair))
        pj, pi = np.nonzero(incl)
        xs = list(pi) + list(pi + 1)
        ys = list(pj) + list(pj + 1)
        for x1, y1, x2, y2, _ in r['lines']:
            xs += [math.floor(min(x1, x2)), math.ceil(max(x1, x2))]
            ys += [math.floor(min(y1, y2)), math.ceil(max(y1, y2))]
        for x, y, _ in r['knots']:
            xs += [math.floor(x), math.ceil(x)]
            ys += [math.floor(y), math.ceil(y)]
        x0r, y0r, x1r, y1r = r['region']
        if not xs:
            # nothing to sew in this block: it still may carry marks, but no part is made
            continue
        x0, y0 = int(min(xs)), int(min(ys))
        x1, y1 = int(max(xs)), int(max(ys))
        sub = np.where(incl[y0:y1, x0:x1], cells[y0:y1, x0:x1], -1)
        kinds = r['kinds'][y0:y1, x0:x1]
        pl = [(p[0] - x0, p[1] - y0, p[2] - x0, p[3] - y0, p[4]) for p in r['lines']]
        pk = [(q[0] - x0, q[1] - y0, q[2]) for q in r['knots']]
        h_c, w_c = sub.shape
        w_mm, h_mm = w_c * cell, h_c * cell
        shape = (int(math.ceil((h_mm + 2) * ppmm)), int(math.ceil((w_mm + 2) * ppmm)))
        if (sub >= 0).any():
            pat, sp, _, st, _, _ = crossstitch.sew_cells(a, sub, palette, cell, passes, ppmm, 1.0, 1.0, w_mm, h_mm,
                                                         shape, pl, pk, keep_crosses=True, kinds=kinds,
                                                         blends=blends)
            for x, y, kind in sp:
                if kind == 'travel':
                    qx, qy = int(round((x - 1.0) * 2 / cell)), int(round((y - 1.0) * 2 / cell))
                    if qx % 2 and qy % 2:
                        travelled[y0 + (qy - 1) // 2, x0 + (qx - 1) // 2] = True
        else:
            pat, st = pe.EmbPattern(), dict(trims=0)
            routes = crossstitch.backstitch_routes(pl, pk, cell, 1.0, 1.0, _lab(palette))
            if not routes:
                continue
            _sew_routes(pat, routes, palette, (w_mm / 2 + 1, h_mm / 2 + 1))
        # part frame: grid mm of the whole design, centre of this part's crosses
        centre = ((x0 + x1) / 2 * cell, (y0 + y1) / 2 * cell)
        rect = (x0r * cell, y0r * cell, x1r * cell, y1r * cell)
        if outline is not None:
            o = outline(rect, b, nbx, nby)
            if o is not None:
                opat, oc = o
                append_pattern(pat, opat, oc[0] - centre[0], oc[1] - centre[1])
        prelude = []
        groups = {}
        for a_, pair in r['checks']:
            for i, j in pair:
                c = int(cells[j, i])
                tl = (i * cell, j * cell); br = ((i + 1) * cell, (j + 1) * cell)
                groups.setdefault(c, []).append([tl, br, tl, br])
        for c, runs in groups.items():
            # a blend colour is no thread of its own: its first thread
            prelude.append((blends[c][0][0] if blends and c in blends else palette[c], runs))
        marks_in = [p for _, pts in r['marks_in'] for p in pts]
        if marks_in:
            cm = int(np.bincount(sub[sub >= 0]).argmax()) if (sub >= 0).any() else None
            col = (0, 0, 0) if cm is None else blends[cm][0][0] if blends and cm in blends else palette[cm]
            prelude.append((col, [mark_points(x, y) for x, y in marks_in]))
        final, n_pre = finish_part(pat, centre, prelude, r['marks_out'])
        parts.append(dict(block=b, centre=centre, rect=rect, pattern=final, check_threads=n_pre,
                          checks=[(a_, [((i + 0.5) * cell, (j + 0.5) * cell) for i, j in pair])
                                  for a_, pair in r['checks']],
                          marks_in=r['marks_in'], marks_out=r['marks_out'],
                          crosses=int((sub >= 0).sum()), design_trims=int(st.get('trims', 0))))
    seams = _cell_seam_lines(block, cell)
    return parts, dict(nbx=nbx, nby=nby, size_mm=(cols * cell, rows * cell), seams=seams, cell=cell,
                       field=field, margin=margin)


def _lab(palette):
    return common.rgb_to_lab(np.array([tuple(int(v) for v in p) for p in palette], float))


def _sew_routes(pat, routes, palette, centre):
    cx, cy = centre
    for ti, (c, pieces) in enumerate(routes):
        if ti:
            pat.add_command(pe.COLOR_CHANGE)
        pat.add_thread({'color': common.rgb_int(palette[c]), 'name': f'Thread {ti + 1}', 'hex': common.hex_color(palette[c])})
        for pts in pieces:
            pat.add_stitch_absolute(pe.JUMP, (pts[0][0] - cx) * U, (pts[0][1] - cy) * U)
            for x, y in pts:
                pat.add_stitch_absolute(pe.STITCH, (x - cx) * U, (y - cy) * U)
            pat.add_command(pe.TRIM)
    pat.add_command(pe.END)


def _cell_seam_lines(block, cell):
    """borders between blocks as line segments in grid mm (for the plan)"""
    rows, cols = block.shape
    segs = []
    for j in range(rows):
        for i in range(1, cols):
            if block[j, i] != block[j, i - 1]:
                segs.append(((i * cell, j * cell), (i * cell, (j + 1) * cell)))
    for j in range(1, rows):
        for i in range(cols):
            if block[j, i] != block[j - 1, i]:
                segs.append(((i * cell, j * cell), ((i + 1) * cell, j * cell)))
    return segs


# ----------------------------------------------------------------------------
# cross-stitch from an SVG or a chart
# ----------------------------------------------------------------------------
def _svg_cross(args, src):
    """grid of crosses of the whole design at --size (and the outline maker for
    --mode cross-outline)"""
    import crossstitch
    import handfill
    cell = float(args.cross)
    ppmm = min(float(args.ppmm), 12.0)
    if args.mode == 'cross-lines':
        # only the outlines layer, as lines of crosses in --outline-color
        mask, w_mm, h_mm = raster.rasterize(src, args.layer, args.size, ppmm)
        on, _, _ = crossstitch.line_cells(mask, ppmm, cell, w_mm, h_mm, args)
        if not on.any():
            raise SystemExit('nothing to embroider in the outlines layer (try a smaller --cross)')
        return np.where(on, 0, -1).astype(np.int32), [tuple(common.parse_hex(args.outline_color))], cell, None, {}
    groups = handfill.fill_groups(src, args.fills_layer)
    try:
        opolys, _ = raster.outline_polygons(src, args.layer)
        opolys = list(opolys) or None
    except SystemExit:
        opolys = None
    allp = np.vstack([p for _, ps in groups for p in ps] + (list(opolys) if opolys else []))
    if args.mode == 'cross-outline':
        bbox = (*allp.min(0), *allp.max(0))
    else:
        g = np.vstack([p for _, ps in groups for p in ps])
        bbox = (*g.min(0), *g.max(0))
    cl, palette, w_mm, h_mm, _ = handfill.label_map(groups, args.size, ppmm, crossstitch.shade_count(args), args.min_area,
                                                    args.grow, args.seed, bbox, opolys)
    grid, gx, gy = crossstitch.cell_grid(cl, len(palette), ppmm, cell, w_mm, h_mm,
                                         min(1.0, max(0.05, float(args.cross_cover))))
    grid = crossstitch.fill_small_holes(grid)
    grid = crossstitch.merge_specks(grid, int(args.cross_min_piece))
    if not (grid >= 0).any():
        raise SystemExit('nothing to embroider in the fills layer (try a smaller --cross)')
    palette = [tuple(int(v) for v in p) for p in palette]
    grid, palette, blends = crossstitch.svg_shades(grid, palette, args)
    outline = None
    if args.mode == 'cross-outline' and opolys:
        scale = args.size / max(bbox[2] - bbox[0], bbox[3] - bbox[1])
        # grid mm -> SVG units: raster mm (1 mm margin) = grid mm + gx
        ox, oy = gx - 1.0, gy - 1.0

        def outline(rect, b, nbx, nby):
            ov = float(args.hoop_overlap)
            x0, y0, x1, y1 = _grow_rect(rect, ov, b, nbx, nby)
            r_svg = (bbox[0] + (x0 + ox) / scale, bbox[1] + (y0 + oy) / scale,
                     bbox[0] + (x1 + ox) / scale, bbox[1] + (y1 + oy) / scale)
            o = argparse.Namespace(**vars(args))
            o.line = 'run'
            return _outline_part(o, opolys, r_svg, scale, ((x0 + x1) / 2, (y0 + y1) / 2))
    return grid, palette, cell, outline, blends


def _grow_rect(rect, ov, b, nbx, nby):
    """a part's rectangle reaching ov mm past its inner sides"""
    x0, y0, x1, y1 = rect
    bx, by = b % nbx, b // nbx
    return (x0 - (ov if bx > 0 else 0), y0 - (ov if by > 0 else 0),
            x1 + (ov if bx < nbx - 1 else 0), y1 + (ov if by < nby - 1 else 0))


def _outline_part(o, opolys, r_svg, scale, centre):
    """running-stitch outlines clipped to r_svg (SVG units): (pattern, centre mm) or None"""
    clipped = [q for q in (clip_polygon(p, r_svg) for p in opolys) if q is not None]
    if not clipped:
        return None
    path = _write_svg(r_svg, [], clipped, o.fills_layer, o.layer)
    try:
        o.input = path
        o.bbox = r_svg
        o.size = max(r_svg[2] - r_svg[0], r_svg[3] - r_svg[1]) * scale
        o.fill = 'none'
        o.pearl = 0.0
        pat, _, _, _ = outlines.build(o)
    except SystemExit:
        return None
    finally:
        os.remove(path)
    return pat, centre


# ----------------------------------------------------------------------------
# other modes: rectangles with overlap, each converted on its own
# ----------------------------------------------------------------------------
def clip_polygon(p, rect):
    """Sutherland-Hodgman clip of a closed polygon to a rectangle. Keeps the direction,
    so the non-zero fill of the SVG stays the same inside the rectangle. None if empty."""
    x0, y0, x1, y1 = rect
    pts = [tuple(q) for q in np.asarray(p, float)]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    for edge in range(4):
        if not pts:
            return None
        out = []

        def inside(q):
            return (q[0] >= x0, q[0] <= x1, q[1] >= y0, q[1] <= y1)[edge]

        def cross(a, b):
            if edge < 2:
                xe = x0 if edge == 0 else x1
                t = (xe - a[0]) / (b[0] - a[0])
                return (xe, a[1] + t * (b[1] - a[1]))
            ye = y0 if edge == 2 else y1
            t = (ye - a[1]) / (b[1] - a[1])
            return (a[0] + t * (b[0] - a[0]), ye)

        prev = pts[-1]
        for cur in pts:
            if inside(cur):
                if not inside(prev):
                    out.append(cross(prev, cur))
                out.append(cur)
            elif inside(prev):
                out.append(cross(prev, cur))
            prev = cur
        pts = out
    if len(pts) < 3:
        return None
    q = np.array(pts + [pts[0]], float)
    area = 0.5 * np.sum(q[:-1, 0] * q[1:, 1] - q[1:, 0] * q[:-1, 1])
    if abs(area) < 1e-9:
        return None
    return q


def _d(poly):
    return 'M' + ' L'.join(f'{x:.4f},{y:.4f}' for x, y in poly) + ' Z'


def _write_svg(rect, fill_groups, outline_polys, fills_layer, outline_layer):
    """a temporary SVG with the clipped layers (no transforms; one path per colour group,
    in painting order)"""
    x0, y0, x1, y1 = rect
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0} {y0} {x1 - x0} {y1 - y0}">']
    if fill_groups:
        parts.append(f'<g id="{fills_layer}">')
        for rgb, polys in fill_groups:
            parts.append(f'<path fill="{common.hex_color(rgb)}" d="{" ".join(_d(p) for p in polys)}"/>')
        parts.append('</g>')
    if outline_polys:
        parts.append(f'<g id="{outline_layer}"><path fill="#000000" d="{" ".join(_d(p) for p in outline_polys)}"/></g>')
    parts.append('</svg>')
    fd, path = tempfile.mkstemp(suffix='.svg', prefix='svg2pes_hoop_')
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write('\n'.join(parts))
    return path


def _global_palette(groups, bbox, size, k, seed):
    """the thread colours of the whole design (as the one-hooping conversion picks them),
    so that every part uses the same threads: groups recoloured to them"""
    import handfill
    x0, y0, x1, y1 = bbox
    ppmm = 3.0
    scale = size / max(x1 - x0, y1 - y0)
    s = scale * ppmm
    w = int(round((x1 - x0) * s)) + 2; h = int(round((y1 - y0) * s)) + 2
    lab = np.full((h, w), -1, np.int32)
    for gi, (_, polys) in enumerate(groups):
        lab[raster.fill_nonzero(polys, x0, y0, s, w, h)] = gi
    gid, area = np.unique(lab[lab >= 0], return_counts=True)
    if not len(gid):
        return groups
    assign, palette = handfill.reduce_palette([groups[g][0] for g in gid], area, k, seed)
    pal_lab = common.rgb_to_lab(palette)
    out = []
    for gi, (rgb, polys) in enumerate(groups):
        hit = np.flatnonzero(gid == gi)
        if len(hit):
            c = palette[assign[hit[0]]]
        else:
            d = ((pal_lab - common.rgb_to_lab([rgb])) ** 2).sum(1)
            c = palette[int(np.argmin(d))]
        out.append((tuple(int(v) for v in c), polys))
    return out


def split_svg(args, src):
    """Modes without crosses: rectangles with overlap, each converted by the normal mode.
    Returns (parts, info) like split_cross."""
    import handfill
    import layers
    field = parse_hoop(args.hoop)
    margin = float(args.hoop_margin)
    ov = max(0.0, float(args.hoop_overlap))
    need = layers.needed_layers(args.mode, args.layer, args.fills_layer, getattr(args, 'outline_match', 'off'))
    wants_outline = args.mode in ('outlines', 'both') or (args.mode == 'crewel' and args.crewel_outline)
    groups = handfill.fill_groups(src, args.fills_layer) if args.fills_layer in need else []
    opolys = []
    if wants_outline:
        try:
            opolys = list(raster.outline_polygons(src, args.layer)[0])
        except SystemExit:
            if args.mode == 'outlines':
                raise
    allp = np.vstack([p for _, ps in groups for p in ps] + opolys)
    bbox = (*allp.min(0), *allp.max(0))
    scale = args.size / max(bbox[2] - bbox[0], bbox[3] - bbox[1])     # mm per SVG unit
    W_mm, H_mm = (bbox[2] - bbox[0]) * scale, (bbox[3] - bbox[1]) * scale
    if groups:
        k = args.crewel_colors if args.mode == 'crewel' else args.colors
        groups = _global_palette(groups, bbox, args.size, max(1, int(k)), args.seed)
    uw = field[0] - 2 * margin - 2 * ov - 2 * (MARK_ARM + MARK_IN)
    uh = field[1] - 2 * margin - 2 * ov - 2 * (MARK_ARM + MARK_IN)
    if uw < 10 or uh < 10:
        raise SystemExit(f'--hoop-margin {margin:g} mm leaves too little of the {field[0]:g} x {field[1]:g} mm hoop')
    nbx = max(1, math.ceil(W_mm / (field[0] - 2 * margin) - 1e-9))
    nby = max(1, math.ceil(H_mm / (field[1] - 2 * margin) - 1e-9))
    if nbx > 1:
        nbx = max(nbx, math.ceil(W_mm / uw - 1e-9))
    if nby > 1:
        nby = max(nby, math.ceil(H_mm / uh - 1e-9))
    xs = [W_mm * k / nbx for k in range(nbx + 1)]
    ys = [H_mm * k / nby for k in range(nby + 1)]
    raw = []
    for by in range(nby):
        for bx in range(nbx):
            b = by * nbx + bx
            rect = (xs[bx], ys[by], xs[bx + 1], ys[by + 1])
            g = _grow_rect(rect, ov, b, nbx, nby)
            r_svg = (bbox[0] + g[0] / scale, bbox[1] + g[1] / scale, bbox[0] + g[2] / scale, bbox[1] + g[3] / scale)
            fg = []
            for rgb, polys in groups:
                cp = [q for q in (clip_polygon(p, r_svg) for p in polys) if q is not None]
                if cp:
                    fg.append((rgb, cp))
            op = [q for q in (clip_polygon(p, r_svg) for p in opolys) if q is not None]
            raw.append(dict(b=b, bx=bx, by=by, rect=rect, grown=g, r_svg=r_svg, fills=fg, outlines=op))
    # marks between neighbours (a sewn before b, sharing a side)
    by_b = {r['b']: r for r in raw}
    for r in raw:
        r['marks_in'], r['marks_out'] = [], []
    for r in raw:
        if not (r['fills'] or r['outlines']):
            continue
        for a_ in (r['b'] - 1 if r['bx'] > 0 else None, r['b'] - nbx if r['by'] > 0 else None):
            if a_ is None or not (by_b[a_]['fills'] or by_b[a_]['outlines']):
                continue
            x0, y0, x1, y1 = r['rect']
            d = ov + MARK_IN + MARK_ARM
            if a_ == r['b'] - 1:          # a on the left
                L = y1 - y0
                pts = [(x0 + d, y0 + 0.2 * L), (x0 + d, y0 + 0.8 * L)]
            else:                         # a above
                L = x1 - x0
                pts = [(x0 + 0.2 * L, y0 + d), (x0 + 0.8 * L, y0 + d)]
            r['marks_in'].append((a_, pts))
            by_b[a_]['marks_out'] += pts
    parts = []
    for r in raw:
        if not (r['fills'] or r['outlines']):
            continue
        mode = args.mode
        if mode == 'both' and not r['outlines']:
            mode = 'handfill'
        elif mode == 'both' and not r['fills']:
            mode = 'outlines'
        elif mode in ('handfill', 'crewel') and not r['fills']:
            continue
        path = _write_svg(r['r_svg'], r['fills'], r['outlines'], args.fills_layer, args.layer)
        g = r['grown']
        opts = {k: v for k, v in vars(args).items() if k in svg2pes.default_options()}
        opts.update(mode=mode, size=max(g[2] - g[0], g[3] - g[1]), bbox=r['r_svg'], hoopings=False, tiles=False)
        try:
            res = svg2pes.convert(path, **opts)
        except SystemExit as e:
            if 'empty' in str(e) or 'nothing to embroider' in str(e):
                continue
            raise
        finally:
            os.remove(path)
        pat = pe.read_pes(io.BytesIO(res['pes']))
        for th, t in zip(pat.threadlist, res['stats'].get('threads') or []):
            if t['brand']:
                th.design_hex = t['design']      # threads.apply matches the design colour, not the thread's
        centre = ((g[0] + g[2]) / 2, (g[1] + g[3]) / 2)
        prelude = []
        marks_in = [p for _, pts in r['marks_in'] for p in pts]
        if marks_in:
            th = pat.threadlist[0] if pat.threadlist else None
            col = ((th.color >> 16) & 255, (th.color >> 8) & 255, th.color & 255) if th is not None else (0, 0, 0)
            prelude.append((col, [mark_points(x, y) for x, y in marks_in]))
        final, n_pre = finish_part(pat, centre, prelude, r['marks_out'])
        parts.append(dict(block=r['b'], centre=centre, rect=r['rect'], pattern=final, check_threads=n_pre,
                          checks=[], marks_in=r['marks_in'], marks_out=r['marks_out'],
                          design_trims=int(res['stats'].get('jumps', res['stats'].get('trims', 0)))))
    seams = []
    for x in xs[1:-1]:
        seams.append(((x, 0.0), (x, H_mm)))
    for y in ys[1:-1]:
        seams.append(((0.0, y), (W_mm, y)))
    return parts, dict(nbx=nbx, nby=nby, size_mm=(W_mm, H_mm), seams=seams, cell=None, field=field, margin=margin,
                       overlap=ov)


# ----------------------------------------------------------------------------
# entry: split any input
# ----------------------------------------------------------------------------
def split(args):
    """Cut the design in args.input into hoopings.
    Returns dict(parts=[dict(name, pes, centre, rect, info, ...)], info, plan_lines)."""
    import chart
    import layers
    tmp = None
    if chart.is_chart(args.input):
        args.mode = 'cross'
        d = chart.chart_data(args)
        parts, info = split_cross(args, d['cells'], d['palette'], float(args.cross), d['lines'], d['knots'],
                                  blends=d['blends'])
        info['chart'] = [int(d['chart']['width']), int(d['chart']['height'])]
    else:
        src, notes, tmp = layers.prepare(args.input, layers.needed_layers(args.mode, args.layer, args.fills_layer, getattr(args, 'outline_match', 'off')),
                                         args.outline_source)
        try:
            if args.mode in CROSS_MODES:
                grid, palette, cell, outline, blends = _svg_cross(args, src)
                parts, info = split_cross(args, grid, palette, cell, outline=outline, blends=blends)
            else:
                parts, info = split_svg(args, src)
        finally:
            if tmp:
                os.remove(tmp)
        info['layer_notes'] = notes
    if not parts:
        raise SystemExit('nothing to embroider')
    for n, p in enumerate(parts, 1):
        p['number'] = n
        p['pes'], p['info'] = pattern_info(p['pattern'], getattr(args, 'threads', 'design'))
        p['ext'] = getattr(args, 'format', None) or 'pes'
        p['data'] = pesio.export(p['pes'], p['ext'])    # the file in the chosen format
    info['mode'] = args.mode
    W, H = info['field']
    for p in parts:
        bw, bh = p['info']['bbox_mm']
        p['fits'] = bw <= W + 1e-6 and bh <= H + 1e-6
    return dict(parts=parts, info=info)


def part_names(base, parts):
    return [f'{base}_hoop{p["number"]}.{p.get("ext", "pes")}' for p in parts]


def plan_lines(result, base):
    """the hooping guide as text (English, like the rest of the program)"""
    parts, info = result['parts'], result['info']
    W, H = info['field']
    names = part_names(base, parts)
    sw, sh = info['size_mm']
    cross = info.get('cell')
    L = [f'{base}: {sw:.0f} x {sh:.0f} mm design in {len(parts)} hoopings, hoop field {W:g} x {H:g} mm'
         + (f', crosses {cross:g} mm' if cross else '') + '.']
    L.append('Positions are from the top-left corner of the whole design: x to the right, y down, in mm.')
    L.append('')
    L.append('Before you start: mark the centre of every hooping on the fabric (the plan picture shows the '
             'hoop for each part). Hoop the fabric straight: line up its weave with the grid of the hoop '
             'template. Rotation cannot be fixed on the machine screen, a shift can.')
    L.append('Fuse one piece of iron-on stabilizer to the back of the whole fabric before the first hooping, so '
             'the fabric stretches the same in every hooping.')
    L.append('')
    by_block = {p['block']: p['number'] for p in parts}
    for p, nm in zip(parts, names):
        cx, cy = p['centre']
        i = p['info']
        L.append(f'{p["number"]}. {nm}: hoop centre at x {cx:.1f}, y {cy:.1f} mm. '
                 f'{i["bbox_mm"][0]:.0f} x {i["bbox_mm"][1]:.0f} mm, {i["stitches"]} stitches, '
                 f'{i["colors"]} thread blocks, {p["design_trims"]} jumps with trims in the design.' + ('' if p['fits'] else ' DOES NOT FIT THE HOOP.'))
        th = i.get('threads') or []
        if th and th[0]['brand']:
            L.append('   Threads: ' + ', '.join(f"{t['n']}. {t['number']} {t['name']}" for t in th))
        if p['checks']:
            for a_, pts in p['checks']:
                L.append(f'   Check first: thread 1 sews the top leg of {len(pts)} seam crosses at both ends of the seam with part '
                         f'{by_block.get(a_, "?")} (at ' + ', '.join(f'x {x:.0f} y {y:.0f}' for x, y in pts)
                         + '), no lock stitches, then the machine stops. The legs must close the half crosses '
                           'of the earlier part into exact crosses. Not exact: pull the thread out, move the design '
                           'on the screen (or re-hoop) and start the file again.')
        if p['marks_in']:
            for a_, pts in p['marks_in']:
                L.append(f'   Check first: the machine sews 2 "+" marks next to part {by_block.get(a_, "?")} '
                         f'(at ' + ', '.join(f'x {x:.0f} y {y:.0f}' for x, y in pts)
                         + ') and stops. They must fall on the "+" marks the earlier part left. Exact: pull all '
                           'the marks out (no lock stitches) and go on. Not exact: pull them out, move the design '
                           'on the screen and start the file again.')
        if p['marks_out']:
            L.append(f'   At the end it sews {len(p["marks_out"])} "+" marks without lock stitches for the next '
                     'part: leave them until that part is checked.')
        if p['check_threads']:
            L.append(f'   The first {p["check_threads"]} thread block(s) are the check; the design starts after '
                     'the stop.')
    if info.get('cell'):
        L.append('')
        L.append('Seams: the parts meet along an irregular staircase of crosses. On the seam the earlier part sews '
                 'only the "/" leg; the later part closes these crosses with the "\\" leg. Back stitches near a '
                 'seam are sewn by the later part, on top.')
    else:
        L.append('')
        L.append(f'Seams: straight lines; each part reaches {info.get("overlap", 0):g} mm past the seam into its '
                 'neighbour, so lines meet without a gap.')
    import threads as _threads
    allth = [t for p in parts for t in (p['info'].get('threads') or [])]
    if allth and allth[0]['brand']:
        buy = _threads.shopping_list(allth)
        L.append('')
        L.append(f"Threads to buy ({allth[0]['brand']}), {len(buy)} spool(s): "
                 + ', '.join(f"{b['number']} {b['name']}" for b in buy) + '.')
    return L


# ----------------------------------------------------------------------------
# plan picture (PIL only: works in the browser too)
# ----------------------------------------------------------------------------
PART_COLOURS = [(194, 24, 91), (25, 118, 210), (56, 142, 60), (245, 124, 0), (123, 31, 162), (0, 131, 143),
                (93, 64, 55), (198, 40, 40), (48, 63, 159)]


def _font(size):
    from PIL import ImageFont
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def global_stitches(result):
    """every part's stitches in design mm: [(part number, [(x, y, kind, rgb), ...])]"""
    out = []
    for p in result['parts']:
        pat = pe.read_pes(io.BytesIO(p['pes']))
        cx, cy = p['centre']
        threads = pat.threadlist or []
        ti = 0
        pts = []
        for x, y, c in pat.stitches:
            cmd = c & pe.COMMAND_MASK
            if cmd == pe.COLOR_CHANGE:
                ti += 1
                continue
            if cmd not in (pe.STITCH, pe.JUMP):
                continue
            th = threads[min(ti, len(threads) - 1)] if threads else None
            rgb = ((th.color >> 16) & 255, (th.color >> 8) & 255, th.color & 255) if th is not None else (0, 0, 0)
            pts.append((cx + x / U, cy + y / U, 'stitch' if cmd == pe.STITCH else 'jump', rgb, ti))
        out.append((p['number'], pts))
    return out


def plan_png(result, base, lines=None, px_per_mm=None):
    """the printable plan: design, parts, hoops, order, then the guide text"""
    from PIL import Image, ImageDraw
    parts, info = result['parts'], result['info']
    W, H = info['field']
    boxes = []
    for p in parts:
        cx, cy = p['centre']
        boxes.append((cx - W / 2, cy - H / 2, cx + W / 2, cy + H / 2))
    sw, sh = info['size_mm']
    x0 = min([0.0] + [b[0] for b in boxes]) - 4; y0 = min([0.0] + [b[1] for b in boxes]) - 4
    x1 = max([sw] + [b[2] for b in boxes]) + 4; y1 = max([sh] + [b[3] for b in boxes]) + 4
    page_w = 1600
    k = px_per_mm or (page_w - 80) / (x1 - x0)
    k = min(k, 1100 / (y1 - y0) * 1.6)
    draw_w, draw_h = int((x1 - x0) * k), int((y1 - y0) * k)
    lines = lines if lines is not None else plan_lines(result, base)
    font = _font(22); small = _font(18); big = _font(int(min(120, max(36, k * 12))))
    # wrap the text
    import textwrap
    wrapped = []
    for ln in lines:
        wrapped += textwrap.wrap(ln, 120, subsequent_indent='     ') or ['']
    text_h = 30 * len(wrapped) + 40
    img = Image.new('RGB', (max(page_w, draw_w + 80), draw_h + 120 + text_h), (255, 255, 255))
    d = ImageDraw.Draw(img)
    ox, oy = 40, 80

    def P(x, y):
        return (ox + (x - x0) * k, oy + (y - y0) * k)

    d.text((40, 24), f'{base}: {len(parts)} hoopings, sew them in this order', fill=(0, 0, 0), font=_font(30))
    # design outline
    d.rectangle([P(0, 0), P(sw, sh)], outline=(200, 200, 200), width=1)
    for num, pts in global_stitches(result):
        prev = None
        for x, y, kind, rgb, ti in pts:
            q = P(x, y)
            if prev is not None and kind == 'stitch':
                d.line([prev, q], fill=rgb, width=max(1, int(round(k * 0.35))))
            prev = q
    # seams
    for a, b in info['seams']:
        d.line([P(*a), P(*b)], fill=(229, 57, 53), width=2)
    # hoops, centres, numbers
    for p, bx in zip(parts, boxes):
        col = PART_COLOURS[(p['number'] - 1) % len(PART_COLOURS)]
        rx0, ry0 = P(bx[0], bx[1]); rx1, ry1 = P(bx[2], bx[3])
        for t in range(0, int(rx1 - rx0), 14):     # dashed hoop field
            d.line([(rx0 + t, ry0), (min(rx1, rx0 + t + 7), ry0)], fill=col, width=2)
            d.line([(rx0 + t, ry1), (min(rx1, rx0 + t + 7), ry1)], fill=col, width=2)
        for t in range(0, int(ry1 - ry0), 14):
            d.line([(rx0, ry0 + t), (rx0, min(ry1, ry0 + t + 7))], fill=col, width=2)
            d.line([(rx1, ry0 + t), (rx1, min(ry1, ry0 + t + 7))], fill=col, width=2)
        cx, cy = P(*p['centre'])
        d.line([(cx - 14, cy), (cx + 14, cy)], fill=col, width=3)
        d.line([(cx, cy - 14), (cx, cy + 14)], fill=col, width=3)
        r = big.size if hasattr(big, 'size') else 40
        d.ellipse([cx - r * 0.7, cy - r * 0.7 - r, cx + r * 0.7, cy + r * 0.7 - r], fill=(255, 255, 255), outline=col, width=4)
        d.text((cx, cy - r), str(p['number']), fill=col, font=big, anchor='mm')
        d.text((rx0 + 6, ry0 + 4), f'hoop {p["number"]}', fill=col, font=small)
        for _, pts in p['checks']:
            for x, y in pts:
                qx, qy = P(x, y)
                d.ellipse([qx - 9, qy - 9, qx + 9, qy + 9], outline=(0, 0, 0), width=3)
        for x, y in p['marks_out']:
            qx, qy = P(x, y)
            d.line([(qx - 9, qy), (qx + 9, qy)], fill=(0, 0, 0), width=3)
            d.line([(qx, qy - 9), (qx, qy + 9)], fill=(0, 0, 0), width=3)
    ty = oy + draw_h + 30
    for ln in wrapped:
        d.text((40, ty), ln, fill=(0, 0, 0), font=font)
        ty += 30
    buf = io.BytesIO()
    img.save(buf, 'PNG', optimize=True)
    return buf.getvalue()


# ----------------------------------------------------------------------------
# CLI and library entry points
# ----------------------------------------------------------------------------


KIND = 'hoopings'      # file names: <base>_hoopings.png / .txt


def zip_bytes(result, base, lines, png, mod=None):
    """all parts, the plan picture and the plan text in one ZIP (mod: hooping or tiles)"""
    mod = mod or sys.modules[__name__]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for p, nm in zip(result['parts'], mod.part_names(base, result['parts'])):
            z.writestr(nm, p.get('data', p['pes']))
        z.writestr(f'{base}_{mod.KIND}.png', png)
        z.writestr(f'{base}_{mod.KIND}.txt', '\r\n'.join(lines) + '\r\n')
    return buf.getvalue()


def run_parts_cli(mod, args):
    """command line for hooping and tiles: the part files next to the output, the plan
    picture and text, and the plan printed"""
    out = args.output or os.path.splitext(args.input)[0] + '.pes'
    base_path = os.path.splitext(out)[0]
    base = os.path.basename(base_path)
    folder = os.path.dirname(base_path)
    res = mod.split(args)
    lines = mod.plan_lines(res, base)
    for p, nm in zip(res['parts'], mod.part_names(base, res['parts'])):
        with open(os.path.join(folder, nm), 'wb') as f:
            f.write(p.get('data', p['pes']))
        print(f'wrote {os.path.join(folder, nm)}')
    png = mod.plan_png(res, base, lines)
    with open(f'{base_path}_{mod.KIND}.png', 'wb') as f:
        f.write(png)
    with open(f'{base_path}_{mod.KIND}.txt', 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    print(f'plan {base_path}_{mod.KIND}.png, {base_path}_{mod.KIND}.txt')
    print()
    for ln in lines:
        print(ln)


def convert_parts(mod, path, base, options):
    """library entry point for hooping and tiles, everything in memory:
    dict(result=split() result, lines=plan text, png=plan picture, zip)"""
    opts, args = svg2pes.mode_args(path, options)
    res = mod.split(args)
    lines = mod.plan_lines(res, base)
    png = mod.plan_png(res, base, lines)
    return dict(result=res, lines=lines, png=png, zip=zip_bytes(res, base, lines, png, mod))


def run_cli(args):
    return run_parts_cli(sys.modules[__name__], args)


def convert(path, base='design', /, **options):
    """library entry point for the website: everything in memory.
    Returns dict(result=dict(parts=[dict(name, pes, centre, info, ...)], info), lines, png, zip)"""
    return convert_parts(sys.modules[__name__], path, base, options)
