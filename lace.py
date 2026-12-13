"""
lace.py - open lattice fill with pearl borders (--mode lace).

The look of heirloom "lace" ovals: every colour area of the fills layer is
filled with a light, see-through diamond net of running stitches, the
outlines layer is sewn on top as a narrow satin cord, and the outside edge of
the design gets rows of little star-stitch "pearls":

  lattice   two families of straight parallel lines at +/- --lace-angle from
            horizontal, --lace-spacing mm apart. The needle goes in exactly
            at the crossing points, so the net stays crisp and the holes line
            up. All lines of one direction first, then the other, chained by
            short travel stitches along the edge of the area (covered later by
            the border). Pieces of one colour close together are joined by a
            stitch; farther apart: trim.
  border    the outlines layer in --outline-color: filigree satin that swells in
            the middle of every line and ends in sharp points (--lace-border
            filigree, default for drawings), a triple-stitch cord (triple,
            default for simple frames), narrow satin (satin), running stitch
            (run) or not at all (none).
  pearls    rows of star-stitch pearls (--pearl-size mm) along the outer edge
            of the whole design: one row just inside the border (in
            --outline-color) and one just outside it (in --pearl-color).
            Choose with --pearl-rows both | inner | outer | none.

Sewing order: lattice colours light to dark, border, inner pearls, outer
pearls. The design is shrunk so that the outer pearls still fit --size.

    python svg2pes.py oval.svg --mode lace
    python svg2pes.py rhombus --mode lace        # ready-made frame: oval, square, rhombus, circle
    python svg2pes.py flower.svg --mode lace --lace-angle 45 --pearl-rows outer
"""
import argparse
import math
import os

import numpy as np
from scipy import ndimage as ndi

import pyembroidery as pe

import common
import handfill
import outlines
import pesio
import raster
import styles
import svg2pes

OPTION_DESTS = ('lace_spacing', 'lace_angle', 'lace_ties', 'lace_border', 'lace_border_width',
                'pearl_rows', 'pearl_pattern', 'pearl_size', 'pearl_gap', 'pearl_color')
# options of other modes that this mode uses too
SHARED_DESTS = ('fills_layer', 'layer', 'colors', 'min_area', 'grow', 'max_connect', 'seed', 'outline_color')

# ready-made frames: python svg2pes.py oval --mode lace (also buttons on the site)
SHAPES = {
    'oval': '<ellipse cx="40" cy="50" rx="40" ry="50"/>',
    'square': '<polygon points="0,0 90,0 90,90 0,90"/>',
    'rhombus': '<polygon points="40,0 80,50 40,100 0,50"/>',
    'circle': '<circle cx="50" cy="50" r="50"/>',
}
SHAPE_FILL = '#ece6d6'


def shape_svg(shape):
    """SVG text of a ready-made lace frame: one light colour area in a fills layer
    (the outline is made from its edge)"""
    # a margin around the shape: its edge must not lie on the border of the picture
    vb = {'oval': '-5 -5 90 110', 'square': '-5 -5 100 100', 'rhombus': '-5 -5 90 110',
          'circle': '-5 -5 110 110'}[shape]
    return ('<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
            f'viewBox="{vb}"><g inkscape:groupmode="layer" id="fills" fill="{SHAPE_FILL}">'
            f'{SHAPES[shape]}</g></svg>')


def shape_file(path):
    """path itself, or a temp SVG when path is a shape name (oval, square, rhombus,
    circle) and no such file exists. Returns (path to use, temp file or None)"""
    if path in SHAPES and not os.path.exists(path):
        import tempfile
        fd, tmp = tempfile.mkstemp(suffix='.svg', prefix=path + '_')
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(shape_svg(path))
        return tmp, tmp
    return path, None


BORDERS = ('auto', 'filigree', 'beads', 'triple', 'satin', 'run', 'none')
BEAD_GAP = 0.12         # beads border: gap between neighbouring beads, mm
BEAD_SIZE = 1.5         # beads border: (big) bead diameter, mm (--lace-border-width changes it)
FILIGREE_WIDTH = 0.9     # filigree border: widest satin, mm (--lace-border-width changes it)
PEARL_ROWS = ('auto', 'both', 'inner', 'outer', 'none')
PEARL_PATTERNS = ('alternate', 'even')
SMALL_PEARL = 0.6    # alternate pattern: every other pearl is this fraction of --pearl-size
LINE_INSET = 0.4     # mm from the outer edge of the drawing to the centre of the outline


