"""
sketchprep.py - clean an engraving-and-watercolour SVG for a small hoop (--clean-svg).

Drawings made for print carry detail no embroidery machine can sew at 10 cm: fine hatching,
hair-thin shadow dashes, white highlights, ragged watercolour edges, specks of colour. Every
threshold here is in millimetres of the finished embroidery (--size), so drawings with wide
or narrow margins are cleaned the same way.

  * white and light cream areas (L* > 88, little colour) are removed: the fabric shows there;
  * dark grey / black areas (L* < 45, little colour) belong to the drawing's lines (ink);
  * ink: dense parallel hatching is closed into one shape (--clean-close mm), so it is sewn as
    the outline of that shape instead of dozens of tiny strokes; ink bits smaller than
    --clean-ink-area mm2 or shorter than --clean-ink-size mm are dropped;
  * colours: reduced to --colors threads (k-means in Lab), every colour area is smoothed
    (gaps under 0.8 mm closed, tails thinner than 0.6 mm cut), colour specks smaller than
    --clean-speck mm2 take the colour around them or are dropped;
  * rose buds (strong red / pink areas) have no ink line in watercolour drawings: the outer edge
    of every bud and the edges of its darkest shade are added to the ink where no ink line is
    near (--clean-rose-lines).

The result is a new SVG with background / fills / outlines layers, in mm, for any mode.

    py sketchprep.py drawing.svg clean.svg --size 95 --colors 5
"""
import math
import os
import tempfile

import numpy as np

import common
import handfill
import raster

PPMM = 10.0                      # raster resolution, px per mm
WHITE_L, WHITE_C = 88.0, 8.0     # white / cream: L* above, chroma below (leaves of L* 85 stay; pale pink #f4d8cd, C 12, stays)
DARK_L, DARK_C = 45.0, 15.0      # ink-like dark grey: L* below, chroma below
ROSE_A, ROSE_C = 8.0, 12.0       # a flower colour: a* (red) above and chroma above, warm hue (pale pink, peach too)
ROSE_HUE = (-30.0, 75.0)         # hue angle of a flower colour, degrees (red ... peach / orange)
CROWD_MM, CROWD_SHARE = 0.6, 0.5  # --clean-ink keep: strokes this close (mm) to a longer one, by this share, go


def add_arguments(ap):
    g = ap.add_argument_group('cleaning the SVG for a small hoop (--clean-svg)')
    g.add_argument('--clean-svg', action='store_true',
                   help='clean the drawing before it is sewn (sketchprep.py): no white areas (kept with --fabric dark), dark areas '
                        'join the lines, dense hatching becomes one shape, tiny ink bits and colour specks '
                        'go, colour areas smoothed, outlines added round rose buds. Thresholds in mm of '
                        'the embroidery')
    g.add_argument('--clean-close', type=float, default=0.45,
                   help='--clean-svg: ink lines closer than twice this, mm, merge (dense hatching becomes '
                        'one shape; default 0.45)')
    g.add_argument('--clean-ink-area', type=float, default=1.5,
                   help='--clean-svg: ink bits smaller than this, mm2, are dropped (default 1.5)')
    g.add_argument('--clean-ink-size', type=float, default=2.5,
                   help='--clean-svg: ink bits whose longest side is under this, mm, are dropped (default 2.5)')
    g.add_argument('--clean-speck', type=float, default=6.0,
                   help='--clean-svg: colour specks smaller than this, mm2, take the colour around them '
                        'or are dropped (default 6)')
    g.add_argument('--clean-ink', choices=('merge', 'keep'), default='merge',
                   help='--clean-svg: merge = close lines join (dense hatching one shape, sewn as its outline); '
                        'keep = the lines stay exactly as drawn, only tiny ink bits go (default merge)')
    g.add_argument('--clean-dark', choices=('ink', 'fill', 'drop'), default='ink',
                   help='--clean-svg: dark grey areas (L* < 45) join the lines (ink), stay colour areas (fill) or '
                        'are left out (drop: only the drawing\'s own lines are sewn; the colours as with ink); '
                        'default ink')
    g.add_argument('--clean-rose-lines', action=argparse_bool(), default=True,
                   help='--clean-svg: add a line round red and pink buds that have none (default on)')
    return ap


def argparse_bool():
    import argparse
    return argparse.BooleanOptionalAction


