"""
crossstitch.py - machine cross-stitch from the *fills* layer.

The colour areas of the fills layer are cut into a square grid (default 2 mm);
every grid cell becomes one cross in the colour that covers most of it. The
stair-steps stay on purpose: the result should look like cross-stitch.

How the thread runs (the structure of a classic machine cross-stitch file):

  * every half-arm of every cross (grid corner -> cell centre) is covered
    exactly --cross-passes times (default 4). Within one cross the first leg
    "/" is sewn as three full diagonal stitches and the top leg "\\" as three
    more, so every arm looks like a 3-strand floss; the fourth pass is the
    thread travelling on to the next cross;
  * every cross reaches --cross-overlap mm past its cell on each side, so the
    crosses overlap their neighbours a little and the fabric pulling in under
    the stitches does not open bare lines along the cell edges (each cross has
    its own needle holes, 2 x overlap apart from the neighbours' holes);
    --cross-underlay adds a "+" under every cross for the bare spots at the
    middles of the cell edges;
  * crosses of one colour that touch (share an edge or a corner) are sewn in
    one continuous run: a depth-first walk over the cells, travelling only
    along the diagonals of crosses of the same colour. No travel line is ever
    visible next to a cross, and there are no jumps inside a piece;
  * separate pieces of one colour are joined by travel under crosses of a
    colour sewn later (it gets covered), up to --cross-travel mm; farther
    pieces get a jump with a trim;
  * every cross has "\\" on top, colours go from light to dark.

    python crossstitch.py flower.svg                 # -> flower_cross.pes + flower_cross_preview.png
    python crossstitch.py flower.svg --cross 2.5 --colors 6
    python svg2pes.py flower.svg --mode cross        # same, through the main CLI
    python svg2pes.py flower.svg --mode cross-outline   # crosses, then the outlines layer on top
    python svg2pes.py flower.svg --mode cross-lines     # only the outlines layer, as lines of crosses

Pure Python (numpy / scipy / pyembroidery), shares the colour handling of
handfill.py (--fills-layer, --colors, --min-area, --grow, --seed).
"""
import argparse
import io
import math
import os
import heapq

import numpy as np
from scipy import ndimage as ndi

import pyembroidery as pe

import handfill
import svg2pes

# options added to the svg2pes parser (dest names); the web UI shows them only in this mode
OPTION_DESTS = ('cross', 'cross_passes', 'cross_overlap', 'cross_spread', 'cross_underlay', 'cross_cover', 'cross_travel', 'cross_min_piece', 'cross_max_trims',
                'chart_colors', 'chart_region', 'chart_blends')
# handfill options this mode uses too
SHARED_DESTS = ('fills_layer', 'colors', 'min_area', 'grow', 'seed')
OWN_COST = 0.2      # travel over crosses of the same colour (same holes) costs this per cell, under later colours 1


def add_arguments(ap):
    g = ap.add_argument_group('machine cross-stitch mode (--mode cross)')
    g.add_argument('--cross', type=float, default=2.0,
                   help='size of one cross (grid step), mm (default 2.0: about 47 crosses across a 4x4" hoop)')
    g.add_argument('--cross-passes', type=int, choices=[2, 4], default=4,
                   help='times every arm of a cross is covered: 4 = each arm sewn 3x plus one pass of '
                        'the travelling thread, bold like floss (default); 2 = light, each arm once')
    g.add_argument('--cross-overlap', type=float, default=0.2,
                   help='every cross reaches this far, mm, past its grid cell on each side, so neighbouring '
                        'crosses overlap: the fabric pulls in under dense stitching and without overlap thin '
                        'bare lines open along the cell edges. Also gives the four crosses around a grid corner '
                        'four needle holes instead of one shared, much punched hole (default 0.2; 0 = off)')
    g.add_argument('--cross-spread', type=float, default=0.3,
                   help='bold crosses: the three passes of each leg lie side by side this far apart, mm, instead '
                        'of in the same holes, so every leg is wider (like floss strands) and covers more fabric. '
                        'Legs about 1 mm wide; at most 1/5 of the cross size (default 0.3; 0 = crisp thin legs, all passes in the same holes)')
    g.add_argument('--cross-underlay', action=argparse.BooleanOptionalAction, default=False,
                   help='sew a small "+" under every cross (edge middle to edge middle, in the same colour, only '
                        'towards neighbours of the same colour): an "x" leaves the fabric bare at the middles of '
                        'the cell edges, this hides those white specks between crosses (default off)')
    g.add_argument('--cross-cover', type=float, default=0.5,
                   help='a grid cell gets a cross when at least this share of it is coloured (default 0.5)')
    g.add_argument('--cross-travel', type=float, default=10.0,
                   help='separate pieces of one colour closer than this, mm, are joined by travel '
                        'hidden under crosses of a later colour; farther ones get a jump with trim. '
                        '0 = always trim (default 10). --mode cross-lines: gaps between pieces of the line up to '
                        'this are closed with extra crosses while there are more trims than --cross-max-trims')
    g.add_argument('--cross-min-piece', type=int, default=2,
                   help='pieces of one colour with fewer crosses than this take the colour around them, '
                        'so they need no jump and trim (default 2: single crosses; 1 = keep all)')
    g.add_argument('--chart-colors', type=int, default=0,
                   help='cross-stitch charts (.xsd) only: merge similar thread colours down to this many '
                        '(each group takes its most used thread). Fewer colours = fewer colour changes and '
                        'trims (default: as many as the chart has, every colour is kept; 0 means the same)')
    g.add_argument('--chart-blends', choices=['split', 'mixed'], default='split',
                   help='cross-stitch charts (.xsd) only: blends (two threads in one needle in hand embroidery). '
                        'split = every blended cross is sewn once with each thread, both lighter, so both colours '
                        'show like in a hand blend (default; one more thread change per blend); '
                        'mixed = one thread in the mixed colour of the blend')
    g.add_argument('--chart-region', default='', metavar='X,Y,W,H',
                   help='cross-stitch charts (.xsd) only: sew just this part of the chart, in chart cells '
                        '(column, row of the top-left cell, width, height), with crosses of exactly --cross mm. '
                        'For charts bigger than the hoop; the website sets it with a frame you drag over the chart')
    g.add_argument('--cross-max-trims', type=int, default=10,
                   help='at most this many jumps with trims inside the colours: when there are more, '
                        'the hidden travel gets longer (up to 4x --cross-travel), then small pieces are '
                        'merged into the colour around them (default 10; 0 = no limit)')
    return ap


# ----------------------------------------------------------------------------
# 1. grid
# ----------------------------------------------------------------------------
def cell_grid(cl, n_colours, ppmm, cell, w_mm, h_mm, cover):
    """Colour of every grid cell, -1 = empty. The grid is centred on the design.
    cl: label map with a 1 mm margin (handfill.label_map).
    Returns (cells (rows, cols), x of grid column 0 in raster mm, y of row 0)."""
    cols = max(1, math.ceil(w_mm / cell - 1e-6))
    rows = max(1, math.ceil(h_mm / cell - 1e-6))
    gx = 1.0 + (w_mm - cols * cell) / 2
    gy = 1.0 + (h_mm - rows * cell) / 2
    h, w = cl.shape
    xs = np.clip(np.round((gx + np.arange(cols + 1) * cell) * ppmm).astype(int), 0, w)
    ys = np.clip(np.round((gy + np.arange(rows + 1) * cell) * ppmm).astype(int), 0, h)
    cells = np.full((rows, cols), -1, np.int32)
    for j in range(rows):
        band = cl[ys[j]:ys[j + 1]]
        for i in range(cols):
            block = band[:, xs[i]:xs[i + 1]]
            filled = block[block >= 0]
            full = cell * cell * ppmm * ppmm
            if len(filled) and len(filled) >= cover * full:
                cells[j, i] = np.bincount(filled, minlength=n_colours).argmax()
    return cells, gx, gy


