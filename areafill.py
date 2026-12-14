"""
areafill.py - the decorative fillings a chosen area can be sewn in (areas.py, option
--area-style, the site's "Stitch styles"), besides appliqué, satin and tatami:

  hand-stitch look  fluffy (ragged random satin over a light base), hand-satin,
                    hand-longshort, hatch, cross-hatch: the rows of the hand-style
                    colour fill (handfill.hatch_color), along the length of each piece;
                    textured: the fill of the "Textured fill" style (crewel.py with
                    --crewel-flow lines): dense curved rows from end to end of each
                    piece, random stitch lengths, feathered edge
  Jacobean          every filling of --mode jacobean (jacobean.FILLERS): long-and-short
                    that follows the shape, stem rows, French knots, scattered knots,
                    seeding, brick, trellis, lattice with knots, triangle net, laid and
                    couched, fishbone, chevron, waves, contour rows
  lace              lace-net (the tied diamond net of --mode lace with a triple cord
                    round its edge), lace-beads (the net edged with star-stitch beads),
                    lace-satin (the net edged with a narrow satin cord), pearls (rows of
                    big and small pearls, one inside the other)
  cross stitch      cross (machine cross stitch on a 2 mm grid, the same grid for every
                    area of the design, so crosses of neighbouring areas line up),
                    half-cross (only the "/" leg: a lighter, see-through cover)

sew(style, parts, cur, opts) gives the needle points of one colour's pieces in mm (the
coordinates of areas.build, centred on the design), [(x, y, kind)] with kind 'jump' where
a trim goes, and where the needle ends. Pieces too thin for an open pattern get satin.
"""
import math
import types

import numpy as np
from scipy import ndimage as ndi

PPMM = 8                 # px per mm of the work rasters
PC = 4                   # px per mm of the travel cost grid
CROSS_MM = 2.0           # cross stitch grid step

# id: (label, group, hint). The site lists them in this order (web/static/editor.js mirrors it)
FILLINGS = {
    'fluffy': ('Fluffy', 'hand', 'Fluffy satin with ragged fur-like edges over a light base (like the Fluffy style)'),
    'hand-satin': ('Hand satin', 'hand', 'Even rows of long satin, like satin stitch by hand'),
    'hand-longshort': ('Long-and-short rows', 'hand', 'Straight rows of long and short stitches, like hand shading'),
    'textured': ('Textured fill', 'hand', 'Dense long stitches from end to end of each piece, feathered at the edge '
                 '(like the Textured fill style)'),
    'hatch': ('Hatching', 'hand', 'Sparse light rows, like a pencil sketch'),
    'cross-hatch': ('Cross-hatching', 'hand', 'Two layers of sparse rows that cross, like a sketch'),
    'long-and-short': ('Long-and-short (follows the shape)', 'jacobean', 'Crewel long-and-short that follows the form'),
    'stem-rows': ('Stem-stitch rows', 'jacobean', 'Rows of stem stitch that follow the form'),
    'knots': ('French knots', 'jacobean', 'Close French knots'),
    'dots': ('Scattered knots', 'jacobean', 'Knots scattered over the area'),
    'seeding': ('Seeding', 'jacobean', 'Tiny straight stitches scattered at random'),
    'brick': ('Brick', 'jacobean', 'Short stitches in staggered rows, like bricks'),
    'trellis': ('Trellis', 'jacobean', 'A square trellis of laid threads tied at the crossings'),
    'lattice': ('Lattice with knots', 'jacobean', 'A laid lattice with a knot in every square'),
    'triangles': ('Triangle net', 'jacobean', 'Three families of lines that make a net of triangles'),
    'laid': ('Laid and couched', 'jacobean', 'Close laid threads held by a sparse grid on top'),
    'fishbone': ('Fishbone', 'jacobean', 'Open V stitches to a vein down the middle'),
    'chevron': ('Chevron', 'jacobean', 'Rows of zigzag'),
    'waves': ('Waves', 'jacobean', 'Rows of waves'),
    'contour': ('Contour rows', 'jacobean', 'Rows that follow the edge, one inside the other'),
    'lace-net': ('Lace net', 'lace', 'The tied diamond net of the lace style with a cord round the edge'),
    'lace-beads': ('Lace net + beads', 'lace', 'The lace net edged with a string of beads'),
    'lace-satin': ('Lace net + satin edge', 'lace', 'The lace net edged with a narrow satin cord'),
    'pearls': ('Pearls', 'lace', 'Rows of big and small star-stitch pearls'),
    'cross': ('Cross stitch', 'cross', 'Machine cross stitch on a 2 mm grid'),
    'half-cross': ('Half crosses', 'cross', 'Only one leg of every cross: a lighter cover'),
}
GROUPS = {'hand': 'Hand-stitch look', 'jacobean': 'Jacobean fillings', 'lace': 'Lace', 'cross': 'Cross stitch'}
# fillings that cover the area (travel under them hides); the others show the fabric
COVER = {'fluffy', 'hand-satin', 'hand-longshort', 'textured', 'long-and-short', 'stem-rows', 'cross'}
HAND = {'fluffy': ('satin', 'strong'), 'hand-satin': ('satin', None), 'hand-longshort': ('longshort', None),
        'hatch': ('hatch', None), 'cross-hatch': ('hatch', None)}