OPTION_DESTS = ('clean_svg', 'clean_close', 'clean_ink_area', 'clean_ink_size', 'clean_speck', 'clean_rose_lines',
                'clean_ink', 'clean_dark')


def _disk(r_px):
    import cv2
    r = max(1, int(round(r_px)))
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def _kmeans_lab(lab, w, k, seed=1, iters=30):
    """weighted k-means in Lab: (centres, label per input colour)"""
    n = len(lab)
    if n <= k:
        return lab.copy(), np.arange(n)
    rng = np.random.default_rng(seed)
    # k-means++ start, weighted by area
    c = [lab[np.argmax(w)]]
    for _ in range(1, k):
        d = np.min([((lab - q) ** 2).sum(1) for q in c], axis=0) * w
        c.append(lab[rng.choice(n, p=d / d.sum())] if d.sum() > 0 else lab[rng.integers(n)])
    c = np.array(c)
    for _ in range(iters):
        lbl = np.argmin(((lab[:, None] - c[None]) ** 2).sum(2), 1)
        new = np.array([np.average(lab[lbl == j], axis=0, weights=w[lbl == j]) if (lbl == j).any() else c[j]
                        for j in range(k)])
        if np.allclose(new, c):
            break
        c = new
    return c, lbl


def _lab_to_rgb(lab):
    """CIELAB (D65) -> sRGB 0-255"""
    L, a, b = lab
    fy = (L + 16) / 116
    fx, fz = fy + a / 500, fy - b / 200
    f = lambda t: t ** 3 if t ** 3 > 0.008856 else (t - 16 / 116) / 7.787   # noqa: E731
    x, y, z = 0.95047 * f(fx), 1.0 * f(fy), 1.08883 * f(fz)
    r = 3.2406 * x - 1.5372 * y - 0.4986 * z
    g = -0.9689 * x + 1.8758 * y + 0.0415 * z
    bb = 0.0557 * x - 0.2040 * y + 1.0570 * z
    g_ = lambda u: 12.92 * u if u <= 0.0031308 else 1.055 * u ** (1 / 2.4) - 0.055   # noqa: E731
    return tuple(int(round(min(1, max(0, g_(v))) * 255)) for v in (r, g, bb))