def fill_small_holes(cells, max_cells=2):
    """Empty cells enclosed by crosses, in holes of at most max_cells, take the most
    common colour around them: a missing cross in a solid area shows as bare fabric."""
    empty = cells < 0
    holes = empty & ndi.binary_fill_holes(~empty)
    if not holes.any():
        return cells
    cells = cells.copy()
    lab, n = ndi.label(holes)
    sizes = np.bincount(lab.ravel())
    for idx in range(1, n + 1):
        if sizes[idx] > max_cells:
            continue
        m = lab == idx
        around = cells[ndi.binary_dilation(m) & ~m]
        around = around[around >= 0]
        if len(around):
            cells[m] = np.bincount(around).argmax()
    return cells


# ----------------------------------------------------------------------------
# 2. route
# ----------------------------------------------------------------------------
# Points are in half-cell units: grid corner (i, j) of the cell grid is (2i, 2j),
# the centre of cell (col i, row j) is (2i + 1, 2j + 1).

def cell_corners(i, j):
    return (2 * i, 2 * j), (2 * i + 2, 2 * j), (2 * i, 2 * j + 2), (2 * i + 2, 2 * j + 2)   # TL TR BL BR


# kind of a cell in a part of a design sewn in several hoopings (hooping.py):
FULL, FWD, BACK = 0, 1, 2   # whole cross; only the bottom "/" leg; only the top "\\" leg


def cell_sequence(i, j, e, passes, kind=FULL, underlay=False, spread=False):
    # underlay: False, or the sides (subset of 'LRTB') that have a cross of the same colour
    """Closed walk through cell (i, j) from grid corner e back to e that covers each
    half-arm exactly `passes` times; "/" is sewn first, "\\" ends on top.
    kind FWD / BACK: a half cross on a seam between two hoopings, only "/" (from BL
    or TR) or only "\\" (from TL or BR), sewn back and forth along the same holes.
    underlay: a "+" (edge middles through the centre) is sewn at the first visit of the
    centre, before the "\\" leg (and before "/" too when entering on "\\").
    spread (bold full crosses): the three passes of each leg are meant to lie side by
    side; each leg gets a corner visited twice in a row where the needle steps across.
    Returns (points, lanes): lane -1 / 0 / +1 is the side of the leg a corner visit
    belongs to (see cell_offsets), 0 for everything else."""
    tl, tr, bl, br = cell_corners(i, j)
    c = (2 * i + 1, 2 * j + 1)
    if kind != FULL:
        e2 = {bl: tr, tr: bl, tl: br, br: tl}[e]
        seq = [e, e2, e, e2, e] if passes == 4 else [e, e2, e]
        return seq, [0] * len(seq)
    spread = spread and passes == 4
    if e in (bl, tr):                       # entering on the "/" leg
        e2 = tr if e == bl else bl
        b1, b2 = tl, br
        if spread:
            seq = [e, e2, e2, e, e, e2, c, b1, b2, b2, b1, b1, b2, c, e]
            lanes = [-1, -1, 0, 0, 1, 1, 0, -1, -1, 0, 0, 1, 1, 0, 0]
        elif passes == 4:
            seq = [e, e2, e, e2, c, b1, b2, b1, b2, c, e]
        else:
            seq = [e, e2, c, b1, b2, c, e]
    else:
        e2 = br if e == tl else tl          # entering on the "\\" leg
        b1, b2 = bl, tr
        if spread:
            seq = [e, c, b1, b2, b2, b1, b1, b2, c, e2, e, e, e2, c, e]
            lanes = [0, 0, -1, -1, 0, 0, 1, 1, 0, -1, -1, 1, 1, 0, 0]
        elif passes == 4:
            seq = [e, c, b1, b2, b1, b2, c, e2, e, e2, c, e]
        else:
            seq = [e, c, b1, b2, c, e2, c, e]
    if not spread:
        lanes = [0] * len(seq)
    if underlay:
        # arms of the "+" only towards crosses of the same colour: towards empty fabric or
        # another colour the stub would show past the edge of the "x"
        sides = 'LRTB' if underlay is True else underlay
        mid = {'L': (2 * i, 2 * j + 1), 'R': (2 * i + 2, 2 * j + 1), 'T': (2 * i + 1, 2 * j), 'B': (2 * i + 1, 2 * j + 2)}
        ins = []
        for axis in ('LR', 'TB'):
            arms = [mid[a] for a in axis if a in sides]
            if arms:
                ins += arms + [c]
        k = seq.index(c)
        seq[k + 1:k + 1] = ins
        lanes[k + 1:k + 1] = [0] * len(ins)
    return seq, lanes


def cell_offsets(i, j, seq, lanes, geo):
    """Small shifts (half-cell units) of the points of cell_sequence(): every corner and
    edge middle moves `ov` outwards (crosses overlap their neighbours), and a corner
    visit on lane -1 / +1 moves `fan` across its leg, so the three passes of a bold leg
    lie side by side (a wider leg, like floss strands) instead of in the same holes."""
    ov, fan = geo
    c = (2 * i + 1, 2 * j + 1)
    h = fan / math.sqrt(2)
    out = []
    for p, lane in zip(seq, lanes):
        ux, uy = p[0] - c[0], p[1] - c[1]
        dx, dy = ux * ov, uy * ov
        if lane and ux and uy:
            # across the leg: "/" (ux = -uy) runs along (1, -1), so across is (1, 1); "\\" across is (1, -1)
            nx, ny = (1, 1) if ux == -uy else (1, -1)
            dx += lane * h * nx
            dy += lane * h * ny
        out.append((dx, dy))
    return out


def corner_ok(kinds, i, j, p):
    """can the thread enter cell (i, j) at grid corner p? (half crosses only at the
    ends of their one leg)"""
    k = 0 if kinds is None else kinds[j, i]
    if k == FULL:
        return True
    tl, tr, bl, br = cell_corners(i, j)
    return p in ((bl, tr) if k == FWD else (tl, br))


def cell_entries(kinds, i, j):
    return [q for q in cell_corners(i, j) if corner_ok(kinds, i, j, q)]


def cells_at(p, rows, cols):
    """grid cells (col, row) that have grid corner p as a corner"""
    ci, cj = p[0] // 2, p[1] // 2
    return [(i, j) for i, j in ((ci - 1, cj - 1), (ci, cj - 1), (ci - 1, cj), (ci, cj))
            if 0 <= i < cols and 0 <= j < rows]


