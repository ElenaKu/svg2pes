"""
patch.py - turn any finished design into an embroidered patch (--patch).

A patch is sewn in three parts, each in a thread of its own:
  1. the background: tatami (with underlay) over the whole patch shape, left out under the
     parts the design itself covers densely (fills, crosses, satin), so the patch does not
     get stiff and bulky there;
  2. the design, exactly as the chosen style sewed it;
  3. the border: a running pass along the edge, then a wide satin edge that hides the
     cut fabric, like the merrow edge of a bought patch.

It works on the finished stitches, so every style, every mode and .xsd charts can be made
into a patch. Shapes: the outline of the design (with rounded corners), circle, oval,
rectangle. The design is made smaller so that the whole patch, border included, has the
long side asked for (--size).
"""
import io
import math

import numpy as np
import pyembroidery as pe

import pesio

SHAPES = ('outline', 'circle', 'oval', 'rectangle')
BASES = ('stitched', 'fabric', 'hooped')
U = 10.0                 # PES units per mm
R = 5.0                  # raster px per mm for the silhouette
LIGHT_BG = '#f3ead8'     # auto background on a mostly dark design: cream
DARK_BG = '#1f2a44'      # auto background on a mostly light design: navy


def add_arguments(ap):
    import argparse
    ap.add_argument('--patch', action=argparse.BooleanOptionalAction, default=False,
                    help='make the design into a patch: a stitched background under it and a wide satin '
                         'border round it, ready to cut out and sew or iron on. --size is then the size of the '
                         'whole patch, border included')
    ap.add_argument('--patch-shape', choices=list(SHAPES), default='outline',
                    help='patch shape: outline = follows the outline of the design, with rounded corners '
                         '(default); circle; oval; rectangle (with rounded corners)')
    ap.add_argument('--patch-base', choices=list(BASES), default='stitched',
                    help='what the patch is made of: stitched = a tatami background sewn over the whole patch '
                         '(default); fabric = a piece of fabric sewn on as appliqué: placement line, stop (lay '
                         'the fabric), tack-down, stop (trim the fabric close to the tack-down), then the design '
                         'and the border; hooped = the patch fabric itself is in the hoop, only the design and the '
                         'border are sewn')
    ap.add_argument('--patch-back', action=argparse.BooleanOptionalAction, default=False,
                    help='cover the back of the patch: the machine stops before the border; put a piece of '
                         'felt or fabric under the hoop, and the border sews through it, so the back is neat '
                         '(trim it along the border afterwards)')
    ap.add_argument('--patch-color', default='auto',
                    help='background of the patch as #rrggbb: the thread of a stitched background, or the colour '
                         'of the fabric (its placement and tack-down are sewn in a thread of that colour); '
                         'auto = cream under a dark design, navy under a light one; none = the same as --patch-base hooped')
    ap.add_argument('--patch-border-color', default='auto',
                    help='border thread as #rrggbb; auto = the darkest thread of the design (navy if the design '
                         'has no dark thread)')
    ap.add_argument('--patch-margin', type=float, default=2.5,
                    help='free space between the design and the border, mm (default 2.5)')
    ap.add_argument('--patch-border', type=float, default=3.0,
                    help='width of the satin border, mm (default 3.0)')


OPTION_DESTS = {'patch', 'patch_base', 'patch_back', 'patch_shape', 'patch_color', 'patch_border_color', 'patch_margin', 'patch_border'}


def outer(opts):
    """mm from the design to the outer edge of the patch"""
    return float(opts.get('patch_margin') or 0) + float(opts.get('patch_border') or 0)


def _hex(v):
    v = str(v or '').strip().lower()
    if not v.startswith('#'):
        v = '#' + v
    if len(v) == 4:
        v = '#' + ''.join(ch * 2 for ch in v[1:])
    int(v[1:], 16)
    if len(v) != 7:
        raise ValueError(v)
    return v


def _lum(h):
    r, g, b = (int(h[i:i + 2], 16) for i in (1, 3, 5))
    return 0.299 * r + 0.587 * g + 0.114 * b


def check_colour(v, name):
    """auto / #rrggbb (and none for the background), else SystemExit with a clear message"""
    ok = ('auto', 'none') if name == '--patch-color' else ('auto',)
    if str(v or 'auto').strip().lower() in ok:
        return
    try:
        _hex(v)
    except ValueError:
        raise SystemExit(f'{name}: give a colour as #rrggbb' + (', auto or none' if name == '--patch-color' else ' or auto'))