def add_arguments(ap):
    g = ap.add_argument_group('lace mode (--mode lace)')
    g.add_argument('--lace-spacing', type=float, default=1.8,
                   help='distance between the lines of the lattice net, mm (default 1.8)')
    g.add_argument('--lace-angle', type=float, default=45.0,
                   help='lattice lines run at plus and minus this angle from horizontal, degrees; '
                        '45 = square diamonds (default), 60 = tall diamonds')
    g.add_argument('--no-lace-ties', dest='lace_ties', action='store_false',
                   help='lace mode: do not tie every other crossing of the net with a small bar')
    g.add_argument('--lace-border', choices=BORDERS, default='auto',
                   help='how the outlines layer is sewn in lace mode: beads = every line as a string of star-stitch beads, filigree = dense satin that swells '
                        'in the middle of every line and narrows to sharp points at its ends (like '
                        'hand-digitised filigree scrolls), triple = bold triple-stitch cord, '
                        'satin = narrow satin cord, run = running stitch, none = not at all, auto = triple '
                        'for a simple frame (outlines little longer than the outer edge), beads for '
                        'drawings (default)')
    g.add_argument('--lace-border-width', type=float, default=None,
                   help='width of the satin border, mm (default 1.2; filigree: widest part, default 0.9)')
    g.add_argument('--pearl-rows', choices=PEARL_ROWS, default='auto',
                   help='rows of star-stitch pearls along the outer edge of the design: both = one inside '
                        'and one outside the border, inner, outer, none; auto = outer (default)')
    g.add_argument('--pearl-pattern', choices=PEARL_PATTERNS, default='alternate',
                   help='alternate = big and small pearls in turn (default), even = all the same size')
    g.add_argument('--pearl-size', type=float, default=2.4, help='(big) pearl diameter, mm (default 2.4)')
    g.add_argument('--pearl-gap', type=float, default=0.35, help='gap between neighbouring pearls, mm (default 0.35)')
    g.add_argument('--pearl-color', default='#6e6253',
                   help='thread colour of the outer pearl row (default #6e6253, taupe); '
                        'the inner row uses --outline-color')
    return ap


