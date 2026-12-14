"""
botanical.py - Botanical Sketch (--mode botanical, style botanical-sketch): an airy botanical
drawing in thread. The colours are light hatching that follows the form of each part, dense only
in the shadows. The lines are one thin running stitch in a darker shade of the colour they lie on,
not one black outline.

Unlike the Sketch styles (sketchprep.py --clean-svg), nothing of the drawing is merged or closed:

  * every shape of the fills layer keeps its own geometry and the painting order of the SVG (a
    later shape covers an earlier one), so two petals of one colour stay two petals, each hatched
    in its own direction; no closing or opening, holes stay;
  * the many shades of the SVG are not thrown away: they become the tone map (light parts sparse
    rows, shadows dense rows, deep shadows cross-hatched). A PNG of the same picture
    (--bs-tone) gives a finer tone map;
  * the shades map onto a few threads (her six rose threads by default, or --bs-threads auto) by
    colour family, so the tone is made by density, not by more threads.

Fill. The colour areas are split into forms: the pixels of one colour family between the lines of
the drawing (a leaf, a petal, a step); crumbs join the form next to them. Each form:
  width (distance transform)  < 1 mm: a running stitch along its middle;
                              1-2 mm: sparse rows only; 2-5 mm: one layer of rows;
                              > 5 mm: rows with the density of the tone, cross-hatched in deep shadow.
  density: the tone is measured against each thread's own range; light parts rows --bs-light mm
  apart, half-tones --bs-mid, shadows --bs-dark, the deepest shadows a second layer at
  --bs-cross-angle to the first. The lightest --bs-open of every form (its side towards the light,
  upper left) stays open fabric, never its shadows. Rows of all densities lie on one grid (light =
  every third row, mid = every other row of the dark spacing), so a row runs on through a change of
  tone; a small form still gets three rows across.
  direction: leaves (green forms, long) hatched at 45 degrees to their middle vein, mirrored on
  either side (a chevron); petals fanned out from the flower's centre (a wide flower part holding the
  centre in 30 degree sectors); other forms along their own long axis (PCA), big ones split into
  pieces by their distance field (watershed), each piece along its own axis.
  travel between rows hides under the lines sewn later; across open fabric it may show 3 mm at most.
Lines: the outlines layer (and the < 1 mm parts) as one running stitch, the stitch length taken
from the curve (2.5 mm on straight lines down to 0.6 mm in tight bends, the thread never more than
--tol from the line); simplified to --simplify mm and smoothed with a centripetal Catmull-Rom
curve that passes through the points (sharp leaf tips stay sharp); short side spurs dropped,
gaps of the drawing kept (bridges only up to --bridge; longer ones only along other lines, crossing at
most 1.5 mm off them). Lines are traced at 20 px/mm, ink spots wider than 1.2 mm by their contour (a
leaf keeps its shape). Each piece of line takes the next darker
thread of the colour family it lies on (local outline colour), sewn right after that thread's
hatching: no extra thread. Line ink on bare fabric takes the darkest neutral thread.

--max-trims: when over it, the conversion is made again with bridges up to 3 mm, short strokes on
their own dropped and tiny lone patches of rows left out (never a bigger patch: a flower is not
dropped for a trim).

    py svg2pes.py rose.svg --style botanical-sketch [--bs-tone rose.png]
"""
import argparse
import math
import os

import numpy as np
import pyembroidery as pe
from scipy import ndimage as ndi

import common
import handfill
import outlines
import pesio
import raster

PPMM = 10.0                               # px per mm
ROSE_THREADS = '#873D46,#C87679,#DDA6A0,#62694D,#A5A88A,#948271'
THREAD_NAMES = {'#873D46': 'Burgundy', '#C87679': 'Antique Rose', '#DDA6A0': 'Powder Pink',
                '#62694D': 'Dark Olive', '#A5A88A': 'Pale Sage', '#948271': 'Warm Taupe'}
PAPER_L = 96.0                            # lightness of the fabric / paper
WHITE_L, WHITE_C = 92.0, 10.0             # SVG shapes this light and grey are paper: never sewn
ROW_W = 0.35                              # mm: how much fabric one row of thread covers
# tone classes by coverage (share of the fabric the thread must cover to give the SVG's tone)
# tone classes by the tone relative to the thread's own darkest tenth (1.0)
REL_LIGHT, REL_MID, REL_DARK, REL_DEEP = 0.12, 0.45, 0.75, 1.0
TONE_BLUR = 0.7                           # mm: the tone map is blurred this much within a thread
CALM = 0.6                                # mm: tone zones smaller than this take the zone around them
LIGHT_BIAS = 0.12                         # how much the side of a form away from the light counts as darker
MIN_ROWS = 3.0                            # rows across a form at least (small leaves get closer rows)
SEG_MIN = 2.0                             # mm2: smaller crumbs join the part next to them
NEUTRAL_C = 12.0                          # chroma under this: a neutral (grey, taupe) thread
FAMILY_HUE = 40.0                         # degrees of hue: threads closer than this are one family
LEAF_ELONG = 1.6                          # leaves at least this long / wide get the chevron
SHAPE_ELONG = 1.35                        # other parts at least this long / wide follow their axis
ANGLE_STEP = 15.0                         # directions rounded to this (parts sharing one are hatched together)
FAN_MIN = 6.0                             # mm: a flower part this wide that holds the centre is split in fan sectors
FAN_SECTOR = 30.0                         # degrees of the fan sectors of a flower
CHUNK_MM = 6.0                            # big parts split into pieces about this wide
LINE_PPMM = 20.0                          # px per mm the lines are traced at
LINE_BLOB = 1.2                           # mm: ink spots wider than this are sewn as their outline
LINE_REACH = 1.0                          # mm: a line takes the colour of the area within this distance
LINE_SMOOTH = 0.3                         # mm: pixel steps of the traced centre line smoothed out first
LINE_SPUR = 0.8                           # mm: side spurs shorter than this are dropped

DEBUG = {}                                # the maps of the last build (tests, tuning)

OPTION_DESTS = ('bs_threads', 'bs_tone', 'bs_light', 'bs_mid', 'bs_dark', 'bs_cross_angle', 'bs_thin',
                'bs_open', 'bs_outline')