# ---------------------------------------------------------------------------
# the design's stitches
# ---------------------------------------------------------------------------
def _runs(pat):
    """[(colour index, (N,2) mm)] runs of real stitches, split at jumps, trims and colour changes"""
    runs, cur, col = [], [], 0
    for x, y, c in pat.stitches:
        cmd = c & pe.COMMAND_MASK
        if cmd == pe.STITCH:
            cur.append((x / U, y / U))
            continue
        if len(cur) > 1:
            runs.append((col, np.array(cur)))
        elif len(cur) == 1:
            runs.append((col, np.array(cur)))
        cur = []
        if cmd == pe.COLOR_CHANGE:
            col += 1
        if cmd == pe.END:
            break
    if cur:
        runs.append((col, np.array(cur)))
    return runs


def _raster(runs, x0, y0, w, h, thick_mm):
    import cv2
    img = np.zeros((h, w), np.uint8)
    t = max(1, int(round(thick_mm * R)))
    for _, p in runs:
        q = np.round((p - (x0, y0)) * R).astype(np.int32)
        if len(q) == 1:
            cv2.circle(img, tuple(int(v) for v in q[0]), t, 255, -1)
        else:
            cv2.polylines(img, [q.reshape(-1, 1, 2)], False, 255, t)
    return img


def _disk(r_mm):
    import cv2
    k = max(1, int(round(r_mm * R)))
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1))


def _fill_holes(m):
    import cv2
    h, w = m.shape
    ff = m.copy()
    msk = np.zeros((h + 2, w + 2), np.uint8)
    cv2.floodFill(ff, msk, (0, 0), 255)
    return m | cv2.bitwise_not(ff)


def _to_poly(m, x0, y0):
    """the largest blob of a mask -> shapely polygon in mm (outer edge only)"""
    import cv2
    from shapely.geometry import Polygon
    cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cs:
        return None
    c = max(cs, key=cv2.contourArea).reshape(-1, 2).astype(float)
    if len(c) < 3:
        return None
    return Polygon(c / R + (x0, y0)).buffer(0)


def shape(runs, kind, margin, border):
    """the patch's outer edge (shapely polygon, mm) round the design's stitches"""
    from shapely.geometry import Point, box
    from shapely import affinity
    pts = np.concatenate([p for _, p in runs])
    lo, hi = pts.min(0), pts.max(0)
    off = margin + border
    if kind == 'circle':
        import cv2
        (cx, cy), r = cv2.minEnclosingCircle(pts.astype(np.float32))
        return Point(cx, cy).buffer(r + off, 128)
    if kind == 'oval':
        c = (lo + hi) / 2
        ab = np.maximum((hi - lo) / 2, 1.0)
        k = float(np.sqrt((((pts - c) / ab) ** 2).sum(1)).max())
        return affinity.scale(Point(*c).buffer(1.0, 128), ab[0] * k + off, ab[1] * k + off)
    if kind == 'rectangle':
        r = 6.0
        return box(*(lo - off + r), *(hi + off - r)).buffer(r, 32)
    # outline: the design's silhouette, grown by the margin, gaps between pieces closed,
    # corners rounded so that a wide satin border can go round them
    pad = off + 12.0
    x0, y0 = lo - pad
    w, h = (np.ceil((hi - lo + 2 * pad) * R)).astype(int) + 1
    import cv2
    m = _raster(runs, x0, y0, w, h, 0.4)
    m = cv2.dilate(m, _disk(off))
    for gap in (3.0, 6.0, 10.0, 16.0):                 # close until it is one piece
        mm = _fill_holes(cv2.morphologyEx(m, cv2.MORPH_CLOSE, _disk(gap)))
        n, _ = cv2.connectedComponents(mm)
        if n <= 2:
            break
    if n > 2:                                          # still apart: the hull of it all
        from shapely.geometry import MultiPoint
        return MultiPoint([tuple(q) for q in pts]).convex_hull.buffer(off, 64)
    g = _to_poly(mm, x0, y0)
    if g is None:
        return box(*(lo - off), *(hi + off))
    rr = max(border * 2.0, 6.0)
    g = g.buffer(rr, 32).buffer(-rr, 32)              # fill notches the border cannot follow
    g = g.buffer(-1.5, 32).buffer(1.5, 32)            # round sharp points
    g = g.simplify(0.05)
    from fills import _parts
    return max(_parts(g), key=lambda p: p.area)


