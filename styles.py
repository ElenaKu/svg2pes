"""
styles.py - decorative line styles for svg2pes.py (option --line).

Every style turns one line piece (a polyline of running-stitch needle points,
in mm) into needle points that start at the first point and end exactly at
the last one, so the jump-free route is unchanged.

  run      plain running stitch (default)
  triple   bean / triple stitch: every stitch is sewn forward, back, forward
  stem     stem (crewel) stitch: every stitch 2 steps forward, 1 step back, the
           ends a little to alternate sides, so the line looks like a twisted cord
  chain    chain stitch: a row of small oval loops (--line-width wide), each loop
           starting inside the one before it, like hand chain stitch
  satin    narrow satin column of fixed width (--line-width)
  satin-var satin whose width follows the thickness of the original line
           (scaled so the median line gets --line-width), tapered at free ends
  filigree open, airy satin (strokes 0.45 mm apart, no underlay) whose width
           follows the original line, about 2.5 x --line-width wide, tapered
           at free ends; like the scrolls of hand-digitised filigree designs.
           Lines the route passes twice get the satin on the last pass, so
           the travel run underneath is hidden (best with --passes 2)
  taper    filigree satin: dense, glossy satin about --line-width wide (more
           where the drawn line is thicker) that swells in the middle of a
           line and narrows to a sharp point at every free end (scrolls, leaf
           tips), short stitches on the inside of tight curves; like the
           satin scrolls of hand-digitised filigree designs (with --passes 2
           the first pass is the underlay and the travel hides under it)
  zigzag   open zig-zag (--line-width wide, --deco-step apart)
  feather  feather / herringbone: short branches alternating left and right
  blanket  blanket stitch: spikes to one side at every step
  wave     running stitch along a sine wave around the line
"""
import math
import numpy as np

import randsatin

LINE_STYLES = ('run', 'triple', 'stem', 'chain', 'satin', 'satin-var', 'filigree', 'taper', 'letter', 'zigzag', 'feather', 'blanket', 'wave')

FILIGREE_SCALE = 2.5     # filigree is this many times --line-width wide
TAPER_SPACING = 0.18     # taper satin: needle points this far apart along the line (0.36 mm per side)
TAPER_PULL = 0.15        # taper satin: a little wider (satin pulls in), mm
TAPER_MAX = 6.0          # taper satin: widest column, mm
TAPER_POINT = 0.05       # taper satin: width at a free end (share of full width): a sharp point
TAPER_CORNER = 75.0      # taper satin: a turn sharper than this (degrees) is a pointed corner
TAPER_JOIN = 0.45        # ... and where the line meets other lines
TAPER_BLOB = 2.6         # taper: ink thicker than this (mm) is a spot, filled instead of a column


def _resample(p, step):
    p = np.asarray(p, float)
    seg = np.hypot(*np.diff(p, axis=0).T)
    cl = np.concatenate([[0], np.cumsum(seg)])
    L = cl[-1]
    if L < 1e-9:
        return p[:1], np.zeros(1), 0.0
    n = max(1, int(round(L / step)))
    s = np.linspace(0, L, n + 1)
    q = np.column_stack([np.interp(s, cl, p[:, 0]), np.interp(s, cl, p[:, 1])])
    return q, s, L


def _at(p, s):
    """points at arc lengths s along polyline p"""
    p = np.asarray(p, float)
    cl = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])
    return np.column_stack([np.interp(s, cl, p[:, 0]), np.interp(s, cl, p[:, 1])])


def _normals(q, smooth_pts=3):
    if len(q) < 2:
        return np.zeros_like(q)
    t = np.gradient(q, axis=0)
    if smooth_pts > 1 and len(q) > 2 * smooth_pts:
        k = np.ones(smooth_pts) / smooth_pts
        t = np.column_stack([np.convolve(np.pad(t[:, i], smooth_pts, mode='edge'), k, 'same')[smooth_pts:-smooth_pts]
                             for i in range(2)])
    n = np.column_stack([-t[:, 1], t[:, 0]])
    ln = np.hypot(*n.T)[:, None]
    ln[ln < 1e-9] = 1
    return n / ln