def sew_piece(own, done, start, entry, passes, kinds=None, geo=None, offs=None, underlay=False):
    """Depth-first walk over the touching cells of `own` (bool rows x cols) from cell
    `start`, entering at grid corner `entry`. Every cell is sewn by cell_sequence();
    whenever the needle is at a grid corner, the not yet sewn cells around that
    corner are sewn first (each returns to the corner). Iterative, so large pieces
    do not hit the recursion limit (Pyodide has a small stack).
    Marks the cells in `done`; returns the points, starting with `entry`.
    geo (overlap, spread) in half-cell units: the shift of every point is appended to `offs`."""
    rows, cols = own.shape
    out = [entry]
    done[start[1], start[0]] = True
    kind = (lambda q: FULL if kinds is None else kinds[q[1], q[0]])

    def frame(q, p):
        k = kind(q)
        ul = False
        if underlay and k == FULL:
            i, j = q
            ul = ''.join(a for a, (di, dj) in zip('LRTB', ((-1, 0), (1, 0), (0, -1), (0, 1)))
                         if 0 <= i + di < cols and 0 <= j + dj < rows and own[j + dj, i + di]) or False
        seq, lanes = cell_sequence(q[0], q[1], p, passes, k, ul, bool(geo and geo[1]))
        return [seq, 0, None, cell_offsets(q[0], q[1], seq, lanes, geo) if geo else None]

    shifted = offs is not None and geo is not None and any(geo)
    stack = [frame(start, entry)]
    if offs is not None:
        offs.append(stack[0][3][0] if geo else (0.0, 0.0))
    while stack:
        f = stack[-1]
        seq, k = f[0], f[1]
        p = seq[k]
        if f[2] is None:
            f[2] = [] if p[0] % 2 or p[1] % 2 else [q for q in cells_at(p, rows, cols)
                                        if own[q[1], q[0]] and not done[q[1], q[0]]
                                        and corner_ok(kinds, q[0], q[1], p)]
        kids = f[2]
        while kids and done[kids[-1][1], kids[-1][0]]:
            kids.pop()
        if kids:
            q = kids.pop()
            done[q[1], q[0]] = True
            stack.append(frame(q, p))
            if shifted:                 # step into the kid's own hole at this corner
                out.append(p)
                offs.append(stack[-1][3][0])
            continue
        f[1] = k + 1
        if f[1] == len(seq):
            stack.pop()
            if shifted and stack:       # back into the parent's own hole
                g = stack[-1]
                out.append(g[0][g[1]])
                offs.append(g[3][g[1]])
            continue
        out.append(seq[f[1]])
        if offs is not None:
            offs.append(f[3][f[1]] if geo else (0.0, 0.0))
        f[2] = None
    return out


def hidden_path(p, cost, targets, budget, kinds=None):
    """Cheapest walk from grid corner p to a corner in `targets`, moving corner ->
    centre -> corner through cells with a finite cost[row, col] (cells of crosses
    sewn later, which cover the thread, and crosses of this colour already sewn,
    where the thread lies in the same holes). Total cost at most `budget`.
    Returns the points after p, or None."""
    if budget <= 0:
        return None
    rows, cols = cost.shape
    best = {p: 0.0}
    prev = {p: None}
    heap = [(0.0, p)]
    while heap:
        d, a = heapq.heappop(heap)
        if d > best.get(a, math.inf):
            continue
        if a in targets and a != p:
            path = [a]
            while prev[path[-1]] is not None:
                a2, centre = prev[path[-1]]
                path += [centre, a2]
            return path[::-1][1:]
        for i, j in cells_at(a, rows, cols):
            w = cost[j, i]
            if not np.isfinite(w):
                continue
            ends = cell_corners(i, j)
            if kinds is not None and kinds[j, i] != FULL:
                # a half cross on a hooping seam: travel only along its other leg, which the other
                # hooping sews on top ("\\" of a "/" cell) or which is sewn already ("/" of a "\\" cell)
                tl, tr, bl, br = ends
                ends = (tl, br) if kinds[j, i] == FWD else (bl, tr)
                if a not in ends:
                    continue
            for b in ends:
                nd = d + w
                if b != a and nd <= budget + 1e-9 and nd < best.get(b, math.inf):
                    best[b] = nd
                    prev[b] = (a, (2 * i + 1, 2 * j + 1))
                    heapq.heappush(heap, (nd, b))
    return None


def merge_specks(cells, min_cells):
    """Pieces of one colour smaller than min_cells crosses take the most common colour
    around them (they would each need a jump and a trim); lone specks on empty
    fabric stay."""
    if min_cells <= 1:
        return cells
    cells = cells.copy()
    ring = np.ones((3, 3), int)
    for _ in range(3):
        changed = False
        for c in np.unique(cells[cells >= 0]).tolist():
            comp, n = ndi.label(cells == c, structure=ring)
            if n == 0:
                continue
            sizes = np.bincount(comp.ravel())
            for idx in np.flatnonzero(sizes < min_cells):
                if idx == 0:
                    continue
                m = comp == idx
                around = cells[ndi.binary_dilation(m, structure=ring) & ~m]
                around = around[(around >= 0) & (around != c)]
                if len(around):
                    cells[m] = np.bincount(around).argmax()
                    changed = True
        if not changed:
            break
    return cells


def colour_route(cells, colour, later, pos, passes, budget, kinds=None, geo=None, underlay=False):
    """All crosses of one colour as pieces of continuous thread:
    [[(point, kind, shift), ...], ...], kind 'start', 'cross' or 'travel'; shift: small
    offset of the point in half-cell units (see cell_offsets). pos: last point or None.
    kinds: FULL / FWD / BACK per cell (half crosses on hooping seams), None = all full;
    travel crosses a half cross only along its other leg (see hidden_path)."""
    rows, cols = cells.shape
    own = cells == colour
    half = np.zeros(cells.shape, bool) if kinds is None else kinds != FULL
    done = np.zeros_like(own)
    comp, n = ndi.label(own, structure=np.ones((3, 3), int))

    def corners_of(mask):
        js, is_ = np.nonzero(mask)
        pts = set()
        for i, j in zip(is_.tolist(), js.tolist()):
            pts.update(cell_entries(kinds, i, j))
        return pts

    def nearest_start(pos):
        js, is_ = np.nonzero(own & ~done)
        best = None
        for i, j in zip(is_.tolist(), js.tolist()):
            for q in cell_entries(kinds, i, j):
                d = 0 if pos is None else (q[0] - pos[0]) ** 2 + (q[1] - pos[1]) ** 2
                key = (d, q[1], q[0])
                if best is None or key < best[0]:
                    best = (key, (i, j), q)
        return best[1], best[2]

    pieces = []
    piece = None
    while (own & ~done).any():
        path = None
        if piece is not None and budget > 0:
            cost = np.where(half & (cells >= 0), 1.0, np.where(later, 1.0, np.where(done, OWN_COST, np.inf)))
            path = hidden_path(pos, cost, corners_of(own & ~done), budget, kinds)
        if path:
            piece += [(q, 'travel', (0.0, 0.0)) for q in path]
            entry = path[-1]
            start = next(q for q in cells_at(entry, rows, cols) if own[q[1], q[0]] and not done[q[1], q[0]]
                         and corner_ok(kinds, q[0], q[1], entry))
        else:
            start, entry = nearest_start(pos)
            piece = [(entry, 'start', (0.0, 0.0))]
            pieces.append(piece)
        offs = []
        pts = sew_piece(comp == comp[start[1], start[0]], done, start, entry, passes, kinds, geo, offs, underlay)
        if piece[-1][1] == 'start':
            piece[-1] = (entry, 'start', offs[0])
        piece += [(q, 'cross', o) for q, o in zip(pts[1:], offs[1:])]
        pos = pts[-1]
    return pieces, pos