def _dense(runs, poly):
    """where the design covers the fabric by itself (fills, crosses, satin): the background
    is left out there (0.5 mm under the edge of it stays sewn)"""
    import cv2
    from shapely.ops import unary_union
    from shapely.geometry import Polygon
    lo = np.array(poly.bounds[:2]) - 2
    hi = np.array(poly.bounds[2:]) + 2
    w, h = (np.ceil((hi - lo) * R)).astype(int) + 1
    m = _raster(runs, lo[0], lo[1], w, h, 0.25)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, _disk(0.6))      # rows / crosses -> solid
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, _disk(1.0))       # lines and outlines stay out
    m = cv2.erode(m, _disk(0.5))
    cs, hier = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if not cs:
        return Polygon()
    out = []
    for i, c in enumerate(cs):
        if hier[0][i][3] != -1 or len(c) < 3:
            continue
        holes = [cs[j].reshape(-1, 2) / R + lo for j in range(len(cs))
                 if hier[0][j][3] == i and len(cs[j]) >= 3]
        p = Polygon(c.reshape(-1, 2) / R + lo, holes).buffer(0)
        if p.area >= 4.0:
            out.append(p)
    return unary_union(out) if out else Polygon()


# ---------------------------------------------------------------------------
# stitches of the patch
# ---------------------------------------------------------------------------
def background(poly, dense, entry, opts):
    """tatami over the patch minus the densely sewn parts; [(x, y, kind)] from entry back to it"""
    import fills
    from shapely.geometry import Point
    from shapely.ops import nearest_points
    bw = float(opts.get('patch_border') or 0)
    area = poly.buffer(-bw * 0.4, 32)                   # goes under the border, no bare gap
    if not dense.is_empty:
        area = area.difference(dense)
    area = area.buffer(-0.05).buffer(0.05)
    parts = [p for p in fills._parts(area) if p.area >= 3.0]
    if not parts:
        return []
    from shapely.ops import unary_union
    area = unary_union(parts)
    big = max(parts, key=lambda p: p.area)
    e = np.array(nearest_points(big.exterior, Point(*entry))[0].coords[0])
    out, _ = fills.region_fill(area, e, mode='tatami', density=float(opts.get('density') or 0.4),
                               tatami_stitch=float(opts.get('tatami_stitch') or 3.0),
                               pull_comp=float(opts.get('pull_comp') or 0.2),
                               underlay=not opts.get('no_underlay'), min_area=3.0)
    out = _hide_travel(list(out), area, poly, dense, bw)
    while out and out[-1][2] == 'travel':       # no walk back over the finished fill: the
        out.pop()                                # thread is cut at the colour change anyway
    clean, last = [], e
    for q in out:                                # no stitches shorter than 0.3 mm
        if q[2] == 'jump' or math.hypot(q[0] - last[0], q[1] - last[1]) >= 0.3:
            clean.append(q); last = q[:2]
    return [(e[0], e[1], 'start')] + clean


VISIBLE_MM = 4.0      # background travel that may lie on top of finished background rows (same thread)