def add_arguments(ap):
    g = ap.add_argument_group('botanical sketch (--mode botanical)')
    g.add_argument('--bs-threads', default=ROSE_THREADS,
                   help='--mode botanical: the threads, comma separated #rrggbb (default the six rose threads: '
                        'Burgundy, Antique Rose, Powder Pink, Dark Olive, Pale Sage, Warm Taupe), or auto = '
                        '--colors threads picked from the drawing')
    g.add_argument('--bs-tone', default=None,
                   help='--mode botanical: the original picture (PNG/JPG, the same picture the SVG was traced '
                        'from) as the tone map: light and shadow from it instead of from the SVG shades')
    g.add_argument('--bs-light', type=float, default=1.8, help='--mode botanical: rows in light parts, mm (default 1.8)')
    g.add_argument('--bs-mid', type=float, default=1.2, help='--mode botanical: rows in half-tones, mm (default 1.2)')
    g.add_argument('--bs-dark', type=float, default=0.6,
                   help='--mode botanical: rows in shadows, mm; light and half-tone rows are every n-th row of '
                        'these (default 0.6)')
    g.add_argument('--bs-cross-angle', type=float, default=75.0,
                   help='--mode botanical: deep shadows get a second layer of rows at this angle to the first '
                        '(default 75)')
    g.add_argument('--bs-thin', type=float, default=1.0,
                   help='--mode botanical: parts narrower than this, mm, are one running stitch (default 1.0)')
    g.add_argument('--bs-open', type=float, default=0.45,
                   help='--mode botanical: at least this share of the colour area stays open fabric, the '
                        'lightest parts first; never the shadows, so the open share of the whole area is lower (default 0.45)')
    g.add_argument('--bs-outline', choices=['local', 'one'], default='local',
                   help='--mode botanical: local = every line in the next darker thread of the colour it lies '
                        'on; one = all lines in --outline-color (default local)')
    return ap


# ----------------------------------------------------------------------------
# 1. the drawing: every shape on its own
# ----------------------------------------------------------------------------
def _fill_tile(polys, ox, oy, s, w, h):
    """non-zero fill of one shape, only over its bounding box: (y slice, x slice, bool tile) or None"""
    import cv2
    q = [(p - (ox, oy)) * s for p in polys]
    allq = np.vstack(q)
    bx0, by0 = np.floor(allq.min(0)).astype(int); bx1, by1 = np.ceil(allq.max(0)).astype(int) + 1
    bx0, by0 = max(bx0, 0), max(by0, 0); bx1, by1 = min(bx1, w), min(by1, h)
    if bx1 <= bx0 or by1 <= by0:
        return None
    acc = np.zeros((by1 - by0, bx1 - bx0), np.int16)
    for p in q:
        area = 0.5 * np.sum(p[:-1, 0] * p[1:, 1] - p[1:, 0] * p[:-1, 1])
        if abs(area) < 1e-9:
            continue
        tile = np.zeros(acc.shape, np.uint8)
        pts = np.round((p - (bx0, by0)) * 16).astype(np.int32)
        cv2.fillPoly(tile, [pts], 1, lineType=cv2.LINE_8, shift=4)
        acc += np.int16(1 if area > 0 else -1) * tile
    return slice(by0, by1), slice(bx0, bx1), acc != 0


def shape_map(groups, ox, oy, s, w, h):
    """index of the SVG shape seen at every pixel (-1 none), painting order kept: later shapes
    cover earlier ones, each keeps its own outline (nothing merged by colour)"""
    obj = np.full((h, w), -1, np.int32)
    for i, (_, polys) in enumerate(groups):
        t = _fill_tile(polys, ox, oy, s, w, h)
        if t is not None:
            ys, xs, m = t
            obj[ys, xs][m] = i
    return obj


def _rgb(c):
    return common.parse_hex(c) if isinstance(c, str) else tuple(int(v) for v in c)


def _hue(lab):
    return math.degrees(math.atan2(lab[2], lab[1])) % 360.0


def parse_threads(spec):
    """'#a,#b,...' -> [rgb]; 'auto' -> None"""
    if spec is None or str(spec).strip().lower() == 'auto':
        return None
    out = []
    for t in str(spec).replace(';', ',').split(','):
        t = t.strip()
        if t:
            out.append(common.parse_hex(t if t.startswith('#') else '#' + t))
    if not out:
        raise SystemExit('--bs-threads: give #rrggbb colours or auto')
    return out


def match_threads(src_lab, thr_lab):
    """thread index for every SVG colour: by colour family first, lightness counts little (the tone
    is made by the density of the rows, not by the thread); grey shades take the neutral thread"""
    thr_c = np.hypot(thr_lab[:, 1], thr_lab[:, 2])
    out = []
    for lab in src_lab:
        d = 0.1 * (thr_lab[:, 0] - lab[0]) ** 2 + (thr_lab[:, 1] - lab[1]) ** 2 + (thr_lab[:, 2] - lab[2]) ** 2
        if math.hypot(lab[1], lab[2]) < 8.0 and (thr_c < NEUTRAL_C).any():
            d = np.where(thr_c < NEUTRAL_C, d, np.inf)
        best = int(np.argmin(d))
        # then the shade: of the threads of that family, the one nearest in lightness (a deep red
        # rose takes Burgundy, a pale one Powder Pink)
        fam_ = families(thr_lab)
        same = [j for j in range(len(thr_lab)) if fam_[j] == fam_[best]]
        out.append(min(same, key=lambda j: abs(thr_lab[j][0] - lab[0])))
    return np.array(out, int)


def families(thr_lab):
    """family id per thread: chromatic threads of a close hue are one family, neutrals another"""
    n = len(thr_lab)
    fam = list(range(n))
    c = np.hypot(thr_lab[:, 1], thr_lab[:, 2])
    for i in range(n):
        for j in range(i):
            same = (c[i] < NEUTRAL_C and c[j] < NEUTRAL_C) or (
                c[i] >= NEUTRAL_C and c[j] >= NEUTRAL_C
                and abs((_hue(thr_lab[i]) - _hue(thr_lab[j]) + 180) % 360 - 180) < FAMILY_HUE)
            if same:
                fam[i] = fam[j]
                break
    return fam


def darker_map(thr_lab):
    """line thread for every thread: the next darker thread of its family (itself when it is the
    darkest)"""
    fam = families(thr_lab)
    out = []
    for i in range(len(thr_lab)):
        cand = [j for j in range(len(thr_lab)) if fam[j] == fam[i] and thr_lab[j][0] < thr_lab[i][0] - 5.0]
        out.append(max(cand, key=lambda j: thr_lab[j][0]) if cand else i)
    return out


# ----------------------------------------------------------------------------
# 2. tone
# ----------------------------------------------------------------------------
def tone_from_png(path, vb, ox, oy, s, shape):
    """lightness L* (0..100) of the picture at every pixel of the frame, or None when the picture
    does not fit the SVG (other proportions)"""
    from PIL import Image
    im = np.asarray(Image.open(path).convert('RGB'), float)
    ph, pw = im.shape[:2]
    if vb is None:
        return None
    vx, vy, vw, vh = vb
    if abs(pw / ph - vw / vh) > 0.02:
        return None
    L = common.rgb_to_lab(im.reshape(-1, 3)).reshape(ph, pw, 3)[:, :, 0]
    L = ndi.gaussian_filter(L, 0.8)
    h, w = shape
    yy, xx = np.mgrid[0:h, 0:w]
    X = ox + (xx + 0.5) / s
    Y = oy + (yy + 0.5) / s
    px = (X - vx) * pw / vw - 0.5
    py = (Y - vy) * ph / vh - 0.5
    return ndi.map_coordinates(L, [py, px], order=1, mode='nearest')


