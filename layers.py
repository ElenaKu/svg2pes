"""
layers.py - make any SVG fit the layer layout the converter expects.

The converter reads three layers: "background" (not sewn, unless it is a colour of a
full-bleed picture: handfill.sewn_background), "fills" (colour
areas) and "outlines" (the line art, as filled thin shapes). Many SVGs do not
have them: a drawing with no layers at all, one where the lines are strokes,
or one that only has "fills". prepare() checks the layers a conversion needs
and, when one is missing, writes a reorganized copy of the SVG:

  background  shapes in a "background" layer, plus any filled shape that
              covers most of the canvas (a page-sized rectangle)
  fills       the "fills" layer if there is one, otherwise every other filled
              shape; rect, circle, ellipse, polygon, line and polyline are
              turned into paths; transforms are applied
  outlines    the "outlines" layer if there is one, otherwise it is derived
              (--outline-source):
                strokes  stroked shapes, turned into filled thin shapes
                ink      near-black fills (the line art and solid black spots
                         of a coloured drawing traced into flat colours)
                edges    the borders between colour areas (and around them)
                auto     strokes if there are any, else ink, else edges

The ink fills are kept in "fills" as well, so the colour modes still sew them.
Pure Python (svgelements, numpy, OpenCV, shapely): runs in the browser too.
"""
import math
import os
import re
import tempfile
import xml.etree.ElementTree as ET

import numpy as np

import common

SVG_NS = 'http://www.w3.org/2000/svg'
INK_NS = 'http://www.inkscape.org/namespaces/inkscape'
STANDARD = ('background', 'fills', 'outlines')
OUTLINE_SOURCES = ('auto', 'strokes', 'ink', 'edges')
SHAPES = {'path', 'rect', 'circle', 'ellipse', 'polygon', 'polyline', 'line'}
SKIP = {'defs', 'clipPath', 'mask', 'symbol', 'marker', 'pattern', 'metadata', 'title', 'desc',
        'style', 'script', 'linearGradient', 'radialGradient', 'filter', 'namedview'}
INHERITED = ('fill', 'stroke', 'stroke-width', 'visibility', 'fill-rule')
INK_L, INK_CHROMA = 15.0, 30.0    # CIELAB: darker and greyer than this counts as ink
INK_L_DARK, INK_L_GAP = 25.0, 15.0  # or: the darkest colour, if this dark and this far below the rest
BACKGROUND_COVER = 0.85           # a filled shape covering this much of the canvas
EDGE_PX = 1200                    # raster size (long side) for the edges source
LINE_FRAC = 0.0035                # outline width as a share of the long side (~0.33 mm at 95 mm)


def _style(el):
    """presentation attributes, overridden by the style attribute"""
    d = {k: el.get(k) for k in INHERITED + ('display', 'opacity', 'fill-opacity', 'stroke-opacity')
         if el.get(k) is not None}
    for part in (el.get('style') or '').split(';'):
        if ':' in part:
            k, v = part.split(':', 1)
            d[k.strip()] = v.strip()
    return d


def _color(v, paints=None, plain=None):
    """(r, g, b) or None for none / unknown. A gradient fill url(#id) takes the
    plain colour inherited from the parent (a traced drawing puts each gradient
    path in a group of its flat colour), else the gradient's mean stop colour
    from paints ({id: rgb}); without either it is None"""
    if v is None:
        return None
    v = v.strip()
    if v.startswith('url('):
        if plain is not None:
            c = _color(plain)
            if c is not None:
                return c
        m = re.match(r'url\(\s*[\'"]?#([^)\'"\s]+)', v)
        return (paints or {}).get(m.group(1)) if m else None
    if v in ('none', 'transparent', ''):
        return None
    from svgelements import Color
    try:
        c = Color(v)
    except Exception:  # noqa: BLE001
        return None
    if c.value is None or c.alpha == 0:
        return None
    return (c.red, c.green, c.blue)


def _num(v, default=0.0):
    m = re.match(r'\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)', v or '')
    return float(m.group(1)) if m else default


