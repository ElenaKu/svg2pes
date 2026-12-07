"""
fills.py - optional fill stitches for solid ink areas (used by svg2pes.py).

  satin  : zig-zag stitches across a narrow area (up to --satin-max mm wide),
           stitch direction across the narrow side, with pull compensation.
  tatami : rows of short stitches (--tatami-stitch mm) with a staggered,
           3-step offset so no needle-hole lines appear.

Each area is stitched in one go and starts and ends at the same point of its
outline (the "entry"), so the jump-free route of svg2pes.py is preserved:
  edge-run underlay -> fill underlay -> top fill -> travel back to entry.
Travel inside an area goes straight when it stays inside, otherwise along the
outline. Travel done before the top fill is covered by it.
"""
import math
import numpy as np
from shapely.geometry import Polygon, LineString, Point, MultiPolygon
from shapely import affinity
from shapely.ops import nearest_points

import common
import randsatin

FILL_KINDS = ('satin', 'tatami', 'underlay', 'travel', 'fill', 'applique', 'stop')
FILL_MODES = ('none', 'auto', 'satin', 'tatami', 'contour', 'spiral', 'waves', 'grid', 'circles', 'light', 'applique')


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def _parts(geom):
    if geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    if isinstance(geom, MultiPolygon):
        return list(geom.geoms)
    return [g for g in getattr(geom, 'geoms', []) if isinstance(g, Polygon)]


def _ring_path(ring, a, b, step):
    """points walking along a closed ring from projection of a to projection of b
    (shorter way round), resampled at <= step."""
    ls = LineString(ring.coords)
    L = ls.length
    sa = ls.project(Point(a)); sb = ls.project(Point(b))
    d = (sb - sa) % L
    if d > L / 2:
        d = d - L
    n = max(1, math.ceil(abs(d) / step))
    return [np.array(ls.interpolate((sa + d * t) % L).coords[0]) for t in np.linspace(0, 1, n + 1)[1:]]


def travel(poly, a, b, step=2.0):
    """running-stitch travel from a to b that stays inside poly"""
    a = np.asarray(a, float); b = np.asarray(b, float)
    if math.hypot(*(b - a)) < 1e-6:
        return []
    seg = LineString([a, b])
    if poly.buffer(0.05).contains(seg):
        return common.resample_segment(a, b, step)
    parts = _parts(poly)
    if not parts:
        return common.resample_segment(a, b, step)
    if len(parts) > 1:
        pa_ = min(parts, key=lambda g: g.distance(Point(a)))
        pb_ = min(parts, key=lambda g: g.distance(Point(b)))
        if pa_ is not pb_:
            # leave a's part at the point nearest to b's part, then go on from there
            m = np.array(nearest_points(pa_.exterior, pb_)[0].coords[0])
            return travel(pa_, a, m, step) + travel(pb_, m, b, step)
        poly = pa_
    rings = [poly.exterior] + list(poly.interiors)
    ring = min(rings, key=lambda r: r.distance(Point(a)) + r.distance(Point(b)))
    pa = np.array(nearest_points(ring, Point(a))[0].coords[0])
    pb = np.array(nearest_points(ring, Point(b))[0].coords[0])
    out = common.resample_segment(a, pa, step) if math.hypot(*(pa - a)) > 1e-6 else []
    out += _ring_path(ring, pa, pb, step)
    if math.hypot(*(b - pb)) > 1e-6:
        out += common.resample_segment(pb, b, step)
    return out


def travel_edge(poly, a, b, step=2.0):
    """travel from a to b along the nearest outline ring (not across the fill)"""
    a = np.asarray(a, float); b = np.asarray(b, float)
    if math.hypot(*(b - a)) < 0.6:
        return common.resample_segment(a, b, step) if math.hypot(*(b - a)) > 1e-6 else []
    part = min(_parts(poly), key=lambda g: g.distance(Point(a)) + g.distance(Point(b)))
    rings = [part.exterior] + list(part.interiors)
    ring = min(rings, key=lambda r: r.distance(Point(a)) + r.distance(Point(b)))
    pa = np.array(nearest_points(ring, Point(a))[0].coords[0])
    pb = np.array(nearest_points(ring, Point(b))[0].coords[0])
    out = common.resample_segment(a, pa, step) if math.hypot(*(pa - a)) > 1e-6 else []
    out += _ring_path(ring, pa, pb, step)
    if math.hypot(*(b - pb)) > 1e-6:
        out += common.resample_segment(pb, b, step)
    return out