def tone_classes(cover, thr, open_share, seg_w, thin, depth=None, seg=None):
    """row class per pixel: 0 open, 3 light, 2 mid, 1 dark, and the deep-shadow flag.
    The tone is measured against each thread's own range (the darkest tenth of a thread's area is
    "full"), so a light thread still shows its light and dark parts; then within every form (a
    leaf, a petal) its lightest open_share stays open fabric - never its shadows - so each form
    keeps a highlight and no form disappears.
    depth: where each pixel lies in its form, -1 (towards the light, upper left) .. 1 (away from it):
    in one flat SVG shade the lit side of a form opens first and the rows gather on its shadow side,
    which gives it volume.
    Returns (classes, deep, {thread: tone scale})"""
    cls = np.zeros(cover.shape, np.int8)
    deep = np.zeros(cover.shape, bool)
    rel = np.zeros(cover.shape, np.float32)
    scales = {}
    for t in np.unique(thr[thr >= 0]):
        m = (thr == t) & (seg_w >= thin)
        if not m.any():
            continue
        sc = max(float(np.quantile(cover[m], 0.9)), 0.3)
        rel[m] = np.minimum(cover[m] / sc, 1.2)
        scales[int(t)] = round(sc, 3)
    inside = seg_w >= thin
    cls[inside & (rel >= REL_LIGHT)] = 3
    cls[inside & (rel >= REL_MID)] = 2
    cls[inside & (rel >= REL_DARK)] = 1
    deep = inside & (rel >= REL_DEEP) & (seg_w > 5.0)
    if seg is not None and open_share > 0:
        key = rel + (LIGHT_BIAS * depth if depth is not None else 0)
        ok = inside & (seg > 0) & (cls >= 2)       # light and half-tone pixels (shadows stay)
        ids = seg[ok]
        if len(ids):
            # the lightest open_share of every form, by rank inside the form
            order = np.lexsort((key[ok], ids))
            sid = ids[order]
            start = np.r_[0, np.flatnonzero(np.diff(sid)) + 1]
            cnt = np.diff(np.r_[start, len(sid)])
            rank = np.arange(len(sid)) - np.repeat(start, cnt)
            frac = rank / np.repeat(cnt, cnt)
            open_px = np.zeros(len(sid), bool)
            open_px[order] = (frac < open_share)
            sub = cls[ok]
            sub[open_px] = 0
            cls[ok] = sub
    # 1-2 mm forms: sparse rows only; 2-5 mm: one layer, no cross-hatching
    narrow = (seg_w > 0) & (seg_w < 2.0)
    cls[narrow & (cls > 0)] = 3
    return cls, deep, scales


def _calm(cls, thr, r):
    """the most common row class within r pixels, within each thread (no specks of another
    density: a row would break up)"""
    if r < 1:
        return cls
    size = 2 * r + 1
    out = cls.copy()
    for t in np.unique(thr[thr >= 0]):
        mt = thr == t
        best = np.full(cls.shape, -1.0)
        for c in range(4):
            cnt = ndi.uniform_filter(((cls == c) & mt).astype(np.float32), size)
            take = mt & (cnt > best)
            out[take] = c; best[take] = cnt[take]
    return out


# ----------------------------------------------------------------------------
# 3. parts and their directions
# ----------------------------------------------------------------------------
def _pca(ys, xs):
    """(centre (x, y), unit long axis (x, y), elongation)"""
    P = np.vstack([xs, ys]).astype(float)
    c = P.mean(1)
    cov = np.cov(P) + 1e-9 * np.eye(2)
    ev, vec = np.linalg.eigh(cov)
    return c, vec[:, 1], math.sqrt(ev[1] / max(ev[0], 1e-9))


def _deg(v):
    a = math.degrees(math.atan2(v[1], v[0]))
    return (a + 90.0) % 180.0 - 90.0


def _q(a):
    a = round(a / ANGLE_STEP) * ANGLE_STEP
    return (a + 90.0) % 180.0 - 90.0


def parts_and_angles(seg, seg_thr, seg_w, fam_of_thr, green_fams, red_fams, ppmm):
    """split the parts into hatching pieces, each with its row direction: returns (piece image, {piece:
    angle}, {piece: kind}) - kind leaf / petal / axis / round"""
    from skimage.segmentation import watershed
    from skimage.feature import peak_local_max
    piece = np.zeros(seg.shape, np.int32)
    angle, kind = {}, {}
    nxt = [1]

    def add(mask_full, a, k):
        piece[mask_full] = nxt[0]
        angle[nxt[0]] = _q(a); kind[nxt[0]] = k
        nxt[0] += 1

    # flowers: the red / pink parts that touch, each with its centre
    red = np.isin(seg_thr[seg], [t for t, f in enumerate(fam_of_thr) if f in red_fams]) & (seg > 0)
    fl, nfl = ndi.label(ndi.binary_dilation(red, iterations=int(round(0.5 * ppmm))))
    centres = ndi.center_of_mass(red, fl, np.arange(1, nfl + 1)) if nfl else []
    for i, sl in enumerate(ndi.find_objects(seg), 1):
        if sl is None or seg_w[i] <= 0:
            continue
        m = seg[sl] == i
        ys, xs = np.nonzero(m)
        if len(xs) < 4:
            continue
        full = np.zeros(seg.shape, bool)
        full[sl] = m
        fam = fam_of_thr[seg_thr[i]]
        c, ax, el = _pca(ys + sl[0].start, xs + sl[1].start)
        if fam in green_fams and el >= LEAF_ELONG and seg_w[i] >= 2.0:
            # leaf: rows at 45 degrees to the middle vein, mirrored on each side of it
            nrm = np.array([-ax[1], ax[0]])
            side = ((xs + sl[1].start - c[0]) * nrm[0] + (ys + sl[0].start - c[1]) * nrm[1]) >= 0
            a0 = _deg(ax)
            for sd, sign in ((side, 1.0), (~side, -1.0)):
                if sd.any():
                    mm = np.zeros(seg.shape, bool)
                    mm[ys[sd] + sl[0].start, xs[sd] + sl[1].start] = True
                    add(mm, a0 + sign * 45.0, 'leaf')
            continue
        if fam in red_fams and nfl:
            # petal: fanned out from the flower centre, wide petals in sectors
            f = fl[ys[0] + sl[0].start, xs[0] + sl[1].start]
            cy, cx = centres[f - 1] if f > 0 else (c[1], c[0])
            ang = np.degrees(np.arctan2(ys + sl[0].start - cy, xs + sl[1].start - cx))
            if seg_w[i] >= FAN_MIN and math.hypot(c[0] - cx, c[1] - cy) < 1e-6 + 0.5 * math.sqrt(len(xs)):
                sec = np.floor((ang + 180.0) / FAN_SECTOR).astype(int)
            else:
                sec = np.zeros(len(xs), int)
            for k in np.unique(sec):
                sel = sec == k
                mm = np.zeros(seg.shape, bool)
                mm[ys[sel] + sl[0].start, xs[sel] + sl[1].start] = True
                my, mx = (ys[sel] + sl[0].start).mean(), (xs[sel] + sl[1].start).mean()
                if math.hypot(mx - cx, my - cy) < 0.6 * ppmm:
                    a = _deg(ax) if el >= SHAPE_ELONG else 45.0
                else:
                    a = math.degrees(math.atan2(my - cy, mx - cx))
                add(mm, a, 'petal')
            continue
        if seg_w[i] > 5.0 and len(xs) > (2 * CHUNK_MM * ppmm) ** 2:
            # big part: pieces by its distance field, each along its own axis
            dt = ndi.distance_transform_edt(np.pad(m, 1))[1:-1, 1:-1]
            pk = peak_local_max(dt, min_distance=int(CHUNK_MM / 2 * ppmm), labels=m.astype(int), exclude_border=False)
            if len(pk) > 1:
                mk = np.zeros(m.shape, np.int32)
                mk[tuple(pk.T)] = np.arange(1, len(pk) + 1)
                ws = watershed(-dt, mk, mask=m)
                for k in range(1, len(pk) + 1):
                    sel = ws == k
                    if not sel.any():
                        continue
                    yy, xx = np.nonzero(sel)
                    _, ax2, el2 = _pca(yy, xx)
                    mm = np.zeros(seg.shape, bool)
                    mm[sl] = sel
                    add(mm, _deg(ax2) if el2 >= SHAPE_ELONG else _deg(ax), 'axis')
                continue
        add(full, _deg(ax) if el >= SHAPE_ELONG else 45.0, 'axis' if el >= SHAPE_ELONG else 'round')
    return piece, angle, kind