TEXTURED_ROWS = 0.36            # textured: mm between rows (as the Textured fill style)
TEXTURED_FUZZ = 0.6             # textured: rows end up to this far outside the piece (feathered edge)
CROSS_HATCH_TURN = 75.0          # degrees between the two layers of cross-hatching (as in botanical.py)


def label(style):
    return FILLINGS[style][0] if style in FILLINGS else style.capitalize()


# ---------------------------------------------------------------------------
# rasters
# ---------------------------------------------------------------------------
def _raster(parts, ppmm=PPMM, origin=None, pad=1.5):
    """bool mask of the pieces (mm) and its origin (mm of pixel corner (0, 0))"""
    import cv2
    b = np.array([p.bounds for p in parts])
    if origin is None:
        origin = (float(b[:, 0].min()) - pad, float(b[:, 1].min()) - pad)
    ox, oy = origin
    W = int(math.ceil((b[:, 2].max() + pad - ox) * ppmm)) + 1
    H = int(math.ceil((b[:, 3].max() + pad - oy) * ppmm)) + 1
    m = np.zeros((H, W), np.uint8)

    def px(r):
        return np.round((np.asarray(r.coords)[:, :2] - (ox, oy)) * ppmm - 0.5).astype(np.int32)
    for p in parts:
        cv2.fillPoly(m, [px(p.exterior)], 1)
        for r in p.interiors:
            cv2.fillPoly(m, [px(r)], 0)
    return m.astype(bool), (ox, oy)


def _axis_angle(m):
    """degrees of the long axis of mask m (image y down)"""
    ys, xs = np.nonzero(m)
    if len(xs) < 3:
        return 0.0
    P = np.column_stack([xs, ys]).astype(float)
    _, V = np.linalg.eigh(np.cov((P - P.mean(0)).T) + 1e-9 * np.eye(2))
    d = V[:, 1]
    return math.degrees(math.atan2(d[1], d[0]))


def _too_thin(m, ppmm=PPMM):
    return ndi.binary_erosion(m, iterations=int(0.5 * ppmm)).sum() < 2 * ppmm ** 2


def _seq(runs, origin, cur):
    """routed runs [[(x, y, kind)]] in mask mm -> one sequence in design mm, 'jump' between runs"""
    ox, oy = origin
    seq = []
    for r in runs:
        r = [(float(q[0]) + ox, float(q[1]) + oy, q[2] if len(q) > 2 else 'fill') for q in r]
        if len(r) < 2:
            continue
        if seq:
            seq.append((r[0][0], r[0][1], 'jump'))
        seq += r
    if seq:
        seq[0] = (seq[0][0], seq[0][1], 'start')
        cur = np.array(seq[-1][:2])
    return seq, cur


def _join(a, b, cur):
    """two sequences one after the other: a jump between them"""
    if not b:
        return a, cur
    if a:
        a = a + [(b[0][0], b[0][1], 'jump')] + b[1:]
    else:
        a = list(b)
    return a, np.array(a[-1][:2])