class Item:
    """one visible shape: its path (transforms applied), colours and layer"""
    __slots__ = ('path', 'fill', 'stroke', 'width', 'layers', 'order', '_polys', 'el')

    def __init__(self, path, fill, stroke, width, layers, order, el=None):
        self.path, self.fill, self.stroke, self.width = path, fill, stroke, width
        self.layers, self.order, self._polys, self.el = layers, order, None, el

    def polys(self, tol):
        """[(points (N,2), closed)] flattened sub-paths"""
        if self._polys is None:
            from svgelements import Path, Close
            out = []
            for sp in self.path.as_subpaths():
                sp = Path(sp)
                L = sp.length(error=1e-3)
                if not L or L < 1e-9:
                    continue
                n = max(4, int(L / tol))
                pts = np.asarray(sp.npoint(np.linspace(0, 1, n)), float).reshape(-1, 2)
                closed = any(isinstance(s, Close) for s in sp)
                out.append((pts, closed))
            self._polys = out
        return self._polys

    def bbox(self, tol):
        pts = [p for p, _ in self.polys(tol)]
        if not pts:
            return None
        a = np.vstack(pts)
        return np.array([a.min(0), a.max(0)])

    def area(self, tol):
        a = 0.0
        for p, _ in self.polys(tol):
            a += 0.5 * np.sum(p[:-1, 0] * p[1:, 1] - p[1:, 0] * p[:-1, 1]
                              ) + 0.5 * (p[-1, 0] * p[0, 1] - p[0, 0] * p[-1, 1])
        return abs(a)


def _paints(root):
    """{gradient id: (r, g, b)}: the offset-weighted mean of its stop colours
    (following href to a gradient that holds the stops)"""
    grads = {}
    for el in root.iter():
        if common.local_tag(el.tag) in ('linearGradient', 'radialGradient') and el.get('id'):
            grads[el.get('id')] = el
    out = {}

    def stops(el, seen):
        st = []
        for s in el:
            if common.local_tag(s.tag) != 'stop':
                continue
            sty = _style(s)
            for part in (s.get('style') or '').split(';'):
                if ':' in part:
                    k, v = part.split(':', 1)
                    sty[k.strip()] = v.strip()
            c = _color(sty.get('stop-color', s.get('stop-color', 'black')))
            if c is None:
                continue
            o = _num((s.get('offset') or '0').strip().rstrip('%'), 0.0)
            if (s.get('offset') or '').strip().endswith('%'):
                o /= 100.0
            st.append((min(1.0, max(0.0, o)), c))
        if not st:
            ref = el.get('{http://www.w3.org/1999/xlink}href') or el.get('href') or ''
            if ref.startswith('#') and ref[1:] in grads and ref[1:] not in seen:
                return stops(grads[ref[1:]], seen | {ref[1:]})
        return st

    for gid, el in grads.items():
        st = stops(el, {gid})
        if not st:
            continue
        if len(st) == 1:
            out[gid] = st[0][1]
            continue
        st.sort(key=lambda t: t[0])
        # each stop colour holds half the span to its neighbours (ends: to 0 / 1)
        w = []
        for i, (o, _) in enumerate(st):
            lo = 0.0 if i == 0 else (st[i - 1][0] + o) / 2
            hi = 1.0 if i == len(st) - 1 else (o + st[i + 1][0]) / 2
            w.append(max(hi - lo, 1e-6))
        rgb = np.average(np.array([c for _, c in st], float), axis=0, weights=w)
        out[gid] = tuple(int(round(v)) for v in rgb)
    return out


def read(svg_path):
    """(items in painting order, canvas (x0, y0, w, h) or None, root element)"""
    from svgelements import Path, Matrix, Rect, Circle, Ellipse, Polygon, Polyline, SimpleLine
    kinds = {'rect': Rect, 'circle': Circle, 'ellipse': Ellipse, 'polygon': Polygon,
             'polyline': Polyline, 'line': SimpleLine}
    root = ET.parse(svg_path).getroot()
    items = []
    paints = _paints(root)

    def walk(el, m, st, layers):
        tag = common.local_tag(el.tag)
        if tag in SKIP:
            return
        own = _style(el)
        if own.get('display') == 'none':
            return
        st = dict(st)
        for k in ('fill', 'stroke'):
            # the last plain colour above: what a gradient paint falls back to
            if st.get(k) is not None and not st[k].strip().startswith('url('):
                st['_plain_' + k] = st[k]
        st.update({k: v for k, v in own.items() if k in INHERITED and v != 'inherit'})
        t = el.get('transform')
        if t:
            m = Matrix(t) * m
        if tag == 'g' and el.get('id'):
            layers = layers + (el.get('id'),)
        if tag in SHAPES and st.get('visibility') not in ('hidden', 'collapse'):
            try:
                if tag == 'path':
                    p = Path(el.get('d')) if el.get('d') else None
                else:
                    p = Path(kinds[tag](dict(el.attrib)))
            except Exception:  # noqa: BLE001 - skip shapes svgelements cannot read
                p = None
            if p is not None and len(p):
                p = p * m
                p.reify()                         # apply the transform to the points (as_subpaths ignores it)
                fill = _color(st.get('fill', 'black'), paints, st.get('_plain_fill'))   # SVG default fill is black
                if tag in ('line', 'polyline'):
                    fill = None if tag == 'line' else fill
                stroke = _color(st.get('stroke'), paints, st.get('_plain_stroke'))
                op = _num(own.get('opacity'), 1.0)
                if fill is not None and op * _num(own.get('fill-opacity'), 1.0) < 0.05:
                    fill = None
                if stroke is not None and op * _num(own.get('stroke-opacity'), 1.0) < 0.05:
                    stroke = None
                w = _num(st.get('stroke-width'), 1.0) * math.sqrt(abs(m.a * m.d - m.b * m.c))
                if fill is not None or (stroke is not None and w > 0):
                    items.append(Item(p, fill, stroke, w, layers, len(items), el))
        for c in el:
            walk(c, m, st, layers)

    walk(root, Matrix(), {}, ())
    vb = root.get('viewBox')
    if vb:
        canvas = [float(v) for v in vb.replace(',', ' ').split()]
    elif root.get('width') and root.get('height'):
        canvas = [0.0, 0.0, _num(root.get('width')), _num(root.get('height'))]
    else:
        canvas = None
    if canvas is not None and (len(canvas) != 4 or canvas[2] <= 0 or canvas[3] <= 0):
        canvas = None
    return items, canvas, root