# ----------------------------------------------------------------------------
# 4. lines
# ----------------------------------------------------------------------------
catmull_rom = outlines.catmull_rom



def line_graph(mask, ppmm, spur, min_piece, simplify):
    """centre lines of a line mask as a graph in mm, edges simplified and smoothed (Catmull-Rom)"""
    import networkx as nx
    skel, loops, _, _ = outlines.centerline(mask, ppmm, LINE_BLOB, 0.3)
    G = outlines.skeleton_graph(skel)
    for c, lab in loops:
        n0 = tuple(c[0])
        G.add_edge(n0, n0, pts=c, blob=None)
    G = outlines.clean_graph(G, ppmm, spur, min_piece, 0.3)
    G2 = nx.MultiGraph()
    mp = {n: (n[1] / ppmm, n[0] / ppmm) for n in G.nodes}
    for n in G.nodes:
        G2.add_node(mp[n])
    for u, v, d in G.edges(data=True):
        p = d['pts'][:, ::-1] / ppmm
        if np.hypot(*(p[0] - mp[u])) > np.hypot(*(p[-1] - mp[u])):
            p = p[::-1]
        p = p.copy(); p[0] = mp[u]; p[-1] = mp[v]
        # pixel steps out first (a light Gaussian), then simplify, then the smooth curve through it
        q = outlines.smooth(p, LINE_SMOOTH * ppmm)
        q[0] = p[0]; q[-1] = p[-1]
        q = outlines.rdp(q, simplify)
        q = catmull_rom(q)
        q[0] = p[0]; q[-1] = p[-1]
        G2.add_edge(mp[u], mp[v], pts=q)
    return G2


HIDDEN_BRIDGE = 15.0      # mm: longest bridge, only along other lines of the drawing
FILL_ALONE = 6.0           # mm: rows left on their own with less thread than this are not sewn
FILL_ALONE_MAX = 1.5       # the trim budget never drops bigger lone patches of colour than FILL_ALONE x this
LINE_GAP = 1.5            # mm of a bridge off the lines (over a colour area) at most
LINE_ALONE = 3.0          # mm: a stroke left on its own shorter than this is not sewn (a trim for a speck)


def line_runs(G, args, start, hide=None):
    """route a line graph: runs of (x, y, kind) points, one per piece (pieces = trims). Bridges up
    to --bridge are sewn; longer ones (up to HIDDEN_BRIDGE) only where hide() finds them a path
    under a line sewn later"""
    import networkx as nx
    G = nx.MultiGraph(G)
    if hide is not None:
        n0 = nx.number_connected_components(G)
        nbr, comps = outlines.add_bridges(G, max(args.bridge, HIDDEN_BRIDGE), 1.0, cut_min=args.bridge, hide=hide)
        DEBUG.setdefault('bridging', []).append((n0, len(comps)))
    else:
        nbr, comps = outlines.add_bridges(G, args.bridge, 1.0)
    # a stroke still on its own after bridging, shorter than LINE_ALONE, costs a trim for a speck
    keep = []
    for c in comps:
        L = sum(outlines.edge_len(d['pts']) for _, _, d in G.subgraph(c).edges(data=True))
        if L >= LINE_ALONE * getattr(args, '_alone', 1.0) or len(comps) == 1:
            keep.append(c)
        else:
            G.remove_nodes_from(c)
    comps = keep
    for u, v, k, d in G.edges(keys=True, data=True):
        d['spts'] = outlines.stitches_for(d['pts'], args.stitch, args.min_stitch, args.tol, 40)
    for i, (u, v, k, d) in enumerate(G.edges(keys=True, data=True)):
        d['eid'] = i
    runs = outlines.route(G, comps, start, 1)
    out = []
    for segs in runs:
        pts = [segs[0]['p'][0]]; kinds = []
        for sg in segs:
            for q in sg['p'][1:]:
                pts.append(q); kinds.append('bridge' if sg['bridge'] else ('dup' if sg['dup'] else 'run'))
        if len(pts) < 2:
            continue
        P, K = outlines.merge_short(np.array(pts), kinds, args.min_drop, args.stitch, args.tol + 0.05)
        out.append([(float(P[0][0]), float(P[0][1]), 'start')]
                   + [(float(q[0]), float(q[1]), k) for q, k in zip(P[1:], K)])
    return out, nbr


# ----------------------------------------------------------------------------
# 5. build
# ----------------------------------------------------------------------------
def _chain(runs, area, tcost, ppmm, start, fill_alone=None):
    """one thread's runs in nearest order, joined by hidden travel where it can hide"""
    fill_alone = FILL_ALONE if fill_alone is None else fill_alone
    runs = [r for r in runs if len(r) >= 2]
    if not runs:
        return []
    runs = handfill.order_runs(runs, start)
    out = [runs[0]]
    links = {}            # handfill._link cache: area and tcost stay the same here
    for r in runs[1:]:
        a = out[-1][-1][:2]; b = r[0][:2]
        link = None
        if math.hypot(b[0] - a[0], b[1] - a[1]) < 30.0:
            link = handfill._link(a, b, area, tcost, ppmm, links)
        if link is None:
            out.append(r)
        else:
            out[-1] = out[-1] + [(x, y, 'travel') for x, y in link[1:-1]] + [(b[0], b[1], 'travel')] + r[1:]
    if len(out) > 1:
        # a patch of rows left on its own with less than FILL_ALONE mm of thread: a trim for a speck
        def sewn(r):
            return sum(math.hypot(q[0] - p[0], q[1] - p[1]) for p, q in zip(r[:-1], r[1:]) if q[2] == 'run')
        big = [r for r in out if sewn(r) >= fill_alone]
        out = big or out[:1]
    return out