def principal_angle(poly):
    """angle (rad) of the long axis of the polygon"""
    p = np.vstack([np.asarray(g.exterior.coords) for g in _parts(poly)])   # MultiPolygon too
    p = p - p.mean(0)
    w, v = np.linalg.eigh(np.cov(p.T))
    major = v[:, np.argmax(w)]
    return math.atan2(major[1], major[0])


# ----------------------------------------------------------------------------
# scan rows and blocks
# ----------------------------------------------------------------------------
def scan_rows(poly, angle, spacing):
    """rotate so that rows are horizontal; returns rotated polygon and rows
    [(y, [(x0, x1), ...]), ...] of the inside segments"""
    rp = affinity.rotate(poly, -angle, origin=(0, 0), use_radians=True)
    minx, miny, maxx, maxy = rp.bounds
    rows = []
    y = miny + spacing / 2
    while y < maxy:
        ln = LineString([(minx - 1, y), (maxx + 1, y)])
        it = rp.intersection(ln)
        segs = []
        for g in getattr(it, 'geoms', [it]):
            if g.is_empty or g.geom_type != 'LineString':
                continue
            xs = [c[0] for c in g.coords]
            segs.append((min(xs), max(xs)))
        segs.sort()
        rows.append((y, segs))
        y += spacing
    return rows


def blocks_from_rows(rows, max_shift=2.0):
    """split rows into blocks where each row has exactly one segment that
    overlaps exactly one segment of the previous row, and whose ends move by
    no more than max_shift (so the turn stitch at a row end stays short)"""
    blocks = []
    prev = []        # list of (x0, x1, block_index)
    for y, segs in rows:
        cur = []
        for (x0, x1) in segs:
            ov = [p for p in prev if p[0] < x1 and x0 < p[1]]
            bi = None
            if len(ov) == 1:
                p = ov[0]
                # the previous segment must overlap only this one
                n_back = sum(1 for (a0, a1) in segs if a0 < p[1] and p[0] < a1)
                if n_back == 1 and abs(x0 - p[0]) <= max_shift and abs(x1 - p[1]) <= max_shift:
                    bi = p[2]
            if bi is None:
                blocks.append([])
                bi = len(blocks) - 1
            blocks[bi].append((y, x0, x1))
            cur.append((x0, x1, bi))
        prev = cur
    return [b for b in blocks if b]


def _rot(pts, angle):
    c, s = math.cos(angle), math.sin(angle)
    pts = np.asarray(pts, float).reshape(-1, 2)
    return np.column_stack([pts[:, 0] * c - pts[:, 1] * s, pts[:, 0] * s + pts[:, 1] * c])


def block_stitches(block, kind, angle, stitch_len, pull, reverse_rows, flip_start, min_row, rand=False):
    """stitch points (in original coords) for one block.
    rand: random satin (randsatin.py) - ragged ends, uneven rows, split long stitches"""
    rows = block[::-1] if reverse_rows else block
    out = []
    left_first = not flip_start
    rand = rand and kind == 'satin' and randsatin.active()
    if rand and len(rows) > 1:
        gap = abs(rows[1][0] - rows[0][0])
    for i, (y, x0, x1) in enumerate(rows):
        x0e, x1e = x0 - pull, x1 + pull
        if x1e - x0e < min_row:
            continue
        ltr = left_first if i % 2 == 0 else not left_first
        if kind == 'satin':
            # true satin: one needle point per row, sides alternate, so every
            # stitch crosses the whole area
            if rand:
                hw = (x1e - x0e) / 2
                if 0 < i < len(rows) - 1 and len(rows) > 1:
                    y = y + float(randsatin.spacing_shift(gap, 1)[0])
                x0e, x1e = x0e - randsatin.width_shift(hw), x1e + randsatin.width_shift(hw)
            pts = [(x0e, y)] if ltr else [(x1e, y)]
        else:
            # tatami: grid points staggered by 1/3 stitch per row
            off = (i % 3) * stitch_len / 3.0
            k0 = math.ceil((x0e - off) / stitch_len)
            k1 = math.floor((x1e - off) / stitch_len)
            xs = [off + k * stitch_len for k in range(k0, k1 + 1)]
            xs = [x for x in xs if x0e + 0.5 < x < x1e - 0.5]
            xs = [x0e] + xs + [x1e]
            if not ltr:
                xs = xs[::-1]
            pts = [(x, y) for x in xs]
        out.extend(pts)
    if not out:
        return np.zeros((0, 2))
    out = _rot(out, angle)
    return randsatin.split(out) if rand else out