def _taper(s, L, free0, free1, length=1.5, floor=0.35):
    f = np.ones_like(s)
    if free0:
        f = np.minimum(f, floor + (1 - floor) * np.clip(s / length, 0, 1))
    if free1:
        f = np.minimum(f, floor + (1 - floor) * np.clip((L - s) / length, 0, 1))
    return f


def satin_column(p, width, spacing=0.2, width_at=None, scale=1.0, wmin=0.6, wmax=4.0,
                 free0=False, free1=False, taper=False, closed=False, random=True):
    """satin along polyline p: needle points alternate left/right of the line,
    `spacing` mm apart along it (0.4 mm between stitches on the same side).
    random: follow --random-satin when it is on (randsatin.py); False keeps the
    satin even (applique cover)"""
    rnd = random and randsatin.active()
    q, s, L = _resample(p, spacing)
    if L < 0.5:
        return [np.asarray(p[-1], float)]
    if rnd and len(q) > 2:
        # uneven spacing: move the inner stitches along the line, keep the order
        sj = s.copy()
        sj[1:-1] += randsatin.spacing_shift(spacing, len(s) - 2)
        sj = np.maximum.accumulate(np.clip(sj, 0, L))
        q = _at(p, sj)
    nrm = _normals(q, 5)
    if width_at is not None:
        w = np.array([width_at(x, y) for x, y in q]) * scale
    else:
        w = np.full(len(q), float(width))
    w = np.clip(w, wmin, wmax)
    if len(w) > 9:   # smooth width changes
        k = np.ones(9) / 9
        w = np.convolve(np.pad(w, 9, mode='edge'), k, 'same')[9:-9]
    if taper and not closed:
        w = w * _taper(s, L, free0, free1)
    if rnd:
        # ragged edges: every stitch end a random distance outside or inside the edge
        w = w * randsatin.width_factors(w / 2)
    out = []
    for i in range(1, len(q) - (0 if closed else 1)):
        side = 1 if i % 2 else -1
        out.append(q[i] + nrm[i] * side * w[i] / 2)
    out.append(q[-1])
    if rnd:
        out = list(randsatin.split(out, start=q[0]))
    return out


# lettering satin (--line letter): the true width of every stroke
LETTER_MIN = 0.3       # thinnest satin, mm: hairlines of script fonts narrow to a fine line
LETTER_MAX = 6.5       # widest satin stitch, mm
LETTER_PULL = 0.15     # pull compensation, mm per side
LETTER_BOLD = 1.4      # letters whose typical stroke is wider than this, mm, are filled instead


def letter_satin(p, width_at, free0=False, free1=False):
    """satin column along the centre line p of a letter stroke, as wide as the stroke
    (width_at gives its thickness), so its edges are the letter's own edges. The centre
    line stops short of a free stroke end by half the stroke width: it is carried on
    straight to the real end. Stitches 0.4 mm apart on each side, smooth even edges."""
    p = np.asarray(p, float)
    if width_at is None or len(p) < 2:
        return list(p[1:])
    def extend(a, b):          # from b past a, by half the width at a
        d = a - b
        n = np.hypot(*d)
        if n < 1e-6:
            return None
        return a + d / n * max(0.0, width_at(*a) / 2 - 0.15)
    pts = list(p)
    k = min(len(p) - 1, 3)
    if free0:
        e = extend(p[0], p[k])
        if e is not None:
            pts.insert(0, e)
    if free1:
        e = extend(p[-1], p[-1 - k])
        if e is not None:
            pts.append(e)
    q = np.array(pts)
    # pull compensation on the wide strokes; hairlines stay fine (thick and thin of the font)
    # the satin narrows and swells with the stroke: thin parts thinner, the free ends of a stroke
    # come to a point (sharp tips, like a pen), wide parts get the pull compensation
    def w_at(x, y):
        w = width_at(x, y)
        return w * min(1.0, 0.6 + 0.4 * w / 1.2) + 2 * LETTER_PULL * min(1.0, max(0.0, w - 0.6) / 0.9)
    out = satin_column(q, 0, spacing=0.2, width_at=w_at, scale=1.0, wmin=LETTER_MIN, wmax=LETTER_MAX,
                       free0=free0, free1=free1, taper=True, random=False)
    if free1 and len(pts) > len(p):
        out.append(p[-1])           # back to where the route goes on
    return out