def colour_order(cells, light_to_dark, passes, budget, max_search=6, kinds=None):
    """Sewing order of the colours. The crosses do not overlap, so the order only
    decides which colours can hide travel under the ones sewn after them: pick the
    order with the fewest pieces (= trims), on a tie the one closest to light ->
    dark. Exact search over subsets (k * 2^(k-1) routes) up to max_search colours."""
    k = len(light_to_dark)
    if k <= 1 or k > max_search or budget <= 0:
        return light_to_dark
    rank = {c: n for n, c in enumerate(light_to_dark)}
    full = frozenset(light_to_dark)
    memo = {}

    def pieces(c, later):
        key = (c, later)
        if key not in memo:
            memo[key] = len(colour_route(cells, c, np.isin(cells, list(later)), None, passes, budget, kinds)[0])
        return memo[key]

    # best[R] = (cost, order) for sewing the set R first, everything else after it
    best = {frozenset(): (0.0, [])}
    for size in range(1, k + 1):
        nxt = {}
        for R, (cost, seq) in best.items():
            for c in light_to_dark:
                if c in R:
                    continue
                later = full - R - {c}
                # dark thread hidden under lighter crosses shows a little: tiny penalty per inversion
                inv = sum(1 for d in later if rank[d] < rank[c])
                v = cost + pieces(c, later) + 0.01 * inv
                R2 = R | {c}
                if R2 not in nxt or v < nxt[R2][0] - 1e-9:
                    nxt[R2] = (v, seq + [c])
        best = nxt
    return best[full][1]



def backstitch_routes(lines, knots, cell, gx, gy, lab, pos=None, max_len=2.5):
    """Back stitches and french knots of a chart as running stitch, one thread per
    colour (light to dark): [(colour, [piece, ...])], piece = [(x_mm, y_mm), ...].
    Each connected group of lines is one continuous run (lines that end in more
    than two places are partly sewn twice, along the same holes); long straight
    stitches are split to max_len."""
    import networkx as nx
    by_colour = {}
    for x1, y1, x2, y2, c in lines:
        a, b = (int(round(x1 * 2)), int(round(y1 * 2))), (int(round(x2 * 2)), int(round(y2 * 2)))
        if a != b:
            by_colour.setdefault(c, [[], []])[0].append((a, b))
    for x, y, c in knots:
        by_colour.setdefault(c, [[], []])[1].append((x, y))

    def mm(q):
        return (gx + q[0] * cell / 2, gy + q[1] * cell / 2)

    out = []
    for c in sorted(by_colour, key=lambda c: -lab[c][0]):
        segs, kn = by_colour[c]
        G = nx.Graph()
        G.add_edges_from(segs)
        runs = []
        for comp in nx.connected_components(G):
            H = G.subgraph(comp).copy()
            if not nx.is_eulerian(H) and not nx.has_eulerian_path(H):
                H = nx.eulerize(H)
            src = None
            if not nx.is_eulerian(H):
                src = next(n for n in H if H.degree(n) % 2)
            edges = list(nx.eulerian_path(H, source=src))
            path = [edges[0][0]] + [v for _, v in edges]
            pts = [mm(path[0])]
            for q in path[1:]:
                a, b = np.array(pts[-1]), np.array(mm(q))
                n = max(1, math.ceil(math.hypot(*(b - a)) / max_len - 1e-9))
                pts += [tuple(a + (b - a) * k / n) for k in range(1, n + 1)]
            runs.append(pts)
        r = 0.8
        for x, y in kn:
            # two five-point stars on a 1.6 mm circle (chords 1.3-1.5 mm, each hole used
            # once), as crewel._knot: the old 0.45 mm star into one centre hole made the
            # thread fray and the top thread form loops on the back
            p = np.array((gx + x * cell, gy + y * cell))
            star = [tuple(p + r * np.array((math.cos(a), math.sin(a))))
                    for a1 in (math.pi / 2, math.pi / 2 + 3 * math.pi / 5)
                    for a in (a1 + j * 4 * math.pi / 5 for j in range(6))]
            runs.append(star)
        # nearest-neighbour order, each run may be sewn in either direction
        ordered = []
        while runs:
            if pos is None:
                k, rev = 0, False
            else:
                best = None
                for i, rr in enumerate(runs):
                    for rev, q in ((False, rr[0]), (True, rr[-1])):
                        d = (q[0] - pos[0]) ** 2 + (q[1] - pos[1]) ** 2
                        if best is None or d < best[0]:
                            best = (d, i, rev)
                _, k, rev = best
            rr = runs.pop(k)
            rr = rr[::-1] if rev else rr
            ordered.append(rr)
            pos = rr[-1]
        out.append((c, ordered))
    return out

# ----------------------------------------------------------------------------
# 3. build
# ----------------------------------------------------------------------------
def build(args):
    cell = float(args.cross)
    if not 1.0 <= cell <= 5.0:
        raise SystemExit('--cross must be between 1 and 5 mm')
    passes = int(args.cross_passes)
    if passes not in (2, 4):
        raise SystemExit('--cross-passes must be 2 or 4')
    cover = min(1.0, max(0.05, float(args.cross_cover)))
    ppmm = min(float(args.ppmm), 12.0)
    groups = getattr(args, 'groups', None) or handfill.fill_groups(args.input, args.fills_layer)
    under = getattr(args, 'under_polys', None)
    if under is None:
        # the fills layer leaves gaps where the drawing has lines; in a grid of crosses those gaps
        # become stair-steps of missing crosses (bare fabric lines), so the colours are grown
        # under the outlines even when the outlines are not sewn
        try:
            under, _ = svg2pes.outline_polygons(args.input, args.layer)
            under = list(under) or None
        except SystemExit:
            under = None
    cl, palette, w_mm, h_mm, _ = handfill.label_map(groups, args.size, ppmm, max(1, args.colors),
                                                    args.min_area, args.grow, args.seed,
                                                    getattr(args, 'bbox', None), under)
    grid, gx, gy = cell_grid(cl, len(palette), ppmm, cell, w_mm, h_mm, cover)
    grid = fill_small_holes(grid)
    if not (grid >= 0).any():
        raise SystemExit('nothing to embroider in the fills layer (try a smaller --cross)')
    return sew_cells(args, grid, palette, cell, passes, ppmm, gx, gy, w_mm, h_mm, cl.shape)


