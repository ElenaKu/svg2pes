"""
handfill.py - "hand-stitch" colour embroidery from the *fills* layer of an SVG.

Only the colour areas are embroidered (no outlines). Every area is covered with
sparse, slanted straight stitches that look like hand embroidery instead of a
dense machine fill:

  hatch      sparse parallel rows, short stitches (lightest, airy)
  longshort  closer rows, long stitches with ragged ends (like hand long-and-short; default)
  satin      close rows, long stitches spanning the shape (like hand satin, still soft)

The slant is set by --angle (degrees from horizontal). Positive values lean the
stitches right-to-left: the upper end of each stitch is on the left, like "\\".
Negative values lean the other way ("/"), 0 is horizontal, 90 vertical.

The many fill colours of the SVG are reduced to --colors thread colours
(k-means in CIELAB, weighted by area). Each thread colour is one colour block in
the PES; colours are sewn light to dark. Inside a colour the route is chained
row by row; gaps are crossed by short travel stitches along the edge of the
area, and a jump + trim is only used between separate pieces.

    python handfill.py flower.svg                         # -> flower_hand.pes + preview
    python handfill.py flower.svg out.pes --colors 4 --angle 60 --hand-style longshort
    python svg2pes.py flower.svg --mode handfill          # same, through the main CLI

Pure Python (numpy / scipy / scikit-image / opencv-headless / pyembroidery).
"""
import argparse
import math
import os
import re
import threading
import xml.etree.ElementTree as ET

import numpy as np
from scipy import ndimage as ndi

import pyembroidery as pe

import common
import outlines
import pesio
import raster
import svg2pes

STYLES = {
    #            row spacing, stitch length, length jitter (fraction)
    'hatch':     dict(spacing=1.0, stitch=3.0, jitter=0.30),
    'longshort': dict(spacing=0.6, stitch=4.5, jitter=0.45),
    'satin':     dict(spacing=0.45, stitch=6.0, jitter=0.15),
}

# base layer sewn under the hand stitches (--base): row spacing, stitch length, mm
BASES = {
    'light': dict(spacing=0.55, stitch=3.0),
    'dense': dict(spacing=0.35, stitch=3.0),
}
BASE_TONES = {'same': 0.0, 'lighter': 12.0, 'darker': -12.0}   # CIELAB L shift of the base thread

MAX_VISIBLE_TRAVEL = 3.0   # mm of travel on top of sewn colours / bare fabric before a trim is better
SHORT_UNDER_COST = 1.51    # --travel-under short: travel cost under the outlines, marks those pixels
LIGHT_FILL_BRIDGE = 1.5   # mm: with light fills, longer outline bridges become trims while the budget lasts
PALE_CONTRAST = 20.0       # CIELAB L: an earlier colour this much lighter shows any travel over it (light fills)
MAX_UNDER_TRAVEL = 8.0    # --travel-under short: mm of travel under one outline before a trim is better

# options added to the svg2pes parser (dest names); the web UI shows them only in this mode
OPTION_DESTS = ('fills_layer', 'colors', 'hand_style', 'angle', 'spacing', 'hand_stitch',
                'jitter', 'min_area', 'grow', 'max_connect', 'hidden_travel', 'seed', 'outline_color', 'outline_match',
                'base', 'base_tone', 'base_angle', 'base_spacing', 'base_inset', 'under_lines', 'travel_under',
                'crosshatch_area', 'crosshatch_width', 'crosshatch_spacing', 'crosshatch_cross', 'crosshatch_cross_ref')


def add_arguments(ap):
    g = ap.add_argument_group('hand-stitch fill mode (--mode handfill)')
    g.add_argument('--fills-layer', default='fills', help='SVG layer with the colour areas (default fills)')
    g.add_argument('--colors', type=int, default=4, help='number of thread colours (default 4)')
    g.add_argument('--pick-colors', default='', metavar='HEX,HEX,...',
                   help='colour modes: the thread colours to sew with, chosen by you, e.g. '
                        '"#f4a03c,#6a4c9c,#1f1d3a,#fbe0d4". Every colour area of the drawing takes the nearest '
                        'of them (in CIELAB) instead of the automatic choice; --colors (and the crewel / '
                        'Jacobean colour counts) are then not used, and cross stitch makes no blends '
                        '(default: empty = automatic)')
    g.add_argument('--hand-style', choices=list(STYLES), default='longshort',
                   help='stitch look: hatch (sparse rows), longshort, satin (default longshort)')
    g.add_argument('--angle', type=float, default=60.0,
                   help='stitch slant, degrees from horizontal; positive leans right-to-left '
                        '(upper end on the left, like \\), negative like / (default 60)')
    g.add_argument('--spacing', type=float, default=None,
                   help='distance between stitch rows, mm (default from style: 1.0 / 0.6 / 0.45)')
    g.add_argument('--hand-stitch', type=float, default=None,
                   help='stitch length, mm (default from style: 3 / 4.5 / 6)')
    g.add_argument('--jitter', type=float, default=None,
                   help='random stitch length variation, 0..0.6 (default from style)')
    g.add_argument('--min-area', type=float, default=3.0,
                   help='colour specks smaller than this, mm2, merge into the neighbour colour (default 3)')
    g.add_argument('--grow', type=float, default=0.3,
                   help='close gaps between colour areas up to this width, mm (default 0.3)')
    g.add_argument('--max-connect', type=float, default=2.0,
                   help='pieces closer than this, mm, are joined by a stitch instead of a jump+trim (default 2)')
    g.add_argument('--no-hidden-travel', dest='hidden_travel', action='store_false',
                   help='do not run travel stitches under colours sewn later (more trims)')
    g.add_argument('--travel-under', choices=['all', 'lines', 'short', 'none'], default='all',
                   help='where travel between pieces of a colour may hide: all = under colours sewn later and '
                        'under the outlines (default); lines = only under the outlines sewn on top (light, open '
                        'fills such as hatch do not cover a thread); short = only short hops of up to 4 mm under '
                        'one outline; none = nowhere: pieces more than a few mm '
                        'apart get a trim, no thread runs beside a line or over another colour')
    g.add_argument('--outline-color', default='#000000',
                   help='thread colour of the outlines in --mode both (default #000000)')
    import outlinecolour
    outlinecolour.add_arguments(g)
    g.add_argument('--seed', type=int, default=1, help='random seed for the hand-made irregularity')
    g.add_argument('--white-inside', choices=['empty', 'sew'], default='empty',
                   help='colour modes: white paper showing inside the design (between painterly strokes, '
                        'white petals) is left as bare fabric (empty) or sewn in white thread so the '
                        'stitching is even (sew) (default empty)')
    g.add_argument('--under-lines', choices=['empty', 'fill'], default='empty',
                   help='--mode handfill: the black lines and spots of the outlines layer are not sewn, so they '
                        'leave bare fabric (holes, thin gaps). fill: the colours around them grow in and cover '
                        'them (default empty)')
    g.add_argument('--base', choices=['none'] + list(BASES), default='none',
                   help='base layer sewn first under the hand stitches so the fabric does not show through: '
                        'none, light (rows 0.55 mm) or dense (rows 0.35 mm, like tatami) (default none)')
    g.add_argument('--base-tone', choices=list(BASE_TONES), default='same',
                   help='thread of the base layer: same as the hand stitches on top (no extra thread change), '
                        'or a lighter / darker shade sewn as its own colour (default same)')
    g.add_argument('--base-angle', type=float, default=None,
                   help='direction of the base rows, degrees like --angle (default: same as --angle)')
    g.add_argument('--base-spacing', type=float, default=None,
                   help='distance between base rows, mm (default from --base: 0.55 / 0.35)')
    g.add_argument('--base-inset', type=float, default=0.3,
                   help='the base stays this far inside the edge of each colour, mm, so the hand stitches '
                        'on top cover its border (default 0.3)')
    g.add_argument('--crosshatch-area', type=float, default=0.0, metavar='PCT',
                   help='mixed fill: a piece of one colour whose wide part (wider than --crosshatch-width) '
                        'covers at least this share of the design, percent of its width x height, is '
                        'cross-hatched (rows at +45 and -45 degrees, --crosshatch-spacing apart, no base), and '
                        'so is every other piece of that colour; the other colours (flowers, leaves, vines) keep '
                        '--angle, --spacing and --base. Shares, so a '
                        'bigger hoop splits the design the same way. 0 = off (default 0)')
    g.add_argument('--crosshatch-width', type=float, default=5.0, metavar='PCT',
                   help='with --crosshatch-area: what counts as the wide part of a piece, percent of the '
                        "design's long side (default 5: 5 mm in a 4x4 hoop)")
    g.add_argument('--crosshatch-cross', type=float, default=0.0, metavar='MM',
                   help='with --crosshatch-area: the big colours as machine cross stitch with crosses of '
                        'this size, mm, on one grid for the whole design, instead of the cross-hatching rows '
                        '(0 = rows, default 0)')
    g.add_argument('--crosshatch-cross-ref', type=float, default=0.0, metavar='MM',
                   help='with --crosshatch-cross: that cross size is for a design this long on its long side '
                        '(95 = a 4x4 hoop); a bigger design gets crosses bigger in proportion, so it looks the '
                        'same in every hoop (0 = the same size in every hoop, default 0)')
    g.add_argument('--crosshatch-spacing', type=float, default=1.1, metavar='MM',
                   help='with --crosshatch-area: distance between the cross-hatching rows, mm (default 1.1)')
    return ap


# ----------------------------------------------------------------------------
# 1. SVG: colour groups of the fills layer
# ----------------------------------------------------------------------------
_HEX = re.compile(r'#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b')