def fill_area(poly, angle, kind, spacing, stitch_len, pull, start, min_row=0.3, container=None, rand=False):
    """fill poly with rows at `angle`; returns (points, end) travelling between
    blocks inside the polygon. Points are (x, y, kind)."""
    out = []
    cur = np.asarray(start, float)
    for part in _parts(poly):
        rows = scan_rows(part, angle, spacing)
        blocks = blocks_from_rows(rows)
        todo = list(range(len(blocks)))
        while todo:
            best = None
            for bi in todo:
                for rev in (False, True):
                    for flip in (False, True):
                        st = block_stitches(blocks[bi][:1] if not rev else blocks[bi][-1:], kind, angle,
                                            stitch_len, pull, False, flip, 0)
                        if len(st) == 0:
                            continue
                        d = math.hypot(*(st[0] - cur))
                        if best is None or d < best[0]:
                            best = (d, bi, rev, flip)
            if best is None:
                break
            _, bi, rev, flip = best
            todo.remove(bi)
            st = block_stitches(blocks[bi], kind, angle, stitch_len, pull, rev, flip, min_row, rand)
            if len(st) == 0:
                continue
            for q in travel((container if container is not None else poly).buffer(pull + 0.05), cur, st[0]):
                out.append((q[0], q[1], 'travel'))
            for q in st:
                out.append((q[0], q[1], kind))
            cur = st[-1]
    return out, cur


# ----------------------------------------------------------------------------
# public
# ----------------------------------------------------------------------------
def classify(poly, mode, satin_max):
    """returns ('satin'|'tatami', angle_of_stitches)"""
    major = principal_angle(poly)
    if mode in ('satin', 'auto'):
        # stitches across the narrow side: rows run along major axis,
        # stitch direction is perpendicular to it
        ang = major + math.pi / 2
        rows = scan_rows(poly, ang, 0.5)
        widest = max((x1 - x0 for _, segs in rows for x0, x1 in segs), default=0)
        if widest <= satin_max:
            return 'satin', ang
    return 'tatami', major


