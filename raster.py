"""
raster.py - read the shapes of one SVG layer and rasterise them (pure Python, no cairo):
the first step of every stitch mode, which also fixes the frame (scale and centre) of the design.
"""
import collections
import hashlib
import threading

import numpy as np
from skimage import morphology as _morph

import common

def remove_small_objects(m, max_size):
    try:
        return _morph.remove_small_objects(m, max_size=max_size)
    except TypeError:                      # scikit-image < 0.26
        return _morph.remove_small_objects(m, min_size=max_size + 1)


def remove_small_holes(m, max_size):
    try:
        return _morph.remove_small_holes(m, max_size=max_size)
    except TypeError:
        return _morph.remove_small_holes(m, area_threshold=max_size + 1)

# ----------------------------------------------------------------------------
# 1. read the outlines layer and rasterise it (pure Python, no cairo needed)
# ----------------------------------------------------------------------------
# Reading and flattening the paths of a big SVG takes seconds, and one conversion reads the
# same layer many times (every build that the trim budget repeats, the frame, the clean-up),
# so the result is kept per file content: a changed file (same path, new text) is read again.
_READ_CACHE = collections.OrderedDict()
_READ_CACHE_SIZE = 16
_READ_LOCK = threading.Lock()


def cached_read(kind, svg_path, args, read):
    """read(svg_path, *args), remembered by (kind, file content, args); the caller gets
    copies of the arrays, so changing them does not change what is remembered"""
    with open(svg_path, 'rb') as f:
        digest = hashlib.sha1(f.read()).hexdigest()
    key = (kind, digest) + tuple(args)
    with _READ_LOCK:
        hit = _READ_CACHE.get(key)
        if hit is not None:
            _READ_CACHE.move_to_end(key)
    if hit is None:
        hit = read(svg_path, *args)
        with _READ_LOCK:
            _READ_CACHE[key] = hit
            while len(_READ_CACHE) > _READ_CACHE_SIZE:
                _READ_CACHE.popitem(last=False)
    return _copy(hit)


def _copy(x):
    if isinstance(x, np.ndarray):
        return x.copy()
    if isinstance(x, (list, tuple)):
        return type(x)(_copy(v) for v in x)
    return x


_NUM = r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?'
_POLY_RING = None


def flatten_polygon_d(d, tol):
    """the sub-paths of a path made only of straight lines ("M x,y L x,y ... Z", absolute, as
    sketchprep and layers write them), flattened exactly as svgelements Path.npoint does it
    (the same floats), without building a Python object per segment: a traced drawing has
    hundreds of thousands. None when d has anything else (svgelements reads it then)."""
    import re
    global _POLY_RING
    if _POLY_RING is None:
        pt = rf'\s*({_NUM})\s*,\s*({_NUM})\s*'
        _POLY_RING = (re.compile(rf'\s*M{pt}((?:L?{pt})*)Z\s*'), re.compile(rf'L?{pt}'))
    ring, line = _POLY_RING
    out, pos = [], 0
    while pos < len(d):
        m = ring.match(d, pos)
        if m is None:
            return None if d[pos:].strip() else out
        pos = m.end()
        start = (float(m.group(1)), float(m.group(2)))
        pts = [start] + [(float(a), float(b)) for a, b in line.findall(m.group(3))]
        pts.append(start)                       # Z: back to the start (its Close segment)
        q = np.array(pts, float)
        dx = q[1:, 0] - q[:-1, 0]; dy = q[1:, 1] - q[:-1, 1]
        lengths = np.sqrt(dx * dx + dy * dy)   # Point.distance of every Line / Close
        total = sum(lengths.tolist())          # Python's sum, as svgelements adds them (3.12+ compensates)
        if not total or total < 1e-6:
            continue
        n = max(4, int(total / tol))
        positions = np.linspace(0, 1, n)
        bounds = np.concatenate([[0.0], np.cumsum(lengths / total)])      # segment starts, in turn
        xy = np.empty((n, 2), float)
        i = np.searchsorted(bounds, positions, side='right') - 1          # bounds[i] <= p < bounds[i+1]
        ok = i < len(lengths)
        i_ = np.minimum(i, len(lengths) - 1)
        s0 = bounds[i_]; dseg = bounds[i_ + 1] - s0
        with np.errstate(invalid='ignore', divide='ignore'):
            t = np.where(dseg == 0, 0.0, (positions - s0) / np.where(dseg == 0, 1.0, dseg))
        a = q[i_]; b = q[i_ + 1]
        # np.interp(t, [0, 1], [a, b]) as Line.npoint computes it
        x = np.where(t == 1, b[:, 0], (b[:, 0] - a[:, 0]) * t + a[:, 0])
        y = np.where(t == 1, b[:, 1], (b[:, 1] - a[:, 1]) * t + a[:, 1])
        xy[:, 0] = np.where(ok, x, np.nan); xy[:, 1] = np.where(ok, y, np.nan)
        xy[positions == 1] = q[-1]
        out.append(xy)
    return out


def outline_polygons(svg_path, layer, tol=0.5):
    """all sub-paths of the paths inside layer <g id=layer>, flattened to polygons in
    SVG user units (transforms applied); a path drawn as a stroke (fill="none", a centre
    line and its width) gives the outline of that stroke. Returns list of (N,2) arrays."""
    return cached_read('outline_polygons', svg_path, (layer, tol), _outline_polygons)