# ---------------------------------------------------------------------------
# Jacobean fillings
# ---------------------------------------------------------------------------
def _jacobean(style, parts, cur, opts, hide=None):
    import crewel
    import jacobean
    cover = style in COVER
    textured = style == 'textured'
    if textured:
        style = 'long-and-short'
    wmin, amin = jacobean.STITCHES[style][1], jacobean.STITCHES[style][3]
    # pieces too small or thin for the pattern (a trellis needs room for a few squares) get satin
    m, origin = _raster(parts)
    rng = np.random.default_rng(int(opts.get('seed', 1) or 1))
    wide, thin = [], []
    for p in parts:
        mp, _ = _raster([p], origin=origin, pad=0)
        mp = np.pad(mp, ((0, max(0, m.shape[0] - mp.shape[0])), (0, max(0, m.shape[1] - mp.shape[1]))))[:m.shape[0], :m.shape[1]]
        a, w, _, _ = jacobean.features(mp, PPMM)
        ok = w >= 0.8 * wmin and a >= 0.5 * amin and (cover or not _too_thin(mp))
        (wide if ok else thin).append((p, mp))
    seq = []
    if wide:
        mw = np.zeros(m.shape, bool)
        for _, mp in wide:
            mw |= mp
        lab, n = ndi.label(mw)
        T = crewel.flow_field(np.where(mw, lab, -1), PPMM)
        if textured:
            T = crewel.part_axes(T, np.where(mw, lab, -1), np.zeros(m.shape, bool), PPMM)
        ctx = dict(F=crewel.Field(T, PPMM), ppmm=PPMM, rng=rng, ink=np.zeros(m.shape, bool))
        lines, tops = [], []
        for i in range(1, n + 1):
            if textured:
                pm = lab == i
                band = ndi.distance_transform_edt(~pm) <= TEXTURED_FUZZ * PPMM
                lines += [[tuple(q) for q in crewel.cut(P, rng)] for P in
                          crewel.streamlines(pm, band, ctx['F'], PPMM, rng, d_sep=TEXTURED_ROWS,
                                             overshoot=TEXTURED_FUZZ)]
                continue
            if style == 'brick':      # level rows or rows along the piece: the one that fits more bricks
                ln, tp = max(_brick(lab == i, ctx), jacobean.FILLERS[style](lab == i, ctx), key=lambda r: len(r[0]))
            else:
                ln, tp = jacobean.FILLERS[style](lab == i, ctx)
            lines += [l for l in ln if len(l) >= 2]
            tops += [t for t in tp if len(t) >= 2]
        seq, cur = _route(lines, tops, mw, origin, cur, cover, hide)
    if thin:
        s2, cur = _machine([p for p, _ in thin], cur, opts, 'satin')
        seq, cur = _join(seq, s2, cur)
    return seq, cur


def _hidden(hide, origin, shape, ppmm):
    """bool map (shape, at ppmm, corner at origin mm) of where the design sewn on top hides travel"""
    out = np.zeros(shape, bool)
    if hide is None:
        return out
    d = hide.design
    if ppmm != HIDE_PPMM:
        import cv2
        d = cv2.resize(d.astype(np.uint8), None, fx=ppmm / HIDE_PPMM, fy=ppmm / HIDE_PPMM,
                       interpolation=cv2.INTER_NEAREST) > 0
    di = int(round((origin[1] - hide.origin[1]) * ppmm)); dj = int(round((origin[0] - hide.origin[0]) * ppmm))
    H, W = shape
    i0, j0 = max(0, -di), max(0, -dj)
    i1, j1 = min(H, d.shape[0] - di), min(W, d.shape[1] - dj)
    if i1 > i0 and j1 > j0:
        out[i0:i1, j0:j1] = d[i0 + di:i1 + di, j0 + dj:j1 + dj]
    return out