def build(args):
    """returns pat, stitch_pts, thread_idx, stats, sewn mask, rgb"""
    import time
    t_start = time.time()
    ppmm = PPMM
    svg = args.input
    groups = handfill.fill_groups(svg, args.fills_layer)
    try:
        opolys, vb = raster.outline_polygons(svg, args.layer)
    except SystemExit:
        opolys, vb = [], None
    if vb is None:
        _, vb = _viewbox(svg)
    bbox = getattr(args, 'bbox', None)
    if bbox is None:
        allp = np.vstack([p for _, ps in groups for p in ps] + list(opolys))
        bbox = (*allp.min(0), *allp.max(0))
    x0, y0, x1, y1 = bbox
    scale = args.size / max(x1 - x0, y1 - y0)
    raster.FRAME.last = ((x0 + x1) / 2, (y0 + y1) / 2, scale)
    pad = 1.0 / scale
    s = scale * ppmm
    w = int(round((x1 - x0 + 2 * pad) * s)); h = int(round((y1 - y0 + 2 * pad) * s))
    ox, oy = x0 - pad, y0 - pad
    w_mm, h_mm = (x1 - x0) * scale, (y1 - y0) * scale

    obj = shape_map(groups, ox, oy, s, w, h)
    ink = raster.fill_nonzero(opolys, ox, oy, s, w, h) if opolys else np.zeros((h, w), bool)
    src_rgb = np.array([_rgb(c) for c, _ in groups], float)
    src_lab = common.rgb_to_lab(src_rgb)
    paper = (src_lab[:, 0] > WHITE_L) & (np.hypot(src_lab[:, 1], src_lab[:, 2]) < WHITE_C)

    # threads
    thr_rgb = parse_threads(getattr(args, 'bs_threads', ROSE_THREADS))
    if handfill.PICKED:                  # the user's own thread colours (--pick-colors) win
        thr_rgb = list(handfill.PICKED)
    if thr_rgb is None:
        keep = ~paper
        areas = np.bincount(obj[obj >= 0], minlength=len(groups)).astype(float)
        idx, pal = handfill.reduce_palette(src_rgb[keep], np.maximum(areas[keep], 1.0), max(1, int(args.colors or 6)),
                                           args.seed)
        thr_rgb = [tuple(int(v) for v in c) for c in pal]
    thr_rgb = [tuple(int(v) for v in c) for c in thr_rgb]
    thr_lab = common.rgb_to_lab(np.array(thr_rgb, float))
    src_thr = match_threads(src_lab, thr_lab)
    src_thr[paper] = -1
    fam = families(thr_lab)
    hue = [_hue(l) for l in thr_lab]
    chroma = np.hypot(thr_lab[:, 1], thr_lab[:, 2])
    green_fams = {fam[t] for t in range(len(thr_rgb)) if chroma[t] >= NEUTRAL_C and 80 <= hue[t] <= 200}
    red_fams = {fam[t] for t in range(len(thr_rgb)) if chroma[t] >= NEUTRAL_C and (hue[t] >= 330 or hue[t] <= 70)}
    line_of = darker_map(thr_lab)
    neutral = [t for t in range(len(thr_rgb)) if chroma[t] < NEUTRAL_C]
    bare_line = min(neutral or range(len(thr_rgb)), key=lambda t: thr_lab[t][0])

    # thread per pixel; the colours reach under the lines up to their middle (the line covers it)
    thr = np.where(obj >= 0, src_thr[np.maximum(obj, 0)], -1)
    srcL = np.where(obj >= 0, src_lab[np.maximum(obj, 0), 0], PAPER_L)
    if ink.any():
        holes = (thr < 0) & ink
        _, (iy, ix) = ndi.distance_transform_edt(holes | (thr < 0), return_indices=True)
        d = ndi.distance_transform_edt(thr < 0) / ppmm
        grow = holes & (d <= 0.6) & (thr[iy, ix] >= 0)
        thr[grow] = thr[iy[grow], ix[grow]]; obj[grow] = obj[iy[grow], ix[grow]]
        srcL[grow] = srcL[iy[grow], ix[grow]]

    # forms: the coloured areas of one colour family, cut by the lines of the drawing (a leaf, a
    # petal, a step); the SVG shapes inside a form keep their own tones, the form gives the width
    # and the direction of the rows. Crumbs join the form of their family next to them
    from skimage.measure import label as cc_label
    famimg = np.where(thr >= 0, np.array(fam)[np.maximum(thr, 0)], -1)
    core = (thr >= 0) & ~ink
    seg = cc_label(np.where(core, famimg + 1, 0), background=0, connectivity=1).astype(np.int32)
    nseg = int(seg.max())
    sizes = np.bincount(seg.ravel(), minlength=nseg + 1) / ppmm ** 2
    small = sizes < SEG_MIN; small[0] = False
    for f in set(fam):
        mf = famimg == f
        big = np.where(mf & (seg > 0) & ~small[seg], seg, 0)
        if not big.any():
            continue
        # crumbs within 1 mm and the colour under the lines go to the nearest form of the family
        dist, (iy, ix) = ndi.distance_transform_edt(big == 0, return_indices=True)
        mv = mf & ((seg == 0) | small[seg]) & (dist <= 1.0 * ppmm)
        seg[mv] = big[iy[mv], ix[mv]]
    seg = cc_label(seg, background=0, connectivity=1).astype(np.int32)
    nseg = int(seg.max())
    seg_thr = np.full(nseg + 1, -1, int)
    if nseg:
        # the thread most of the form is sewn in
        cnt = np.zeros((nseg + 1, len(thr_rgb)), int)
        ok = (seg > 0) & (thr >= 0)
        np.add.at(cnt, (seg[ok], thr[ok]), 1)
        seg_thr[1:] = cnt[1:].argmax(1)
    # width of every form: twice the largest distance from its border (distance transform)
    edge = np.zeros(seg.shape, bool)
    edge[1:, :] |= seg[1:, :] != seg[:-1, :]; edge[:-1, :] |= seg[1:, :] != seg[:-1, :]
    edge[:, 1:] |= seg[:, 1:] != seg[:, :-1]; edge[:, :-1] |= seg[:, 1:] != seg[:, :-1]
    edge |= ink & (seg == 0)
    dt = ndi.distance_transform_edt(~edge) / ppmm + 0.5 / ppmm
    seg_w = np.zeros(nseg + 1)
    if nseg:
        seg_w[1:] = 2 * np.asarray(ndi.maximum(dt, seg, np.arange(1, nseg + 1)))
    wpx = seg_w[seg]
    thr[(seg == 0) & ~ink] = -1        # stray crumbs far from any form: not sewn

    # tone: the lightness the drawing has at every pixel -> share of fabric the thread must cover
    tone = srcL
    tone_src = 'svg shades'
    if getattr(args, 'bs_tone', None):
        L = tone_from_png(args.bs_tone, vb, ox, oy, s, seg.shape)
        if L is None:
            print(f'--bs-tone: {args.bs_tone} does not have the proportions of the SVG: SVG shades used')
        else:
            tone = np.where(seg > 0, 0.35 * srcL + 0.65 * L, srcL)
            tone_src = os.path.basename(args.bs_tone)
    thrL = np.where(thr >= 0, thr_lab[np.maximum(thr, 0), 0], 0.0)
    cover = np.clip((PAPER_L - tone) / np.maximum(PAPER_L - thrL, 8.0), 0.0, 1.5)
    cover[seg == 0] = 0.0
    # the SVG shades are a mosaic of small flat pieces: the tone is blurred within each thread's
    # area (about 1 mm), so the rows change density in calm zones instead of breaking up
    sig = TONE_BLUR * ppmm
    for t in range(len(thr_rgb)):
        mt = (thr == t).astype(np.float32)
        if mt.any():
            num = ndi.gaussian_filter(cover * mt, sig); den = ndi.gaussian_filter(mt, sig)
            cover = np.where(mt > 0, num / np.maximum(den, 1e-6), cover)
    thin_w = float(getattr(args, 'bs_thin', 1.0) or 1.0)
    side = np.zeros(seg.shape, np.float32)
    if nseg:
        cy_, cx_ = np.array(ndi.center_of_mass(np.ones(seg.shape), seg, np.arange(1, nseg + 1))).T
        cy_ = np.r_[0, cy_]; cx_ = np.r_[0, cx_]
        yy, xx = np.indices(seg.shape)
        rad = np.maximum(seg_w[seg] * ppmm / 2, 1.0)
        side = np.where(seg > 0, np.clip(((xx - cx_[seg]) + (yy - cy_[seg])) / (1.414 * rad), -1, 1), 0)
    cls, deep, t0 = tone_classes(cover, thr, float(getattr(args, 'bs_open', 0.35) or 0.0), wpx, thin_w, side, seg)
    thin_parts = (wpx > 0) & (wpx < thin_w)
    cls[thin_parts] = 0; deep[thin_parts] = False
    cls = _calm(cls, thr, int(round(CALM * ppmm)))
    dark_sp = max(0.3, float(args.bs_dark))
    n_mid = max(1, int(round(float(args.bs_mid) / dark_sp)))
    n_light = max(n_mid, int(round(float(args.bs_light) / dark_sp)))
    dens = np.zeros(cls.shape, np.int16)
    dens[cls == 1] = 1; dens[cls == 2] = n_mid; dens[cls == 3] = n_light
    # a small form still gets a few rows: rows no further apart than a third of its width
    cap = np.maximum(1, np.floor(wpx / MIN_ROWS / dark_sp)).astype(np.int16)
    dens = np.where(dens > 0, np.minimum(dens, cap), 0).astype(np.int16)

    piece, p_angle, p_kind = parts_and_angles(seg, seg_thr, seg_w, fam, green_fams, red_fams, ppmm)

    # lines: the ink in the next darker thread of the colour next to it, thin parts in their own
    line_thr = np.full(seg.shape, -1, np.int32)
    if ink.any():
        col = thr >= 0
        if col.any():
            d, (iy, ix) = ndi.distance_transform_edt(~col, return_indices=True)
            near = np.where(d <= LINE_REACH * ppmm, thr[iy, ix], -1)
        else:
            near = np.full(seg.shape, -1)
        lt = np.where(near >= 0, np.array(line_of)[np.maximum(near, 0)], bare_line)
        if getattr(args, 'bs_outline', 'local') == 'one':
            lt[:] = -2
        # even out along the lines (no flicker between two colours on a border)
        cnt = []
        keys = sorted(set(np.unique(lt[ink]).tolist()))
        for k in keys:
            cnt.append(ndi.uniform_filter(((lt == k) & ink).astype(np.float32), size=int(2 * ppmm) + 1))
        best = np.array(keys)[np.argmax(np.stack(cnt), 0)]
        line_thr[ink] = best[ink]
    for t in range(len(thr_rgb)):
        line_thr[thin_parts & (thr == t)] = t

    # sewing order: light to dark threads; each thread's hatching, then its lines
    order = sorted(range(len(thr_rgb)), key=lambda t: -thr_lab[t][0])
    rank = {t: i for i, t in enumerate(order)}
    one_col = common.parse_hex(args.outline_color) if getattr(args, 'bs_outline', 'local') == 'one' else None

    rng = np.random.default_rng(args.seed)
    cx, cy = w_mm / 2 + 1.0, h_mm / 2 + 1.0
    U = 10.0
    pat = pe.EmbPattern()
    stats = dict(total_mm=0.0, travel_mm=0.0, jumps=0, trims=0, colors=0, runs=0, width_mm=w_mm, height_mm=h_mm,
                 palette=[], line_mm=0.0, bridges=0, tone=tone_src)
    stitch_pts, thread_idx = [], []
    state = dict(first=True, pos=(cx, cy))

    def emit(runs, colr, name, area):
        if not runs:
            return
        if not state['first']:
            pat.add_command(pe.COLOR_CHANGE)
        pat.add_thread({'color': (colr[0] << 16) | (colr[1] << 8) | colr[2], 'name': name,
                        'hex': common.hex_color(colr)})
        stats['palette'].append(dict(hex=common.hex_color(colr), area_mm2=round(area, 1), runs=len(runs), name=name))
        stats['colors'] += 1
        tix = len(stats['palette']) - 1
        prev = None
        for run in runs:
            run = handfill._drop_close(run)
            if len(run) < 2:
                continue
            pts = np.array([(x, y) for x, y, _ in run])
            if prev is not None:
                for q in pesio.lock(prev, False):
                    pat.add_stitch_absolute(pe.STITCH, (q[0] - cx) * U, (q[1] - cy) * U)
                pat.add_command(pe.TRIM)
                stats['jumps'] += 1; stats['trims'] += 1
            if prev is not None or not state['first']:
                pat.add_stitch_absolute(pe.JUMP, (pts[0][0] - cx) * U, (pts[0][1] - cy) * U)
                stitch_pts.append((pts[0][0], pts[0][1], 'jump')); thread_idx.append(tix)
            pat.add_stitch_absolute(pe.STITCH, (pts[0][0] - cx) * U, (pts[0][1] - cy) * U)
            stitch_pts.append((pts[0][0], pts[0][1], 'start')); thread_idx.append(tix)
            for q in pesio.lock(pts, True):
                pat.add_stitch_absolute(pe.STITCH, (q[0] - cx) * U, (q[1] - cy) * U)
            for (x, y, k), a in zip(run[1:], pts[:-1]):
                pat.add_stitch_absolute(pe.STITCH, (x - cx) * U, (y - cy) * U)
                stitch_pts.append((x, y, k)); thread_idx.append(tix)
                dd = math.hypot(x - a[0], y - a[1])
                stats['total_mm'] += dd
                if k == 'travel':
                    stats['travel_mm'] += dd
                elif k in ('line', 'bridge', 'dup'):
                    stats['line_mm'] += dd
            prev = pts
        if prev is None:
            return
        stats['runs'] += len(runs)
        for q in pesio.lock(prev, False):
            pat.add_stitch_absolute(pe.STITCH, (q[0] - cx) * U, (q[1] - cy) * U)
        pat.add_command(pe.TRIM)
        state['pos'] = tuple(prev[-1]); state['first'] = False

    hatch_L = 2.5
    cross = float(getattr(args, 'bs_cross_angle', 75.0) or 75.0)
    cross_n = max(1, n_mid)
    line_runs_all = 0
    # all the lines as one graph, then cut where their thread changes (pieces shorter than 3 mm
    # take the thread of their neighbour), so a stroke keeps its shape and its joints
    line_mask = line_thr != -1
    G_all = None
    if line_mask.any():
        # the centre lines are traced at twice the resolution: no pixel steps in fine curves
        k = LINE_PPMM / ppmm
        ink2 = raster.fill_nonzero(opolys, ox, oy, s * k, int(w * k), int(h * k)) if opolys else \
            np.zeros((int(h * k), int(w * k)), bool)
        up = np.kron(line_mask & ~ink, np.ones((int(k), int(k)), bool))[:ink2.shape[0], :ink2.shape[1]]
        G_all = line_graph(ink2 | up, LINE_PPMM, LINE_SPUR, float(args.min_piece), float(args.simplify))
    lparts = {}
    if G_all is not None and G_all.number_of_edges():
        if one_col is not None:
            lparts = {-2: G_all}
        else:
            import outlinecolour
            lt_full = line_thr.copy()
            if (lt_full >= 0).any():
                _, (iy, ix) = ndi.distance_transform_edt(lt_full < 0, return_indices=True)
                lt_full = lt_full[iy, ix]

            def colour_at(x, y):
                r = min(max(int(y * ppmm), 0), seg.shape[0] - 1); c = min(max(int(x * ppmm), 0), seg.shape[1] - 1)
                return int(lt_full[r, c])
            lparts = outlinecolour.split_by_colour(G_all, colour_at, len(thr_rgb))

    def hidden_path(t):
        """bridges longer than --bridge only along the other lines of the drawing: under a line sewn
        later it is hidden, on a line sewn earlier it only makes that piece of line a shade darker"""
        from skimage.graph import MCP_Geometric
        later = line_mask & np.isin(line_thr, [u for u in order if rank[u] > rank.get(t, -1)])
        cost = np.where(ndi.binary_dilation(later, iterations=2), 1.0,
                        np.where(ndi.binary_dilation(line_mask, iterations=1), 1.6,
                                 np.where(thr >= 0, 5.0, np.inf)))

        def hide(a, b):
            pa = (int(a[1] * ppmm), int(a[0] * ppmm)); pb = (int(b[1] * ppmm), int(b[0] * ppmm))
            h_, w_ = cost.shape
            if not (0 <= pa[0] < h_ and 0 <= pa[1] < w_ and 0 <= pb[0] < h_ and 0 <= pb[1] < w_):
                return None
            # a path dearer than this is refused; every pixel costs at least 1 a step, so such a
            # path stays within that many pixels of its ends: search only that window
            lim = 2.5 * math.hypot(pa[0] - pb[0], pa[1] - pb[1]) + 30
            r = int(math.ceil(lim)) + 2
            y0 = max(0, min(pa[0], pb[0]) - r); x0 = max(0, min(pa[1], pb[1]) - r)
            c2 = cost[y0:max(pa[0], pb[0]) + r + 1, x0:max(pa[1], pb[1]) + r + 1].copy()
            qa = (pa[0] - y0, pa[1] - x0); qb = (pb[0] - y0, pb[1] - x0)
            # the ends may be up to 0.6 mm off a later line
            for p in (qa, qb):
                c2[max(0, p[0] - 6):p[0] + 7, max(0, p[1] - 6):p[1] + 7] = np.minimum(
                    c2[max(0, p[0] - 6):p[0] + 7, max(0, p[1] - 6):p[1] + 7], 3.0)
            mcp = MCP_Geometric(c2)
            costs, _ = mcp.find_costs([qa], [qb], find_all_ends=False)
            if not np.isfinite(costs[qb]) or costs[qb] > lim:
                return None
            path = np.array(mcp.traceback(qb), float) + (y0, x0)
            pi = path.astype(int)
            if (cost[pi[:, 0], pi[:, 1]] >= 5.0).sum() / ppmm > LINE_GAP:
                return None           # it would cross more than a small gap of the drawing
            xy = np.c_[(path[:, 1] + 0.5) / ppmm, (path[:, 0] + 0.5) / ppmm]
            return outlines.rdp(xy, 0.1)
        return hide

    for t in order:
        area_t = thr == t
        sewn_t = (cls > 0) & area_t
        # travel may hide under lines sewn later (or by this thread after its hatching)
        later_lines = line_mask & (np.isin(line_thr, [u for u in order if rank[u] >= rank[t]]) | (one_col is not None))
        tcost = np.full(seg.shape, np.inf)
        tcost[thr >= 0] = 6.0                 # over other colours: shows (3 mm at most)
        tcost[line_mask] = 1.8
        tcost[later_lines] = 1.5
        # light rows hide no thread: travel goes under the lines sewn later; along the edge of the
        # area it reads as part of the outline (allowed); across open fabric or rows it shows
        # (at most 3 mm, else a trim)
        rim = area_t & ~ndi.binary_erosion(area_t, iterations=max(1, int(round(0.4 * ppmm))))
        tc_in = np.where(later_lines, 1.2, np.where(line_mask, 1.8, np.where(rim, 4.0, 6.0)))
        tc_out = np.where(area_t, tc_in, tcost)
        runs = []
        if sewn_t.any():
            ids = np.unique(piece[sewn_t]); ids = ids[ids > 0]
            by_angle = {}
            for i in ids:
                by_angle.setdefault(p_angle[i], []).append(i)
            for a, lst in sorted(by_angle.items()):
                gm = np.isin(piece, lst) & sewn_t
                if not gm.any():
                    continue
                dg = np.where(gm, dens, 0)
                runs += _hatch(args, rng, gm, handfill.Frame(a, seg.shape, ppmm), dark_sp, hatch_L, 0.12,
                               1.0, tc_out, density=dg, cost_in=tc_in)
                dm = gm & deep
                if dm.sum() / ppmm ** 2 >= 4.0:
                    runs += _hatch(args, rng, dm, handfill.Frame(a + cross, seg.shape, ppmm),
                                   dark_sp * cross_n, hatch_L, 0.12, 1.0, tc_out, cost_in=tc_in)
        runs = _chain(runs, later_lines, tc_out, ppmm, state['pos'], FILL_ALONE * min(getattr(args, '_alone', 1.0), FILL_ALONE_MAX))
        stats['fill_runs'] = stats.get('fill_runs', 0) + len(runs)
        lr = []
        if one_col is None and t in lparts:
            lr, nb = line_runs(lparts[t], args, runs[-1][-1][:2] if runs else state['pos'], hidden_path(t))
            stats['bridges'] += nb
            lr = [[(x, y, 'line' if k == 'run' else k) for x, y, k in r] for r in lr]
            line_runs_all += len(lr)
        emit(runs + lr, thr_rgb[t], THREAD_NAMES.get(common.hex_color(thr_rgb[t]).upper(), f'Thread {rank[t] + 1}'),
             float(area_t.sum()) / ppmm ** 2)
    if one_col is not None and -2 in lparts:
        lr, nb = line_runs(lparts[-2], args, state['pos'])
        stats['bridges'] += nb
        line_runs_all += len(lr)
        emit([[(x, y, 'line' if k == 'run' else k) for x, y, k in r] for r in lr], one_col, 'Outline', 0.0)
    if state['first']:
        raise SystemExit('nothing to embroider: the drawing has no colour areas or lines')
    pat.add_command(pe.END)

    inside = seg > 0
    open_share = float(((cls == 0) & inside & ~thin_parts).sum()) / max(1, int((inside & ~thin_parts).sum()))
    stats.update(style='botanical sketch', parts=nseg, pieces=len(p_angle), open_share=round(open_share, 2),
                 open_from=t0, spacing=dict(light=round(n_light * dark_sp, 2), mid=round(n_mid * dark_sp, 2),
                                                       dark=round(dark_sp, 2)),
                 kinds={k: sum(1 for v in p_kind.values() if v == k) for k in set(p_kind.values())},
                 line_runs=line_runs_all, seconds=round(time.time() - t_start, 1))
    DEBUG.update(cls=cls, deep=deep, thr=thr, seg=seg, piece=piece, line_thr=line_thr, cover=cover, wpx=wpx)
    rgb = np.full(seg.shape + (3,), 255, np.uint8)
    for t in range(len(thr_rgb)):
        rgb[thr == t] = thr_rgb[t]
    return pat, stitch_pts, thread_idx, stats, inside | (line_thr != -1), rgb