def _rings(mask, scale):
    """outer and hole contours of a bool mask as point rings in mm (scale = mm per px)"""
    import cv2
    cs, hier = cv2.findContours(mask.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    if hier is None:
        return out
    for c, h in zip(cs, hier[0]):
        if len(c) < 3:
            continue
        pts = (c.reshape(-1, 2).astype(float) + 0.5) * scale
        area = 0.5 * np.sum(pts[:-1, 0] * pts[1:, 1] - pts[1:, 0] * pts[:-1, 1])
        hole = h[3] >= 0
        # non-zero rule: outer rings one way, holes the other
        if (area > 0) == hole:
            pts = pts[::-1]
        out.append(pts)
    return out


def _d(rings):
    return ' '.join('M' + ' L'.join(f'{x:.2f},{y:.2f}' for x, y in r) + ' Z' for r in rings)


def clean(svg_path, size_mm, colors, close_mm=0.45, ink_area=1.5, ink_size=2.5, speck=6.0,
          rose_lines=True, out_path=None, layer='outlines', fills_layer='fills', keep_white=False,
          ink_mode='merge', dark_mode='ink'):
    """write the cleaned SVG (a temp file when out_path is None); returns (path, report dict)"""
    import cv2
    groups = handfill.fill_groups(svg_path, fills_layer)
    try:
        ink_polys, _ = raster.outline_polygons(svg_path, layer)
    except SystemExit:
        ink_polys = []
    allp = [p for _, ps in groups for p in ps] + list(ink_polys)
    if not allp:
        raise SystemExit('nothing to clean: the SVG has no fills or outlines')
    pts = np.vstack(allp)
    x0, y0 = pts.min(0)
    x1, y1 = pts.max(0)
    s_mm = size_mm / max(x1 - x0, y1 - y0, 1e-9)        # mm per SVG unit
    s = s_mm * PPMM                                      # px per SVG unit
    m = int(math.ceil(2 * PPMM))                         # 2 mm margin
    w = int(math.ceil((x1 - x0) * s)) + 2 * m
    h = int(math.ceil((y1 - y0) * s)) + 2 * m
    ox, oy = x0 - m / s, y0 - m / s
    px2 = 1.0 / (PPMM * PPMM)                            # mm2 per px

    # colour areas in painting order (later paths cover earlier ones)
    cols = []
    lbl = np.full((h, w), -1, np.int32)
    for rgb, polys in groups:
        rgb = common.parse_hex(rgb) if isinstance(rgb, str) else tuple(rgb)
        if rgb not in cols:
            cols.append(rgb)
        lbl[raster.fill_nonzero(polys, ox, oy, s, w, h)] = cols.index(rgb)
    ink = raster.fill_nonzero(ink_polys, ox, oy, s, w, h) if ink_polys else np.zeros((h, w), bool)
    lab = common.rgb_to_lab(np.array(cols, float)) if cols else np.zeros((0, 3))
    chroma = np.hypot(lab[:, 1], lab[:, 2]) if len(cols) else np.zeros(0)
    white = [i for i in range(len(cols)) if lab[i][0] > WHITE_L and chroma[i] < WHITE_C]
    dark = [i for i in range(len(cols)) if lab[i][0] < DARK_L and chroma[i] < DARK_C]
    rep = dict(white_mm2=round(float(np.isin(lbl, white).sum() * px2), 1),
               dark_to_ink_mm2=round(float(np.isin(lbl, dark).sum() * px2), 1))
    if dark_mode == 'ink':
        ink |= np.isin(lbl, dark)
    elif dark_mode == 'fill':
        dark = []                       # dark greys stay colour areas (shades of the drawing)
    # drop: dark greys are neither lines nor colour (the colours stay as with ink)
    # white is the paper: left bare on light fabric; on dark fabric (--fabric dark) it is sewn in
    # its own white thread, besides the k colours, so it does not wash out a pale pink
    wmask = np.isin(lbl, white) if keep_white else None
    lbl[np.isin(lbl, white + dark)] = -1

    # colours -> k threads (k-means in Lab, weighted by area)
    used = [i for i in range(len(cols)) if (lbl == i).any()]
    if used:
        wts = np.array([(lbl == i).sum() for i in used], float)
        # colour (a*, b*) counts twice as much as lightness: a small pink bud must not vanish
        # into the big grey leaves
        sc = np.array([1.0, 2.0, 2.0])
        if handfill.PICKED:                 # thread colours chosen by the user (--pick-colors)
            grp = handfill.nearest_picked([cols[i] for i in used])
            cen = common.rgb_to_lab(np.array(handfill.PICKED, float))
        else:
            cen, grp = _kmeans_lab(lab[used] * sc, wts, max(1, int(colors)))
            cen = cen / sc
        remap = np.full(len(cols), -1, np.int32)
        for i, g in zip(used, grp):
            remap[i] = g
        lbl = np.where(lbl >= 0, remap[np.maximum(lbl, 0)], -1)
        palette = [_lab_to_rgb(c) for c in cen]
    else:
        palette = []
    if wmask is not None and wmask.any():
        palette.append((250, 250, 247))
        lbl[wmask & ~ink] = len(palette) - 1
        rep['white_sewn_mm2'], rep['white_mm2'] = rep['white_mm2'], 0.0

    # smooth every colour: close gaps < 0.8 mm, cut tails < 0.6 mm; bigger areas first
    k_close, k_open = _disk(0.4 * PPMM), _disk(0.3 * PPMM)
    new = np.full_like(lbl, -1)
    order = sorted(range(len(palette)), key=lambda c: -(lbl == c).sum())
    for c in order:
        mk = (lbl == c).astype(np.uint8)
        mk = cv2.morphologyEx(mk, cv2.MORPH_CLOSE, k_close)
        mk = cv2.morphologyEx(mk, cv2.MORPH_OPEN, k_open)
        new[(mk > 0) & ((new < 0) | (lbl == c))] = c
    lbl = new
    # colour specks: take the most common colour around them, or go
    from scipy import ndimage as ndi
    lim = speck / px2
    rep['specks'] = 0
    for c in range(len(palette)):
        comp, n = ndi.label(lbl == c)
        if not n:
            continue
        sizes = np.bincount(comp.ravel())
        for idx in np.flatnonzero(sizes < lim):
            if idx == 0:
                continue
            mk = comp == idx
            ring = ndi.binary_dilation(mk, iterations=2) & ~mk
            around = lbl[ring]
            around = around[(around >= 0) & (around != c)]
            lbl[mk] = np.bincount(around).argmax() if len(around) else -1
            rep['specks'] += 1

    # ink: dense hatching -> one shape, tiny bits out
    # (--clean-ink keep: the lines stay as drawn, only tiny bits out)
    inkm = ink.astype(np.uint8) if ink_mode == 'keep' else \
        cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_CLOSE, _disk(close_mm * PPMM))
    n, comp, st, _ = cv2.connectedComponentsWithStats(inkm, connectivity=8)
    keep = np.zeros(n, bool)
    for i in range(1, n):
        a = st[i, cv2.CC_STAT_AREA] * px2
        big = max(st[i, cv2.CC_STAT_WIDTH], st[i, cv2.CC_STAT_HEIGHT]) / PPMM
        keep[i] = a >= ink_area and big >= ink_size
    if ink_mode == 'keep':
        # dense parallel hatching: sewn line by line it clumps into a black bar, so a stroke lying
        # mostly within CROWD_MM of a longer kept stroke is left out (every other hatching line stays)
        from scipy import ndimage as ndi
        occ = np.zeros((h, w), bool)
        boxes = ndi.find_objects(comp)
        size = np.array([max(st[i, cv2.CC_STAT_WIDTH], st[i, cv2.CC_STAT_HEIGHT]) for i in range(n)])
        pad = int(math.ceil(CROWD_MM * PPMM)) + 1
        dk = _disk(CROWD_MM * PPMM)
        crowded = 0
        for i in sorted(range(1, n), key=lambda i: -size[i]):
            if not keep[i] or boxes[i - 1] is None:
                continue
            ys, xs = boxes[i - 1]
            y0_, x0_ = max(0, ys.start - pad), max(0, xs.start - pad)
            y1_, x1_ = min(h, ys.stop + pad), min(w, xs.stop + pad)
            mk = comp[y0_:y1_, x0_:x1_] == i
            if occ[y0_:y1_, x0_:x1_][mk].mean() > CROWD_SHARE:
                keep[i] = False
                crowded += 1
                continue
            occ[y0_:y1_, x0_:x1_] |= cv2.dilate(mk.astype(np.uint8), dk) > 0
        rep['ink_crowded_dropped'] = crowded
    rep['ink_bits_dropped'] = int((~keep[1:]).sum())
    inkm = keep[comp]

    # rose buds without a line: their outer edge and the edges of their darkest shade
    rep['rose_line_mm'] = 0.0
    if rose_lines and palette:
        pl = common.rgb_to_lab(np.array(palette, float))
        roses = [c for c in range(len(palette)) if pl[c][1] > ROSE_A and math.hypot(pl[c][1], pl[c][2]) > ROSE_C
                 and ROSE_HUE[0] <= math.degrees(math.atan2(pl[c][2], pl[c][1])) <= ROSE_HUE[1]]
        if roses:
            bud = np.isin(lbl, roses).astype(np.uint8)
            bud = cv2.morphologyEx(bud, cv2.MORPH_OPEN, _disk(0.5 * PPMM))
            lines = np.zeros((h, w), np.uint8)
            # the outer edge of every bud, and the borders between its shades (the petals)
            masks = [bud] + [((lbl == c) & (bud > 0)).astype(np.uint8) for c in roses]
            for mk in masks:
                mk = cv2.morphologyEx(mk, cv2.MORPH_OPEN, _disk(0.4 * PPMM))
                cs, _ = cv2.findContours(mk, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
                cs = [c for c in cs if cv2.contourArea(c) * px2 >= speck]
                cv2.drawContours(lines, cs, -1, 1, max(2, int(round(0.35 * PPMM))))
            # a shade border on the outer edge of the bud is drawn once (the edge line)
            edge = cv2.dilate((bud == 0).astype(np.uint8), _disk(0.3 * PPMM)) > 0
            inner = (lines > 0) & ~edge
            outer = np.zeros((h, w), np.uint8)
            cs, _ = cv2.findContours(bud, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
            cs = [c for c in cs if cv2.contourArea(c) * px2 >= speck]
            cv2.drawContours(outer, cs, -1, 1, max(2, int(round(0.35 * PPMM))))
            lines = ((outer > 0) | inner).astype(np.uint8)
            # only where the drawing has no line of its own near
            near = cv2.dilate(inkm.astype(np.uint8), _disk(0.8 * PPMM)) > 0
            add = (lines > 0) & ~near
            add = cv2.morphologyEx(add.astype(np.uint8), cv2.MORPH_OPEN, _disk(1)) > 0
            n2, comp2, st2, _ = cv2.connectedComponentsWithStats(add.astype(np.uint8), connectivity=8)
            for i in range(1, n2):
                if max(st2[i, cv2.CC_STAT_WIDTH], st2[i, cv2.CC_STAT_HEIGHT]) / PPMM < ink_size:
                    add[comp2 == i] = False
            rep['rose_line_mm'] = round(float(add.sum() * px2 / 0.35), 1)
            inkm = inkm | add

    # write: viewBox in mm of the embroidery
    scale = 1.0 / PPMM
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w * scale:.2f} {h * scale:.2f}" '
             f'width="{w * scale:.2f}mm" height="{h * scale:.2f}mm">',
             '<g id="background"></g>', f'<g id="{fills_layer}">']
    for c, rgb in enumerate(palette):
        r = _rings(lbl == c, scale)
        if r:
            parts.append(f'<path fill="{common.hex_color(rgb)}" d="{_d(r)}"/>')
    parts.append(f'</g><g id="{layer}">')
    if ink_mode == 'keep' and ink_polys:
        # the drawing's own line shapes, exactly (no raster steps): every sub-path of a kept ink bit
        kept = np.zeros(n, bool); kept[1:] = keep[1:]
        sel = []
        for p in ink_polys:
            q = (p - (ox, oy)) * s
            ix = np.clip(q[:, 0].astype(int), 0, w - 1); iy = np.clip(q[:, 1].astype(int), 0, h - 1)
            ids = comp[iy, ix]
            if kept[ids].any():
                sel.append(q * scale)
        if sel:
            d = ' '.join('M' + ' '.join(f'{x:.3f},{y:.3f}' for x, y in p) + 'Z' for p in sel)
            parts.append(f'<path fill="#000000" fill-rule="nonzero" d="{d}"/>')
        add_only = inkm & ~(ink & keep[comp]) if rose_lines else None
        r = _rings(add_only, scale) if add_only is not None and add_only.any() else None
    else:
        r = _rings(inkm, scale)
    if r:
        parts.append(f'<path fill="#000000" d="{_d(r)}"/>')
    parts.append('</g></svg>')
    if out_path is None:
        fd, out_path = tempfile.mkstemp(suffix='_clean.svg')
        os.close(fd)
    with open(out_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(parts))
    rep['colours'] = len(palette)
    # cleaned SVG unit (mm) = (source SVG unit - origin) * scale: a frame given in source units
    # (areas.py, hooping.py) is mapped with it
    rep['to_clean'] = (float(ox), float(oy), float(s_mm))
    return out_path, rep