def sew_cells(args, grid, palette, cell, passes, ppmm, gx, gy, w_mm, h_mm, shape, lines=(), knots=(),
              keep_crosses=False, kinds=None, blends=None):
    """Route and write the crosses of a cell grid (colour index per cell, -1 empty).
    gx, gy: position of grid column/row 0 in the raster frame, mm (1 mm margin);
    shape: raster frame size in px at ppmm (for the preview picture).
    lines: back stitches [(x1, y1, x2, y2, colour)] in cell units, sewn after the crosses;
    knots: french knots [(x, y, colour)] in cell units.
    keep_crosses: never recolour small pieces to save trims (charts: every cross is drawn
    on purpose), only make the hidden travel longer.
    kinds: FULL / FWD / BACK per cell, for a part of a design sewn in several hoopings.
    blends: {colour: [(rgb, name), ...]} colours of a chart that are blends (two threads in
    one needle in hand embroidery): their crosses are sewn once per thread, each time
    with 2 passes, so both threads show in every cross like in a hand blend."""
    blends = blends or {}
    palette = [tuple(int(v) for v in p) for p in palette]
    lab = handfill._lab(np.array(palette, float))
    max_trims = int(getattr(args, 'cross_max_trims', 0) or 0)
    min_piece = int(args.cross_min_piece)
    travel = float(args.cross_travel)
    half_cell = cell / 2
    geo = (max(0.0, float(getattr(args, 'cross_overlap', 0) or 0)) / half_cell,
           min(max(0.0, float(getattr(args, 'cross_spread', 0) or 0)), 0.2 * cell) / half_cell)
    underlay = bool(getattr(args, 'cross_underlay', False))
    # tries in order until the trims fit: longer hidden travel first, then merging small pieces
    tries = [(travel, min_piece)]
    if max_trims > 0:
        tries += [(t, min_piece) for t in (2 * travel, 4 * travel) if t > 0]
        if keep_crosses:
            tries += [(8 * travel, min_piece)] if travel > 0 else []
        else:
            tries += [(max(4 * travel, 10.0), mp) for mp in range(min_piece + 1, min_piece + 6)]
    for travel_mm, mp in tries:
        cells = merge_specks(grid, mp)
        budget = travel_mm / (cell * math.sqrt(2))     # in cells crossed under later colours
        order = colour_order(cells, [c for c in sorted(range(len(palette)), key=lambda c: -lab[c][0])
                                     if (cells == c).any()], passes, budget, kinds=kinds)
        blocks, pos = [], None          # (colour, thread rgb, thread name, pieces)
        for ti, c in enumerate(order):
            later = np.isin(cells, order[ti + 1:])
            if c in blends:
                # thread order inside the blend: the same thread as the block before goes first and
                # the same as the block after goes last, so the machine does not stop for them
                comps = list(blends[c])
                prev_rgb = tuple(blocks[-1][1]) if blocks else None
                nxt = order[ti + 1] if ti + 1 < len(order) else None
                next_rgbs = ({tuple(r) for r, _ in blends[nxt]} if nxt in blends else {tuple(palette[nxt])}) if nxt is not None else set()
                comps.sort(key=lambda t: (tuple(t[0]) != prev_rgb, tuple(t[0]) in next_rgbs))
                for k, (rgb_k, name_k) in enumerate(comps):
                    lk = later | (cells == c) if k < len(comps) - 1 else later
                    pieces, pos = colour_route(cells, c, lk, pos, 2, budget, kinds, geo, underlay)
                    blocks.append((c, rgb_k, name_k, pieces))
            else:
                pieces, pos = colour_route(cells, c, later, pos, passes, budget, kinds, geo, underlay)
                blocks.append((c, palette[c], None, pieces))
        trims = sum(len(b[3]) - 1 for b in blocks)
        if max_trims <= 0 or trims <= max_trims:
            break
    cx, cy = w_mm / 2 + 1.0, h_mm / 2 + 1.0
    U = 10.0
    pat = pe.EmbPattern()
    stats = dict(total_mm=0.0, travel_mm=0.0, travel_hidden_mm=0.0, jumps=0, trims=0, colors=0, runs=0,
                 width_mm=w_mm, height_mm=h_mm, palette=[], crosses=int((cells >= 0).sum()),
                 cross_mm=cell, cross_passes=passes, grid=[int(cells.shape[1]), int(cells.shape[0])])
    stitch_pts, thread_idx = [], []

    def mm(q, o=(0.0, 0.0)):
        return (gx + (q[0] + o[0]) * half_cell, gy + (q[1] + o[1]) * half_cell)

    def put(cmd, x, y):
        pat.add_stitch_absolute(cmd, (x - cx) * U, (y - cy) * U)

    stats.update(cross_overlap=round(geo[0] * half_cell, 3), cross_spread=round(geo[1] * half_cell, 3),
                 cross_underlay=underlay)
    stats.update(cross_travel_used=travel_mm, cross_min_piece_used=mp)
    ti, prev = -1, None
    for c, col, tname, pieces in blocks:
        col = tuple(int(v) for v in col)
        if col != prev:                 # the same thread twice in a row (a blend next to its solid): no stop
            if ti >= 0:
                pat.add_command(pe.COLOR_CHANGE)
            ti += 1
            pat.add_thread({'color': (col[0] << 16) | (col[1] << 8) | col[2], 'name': f'Thread {ti + 1}',
                            'hex': handfill._hex(col)})
            stats['palette'].append(dict(hex=handfill._hex(col), crosses=0, area_mm2=0.0, runs=0))
            if tname:
                stats['palette'][-1]['name'] = tname
            stats['colors'] += 1
        prev = col
        first_piece = True
        for pi, piece in enumerate(pieces):
            pts = np.array([mm(q, o) for q, _, o in piece])
            if stitch_pts:
                put(pe.JUMP, *pts[0])
                stitch_pts.append((float(pts[0][0]), float(pts[0][1]), 'jump')); thread_idx.append(ti)
                if not first_piece or stats['palette'][-1]['runs']:
                    stats['jumps'] += 1; stats['trims'] += 1
            first_piece = False
            put(pe.STITCH, *pts[0])
            stitch_pts.append((float(pts[0][0]), float(pts[0][1]), 'start')); thread_idx.append(ti)
            for q in svg2pes.lock(pts, True):
                put(pe.STITCH, *q)
            for (q, kind, _), a, b in zip(piece[1:], pts[:-1], pts[1:]):
                put(pe.STITCH, *b)
                stitch_pts.append((float(b[0]), float(b[1]), kind)); thread_idx.append(ti)
                d = math.hypot(*(b - a))
                stats['total_mm'] += d
                if kind == 'travel':
                    stats['travel_mm'] += d; stats['travel_hidden_mm'] += d
            for q in svg2pes.lock(pts, False):
                put(pe.STITCH, *q)
            pat.add_command(pe.TRIM)
        n = int((cells == c).sum())
        e = stats['palette'][-1]
        e['crosses'] += n; e['area_mm2'] = round(e['crosses'] * cell * cell, 1); e['runs'] += len(pieces)
        if c in blends:
            e['blend'] = True
        stats['runs'] += len(pieces)
    stats['blends'] = len([c for c in blends if (cells == c).any()])
    extra = backstitch_routes(lines, knots, cell, gx, gy, lab, pos=mm(pos) if pos else None)
    nthreads = ti + 1
    for c, pieces in extra:
        col = palette[c]
        pat.add_command(pe.COLOR_CHANGE)
        pat.add_thread({'color': (col[0] << 16) | (col[1] << 8) | col[2], 'name': f'Thread {nthreads + 1}',
                        'hex': handfill._hex(col)})
        ti = nthreads
        nthreads += 1
        for pi, pts in enumerate(pieces):
            pts = np.array(pts, float)
            put(pe.JUMP, *pts[0])
            stitch_pts.append((float(pts[0][0]), float(pts[0][1]), 'jump')); thread_idx.append(ti)
            if pi:
                stats['jumps'] += 1; stats['trims'] += 1
            put(pe.STITCH, *pts[0])
            stitch_pts.append((float(pts[0][0]), float(pts[0][1]), 'start')); thread_idx.append(ti)
            if len(pts) > 2:
                for q in svg2pes.lock(pts, True):
                    put(pe.STITCH, *q)
            for a, b in zip(pts[:-1], pts[1:]):
                put(pe.STITCH, *b)
                stitch_pts.append((float(b[0]), float(b[1]), 'line')); thread_idx.append(ti)
                stats['total_mm'] += math.hypot(*(b - a))
            if len(pts) > 2:
                for q in svg2pes.lock(pts, False):
                    put(pe.STITCH, *q)
            pat.add_command(pe.TRIM)
        stats['palette'].append(dict(hex=handfill._hex(col), crosses=0, area_mm2=0.0, runs=len(pieces),
                                     outline=True))
        stats['colors'] += 1
        stats['runs'] += len(pieces)
    stats['back_stitches'] = len(lines)
    stats['knots'] = len(knots)
    pat.add_command(pe.END)

    # what the crosses cover, as a picture in the raster frame (for previews and the web page)
    h, w = shape
    yy = np.floor((np.arange(h) / ppmm - gy) / cell).astype(int)
    xx = np.floor((np.arange(w) / ppmm - gx) / cell).astype(int)
    ok = (yy[:, None] >= 0) & (yy[:, None] < cells.shape[0]) & (xx[None] >= 0) & (xx[None] < cells.shape[1])
    lbl = np.where(ok, cells[np.clip(yy, 0, cells.shape[0] - 1)][:, np.clip(xx, 0, cells.shape[1] - 1)], -1)
    rgb = np.full((h, w, 3), 255, np.uint8)
    for c in order:
        rgb[lbl == c] = palette[c]       # a blend shows its mixed colour
    if extra:
        import cv2
        for c, pieces in extra:
            for pts in pieces:
                p = np.round(np.array(pts) * ppmm).astype(np.int32)
                cv2.polylines(rgb, [p.reshape(-1, 1, 2)], False, tuple(int(v) for v in palette[c]),
                              max(1, int(round(0.35 * ppmm))))
    return pat, stitch_pts, thread_idx, stats, lbl >= 0, rgb