def _viewbox(svg):
    import xml.etree.ElementTree as ET
    root = ET.parse(svg).getroot()
    vb = root.get('viewBox')
    return root, ([float(v) for v in vb.replace(',', ' ').split()] if vb else None)


def _fit(args):
    """build, then fewer trims while over --max-trims: shorter lines and crumbs dropped, longer bridges"""
    import budget
    lim = int(getattr(args, 'max_trims', 0) or 0)
    # the hatching of a form that a retry does not change is not routed again (_hatch)
    memo = {}
    first = argparse.Namespace(**vars(args)); first._hatch_memo = memo
    arg_list = [first]
    # (bridge mm, shortest line piece mm, how much bigger a lone patch / stroke must be to be sewn)
    tries = [(2.0, 2.5, 1.5), (2.5, 4.0, 2.0), (3.0, 6.0, 3.0)] if lim else []
    for br, mp, alone in tries:
        a = argparse.Namespace(**vars(first))
        a.bridge = max(float(args.bridge), br); a.min_piece = max(float(args.min_piece), mp); a._alone = alone
        arg_list.append(a)
    with budget.Tries(build, arg_list, getattr(args, 'fit_jobs', None) or 1) as built:
        res = built[0]
        for i in range(1, len(built)):
            if res[3]['trims'] <= lim:
                break
            r2 = built[i]
            if r2[3]['trims'] < res[3]['trims']:
                a = arg_list[i]
                res = r2
                res[3]['fit'] = dict(bridge=a.bridge, min_piece=a.min_piece, alone=a._alone)
    return res