def stem(p, step=1.5, twist=0.18):
    """stem stitch: needle points q2, q1, q3, q2, q4, ... (forward 2 steps, back 1),
    forward ends offset to one side and back ends to the other; ends at p[-1]"""
    q, s, L = _resample(p, max(0.6, step / 2.0))
    n = len(q) - 1
    if n < 3:
        return list(np.asarray(p, float)[1:])
    nrm = _normals(q, 3)
    out = []
    for i in range(2, n + 1):
        out.append(q[i] + nrm[i] * twist)          # forward 2 half-steps
        if i < n:
            out.append(q[i - 1] - nrm[i - 1] * twist)  # back 1
    out.append(q[-1])
    return out


CHAIN_LENGTH = 1.7      # a chain loop is this many times its width long
CHAIN_OVERLAP = 0.25    # share of a loop covered by the start of the next one


def chain(p, width=1.0, stitch=0.7):
    """chain stitch along polyline p: oval loops `width` wide.  Each loop is
    sewn tail -> left side -> tip -> right side -> tail, then the right side is
    sewn again up to where the next loop starts (inside this loop, near its
    tip), so the loops hang together like a hand chain.  The last loop ends at
    its tip, which is p[-1].  Needle points without p[0]."""
    p = np.asarray(p, float)
    seg = np.hypot(*np.diff(p, axis=0).T)
    L = float(seg.sum())
    width = max(0.5, float(width))
    want = width * CHAIN_LENGTH
    if L < want * 0.6:
        return list(p[1:])
    adv = 1.0 - CHAIN_OVERLAP
    n = max(1, int(round((L / want - CHAIN_OVERLAP) / adv)))
    ll = L / (n * adv + CHAIN_OVERLAP)              # loop length that fits exactly
    a, b = ll / 2, width / 2
    # dense samples of the line with their normals, to place points by arc length
    q, s, _ = _resample(p, 0.1)
    nrm = _normals(q, 5)

    def pt(sc, th):
        sa = float(np.clip(sc + a * math.cos(th), 0, L))
        i = min(int(round(sa / L * (len(q) - 1))), len(q) - 1)
        return q[i] + nrm[i] * (b * math.sin(th))
    # points per half oval, so that stitches are about `stitch` long
    k = max(3, int(math.ceil(math.pi * (a + b) / 2 / stitch)))
    left = [math.pi - math.pi * j / k for j in range(1, k + 1)]        # tail -> tip over the left side
    right = [-math.pi * j / k for j in range(1, k + 1)]                # tip -> tail over the right side
    out = []
    for i in range(n):
        sc = a + i * ll * adv                       # centre of this loop
        out += [pt(sc, th) for th in left + right]
        last = i == n - 1
        # sew the right side again, tail -> next loop's start (tip for the last loop)
        stop = 0.0 if last else -math.pi / 4
        back = [th for th in reversed(right[:-1]) if th <= stop + 1e-9] + ([0.0] if last else [stop])
        out += [pt(sc, th) for th in back]
        if not last:
            out.append(pt(sc + ll * adv, math.pi))  # tail of the next loop
    out[-1] = p[-1]
    # drop zero-length stitches
    clean = []
    prev = p[0]
    for o in out:
        if math.hypot(*(o - prev)) > 0.05:
            clean.append(o); prev = o
    if not clean or math.hypot(*(clean[-1] - p[-1])) > 1e-6:
        clean.append(p[-1])
    return clean