def _brick(m, ctx, length=2.8, height=1.2, gap=1.0, row_gap=1.0, step=0.4):
    """brick filling in level rows, like a wall (crewel.brick lays its rows along the long
    axis of the piece; on a chosen area of any shape level rows fit far more whole bricks)"""
    ppmm, rng = ctx['ppmm'], ctx['rng']
    er = ndi.binary_erosion(m, iterations=max(1, int(0.4 * ppmm)))
    if not er.any():
        return [], []
    H, W = er.shape
    ys, xs = np.nonzero(er)
    out = []
    pu, pv = length + gap, height + row_gap
    v0 = ys.min() / ppmm + rng.uniform(0, pv)
    u0 = rng.uniform(0, pu)
    k = max(4, int(round(2 * length / step)))

    def inside(q):
        j, i = int(q[0] * ppmm), int(q[1] * ppmm)
        return 0 <= i < H and 0 <= j < W and er[i, j]
    for ri, vv in enumerate(np.arange(v0, (ys.max() + 1) / ppmm, pv)):
        shift = u0 + (pu / 2 if ri % 2 else 0)
        for uu in np.arange(xs.min() / ppmm - pu + shift % pu, (xs.max() + 1) / ppmm, pu):
            pts = [(uu + length * t, vv + (-1 if j % 2 == 0 else 1) * height / 2)
                   for j, t in enumerate(np.linspace(0, 1, k + 1))]
            if all(inside(q) for q in pts[::3] + [pts[-1]]):
                out.append(pts)
    return out, []


def _route(lines, tops, m, origin, cur, cover, hide=None):
    """lines (and ties on top) of one colour chained into runs (crewel.route): travel inside
    a covering filling hides; over the open patterns and the fabric at most a few mm show"""
    import crewel
    if not lines and not tops:
        return [], cur
    f = PPMM // PC
    own = m[::f, ::f]
    cost = np.full(own.shape, 6.0)
    cost[own] = 1.5 if cover else 30.0
    vis = ~own | (not cover)
    under = _hidden(hide, origin, own.shape, PC)       # under the lines sewn on top
    cost[under] = 1.0
    vis = vis & ~under
    start = (float(cur[0]) - origin[0], float(cur[1]) - origin[1])
    runs, p_ = crewel.route(lines, cost, PC, start, own=own, visible=vis, max_visible=MAX_VISIBLE) if lines else ([], start)
    if tops:
        tcost = cost.copy()
        for l in lines:                 # ties travel along the laid threads under them
            L_ = np.asarray(l, float)[:, :2]
            t_ = np.linspace(0, 1, 16)
            Q = (L_[:-1, None, :] + (L_[1:] - L_[:-1])[:, None, :] * t_[None, :, None]).reshape(-1, 2)
            qi = np.clip((Q[:, 1] * PC).astype(int), 0, tcost.shape[0] - 1)
            qj = np.clip((Q[:, 0] * PC).astype(int), 0, tcost.shape[1] - 1)
            tcost[qi, qj] = np.minimum(tcost[qi, qj], 3.0)
        truns, p_, joined = crewel.route(tops, tcost, PC, p_, own=own, visible=vis, join=bool(runs), max_visible=MAX_VISIBLE)
        if joined and runs and truns:
            runs = runs[:-1] + [runs[-1] + truns[0]]
            truns = truns[1:]
        runs = runs + truns
    return _seq(runs, origin, cur)


# ---------------------------------------------------------------------------
# hand-stitch look
# ---------------------------------------------------------------------------
def _hand(style, parts, cur, opts, hide=None):
    import handfill
    import randsatin
    hs, rs = HAND[style]
    st = handfill.STYLES[hs]
    m, origin = _raster(parts)
    rng = np.random.default_rng(int(opts.get('seed', 1) or 1))
    lab, n = ndi.label(m)
    # travel between the pieces: a short hop over the fabric (it shows, so only a few mm)
    near = ndi.binary_dilation(m, iterations=int(3 * PPMM))
    tcost = np.where(near & ~m, 6.0, np.inf)
    tcost[_hidden(hide, origin, m.shape, PPMM) & ~m] = 1.5     # under the lines sewn on top
    saved = (randsatin._State.params, randsatin._State.rng)
    seq = []
    try:
        # each piece along its own length (pine needles, petals): pieces with about the same
        # direction are sewn together, so travel can join them
        groups = {}
        for i in range(1, n + 1):
            mi = lab == i
            a = round(_axis_angle(mi) / 15.0) * 15.0 % 180.0
            groups.setdefault(a, np.zeros(m.shape, bool))
            groups[a] |= mi
        for a, gm in sorted(groups.items()):
            layers = []
            if style == 'fluffy':
                b = handfill.BASES['light']
                layers.append(('base', a + 90.0, b['spacing'], b['stitch'], 0.15, None))
            layers.append(('fill', a, st['spacing'], st['stitch'], st['jitter'], rs))
            if style == 'cross-hatch':
                layers.append(('fill', a + CROSS_HATCH_TURN, st['spacing'], st['stitch'], st['jitter'], None))
            for kind, ang, spacing, L, jitter, level in layers:
                randsatin.configure(level or 'off', opts.get('random_satin_seed', 1) or 1)
                fr = handfill.Frame(ang, gm.shape, PPMM)
                runs = handfill.hatch_color(gm, fr, spacing, L, jitter, 3.0, rng, tcost=tcost,
                                            fluffy=bool(level), reach=ndi.binary_dilation(gm, iterations=3))
                runs = [[(q[0], q[1], 'base' if kind == 'base' else q[2]) for q in r] for r in runs]
                runs = _nearest_first(runs, np.asarray(cur, float) - origin)
                s, cur = _seq(runs, origin, cur)
                seq, cur = _join(seq, s, cur)
    finally:
        randsatin._State.params, randsatin._State.rng = saved
    return seq, cur


