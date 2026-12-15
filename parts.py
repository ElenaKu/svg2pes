"""
parts.py - regroup a traced SVG into the parts of the drawing.

A traced flat-colour SVG groups its shapes by colour: one group holds every
pink patch of the whole picture, another every red one. This module rebuilds
it so that every part of the drawing (a petal, a leaf, a stem, a wing) is one
group holding all its colour patches, as a person would group it by hand.

How the parts are found: the dark line art (the "ink": an "outlines" layer,
strokes, or the near-black fills) divides the picture into closed areas. The
picture is rasterized, small gaps in the lines are closed, and every closed
area becomes a part. Each colour patch (one sub-path with its holes) goes to
the part that covers most of it; a patch lying across a gap in the lines
follows its larger side. Areas too small to be a part are joined to the
nearest part. The ink itself stays in its own group, on top.

Output: the same SVG with a "fills" layer holding one group per part
(id part-01..., Inkscape label "part 1 (3 colours)") plus an "ink" group,
and the "background" layer kept. Transforms are applied to the points.
Colours and the outline of every patch are unchanged.

    python parts.py drawing.svg                 -> drawing_parts.svg
    python parts.py drawing.svg -o out.svg
    python parts.py folder\\                     -> every SVG in the folder
"""
import argparse
import math
import os
import sys
import xml.etree.ElementTree as ET

import numpy as np

import common
import layers

RASTER_PX = 1600          # raster size (long side) for finding the parts
GAP = 0.004               # line gaps up to this share of the long side are closed
MIN_PART = 0.0015         # areas smaller than this share of the drawing join a neighbour


class Piece:
    """one colour patch: an outer sub-path with its holes"""
    __slots__ = ('item', 'ds', 'rings', 'area', 'part')

    def __init__(self, item, d, ring, area):
        self.item, self.ds, self.rings, self.area, self.part = item, [d], [ring], area, 0


def _signed_area(p):
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def _pieces(item, tol, evenodd=False):
    """split an item's path into patches; holes go with the smallest outer around them"""
    from shapely.geometry import Point, Polygon
    from svgelements import Path
    subs = []
    for sp in item.path.as_subpaths():
        sp = Path(sp)
        L = sp.length(error=1e-3)
        if not L or L < 1e-9:
            continue
        n = max(8, int(L / tol))
        pts = np.asarray(sp.npoint(np.linspace(0, 1, n)), float).reshape(-1, 2)
        a = _signed_area(pts)
        if abs(a) < 1e-9:
            continue
        subs.append((abs(a), a, pts, sp.d()))
    subs.sort(key=lambda s: -s[0])
    pieces, placed = [], []          # placed: (polygon, sign, piece or None)
    for absa, a, pts, d in subs:
        host = None
        probe = Point(pts[0])
        for poly, sign, pc in reversed(placed):       # smallest first
            if poly.area >= absa and poly.contains(probe):
                host = (sign, pc)
                break
        try:
            poly = Polygon(pts).buffer(0)
        except Exception:  # noqa: BLE001
            continue
        sign = 1 if a > 0 else -1
        if host is not None and host[1] is not None and (evenodd or host[0] != sign):
            host[1].ds.append(d)                       # a hole of that patch
            host[1].rings.append(pts)
            placed.append((poly, sign, None))
        else:
            pc = Piece(item, d, pts, absa)
            pieces.append(pc)
            placed.append((poly, sign, pc))
    return pieces


def _fill(mask, rings, tf, value):
    import cv2
    polys = [np.round((r - tf[:2]) * tf[2]).astype(np.int32) for r in rings]
    cv2.fillPoly(mask, polys, value)


def find_parts(items, ink, canvas, raster_px=RASTER_PX, gap=GAP, min_part=MIN_PART):
    """(label image, transform (x0, y0, scale)): 0 = no part"""
    import cv2
    from scipy import ndimage
    x0, y0, w, h = canvas
    s = raster_px / max(w, h)
    W, H = int(math.ceil(w * s)) + 2, int(math.ceil(h * s)) + 2
    tf = np.array([x0, y0, s])
    tol = max(w, h) / 3000.0
    cover = np.zeros((H, W), np.uint8)
    inkm = np.zeros((H, W), np.uint8)
    for it in items:
        rings = [p for p, closed in it.polys(tol)]
        if not rings:
            continue
        m = np.zeros((H, W), np.uint8)
        _fill(m, rings, tf, 1)              # even-odd is close enough for the cover
        cover |= m
        if it in ink:
            inkm |= m
        if it.stroke is not None and it.width > 0 and it.fill is not None:
            _fill(inkm, _stroke_rings(it, tol), tf, 1)     # a shape's own outline is a wall too
    r = max(1, int(round(gap * raster_px / 2)))
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    walls = cv2.dilate(inkm, k) if inkm.any() else inkm
    free = (cover > 0) & (walls == 0)
    lab, n = ndimage.label(free)
    if n == 0:
        return np.zeros((H, W), np.int32), tf
    sizes = np.bincount(lab.ravel(), minlength=n + 1)
    total = max(1, int(cover.sum()))
    keep = sizes >= min_part * total
    keep[0] = False
    if not keep.any():
        keep[np.argmax(sizes[1:]) + 1] = True
    lab = np.where(keep[lab], lab, 0)
    # every pixel takes the nearest kept part: covers the lines and the small areas
    _, (iy, ix) = ndimage.distance_transform_edt(lab == 0, return_indices=True)
    lab = lab[iy, ix]
    # renumber 1..k
    ids = np.unique(lab)
    remap = np.zeros(ids.max() + 1, np.int32)
    remap[ids] = np.arange(1, len(ids) + 1)
    return remap[lab], tf