def _color(el):
    v = el.get('fill')
    st = el.get('style') or ''
    m = re.search(r'fill\s*:\s*([^;]+)', st)
    if m:
        v = m.group(1)
    if not v:
        return None
    v = v.strip()
    if v == 'none':
        return 'none'
    h = _HEX.match(v)
    if not h:
        return None
    s = h.group(1)
    if len(s) == 3:
        s = ''.join(c * 2 for c in s)
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


def fill_groups(svg_path, layer='fills', tol=0.5):
    """[(rgb, [polygon (N,2) array, ...]), ...] in painting order, one entry per
    path inside <g id=layer>, coloured by the nearest fill attribute/style. A background
    that is a colour of the picture comes first (see sewn_background)."""
    return raster.cached_read('fill_groups', svg_path, (layer, tol), _fill_groups)


def background_sewn(svg_path, layer='fills', tol=0.5):
    """True when the drawing's background layer is sewn as a colour (sewn_background)"""
    return raster.cached_read('background_sewn', svg_path, (layer, tol), _background_sewn)


def _background_sewn(svg_path, layer, tol):
    if layer == 'background':
        return False
    try:
        groups = raster.cached_read('layer_groups', svg_path, (layer, tol), _layer_groups)
    except SystemExit:
        return False
    return bool(sewn_background(ET.parse(svg_path).getroot(), groups, tol))


def _fill_groups(svg_path, layer, tol):
    out = raster.cached_read('layer_groups', svg_path, (layer, tol), _layer_groups)
    if layer != 'background':
        out = sewn_background(ET.parse(svg_path).getroot(), out, tol) + out
    return out


def _layer_groups(svg_path, layer, tol):
    from svgelements import Path, Matrix
    root = ET.parse(svg_path).getroot()
    out = []

    def walk(el, m, inside, col, plain):
        t = el.get('transform')
        if t:
            m = Matrix(t) * m
            plain = False
        c = _color(el)
        if c is not None:
            col = c
        if common.local_tag(el.tag) == 'g' and el.get('id') == layer:
            inside = True
        if inside and common.local_tag(el.tag) == 'path' and el.get('d') and col not in (None, 'none'):
            fast = raster.flatten_polygon_d(el.get('d'), tol) if plain else None
            if fast is not None:
                if fast:
                    out.append((col, fast))
                return
            p = Path(el.get('d')) * m
            p.reify()                         # apply the transform (as_subpaths ignores it)
            polys = []
            for sp in p.as_subpaths():
                sp = Path(sp)
                L = sp.length(error=1e-3)
                if not L or L < 1e-6:
                    continue
                n = max(4, int(L / tol))
                polys.append(np.asarray(sp.npoint(np.linspace(0, 1, n)), float).reshape(-1, 2))
            if polys:
                out.append((col, polys))
        for ch in el:
            walk(ch, m, inside, col, plain)

    walk(root, Matrix(), False, None, True)
    if not out:
        raise SystemExit(f'layer "{layer}" not found or empty')
    return out


# The "background" layer is normally the paper: it is not sewn. But a traced picture that fills
# its whole rectangle often has one of its real colours there (a dark silhouette, the ground),
# with the other colours cut out on top of it. That colour is sewn like a fill when it is not
# paper-like (pale and grey), shows in more than BG_MIN_VISIBLE of the picture, and the fills
# reach the edge of the picture along at least BG_MIN_EDGE of it (the picture is full-bleed, so
# the background is not a margin around a motif).
BG_PAPER_L, BG_PAPER_CHROMA = 88.0, 12.0
BG_MIN_VISIBLE = 0.02
BG_MIN_EDGE = 0.5


def _background_shapes(root, tol):
    """[(rgb, [polygon, ...]), ...] of the paths and rects in <g id="background">"""
    from svgelements import Path, Matrix
    out = []

    def walk(el, m, inside, col):
        t = el.get('transform')
        if t:
            m = Matrix(t) * m
        c = _color(el)
        if c is not None:
            col = c
        tag = common.local_tag(el.tag)
        if tag == 'g' and el.get('id') == 'background':
            inside = True
        d = None
        if inside and col not in (None, 'none'):
            if tag == 'path':
                d = el.get('d')
            elif tag == 'rect':
                try:
                    x, y = float(el.get('x') or 0), float(el.get('y') or 0)
                    w, h = float(el.get('width') or 0), float(el.get('height') or 0)
                except ValueError:
                    w = h = 0
                if w > 0 and h > 0:
                    d = f'M {x},{y} h {w} v {h} h {-w} Z'
        if d:
            p = Path(d) * m
            p.reify()
            polys = []
            for sp in p.as_subpaths():
                sp = Path(sp)
                L = sp.length(error=1e-3)
                if L and L > 1e-6:
                    n = max(4, int(L / tol))
                    polys.append(np.asarray(sp.npoint(np.linspace(0, 1, n)), float).reshape(-1, 2))
            if polys:
                out.append((col, polys))
        for ch in el:
            walk(ch, m, inside, col)

    walk(root, Matrix(), False, None)
    return out


def sewn_background(root, groups, tol=0.5):
    """the background shapes to sew as fills (see BG_MIN_EDGE), or []"""
    try:
        bg = _background_shapes(root, tol)
    except Exception:  # noqa: BLE001 - an odd background is simply not sewn, as before
        return []
    if not bg:
        return []
    keep = []
    for col, _ in bg:
        L, a, b = common.rgb_to_lab(col)[0]
        keep.append(not (L > BG_PAPER_L and math.hypot(a, b) < BG_PAPER_CHROMA))
    if not any(keep):
        return []
    allp = np.vstack([p for _, ps in bg for p in ps])
    x0, y0 = allp.min(0); x1, y1 = allp.max(0)
    if x1 - x0 <= 0 or y1 - y0 <= 0:
        return []
    s = 300.0 / max(x1 - x0, y1 - y0)
    w, h = max(2, int(round((x1 - x0) * s))), max(2, int(round((y1 - y0) * s)))
    lab = np.full((h, w), -1, np.int32)          # painting order: which background shows where
    for i, (_, ps) in enumerate(bg):
        lab[raster.fill_nonzero(ps, x0, y0, s, w, h)] = i
    covered = np.zeros((h, w), bool)
    for _, ps in groups:
        covered |= raster.fill_nonzero(ps, x0, y0, s, w, h)
    edge = np.zeros((h, w), bool)
    edge[[0, -1], :] = True; edge[:, [0, -1]] = True
    edge &= lab >= 0
    if not edge.any() or covered[edge].mean() < BG_MIN_EDGE:
        return []
    shown = (lab >= 0) & ~covered
    out = [g for i, g in enumerate(bg) if keep[i] and (shown & (lab == i)).sum() >= BG_MIN_VISIBLE * w * h]
    return out


# ----------------------------------------------------------------------------
# 2. colour reduction
# ----------------------------------------------------------------------------
# Thread colours chosen by the user (--pick-colors, the site's eyedropper): [(r, g, b)], or None
# for the automatic choice. Set for one conversion by configure_from (svg2pes.convert / CLI);
# every colour mode reduces its colours through reduce_palette, which then uses these.
PICKED = None


def parse_picked(text):
    """'#rrggbb,#rrggbb' (commas, semicolons or spaces) -> [(r, g, b)] without repeats, or None"""
    out = []
    for part in re.split(r'[,;\s]+', str(text or '').strip()):
        if part:
            c = common.parse_hex(part)
            if c not in out:
                out.append(c)
    return out or None


def configure_from(opts):
    """--pick-colors from an options dict or argparse namespace"""
    get = common.option_getter(opts)
    global PICKED
    PICKED = parse_picked(get('pick_colors', ''))


def picked_count(k):
    """the number of thread colours: the picked ones, else k"""
    return len(PICKED) if PICKED else k


def nearest_picked(rgbs, picked=None):
    """each colour -> index of the nearest picked thread colour (CIELAB distance)"""
    picked = picked or PICKED
    X = common.rgb_to_lab(np.asarray(rgbs, float))
    P = common.rgb_to_lab(np.asarray(picked, float))
    return np.argmin(((X[:, None] - P[None]) ** 2).sum(-1), 1)


def reduce_palette(rgbs, weights, k, seed=1):
    """weighted k-means in CIELAB. Returns (assignment per input colour, palette rgb (k,3)).
    With picked thread colours (PICKED) every colour takes the nearest of them instead; picked
    colours no area is near are left out."""
    if PICKED and len(rgbs):
        a = nearest_picked(rgbs)
        used = sorted(set(a.tolist()))
        remap = {j: i for i, j in enumerate(used)}
        return np.array([remap[j] for j in a]), np.array([PICKED[j] for j in used], int)
    distinct = sorted(set(tuple(int(v) for v in c) for c in rgbs))
    if len(distinct) <= max(1, k):
        # no more colours than threads: keep them exactly (k-means could merge two of them
        # when its random start picks the same colour twice)
        idx = {c: i for i, c in enumerate(distinct)}
        return np.array([idx[tuple(int(v) for v in c)] for c in rgbs]), np.array(distinct, int)
    X = common.rgb_to_lab(rgbs); w = np.asarray(weights, float)
    k = max(1, min(k, len(X)))
    rng = np.random.default_rng(seed)
    best = None
    for _ in range(8):
        # k-means++ init, weighted
        C = [X[rng.choice(len(X), p=w / w.sum())]]
        for _ in range(k - 1):
            d = np.min(((X[:, None] - np.array(C)[None]) ** 2).sum(-1), 1) * w
            C.append(X[rng.choice(len(X), p=d / d.sum())] if d.sum() > 0 else X[rng.integers(len(X))])
        C = np.array(C)
        for _ in range(100):
            a = np.argmin(((X[:, None] - C[None]) ** 2).sum(-1), 1)
            C2 = np.array([np.average(X[a == j], axis=0, weights=w[a == j]) if np.any(a == j) else C[j]
                           for j in range(k)])
            if np.allclose(C2, C):
                break
            C = C2
        cost = (((X - C[a]) ** 2).sum(-1) * w).sum()
        if best is None or cost < best[0]:
            best = (cost, a, C)
    _, a, C = best
    used = sorted(set(a.tolist()))
    remap = {j: i for i, j in enumerate(used)}
    return np.array([remap[j] for j in a]), common.lab_to_rgb(C[used])