def _hide_travel(out, area, poly, dense, bw):
    """a walk between fill blocks that lies on top of rows already sewn shows as a line on the
    finished background. Under the border or under the design's own dense parts it is hidden.
    Of the fill's own walk, a straight walk and a walk along the edge the least visible is
    taken; when even that shows more than VISIBLE_MM, the thread is cut and the needle jumps"""
    import cv2
    from shapely.geometry import LineString
    x0, y0 = poly.bounds[0] - 1, poly.bounds[1] - 1
    w = int((poly.bounds[2] - x0 + 2) * 2) + 1
    h = int((poly.bounds[3] - y0 + 2) * 2) + 1
    done = np.zeros((h, w), np.uint8)
    # hidden later: the border band and the parts the design covers
    cover = np.full((h, w), 255, np.uint8)
    inner = poly.buffer(-bw * 0.85, 32)
    from fills import _parts
    for p in _parts(inner):
        cv2.fillPoly(cover, [np.round((np.asarray(p.exterior.coords) - (x0, y0)) * 2).astype(np.int32)], 0)
    for p in _parts(dense):
        cv2.fillPoly(cover, [np.round((np.asarray(p.exterior.coords) - (x0, y0)) * 2).astype(np.int32)], 255)

    def visible(pts):
        pts = np.asarray(pts, float)
        if len(pts) < 2:
            return 0.0
        seg = np.cumsum(np.r_[0, np.hypot(*np.diff(pts, axis=0).T)])
        L = seg[-1]
        if L < 1.0:
            return 0.0
        n = max(2, int(L / 0.5))
        vis = 0
        for t in np.linspace(0, L, n)[1:-1]:
            px = int((np.interp(t, seg, pts[:, 0]) - x0) * 2)
            py = int((np.interp(t, seg, pts[:, 1]) - y0) * 2)
            if 0 <= py < h and 0 <= px < w and done[py, px] and not cover[py, px]:
                vis += 1
        return vis * L / max(1, n - 2)

    inside = poly.buffer(-bw * 0.3)
    inmask = np.zeros((h, w), np.uint8)
    for p in _parts(inside):
        cv2.fillPoly(inmask, [np.round((np.asarray(p.exterior.coords) - (x0, y0)) * 2).astype(np.int32)], 255)
    res, i, prev = [], 0, None
    while i < len(out):
        x, y, k = out[i]
        if k != 'travel':
            if k == 'tatami' and prev is not None and prev[2] == 'tatami':
                cv2.line(done, (int((prev[0] - x0) * 2), int((prev[1] - y0) * 2)),
                         (int((x - x0) * 2), int((y - y0) * 2)), 255, 2)
            res.append(out[i]); prev = out[i]; i += 1
            continue
        j = i
        while j < len(out) and out[j][2] == 'travel':
            j += 1
        walk = [np.array(p[:2]) for p in out[i:j]]
        if prev is None or j >= len(out):
            res.extend(out[i:j]); prev = out[j - 1]; i = j
            continue
        a, b = np.array(prev[:2]), np.array(out[j][:2])
        tries = [(visible([a] + walk + [b]), walk)]
        if inside.contains(LineString([a, b])):
            import common
            tries.append((visible([a, b]), [np.asarray(q) for q in common.resample_segment(a, b, 2.5)]))
        edge = _edge_walk(area, a, b)
        if edge is not None:
            tries.append((visible([a] + edge), edge))
        if min(t[0] for t in tries) > VISIBLE_MM:
            way = _hidden_way(a, b, done, cover, inmask, x0, y0)
            if way is not None:
                tries.append((visible([a] + way), way))
        v, best = min(tries, key=lambda t: t[0])
        if v <= VISIBLE_MM:
            res.extend((q[0], q[1], 'travel') for q in best)
            prev = res[-1]
        else:
            res.append((b[0], b[1], 'jump'))
            prev = None
        i = j
    return res


def _hidden_way(a, b, done, cover, inmask, x0, y0):
    """the walk from a to b that crosses the fewest finished background rows outside the
    places hidden later (border band, the design's dense parts): cheapest path on a 0.5 mm grid"""
    from skimage.graph import route_through_array
    cost = np.where(inmask > 0, 1.0, 1e6)
    cost[(done > 0) & (cover == 0) & (inmask > 0)] = 40.0
    h, w = cost.shape
    pa = (min(h - 1, max(0, int((a[1] - y0) * 2))), min(w - 1, max(0, int((a[0] - x0) * 2))))
    pb = (min(h - 1, max(0, int((b[1] - y0) * 2))), min(w - 1, max(0, int((b[0] - x0) * 2))))
    cost[pa] = cost[pb] = 1.0
    try:
        path, total = route_through_array(cost, pa, pb, fully_connected=True, geometric=True)
    except Exception:  # noqa: BLE001
        return None
    if total >= 1e6:
        return None
    pts = np.array([(c / 2 + x0, r / 2 + y0) for r, c in path], float)
    out, last = [], np.asarray(a, float)
    for q in pts[1:-1]:
        if math.hypot(*(q - last)) >= 2.0:
            out.append(q); last = q
    return out + [np.asarray(b, float)]


def _edge_walk(area, a, b, across=1.5):
    """points from a to b along the area's edge, or None when a or b is not close to it"""
    import fills
    from shapely.geometry import Point
    from shapely.ops import nearest_points
    parts = fills._parts(area)
    if not parts:
        return None
    part = min(parts, key=lambda g: g.distance(Point(*a)) + g.distance(Point(*b)))
    if part.distance(Point(*a)) > 0.3 or part.distance(Point(*b)) > 0.3:
        return None
    rings = [part.exterior] + list(part.interiors)
    ring = min(rings, key=lambda r: r.distance(Point(*a)) + r.distance(Point(*b)))
    if ring.distance(Point(*a)) > across or ring.distance(Point(*b)) > across:
        return None
    pa = np.array(nearest_points(ring, Point(*a))[0].coords[0])
    pb = np.array(nearest_points(ring, Point(*b))[0].coords[0])
    return [pa] + fills._ring_path(ring, pa, pb, 2.0) + [b]