def line_cells(mask, ppmm, cell, w_mm, h_mm, args):
    """Grid cells the drawing's lines run through, as a one-cross-wide line.
    mask: the outlines layer rasterized with a 1 mm margin (svg2pes.rasterize).
    Thin lines are reduced to their centre line first, every cell that centre line
    passes through gets a cross, then the staircase is thinned so that a line is one
    cross wide (crosses touching at the corners, like a hand-charted back line).
    Solid ink areas (wider than --blob-width) keep a cross in every cell they cover."""
    import cv2
    from skimage.morphology import thin
    skel, loops, labels, _ = svg2pes.centerline(mask, ppmm, args.blob_width, args.speck)
    centre = skel.copy()
    for c, _lab in loops:
        p = np.round(c[:, ::-1]).astype(np.int32).reshape(-1, 1, 2)
        tmp = np.zeros(mask.shape, np.uint8)
        cv2.polylines(tmp, [p], False, 1, 1)
        centre |= tmp > 0
    cols = max(1, math.ceil(w_mm / cell - 1e-6))
    rows = max(1, math.ceil(h_mm / cell - 1e-6))
    gx = 1.0 + (w_mm - cols * cell) / 2
    gy = 1.0 + (h_mm - rows * cell) / 2
    ys, xs = np.nonzero(centre)
    i = np.floor((xs / ppmm - gx) / cell).astype(int)
    j = np.floor((ys / ppmm - gy) / cell).astype(int)
    ok = (i >= 0) & (i < cols) & (j >= 0) & (j < rows)
    hits = np.zeros((rows, cols), np.int32)
    np.add.at(hits, (j[ok], i[ok]), 1)
    # a cell the centre line only clips at a corner (under ~0.2 mm of line) gets no cross
    on = hits >= max(1, int(round(0.2 * ppmm)))
    # keep the line connected where that dropped a corner cell: re-add cells that join pieces
    weak = (hits > 0) & ~on
    if weak.any():
        ring = np.ones((3, 3), int)
        n0 = ndi.label(on, structure=ring)[1]
        for jj, ii in zip(*np.nonzero(weak)):
            trial = on.copy(); trial[jj, ii] = True
            if ndi.label(trial, structure=ring)[1] < n0:
                on, n0 = trial, n0 - 1
    on = thin(on)
    # solid ink areas: a cross wherever the ink covers most of the cell
    solid = labels > 0
    if solid.any():
        sg, _, _ = cell_grid(np.where(solid, 0, -1).astype(np.int32), 1, ppmm, cell, w_mm, h_mm, 0.6)
        on |= sg >= 0
    return on, gx, gy


def bridge_pieces(on, max_trims, max_gap):
    """Join separate pieces of the line with the fewest extra crosses (straight
    staircase of crosses across the gap, at most max_gap empty cells) while there are
    more than max_trims + 1 pieces: every separate piece costs a jump and a trim, and
    one colour has no other crosses to hide the travel under. Closest gaps first."""
    ring = np.ones((3, 3), int)
    on = on.copy()
    added = 0
    while True:
        lab, n = ndi.label(on, structure=ring)
        if n <= max_trims + 1 or n <= 1:
            return on, added
        # distance from every cell to the largest piece, find the nearest other piece
        sizes = np.bincount(lab.ravel()); sizes[0] = 0
        best = None
        for k in range(1, n + 1):
            others = (lab > 0) & (lab != k)
            dist, (pj, pi) = ndi.distance_transform_edt(~others, return_indices=True)
            ks = np.nonzero(lab == k)
            d = dist[ks]
            m = int(np.argmin(d))
            if best is None or d[m] < best[0]:
                a = (ks[0][m], ks[1][m]); b = (pj[a], pi[a])
                best = (d[m], a, b)
        gap, a, b = best
        if gap - 1 > max_gap:
            return on, added
        steps = int(max(abs(b[0] - a[0]), abs(b[1] - a[1])))
        for t in range(1, steps):
            q = (int(round(a[0] + (b[0] - a[0]) * t / steps)), int(round(a[1] + (b[1] - a[1]) * t / steps)))
            if not on[q]:
                on[q] = True; added += 1


def build_lines(args):
    """--mode cross-lines: only the outlines layer, as a line of crosses one cross
    wide in --outline-color (no fills, no running stitch)."""
    cell = float(args.cross)
    if not 1.0 <= cell <= 5.0:
        raise SystemExit('--cross must be between 1 and 5 mm')
    passes = int(args.cross_passes)
    if passes not in (2, 4):
        raise SystemExit('--cross-passes must be 2 or 4')
    ppmm = min(float(args.ppmm), 12.0)
    mask, w_mm, h_mm = svg2pes.rasterize(args.input, args.layer, args.size, ppmm, getattr(args, 'bbox', None))
    on, gx, gy = line_cells(mask, ppmm, cell, w_mm, h_mm, args)
    max_trims = int(getattr(args, 'cross_max_trims', 0) or 0)
    added = 0
    if max_trims > 0:
        on, added = bridge_pieces(on, max_trims, max(1, int(round(float(args.cross_travel) / cell))))
    if not on.any():
        raise SystemExit('nothing to embroider in the outlines layer (try a smaller --cross)')
    grid = np.where(on, 0, -1).astype(np.int32)
    col = handfill._hexrgb(args.outline_color)
    a1 = argparse.Namespace(**vars(args)); a1.cross_min_piece = 1; a1.cross_max_trims = 0
    res = sew_cells(a1, grid, [col], cell, passes, ppmm, gx, gy, w_mm, h_mm, mask.shape)
    res[3]['bridge_crosses'] = added
    return res