def has_layer(svg_path, layer):
    """True when <g id=layer> holds at least one <path d=...>: what the converter reads"""
    root = ET.parse(svg_path).getroot()
    for g in root.iter():
        if common.local_tag(g.tag) == 'g' and g.get('id') == layer:
            if any(common.local_tag(e.tag) == 'path' and e.get('d') for e in g.iter()):
                return True
    return False


def _is_ink(rgb):
    L, a, b = common.rgb_to_lab(rgb)[0]
    return L < INK_L and math.hypot(a, b) < INK_CHROMA


def ink_colours(colours):
    """the fill colours that look like the ink of the line art: near-black ones,
    or else one dark colour (e.g. very dark green or brown) that is clearly
    darker than all the others"""
    colours = list(dict.fromkeys(colours))
    ink = [c for c in colours if _is_ink(c)]
    if ink or not colours:
        return set(ink)
    Ls = sorted((common.rgb_to_lab(c)[0][0], c) for c in colours)
    L0, c0 = Ls[0]
    if L0 < INK_L_DARK and (len(Ls) == 1 or Ls[1][0] - L0 >= INK_L_GAP):
        return {c0}
    return set()


def _ring_d(rings):
    """SVG path data from closed point rings"""
    out = []
    for r in rings:
        r = np.asarray(r, float)
        if len(r) < 3:
            continue
        out.append('M' + ' L'.join(f'{x:.2f},{y:.2f}' for x, y in r) + ' Z')
    return ' '.join(out)


def _shapely_d(geom):
    from shapely.geometry.polygon import orient
    polys = getattr(geom, 'geoms', [geom])
    rings = []
    for p in polys:
        if p.is_empty or p.geom_type != 'Polygon':
            continue
        p = orient(p, 1.0)               # exterior and holes run opposite ways (non-zero rule)
        rings.append(np.asarray(p.exterior.coords)[:-1])
        rings += [np.asarray(h.coords)[:-1] for h in p.interiors]
    return _ring_d(rings)


def outlines_from_strokes(items, min_w, tol):
    """stroked shapes as filled thin shapes (one union path). Every line gets the
    same thin width whatever its stroke width: the converter sews the centre line
    of thin shapes, while wide ones would be outlined on both sides"""
    from shapely.geometry import LineString
    from shapely.ops import unary_union
    parts = []
    r = min_w / 2
    for it in items:
        for pts, closed in it.polys(tol):
            if len(pts) < 2:
                continue
            line = LineString(np.vstack([pts, pts[:1]]) if closed else pts)
            parts.append(line.buffer(r, quad_segs=4))
    if not parts:
        return ''
    return _shapely_d(unary_union(parts).simplify(tol / 2))