def _hatch(args, rng, mask, fr, *rest, **kw):
    """handfill.hatch_color, remembered between the tries of _fit: a retry changes the lines and
    the small pieces, and most forms are hatched exactly as before. Remembered by everything the
    rows depend on, the state of the random numbers included, so the result is the same."""
    import hashlib
    import randsatin
    memo = getattr(args, '_hatch_memo', None)
    if memo is None or randsatin.active():
        return handfill.hatch_color(mask, fr, *rest[:4], rng, *rest[4:], **kw)
    h = hashlib.sha1(repr((fr.key, [v for v in rest if not isinstance(v, np.ndarray)],
                           sorted((k, v) for k, v in kw.items() if not isinstance(v, np.ndarray)),
                           rng.bit_generator.state)).encode())
    for arr in [mask] + [v for v in rest if isinstance(v, np.ndarray)] + \
               [kw[k] for k in sorted(kw) if isinstance(kw[k], np.ndarray)]:
        h.update(str((arr.shape, arr.dtype.str)).encode())
        h.update(np.ascontiguousarray(arr).data)
    key = h.hexdigest()
    hit = memo.get(key)
    if hit is None:
        runs = handfill.hatch_color(mask, fr, *rest[:4], rng, *rest[4:], **kw)
        hit = memo[key] = (runs, rng.bit_generator.state)
    else:
        rng.bit_generator.state = hit[1]
    return [list(r) for r in hit[0]]