def _ink_items(items):
    out = [it for it in items if 'outlines' in it.layers]
    if out:
        return set(out)
    strokes = [it for it in items if it.fill is None and it.stroke is not None]
    if strokes or any(it.stroke is not None for it in items):
        return set(strokes)
    inkc = layers.ink_colours([it.fill for it in items if it.fill is not None])
    return {it for it in items if it.fill is not None and it.fill in inkc}


def _fill_rules(root):
    """id(element) -> its fill-rule, inherited from the groups above"""
    out = {}

    def walk(el, rule):
        own = layers._style(el).get('fill-rule')
        if own in ('evenodd', 'nonzero'):
            rule = own
        out[id(el)] = rule
        for c in el:
            walk(c, rule)
    walk(root, 'nonzero')
    return out


def _order(x):
    return x.item.order if isinstance(x, Piece) else x.order


def _stroke_rings(it, tol):
    """a stroked line as thin closed shapes (for the ink raster)"""
    from shapely.geometry import LineString
    rings = []
    for p, closed in it.polys(tol):
        if len(p) < 2:
            continue
        g = LineString(p).buffer(max(it.width, tol) / 2)
        for q in getattr(g, 'geoms', [g]):
            rings.append(np.asarray(q.exterior.coords))
            rings += [np.asarray(h.coords) for h in q.interiors]
    return rings


