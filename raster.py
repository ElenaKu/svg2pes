"""
raster.py - read the shapes of one SVG layer and rasterise them (pure Python, no cairo):
the first step of every stitch mode, which also fixes the frame (scale and centre) of the design.
"""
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
def outline_polygons(svg_path, layer, tol=0.5):
    """all sub-paths of the filled paths inside layer <g id=layer>, flattened to
    polygons in SVG user units (transforms applied). Returns list of (N,2) arrays."""
    import xml.etree.ElementTree as ET
    from svgelements import Path, Matrix
    root = ET.parse(svg_path).getroot()
    vb = root.get('viewBox')
    vb = [float(v) for v in vb.replace(',', ' ').split()] if vb else None
    polys = []

    def walk(el, m, inside):
        t = el.get('transform')
        if t:
            m = Matrix(t) * m
        if common.local_tag(el.tag) == 'g' and el.get('id') == layer:
            inside = True
        if inside and common.local_tag(el.tag) == 'path' and el.get('d'):
            p = Path(el.get('d')) * m
            p.reify()                         # apply the transform (as_subpaths ignores it)
            for sp in p.as_subpaths():
                sp = Path(sp)
                L = sp.length(error=1e-3)
                if not L or L < 1e-6:
                    continue
                n = max(4, int(L / tol))
                pts = np.asarray(sp.npoint(np.linspace(0, 1, n)), float).reshape(-1, 2)
                polys.append(pts)
        for c in el:
            walk(c, m, inside)

    walk(root, Matrix(), False)
    if not polys:
        raise SystemExit(f'layer "{layer}" not found or empty')
    return polys, vb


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