def build_with_outlines(args):
    """--mode cross-outline: the crosses first, then the outlines layer on top in
    --outline-color (running stitch or any --line style). Both layers share one frame
    so they register exactly; the colours are grown under the lines first, so the
    cells along a line get a cross instead of a gap."""
    import cv2
    groups = handfill.fill_groups(args.input, args.fills_layer)
    opolys, _ = svg2pes.outline_polygons(args.input, args.layer)
    bbox = getattr(args, 'bbox', None)      # set for one hooping of a large design (hooping.py)
    if bbox is None:
        allp = np.vstack([p for _, ps in groups for p in ps] + list(opolys))
        bbox = (*allp.min(0), *allp.max(0))
    a1 = argparse.Namespace(**vars(args)); a1.bbox = bbox; a1.under_polys = opolys; a1.groups = groups
    pat, sp, ti, stats, mask_f, rgb = build(a1)
    a2 = argparse.Namespace(**vars(args)); a2.bbox = bbox
    pat_o, sp_o, st_o, mask_o = svg2pes.build(a2)
    col = handfill._hexrgb(args.outline_color)
    while pat.stitches and (pat.stitches[-1][2] & pe.COMMAND_MASK) == pe.END:
        pat.stitches.pop()
    pat.add_command(pe.COLOR_CHANGE)
    pat.add_thread({'color': (col[0] << 16) | (col[1] << 8) | col[2], 'name': 'Outline', 'hex': handfill._hex(col)})
    body = [s_ for s_ in pat_o.stitches if (s_[2] & pe.COMMAND_MASK) != pe.END]
    first = next(s_ for s_ in body if (s_[2] & pe.COMMAND_MASK) == pe.STITCH)
    pat.add_stitch_absolute(pe.JUMP, first[0], first[1])
    for x, y, c in body:
        pat.stitches.append([x, y, c])
    pat.add_command(pe.END)
    k = len(stats['palette'])
    if sp_o:
        sp.append((sp_o[0][0], sp_o[0][1], 'jump')); ti.append(k)
        sp.extend(sp_o); ti.extend([k] * len(sp_o))
    lines = cv2.resize(mask_o.astype(np.uint8), (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_AREA) > 0
    rgb[lines] = col
    stats['palette'].append(dict(hex=handfill._hex(col), crosses=0, area_mm2=0.0, runs=st_o['runs'], outline=True))
    stats['colors'] += 1
    stats['cross_jumps'] = stats['jumps']
    stats['outline_jumps'] = st_o['jumps']
    stats['jumps'] += st_o['jumps']; stats['trims'] += st_o['trims']
    stats['outline_mm'] = st_o['total_mm']
    return pat, sp, ti, stats, mask_f | lines, rgb


CHART_EXTS = ('.xsd',)


def is_chart(path):
    """True for hand cross-stitch chart files (Pattern Maker .xsd) instead of an SVG"""
    return str(path).lower().endswith(CHART_EXTS)


def chart_cell(width, height, cross, size):
    """Cross size for a chart of width x height cells: --cross, made smaller when the
    chart would be larger than --size (the longest side, mm). Never above --cross."""
    return min(float(cross), float(size) / max(width, height))


def merge_chart_colours(palette, cells, lines, knots, k):
    """Map every chart colour to the most used colour of its group when the chart uses
    more than k colours (weighted k-means in CIELAB). Returns an index array or None."""
    use = np.bincount(cells[cells >= 0].ravel(), minlength=len(palette)).astype(float)
    for *_, p in lines:
        use[p] += 0.5
    for *_, p in knots:
        use[p] += 0.5
    present = np.flatnonzero(use > 0)
    if k <= 0 or len(present) <= k:
        return None
    a, _ = handfill.reduce_palette([palette[i]['rgb'] for i in present], use[present], k)
    remap = np.arange(len(palette))
    for g in set(a.tolist()):
        members = present[a == g]
        head = members[np.argmax(use[members])]
        remap[members] = head
    return remap


def parse_region(text):
    """--chart-region 'x,y,w,h' (chart cells) -> (x, y, w, h) or None"""
    text = str(text).strip()
    if not text:
        return None
    try:
        x, y, w, h = (int(round(float(v))) for v in text.replace(';', ',').split(','))
    except ValueError:
        raise SystemExit('--chart-region must be x,y,width,height in chart cells, e.g. 10,0,47,47')
    if w <= 0 or h <= 0:
        raise SystemExit('--chart-region: width and height must be positive')
    return max(0, x), max(0, y), w, h


def _clip_segment(x1, y1, x2, y2, x0, y0, xa, ya):
    """Liang-Barsky: the part of a segment inside [x0, xa] x [y0, ya], or None"""
    dx, dy = x2 - x1, y2 - y1
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x1 - x0), (dx, xa - x1), (-dy, y1 - y0), (dy, ya - y1)):
        if p == 0:
            if q < 0:
                return None
            continue
        t = q / p
        if p < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return None
    a = (x1 + t0 * dx, y1 + t0 * dy)
    b = (x1 + t1 * dx, y1 + t1 * dy)
    return None if a == b else (*a, *b)


def chart_part(cells, lines, knots, region):
    """Cut a part (x, y, w, h in chart cells) out of a chart: crosses inside it, back
    stitches clipped at its border, knots inside it. Coordinates stay chart coordinates
    shifted to the part's corner."""
    x, y, w, h = region
    rows, cols = cells.shape
    xa, ya = min(cols, x + w), min(rows, y + h)
    if x >= xa or y >= ya:
        raise SystemExit(f'--chart-region is outside the {cols} x {rows} chart')
    part = cells[y:ya, x:xa]
    out_lines = []
    for x1, y1, x2, y2, p in lines:
        c = _clip_segment(x1, y1, x2, y2, x, y, xa, ya)
        if c:
            out_lines.append((c[0] - x, c[1] - y, c[2] - x, c[3] - y, p))
    out_knots = [(a - x, b - y, p) for a, b, p in knots if x <= a <= xa and y <= b <= ya]
    return part, out_lines, out_knots


def blend_threads(palette):
    """{colour: [(rgb, name), ...]} for the blends of a chart palette. The colour of a
    blended thread is taken from the plain colour with the same number in the chart; one
    missing colour is worked out from the mixed colour, more missing ones get the mixed colour."""
    solid = {}
    for p in palette:
        if not p.get('blend'):
            solid.setdefault((p['brand'], p['number'].strip().lstrip('0')), (p['rgb'], (p['number'] + ' ' + p['name']).strip()))
    out = {}
    for i, p in enumerate(palette):
        bl = p.get('blend') or []
        if len(bl) < 2:
            continue
        found = [solid.get((b['brand'], b['number'].strip().lstrip('0'))) for b in bl]
        wts = [max(1, b['strands']) for b in bl]
        mix = np.array(p['rgb'], float)
        missing = [k for k, f in enumerate(found) if f is None]
        comps = []
        for k, b in enumerate(bl):
            if found[k]:
                comps.append((tuple(found[k][0]), found[k][1]))
                continue
            if len(missing) == 1:
                rest = sum(np.array(found[j][0], float) * wts[j] for j in range(len(bl)) if j != k)
                rgb = np.clip((mix * sum(wts) - rest) / wts[k], 0, 255).round().astype(int)
            else:
                rgb = mix.round().astype(int)
            comps.append((tuple(int(v) for v in rgb), b['number'].strip()))
        out[i] = comps
    return out