def regroup(svg_path, out_path, gap=GAP, min_part=MIN_PART, raster_px=RASTER_PX):
    """write the SVG regrouped into parts; returns notes"""
    items, canvas, root = layers.read(svg_path)
    if not items:
        raise SystemExit('the SVG has no shapes')
    if canvas is None:
        bb = [b for b in (it.path.bbox() for it in items) if b is not None]
        (cx0, cy0), (cx1, cy1) = np.min([b[:2] for b in bb], 0), np.max([b[2:] for b in bb], 0)
        canvas = [cx0, cy0, cx1 - cx0, cy1 - cy0]
    tol = max(canvas[2], canvas[3]) / 4000.0
    carea = canvas[2] * canvas[3]
    background = [it for it in items if 'background' in it.layers or (
        'outlines' not in it.layers and it.fill is not None and it.area(tol) >= 0.85 * carea)]
    rest = [it for it in items if it not in background]
    ink = _ink_items(rest)
    had_outlines = any('outlines' in it.layers for it in ink)
    notes = []
    if not ink:
        notes.append('no dark line art found: parts are only split where shapes do not touch')

    # stroked ink: rasterize as thin shapes
    for it in ink:
        if it.fill is None:
            it._polys = [(r, True) for r in _stroke_rings(it, tol)]
    lab, tf = find_parts(rest, ink, canvas, raster_px, gap, min_part)
    H, W = lab.shape

    rules = _fill_rules(root)
    groups = {}                 # part -> [pieces]
    ink_pieces = []
    for it in rest:
        if it.fill is None:
            if it in ink:
                ink_pieces.append(it)      # stroke ink: kept whole
            continue
        for pc in _pieces(it, tol, rules.get(id(it.el)) == 'evenodd'):
            if it in ink:
                ink_pieces.append(pc)
                continue
            m = np.zeros((H, W), np.uint8)
            _fill(m, pc.rings, tf, 1)       # holes cancel out (even-odd)
            v = lab[m > 0]
            if v.size == 0:                 # thinner than a pixel: its first point
                x, y = ((pc.rings[0][0] - tf[:2]) * tf[2]).astype(int)
                v = lab[min(max(y, 0), H - 1), min(max(x, 0), W - 1)][None]
            pc.part = int(np.bincount(v).argmax())
            groups.setdefault(pc.part, []).append(pc)

    # parts top to bottom, then left to right
    def key(p):
        ys, xs = np.nonzero(lab == p)
        return (round(ys.mean() / (H / 12)), xs.mean()) if len(ys) else (0, 0)
    order = sorted(groups, key=key)

    # --- write
    ET.register_namespace('', layers.SVG_NS)
    ET.register_namespace('inkscape', layers.INK_NS)
    S = '{%s}' % layers.SVG_NS
    lbl = '{%s}label' % layers.INK_NS
    gm = '{%s}groupmode' % layers.INK_NS
    for el in list(root):
        if common.local_tag(el.tag) not in ('defs', 'metadata', 'title', 'desc', 'namedview', 'style'):
            root.remove(el)
    if background:
        bg = ET.SubElement(root, S + 'g', {'id': 'background', gm: 'layer', lbl: 'background'})
        for it in background:
            ET.SubElement(bg, S + 'path', {'d': it.path.d(), 'fill': common.hex_color(it.fill)})
    fl = ET.SubElement(root, S + 'g', {'id': 'fills', gm: 'layer', lbl: 'fills'})

    def add_pieces(g, pcs):
        # keep painting order; patches of one shape and colour stay one path
        pcs = sorted(pcs, key=lambda p: p.item.order)
        run = []
        for pc in pcs + [None]:
            if run and (pc is None or pc.item is not run[0].item):
                it = run[0].item
                a = {'d': ' '.join(d for p in run for d in p.ds), 'fill': common.hex_color(it.fill),
                     'fill-rule': 'evenodd'}     # a patch is one outer + its holes
                if it.stroke is not None and it.width > 0:
                    a.update({'stroke': common.hex_color(it.stroke), 'stroke-width': f'{it.width:.4g}'})
                ET.SubElement(g, S + 'path', a)
                run = []
            if pc is not None:
                run.append(pc)

    def add_ink():
        if had_outlines:        # the converter reads the line art from this layer
            g = ET.SubElement(root, S + 'g', {'id': 'outlines', gm: 'layer', lbl: 'outlines'})
        else:
            g = ET.SubElement(fl, S + 'g', {'id': 'ink', lbl: 'ink (line art)'})
        add_pieces(g, [x for x in ink_pieces if isinstance(x, Piece)])
        for it in ink_pieces:
            if not isinstance(it, Piece):
                ET.SubElement(g, S + 'path', {'d': it.path.d(), 'fill': 'none',
                                             'stroke': common.hex_color(it.stroke),
                                             'stroke-width': f'{it.width:.3g}'})

    # the ink stays below or above the colours, as it was painted
    ink_first = bool(ink_pieces) and min(_order(x) for x in ink_pieces) < min(
        (pc.item.order for v in groups.values() for pc in v), default=0)
    if ink_first and not had_outlines:
        add_ink()
    for i, p in enumerate(order, 1):
        pcs = groups[p]
        ncol = len({pc.item.fill for pc in pcs})
        g = ET.SubElement(fl, S + 'g', {'id': f'part-{i:02d}', lbl: f'part {i} ({ncol} colour{"s" if ncol > 1 else ""})'})
        add_pieces(g, pcs)
    if ink_pieces and (had_outlines or not ink_first):
        add_ink()
    root.set('viewBox', ' '.join(f'{v:g}' for v in canvas))
    ET.ElementTree(root).write(out_path, encoding='utf-8', xml_declaration=False)
    notes.insert(0, f'{len(order)} parts, {sum(len(v) for v in groups.values())} colour patches'
                    + ((', line art kept in layer "outlines"' if had_outlines else ', line art kept as group "ink"')
                       if ink_pieces else ''))
    return notes


def main(argv=None):
    ap = argparse.ArgumentParser(description='Regroup a traced SVG so that every part of the drawing '
                                             '(petal, leaf, stem...) is one group of its colour patches.')
    ap.add_argument('svg', help='SVG file, or a folder of SVG files')
    ap.add_argument('-o', '--output', help='output SVG (default: NAME_parts.svg next to the input)')
    ap.add_argument('--gap', type=float, default=GAP,
                    help=f'close gaps in the line art up to this share of the picture size (default {GAP})')
    ap.add_argument('--min-part', type=float, default=MIN_PART,
                    help=f'smaller areas join a neighbour, as a share of the drawing (default {MIN_PART})')
    a = ap.parse_args(argv)
    if os.path.isdir(a.svg):
        files = sorted(os.path.join(a.svg, f) for f in os.listdir(a.svg)
                       if f.lower().endswith('.svg') and not f.lower().endswith('_parts.svg'))
    else:
        files = [a.svg]
    for f in files:
        out = a.output if (a.output and len(files) == 1) else os.path.splitext(f)[0] + '_parts.svg'
        try:
            notes = regroup(f, out, a.gap, a.min_part)
            print(f'{os.path.basename(f)} -> {os.path.basename(out)}: ' + '; '.join(notes))
        except (Exception, SystemExit) as e:  # noqa: BLE001
            print(f'{os.path.basename(f)}: failed: {e}', file=sys.stderr)


if __name__ == '__main__':
    main()