# ----------------------------------------------------------------------------
# 3. raster label map
# ----------------------------------------------------------------------------
def label_map(groups, size_mm, ppmm, k, min_area, grow, seed, bbox=None, under_polys=None, colour_map=None,
              close_under=False, white_inside=False):
    """bbox: (x0, y0, x1, y1) in SVG units to share the frame with another layer;
    under_polys: outline polygons sewn on top - the fills are grown under them;
    close_under: also fill every enclosed hole that lies mostly under under_polys
    (black spots wider than the 1.5 mm reach) with the colour around it;
    colour_map: a dict that gets {SVG colour hex: thread colour hex} (areas.thread_map);
    white_inside: the bare paper inside the design (white between painterly strokes,
    a white petal) is sewn in white thread instead of being left as holes"""
    if bbox is None:
        allp = np.vstack([p for _, ps in groups for p in ps])
        x0, y0 = allp.min(0); x1, y1 = allp.max(0)
    else:
        x0, y0, x1, y1 = bbox
    scale = size_mm / max(x1 - x0, y1 - y0)
    raster.FRAME.last = ((x0 + x1) / 2, (y0 + y1) / 2, scale)   # the design's frame (raster.FRAME)
    pad = 1.0 / scale
    s = scale * ppmm
    w = int(round((x1 - x0 + 2 * pad) * s)); h = int(round((y1 - y0 + 2 * pad) * s))
    lab = np.full((h, w), -1, np.int32)
    rgbs = []
    for gi, (col, polys) in enumerate(groups):
        m = raster.fill_nonzero(polys, x0 - pad, y0 - pad, s, w, h)
        lab[m] = gi                       # later paths paint over earlier ones
        rgbs.append(col)
    gid, area = np.unique(lab[lab >= 0], return_counts=True)
    if len(gid) == 0:
        raise SystemExit('fills layer is empty')
    assign, palette = reduce_palette([rgbs[g] for g in gid], area, k, seed)
    if colour_map is not None:
        for j, g in enumerate(gid):
            colour_map[common.hex_color(rgbs[g])] = common.hex_color(palette[assign[j]])
    lut = np.full(len(groups), -1, np.int32); lut[gid] = assign
    cl = np.where(lab >= 0, lut[np.maximum(lab, 0)], -1)

    under = None
    if under_polys is not None:
        # the outlines go on top: let the colours meet underneath them (underlap),
        # so no bare fabric shows along the lines
        under = raster.fill_nonzero(under_polys, x0 - pad, y0 - pad, s, w, h)
        reach = ndi.binary_dilation(under, iterations=max(1, int(round(0.25 * ppmm))))
        empty = cl < 0
        dist, (iy, ix) = ndi.distance_transform_edt(empty, return_indices=True)
        fill = empty & reach & (dist <= 1.5 * ppmm)
        cl[fill] = cl[iy[fill], ix[fill]]
        if close_under:
            # wide ink spots: enclosed holes (not open to the outside) that are
            # mostly ink are filled with the nearest colour
            empty = cl < 0
            ec, n = ndi.label(empty)
            if n:
                edge = set(np.unique(np.concatenate([ec[0], ec[-1], ec[:, 0], ec[:, -1]])).tolist())
                tot = np.bincount(ec.ravel(), minlength=n + 1)
                ink = np.bincount(ec[under].ravel(), minlength=n + 1)
                ok = (ink >= 0.5 * tot); ok[0] = False
                for i in edge:
                    ok[i] = False
                hole = ok[ec]
                if hole.any():
                    dist, (iy, ix) = ndi.distance_transform_edt(cl < 0, return_indices=True)
                    cl[hole] = cl[iy[hole], ix[hole]]
    if white_inside:
        cl, palette = fill_white_inside(cl, palette, under, ppmm, min_area)
    # close thin gaps (under the old outlines) by growing the neighbours
    if grow > 0:
        empty = cl < 0
        dist, (iy, ix) = ndi.distance_transform_edt(empty, return_indices=True)
        fill = empty & (dist <= grow * ppmm)
        cl[fill] = cl[iy[fill], ix[fill]]
    # specks: merge into the surrounding colour, drop if isolated
    minpx = min_area * ppmm * ppmm
    for _ in range(2):
        small = np.zeros_like(cl, bool)
        for c in range(len(palette)):
            cc, n = ndi.label(cl == c)
            if n == 0:
                continue
            sizes = np.bincount(cc.ravel())
            bad = sizes < minpx; bad[0] = False
            small |= bad[cc]
        if not small.any():
            break
        keep = (cl >= 0) & ~small
        was = cl >= 0
        dist, (iy, ix) = ndi.distance_transform_edt(~keep, return_indices=True)
        near = small & (dist <= 3 * ppmm)
        cl[small] = -1
        cl[near] = cl[iy[near], ix[near]]
        # pieces that were isolated specks: drop
        cl[~was] = -1
    # tiny holes inside one colour are too small to show with sparse rows: close them
    empty = cl < 0
    ec, n = ndi.label(empty)
    if n:
        sizes = np.bincount(ec.ravel())
        for idx in np.flatnonzero(sizes < minpx):
            if idx == 0:
                continue
            sl = ndi.find_objects((ec == idx).astype(np.int8))[0]
            sl = tuple(slice(max(0, a.start - 1), a.stop + 1) for a in sl)
            hole = ec[sl] == idx
            ring = ndi.binary_dilation(hole) & ~hole
            around = cl[sl][ring]
            if len(around) and (around >= 0).all() and len(set(around.tolist())) == 1:
                cl[sl][hole] = around[0]
    return cl, palette, (x1 - x0) * scale, (y1 - y0) * scale, under


# ----------------------------------------------------------------------------
# 4. rows of slanted stitches + route
# ----------------------------------------------------------------------------
class Frame:
    """rotated frame: u along the stitch direction, v across the rows (both mm)"""

    def __init__(self, angle_deg, shape, ppmm):
        self.key = (float(angle_deg), tuple(shape), float(ppmm))
        a = math.radians(angle_deg)
        # image coordinates have y down; a positive angle leans "\" (upper end left)
        self.d = np.array([math.cos(a), math.sin(a)])
        self.n = np.array([-math.sin(a), math.cos(a)])
        h, w = shape
        corners = np.array([[0, 0], [w, 0], [0, h], [w, h]], float) / ppmm
        u = corners @ self.d; v = corners @ self.n
        self.u0, self.v0 = u.min(), v.min()
        self.h = 1.0 / ppmm
        self.nu = int(math.ceil((u.max() - self.u0) / self.h)) + 1
        self.nv = int(math.ceil((v.max() - self.v0) / self.h)) + 1
        self.ppmm = ppmm

    def to_xy(self, u, v):
        return np.outer(u, self.d) + np.outer(v, self.n) if np.ndim(u) else u * self.d + v * self.n

    def rotate(self, img, cval=-1):
        """sample img (y,x pixels) on the (v,u) grid, nearest neighbour (the same values as
        scipy.ndimage.map_coordinates order 0, cval outside img). An integer image is sampled
        only over the window of the grid that covers its non-zero pixels: elsewhere it is 0."""
        yi, xi, ok = self._index(img.shape)
        if img.dtype.kind in 'biu':
            rows = np.flatnonzero(img.any(1))
            out = np.where(ok, 0, cval).astype(img.dtype)
            if not len(rows):
                return out
            cols = np.flatnonzero(img.any(0))
            y0, y1, x0, x1 = rows[0], rows[-1] + 1, cols[0], cols[-1] + 1
            cx = np.array([x0, x1, x0, x1]) / self.ppmm; cy = np.array([y0, y0, y1, y1]) / self.ppmm
            u = cx * self.d[0] + cy * self.d[1]; v = cx * self.n[0] + cy * self.n[1]
            i0 = max(0, int((u.min() - self.u0) / self.h) - 3); i1 = min(self.nu, int((u.max() - self.u0) / self.h) + 4)
            j0 = max(0, int((v.min() - self.v0) / self.h) - 3); j1 = min(self.nv, int((v.max() - self.v0) / self.h) + 4)
            if i1 > i0 and j1 > j0:
                w = (slice(j0, j1), slice(i0, i1))
                out[w] = np.where(ok[w], img[yi[w], xi[w]], out[w])
            return out
        return np.where(ok, img[yi, xi], np.asarray(cval, img.dtype))

    def _index(self, shape):
        """the image pixel under every grid point, kept for the frames used last: one build
        rotates many images on the same few frames"""
        key = self.key if self.key[1] == tuple(shape) else self.key[:1] + (tuple(shape),) + self.key[2:]
        hit = _FRAME_INDEX.get(key)
        if hit is None:
            jj, ii = np.mgrid[0:self.nv, 0:self.nu]
            u = self.u0 + ii * self.h; v = self.v0 + jj * self.h
            x = (u * self.d[0] + v * self.n[0]) * self.ppmm - 0.5
            y = (u * self.d[1] + v * self.n[1]) * self.ppmm - 0.5
            H, W = shape
            ok = (y >= 0) & (x >= 0) & (y <= H - 1) & (x <= W - 1)
            yi = np.clip(np.floor(y + 0.5), 0, H - 1).astype(np.intp)
            xi = np.clip(np.floor(x + 0.5), 0, W - 1).astype(np.intp)
            hit = (yi, xi, ok)
            with _FRAME_LOCK:
                _FRAME_INDEX[key] = hit
                while len(_FRAME_INDEX) > 6:
                    _FRAME_INDEX.pop(next(iter(_FRAME_INDEX)))
        return hit