def region_fill(poly, entry, mode='auto', satin_max=7.0, density=0.4, tatami_stitch=3.0,
                pull_comp=0.2, underlay=True, min_area=1.0, pattern_spacing=1.5, applique_min=25.0):
    """complete fill of one area, starting and ending at `entry` (a point on or
    near the area outline). Returns (list of (x, y, kind), kind_used)."""
    poly = poly.buffer(0)
    if poly.is_empty or poly.area < min_area:
        return [], None
    entry = np.asarray(entry, float)
    parts = [p for p in _parts(poly) if p.area >= min_area]
    if not parts:
        return [], None
    if len(parts) > 1 or not isinstance(poly, Polygon):
        # an area that falls apart (pinched outline, buffer(0) of a self-touching path): every
        # piece gets its own angle and stitch type, nearest piece first
        kw = dict(mode=mode, satin_max=satin_max, density=density, tatami_stitch=tatami_stitch,
                  pull_comp=pull_comp, underlay=underlay, min_area=min_area,
                  pattern_spacing=pattern_spacing, applique_min=applique_min)
        if len(parts) == 1:
            return region_fill(parts[0], entry, **kw)
        out, kinds, cur = [], {}, entry
        while parts:
            part = min(parts, key=lambda g: g.distance(Point(cur)))
            parts.remove(part)
            e = np.array(nearest_points(part.exterior, Point(cur))[0].coords[0])
            out += [(q[0], q[1], 'travel') for q in travel(poly, cur, e)]
            sub, k = region_fill(part, e, **kw)
            out += sub
            if k:
                kinds[k] = kinds.get(k, 0.0) + part.area
            cur = np.array(out[-1][:2]) if out else e
        kind = max(kinds, key=kinds.get) if kinds else None
        return _finish(out, entry, poly, kind)
    poly = parts[0]
    if mode == 'applique' and poly.area < applique_min:
        mode = 'auto'          # too small to cut fabric for: satin instead
    if mode in ('contour', 'spiral', 'waves', 'grid', 'circles', 'light', 'applique'):
        out = special_fill(poly, entry, mode, density, pattern_spacing)
        return _finish(out, entry, poly, mode)
    kind, ang = classify(poly, mode, randsatin.satin_max(satin_max))
    out = []
    cur = entry
    if underlay:
        # 1. edge run 0.3 mm inside the outline
        inner = poly.buffer(-0.3)
        for part in _parts(inner):
            ring = part.exterior
            if ring.length < 1.0:
                continue
            p0 = np.array(nearest_points(ring, Point(cur))[0].coords[0])
            for q in travel(poly, cur, p0):
                out.append((q[0], q[1], 'travel'))
            ls = LineString(ring.coords)
            s0 = ls.project(Point(p0)); L = ls.length
            n = max(3, math.ceil(L / 2.0))
            for t in np.linspace(0, 1, n + 1)[1:]:
                q = ls.interpolate((s0 + L * t) % L).coords[0]
                out.append((q[0], q[1], 'underlay'))
            cur = p0
        # 2. fill underlay
        if kind == 'tatami':
            ul, cur = fill_area(poly.buffer(-0.5), ang + math.pi / 2, 'tatami', 2.0, 3.0, 0.0, cur, 0.8, container=poly)
        else:
            core = poly.buffer(-0.4)
            ul = []
            if not core.is_empty and core.area > 1.0:
                ul, cur = fill_area(core, ang, 'satin', 1.5, 0, 0.0, cur, 0.8, container=poly)
        out += [(x, y, 'underlay' if k != 'travel' else 'travel') for x, y, k in ul]
    # 3. top fill
    if kind == 'satin':
        top, cur = fill_area(poly, ang, 'satin', density / 2.0, 0, pull_comp, cur, 0.3, rand=True)
    else:
        top, cur = fill_area(poly, ang, 'tatami', density, tatami_stitch, pull_comp / 2.0, cur, 0.5)
    out += top
    return _finish(out, entry, poly, kind)


def _finish(out, entry, poly, kind):
    """travel back to the entry along the outline; drop stitches < 0.3 mm"""
    if out:
        cur = np.array(out[-1][:2])
        for q in travel_edge(poly, cur, entry):
            out.append((q[0], q[1], 'travel'))
    clean = []; last = entry
    for q in out:
        if q[2] == 'stop' or math.hypot(q[0] - last[0], q[1] - last[1]) >= 0.3:
            clean.append(q)
            if q[2] != 'stop':
                last = q[:2]
    if clean and math.hypot(clean[-1][0] - entry[0], clean[-1][1] - entry[1]) > 1e-6:
        clean.append((entry[0], entry[1], 'travel'))
    return clean, kind


# ----------------------------------------------------------------------------
# contour / spiral / pattern / light / applique
# ----------------------------------------------------------------------------
def _ring_from(ring, start, step):
    """points once around ring starting at the point nearest to start"""
    ls = LineString(ring.coords)
    L = ls.length
    s0 = ls.project(Point(start))
    n = max(4, math.ceil(L / step))
    return [np.array(ls.interpolate((s0 + L * t) % L).coords[0]) for t in np.linspace(0, 1, n + 1)]


def _rings(poly, first, spacing):
    """concentric offset levels: list of lists of polygons, outside in"""
    levels = []
    g = poly.buffer(-first)
    while not g.is_empty and g.area > 0.05:
        levels.append(_parts(g))
        g = g.buffer(-spacing)
        if len(levels) > 400:
            break
    return levels


def _contour(poly, cur, spacing, step=1.5, kind='fill'):
    out = []
    rings = [r for lev in _rings(poly, spacing / 2, spacing) for part in lev
             for r in [part.exterior] + list(part.interiors) if r.length > 0.8]
    todo = list(rings)
    while todo:
        r = min(todo, key=lambda rr: rr.distance(Point(cur)))
        todo.remove(r)
        pts = _ring_from(r, cur, step)
        for q in travel(poly, cur, pts[0]):
            out.append((q[0], q[1], 'travel'))
        out += [(q[0], q[1], kind) for q in pts[1:]]
        cur = pts[-1]
    return out, cur