def _nearest_first(runs, pos):
    """the runs as they are, but starting with the one whose start is nearest to pos"""
    if len(runs) < 2:
        return runs
    k = min(range(len(runs)), key=lambda i: math.hypot(runs[i][0][0] - pos[0], runs[i][0][1] - pos[1]))
    return runs[k:] + runs[:k]


# ---------------------------------------------------------------------------
# lace
# ---------------------------------------------------------------------------
LACE_SPACING, LACE_ANGLE = 1.8, 45.0     # the defaults of --mode lace
PEARL_D, PEARL_GAP = 2.0, 0.3


def _ring_pts(ring, cur, step):
    import fills
    return [np.asarray(q, float) for q in fills._ring_from(ring, cur, step)]


def _lace(style, parts, cur, opts):
    import fills
    import lace
    from styles import satin_column
    seq = []
    seen = {}
    for p in _order(parts, cur):
        piece = []
        if style == 'pearls':
            piece, cur = _pearls(p, cur)
        else:
            if p.buffer(-0.6).is_empty or p.area < 6.0:
                s, cur = _machine([p], cur, opts, 'satin')        # too small for a net
                seq, cur = _join(seq, s, cur)
                continue
            net, end = lace.lattice_piece(p, cur, LACE_SPACING, LACE_ANGLE, tie=True)
            piece += [(q[0], q[1], q[2]) for q in net]
            pos = np.asarray(end if net else cur, float)
            inset = {'lace-net': 0.35, 'lace-beads': 0.75, 'lace-satin': 0.45}[style]
            core = p.buffer(-inset)
            rings = [r for g in lace.handfill_parts(core) for r in [g.exterior] + list(g.interiors) if r.length > 2.0]
            for r in rings:
                pts = _ring_pts(r, pos, 2.0 if style != 'lace-satin' else 1.0)
                hop = fills.travel_edge(p, pos, pts[0], step=2.0) if piece else [pts[0]]
                piece += [(q[0], q[1], 'travel') for q in hop]
                if style == 'lace-net':          # triple cord: there, back, there again
                    run = pts + [pts[0]]
                    cord = run + run[::-1][1:] + run[1:]
                    piece += [(q[0], q[1], 'border') for q in cord]
                elif style == 'lace-beads':
                    run = [(q[0], q[1], 'under') for q in pts + [pts[0]]]
                    chain, _ = lace.bead_chain(run, lace.BEAD_SIZE, lace.BEAD_GAP, False, seen)
                    piece += chain
                else:                            # a run to hold the net, then the satin cord
                    piece += [(q[0], q[1], 'border') for q in pts + [pts[0]]]
                    piece += [(q[0], q[1], 'satin') for q in
                              satin_column(np.array(pts + [pts[0]]), 0.9, closed=True, random=False)]
                pos = np.array(piece[-1][:2], float)
            cur = pos
        if piece:
            piece[0] = (piece[0][0], piece[0][1], 'start')
            seq, cur = _join(seq, piece, np.array(piece[-1][:2]))
    return seq, cur