def taper_satin(p, width=1.5, width_at=None, scale=1.0, free0=False, free1=False,
                spacing=TAPER_SPACING):
    """filigree satin along polyline p: dense satin that swells to `width` mm in the
    middle of the line and narrows towards its ends, to a sharp point at a free
    end (scroll, leaf tip) and to about half width where it meets other lines.
    width_at(x, y) * scale (the drawn line thickness, scaled so that the median
    line is 1.0) makes thicker drawn lines wider. Short stitches where the inside
    of a tight curve gets crowded. Needle points without p[0], ending at p[-1]."""
    p = np.asarray(p, float)
    # a sharp corner (a leaf tip drawn as one line) is a point of both columns
    # that meet there, like two strokes of a pen, not a fan of stitches around it
    cuts = _corners(p, TAPER_CORNER)
    if cuts:
        out, a = [], 0
        for k, b in enumerate(cuts + [len(p) - 1]):
            out += taper_satin(p[a:b + 1], width, width_at, scale,
                               free0 if a == 0 else True, free1 if b == len(p) - 1 else True, spacing)
            a = b
        return out
    q, s, L = _resample(p, spacing)
    if L < 0.5 or len(q) < 3:
        return list(p[1:])
    nrm = _normals(q, 5)
    if width_at is not None:
        rel = np.clip(np.array([width_at(x, y) for x, y in q]) * scale, 0.45, 1.3)
        if len(rel) > 11:   # smooth (skeleton junctions read too thick)
            rel = ndi_median(rel, 11)
            k = np.ones(7) / 7
            rel = np.convolve(np.pad(rel, 7, mode='edge'), k, 'same')[7:-7]
    else:
        rel = np.ones(len(q))
    # swelling: a ramp from each end; short lines are one leaf shape, long ones
    # keep their full width between the ramps
    ramp = min(max(3.0 * width, 4.0), L / 2)
    f = np.ones_like(s)
    for free, d in ((free0, s), (free1, L - s)):
        lo = TAPER_POINT if free else TAPER_JOIN
        t = np.clip(d / ramp, 0, 1)
        f = np.minimum(f, lo + (1 - lo) * np.sin(t * math.pi / 2) ** 0.7)
    w = np.clip(width * rel * f + TAPER_PULL * (f > 0.3), 0.15, TAPER_MAX)
    out = []
    last = {1: None, -1: None}
    short = {1: False, -1: False}
    for i in range(1, len(q) - 1):
        side = 1 if i % 2 else -1
        end = q[i] + nrm[i] * side * w[i] / 2
        prev = last[side]
        # short stitches: on the inside of a tight curve the stitch ends crowd
        # together; every other one there stops at 55 % of the width
        if prev is not None and w[i] > 0.8 and np.hypot(*(end - prev)) < 0.55 * 2 * spacing and not short[side]:
            end = q[i] + nrm[i] * side * w[i] / 2 * 0.55
            short[side] = True
        else:
            short[side] = False
            last[side] = end
        out.append(end)
    out.append(q[-1])
    return out