# ----------------------------------------------------------------------------
# geometry helpers
# ----------------------------------------------------------------------------
def mask_polygons(m, ppmm, simplify=0.08, min_area=1.0):
    """shapely polygons (mm) of a boolean mask, holes included"""
    import cv2
    from shapely.geometry import Polygon
    cs, hier = cv2.findContours(m.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    out = []
    if hier is None:
        return out
    hier = hier[0]
    for i, c in enumerate(cs):
        if hier[i][3] != -1 or len(c) < 3:
            continue
        shell = (c[:, 0, :] + 0.5) / ppmm
        holes = []
        j = hier[i][2]
        while j != -1:
            if len(cs[j]) >= 3:
                holes.append((cs[j][:, 0, :] + 0.5) / ppmm)
            j = hier[j][0]
        p = Polygon(shell, [h for h in holes if len(h) >= 3]).buffer(0)
        p = p.simplify(simplify)
        if not p.is_empty and p.area >= min_area:
            out += [g for g in handfill_parts(p) if g.area >= min_area]
    return out


def handfill_parts(g):
    from shapely.geometry import Polygon, MultiPolygon
    if g.is_empty:
        return []
    if isinstance(g, Polygon):
        return [g]
    if isinstance(g, MultiPolygon):
        return list(g.geoms)
    return [x for x in getattr(g, 'geoms', []) if isinstance(x, Polygon)]


# ----------------------------------------------------------------------------
# 1. lattice
# ----------------------------------------------------------------------------
def lattice_segments(poly, spacing, angle_deg, tie=False):
    """[(family, [needle points], tie indices, direction)]: straight lattice lines
    clipped to poly, needle points at the crossings with the other family (plus the
    two ends). tie: every other crossing (checkerboard) of the second family gets a
    small tie bar across it"""
    from shapely.geometry import LineString
    th = math.radians(angle_deg)
    uA = np.array([math.cos(th), -math.sin(th)])
    uB = np.array([math.cos(th), math.sin(th)])
    phi = abs(math.sin(2 * th)) or 1.0
    L = spacing / phi                       # distance between crossings along a line
    minx, miny, maxx, maxy = poly.bounds
    O = np.array([0.0, 0.0])                # global origin: neighbouring pieces share the net
    corners = np.array([[minx, miny], [maxx, miny], [minx, maxy], [maxx, maxy]])
    D = math.hypot(maxx - minx, maxy - miny) + 2 * L
    out = []
    for fam, (u, w) in enumerate(((uA, uB), (uB, uA))):
        # line j of this family: O + j*L*w + t*u ; crossings at t = i*L (+ phase)
        # solve corner = j*L*w + t*u for j
        M = np.column_stack([w * L, u])
        jt = np.linalg.solve(M, (corners - O).T).T
        j0, j1 = math.floor(jt[:, 0].min()) - 1, math.ceil(jt[:, 0].max()) + 1
        for j in range(j0, j1 + 1):
            base = O + j * L * w
            # parameter t range covering the box
            tc = (corners - base) @ u
            t0, t1 = tc.min() - L, tc.max() + L
            ln = LineString([base + t0 * u, base + t1 * u])
            it = ln.intersection(poly)
            for g in getattr(it, 'geoms', [it]):
                if g.geom_type != 'LineString' or g.length < 0.6:
                    continue
                cs = np.array(g.coords)
                ta, tb = sorted([float((cs[0] - base) @ u), float((cs[-1] - base) @ u)])
                pa, pb = base + ta * u, base + tb * u
                # crossings with the other family: lattice points j*L*w + i*L*u
                i0 = math.ceil(ta / L); i1 = math.floor(tb / L)
                pts = [pa]
                ties = set()
                for i in range(i0, i1 + 1):
                    t = i * L
                    if t - ta < 0.45 or tb - t < 0.45:
                        continue
                    if tie and fam == 1 and (i + j) % 2 == 0:
                        ties.add(len(pts))
                    pts.append(base + t * u)
                pts.append(pb)
                out.append((fam, pts, ties, u))
    return out


TIE = 0.6      # mm: half length of the little bar that ties a crossing of the net


def _with_ties(pts, ties, u):
    """needle points of a line with a tie bar across each crossing in ties: along
    the bisector of the two thread directions (horizontal), so it holds both"""
    nrm = np.array([1.0, 0.0])
    out = []
    for k, p in enumerate(pts):
        out.append((p, 'lattice'))
        if k in ties:
            out += [(p + nrm * TIE, 'tie'), (p - nrm * TIE, 'tie'), (p, 'tie')]
    return out


def lattice_piece(poly, cur, spacing, angle_deg, inset=0.2, tie=False):
    """needle points [(x, y, kind)] filling one piece; starts at the line end nearest
    to cur (the caller joins it). Returns (pts, end)"""
    import fills
    from shapely.geometry import LineString
    inner = poly.buffer(-inset)
    parts = [g for g in handfill_parts(inner) if g.area > 0.5]
    if not parts:
        return [], cur
    out = []
    for part in sorted(parts, key=lambda g: g.distance(_pt(cur))):
        segs = lattice_segments(part, spacing, angle_deg, tie)
        # line ends lie on the edge: the next line is the one nearest ALONG the edge
        # (the travel runs there), not the nearest across a gap between two lobes
        rings = [LineString(part.exterior.coords)] + [LineString(r.coords) for r in part.interiors]

        def where(p):
            pt = _pt(p)
            k = min(range(len(rings)), key=lambda i: rings[i].distance(pt))
            return k, rings[k].project(pt)

        def cost(wa, pa, wb, pb):
            if wa[0] == wb[0]:
                L = rings[wa[0]].length
                dd = abs(wa[1] - wb[1])
                return min(dd, L - dd)
            return 3 * math.hypot(*(pa - pb)) + 5.0
        for fam in (0, 1):
            todo = [(sg, where(sg[1][0]), where(sg[1][-1])) for sg in segs if sg[0] == fam]
            while todo:
                best = None
                wc = where(cur)
                for i, (s, w0, w1) in enumerate(todo):
                    for rev in (False, True):
                        p0, w = (s[1][-1], w1) if rev else (s[1][0], w0)
                        d = math.hypot(*(p0 - cur))
                        d = d if d < 1.0 else cost(wc, cur, w, p0)
                        if best is None or d < best[0]:
                            best = (d, i, rev)
                _, i, rev = best
                _, pts_, ties, u = todo.pop(i)[0]
                if rev:
                    n_ = len(pts_)
                    pts_, ties = pts_[::-1], {n_ - 1 - k for k in ties}
                seq = _with_ties(pts_, ties, u)
                s = [p for p, _ in seq]
                kinds = [kd for _, kd in seq]
                if out:
                    hop = fills.travel(part, cur, s[0], step=2.0) if math.hypot(*(s[0] - cur)) < 1.0 \
                        else fills.travel_edge(part, cur, s[0], step=2.0)
                    out += [(q[0], q[1], 'travel') for q in hop]
                if out:
                    out += [(q[0], q[1], kd) for q, kd in zip(s[1:], kinds[1:])]
                else:
                    out += [(q[0], q[1], kd) for q, kd in zip(s, kinds)]
                cur = np.asarray(s[-1], float)
    return out, cur


MAX_VISIBLE_TRAVEL = 3.0   # mm of a joining stitch not hidden under the border before a trim is better


def hidden_hop(cost, hidden, ppmm, a, b, margin=6.0):
    """travel points from a to b (mm) along the cheapest path of the cost grid, or None
    when more than MAX_VISIBLE_TRAVEL mm of it would show (not under the border)"""
    from skimage.graph import MCP_Geometric
    H, W = cost.shape
    ia = (int(np.clip(a[1] * ppmm, 0, H - 1)), int(np.clip(a[0] * ppmm, 0, W - 1)))
    ib = (int(np.clip(b[1] * ppmm, 0, H - 1)), int(np.clip(b[0] * ppmm, 0, W - 1)))
    mg = int(margin * ppmm)
    r0, r1 = max(0, min(ia[0], ib[0]) - mg), min(H, max(ia[0], ib[0]) + mg + 1)
    c0, c1 = max(0, min(ia[1], ib[1]) - mg), min(W, max(ia[1], ib[1]) + mg + 1)
    sub = cost[r0:r1, c0:c1].copy()
    sa = (ia[0] - r0, ia[1] - c0); sb = (ib[0] - r0, ib[1] - c0)
    sub[sa] = max(1.0, min(sub[sa], 6.0)) if not np.isfinite(sub[sa]) else sub[sa]
    sub[sb] = max(1.0, min(sub[sb], 6.0)) if not np.isfinite(sub[sb]) else sub[sb]
    m = MCP_Geometric(sub)
    costs, _ = m.find_costs([sa], [sb])
    if not np.isfinite(costs[sb]):
        return None
    path = np.array(m.traceback(sb))
    vis = ~hidden[path[:, 0] + r0, path[:, 1] + c0]
    if vis.sum() / ppmm > MAX_VISIBLE_TRAVEL:
        return None
    xy = np.c_[(path[:, 1] + c0 + 0.5) / ppmm, (path[:, 0] + r0 + 0.5) / ppmm]
    xy = outlines.rdp(outlines.smooth(xy, 1.0) if len(xy) > 3 else xy, 0.12)
    out = []
    prev = np.asarray(a, float)
    for q in list(xy[1:-1]) + [np.asarray(b, float)]:
        out += common.resample_segment(prev, q, 2.0)
        prev = np.asarray(q, float)
    return out


def _pt(p):
    from shapely.geometry import Point
    return Point(float(p[0]), float(p[1]))


# ----------------------------------------------------------------------------
# 2. pearls
# ----------------------------------------------------------------------------
def pearl_row(ring, d, gap, ok=None, alternate=False):
    """needle points along a closed ring (shapely LinearRing): a star-stitch pearl
    every d+gap mm; the thread crosses each pearl once under its star.
    ok(centre) -> False leaves a pearl out (the thread runs on along the ring there)"""
    from shapely.geometry import Point, LineString
    ls = LineString(ring.coords)
    L = ls.length
    if alternate:
        # big, small, big, ...: an even number of pearls, spaced edge to edge
        ds = [d, d * SMALL_PEARL]
        pairs = max(2, int(round(L / (sum(ds) + 2 * gap))))
        n = 2 * pairs
        sizes = [ds[i % 2] for i in range(n)]
        pitch = [(sizes[i] + sizes[(i + 1) % n]) / 2 + gap for i in range(n)]
        k = L / sum(pitch)
        pos = np.concatenate([[0.0], np.cumsum(pitch[:-1])]) * k
    else:
        n = max(3, int(round(L / (d + gap))))
        sizes = [d] * n
        pos = [L * i / n for i in range(n)]
    cs = [np.array(ls.interpolate(p).coords[0]) for p in pos]
    keep = [True] * n if ok is None else [bool(ok(c)) for c in cs]
    if not any(keep):
        return [], 0
    s0 = keep.index(True)
    idx = list(range(s0, n)) + list(range(s0))
    out = []
    count = 0
    for i in idx:
        c = cs[i]
        if not keep[i]:
            out += [(q[0], q[1], 'under') for q in common.resample_segment(out[-1][:2], c, 2.0)]
            continue
        count += 1
        prv, nxt = cs[i - 1], cs[(i + 1) % n]
        t = nxt - prv
        t = t / (np.hypot(*t) or 1.0)
        dd = sizes[i]
        r = dd / 2 - 0.15
        a, b = c - t * r, c + t * r                    # entry and exit on the row line
        if out:
            out += [(q[0], q[1], 'under') for q in common.resample_segment(out[-1][:2], a, 2.0)]
        else:
            out.append((a[0], a[1], 'pearl'))
        out.append((b[0], b[1], 'under'))             # under the star, covered next
        disc = Point(c[0], c[1]).buffer(dd / 2, quad_segs=16)
        for q in styles.pearl(disc, b, inset=0.15):
            out.append((q[0], q[1], 'pearl'))
    # close the ring: back to the first pearl's entry
    out += [(q[0], q[1], 'under') for q in common.resample_segment(out[-1][:2], out[0][:2], 2.0)]
    return out, count


def bead_chain(pts, d, gap, alternate, seen):
    """needle points of a running-stitch route (x, y, kind) turned into a string of
    star-stitch beads: a bead every d+gap mm along the route, none where an earlier
    bead (also of other routes: `seen`, a grid dict) already lies (lines sewn twice,
    crossings). Returns (points, number of beads)."""
    from shapely.geometry import Point
    P = np.array([(q[0], q[1]) for q in pts], float)
    if len(P) < 2:
        return pts, 0
    seg = np.hypot(*np.diff(P, axis=0).T)
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    L = cum[-1]
    sizes = [d, d * SMALL_PEARL] if alternate else [d]
    cell = d + gap

    def near(c, r):
        gx, gy = int(c[0] // cell), int(c[1] // cell)
        for i in (gx - 1, gx, gx + 1):
            for j in (gy - 1, gy, gy + 1):
                for q, qd in seen.get((i, j), ()):
                    if math.hypot(q[0] - c[0], q[1] - c[1]) < 0.75 * (qd + r) / 2:
                        return True
        return False

    def at(s):
        i = min(max(int(np.searchsorted(cum, s) - 1), 0), len(P) - 2)
        t = (s - cum[i]) / (seg[i] or 1.0)
        return P[i] + (P[i + 1] - P[i]) * t, (P[i + 1] - P[i]) / (seg[i] or 1.0)

    out = [(P[0][0], P[0][1], 'under')]
    k = 0
    s = sizes[0] / 2
    pi = 1                                    # next route point to copy
    while s <= L - 0.2:
        dd = sizes[k % len(sizes)]
        c, t = at(s)
        if near(c, dd):
            s += 0.4
            continue
        r = dd / 2 - 0.15
        a, b = c - t * r, c + t * r
        while pi < len(P) and cum[pi] < s - r:
            out.append((P[pi][0], P[pi][1], 'under')); pi += 1
        while pi < len(P) and cum[pi] <= s + r:
            pi += 1
        out.append((a[0], a[1], 'under'))
        out.append((b[0], b[1], 'under'))
        disc = Point(c[0], c[1]).buffer(dd / 2, quad_segs=16)
        out += [(q[0], q[1], 'pearl') for q in styles.pearl(disc, b, inset=0.15, spacing=0.4)]
        seen.setdefault((int(c[0] // cell), int(c[1] // cell)), []).append((c, dd))
        k += 1
        s += dd / 2 + gap + sizes[k % len(sizes)] / 2
    while pi < len(P):
        out.append((P[pi][0], P[pi][1], 'under')); pi += 1
    return out, k


def _smooth_ring(poly):
    p = poly.buffer(0.6, quad_segs=8).buffer(-0.6, quad_segs=8)
    parts = handfill_parts(p)
    return max(parts, key=lambda g: g.area) if parts else poly


# ----------------------------------------------------------------------------
# 3. build
# ----------------------------------------------------------------------------
def build(args):
    import cv2
    if args.lace_spacing < 0.6:
        raise SystemExit('lace spacing must be at least 0.6 mm')
    if not 5 <= abs(args.lace_angle) <= 85:
        raise SystemExit('lace angle must be between 5 and 85 degrees')
    ppmm = min(float(args.ppmm), 12.0)
    d = max(1.0, float(args.pearl_size))
    gap = max(0.0, float(args.pearl_gap))
    rows = 'outer' if args.pearl_rows == 'auto' else args.pearl_rows
    border = args.lace_border
    fw = float(args.lace_border_width or FILIGREE_WIDTH)
    bw = (float(args.lace_border_width or 1.2) if border == 'satin' else fw if border == 'filigree'
          else float(args.lace_border_width or BEAD_SIZE) if border == 'beads'
          else 0.7 if border in ('triple', 'auto') else 0.4)
    groups = handfill.fill_groups(args.input, args.fills_layer)
    opolys = []
    if border != 'none':
        try:
            opolys, _ = raster.outline_polygons(args.input, args.layer)
        except SystemExit:
            opolys = []
    if getattr(args, 'bbox', None) is not None:
        x0, y0, x1, y1 = args.bbox          # the frame of the whole drawing (areas.py)
    else:
        allp = np.vstack([p for _, ps in groups for p in ps] + list(opolys))
        x0, y0 = allp.min(0); x1, y1 = allp.max(0)
    ext = max(x1 - x0, y1 - y0)
    line_c = LINE_INSET if opolys else 0.0          # outline centre inside the outer edge
    edge_out = max(0.0, bw / 2 - line_c) if opolys else 0.0   # border reaches this far outside
    edge_in = (line_c + bw / 2) if opolys else 0.0            # ... and this far inside
    d_out = edge_out + 0.15 + d / 2                  # outer pearl centres, outside the edge
    d_in = edge_in + 0.15 + d / 2                    # inner pearl centres, inside the edge
    band = (d_out + d / 2 + 0.2) if rows in ('both', 'outer') else 0.0
    size = float(args.size)
    scale = (size - 2 * band) / ext
    if scale <= 0:
        raise SystemExit('size too small for the pearl border')
    pad_u = band / scale
    bbox = (x0 - pad_u, y0 - pad_u, x1 + pad_u, y1 + pad_u)
    cl, palette, w_mm, h_mm, under = handfill.label_map(groups, size, ppmm, max(1, args.colors),
                                                        args.min_area, args.grow, args.seed, bbox,
                                                        opolys or None,
                                                        white_inside=handfill.white_inside(args))
    H, W = cl.shape
    # outlines on top (same frame)
    out_pat = None
    omask = np.zeros_like(cl, bool)

    def outline(line, cuts=0):
        a2 = argparse.Namespace(**vars(args))
        a2.bridge_cuts = cuts
        a2.bbox = bbox; a2.size = size
        a2.line = line
        a2.line_width = bw
        a2.fill = 'none'
        if line == 'filigree':
            # dense tapered satin; every line twice: the first pass is its underlay
            # and the travel between lines hides under the satin
            a2.line = 'taper'
            a2.passes = 2
        return outlines.build(a2)
    if opolys:
        out_pat, sp_o, st_o, mask_o = outline(border if border in ('satin', 'triple', 'filigree') else 'run')
        omask = cv2.resize(mask_o.astype(np.uint8), (W, H), interpolation=cv2.INTER_AREA) > 0
    # silhouette of the whole design: colours + outlines, small gaps closed, holes filled
    sil = (cl >= 0) | omask
    if getattr(args, 'extra_silhouette', None):
        s_ = scale * ppmm
        sil |= raster.fill_nonzero(args.extra_silhouette, bbox[0] - 1.0 / scale, bbox[1] - 1.0 / scale,
                                    s_, sil.shape[1], sil.shape[0])
    r = max(1, int(round(0.6 * ppmm)))
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    sil = cv2.morphologyEx(np.pad(sil.astype(np.uint8), r), cv2.MORPH_CLOSE, ker)[r:-r, r:-r] > 0
    sil = ndi.binary_fill_holes(sil)
    sil_polys = [_smooth_ring(p) for p in mask_polygons(sil, ppmm, 0.1, 40.0)]
    if opolys and border == 'auto':
        # a simple frame (outlines hardly longer than the outer edge): satin cord;
        # detailed line art stays running stitch (satin over every line is too heavy)
        perim = sum(p.length for p in sil_polys) or 1.0
        border = 'triple' if st_o['total_mm'] <= 1.6 * perim else 'beads'
        if border == 'beads':
            bw = float(args.lace_border_width or BEAD_SIZE)
            edge_out = max(0.0, bw / 2 - line_c)
            edge_in = line_c + bw / 2
            d_out = edge_out + 0.15 + d / 2
            d_in = edge_in + 0.15 + d / 2
        out_pat, sp_o, st_o, mask_o = outline('run' if border == 'beads' else border)
        omask = cv2.resize(mask_o.astype(np.uint8), (W, H), interpolation=cv2.INTER_AREA) > 0
    # the net stops under the inner pearls (or under the border)
    keep_out = None
    if sil_polys:
        from shapely.ops import unary_union
        # (filigree satin narrows where lines meet: the net goes on under it there)
        e_in = (line_c + 0.25 * bw) if border == 'filigree' else edge_in
        reach = (d_in - 0.2) if rows in ('both', 'inner') else max(e_in - 0.3, 0.0)
        if reach > 0:
            keep_out = unary_union([p.exterior.buffer(reach) for p in sil_polys])

    blocks = []          # (rgb, name, [run]) ; run = dict(pts=[(x, y, kind)], locked=bool)
    order = sorted(range(len(palette)), key=lambda c: -common.rgb_to_lab(palette[c])[0][0])
    cur = np.array([w_mm / 2 + 1, h_mm / 2 + 1])
    stats = dict(lattice_mm=0.0, travel_mm=0.0, under_mm=0.0, pearls=0, pieces=0, jumps=0, trims=0, colors=0,
                 width_mm=w_mm, height_mm=h_mm, palette=[])
    # joining stitches between pieces of one colour: hidden under the border (sewn
    # later) costs little; across the open net or bare fabric they would show
    # (filigree satin is at least as wide as the drawn line, so all of the line hides)
    hidden = ndi.binary_erosion(omask, iterations=1) if border in ('satin', 'triple') else omask
    cost = np.full(cl.shape, np.inf)
    cost[sil] = 40.0
    cost[cl >= 0] = 8.0
    cost[hidden] = 1.0
    areas = {}
    for c in order:
        m = cl == c
        if not m.any():
            continue
        polys = mask_polygons(m, ppmm, 0.08, max(2.0, args.min_area))
        if keep_out is not None:
            polys = [g for p in polys for g in handfill_parts(p.difference(keep_out))]
        # no net in slivers and specks: too small to show a diamond
        polys = [g for g in polys if g.area >= 6.0 and not g.buffer(-0.6).is_empty]
        runs = []
        run = []
        todo = list(polys)
        while todo:
            k = min(range(len(todo)), key=lambda i: todo[i].distance(_pt(cur)))
            poly = todo.pop(k)
            pts, end = lattice_piece(poly, cur, args.lace_spacing, args.lace_angle, tie=args.lace_ties)
            if not pts:
                continue
            if run:
                hop = None
                if math.hypot(pts[0][0] - cur[0], pts[0][1] - cur[1]) <= args.max_connect:
                    hop = common.resample_segment(cur, pts[0][:2], 2.0)
                if hop is None:
                    hop = hidden_hop(cost, hidden, ppmm, cur, pts[0][:2])
                if hop is None:
                    runs.append(dict(pts=run, locked=False)); run = []
                else:
                    run += [(q[0], q[1], 'travel') for q in hop]
            run += pts if run else pts
            cur = end
            stats['pieces'] += 1
        if run:
            runs.append(dict(pts=run, locked=False))
        if runs:
            blocks.append((tuple(int(v) for v in palette[c]), f'Lace {len(blocks) + 1}', runs))
            # area of each thread colour: the trim budget (budget.py) may let a speck colour go
            hx = common.hex_color(palette[c])
            areas[hx] = areas.get(hx, 0.0) + float(m.sum()) / (ppmm * ppmm)
    oc = common.parse_hex(args.outline_color)
    if out_pat is not None and border in ('filigree', 'satin', 'triple') and st_o.get('bridges'):
        # long straight bridges between pieces of the border would show across the
        # net: the trims the net leaves over go to the longest of them instead
        left = int(getattr(args, 'max_trims', 0) or 0) - sum(len(b[2]) - 1 for b in blocks)
        if left > 0:
            out_pat, sp_o, st_o, _ = outline(border, left)
    if out_pat is not None:
        cx, cy = w_mm / 2 + 1.0, h_mm / 2 + 1.0
        runs, run = [], []
        for x, y, cmd in out_pat.stitches:
            cmd &= pe.COMMAND_MASK
            if cmd == pe.STITCH:
                run.append((x / 10 + cx, y / 10 + cy, 'border'))
            elif cmd in (pe.JUMP, pe.TRIM, pe.END, pe.COLOR_CHANGE) and run:
                if len(run) > 1:
                    runs.append(dict(pts=run, locked=True))
                run = []
        if len(run) > 1:
            runs.append(dict(pts=run, locked=True))
        if runs and border == 'beads':
            # the lines as strings of star-stitch beads: the thread runs along the
            # line from bead to bead, hidden under the next bead
            nb = 0
            seen = {}
            for r_ in runs:
                r_['pts'], k_ = bead_chain(r_['pts'], bw, BEAD_GAP, False, seen)
                nb += k_
            stats['beads'] = nb
        if runs:
            blocks.append((oc, 'Border', runs))
            stats['border_mm'] = st_o['total_mm']
    ink = ndi.binary_dilation(omask, iterations=max(1, int(round(0.2 * ppmm)))) if border != 'satin' else None

    def clear_of_ink(c):
        # inner pearls only where they do not sit on the line art
        if ink is None:
            return True
        r_ = int(round(d / 2 * ppmm))
        y, x = int(c[1] * ppmm), int(c[0] * ppmm)
        win = ink[max(0, y - r_):y + r_ + 1, max(0, x - r_):x + r_ + 1]
        return win.size == 0 or win.mean() < 0.12
    for which, dist, col, name in (('inner', -d_in, oc, 'Pearls inside'),
                                   ('outer', d_out, common.parse_hex(args.pearl_color), 'Pearls outside')):
        if rows not in ('both', which):
            continue
        runs = []
        for sp_ in sil_polys:
            g = handfill_parts(sp_.buffer(dist, quad_segs=16))
            if not g:
                continue
            g = max(g, key=lambda x: x.area)
            if g.length < 6 * d:
                continue
            seq, cnt = pearl_row(g.exterior, d, gap, clear_of_ink if which == 'inner' else None,
                                 alternate=args.pearl_pattern == 'alternate')
            if cnt:
                stats['pearls'] += cnt
                runs.append(dict(pts=seq, locked=False))
        if runs:
            if blocks and blocks[-1][0] == col:
                blocks[-1][2].extend(runs)
            else:
                blocks.append((col, name, runs))
    if not blocks:
        raise SystemExit('nothing to embroider')
    merged = []
    for b in blocks:              # same thread twice in a row: one block, a trim between
        if merged and merged[-1][0] == b[0]:
            merged[-1][2].extend(b[2])
        else:
            merged.append(b)
    blocks = merged
    pat, sp, ti = write(blocks, w_mm, h_mm, stats)
    for b, p in zip(blocks, stats['palette']):
        if b[1].startswith('Lace '):
            p['area_mm2'] = round(areas.get(p['hex'], 0.0), 1)
    rgb = np.full(cl.shape + (3,), 255, np.uint8)
    for c in range(len(palette)):
        rgb[cl == c] = palette[c]
    rgb[omask] = oc
    stats.update(lace_spacing=args.lace_spacing, lace_angle=args.lace_angle, border=border, pearl_rows=rows,
                 frame=((x0 + x1) / 2, (y0 + y1) / 2, scale))
    return pat, sp, ti, stats, sil, rgb


def write(blocks, w_mm, h_mm, stats):
    cx, cy = w_mm / 2 + 1.0, h_mm / 2 + 1.0
    U = 10.0
    pat = pe.EmbPattern()
    sp, ti = [], []
    first = True
    for bi, (col, name, runs) in enumerate(blocks):
        if bi:
            pat.add_command(pe.COLOR_CHANGE)
        pat.add_thread({'color': (col[0] << 16) | (col[1] << 8) | col[2], 'name': name, 'hex': common.hex_color(col)})
        stats['palette'].append(dict(hex=common.hex_color(col), name=name, runs=len(runs)))
        stats['colors'] += 1
        for ri, run in enumerate(runs):
            pts = [run['pts'][0]]
            for q in run['pts'][1:]:             # drop needle points closer than 0.25 mm
                if math.hypot(q[0] - pts[-1][0], q[1] - pts[-1][1]) >= 0.25:
                    pts.append(q)
            if len(pts) < 2:
                continue
            xy = np.array([(x, y) for x, y, _ in pts])
            if not first:
                if ri > 0:
                    stats['trims'] += 1; stats['jumps'] += 1
                pat.add_stitch_absolute(pe.JUMP, (xy[0][0] - cx) * U, (xy[0][1] - cy) * U)
                sp.append((xy[0][0], xy[0][1], 'jump')); ti.append(bi)
            first = False
            pat.add_stitch_absolute(pe.STITCH, (xy[0][0] - cx) * U, (xy[0][1] - cy) * U)
            sp.append((xy[0][0], xy[0][1], 'start')); ti.append(bi)
            if not run['locked']:
                for q in pesio.lock(xy, True):
                    pat.add_stitch_absolute(pe.STITCH, (q[0] - cx) * U, (q[1] - cy) * U)
            for (x, y, k), a in zip(pts[1:], xy[:-1]):
                pat.add_stitch_absolute(pe.STITCH, (x - cx) * U, (y - cy) * U)
                sp.append((x, y, k)); ti.append(bi)
                dd = math.hypot(x - a[0], y - a[1])
                if k == 'lattice':
                    stats['lattice_mm'] += dd
                elif k == 'travel':
                    stats['travel_mm'] += dd
                elif k == 'under':
                    stats['under_mm'] += dd
            if not run['locked']:
                for q in pesio.lock(xy, False):
                    pat.add_stitch_absolute(pe.STITCH, (q[0] - cx) * U, (q[1] - cy) * U)
            pat.add_command(pe.TRIM)
    pat.add_command(pe.END)
    return pat, sp, ti


def build_fit(args):
    """build() within the trim budget (--max-trims): small colour pieces merged when needed"""
    import budget
    res, _ = budget.fit(build, args, lambda r: r[3]['trims'])
    return res


def convert(svg_path, **options):
    """library entry point (same shape as handfill.convert)"""
    opts, args = svg2pes.mode_args(svg_path, options)
    pat, sp, ti, stats, mask, rgb = build_fit(args)
    data = pesio.pes_bytes(pat, stats, opts['threads'])
    return dict(pes=data, stats=stats, stitch_pts=sp, thread_idx=ti,
                palette=[p['hex'] for p in stats['palette']], mask=mask, rgb=rgb,
                ppmm=min(float(opts['ppmm']), 12.0))


def run_cli(args):
    svg2pes.cli_paths(args, '_lace.pes')
    pat, sp, ti, stats, mask, rgb = build_fit(args)
    pesio.save_pes(pat, stats, args.output, args.threads)
    pal = [p['hex'] for p in stats['palette']]
    print(f"wrote {args.output}")
    print(f"  size {stats['bbox_mm'][0]:.1f} x {stats['bbox_mm'][1]:.1f} mm, {stats['stitches']} stitches, "
          f"{stats['colors']} thread blocks {' '.join(pal)}")
    print(f"  lattice {stats['lattice_mm'] / 10:.1f} cm in {stats['pieces']} pieces, travel "
          f"{stats['travel_mm'] / 10:.1f} cm, pearls {stats['pearls']}, trims {stats['trims']}")
    print(f"  stitch median {stats['median_len']:.2f} mm, max {stats['max_len']:.2f} mm")
    for p in stats['palette']:
        print(f"    {p['hex']}  {p['name']}: {p['runs']} run(s)")
    pesio.print_threads(stats)
    if args.preview:
        ppmm = min(float(args.ppmm), 12.0)
        handfill.preview(sp, ti, pal, mask.shape, ppmm, args.preview, fabric=common.fabric_rgb(getattr(args, 'fabric', 'light')),
                         title=f"{os.path.basename(args.output)}: {stats['stitches']} st, "
                               f"{stats['colors']} colours, {stats['trims']} trims")
        print(f"preview {args.preview}")