_FRAME_INDEX = {}     # Frame.key -> (yi, xi, ok); a few, oldest dropped first
_FRAME_LOCK = threading.Lock()


def _runs(row):
    """[(i0, i1)] index ranges of True runs in a boolean row (i1 exclusive)"""
    r = np.diff(np.concatenate([[0], row.astype(np.int8), [0]]))
    return list(zip(np.flatnonzero(r == 1), np.flatnonzero(r == -1)))


def row_stitches(ua, ub, L, jitter, rng, phase=True):
    """u positions of needle points from ua to ub (either direction)"""
    total = abs(ub - ua)
    sgn = 1 if ub >= ua else -1
    if total <= L * 1.15:
        return [ua, ub]
    pts = [ua]; pos = 0.0
    first = True
    while True:
        step = L * (1 + jitter * rng.uniform(-1, 1))
        if first and phase:                        # stagger: random first stitch
            step = L * rng.uniform(0.35, 1.0)
            first = False
        if total - (pos + step) < 0.45 * L:       # remainder too short: split the rest evenly
            rest = total - pos
            if rest > L * 1.15:
                pts.append(ua + sgn * (pos + rest / 2))
            break
        pos += step
        pts.append(ua + sgn * pos)
    pts.append(ub)
    return pts


def _drop_close(run):
    """drop needle points closer than 0.3 mm to the previous one (thread breaks); the run
    still ends at its last point"""
    clean = [run[0]]
    for q in run[1:]:
        if math.hypot(q[0] - clean[-1][0], q[1] - clean[-1][1]) >= 0.3:
            clean.append(q)
        elif q is run[-1] and len(clean) > 1:
            clean[-1] = (q[0], q[1], clean[-1][2])
    return clean


def hatch_color(mask, fr, spacing, L, jitter, max_connect, rng, tcost=None, fluffy=False, reach=None, density=None,
                cost_in=None):
    """route one colour. mask: bool image (y,x). Returns list of runs; each run is a
    list of (x_mm, y_mm, kind) with kind in run/conn/travel; runs are separated by
    jump+trim.
    tcost: optional travel cost per pixel (y,x) outside this colour (np.inf = never):
    travel may then pass under areas sewn later or over narrow gaps, so separate
    pieces of one colour are joined without a trim.
    fluffy: random satin (--random-satin) is on: the row ends reach a random way out
    over the edge (or stop short of it) and the rows are unevenly spaced, so the edges
    are ragged and interlock with the neighbour colour like fur or feathers; the route
    is still planned on the even row ends inside the area. reach: bool image (y,x) the
    row ends may reach into (the whole design, a little grown), so the design keeps its
    size and the fur stays on the inner borders between colours.
    density: optional int image (y,x): a row is sewn over a pixel only when its row number is
    a multiple of the value there (1 = every row, 2 = every other row, ...; 0 = no row), so one
    area can have dense rows in its shadows and sparse ones in its light parts (botanical.py).
    cost_in: optional travel cost image (y,x) inside the mask too (sparse rows do not hide a
    travel stitch); default: cheap inside, cheapest along the edge"""
    from skimage.graph import MCP_Geometric
    import randsatin
    rs = randsatin.params() if fluffy else None
    if rs:
        jitter = max(jitter, 0.5 * rs['jitter'])
    R = fr.rotate(mask.astype(np.int8)) == 1
    h = fr.h
    inset = 0.15
    ragged = min(0.6, 0.25 + jitter)
    # rows
    step = spacing / h
    nrows = int(fr.nv / step)
    off = rng.uniform(0, step)
    vshift = randsatin.spacing_shift(spacing, nrows) / h if rs else np.zeros(nrows)
    segs = []               # (row, j, ua, ub)
    D = fr.rotate(density.astype(np.int16), cval=0) if density is not None else None
    for r in range(nrows):
        j = int(round(off + r * step + vshift[r]))
        if j >= fr.nv:
            break
        row = R[j] if D is None else R[j] & (D[j] > 0) & (r % np.maximum(D[j], 1) == 0)
        for i0, i1 in _runs(row):
            ua = fr.u0 + i0 * h + inset; ub = fr.u0 + (i1 - 1) * h - inset
            if ub - ua > 2.5:            # hand-made look: slightly ragged row ends
                ua += rng.uniform(0, ragged); ub -= rng.uniform(0, ragged)
            if ub - ua >= 0.5:
                segs.append((r, j, ua, ub))
    if not segs:
        return []
    # random satin: how far each row end reaches past (+) or stops short of (-) its end
    ext = np.zeros((len(segs), 2))
    if rs:
        RR = fr.rotate(reach.astype(np.int8)) == 1 if reach is not None else None
        for si, (_, j, ua, ub) in enumerate(segs):
            half = (ub - ua) / 2
            ext[si] = [randsatin.width_shift(half), randsatin.width_shift(half)]
            ext[si] = np.maximum(ext[si], -0.4 * half)       # a row never shrinks to nothing
            if RR is not None:
                # no further out than the design reaches along this row
                row = RR[j]
                ia = int(round((ua - fr.u0) / h)); ib = int(round((ub - fr.u0) / h))
                k = ia
                while k > 0 and row[k - 1]:
                    k -= 1
                ext[si, 0] = min(ext[si, 0], (ia - k) * h)
                k = ib
                while k < len(row) - 1 and row[k + 1]:
                    k += 1
                ext[si, 1] = min(ext[si, 1], (k - ib) * h)
    byrow = {}
    for si, s in enumerate(segs):
        byrow.setdefault(s[0], []).append(si)
    done = np.zeros(len(segs), bool)

    # travel cost: inside only, cheaper close to the edge (travel hides along the border)
    dt = ndi.distance_transform_edt(R) * h
    if cost_in is not None:
        cost = np.where(R, fr.rotate(cost_in, cval=np.inf),
                        np.inf if tcost is None else fr.rotate(tcost, cval=np.inf))
    elif tcost is None:
        cost = np.where(R, 1.0 + 3.0 * np.minimum(dt, 2.0), np.inf)
    else:
        cost = np.where(R, 1.0 + 3.0 * np.minimum(dt, 2.0), fr.rotate(tcost, cval=np.inf))
    lbl, _ = ndi.label(np.isfinite(cost))
    visible = ~R & (cost >= 5.0) & np.isfinite(cost)    # over sewn colours or bare fabric
    if cost_in is not None:
        visible = (cost >= 5.0) & np.isfinite(cost)      # sparse rows: travel inside shows too
    short_under = ~R & (cost == SHORT_UNDER_COST)        # --travel-under short: under a line, briefly
    boxes = ndi.find_objects(lbl)
    mcps = {}           # piece label -> its MCP_Geometric (travel_path)

    def vpos(j):
        return fr.v0 + j * h

    def uv_idx(u, v):
        return (int(np.clip(round((v - fr.v0) / h), 0, fr.nv - 1)),
                int(np.clip(round((u - fr.u0) / h), 0, fr.nu - 1)))

    def snap_inside(p):
        j, i = p
        if R[j, i]:
            return p
        win = R[max(0, j - 4):j + 5, max(0, i - 4):i + 5]
        ys, xs = np.nonzero(win)
        if len(ys) == 0:
            return p
        k = np.argmin((ys + max(0, j - 4) - j) ** 2 + (xs + max(0, i - 4) - i) ** 2)
        return (ys[k] + max(0, j - 4), xs[k] + max(0, i - 4))

    def straight_ok(a, b):
        n = max(2, int(np.hypot(*(np.subtract(a, b))) / h) + 1)
        uu = np.linspace(a[0], b[0], n); vv = np.linspace(a[1], b[1], n)
        jj = np.clip(np.round((vv - fr.v0) / h).astype(int), 0, fr.nv - 1)
        ii = np.clip(np.round((uu - fr.u0) / h).astype(int), 0, fr.nu - 1)
        return R[jj, ii].mean() >= 0.97

    def has_open(si, d):
        r, _, ua, ub = segs[si]
        return any(not done[c] and segs[c][2] <= ub and segs[c][3] >= ua for c in byrow.get(r + d, []))

    def ends(si):
        r, j, ua, ub = segs[si]
        return (ua, vpos(j)), (ub, vpos(j))

    runs = []
    cur = []                 # current run: list of (u, v, kind)

    def ext_end(si, left_end):
        r, j, ua, ub = segs[si]
        return (ua - ext[si, 0], vpos(j)) if left_end else (ub + ext[si, 1], vpos(j))

    def emit_seg(si, from_left):
        r, j, ua, ub = segs[si]
        a, b = (ua, ub) if from_left else (ub, ua)
        v = vpos(j)
        if rs:
            a = ext_end(si, from_left)[0]; b = ext_end(si, not from_left)[0]
            if math.hypot(cur[-1][0] - a, cur[-1][1] - v) >= 0.3:
                cur.append((a, v, 'run'))     # arrived at the inside end: reach out first
        us = row_stitches(a, b, L, jitter, rng)
        for u in us[1:]:
            cur.append((u, v, 'run'))
        done[si] = True
        return (b, v), (not from_left)

    def add_line(a, b, kind, maxlen):
        n = max(1, int(math.ceil(math.hypot(b[0] - a[0], b[1] - a[1]) / maxlen)))
        for t in np.linspace(0, 1, n + 1)[1:]:
            cur.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, kind))

    def travel_path(a, targets):
        """geodesic from a to the nearest of targets (dict idx->(u,v)); returns
        (target key, [(u,v)...]) or (None, None) if unreachable"""
        start = snap_inside(uv_idx(*a))
        tgt = {}
        for key, p in targets.items():
            tgt.setdefault(snap_inside(uv_idx(*p)), key)
        comp = lbl[start]
        if comp == 0:
            return None, None
        sl = boxes[comp - 1]
        oj, oi = sl[0].start, sl[1].start
        sub = cost[sl]
        tl = {(q[0] - oj, q[1] - oi): key for q, key in tgt.items()
              if sl[0].start <= q[0] < sl[0].stop and sl[1].start <= q[1] < sl[1].stop}
        if not tl:
            return None, None
        m = mcps.get(comp)
        if m is None:      # setting up the search costs more than one search: once per piece
            m = mcps[comp] = MCP_Geometric(sub)
        costs, _ = m.find_costs([(start[0] - oj, start[1] - oi)], list(tl), find_all_ends=False)
        best = min(tl, key=lambda q: costs[q])
        if not np.isfinite(costs[best]):
            return None, None
        tgt = tl
        path = np.array(m.traceback(best), float) + (oj, oi)
        pi = path.astype(int)
        if visible[pi[:, 0], pi[:, 1]].sum() * h > MAX_VISIBLE_TRAVEL:
            return None, None             # would show as a long stray line: jump instead
        if short_under[pi[:, 0], pi[:, 1]].sum() * h > MAX_UNDER_TRAVEL:
            return None, None
        uv = np.c_[fr.u0 + path[:, 1] * h, fr.v0 + path[:, 0] * h]
        uv = outlines.rdp(outlines.smooth(uv, 1.0) if len(uv) > 3 else uv, 0.12)
        return tgt[best], uv

    # start: top-most row, left end
    si = 0
    pos = ends(si)[0]
    cur.append((pos[0], pos[1], 'start'))
    left = True
    direction = 1
    while True:
        pos, left_next = emit_seg(si, left)
        pos_out = pos
        if rs:          # plan from the even row end inside the area
            pos = ends(si)[0 if left_next else 1]
        r = segs[si][0]
        ua, ub = segs[si][2], segs[si][3]
        nxt = None
        for d in (direction, -direction):
            cands = [c for c in byrow.get(r + d, []) if not done[c]
                     and segs[c][2] <= ub + spacing * 2 and segs[c][3] >= ua - spacing * 2]
            best = None
            for c in cands:
                e = ends(c)
                p = e[0] if left_next else e[1]          # the end on the side we are on
                dd = math.hypot(p[0] - pos[0], p[1] - pos[1])
                if best is None or dd < best[0]:
                    best = (dd, c, p)
            if best and best[0] <= max(3 * spacing, 2 * L, 6.0) and straight_ok(pos, best[2]):
                nxt = best; direction = d
                break
        if nxt:
            if rs:      # edge to edge, like the zig-zag of a satin
                add_line(pos_out, ext_end(nxt[1], left_next), 'conn', L)
            else:
                add_line(pos, nxt[2], 'conn', L)
            si = nxt[1]; left = left_next
            continue
        if done.all():
            break
        if rs and math.hypot(pos_out[0] - pos[0], pos_out[1] - pos[1]) >= 0.3:
            add_line(pos_out, pos, 'conn', L)     # back along the row just sewn
        # no direct continuation: travel along the inside to the nearest open row end
        here = lbl[snap_inside(uv_idx(*pos))]
        targets = {}; tdir = {}
        open_ = np.flatnonzero(~done)
        for c in open_:
            # only rows at the top or bottom of an unsewn strip, so the strip is
            # finished in one go instead of being entered in the middle
            up, dn = has_open(c, -1), has_open(c, 1)
            if up and dn:
                continue
            e = ends(c)
            for side, p in ((True, e[0]), (False, e[1])):
                if here == 0 or lbl[snap_inside(uv_idx(*p))] == here:
                    targets[(c, side)] = p
                    tdir[c] = 1 if not up else -1
        if not targets:
            for c in open_:
                e = ends(c)
                for side, p in ((True, e[0]), (False, e[1])):
                    if here == 0 or lbl[snap_inside(uv_idx(*p))] == here:
                        targets[(c, side)] = p; tdir[c] = 1
        key = None
        if targets:
            key, path = travel_path(pos, targets)
        if key is not None:
            prev = pos
            for q in list(path[1:]) + [ends(key[0])[0 if key[1] else 1]]:
                add_line(prev, q, 'travel', 2.0)
                prev = q
            si, left = key[0], key[1]
            direction = tdir[si]
            continue
        # different piece: nearest open end (euclidean); short gap -> stitch, else jump
        best = None
        for c in np.flatnonzero(~done):
            e = ends(c)
            for side, p in ((True, e[0]), (False, e[1])):
                dd = math.hypot(p[0] - pos[0], p[1] - pos[1])
                if best is None or dd < best[0]:
                    best = (dd, c, side, p)
        dd, c, side, p = best
        if dd <= max_connect:
            add_line(pos, p, 'conn', L)
        else:
            runs.append(cur)
            cur = [(p[0], p[1], 'start')]
        si, left = c, side
        direction = 1
    runs.append(cur)
    # to x, y
    out = []
    for run in runs:
        uv = np.array([(u, v) for u, v, _ in run])
        xy = fr.to_xy(uv[:, 0], uv[:, 1])
        out.append([(x, y, k) for (x, y), (_, _, k) in zip(xy, run)])
    return out