def _corners(p, max_turn_deg, near=0.4, min_piece=1.0):
    """indices of the points of polyline p where it turns by more than
    max_turn_deg degrees within `near` mm, at least min_piece mm from the ends
    and from each other"""
    if len(p) < 3:
        return []
    seg = np.hypot(*np.diff(p, axis=0).T)
    cl = np.concatenate([[0], np.cumsum(seg)])
    L = cl[-1]
    out = []
    for i in range(1, len(p) - 1):
        if cl[i] < min_piece or L - cl[i] < min_piece or (out and cl[i] - cl[out[-1]] < min_piece):
            continue
        a = np.searchsorted(cl, cl[i] - near)
        a = min(max(0, a), i - 1)
        b = min(np.searchsorted(cl, cl[i] + near), len(p) - 1)
        b = max(b, i + 1)
        u, v = p[i] - p[a], p[b] - p[i]
        nu, nv = np.hypot(*u), np.hypot(*v)
        if nu < 1e-9 or nv < 1e-9:
            continue
        turn = math.degrees(math.acos(max(-1.0, min(1.0, float(u @ v) / (nu * nv)))))
        if turn > max_turn_deg:
            if out and cl[i] - cl[out[-1]] < near * 2:
                continue
            out.append(i)
    return out


def ndi_median(w, k):
    from scipy.ndimage import median_filter
    return median_filter(w, size=k, mode='nearest')


def tip_pearl(tip, inward, d):
    """needle points (without `tip`) of a star-stitch pearl of diameter d just
    beyond the sharp point `tip` of a line, starting and ending at the tip;
    inward = a point further along the line (the pearl goes the other way)"""
    from shapely.geometry import Point
    tip = np.asarray(tip, float)
    t = tip - np.asarray(inward, float)
    n = np.hypot(*t)
    if n < 1e-9:
        return []
    c = tip + t / n * (d / 2 + 0.1)
    seq = pearl(Point(*c).buffer(d / 2, quad_segs=16), tip, inset=0.1)
    return [np.asarray(q, float) for q in seq]


TIP_PEARL_MIN_LINE = 5.0   # mm: only lines at least this long get a pearl at their free end


def decorate(p, style, width=1.5, step=1.5, width_at=None, width_scale=1.0,
             free0=False, free1=False, tip_pearl_d=0.0):
    """needle points (without p[0]) for one traversal of line piece p"""
    p = np.asarray(p, float)
    if tip_pearl_d > 0 and style == 'taper' and (free0 or free1) and len(p) >= 2:
        L = float(np.sum(np.hypot(*np.diff(p, axis=0).T)))
        if L >= TIP_PEARL_MIN_LINE:
            k = min(len(p) - 1, max(1, int(len(p) * 0.15)))
            head = tip_pearl(p[0], p[k], tip_pearl_d) if free0 else []
            body = decorate(p, style, width, step, width_at, width_scale, free0, free1)
            tail = tip_pearl(p[-1], p[-1 - k], tip_pearl_d) if free1 else []
            return head + body + tail
    if len(p) < 2 or style == 'run':
        return list(p[1:])
    L = float(np.sum(np.hypot(*np.diff(p, axis=0).T)))
    if L < 0.6:
        return list(p[1:])
    if style == 'triple':
        out = []
        for a, b in zip(p[:-1], p[1:]):
            out += [b, a, b]
        return out
    if style == 'stem':
        return stem(p, step)
    if style == 'chain':
        return chain(p, width)
    if style == 'satin':
        return satin_column(p, width, free0=free0, free1=free1, taper=True)
    if style == 'satin-var':
        return satin_column(p, width, width_at=width_at, scale=width_scale, wmin=0.5,
                            wmax=max(width * 1.8, 1.0), free0=free0, free1=free1, taper=True)
    if style == 'letter':
        return letter_satin(p, width_at, free0=free0, free1=free1)
    if style == 'taper':
        return taper_satin(p, width=width, width_at=width_at, scale=width_scale, free0=free0, free1=free1)
    if style == 'filigree':
        return satin_column(p, width * FILIGREE_SCALE, spacing=0.45, width_at=width_at,
                            scale=width_scale, wmin=0.8, wmax=max(width * FILIGREE_SCALE * 1.5, 1.5),
                            free0=free0, free1=free1, taper=True)
    q, s, L = _resample(p, step / 2.0 if style == 'zigzag' else step)
    nrm = _normals(q, 3)
    out = []
    if style == 'zigzag':
        for i in range(1, len(q) - 1):
            side = 1 if i % 2 else -1
            out.append(q[i] + nrm[i] * side * width / 2)
        out.append(q[-1])
        return out
    if style == 'blanket':
        for i in range(1, len(q)):
            out.append(q[i])
            if i < len(q) - 1:
                out += [q[i] + nrm[i] * width, q[i]]
        return out
    if style == 'feather':
        for i in range(1, len(q)):
            out.append(q[i])
            if i < len(q) - 1:
                side = 1 if i % 2 else -1
                tang = q[min(i + 1, len(q) - 1)] - q[i]
                tang = tang / (np.hypot(*tang) or 1)
                tip = q[i] + nrm[i] * side * width / 2 + tang * step * 0.6
                out += [tip, q[i]]
        return out
    if style == 'wave':
        q, s, L = _resample(p, 0.9)
        nrm = _normals(q, 5)
        lam = max(step * 2, 2.0)
        n_waves = max(1, round(L / lam))
        amp = width / 2 * np.sin(2 * math.pi * n_waves * s / L)   # zero at both ends
        pts = q + nrm * amp[:, None]
        return list(pts[1:])
    raise ValueError('unknown line style ' + style)