def _spiral(poly, cur, spacing, step=1.0):
    """one continuous spiral while the offsets stay a single hole-free shape,
    contour rings for whatever is left"""
    out = []
    g = poly.buffer(-spacing / 2)
    chain = []
    while not g.is_empty and g.area > 0.05:
        ps = _parts(g)
        if len(ps) != 1 or len(ps[0].interiors):
            break
        chain.append(ps[0].exterior)
        g = g.buffer(-spacing)
    if len(chain) >= 2:
        start = cur
        for k in range(len(chain)):
            a = LineString(chain[k].coords)
            b = LineString(chain[k + 1].coords) if k + 1 < len(chain) else None
            La = a.length
            sa = a.project(Point(start))
            n = max(6, math.ceil(La / step))
            pts = []
            for t in np.linspace(0, 1, n + 1)[:-1]:
                pa = np.array(a.interpolate((sa + La * t) % La).coords[0])
                if b is not None:
                    pb = np.array(nearest_points(b, Point(pa))[0].coords[0])
                    pts.append(pa * (1 - t) + pb * t)
                else:
                    pts.append(pa)
            if not out:
                for q in travel(poly, cur, pts[0]):
                    out.append((q[0], q[1], 'travel'))
            out += [(q[0], q[1], 'fill') for q in pts]
            start = pts[-1]
            if b is not None:
                start = np.array(nearest_points(b, Point(pts[-1]))[0].coords[0])
        cur = np.array(out[-1][:2])
        rest = g
    else:
        rest = poly
        g = None
    if g is not None and not g.is_empty:
        more, cur = _contour(g.buffer(spacing / 2), cur, spacing, step)
        out += more
    elif len(chain) < 2:
        more, cur = _contour(poly, cur, spacing, step)
        out += more
    return out, cur


def _pattern_lines(poly, mode, spacing):
    """pattern line pieces (shapely LineStrings) clipped to poly"""
    from shapely.geometry import MultiLineString
    minx, miny, maxx, maxy = poly.bounds
    lines = []
    if mode == 'waves':
        lam = 4.0; amp = spacing * 0.35
        xs = np.arange(minx - 1, maxx + 1, 0.4)
        y = miny + spacing / 2
        while y < maxy + amp:
            lines.append(LineString(np.column_stack([xs, y + amp * np.sin(2 * math.pi * xs / lam)])))
            y += spacing
    elif mode == 'grid':
        d = math.hypot(maxx - minx, maxy - miny)
        cx, cy = (minx + maxx) / 2, (miny + maxy) / 2
        for ang in (math.pi / 4, -math.pi / 4):
            c, s_ = math.cos(ang), math.sin(ang)
            for off in np.arange(-d / 2, d / 2, spacing * 1.5):
                px, py = cx - s_ * off, cy + c * off
                lines.append(LineString([(px - c * d, py - s_ * d), (px + c * d, py + s_ * d)]))
    elif mode == 'circles':
        c = poly.centroid
        rmax = max(math.hypot(x - c.x, y - c.y) for x, y in poly.exterior.coords)
        r = spacing
        while r < rmax:
            lines.append(Point(c.x, c.y).buffer(r, quad_segs=32).exterior)
            r += spacing
    pieces = []
    for ln in lines:
        it = ln.intersection(poly)
        for g in getattr(it, 'geoms', [it]):
            if g.geom_type == 'LineString' and g.length > 0.5:
                pieces.append(g)
            elif g.geom_type == 'LinearRing' and g.length > 0.5:
                pieces.append(LineString(g.coords))
    return pieces