def outlines_from_edges(items, bbox, min_w, tol):
    """borders between colour areas and around the drawing, traced from a raster
    of the fills: each border becomes a thin filled band"""
    import cv2
    from scipy import ndimage as ndi
    import raster
    x0, y0, x1, y1 = bbox
    s = EDGE_PX / max(x1 - x0, y1 - y0)                   # px per svg unit
    pad = 4
    w = int(math.ceil((x1 - x0) * s)) + 2 * pad
    h = int(math.ceil((y1 - y0) * s)) + 2 * pad
    lab = np.full((h, w), -1, np.int32)
    cols = {}
    for it in items:
        polys = [p for p, _ in it.polys(tol)]
        if not polys:
            continue
        m = raster.fill_nonzero(polys, x0 - pad / s, y0 - pad / s, s, w, h)
        lab[m] = cols.setdefault(it.fill, len(cols))       # one label per colour
    # specks of colour (antialiasing slivers, tiny shading spots) melt into the neighbours
    min_px = (EDGE_PX * 0.012) ** 2                        # ~1.1 mm square at 95 mm
    for c in range(len(cols)):
        cc, n = ndi.label(lab == c)
        if n:
            sizes = ndi.sum(np.ones_like(cc), cc, np.arange(1, n + 1))
            small = np.isin(cc, np.nonzero(sizes < min_px)[0] + 1)
            lab[small] = -2
    hole = lab == -2
    if hole.any():
        _, (iy, ix) = ndi.distance_transform_edt(hole, return_indices=True)
        lab[hole] = lab[iy[hole], ix[hole]]
    edge = np.zeros((h, w), bool)
    dx = lab[:, 1:] != lab[:, :-1]
    dy = lab[1:, :] != lab[:-1, :]
    edge[:, 1:] |= dx; edge[:, :-1] |= dx
    edge[1:, :] |= dy; edge[:-1, :] |= dy
    r = max(0, int(round(min_w * s / 2)) - 1)
    if r:
        edge = cv2.dilate(edge.astype(np.uint8), cv2.getStructuringElement(
            cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))) > 0
    contours, hier = cv2.findContours(edge.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    rings = []
    for i, c in enumerate(contours):
        c = c.reshape(-1, 2).astype(float)
        if len(c) < 3:
            continue
        c = cv2.approxPolyDP(c.astype(np.float32), 0.6, True).reshape(-1, 2).astype(float)
        if len(c) < 3:
            continue
        pts = (c + 0.5 - pad) / s + (x0, y0)
        area = 0.5 * np.sum(pts[:-1, 0] * pts[1:, 1] - pts[1:, 0] * pts[:-1, 1])
        hole_ring = hier[0][i][3] >= 0
        if (area > 0) == hole_ring:                         # outer and holes opposite ways
            pts = pts[::-1]
        rings.append(pts)
    return _ring_d(rings)


def reorganize(svg_path, out_path, outline_source='auto'):
    """write the reorganized SVG; returns a list of notes on what was done"""
    if outline_source not in OUTLINE_SOURCES:
        raise ValueError(f'outline source must be one of {", ".join(OUTLINE_SOURCES)}')
    items, canvas, root = read(svg_path)
    if not items:
        raise SystemExit('the SVG has no shapes to embroider')
    notes = []
    names = {n: any(n in it.layers for it in items) for n in STANDARD}

    # --- background
    if canvas is None:
        bb = [b for b in (it.path.bbox() for it in items) if b is not None]
        (cx0, cy0), (cx1, cy1) = np.min([b[:2] for b in bb], 0), np.max([b[2:] for b in bb], 0)
        canvas = [cx0, cy0, cx1 - cx0, cy1 - cy0]
    tol = max(canvas[2], canvas[3]) / 4000.0            # curve flattening accuracy
    canvas_area = canvas[2] * canvas[3]
    background, rest = [], []
    for it in items:
        if 'background' in it.layers:
            background.append(it)
        elif ('outlines' not in it.layers and it.fill is not None and canvas_area > 0
              and it.area(tol) >= BACKGROUND_COVER * canvas_area):
            background.append(it)
            notes.append(f'a shape covering the whole canvas ({common.hex_color(it.fill)}) was taken as the background')
        else:
            rest.append(it)
    if not names['background'] and background:
        notes.append('"background" layer was missing: created')

    # --- fills
    if names['fills']:
        fills = [it for it in rest if 'fills' in it.layers and it.fill is not None]
    else:
        fills = [it for it in rest if 'outlines' not in it.layers and it.fill is not None]
        if fills:
            notes.append(f'"fills" layer was missing: made from {len(fills)} filled shape(s)')

    # --- outlines
    outline_items, outline_d = [], ''
    if names['outlines']:
        outline_items = [it for it in rest if 'outlines' in it.layers]
    else:
        strokes = [it for it in rest if it.stroke is not None and it.width > 0]
        inkc = ink_colours([it.fill for it in fills])
        ink = [it for it in fills if it.fill in inkc]
        if fills or strokes:
            bb = [b for b in (it.bbox(tol) for it in fills + strokes) if b is not None]
            bx0, by0 = np.min([b[0] for b in bb], 0); bx1, by1 = np.max([b[1] for b in bb], 0)
            min_w = LINE_FRAC * max(bx1 - bx0, by1 - by0)
        src = outline_source
        if src == 'auto':
            src = 'strokes' if strokes else 'ink' if ink else 'edges'
        cs = ', '.join(sorted({common.hex_color(it.fill) for it in ink}))
        if src == 'strokes':
            if not strokes:
                raise SystemExit('the SVG has no stroked lines to use as outlines')
            outline_d = outlines_from_strokes(strokes, min_w, tol)
            msg = f'"outlines" layer was missing: made from {len(strokes)} stroked line(s)'
            if outline_source == 'auto' and ink:
                # dark details drawn as fills (eyes, dots) belong to the line art too
                outline_items = ink
                msg += f' and the dark fill colour {cs}'
            notes.append(msg)
        elif src == 'ink':
            if not ink:
                raise SystemExit('the SVG has no dark fills to use as outlines')
            outline_items = ink
            notes.append(f'"outlines" layer was missing: made from the dark fill colour(s) {cs}')
        else:
            if not fills:
                raise SystemExit('the SVG has no filled shapes to trace outlines from')
            outline_d = outlines_from_edges(fills, (bx0, by0, bx1, by1), min_w, tol)
            notes.append('"outlines" layer was missing: made from the borders between the colour areas')

    # --- write
    ET.register_namespace('', SVG_NS)
    ET.register_namespace('inkscape', INK_NS)
    out = ET.Element(f'{{{SVG_NS}}}svg', {'version': '1.1'})
    for k in ('width', 'height', 'viewBox'):
        if root.get(k):
            out.set(k, root.get(k))
    if not root.get('viewBox'):
        out.set('viewBox', ' '.join(f'{v:g}' for v in canvas))

    def layer(name):
        return ET.SubElement(out, f'{{{SVG_NS}}}g', {'id': name, f'{{{INK_NS}}}groupmode': 'layer',
                                                    f'{{{INK_NS}}}label': name})

    def add(g, it, colour=None):
        d = it.path.d()
        if d:
            ET.SubElement(g, f'{{{SVG_NS}}}path', {'d': d, 'fill': common.hex_color(colour or it.fill or (0, 0, 0))})

    g = layer('background')
    for it in background:
        if it.fill is not None:
            add(g, it)
    g = layer('fills')
    for it in fills:
        add(g, it)
    g = layer('outlines')
    for it in outline_items:
        add(g, it, it.fill or it.stroke)
    if outline_d:
        ET.SubElement(g, f'{{{SVG_NS}}}path', {'d': outline_d, 'fill': '#000000'})
    # other layers keep their shapes, so a layer picked by name still works
    done = {id(it) for it in background + fills + outline_items}
    others = {}
    for it in items:
        if id(it) in done or not it.layers or it.layers[0] in STANDARD:
            continue
        others.setdefault(it.layers[0], []).append(it)
    for name, its in others.items():
        g = layer(name)
        for it in its:
            if it.fill is not None:
                add(g, it)
    ET.ElementTree(out).write(out_path, encoding='utf-8', xml_declaration=True)
    return notes


def needed_layers(mode, layer, fills_layer, outline_match='off'):
    if mode == 'crewel' and (outline_match or 'off') != 'off':
        return [fills_layer, layer]       # lines in the colours of their areas (the Textured fill style)
    return {'handfill': [fills_layer], 'cross': [fills_layer], 'crewel': [fills_layer], 'jacobean': [fills_layer, layer], 'cross-outline': [fills_layer, layer], 'both': [fills_layer, layer], 'lace': [fills_layer, layer], 'botanical': [fills_layer, layer]}.get(mode, [layer])


def prepare(svg_path, needed, outline_source='auto'):
    """(path to use, notes, temp file to delete or None). The SVG is reorganized
    only when a needed layer is missing and that layer is a standard one."""
    missing = [n for n in needed if not has_layer(svg_path, n)]
    if not missing or any(n not in STANDARD for n in missing):
        return svg_path, [], None
    fd, tmp = tempfile.mkstemp(suffix='.svg', prefix='svg2pes_')
    os.close(fd)
    try:
        notes = reorganize(svg_path, tmp, outline_source)
    except BaseException:
        os.remove(tmp)
        raise
    return tmp, notes, tmp