# ----------------------------------------------------------------------------
# pearls: small solid dots sewn as a star (chords through the centre), like
# the "pearls" of hand-digitised filigree designs, instead of an outline ring
# ----------------------------------------------------------------------------
def pearl_ok(poly, max_d):
    """True if a shapely polygon is a small, compact dot worth a star"""
    if poly is None or poly.is_empty or max_d <= 0 or poly.geom_type != 'Polygon':
        return False
    if len(poly.interiors):
        return False
    d = 2 * math.sqrt(poly.area / math.pi)
    return d <= max_d and poly.area >= 0.85 * poly.convex_hull.area * (0.85 if d < 2.5 else 1.0)


def pearl(poly, entry, inset=0.2, spacing=0.6):
    """needle points (without `entry`) for a star-stitch pearl filling the
    small polygon: points on the edge, joined by chords that pass close to
    the centre (star polygon {N/k}, N odd, k = (N-1)/2), two rounds for bigger dots.
    Starts and ends at `entry` (a point on the dot's outline)."""
    from shapely.geometry import LineString, Point
    c = poly.centroid
    if not poly.contains(c):
        c = poly.representative_point()
    cx, cy = c.x, c.y
    d = 2 * math.sqrt(poly.area / math.pi)
    # odd number of edge points, step (n-1)/2: every chord passes within
    # r*sin(pi/2n) of the centre, so the middle of the pearl is covered
    n = int(np.clip(round(math.pi * d / spacing), 7, 17))
    n += 1 - n % 2
    k = (n - 1) // 2
    rounds = 2 if d >= 2.0 else 1
    far = 10 * d + 5
    ext = poly.exterior

    def ring(off):
        pts = []
        for i in range(n):
            a = 2 * math.pi * (i + off) / n
            ray = LineString([(cx, cy), (cx + far * math.cos(a), cy + far * math.sin(a))])
            hit = ray.intersection(ext)
            ds = [Point(cx, cy).distance(g) for g in getattr(hit, 'geoms', [hit]) if not g.is_empty]
            r = (min(ds) if ds else d / 2) - inset
            r = max(r, 0.3)
            pts.append(np.array([cx + r * math.cos(a), cy + r * math.sin(a)]))
        return pts
    entry = np.asarray(entry, float)
    out = []
    cur = entry
    for rd in range(rounds):
        pts = ring(0.5 * rd)
        j = int(np.argmin([math.hypot(*(p - cur)) for p in pts]))
        for _ in range(n + 1):
            out.append(pts[j]); j = (j + k) % n
        cur = out[-1]
    out.append(entry)
    return out