def _pearls(p, cur):
    """rows of alternating big and small pearls inside p, the outer row first"""
    import lace
    out = []
    dist = PEARL_D / 2 + 0.2
    while True:
        rings = [g for g in lace.handfill_parts(p.buffer(-dist, quad_segs=16)) if g.length >= 3 * PEARL_D]
        if not rings:
            break
        for g in rings:
            row, cnt = lace.pearl_row(g.exterior, PEARL_D, PEARL_GAP, alternate=True)
            if not cnt:
                continue
            if out:
                out.append((row[0][0], row[0][1], 'travel'))
            out += row
            cur = np.array(out[-1][:2])
        dist += PEARL_D + PEARL_GAP
    if not out:                          # a small spot: one pearl
        import styles
        c = p.representative_point()
        out = [(c.x, c.y, 'pearl')] + [(q[0], q[1], 'pearl') for q in styles.pearl(p, np.array([c.x, c.y]), inset=0.15)]
        cur = np.array(out[-1][:2])
    return out, cur


# ---------------------------------------------------------------------------
# cross stitch
# ---------------------------------------------------------------------------
def _cross(style, parts, cur, opts):
    import common
    import crossstitch as cs
    cell = CROSS_MM
    px = int(round(cell * PPMM))
    b = np.array([p.bounds for p in parts])
    gx = math.floor(b[:, 0].min() / cell) * cell        # one grid for every area: crosses line up
    gy = math.floor(b[:, 1].min() / cell) * cell
    m, _ = _raster(parts, origin=(gx, gy), pad=cell)
    H, W = m.shape
    rows, cols = H // px, W // px
    cover = m[:rows * px, :cols * px].reshape(rows, px, cols, px).mean(axis=(1, 3))
    own = cover >= 0.5
    if not own.any():
        return _machine(parts, cur, opts, 'satin')
    cells = np.where(own, 0, -1)
    half = style == 'half-cross'
    passes = 2 if half else common.cross_passes(types.SimpleNamespace(cross_passes='auto'), cell)
    kinds = np.where(own, cs.HALF, cs.FULL) if half else None
    hc = cell / 2
    bold = passes >= 4
    geo = ((0.2 if bold else 0.0) / hc, min(0.3, 0.2 * cell) / hc) if not half else (0.0, 0.0)
    pos = (int(round((cur[0] - gx) / hc)), int(round((cur[1] - gy) / hc)))
    pieces, _ = cs.colour_route(cells, 0, np.zeros(own.shape, bool), pos, passes,
                                10.0 / (cell * math.sqrt(2)), kinds, geo)
    seq = []
    for pc in pieces:
        pts = [(gx + (q[0] + o[0]) * hc, gy + (q[1] + o[1]) * hc, 'travel' if k == 'travel' else 'cross')
               for q, k, o in pc]
        clean = [pts[0]]
        for q in pts[1:]:
            if math.hypot(q[0] - clean[-1][0], q[1] - clean[-1][1]) >= 0.05:
                clean.append(q)
        if len(clean) < 2:
            continue
        clean[0] = (clean[0][0], clean[0][1], 'start')
        seq, cur = _join(seq, clean, np.array(clean[-1][:2]))
    return seq, cur


# ---------------------------------------------------------------------------
def _order(parts, cur):
    from shapely.geometry import Point
    left = list(parts)
    out = []
    c = Point(*cur)
    while left:
        i = min(range(len(left)), key=lambda k: left[k].distance(c))
        p = left.pop(i)
        out.append(p)
        c = p.centroid
    return out


def _machine(parts, cur, opts, mode):
    import areas
    return areas._filled(parts, cur, mode, opts)


def sew(style, parts, cur, opts, hide=None):
    """needle points [(x, y, kind)] of one colour's pieces (shapely polygons, mm) in `style`
    ('jump' = a trim there), and the last needle position"""
    if not parts:
        return [], cur
    cur = np.asarray(cur, float)
    group = FILLINGS[style][1]
    if style in HAND:
        return _hand(style, parts, cur, opts, hide)
    if style == 'textured':
        return _jacobean(style, parts, cur, opts, hide)
    if group == 'jacobean':
        return _jacobean(style, parts, cur, opts, hide)
    if group == 'lace':
        return _lace(style, parts, cur, opts)
    if group == 'cross':
        return _cross(style, parts, cur, opts)
    raise ValueError(f'unknown filling {style}')