def fabric(poly, start, opts):
    """appliqué fabric: placement line, stop, tack-down, both under the border.
    Returns (placement seq, tack-down seq)"""
    import fills
    from shapely.geometry import Point
    bw = float(opts.get('patch_border') or 3.0)

    def ring_run(inset, step):
        parts = fills._parts(poly.buffer(-inset, 32))
        if not parts:
            return []
        ring = max(parts, key=lambda p: p.area).exterior
        L = ring.length
        s0 = ring.project(Point(*start))
        n = max(8, int(math.ceil(L / step)))
        return [ring.interpolate((s0 + t) % L).coords[0] for t in np.linspace(0, L, n + 1)]
    place = ring_run(bw * 0.45, 2.0)
    tack = ring_run(bw * 0.65, 2.0)
    return ([(x, y, 'applique') for x, y in place], [(x, y, 'applique') for x, y in tack])


def border(poly, start, opts):
    """the edge: a running pass along the middle of the border, then the satin over it"""
    from styles import satin_column
    from shapely.geometry import Point
    bw = float(opts.get('patch_border') or 3.0)
    import fills
    mid = poly.buffer(-bw / 2, 32)
    parts = fills._parts(mid)
    if not parts:
        return []
    ring = max(parts, key=lambda p: p.area).exterior
    L = ring.length
    s0 = ring.project(Point(*start))
    n = max(8, int(math.ceil(L / 0.3)))
    ts = (s0 + np.linspace(0, L, n + 1)) % L
    line = np.array([ring.interpolate(t).coords[0] for t in ts])
    run = [(q[0], q[1], 'underlay') for q in line[::max(1, int(round(2.5 / 0.3)))]] + [(line[-1][0], line[-1][1], 'underlay')]
    sat = satin_column(line, bw, spacing=0.17, closed=True, random=False, wmin=bw, wmax=bw)
    return [(line[0][0], line[0][1], 'start')] + run + [(q[0], q[1], 'satin') for q in sat]


def colours(pat, opts):
    """(background hex or None, border hex)"""
    th = [t.hex_color() for t in pat.threadlist] or ['#000000']
    runs = _runs(pat)
    weight = {}
    for col, p in runs:
        if len(p) > 1:
            weight[col] = weight.get(col, 0.0) + float(np.hypot(*np.diff(p, axis=0).T).sum())
    tot = sum(weight.values()) or 1.0
    mean = sum(_lum(th[min(c, len(th) - 1)]) * w for c, w in weight.items()) / tot
    bg = str(opts.get('patch_color') or 'auto').lower()
    if bg == 'none' or opts.get('patch_base') == 'hooped':
        bg = None
    elif bg == 'auto':
        bg = DARK_BG if mean > 165 else LIGHT_BG
    else:
        bg = _hex(bg)
    bd = str(opts.get('patch_border_color') or 'auto').lower()
    if bd == 'auto':
        darkest = min(th, key=_lum)
        bd = darkest if _lum(darkest) < 100 else DARK_BG
        if bg is not None and abs(_lum(bd) - _lum(bg)) < 40:
            bd = '#1a1a1a' if _lum(bg) > 128 else LIGHT_BG
    else:
        bd = _hex(bd)
    return bg, bd


def _emit(pat, seq, hexc, name, first_block):
    """add one thread block: (x, y, kind) mm around the PES origin, tie-in / tie-off"""
    if not first_block:
        pat.add_command(pe.COLOR_CHANGE)
    pat.add_thread({'color': int(hexc[1:], 16), 'name': name})
    trims = 0
    for n, run in enumerate(_split(seq)):
        pts = np.array(run, float)
        if n:
            pat.add_command(pe.TRIM)
            trims += 1
        pat.add_stitch_absolute(pe.JUMP, pts[0][0] * U, pts[0][1] * U)
        for q in list(pesio.lock(pts, True)) + list(pts) + list(pesio.lock(pts, False)):
            pat.add_stitch_absolute(pe.STITCH, q[0] * U, q[1] * U)
    return trims