def chart_data(args):
    """Read a hand cross-stitch chart (.xsd), cut the chosen part (--chart-region), crop it
    to what is stitched and merge colours (--chart-colors). Returns dict(cells, lines,
    knots, palette (rgb list), chart (as read), region)."""
    import xsdpattern
    with open(args.input, 'rb') as f:
        try:
            chart = xsdpattern.read_xsd(f.read())
        except xsdpattern.XsdError as e:
            raise SystemExit(str(e))
    cells = chart['cells']
    lines, knots = chart['lines'], chart['knots']
    region = parse_region(getattr(args, 'chart_region', '') or '')
    if region:
        cells, lines, knots = chart_part(cells, lines, knots, region)
        if not (cells >= 0).any() and not lines and not knots:
            raise SystemExit('the chosen part of the chart has no stitches')
    used = np.flatnonzero(np.any(cells >= 0, axis=1))
    usedc = np.flatnonzero(np.any(cells >= 0, axis=0))
    # crop to what is stitched (crosses, lines and knots)
    xs = [usedc.min(), usedc.max() + 1] if len(usedc) else []
    ys = [used.min(), used.max() + 1] if len(used) else []
    for x1, y1, x2, y2, _ in lines:
        xs += [math.floor(min(x1, x2)), math.ceil(max(x1, x2))]
        ys += [math.floor(min(y1, y2)), math.ceil(max(y1, y2))]
    for x, y, _ in knots:
        xs += [math.floor(x), math.ceil(x)]
        ys += [math.floor(y), math.ceil(y)]
    if not xs:
        raise SystemExit('the chart has no stitches')
    x0, x1_, y0, y1_ = int(min(xs)), int(max(xs)), int(min(ys)), int(max(ys))
    x1_, y1_ = max(x1_, x0 + 1), max(y1_, y0 + 1)
    cells = cells[y0:y1_, x0:x1_]
    lines = [(a - x0, b - y0, c - x0, d - y0, p) for a, b, c, d, p in lines]
    knots = [(a - x0, b - y0, p) for a, b, p in knots]
    merged = merge_chart_colours(chart['palette'], cells, lines, knots, int(getattr(args, 'chart_colors', 0) or 0))
    if merged is not None:
        remap = merged
        cells = np.where(cells >= 0, remap[np.clip(cells, 0, None)], -1)
        lines = [(a, b, c, d, int(remap[p])) for a, b, c, d, p in lines]
        knots = [(a, b, int(remap[p])) for a, b, p in knots]
    palette = [p['rgb'] for p in chart['palette']] or [(0, 0, 0)]
    return dict(cells=cells, lines=lines, knots=knots, palette=palette, chart=chart, region=region)


def chart_names(chart):
    """{hex: 'number name'} of the chart's threads"""
    names = {}
    for p in chart['palette']:
        if p.get('blend'):
            names.setdefault(p['hex'].lower(), 'blend ' + ' + '.join(b['number'] for b in p['blend']))
        else:
            names[p['hex'].lower()] = (p['number'] + ' ' + p['name']).strip()
    return names


def build_chart(args):
    """A hand cross-stitch chart (.xsd): one machine cross per chart cell in the
    chart's own thread colours, back stitches and french knots on top as running stitch."""
    d = chart_data(args)
    cells, lines, knots, chart, region = d['cells'], d['lines'], d['knots'], d['chart'], d['region']
    rows, cols = cells.shape
    # a chosen part is sewn with crosses of exactly --cross mm (it was picked to fit the hoop)
    cell = float(args.cross) if region else chart_cell(cols, rows, args.cross, args.size)
    if cell < 1.0:
        raise SystemExit(f'the chart is {cols} x {rows} crosses: in {args.size:g} mm one cross would be '
                         f'{cell:.2f} mm, too small to sew. Use a bigger --size (hoop) or split the chart')
    passes = int(args.cross_passes)
    ppmm = min(float(args.ppmm), 12.0)
    w_mm, h_mm = cols * cell, rows * cell
    shape = (int(math.ceil((h_mm + 2) * ppmm)), int(math.ceil((w_mm + 2) * ppmm)))
    palette = d['palette']
    blends = blend_threads(chart['palette']) if getattr(args, 'chart_blends', 'split') == 'split' else {}
    a = argparse.Namespace(**vars(args))
    # every cross of a chart is drawn on purpose (eyes, highlights): keep single crosses
    a.cross_min_piece = 1
    pat, sp, ti, stats, mask, rgb = sew_cells(a, cells, palette, cell, passes, ppmm, 1.0, 1.0, w_mm, h_mm,
                                              shape, lines, knots, keep_crosses=True, blends=blends)
    names = chart_names(chart)
    for p in stats['palette']:
        if not p.get('name'):
            p['name'] = names.get(p['hex'].lower(), '')
    stats.update(chart=[int(chart['width']), int(chart['height'])], chart_cropped=[cols, rows],
                 chart_region=list(region) if region else None,
                 chart_fabric_count=chart['fabric_count'], chart_part_stitches=chart['parts'],
                 cross_fitted=cell < float(args.cross) - 1e-9)
    return pat, sp, ti, stats, mask, rgb


def _build_any(args):
    if is_chart(args.input):
        return build_chart(args)
    mode = getattr(args, 'mode', 'cross')
    if mode == 'cross-lines':
        return build_lines(args)
    return build_with_outlines(args) if mode == 'cross-outline' else build(args)


# ----------------------------------------------------------------------------
# 4. entry points
# ----------------------------------------------------------------------------
def convert(svg_path, **options):
    """library entry point (same shape as handfill.convert)"""
    opts = svg2pes.default_options()
    opts.update(options)
    args = argparse.Namespace(input=svg_path, output=None, preview=None, no_preview=True, **opts)
    pat, sp, ti, stats, mask, rgb = _build_any(args)
    buf = io.BytesIO()
    stats['threads'] = svg2pes.write_pes(pat, buf, opts['threads'])
    data = buf.getvalue()
    stats.update(svg2pes.stitch_stats(pe.read_pes(io.BytesIO(data))))
    return dict(pes=data, stats=stats, stitch_pts=sp, thread_idx=ti,
                palette=[p['hex'] for p in stats['palette']], mask=mask, rgb=rgb,
                ppmm=min(float(opts['ppmm']), 12.0))


def run_cli(args):
    if not args.output:
        args.output = os.path.splitext(args.input)[0] + '_cross.pes'
    if not args.preview and not args.no_preview:
        args.preview = os.path.splitext(args.output)[0] + '_preview.png'
    pat, sp, ti, stats, mask, rgb = _build_any(args)
    stats['threads'] = svg2pes.write_pes(pat, args.output, args.threads)
    stats.update(svg2pes.stitch_stats(pe.read_pes(args.output)))
    pal = [p['hex'] for p in stats['palette']]
    print(f"wrote {args.output}")
    if 'chart' in stats:
        print(f"  chart {stats['chart'][0]} x {stats['chart'][1]} cells, stitched area "
              f"{stats['chart_cropped'][0]} x {stats['chart_cropped'][1]}"
              + (f", crosses made {stats['cross_mm']:.2f} mm to fit --size {args.size:g} mm"
                 if stats['cross_fitted'] else ''))
    print(f"  size {stats['bbox_mm'][0]:.1f} x {stats['bbox_mm'][1]:.1f} mm, grid {stats['grid'][0]} x "
          f"{stats['grid'][1]} of {stats['cross_mm']:g} mm, {stats['crosses']} crosses, "
          f"every arm covered {stats['cross_passes']}x")
    print(f"  {stats['stitches']} stitches, {stats['colors']} colours, jumps+trims inside colours: "
          f"{stats['jumps']}, hidden travel {stats['travel_hidden_mm'] / 10:.1f} cm")
    if 'outline_jumps' in stats:
        print(f"  outlines on top ({args.line}): {stats['outline_mm'] / 10:.1f} cm, jumps+trims {stats['outline_jumps']}")
    for p in stats['palette']:
        print(f"    {p['hex']}  " + ('outlines' if p.get('outline') else f"{p['crosses']} crosses, pieces {p['runs']}")
              + (f"  {p['name']}" if p.get('name') else ''))
    svg2pes.print_threads(stats)
    if args.preview:
        handfill.preview(sp, ti, pal, mask.shape, min(float(args.ppmm), 12.0), args.preview,
                         title=f"{os.path.basename(args.output)}: {stats['stitches']} st, "
                               f"{stats['crosses']} crosses, {stats['colors']} colours, {stats['jumps']} trims")
        print(f"preview {args.preview}")


def main():
    ap = svg2pes.build_parser()
    ap.description = __doc__
    args = ap.parse_args()
    args.mode = 'cross'
    run_cli(args)


if __name__ == '__main__':
    main()