def order_runs(runs, start):
    """nearest-neighbour order of the runs of one colour (runs can be reversed)"""
    left = list(range(len(runs))); out = []; p = np.asarray(start)
    while left:
        best = None
        for i in left:
            for rev in (False, True):
                q = runs[i][-1 if rev else 0]
                d = math.hypot(q[0] - p[0], q[1] - p[1])
                if best is None or d < best[0]:
                    best = (d, i, rev)
        _, i, rev = best
        r = runs[i]
        if rev:
            r = r[::-1]
            kinds = [k for _, _, k in r]
            # kinds belong to the stitch ending at each point: shift by one when reversing
            kinds = ['start'] + kinds[:-1]
            kinds = [k if k != 'start' or j == 0 else 'run' for j, k in enumerate(kinds)]
            r = [(x, y, k) for (x, y, _), k in zip(r, kinds)]
        out.append(r); left.remove(i); p = np.asarray(r[-1][:2])
    return out


# ----------------------------------------------------------------------------
# 5. build
# ----------------------------------------------------------------------------
def interleave_base(base_runs, runs, m, tcost, ppmm, pos):
    """base and hand stitches of one colour, piece by piece: the base of a piece, then its hand
    stitches, then the next piece. Runs are joined by travel inside the colour (the hand stitches
    cover it) or where tcost allows; only the rest are trims. All bases first and then all hand
    stitches would cross every piece twice and double the trims."""
    lab, _ = ndi.label(m, structure=np.ones((3, 3)))
    h, w = m.shape

    def pid(r):
        x, y = r[0][0], r[0][1]
        return int(lab[min(h - 1, max(0, int(y * ppmm))), min(w - 1, max(0, int(x * ppmm)))])

    groups = {}
    for i, rs in enumerate((base_runs, runs)):
        for r in rs:
            groups.setdefault(pid(r), ([], []))[i].append(r)
    out, p, left = [], tuple(pos), set(groups)
    links = {}            # _link cache: m and tcost stay the same here

    def dist(g):
        return min(math.hypot(r[e][0] - p[0], r[e][1] - p[1]) for r in groups[g][0] + groups[g][1] for e in (0, -1))
    while left:
        g = min(left, key=dist)
        left.discard(g)
        seq = []
        for part in groups[g]:
            if part:
                part = order_runs(part, p)
                seq += part
                p = tuple(part[-1][-1][:2])
        for r in seq:
            if out:
                link = _link(out[-1][-1][:2], r[0][:2], m, tcost, ppmm, links)
                if link is not None:
                    out[-1] = out[-1] + [(x, y, 'travel') for x, y in link[1:-1]] + \
                        [(r[0][0], r[0][1], 'travel')] + list(r[1:])
                    continue
            out.append(list(r))
    return out


def _link(a, b, mask, tcost, ppmm, cache=None):
    """travel path (x, y mm points) from a to b inside mask (cheap: hidden under the hand
    stitches of the same colour) or where tcost allows; None when it would show.
    cache: a dict kept by the caller while mask and tcost stay the same: the cost image and its
    search are set up once (that takes longer than a search)"""
    from skimage.graph import MCP_Geometric
    if cache is not None and 'cost' in cache:
        cost = cache['cost']
    else:
        cost = np.where(mask, 1.0, np.inf if tcost is None else tcost)
        if cache is not None:
            cache['cost'] = cost
    h, w = mask.shape
    pa = (min(h - 1, max(0, int(a[1] * ppmm))), min(w - 1, max(0, int(a[0] * ppmm))))
    pb = (min(h - 1, max(0, int(b[1] * ppmm))), min(w - 1, max(0, int(b[0] * ppmm))))
    if not (np.isfinite(cost[pa]) and np.isfinite(cost[pb])):
        return None
    if cache is not None:
        mcp = cache.get('mcp')
        if mcp is None:
            mcp = cache['mcp'] = MCP_Geometric(cost)
    else:
        mcp = MCP_Geometric(cost)
    costs, _ = mcp.find_costs([pa], [pb], find_all_ends=False)
    if not np.isfinite(costs[pb]):
        return None
    path = np.array(mcp.traceback(pb), float)
    pi = path.astype(int)
    if (cost[pi[:, 0], pi[:, 1]] >= 5.0).sum() / ppmm > MAX_VISIBLE_TRAVEL:
        return None
    if (cost[pi[:, 0], pi[:, 1]] == SHORT_UNDER_COST).sum() / ppmm > MAX_UNDER_TRAVEL:
        return None
    xy = np.c_[(path[:, 1] + 0.5) / ppmm, (path[:, 0] + 0.5) / ppmm]
    xy = outlines.rdp(outlines.smooth(xy, 1.0) if len(xy) > 3 else xy, 0.12)
    out = [tuple(xy[0])]
    for q in xy[1:]:                         # travel stitches no longer than 2 mm
        p = out[-1]
        n = max(1, int(math.ceil(math.hypot(q[0] - p[0], q[1] - p[1]) / 2.0)))
        for t in np.linspace(0, 1, n + 1)[1:]:
            out.append((p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t))
    out[0] = tuple(a); out[-1] = tuple(b)
    return out