def _outline_polygons(svg_path, layer, tol):
    import xml.etree.ElementTree as ET
    from svgelements import Path, Matrix
    import layers
    root = ET.parse(svg_path).getroot()
    vb = root.get('viewBox')
    vb = [float(v) for v in vb.replace(',', ' ').split()] if vb else None
    polys, paths, strokes = [], [], []        # paths: the slice of polys that came from each filled path

    def walk(el, m, inside, plain, st):
        st = {**st, **{k: v for k, v in layers._style(el).items() if k in ('fill', 'stroke', 'stroke-width')}}
        t = el.get('transform')
        if t:
            m = Matrix(t) * m
            plain = False
        if common.local_tag(el.tag) == 'g' and el.get('id') == layer:
            inside = True
        if inside and common.local_tag(el.tag) == 'path' and el.get('d'):
            first = len(polys)
            stroke = st.get('fill') == 'none' and st.get('stroke', 'none') != 'none'
            fast = flatten_polygon_d(el.get('d'), tol) if plain and not stroke else None
            if fast is not None:
                polys.extend(fast)
                paths.append((first, len(polys)))
                return
            p = Path(el.get('d')) * m
            p.reify()                         # apply the transform (as_subpaths ignores it)
            for sp in p.as_subpaths():
                sp = Path(sp)
                L = sp.length(error=1e-3)
                if not L or L < 1e-6:
                    continue
                n = max(4, int(L / tol))
                pts = np.asarray(sp.npoint(np.linspace(0, 1, n)), float).reshape(-1, 2)
                if stroke:
                    width = layers._num(st.get('stroke-width'), 1.0) * abs(m.determinant) ** 0.5
                    strokes.append((pts, width))
                else:
                    polys.append(pts)
            if not stroke:
                paths.append((first, len(polys)))
        for c in el:
            walk(c, m, inside, plain, st)

    walk(root, Matrix(), False, True, {})
    if strokes:
        # the ink is the sum of the windings: a stroke must run round the same way as the shapes it touches
        for a, b in paths:
            areas = [_ring_area(p) for p in polys[a:b]]
            if areas and max(areas, key=abs) < 0:
                polys[a:b] = [p[::-1] for p in polys[a:b]]
        polys.extend(_stroke_rings(strokes))
    if not polys:
        raise SystemExit(f'layer "{layer}" not found or empty')
    return polys, vb


def _ring_area(p):
    return 0.5 * float(np.sum(p[:-1, 0] * p[1:, 1] - p[1:, 0] * p[:-1, 1]))


def _stroke_rings(strokes):
    """[(points, width)] -> the rings round the strokes (round ends), outer ones with a
    positive area and holes with a negative one"""
    from shapely.geometry import LineString
    from shapely.geometry.polygon import orient
    from shapely.ops import unary_union
    u = unary_union([LineString(p).buffer(w / 2, quad_segs=4) for p, w in strokes if w > 0])
    out = []
    for g in getattr(u, 'geoms', [u]):
        if g.is_empty:
            continue
        g = orient(g, 1.0)
        out += [np.asarray(r.coords, float) for r in [g.exterior, *g.interiors]]
    return out


def fill_nonzero(polys, x0, y0, s, w, h):
    """rasterise polygons with the SVG non-zero rule: every sub-path adds +1 or
    -1 (by its direction) to the winding count; ink where count != 0."""
    import cv2
    acc = np.zeros((h, w), np.int16)
    for p in polys:
        q = (p - (x0, y0)) * s
        area = 0.5 * np.sum(q[:-1, 0] * q[1:, 1] - q[1:, 0] * q[:-1, 1])
        if abs(area) < 1e-9:
            continue
        bx0, by0 = np.floor(q.min(0)).astype(int); bx1, by1 = np.ceil(q.max(0)).astype(int) + 1
        bx0, by0 = max(bx0, 0), max(by0, 0); bx1, by1 = min(bx1, w), min(by1, h)
        if bx1 <= bx0 or by1 <= by0:
            continue
        tile = np.zeros((by1 - by0, bx1 - bx0), np.uint8)
        pts = np.round((q - (bx0, by0)) * 16).astype(np.int32)
        cv2.fillPoly(tile, [pts], 1, lineType=cv2.LINE_8, shift=4)
        acc[by0:by1, bx0:bx1] += np.int16(1 if area > 0 else -1) * tile
    return acc != 0


# the frame of the latest conversion on this thread: (xc, yc, scale) = the SVG point at
# the design's centre and mm per SVG unit; PES (x, y) = (svg - (xc, yc)) * scale * 10.
# Set by rasterize() and handfill.label_map(), which every mode frames its design with;
# the site uses it to find the SVG shape under a tap on the embroidery preview
FRAME = threading.local()


def rasterize(svg_path, layer, size_mm, ppmm, bbox=None):
    """bbox: (x0, y0, x1, y1) in SVG units, to share one frame with another layer"""
    polys, vb0 = outline_polygons(svg_path, layer)
    if bbox is None:
        allp = np.vstack(polys)
        x0, y0 = allp.min(0); x1, y1 = allp.max(0)
    else:
        x0, y0, x1, y1 = bbox
    scale = size_mm / max(x1 - x0, y1 - y0)          # mm per svg unit
    FRAME.last = ((x0 + x1) / 2, (y0 + y1) / 2, scale)
    pad = 1.0 / scale                                   # 1 mm margin
    s = scale * ppmm                                    # px per svg unit
    w = int(round((x1 - x0 + 2 * pad) * s)); h = int(round((y1 - y0 + 2 * pad) * s))
    mask = fill_nonzero(polys, x0 - pad, y0 - pad, s, w, h)
    return mask, (x1 - x0) * scale, (y1 - y0) * scale