def _pattern(poly, cur, mode, spacing, step=1.2):
    out = []
    pieces = _pattern_lines(poly, mode, spacing)
    while pieces:
        best = None
        for i, pc in enumerate(pieces):
            cs = list(pc.coords)
            for rev in (False, True):
                p0 = np.array(cs[-1] if rev else cs[0])
                d = math.hypot(*(p0 - cur))
                if best is None or d < best[0]:
                    best = (d, i, rev)
        _, i, rev = best
        pc = pieces.pop(i)
        cs = np.array(pc.coords)[::-1] if rev else np.array(pc.coords)
        # short hops go straight, longer ones along the outline (the outline covers them)
        hop = travel(poly, cur, cs[0]) if math.hypot(*(cs[0] - cur)) < 1.2 else travel_edge(poly, cur, cs[0])
        out += [(q[0], q[1], 'travel') for q in hop]
        ls = LineString(cs)
        n = max(1, math.ceil(ls.length / step))
        for t in np.linspace(0, ls.length, n + 1)[1:]:
            q = ls.interpolate(t).coords[0]
            out.append((q[0], q[1], 'fill'))
        cur = cs[-1]
    return out, cur


def _applique(poly, cur):
    """placement line -> stop -> tack-down -> stop (trim fabric) -> cover satin,
    for the outer edge and the edges of any holes"""
    from styles import satin_column
    out = []
    part = max(_parts(poly), key=lambda g: g.area)

    def rings_of(g):
        gs = _parts(g)
        if not gs:
            return []
        g = max(gs, key=lambda x: x.area)
        return [r for r in [g.exterior] + list(g.interiors) if r.length > 1.0]

    def go_round(rings, step, kind):
        nonlocal cur
        res = []
        for r in rings:
            pts = _ring_from(r, cur, step)
            res += [(q[0], q[1], 'travel') for q in travel(poly, cur, pts[0])]
            if kind == 'satin':
                res += [(q[0], q[1], 'satin') for q in satin_column(np.array(pts), 2.2, closed=True, random=False)]
            else:
                res += [(q[0], q[1], kind) for q in pts[1:]]
            cur = np.array(res[-1][:2])
        return res

    out += go_round(rings_of(part), 2.0, 'applique')          # placement line
    out.append((cur[0], cur[1], 'stop'))                      # lay the fabric
    out += go_round(rings_of(part.buffer(-0.5)), 2.0, 'applique')   # tack-down
    out.append((cur[0], cur[1], 'stop'))                      # trim the fabric
    out += go_round(rings_of(part.buffer(-0.4)) or rings_of(part), 0.5, 'satin')  # cover
    return out, cur


def special_fill(poly, entry, mode, density, pattern_spacing):
    cur = np.asarray(entry, float)
    if mode == 'contour':
        out, cur = _contour(poly, cur, max(density * 1.5, 0.5))
    elif mode == 'spiral':
        out, cur = _spiral(poly, cur, max(density * 1.5, 0.5))
    elif mode in ('waves', 'grid', 'circles'):
        out, cur = _pattern(poly, cur, mode, pattern_spacing)
    elif mode == 'light':
        major = principal_angle(poly)
        out, cur = fill_area(poly, major, 'tatami', max(pattern_spacing, 0.8), 4.0, 0.0, cur, 0.8)
        out = [(x, y, 'fill' if k == 'tatami' else k) for x, y, k in out]
    elif mode == 'applique':
        out, cur = _applique(poly, cur)
    else:
        raise ValueError(mode)
    return out


def mask_regions(labels, n_labels, ppmm):
    """shapely polygons (mm) for every labelled area of a label image"""
    import cv2
    regions = {}
    for k in range(1, n_labels + 1):
        m = (labels == k).astype(np.uint8)
        if not m.any():
            continue
        cs, hier = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
        if hier is None:
            continue
        hier = hier[0]
        polys = []
        for i, c in enumerate(cs):
            if hier[i][3] != -1 or len(c) < 3:
                continue
            shell = c[:, 0, :].astype(float) / ppmm
            holes = []
            j = hier[i][2]
            while j != -1:
                if len(cs[j]) >= 3:
                    holes.append(cs[j][:, 0, :].astype(float) / ppmm)
                j = hier[j][0]
            pg = Polygon(shell, holes).buffer(0)
            if not pg.is_empty:
                # smooth pixel stairs a little
                pg = pg.buffer(0.05).buffer(-0.05).simplify(0.03)
                polys.append(pg)
        if polys:
            g = polys[0]
            for p in polys[1:]:
                g = g.union(p)
            regions[k] = g
    return regions