WHITE = (255, 255, 255)
WHITE_SMALL = 25.0     # mm2: enclosed white smaller than this is always sewn
WHITE_SPECKS = 0.03    # bigger white is sewn when strokes / spots cover this share of it


def white_inside(args):
    return getattr(args, 'white_inside', 'empty') == 'sew'


def fill_white_inside(cl, palette, under, ppmm, min_area):
    """Bare areas enclosed by the design (the paper between painterly strokes,
    white petals) become a white thread colour, so the stitching is even instead
    of scattered specks with fabric between them. Areas open to the outside stay
    empty. Returns (cl, palette)."""
    occ = cl >= 0
    if under is not None:
        occ = occ | under
    r = max(1, int(round(1.0 * ppmm)))
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    disk = xx * xx + yy * yy <= r * r
    closed = ndi.binary_erosion(ndi.binary_dilation(occ, disk), disk, border_value=0) | occ
    hole = ndi.binary_fill_holes(closed) & ~occ
    # sew small enclosed white, and big white with strokes or spots in it (a flower
    # centre of dashes, a white petal with spots); big clean white enclosed by stems
    # and leaves is background
    hc, n = ndi.label(hole)
    small = WHITE_SMALL * ppmm * ppmm
    for i, sl in enumerate(ndi.find_objects(hc), 1):
        comp = hc[sl] == i
        a = comp.sum()
        if a < small:
            continue
        inside = ndi.binary_fill_holes(comp)
        if (inside & occ[sl]).sum() < WHITE_SPECKS * inside.sum():
            hole[sl][comp] = False
    if hole.sum() < min_area * ppmm * ppmm:
        return cl, palette
    lab = common.rgb_to_lab(palette)
    white = common.rgb_to_lab([WHITE])[0]
    d = np.sqrt(((lab - white) ** 2).sum(-1))
    if d.min() < 8.0:
        c = int(np.argmin(d))             # the palette already has a white
    else:
        palette = np.vstack([palette, np.array([WHITE], int)])
        c = len(palette) - 1
    cl = cl.copy()
    cl[hole] = c
    return cl, palette


def cross_fill(mask, cell, ppmm, pos, passes_of=None):
    """mask as machine cross stitch, crosses of `cell` mm on one grid from the design's corner (so
    every colour lines up): the cells at least half inside. Runs [(x, y, kind)] from crossstitch's
    router, nearest to pos first."""
    import common
    import crossstitch as cs
    px = cell * ppmm
    H, W = mask.shape
    rows, cols = int(H // px), int(W // px)
    if not rows or not cols:
        return []
    ys = (np.arange(rows * 4) + 0.5) / 4 * px
    xs = (np.arange(cols * 4) + 0.5) / 4 * px
    sub = mask[np.minimum(H - 1, ys.astype(int))][:, np.minimum(W - 1, xs.astype(int))]
    own = sub.reshape(rows, 4, cols, 4).mean(axis=(1, 3)) >= 0.5
    if not own.any():
        return []
    cells = np.where(own, 0, -1)
    # passes_of: the size the crosses were chosen at (they keep its light / bold look when grown)
    passes = common.cross_passes(argparse.Namespace(cross_passes='auto'), passes_of or cell)
    hc = cell / 2
    # as "Small crosses" (--mode cross defaults): legs from hole to hole, crosses sharing their corner
    # holes, sewn row by row ("/" along the row, "\\" on the way back)
    geo = (0.0, 0.0)
    start = (int(round(pos[0] / hc)), int(round(pos[1] / hc)))
    pieces, _ = cs.colour_route(cells, 0, np.zeros(own.shape, bool), start, passes,
                                10.0 / (cell * math.sqrt(2)), None, geo, order='rows')
    runs = []
    for pc in pieces:
        r = [((q[0] + o[0]) * hc, (q[1] + o[1]) * hc, 'travel' if k == 'travel' else 'run') for q, k, o in pc]
        if len(r) >= 2:
            r[0] = (r[0][0], r[0][1], 'start')
            runs.append(r)
    return runs


def big_pieces(m, min_area, min_width, ppmm, join=None):
    """the big colour areas of a mixed fill: the pieces of mask m (8-connected) whose wide part (what
    is left after an opening with a disc of min_width mm) covers at least min_area mm2. Long thin
    vines and clusters of small leaves or petals have hardly any wide part, however big they are.
    join (mm, default min_width / 2): pieces of the colour this close (steps of a staircase cut apart by
    the lines of the drawing) count as one area, so one area is never sewn half in each style."""
    import cv2
    lab, n = ndi.label(m, structure=np.ones((3, 3)))
    if not n:
        return np.zeros_like(m)
    r = max(1, int(round(min_width / 2 * ppmm)))
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    wide = cv2.morphologyEx(np.pad(m, r).astype(np.uint8), cv2.MORPH_OPEN, ker)[r:-r, r:-r] > 0
    j = max(1, int(round((min_width / 2 if join is None else join) / 2 * ppmm)))
    kj = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * j + 1, 2 * j + 1))
    near = cv2.morphologyEx(np.pad(m, j).astype(np.uint8), cv2.MORPH_CLOSE, kj)[j:-j, j:-j] > 0
    glab, gn = ndi.label(near | m, structure=np.ones((3, 3)))
    gidx = np.arange(1, gn + 1)
    core = ndi.sum(wide, glab, gidx) / ppmm ** 2
    return m & np.isin(glab, gidx[core >= min_area])