def clean_for(args_or_opts, src):
    """--clean-svg for a conversion: (cleaned temp SVG, report) or (None, None) when off"""
    g = (lambda k, d=None: args_or_opts.get(k, d)) if isinstance(args_or_opts, dict) else \
        (lambda k, d=None: getattr(args_or_opts, k, d))
    if not g('clean_svg', False):
        return None, None
    return clean(src, float(g('size', 95.0)), int(g('colors', 5) or 5), float(g('clean_close', 0.45)),
                 float(g('clean_ink_area', 1.5)), float(g('clean_ink_size', 2.5)), float(g('clean_speck', 6.0)),
                 bool(g('clean_rose_lines', True)), None, g('layer', 'outlines'), g('fills_layer', 'fills'),
                 common.fabric_dark(g('fabric', 'light')), g('clean_ink', 'merge') or 'merge',
                 g('clean_dark', 'ink') or 'ink')


def main():
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('input')
    ap.add_argument('output')
    ap.add_argument('--size', type=float, default=95.0)
    ap.add_argument('--colors', type=int, default=5)
    add_arguments(ap)
    a = ap.parse_args()
    _, rep = clean(a.input, a.size, a.colors, a.clean_close, a.clean_ink_area, a.clean_ink_size, a.clean_speck,
                   a.clean_rose_lines, a.output)
    print(a.output, rep)


if __name__ == '__main__':
    main()