def convert(svg_path, **options):
    """library entry point (same shape as handfill.convert)"""
    import svg2pes
    opts, args = svg2pes.mode_args(svg_path, options)
    pat, sp, ti, stats, mask, rgb = _fit(args)
    data = pesio.pes_bytes(pat, stats, opts['threads'])
    return dict(pes=data, stats=stats, stitch_pts=sp, thread_idx=ti, palette=[p['hex'] for p in stats['palette']],
                mask=mask, rgb=rgb, ppmm=PPMM)


def run_cli(args):
    import svg2pes
    svg2pes.cli_paths(args, '_botanical.pes')
    pat, sp, ti, stats, mask, rgb = _fit(args)
    pesio.save_pes(pat, stats, args.output, args.threads)
    pal = [p['hex'] for p in stats['palette']]
    print(f"wrote {args.output}")
    print(f"  size {stats['bbox_mm'][0]:.1f} x {stats['bbox_mm'][1]:.1f} mm, {stats['stitches']} stitches, "
          f"{stats['colors']} thread blocks {' '.join(pal)}, trims {stats['trims']}")
    print(f"  parts {stats['parts']}, hatching pieces {stats['pieces']} {stats['kinds']}, open fabric "
          f"{stats['open_share']:.0%} of the colour area, rows {stats['spacing']}, tone from {stats['tone']}")
    print(f"  lines {stats['line_mm'] / 10:.1f} cm in {stats['line_runs']} pieces, travel {stats['travel_mm'] / 10:.1f} cm, "
          f"{stats['seconds']} s")
    print(f"  pieces of hatching {stats.get('fill_runs', 0)}, pieces of line {stats['line_runs']} (one trim between pieces)")
    if stats.get('fit'):
        print(f"  to keep within --max-trims: {stats['fit']}")
    pesio.print_threads(stats)
    if args.preview:
        handfill.preview(sp, ti, pal, mask.shape, PPMM, args.preview, fabric=common.fabric_rgb(getattr(args, 'fabric', 'light')),
                         title=f"{os.path.basename(args.output)}: {stats['stitches']} st, "
                               f"{len(set(pal))} threads, {stats['trims']} trims")
        print(f"preview {args.preview}")