def build(args):
    st = STYLES[args.hand_style]
    spacing = args.spacing or st['spacing']
    L = args.hand_stitch or st['stitch']
    jitter = st['jitter'] if args.jitter is None else max(0.0, min(0.6, args.jitter))
    ppmm = min(float(args.ppmm), 12.0)
    if spacing < 0.2 or L < 0.8:
        raise SystemExit('spacing must be >= 0.2 mm and stitch >= 0.8 mm')
    groups = getattr(args, 'groups', None) or fill_groups(args.input, args.fills_layer)
    under_polys = getattr(args, 'under_polys', None)
    bbox = getattr(args, 'bbox', None)
    hidden_under = False
    if under_polys is None and getattr(args, 'under_lines', 'empty') == 'fill':
        # fills only: the outline layer is not sewn, but its lines and spots are
        # covered by the colours around them instead of leaving bare fabric
        try:
            under_polys, _ = raster.outline_polygons(args.input, args.layer)
        except SystemExit:
            under_polys = None
        if under_polys:
            hidden_under = True
            if bbox is None:
                allp = np.vstack([p for _, ps in groups for p in ps] + list(under_polys))
                bbox = (*allp.min(0), *allp.max(0))
    cl, palette, w_mm, h_mm, under = label_map(groups, args.size, ppmm, max(1, args.colors),
                                               args.min_area, args.grow, args.seed,
                                               bbox, under_polys, close_under=hidden_under,
                                               white_inside=white_inside(args))
    if hidden_under:
        under = None        # nothing is sewn on top: no seam handling for an outline layer
    rng = np.random.default_rng(args.seed)
    fr = Frame(args.angle, cl.shape, ppmm)
    # light to dark (CIELAB L), so dark details end up on top
    order = sorted(range(len(palette)), key=lambda c: -common.rgb_to_lab(palette[c])[0][0])
    cx, cy = w_mm / 2 + 1.0, h_mm / 2 + 1.0
    U = 10.0
    pat = pe.EmbPattern()
    stats = dict(total_mm=0.0, travel_mm=0.0, travel_hidden_mm=0.0, travel_bare_mm=0.0, jumps=0, trims=0, colors=0, runs=0,
                 width_mm=w_mm, height_mm=h_mm, palette=[], double_mm=0.0, bridges=0, bridge_mm=0.0)
    stitch_pts = []; thread_idx = []
    pos = (cx, cy)
    first_block = True
    # narrow gaps of bare fabric that travel stitches may cross (closing of the design)
    import cv2
    r = max(1, int(round(args.max_connect / 2 * ppmm)))
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    filled = (cl >= 0).astype(np.uint8)
    gap = (cv2.morphologyEx(np.pad(filled, r), cv2.MORPH_CLOSE, ker)[r:-r, r:-r] > 0) & (cl < 0)
    base = getattr(args, 'base', 'none') or 'none'
    b_tone = 0.0
    if base != 'none':
        bst = BASES[base]
        b_spacing = getattr(args, 'base_spacing', None) or bst['spacing']
        if b_spacing < 0.2:
            raise SystemExit('base spacing must be >= 0.2 mm')
        b_angle = args.angle if getattr(args, 'base_angle', None) is None else args.base_angle
        fr_base = fr if b_angle == args.angle else Frame(b_angle, cl.shape, ppmm)
        b_tone = BASE_TONES[getattr(args, 'base_tone', 'same') or 'same']
        b_inset = max(0.0, float(getattr(args, 'base_inset', 0.3) or 0.0))
        stats.update(base=base, base_spacing=b_spacing, base_angle=b_angle, base_mm=0.0,
                     base_tone=getattr(args, 'base_tone', 'same') or 'same')
    state = dict(pos=pos, first_block=True, prev=None)
    # mixed fill: the big pieces of a colour cross-hatched, the small ones (flowers, leaves) as above
    x_area = max(0.0, float(getattr(args, 'crosshatch_area', 0.0) or 0.0))
    if x_area > 0:
        x_spacing = float(getattr(args, 'crosshatch_spacing', 1.1) or 1.1)
        if x_spacing < 0.2:
            raise SystemExit('crosshatch spacing must be >= 0.2 mm')
        # the limits are shares of the design, so a design for a bigger hoop splits the same way
        x_cross = max(0.0, float(getattr(args, 'crosshatch_cross', 0.0) or 0.0))
        x_ref = max(0.0, float(getattr(args, 'crosshatch_cross_ref', 0.0) or 0.0))
        x_cross0 = x_cross
        if x_cross > 0 and x_ref > 0:
            x_cross = round(x_cross * max(1.0, max(w_mm, h_mm) / x_ref), 2)
        if x_cross > 0:
            stats['crosshatch_cross'] = x_cross
        if 0 < x_cross < 0.6:
            raise SystemExit('crosshatch cross must be >= 0.6 mm')
        x_width = max(0.0, float(getattr(args, 'crosshatch_width', 5.0) or 0.0)) / 100 * max(w_mm, h_mm)
        x_area = x_area / 100 * w_mm * h_mm
        fr_x1 = Frame(45.0, cl.shape, ppmm)
        fr_x2 = Frame(-45.0, cl.shape, ppmm)
        stats.update(crosshatch_area=x_area, crosshatch_spacing=x_spacing, crosshatch_pieces=0,
                     crosshatch_mm2=0.0)

    def emit_block(runs, col, name, area, later_set, kind=None):
        """one thread colour: runs (lists of (x, y, kind)) joined by lock + trim + jump"""
        if not state['first_block']:
            pat.add_command(pe.COLOR_CHANGE)
        pat.add_thread({'color': (col[0] << 16) | (col[1] << 8) | col[2], 'name': name, 'hex': common.hex_color(col)})
        entry = dict(hex=common.hex_color(col), area_mm2=round(area, 1), runs=len(runs))
        if kind:
            entry[kind] = True
        stats['palette'].append(entry)
        stats['colors'] += 1
        tix = len(stats['palette']) - 1
        prev = None
        for ri, run in enumerate(runs):
            run = _drop_close(run)
            if len(run) < 2:
                continue
            pts = np.array([(x, y) for x, y, _ in run])
            if prev is not None or not state['first_block']:
                if prev is not None:
                    for q in pesio.lock(prev, False):
                        pat.add_stitch_absolute(pe.STITCH, (q[0] - cx) * U, (q[1] - cy) * U)
                    pat.add_command(pe.TRIM)
                    stats['jumps'] += 1; stats['trims'] += 1
                pat.add_stitch_absolute(pe.JUMP, (pts[0][0] - cx) * U, (pts[0][1] - cy) * U)
                stitch_pts.append((pts[0][0], pts[0][1], 'jump')); thread_idx.append(tix)
            pat.add_stitch_absolute(pe.STITCH, (pts[0][0] - cx) * U, (pts[0][1] - cy) * U)
            stitch_pts.append((pts[0][0], pts[0][1], 'start')); thread_idx.append(tix)
            for q in pesio.lock(pts, True):
                pat.add_stitch_absolute(pe.STITCH, (q[0] - cx) * U, (q[1] - cy) * U)
            for (x, y, k), a in zip(run[1:], pts[:-1]):
                pat.add_stitch_absolute(pe.STITCH, (x - cx) * U, (y - cy) * U)
                stitch_pts.append((x, y, k)); thread_idx.append(tix)
                d = math.hypot(x - a[0], y - a[1])
                stats['total_mm'] += d
                if k == 'base':
                    stats['base_mm'] += d
                if k == 'travel':
                    stats['travel_mm'] += d
                    py = min(cl.shape[0] - 1, max(0, int((y + a[1]) / 2 * ppmm)))
                    px = min(cl.shape[1] - 1, max(0, int((x + a[0]) / 2 * ppmm)))
                    below = cl[py, px]
                    if below in later_set:
                        stats['travel_hidden_mm'] += d
                    elif below < 0:
                        stats['travel_bare_mm'] += d
            prev = pts
        if prev is None:
            return
        stats['runs'] += len(runs)
        for q in pesio.lock(prev, False):
            pat.add_stitch_absolute(pe.STITCH, (q[0] - cx) * U, (q[1] - cy) * U)
        pat.add_command(pe.TRIM)
        state['pos'] = tuple(prev[-1])
        state['first_block'] = False

    # random satin: the row ends may reach over the borders between colours, but only
    # a little past the design's outer edge (it keeps its size)
    reach = ndi.binary_dilation(cl >= 0, iterations=max(1, int(round(0.4 * ppmm))))
    for ti, c in enumerate(order):
        m = cl == c
        if not m.any():
            continue
        tcost = None
        if args.hidden_travel:
            later = np.isin(cl, order[ti + 1:])
            earlier = np.isin(cl, order[:ti])
            tcost = np.full(cl.shape, np.inf)
            tcost[gap] = 40.0             # bare fabric: only narrow gaps, very expensive
            tcost[earlier] = 6.0          # on top of colours already sewn: visible, avoid
            if getattr(args, 'travel_under', 'all') == 'all':
                tcost[later] = 1.5        # under colours sewn later: hidden, cheap
            else:                         # light fills (sketch) do not hide a thread: visible
                tcost[later] = 6.0
                # and a darker thread over a clearly lighter colour already sewn (brown over cream
                # icing) shows as a stray line even for a few mm: never there, a trim instead
                lc = common.rgb_to_lab(np.array([palette[c]], float))[0][0]
                pale = [e for e in order[:ti]
                        if common.rgb_to_lab(np.array([palette[e]], float))[0][0] - lc >= PALE_CONTRAST]
                if pale:
                    tcost[np.isin(cl, pale)] = np.inf
            tu = getattr(args, 'travel_under', 'all')
            if under is not None and tu == 'short':
                # a short hop (a few mm) under one line of the outline sewn on top
                tcost[under] = np.minimum(tcost[under], SHORT_UNDER_COST)
            elif under is not None and tu != 'none':
                tcost[under] = np.minimum(tcost[under], 1.5)   # under the outlines sewn last: hidden too
        later_set = set(order[ti + 1:])
        col = tuple(int(v) for v in palette[c])
        area = float(m.sum()) / ppmm ** 2
        base_runs = []
        m_x = None
        if x_area > 0:
            # a colour with a big area is cross-hatched everywhere: one colour, one look (the small
            # steps of a staircase cut apart by the lines match the big ones)
            m_x = m.copy() if big_pieces(m, x_area, x_width, ppmm).any() else np.zeros_like(m)
            if m_x.any():
                m = m & ~m_x
                stats['crosshatch_pieces'] += int(ndi.label(m_x, structure=np.ones((3, 3)))[1])
                stats['crosshatch_mm2'] += float(m_x.sum()) / ppmm ** 2
            else:
                m_x = None
        if base != 'none' and m.any():
            bm = m
            if b_inset > 0:
                bm = ndi.distance_transform_edt(np.pad(m, 1))[1:-1, 1:-1] > b_inset * ppmm
            # tiny pieces need no base (and would only add trims)
            lb, nb = ndi.label(bm)
            if nb:
                sizes = ndi.sum(bm, lb, np.arange(1, nb + 1)) / ppmm ** 2
                bm = np.isin(lb, 1 + np.flatnonzero(sizes >= 4.0))
            if bm.any():
                # travel between base pieces may run anywhere in this colour: the hand stitches cover it
                btc = np.full(cl.shape, np.inf) if tcost is None else tcost.copy()
                btc[m] = 1.5
                base_runs = hatch_color(bm, fr_base, b_spacing, bst['stitch'], 0.12, args.max_connect, rng,
                                        btc)
                base_runs = [[(x, y, 'base' if k == 'run' else k) for x, y, k in r] for r in base_runs if len(r) >= 2]
        runs = hatch_color(m, fr, spacing, L, jitter, args.max_connect, rng, tcost, fluffy=True, reach=reach) \
            if m.any() else []
        if m_x is not None and x_cross > 0:
            # machine crosses on one grid (no base: the crosses cover the fabric themselves)
            runs += cross_fill(m_x, x_cross, ppmm, state['pos'], x_cross0)
            m = m | m_x
        elif m_x is not None:
            # cross-hatching: the -45 rows go first, like a base, then the +45 rows on top
            xtc = np.full(cl.shape, np.inf) if tcost is None else tcost.copy()
            xtc[m_x] = 1.5
            # inset like a base, so the +45 rows on top cover its border
            mx_in = ndi.distance_transform_edt(np.pad(m_x, 1))[1:-1, 1:-1] > 0.3 * ppmm
            lower = hatch_color(mx_in, fr_x2, x_spacing, BASES['light']['stitch'], 0.12, args.max_connect, rng,
                                xtc) if mx_in.any() else []
            base_runs += [[(x, y, 'base' if k == 'run' else k) for x, y, k in r] for r in lower if len(r) >= 2]
            runs += hatch_color(m_x, fr_x1, x_spacing, L, jitter, args.max_connect, rng, tcost, fluffy=True,
                                reach=reach)
            m = m | m_x
        runs = [r for r in runs if len(r) >= 2]
        if not runs and not base_runs:
            continue
        if base_runs and b_tone:
            # base in its own lighter / darker thread, then the hand stitches
            lab = common.rgb_to_lab(np.array([col], float))
            lab[0][0] = float(np.clip(lab[0][0] + b_tone, 5, 97))
            bcol = tuple(int(v) for v in np.clip(common.lab_to_rgb(lab)[0], 0, 255))
            base_runs = order_runs(base_runs, state['pos'])
            emit_block(base_runs, bcol, f'Thread {ti + 1} base', area, later_set | {c}, 'base')
            base_runs = []
        if base_runs:
            runs = interleave_base(base_runs, runs, m, tcost, ppmm, state['pos'])
        else:
            runs = order_runs(runs, state['pos'])
        emit_block(runs, col, f'Thread {ti + 1}', area, later_set)
    first_block = state['first_block']
    if first_block:
        raise SystemExit('nothing to embroider in the fills layer')
    pat.add_command(pe.END)
    stats.update(style=args.hand_style, angle=args.angle, spacing=spacing, hand_stitch=L)
    rgb = np.full(cl.shape + (3,), 255, np.uint8)
    for c in range(len(palette)):
        rgb[cl == c] = palette[c]
    return pat, stitch_pts, thread_idx, stats, cl >= 0, rgb