def _split(seq):
    """[(x, y, kind)] -> runs of (x, y) between jumps"""
    runs, cur = [], []
    for x, y, k in seq:
        if k == 'jump' and cur:
            runs.append(cur); cur = []
        cur.append((x, y))
    if cur:
        runs.append(cur)
    return runs


def _mid_trims(pat):
    """trims inside a thread colour (not the cut at the end of a colour, nor one before the
    first stitch of a colour: the machine has cut the thread there already)"""
    n, pending, started = 0, 0, False
    for _, _, c in pat.stitches:
        cmd = c & pe.COMMAND_MASK
        if cmd == pe.TRIM:
            pending += 1
        elif cmd in (pe.COLOR_CHANGE, pe.END):
            pending, started = 0, False
        elif cmd == pe.STITCH:
            if pending and started:
                n += pending
            pending, started = 0, True
    return n


def apply(res, opts):
    """res: a finished result (pes, stats, stitch_pts, mask / rgb, ...). The patch's background
    goes first, the design on top, the border last. Updates res in place and returns it."""
    import areas
    main = pe.read_pes(io.BytesIO(res['pes']))
    runs = _runs(main)
    if not runs:
        return res
    c_old = areas._centre(res)
    margin, bw = float(opts.get('patch_margin') or 0), float(opts.get('patch_border') or 3.0)
    poly = shape(runs, opts.get('patch_shape') or 'outline', margin, bw)
    bg, bd = colours(main, opts)
    body = [s for s in main.stitches if (s[2] & pe.COMMAND_MASK) != pe.END]
    first = next((np.array((x, y)) / U for x, y, c in body if (c & pe.COMMAND_MASK) == pe.STITCH), None)
    last = next((np.array((x, y)) / U for x, y, c in reversed(body) if (c & pe.COMMAND_MASK) == pe.STITCH), None)
    base = 'hooped' if bg is None else (opts.get('patch_base') or 'stitched')
    pre = []                                     # [(thread hex, name, seq)] sewn before the design
    if base == 'stitched':
        pre = [(bg, 'Patch background', background(poly, _dense(runs, poly), first, opts))]
    elif base == 'fabric':
        place, tack = fabric(poly, first, opts)
        pre = [(bg, 'Patch fabric placement', place), (bg, 'Patch fabric tack-down', tack)]
    pre = [b for b in pre if b[2]]
    seq_bd = border(poly, last, opts)

    pat = pe.EmbPattern()
    n_bg = trims = 0
    for i, (hexc, name, seq) in enumerate(pre):
        trims += _emit(pat, seq, hexc, name, i == 0)
        n_bg += 1
    # the design
    if n_bg:
        pat.add_command(pe.COLOR_CHANGE)
    for t in main.threadlist:
        pat.add_thread(t)
    for x, y, cmd in body:
        pat.stitches.append([x, y, cmd])
    n_main = max(1, len(main.threadlist))
    back = bool(opts.get('patch_back'))
    # the border in the design's last thread: no change (but a back cover needs the stop)
    same = bool(main.threadlist) and main.threadlist[-1].hex_color().lower() == bd.lower() and not back
    if same:                                     # the border in the design's last thread: no change
        pat.add_command(pe.TRIM)
        trims += 1
        pts = np.array([(x, y) for x, y, _ in seq_bd], float)
        pat.add_stitch_absolute(pe.JUMP, pts[0][0] * U, pts[0][1] * U)
        for q in list(pesio.lock(pts, True)) + list(pts) + list(pesio.lock(pts, False)):
            pat.add_stitch_absolute(pe.STITCH, q[0] * U, q[1] * U)
    else:
        trims += _emit(pat, seq_bd, bd, 'Patch border (backing under the hoop first)' if back else 'Patch border', False)
    pat.add_command(pe.END)
    buf = io.BytesIO()
    th = pesio.write_pes(pat, buf, opts.get('threads', 'design'))
    res['pes'] = buf.getvalue()
    st = res['stats']
    st['threads'] = th
    st.update(pesio.stitch_stats(pe.read_pes(io.BytesIO(res['pes']))))
    added = max(0, _mid_trims(pe.read_pes(io.BytesIO(res['pes']))) - _mid_trims(main))
    st['trims'] = int(st.get('trims', 0) or 0) + added
    st['jumps'] = int(st.get('jumps', 0) or 0) + added
    st['colors'] = n_bg + n_main + (0 if same else 1)
    if base == 'fabric':
        st['stops'] = int(st.get('stops', 0) or 0) + 2    # lay the fabric; trim it
    if back:
        st['stops'] = int(st.get('stops', 0) or 0) + 1    # the backing under the hoop
    st['color_changes'] = st['colors'] - 1
    x0, y0, x1, y1 = poly.bounds
    st['patch'] = dict(shape=opts.get('patch_shape') or 'outline', base=base, back=back, background=bg, border=bd,
                       size_mm=(round(x1 - x0, 1), round(y1 - y0, 1)))

    # the preview: the same points in the result's own picture coordinates (grown when the
    # patch reaches past the picture)
    ppmm = res.get('ppmm') or opts.get('ppmm', 20.0)
    key = 'rgb' if 'rgb' in res else 'mask'
    img = res[key]
    H, W = img.shape[:2]
    # the page draws the hoop round the middle of the picture, and the machine centres the
    # design on its stitches: grow the picture so that the patch sits exactly in its middle
    lo = np.array([x0, y0]) + c_old
    hi = np.array([x1, y1]) + c_old
    a, b = lo, np.array([W / ppmm, H / ppmm]) - hi          # free mm before / after the patch
    t = np.maximum(np.maximum(a, b), 1.0)
    padl = np.round((t - a) * ppmm).astype(int)
    padr = np.round((t - b) * ppmm).astype(int)
    if padl.any() or padr.any():
        pw = [(padl[1], padr[1]), (padl[0], padr[0])] + ([(0, 0)] if img.ndim == 3 else [])
        fill = 255 if key == 'rgb' and img.dtype == np.uint8 else (1.0 if key == 'rgb' else 0)
        res[key] = np.pad(img, pw, constant_values=fill)
    shift = padl / ppmm
    c = c_old + shift
    if 'thread_idx' in res and 'palette' in res:
        mt = [int(t) + n_bg for t in res['thread_idx']]
        mpal = list(res['palette'])
    else:
        mt = [n_bg] * len(res['stitch_pts'])
        mpal = [main.threadlist[0].hex_color() if main.threadlist else '#000000']
    design = [(x + shift[0], y + shift[1], 'jump' if i == 0 and n_bg else k)
              for i, (x, y, k) in enumerate(res['stitch_pts'])]
    pal = [h for h, _, _ in pre] + mpal
    bd_i = len(pal) - 1 if same else len(pal)
    if not same:
        pal.append(bd)
    pts, tix = [], []
    for i, (_, _, seq) in enumerate(pre):
        pts += [(x + c[0], y + c[1], 'jump' if j == 0 and i else k) for j, (x, y, k) in enumerate(seq)]
        tix += [i] * len(seq)
    res['stitch_pts'] = (pts + design
                         + [(x + c[0], y + c[1], 'jump' if i == 0 else k) for i, (x, y, k) in enumerate(seq_bd)])
    res['thread_idx'] = tix + mt + [bd_i] * len(seq_bd)
    if base == 'fabric':
        # the page draws the fabric under the stitches: the patch outline in picture mm
        ring = np.asarray(poly.simplify(0.2).exterior.coords) + c
        st['patch']['outline'] = [[round(float(x), 2), round(float(y), 2)] for x, y in ring]
    res['palette'] = pal
    return res


def run(convert_one, path, opts, is_chart=False):
    """convert with the design made smaller so the whole patch has the long side opts['size']
    (a chart keeps its own size: its crosses are a fixed size). convert_one(path, opts)."""
    o = dict(opts)
    o['patch'] = False
    if o.get('hoopings') or o.get('tiles'):
        raise SystemExit('a patch is sewn in one hooping: leave out hoopings / separate squares')
    check_colour(o.get('patch_color'), '--patch-color')
    check_colour(o.get('patch_border_color'), '--patch-border-color')
    want = float(o.get('size') or 95.0)
    off = 2 * (outer(o) + 0.3)
    if is_chart:
        return apply(convert_one(path, o), opts)
    o['size'] = d1 = max(10.0, want - off)
    res = apply(convert_one(path, o), opts)
    got = max(res['stats']['patch']['size_mm'])
    if got > want + 0.2 and got - off > 1:
        # a circle or oval round a long design: smaller again, so it fits
        f = (got - off) / d1
        o['size'] = max(8.0, (want - 0.3 - off) / f)
        res = apply(convert_one(path, o), opts)
    return res