# ---------------------------------------------------------------------------
# fewer trims: a jump between two pieces becomes travel where it hides
# ---------------------------------------------------------------------------
HIDE_PPMM = 4                   # px per mm of the hiding map
MAX_VISIBLE = 3.0               # mm of a travel stitch that may show (as in the modes)
MAX_DETOUR = 60.0               # mm: longer travel is not worth it, a trim is better


class Hiding:
    """where travel between pieces of an area hides: under the rest of the design (sewn
    on top of the areas: its stitches, thickened a little) and under areas sewn later"""

    def __init__(self, design_pts, bounds):
        import cv2
        x0, y0, x1, y1 = bounds
        self.origin = (x0 - 5.0, y0 - 5.0)
        self.shape = (int((y1 - y0 + 10) * HIDE_PPMM) + 1, int((x1 - x0 + 10) * HIDE_PPMM) + 1)
        m = np.zeros(self.shape, np.uint8)
        for run in design_pts:
            if len(run) >= 2:
                q = np.round((np.asarray(run, float) - self.origin) * HIDE_PPMM).astype(np.int32)
                cv2.polylines(m, [q], False, 1, thickness=1)
        self.design = m.astype(bool)

    def mask(self, geoms):
        import cv2
        m = np.zeros(self.shape, np.uint8)
        for g in geoms:
            for p in getattr(g, 'geoms', [g]):
                if p.geom_type != 'Polygon' or p.is_empty:
                    continue
                cv2.fillPoly(m, [np.round((np.asarray(p.exterior.coords) - self.origin) * HIDE_PPMM).astype(np.int32)], 1)
                for r in p.interiors:
                    cv2.fillPoly(m, [np.round((np.asarray(r.coords) - self.origin) * HIDE_PPMM).astype(np.int32)], 0)
        return m.astype(bool)

    def join(self, seq, own, later, own_covers):
        """seq with its jumps replaced by travel where at most MAX_VISIBLE mm of it shows.
        own: this colour's area (bool map), later: areas sewn later that cover"""
        from skimage.graph import MCP_Geometric
        if not any(k == 'jump' for _, _, k in seq):
            return seq
        hidden = self.design | later
        cost = np.full(self.shape, 12.0)                     # bare fabric: shows
        cost[own] = 2.0 if own_covers else 12.0              # own colour: on its own stitches
        cost[hidden] = 1.0
        H, W = self.shape
        vis_map = ~hidden & ~(own & own_covers)

        def cell(p):
            j = int(round((p[0] - self.origin[0]) * HIDE_PPMM)); i = int(round((p[1] - self.origin[1]) * HIDE_PPMM))
            return min(H - 1, max(0, i)), min(W - 1, max(0, j))
        out = []
        for x, y, k in seq:
            if k != 'jump' or not out:
                out.append((x, y, k))
                continue
            a, b = out[-1][:2], (x, y)
            if math.hypot(b[0] - a[0], b[1] - a[1]) > MAX_DETOUR:
                out.append((x, y, k)); continue
            ca, cb = cell(a), cell(b)
            mcp = MCP_Geometric(cost, fully_connected=True)
            mcp.find_costs([ca], [cb], find_all_ends=False)
            path = np.array(mcp.traceback(cb))
            steps = np.hypot(*np.diff(path, axis=0).T) / HIDE_PPMM if len(path) > 1 else np.zeros(0)
            vis = float(steps[vis_map[path[1:, 0], path[1:, 1]]].sum()) if len(steps) else 0.0
            if vis > MAX_VISIBLE or steps.sum() > MAX_DETOUR:
                out.append((x, y, k)); continue
            pts = path[:, ::-1] / HIDE_PPMM + self.origin
            # needle points every ~2 mm along the path
            cum = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(pts, axis=0).T))])
            n = max(1, int(math.ceil(cum[-1] / 2.0)))
            for t in np.linspace(0, cum[-1], n + 1)[1:-1]:
                out.append((float(np.interp(t, cum, pts[:, 0])), float(np.interp(t, cum, pts[:, 1])), 'travel'))
            out.append((x, y, 'travel'))
        return out