# ----------------------------------------------------------------------------
# 6. preview
# ----------------------------------------------------------------------------
def preview(stitch_pts, thread_idx, palette_hex, shape, ppmm, path, scale=14, title=None,
            fabric=None, crop_mm=None):
    """thread-like preview: every stitch drawn as an antialiased 0.35 mm line.
    crop_mm: cut the picture to the stitches with this margin of fabric, mm (None = the whole frame)"""
    import cv2
    from PIL import Image, ImageDraw
    h, w = shape
    s = scale
    img = np.zeros((int(h / ppmm * s), int(w / ppmm * s), 3), np.uint8)
    fabric = tuple(fabric or common.LIGHT_FABRIC)
    img[:] = fabric[::-1]
    cols = [tuple(int(hx[i:i + 2], 16) for i in (5, 3, 1)) for hx in palette_hex]   # BGR
    thick = max(1, int(round(0.3 * s)))
    sh = 4
    prev = None
    for (x, y, k), t in zip(stitch_pts, thread_idx):
        p = (int(round(x * s * 16)), int(round(y * s * 16)))
        if prev is not None and k not in ('jump', 'start'):
            c = cols[t]
            dark = tuple(int(v * 0.72) for v in c)
            cv2.line(img, prev, p, dark, thick, cv2.LINE_AA, sh)
            cv2.line(img, prev, p, c, max(1, thick - 2), cv2.LINE_AA, sh)
        prev = p
    if crop_mm is not None:
        ys, xs = np.nonzero((img != np.array(fabric[::-1], np.uint8)).any(-1))
        if len(xs):
            m = int(round(crop_mm * s))
            img = img[max(0, ys.min() - m):ys.max() + m + 1, max(0, xs.min() - m):xs.max() + m + 1]
    im = Image.fromarray(img[:, :, ::-1])
    if title:
        pad = 40
        out = Image.new('RGB', (im.width, im.height + pad), fabric)
        out.paste(im, (0, pad))
        d = ImageDraw.Draw(out)
        dark_bg = sum(fabric) < 3 * 110
        d.text((10, 8), title, fill=(225, 225, 225) if dark_bg else (60, 60, 60))
        x = out.width - 10
        for hx in reversed(palette_hex):
            x -= 26
            d.rectangle([x, 8, x + 20, 28], fill=hx, outline=(90, 90, 90))
        im = out
    im.save(path)


def _both_bbox(groups, opolys):
    allp = np.vstack([p for _, ps in groups for p in ps] + list(opolys))
    return (*allp.min(0), *allp.max(0))


def build_both(args):
    """colour areas (hand-stitch fill) first, then the outlines layer on top as the
    last thread colour; both layers share one frame so they register exactly"""
    import cv2
    groups = fill_groups(args.input, args.fills_layer)
    opolys, _ = raster.outline_polygons(args.input, args.layer)
    bbox = getattr(args, 'bbox', None) or _both_bbox(groups, opolys)   # bbox: one hooping (hooping.py)
    a1 = argparse.Namespace(**vars(args)); a1.bbox = bbox; a1.under_polys = opolys; a1.groups = groups
    pat, sp, ti, stats, mask_f, rgb = build(a1)
    a2 = argparse.Namespace(**vars(args)); a2.bbox = bbox
    # long bridges of the outline thread would show as straight black lines over the colours:
    # the longest become jumps with trims, as many as the trim budget leaves
    if getattr(args, 'max_trims', 0):
        a2.bridge_cuts = max(0, args.max_trims - stats['jumps'])
    if getattr(args, 'travel_under', 'all') != 'all':
        # light fills (sketch): a dark bridge shows over the pale hatching from 1.5 mm on
        a2.bridge_cut_min = LIGHT_FILL_BRIDGE
    if getattr(args, 'outline_match', 'off') != 'off':
        import outlinecolour
        if args.outline_match == 'same':
            lines, st_o = outlinecolour.sew_inside(a2, pat, sp, ti, stats, rgb, mask_f, getattr(args, 'max_trims', 0))
        else:
            lines, st_o = outlinecolour.append(a2, pat, sp, ti, stats, rgb, mask_f, getattr(a2, 'bridge_cuts', 0))
        _outline_stats(stats, st_o)
        return pat, sp, ti, stats, mask_f | lines, rgb
    memo = getattr(args, '_fit_memo', None)
    if memo is not None:
        # the trim budget builds again with only the small colour pieces merged: the outline graph
        # is the same every time (its bridges are added when it is sewn, on a copy)
        import copy
        if 'outline_graph' not in memo:
            memo['outline_graph'] = outlines.build_graph(a2)
        pat_o, sp_o, st_o, mask_o = outlines.build(a2, copy.deepcopy(memo['outline_graph']))
    else:
        pat_o, sp_o, st_o, mask_o = outlines.build(a2)
    col = common.parse_hex(args.outline_color)
    ival = (col[0] << 16) | (col[1] << 8) | col[2]
    # append the outline pattern as the last colour block (same centre: same bbox)
    while pat.stitches and (pat.stitches[-1][2] & pe.COMMAND_MASK) == pe.END:
        pat.stitches.pop()
    pat.add_command(pe.COLOR_CHANGE)
    for th in pat_o.threadlist:
        pat.add_thread({'color': ival, 'name': 'Outline', 'hex': common.hex_color(col)})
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
    lines = cv2.resize(mask_o.astype(np.uint8), (rgb.shape[1], rgb.shape[0]),
                       interpolation=cv2.INTER_AREA) > 0
    rgb[lines] = col
    stats['palette'].append(dict(hex=common.hex_color(col), area_mm2=0.0, runs=st_o['runs'], outline=True))
    stats['colors'] += 1
    _outline_stats(stats, st_o)
    return pat, sp, ti, stats, mask_f | (cv2.resize(mask_o.astype(np.uint8), (rgb.shape[1], rgb.shape[0])) > 0), rgb


def _outline_stats(stats, st_o):
    stats['fill_jumps'] = stats['jumps']
    stats['outline_jumps'] = st_o['jumps']
    stats['jumps'] += st_o['jumps']; stats['trims'] += st_o['trims']
    stats['outline_mm'] = st_o['total_mm']
    stats['bridges'] = st_o.get('bridges', 0); stats['bridge_mm'] = st_o.get('bridge_mm', 0.0)
    stats['double_mm'] = st_o.get('double_mm', 0.0)


def _build_any(args):
    import budget
    if getattr(args, 'mode', 'handfill') == 'both':
        # the colours first; the trims they leave go to cutting the outline's long bridges (build_both)
        res, _ = budget.fit(build_both, args, lambda r: r[3]['fill_jumps'])
    else:
        res, _ = budget.fit(build, args, lambda r: r[3]['jumps'])
    return res


def convert(svg_path, **options):
    """library entry point (same shape as svg2pes.convert): returns dict(pes, stats,
    stitch_pts, thread_idx, palette, mask, rgb)"""
    opts, args = svg2pes.mode_args(svg_path, options)
    pat, sp, ti, stats, mask, rgb = _build_any(args)
    return pesio.mode_result(pat, stats, opts['threads'], sp, ti, mask, rgb, min(float(opts['ppmm']), 12.0))


def run_cli(args):
    svg2pes.cli_paths(args, ('_both.pes' if args.mode == 'both' else '_hand.pes'))
    pat, sp, ti, stats, mask, rgb = _build_any(args)
    pesio.save_pes(pat, stats, args.output, args.threads)
    pal = [p['hex'] for p in stats['palette']]
    print(f"wrote {args.output}")
    print(f"  size {stats['bbox_mm'][0]:.1f} x {stats['bbox_mm'][1]:.1f} mm, {stats['stitches']} stitches, "
          f"{stats['colors']} colours {' '.join(pal)}")
    print(f"  style {stats['style']}, angle {stats['angle']:g} deg, rows {stats['spacing']:g} mm, "
          f"stitch {stats['hand_stitch']:g} mm; median {stats['median_len']:.2f} mm, max {stats['max_len']:.2f} mm")
    if 'outline_jumps' in stats:
        print(f"  outlines on top ({args.line}): {stats['outline_mm'] / 10:.1f} cm, "
              f"jumps+trims {stats['outline_jumps']}")
    print(f"  jumps+trims inside colours: {stats['jumps']}, travel stitches {stats['travel_mm'] / 10:.1f} cm "
          f"({stats['travel_hidden_mm'] / 10:.1f} cm hidden under later colours)")
    for p in stats['palette']:
        print(f"    {p['hex']}  {p['area_mm2'] / 100:.1f} cm2, pieces {p['runs']}")
    pesio.print_threads(stats)
    if args.preview:
        ppmm = min(float(args.ppmm), 12.0)
        preview(sp, ti, pal, mask.shape, ppmm, args.preview, fabric=common.preview_fabric(args),
                title=f"{os.path.basename(args.output)}: {stats['stitches']} st, "
                      f"{stats['colors']} colours, {stats['jumps']} trims")
        print(f"preview {args.preview}")


def main():
    svg2pes.module_main('handfill', __doc__)


if __name__ == '__main__':
    main()
