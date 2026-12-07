"""
tiles.py - a big design or chart sewn as separate squares, joined by hand like a quilt.

The design is cut by straight lines into equal squares (tiles). Every tile is embroidered
on its own piece of fabric, one PES file per tile, then the pieces are cut out and sewn
together by hand. Nothing has to line up inside the hoop: each tile is a complete small
design, and the seams are straight lines between rows and columns of crosses.

    python svg2pes.py chart.xsd --tiles                      # 4x4" hoop: squares of up to 84 mm
    python svg2pes.py flower.svg --size 200 --tiles --tile-seam 6

Every tile file ends, in its last (darkest) thread, with a guide sewn in running stitch:
  * the label of the tile (row letter + column number, A1 is top left) in the seam
    allowance above the tile, upright, so the tile's top is obvious;
  * the cut line, --tile-seam mm outside the tile;
  * the seam line, exactly on the edge of the tile: the hand seam goes along it.
Everything between the two lines is seam allowance and ends up on the back.

Then the tile's own design follows. Charts keep crosses of --cross mm, and the cuts go
between rows and columns of crosses, so no cross is cut. Back stitches crossing a seam
are cut at the seam. Other modes (outlines, fills, crewel) are clipped to each square.

Pure Python, used by the CLI (svg2pes.py --tiles) and the website (web/core.py).
"""
import argparse
import io
import math
import os
import zipfile

import numpy as np

import pyembroidery as pe

import hooping
import svg2pes
import common

EDGE = 1.0          # mm left free between the cut line and the edge of the hoop field
GUIDE_STITCH = 3.0  # mm, running stitch of the cut and seam lines
LABEL_STITCH = 0.9  # mm, longest stitch of the label letters
U = hooping.U

# ----------------------------------------------------------------------------
# a tiny single-stroke font for the labels: x 0..1, y 0 (top) .. 1 (baseline).
# (polyline, anchor): the glyph is sewn from the anchor to one end, to the other end
# and back to the anchor, so every stroke is sewn twice (reads well at 4 mm).
# ----------------------------------------------------------------------------
GLYPHS = {
    '0': ([(0, 1), (0, 0), (1, 0), (1, 1), (0, 1), (1, 0)], 0),
    '1': ([(0.2, 0.3), (0.6, 0), (0.6, 1)], 2),
    '2': ([(0, 0.15), (0.15, 0), (1, 0), (1, 0.45), (0, 1), (1, 1)], 5),
    '3': ([(0, 0), (1, 0), (1, 0.5), (0.3, 0.5), (1, 0.5), (1, 1), (0, 1)], 6),
    '4': ([(0.75, 1), (0.75, 0), (0, 0.65), (1, 0.65)], 0),
    '5': ([(1, 0), (0, 0), (0, 0.45), (1, 0.45), (1, 1), (0, 1)], 5),
    '6': ([(1, 0), (0, 0), (0, 1), (1, 1), (1, 0.5), (0, 0.5)], 2),
    '7': ([(0, 0), (1, 0), (0.35, 1)], 2),
    '8': ([(0, 1), (0, 0), (1, 0), (1, 1), (0, 1), (0, 0.5), (1, 0.5)], 0),
    '9': ([(0, 1), (1, 1), (1, 0), (0, 0), (0, 0.5), (1, 0.5)], 0),
    'A': ([(0, 1), (0.5, 0), (1, 1), (0.75, 0.5), (0.25, 0.5)], 0),
    'B': ([(0, 1), (0, 0), (0.8, 0), (0.8, 0.45), (0, 0.45), (1, 0.45), (1, 1), (0, 1)], 0),
    'C': ([(1, 0), (0, 0), (0, 1), (1, 1)], 2),
    'D': ([(0, 1), (0, 0), (0.6, 0), (1, 0.35), (1, 0.65), (0.6, 1), (0, 1)], 0),
    'E': ([(1, 0), (0, 0), (0, 0.5), (0.7, 0.5), (0, 0.5), (0, 1), (1, 1)], 5),
    'F': ([(1, 0), (0, 0), (0, 0.5), (0.7, 0.5), (0, 0.5), (0, 1)], 5),
    'G': ([(1, 0), (0, 0), (0, 1), (1, 1), (1, 0.5), (0.5, 0.5)], 2),
    'H': ([(0, 0), (0, 1), (0, 0.5), (1, 0.5), (1, 0), (1, 1)], 1),
    'J': ([(0.3, 0), (1, 0), (1, 1), (0, 1), (0, 0.7)], 3),
    'K': ([(1, 0), (0, 0.55), (0, 0), (0, 1), (0, 0.55), (1, 1)], 3),
    'L': ([(0, 0), (0, 1), (1, 1)], 1),
    'M': ([(0, 1), (0, 0), (0.5, 0.5), (1, 0), (1, 1)], 0),
    'N': ([(0, 1), (0, 0), (1, 1), (1, 0)], 0),
    'P': ([(0, 1), (0, 0), (1, 0), (1, 0.5), (0, 0.5)], 0),
    'Q': ([(0.6, 0.6), (1, 1), (0, 1), (0, 0), (1, 0), (1, 1)], 2),
    'R': ([(0, 1), (0, 0), (1, 0), (1, 0.5), (0, 0.5), (1, 1)], 0),
    'S': ([(0, 1), (0.8, 1), (1, 0.8), (1, 0.65), (0.8, 0.5), (0.2, 0.5), (0, 0.35), (0, 0.2), (0.2, 0), (1, 0)], 0),
    'T': ([(0, 0), (1, 0), (0.5, 0), (0.5, 1)], 3),
    'U': ([(0, 0), (0, 1), (1, 1), (1, 0)], 1),
    'V': ([(0, 0), (0.5, 1), (1, 0)], 1),
    'W': ([(0, 0), (0.25, 1), (0.5, 0.4), (0.75, 1), (1, 0)], 1),
    'X': ([(0, 0), (1, 1), (0.5, 0.5), (0, 1), (1, 0)], 1),
    'Y': ([(0, 0), (0.5, 0.5), (1, 0), (0.5, 0.5), (0.5, 1)], 4),
    'Z': ([(0, 0), (1, 0), (0, 1), (1, 1)], 2),
}
ROW_LETTERS = 'ABCDEFGHJKLMNPQRSTUVWXYZ'      # no I and O: they read like 1 and 0


def row_name(r):
    n = len(ROW_LETTERS)
    s = ''
    r += 1
    while r:
        r, k = divmod(r - 1, n)
        s = ROW_LETTERS[k] + s
    return s


def tile_label(bx, by):
    return f'{row_name(by)}{bx + 1}'


def _subdivide(pts, step):
    out = [pts[0]]
    for a, b in zip(pts[:-1], pts[1:]):
        L = math.dist(a, b)
        if L < 1e-6:
            continue
        n = max(1, int(math.ceil(L / step - 1e-9)))
        for k in range(1, n + 1):
            out.append((a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n))
    return out


def label_run(text, x, base_y, h):
    """the label as one run of points (mm): glyphs of height h, the first starting at x on
    the baseline base_y; consecutive glyphs are joined along the baseline (it reads as an
    underline, which also shows where the bottom of the label is)"""
    w, gap = 0.6 * h, 0.4 * h
    run = []
    for ch in text:
        poly, k = GLYPHS[ch]
        P = [(x + px * w, base_y - (1 - py) * h) for px, py in poly]
        # anchor -> first point -> last point -> back to the anchor
        seq = P[k::-1] + P[1:] + P[len(P) - 2:k - 1:-1] if k else P + P[-2::-1]
        if run:
            run.append(seq[0])
        run += seq
        x += w + gap
    return _subdivide(run, LABEL_STITCH), x - gap


def label_width(text, h):
    return len(text) * 0.6 * h + max(0, len(text) - 1) * 0.4 * h


def guide_run(side, seam, label):
    """One run (mm, tile frame: (0, 0) top-left corner of the tile) sewn last: the label in
    the allowance above the tile, the cut line seam mm outside, the seam line on the edge.
    Everything that joins them lies in the allowance."""
    h = max(2.0, min(4.0, seam - 2.4))
    base = -(seam - h) / 2
    lx = min(3.0, max(0.5, (side - label_width(label, h)) / 2))
    run, xe = label_run(label, lx, base, h)
    xe += 0.8 * h                    # along the baseline, clear of the last glyph, then up
    run += _subdivide([run[-1], (xe, base)], LABEL_STITCH)[1:]
    # up to the cut line, around it (clockwise), down to the seam line, around it
    s = seam
    cut = [(xe, -s), (side + s, -s), (side + s, side + s), (-s, side + s), (-s, -s), (xe, -s)]
    edge = [(xe, 0.0), (side, 0.0), (side, side), (0.0, side), (0.0, 0.0), (xe, 0.0)]
    run += _subdivide([run[-1], (xe, -s)], GUIDE_STITCH)[1:]
    run += _subdivide(cut, GUIDE_STITCH)[1:]
    run += _subdivide([(xe, -s), (xe, 0.0)], GUIDE_STITCH)[1:]
    run += _subdivide(edge, GUIDE_STITCH)[1:]
    return run


def with_guide(pat, run, centre, grey=(110, 110, 110)):
    """pat (0.1 mm around centre) with the guide run sewn last, in pat's last thread: the
    threads go from light to dark, so the guide is in the darkest one and shows on the
    fabric, and it costs no extra thread change"""
    cx, cy = centre
    out = pe.EmbPattern()
    body = hooping._body(pat)
    if pat.threadlist:
        for th in pat.threadlist:
            out.add_thread(th)
    else:
        out.add_thread({'color': common.rgb_int(grey), 'name': 'Guide', 'hex': common.hex_color(grey)})
    out.stitches.extend(body)
    if body and (body[-1][2] & pe.COMMAND_MASK) != pe.TRIM:
        out.add_command(pe.TRIM)
    P = np.array(run, float)
    out.add_stitch_absolute(pe.JUMP, (P[0][0] - cx) * U, (P[0][1] - cy) * U)
    seq = [P[0]] + svg2pes.lock(P, True) + list(P[1:]) + svg2pes.lock(P, False)
    for x, y in seq:
        out.add_stitch_absolute(pe.STITCH, (x - cx) * U, (y - cy) * U)
    out.add_command(pe.TRIM)
    out.add_command(pe.END)
    return out


# ----------------------------------------------------------------------------
# layout
# ----------------------------------------------------------------------------
def side_max(args):
    field = hooping.parse_hoop(args.hoop)
    seam = float(args.tile_seam)
    if seam < 3:
        raise SystemExit('--tile-seam must be at least 3 mm (room for the label)')
    s = min(field) - 2 * EDGE - 2 * seam
    if s < 20:
        raise SystemExit(f'--tile-seam {seam:g} mm leaves too little of the {field[0]:g} x {field[1]:g} mm hoop')
    return s, field, seam


def grid_layout(n_cols, n_rows, limit):
    """equal squares of at most `limit` units covering n_cols x n_rows: (nbx, nby, side)"""
    nbx = max(1, math.ceil(n_cols / limit - 1e-9))
    nby = max(1, math.ceil(n_rows / limit - 1e-9))
    return nbx, nby, max(n_cols / nbx, n_rows / nby)


def _clip_segment(x1, y1, x2, y2, r):
    """Liang-Barsky clip of a segment to r = (x0, y0, x1, y1), None when outside"""
    t0, t1 = 0.0, 1.0
    dx, dy = x2 - x1, y2 - y1
    for p, q in ((-dx, x1 - r[0]), (dx, r[2] - x1), (-dy, y1 - r[1]), (dy, r[3] - y1)):
        if abs(p) < 1e-12:
            if q < 0:
                return None
            continue
        t = q / p
        if p < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return None
    a = (x1 + t0 * dx, y1 + t0 * dy)
    b = (x1 + t1 * dx, y1 + t1 * dy)
    if math.dist(a, b) < 1e-6:
        return None
    return (*a, *b)


def _best_offset(cells, slack, T, n):
    """columns of empty fabric left of the design (0..slack) so that the n-1 vertical seams
    every T columns cut as few same-colour neighbours as possible; ties: the most centred"""
    rows, cols = cells.shape
    best = None
    for o in range(slack + 1):
        cost = 0
        for k in range(1, n):
            c = int(round(k * T - o))        # first design column right of the seam
            if 0 < c < cols:
                a, b = cells[:, c - 1], cells[:, c]
                cost += int(((a >= 0) & (a == b)).sum()) * 2 + int(((a >= 0) & (b >= 0)).sum())
        key = (cost, abs(o - slack / 2))
        if best is None or key < best[0]:
            best = (key, o)
    return best[1]


def split_cross(args, cells, palette, cell, lines=(), knots=(), outline=None, blends=None):
    """crosses (colour per cell, -1 empty) cut into equal squares of whole cells"""
    import crossstitch
    smax, field, seam = side_max(args)
    rows, cols = cells.shape
    lim = int(math.floor(smax / cell + 1e-6))
    if lim < 4:
        raise SystemExit(f'crosses of {cell:g} mm: a {smax:.0f} mm tile holds less than 4 of them')
    nbx, nby, _ = grid_layout(cols, rows, lim)
    T = int(math.ceil(max(cols / nbx, rows / nby) - 1e-9))
    # where the design sits in the tile grid (empty fabric around it): the seams go where
    # they show least (between different colours or through empty fabric), else centred
    ox = _best_offset(cells, nbx * T - cols, T, nbx)
    oy = _best_offset(cells.T, nby * T - rows, T, nby)
    big = np.full((nby * T, nbx * T), -1, cells.dtype)
    big[oy:oy + rows, ox:ox + cols] = cells
    lines = [(x1 + ox, y1 + oy, x2 + ox, y2 + oy, c) for x1, y1, x2, y2, c in lines]
    knots = [(x + ox, y + oy, c) for x, y, c in knots]
    passes = int(args.cross_passes)
    ppmm = min(float(args.ppmm), 12.0)
    a = argparse.Namespace(**vars(args))
    a.cross_min_piece = 1
    side = T * cell
    shape = (int(math.ceil((side + 2) * ppmm)), int(math.ceil((side + 2) * ppmm)))
    parts = []
    for by in range(nby):
        for bx in range(nbx):
            r = (bx * T, by * T, (bx + 1) * T, (by + 1) * T)
            sub = big[r[1]:r[3], r[0]:r[2]]
            pl = []
            for x1, y1, x2, y2, c in lines:
                s = _clip_segment(x1, y1, x2, y2, r)
                if s is not None:
                    pl.append((s[0] - r[0], s[1] - r[1], s[2] - r[0], s[3] - r[1], c))
            pk = [(x - r[0], y - r[1], c) for x, y, c in knots if r[0] <= x < r[2] and r[1] <= y < r[3]]
            st = dict(trims=0)
            if (sub >= 0).any():
                pat, _, _, st, _, _ = crossstitch.sew_cells(a, sub, palette, cell, passes, ppmm, 1.0, 1.0, side, side,
                                                            shape, pl, pk, keep_crosses=True, blends=blends)
            elif pl or pk:
                pat = pe.EmbPattern()
                routes = crossstitch.backstitch_routes(pl, pk, cell, 1.0, 1.0, hooping._lab(palette))
                hooping._sew_routes(pat, routes, palette, (side / 2 + 1, side / 2 + 1))
            else:
                pat = pe.EmbPattern()
            rect = (r[0] * cell, r[1] * cell, r[2] * cell, r[3] * cell)     # tile in design mm
            centre = ((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2)
            if outline is not None:
                # outline() works in the frame of the cells before centring
                orect = (rect[0] - ox * cell, rect[1] - oy * cell, rect[2] - ox * cell, rect[3] - oy * cell)
                o = outline(orect, 0, 1, 1)
                if o is not None:
                    opat, oc = o
                    hooping.append_pattern(pat, opat, oc[0] - (centre[0] - ox * cell), oc[1] - (centre[1] - oy * cell))
            parts.append(_part(pat, bx, by, nbx, rect, centre, side, seam,
                               crosses=int((sub >= 0).sum()), design_trims=int(st.get('trims', 0))))
    return parts, dict(nbx=nbx, nby=nby, size_mm=(nbx * side, nby * side), cell=cell, field=field, seam=seam,
                       side=side, design_mm=(cols * cell, rows * cell), cells=T)


def _part(pat, bx, by, nbx, rect, centre, side, seam, **extra):
    label = tile_label(bx, by)
    run = [(rect[0] + x, rect[1] + y) for x, y in guide_run(side, seam, label)]
    final = with_guide(pat, run, centre)
    empty = not hooping._body(pat)
    return dict(block=by * nbx + bx, bx=bx, by=by, label=label, centre=centre, rect=rect, pattern=final,
                empty=empty, checks=[], marks_in=[], marks_out=[], check_threads=0, **extra)


def split_svg(args, src):
    """modes without crosses: the design clipped to equal squares, each converted on its own"""
    import handfill
    import layers
    smax, field, seam = side_max(args)
    need = layers.needed_layers(args.mode, args.layer, args.fills_layer)
    wants_outline = args.mode in ('outlines', 'both') or (args.mode == 'crewel' and args.crewel_outline)
    groups = handfill.fill_groups(src, args.fills_layer) if args.fills_layer in need else []
    opolys = []
    if wants_outline:
        try:
            opolys = list(svg2pes.outline_polygons(src, args.layer)[0])
        except SystemExit:
            if args.mode == 'outlines':
                raise
    allp = np.vstack([p for _, ps in groups for p in ps] + opolys)
    bbox = (*allp.min(0), *allp.max(0))
    scale = args.size / max(bbox[2] - bbox[0], bbox[3] - bbox[1])     # mm per SVG unit
    W_mm, H_mm = (bbox[2] - bbox[0]) * scale, (bbox[3] - bbox[1]) * scale
    if groups:
        k = args.crewel_colors if args.mode == 'crewel' else args.colors
        groups = hooping._global_palette(groups, bbox, args.size, max(1, int(k)), args.seed)
    nbx, nby, side = grid_layout(W_mm, H_mm, smax)
    # where the design sits in the tile grid: seams where they show least (1 mm raster)
    lab = np.full((int(math.ceil(H_mm)) + 1, int(math.ceil(W_mm)) + 1), -1, np.int32)
    for gi, (_, polys) in enumerate(groups):
        lab[svg2pes.fill_nonzero(polys, bbox[0], bbox[1], scale, lab.shape[1], lab.shape[0])] = gi
    if opolys:
        lab[svg2pes.fill_nonzero(opolys, bbox[0], bbox[1], scale, lab.shape[1], lab.shape[0])] = len(groups)
    ox = _best_offset(lab, int(nbx * side - W_mm), side, nbx)
    oy = _best_offset(lab.T, int(nby * side - H_mm), side, nby)
    parts = []
    for by in range(nby):
        for bx in range(nbx):
            rect = (bx * side, by * side, (bx + 1) * side, (by + 1) * side)
            r_svg = (bbox[0] + (rect[0] - ox) / scale, bbox[1] + (rect[1] - oy) / scale,
                     bbox[0] + (rect[2] - ox) / scale, bbox[1] + (rect[3] - oy) / scale)
            fg = []
            for rgb, polys in groups:
                cp = [q for q in (hooping.clip_polygon(p, r_svg) for p in polys) if q is not None]
                if cp:
                    fg.append((rgb, cp))
            op = [q for q in (hooping.clip_polygon(p, r_svg) for p in opolys) if q is not None]
            centre = ((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2)
            mode = args.mode
            if mode == 'both' and not op:
                mode = 'handfill'
            elif mode == 'both' and not fg:
                mode = 'outlines'
            pat, trims = pe.EmbPattern(), 0
            if (fg or op) and not (mode in ('handfill', 'crewel') and not fg) and not (mode == 'outlines' and not op):
                path = hooping._write_svg(r_svg, fg, op, args.fills_layer, args.layer)
                opts = {k: v for k, v in vars(args).items() if k in svg2pes.default_options()}
                opts.update(mode=mode, size=side, bbox=r_svg, hoopings=False, tiles=False)
                try:
                    res = svg2pes.convert(path, **opts)
                    pat = pe.read_pes(io.BytesIO(res['pes']))
                    for th, t in zip(pat.threadlist, res['stats'].get('threads') or []):
                        if t['brand']:
                            th.design_hex = t['design']
                    trims = int(res['stats'].get('jumps', res['stats'].get('trims', 0)))
                except SystemExit as e:
                    if 'empty' not in str(e) and 'nothing to embroider' not in str(e):
                        raise
                finally:
                    os.remove(path)
            parts.append(_part(pat, bx, by, nbx, rect, centre, side, seam, design_trims=trims))
    return parts, dict(nbx=nbx, nby=nby, size_mm=(nbx * side, nby * side), cell=None, field=field, seam=seam,
                       side=side, design_mm=(W_mm, H_mm))


def split(args):
    """Cut the design in args.input into tiles. Returns dict(parts, info) like hooping.split."""
    import crossstitch
    import layers
    tmp = None
    if crossstitch.is_chart(args.input):
        args.mode = 'cross'
        d = crossstitch.chart_data(args)
        blends = crossstitch.blend_threads(d['chart']['palette']) if getattr(args, 'chart_blends', 'split') == 'split' else {}
        parts, info = split_cross(args, d['cells'], d['palette'], float(args.cross), d['lines'], d['knots'],
                                  blends=blends)
        info['chart'] = [int(d['chart']['width']), int(d['chart']['height'])]
    else:
        src, notes, tmp = layers.prepare(args.input, layers.needed_layers(args.mode, args.layer, args.fills_layer),
                                         args.outline_source)
        try:
            if args.mode in hooping.CROSS_MODES:
                a = argparse.Namespace(**vars(args))
                a.hoop_overlap = 0.0        # the outlines of --mode cross-outline stop at the seam
                grid, palette, cell, outline = hooping._svg_cross(a, src)
                parts, info = split_cross(a, grid, palette, cell, outline=outline)
            else:
                parts, info = split_svg(args, src)
        finally:
            if tmp:
                os.remove(tmp)
        info['layer_notes'] = notes
    if all(p['empty'] for p in parts):
        raise SystemExit('nothing to embroider')
    for n, p in enumerate(parts, 1):
        p['number'] = n
        p['pes'], p['info'] = hooping.pattern_info(p['pattern'], getattr(args, 'threads', 'design'))
        p['ext'] = getattr(args, 'format', None) or 'pes'
        p['data'] = svg2pes.export(p['pes'], p['ext'])    # the file in the chosen format
    info['mode'] = args.mode
    info['tiles'] = True
    W, H = info['field']
    for p in parts:
        bw, bh = p['info']['bbox_mm']
        p['fits'] = bw <= W + 1e-6 and bh <= H + 1e-6
    return dict(parts=parts, info=info)


def part_names(base, parts):
    return [f'{base}_tile{p["label"]}.{p.get("ext", "pes")}' for p in parts]


def plan_lines(result, base):
    """the assembly guide as text (English, like the rest of the program)"""
    parts, info = result['parts'], result['info']
    names = part_names(base, parts)
    side, seam = info['side'], info['seam']
    dw, dh = info['design_mm']
    W, H = info['field']
    cross = info.get('cell')
    L = [f'{base}: {dw:.0f} x {dh:.0f} mm design as {len(parts)} squares ({info["nbx"]} across x {info["nby"]} down), '
         f'hoop field {W:g} x {H:g} mm' + (f', crosses {cross:g} mm ({info["cells"]} x {info["cells"]} per square)' if cross else '') + '.']
    L.append(f'Every square is {side:.1f} x {side:.1f} mm when finished; cut it {side + 2 * seam:.1f} x '
             f'{side + 2 * seam:.1f} mm ({seam:g} mm seam allowance on every side). The finished piece is '
             f'{info["size_mm"][0]:.0f} x {info["size_mm"][1]:.0f} mm.')
    L.append('Labels: a letter for the row (A at the top), a number for the column (1 at the left). A1 is the top-left '
             'square.')
    L.append('')
    L.append('1. Embroider. Every square on its own piece of fabric with stabilizer. The last thread ends with a '
             'guide in running stitch: the label of the square (in the allowance above it, upright), the outer cut '
             'line and the inner seam line on the very edge of the square.')
    L.append('2. Cut. Remove the stabilizer, press, cut every square on the outer line.')
    L.append('3. Lay out. Put the squares face up as in the plan: labels on top, read upright.')
    L.append('4. Join the rows. Two neighbours face to face, pin through the corners of their seam lines, sew by hand '
             'along the seam line with small running or back stitches. Press the allowances open. Then A1 + A2, '
             'A2 + A3 ... and the same for every row.')
    L.append('5. Join the rows to each other the same way, with pins exactly through the seam crossings, so the '
             'corners of the squares meet.')
    L.append('')
    for p, nm in zip(parts, names):
        i = p['info']
        what = 'plain square: only the guide' if p['empty'] else \
            (f'{p["crosses"]} crosses, ' if p.get('crosses') else '') + f'{i["stitches"]} stitches, ' \
            f'{i["colors"]} thread blocks, {p["design_trims"]} jumps with trims in the design'
        L.append(f'{p["label"]}. {nm}: {what}.' + ('' if p['fits'] else ' DOES NOT FIT THE HOOP.'))
        th = i.get('threads') or []
        if th and th[0]['brand'] and not p['empty']:
            L.append('   Threads: ' + ', '.join(f"{t['n']}. {t['number']} {t['name']}" for t in th))
    import threads as _threads
    allth = [t for p in parts if not p['empty'] for t in (p['info'].get('threads') or [])]
    if allth and allth[0]['brand']:
        buy = _threads.shopping_list(allth)
        L.append('')
        L.append(f"Threads to buy ({allth[0]['brand']}), {len(buy)} spool(s): "
                 + ', '.join(f"{b['number']} {b['name']}" for b in buy) + '.')
    return L


def plan_png(result, base, lines=None):
    """the printable plan: the squares laid out with a gap, labels, then the guide text"""
    from PIL import Image, ImageDraw
    import textwrap
    parts, info = result['parts'], result['info']
    side, seam = info['side'], info['seam']
    nbx, nby = info['nbx'], info['nby']
    gap = seam * 0.8
    tw, th = nbx * side + (nbx - 1) * gap, nby * side + (nby - 1) * gap
    page_w = 1600
    k = min((page_w - 80) / tw, 1500 / th)
    draw_w, draw_h = int(tw * k), int(th * k)
    lines = lines if lines is not None else plan_lines(result, base)
    font = hooping._font(22)
    big = hooping._font(int(min(90, max(20, k * side * 0.18))))
    wrapped = []
    for ln in lines:
        wrapped += textwrap.wrap(ln, 120, subsequent_indent='     ') or ['']
    img = Image.new('RGB', (page_w, draw_h + 140 + 30 * len(wrapped) + 40), (255, 255, 255))
    d = ImageDraw.Draw(img)
    ox, oy = 40 + (page_w - 80 - draw_w) / 2, 80
    d.text((40, 24), f'{base}: {len(parts)} squares, sew them together like this', fill=(0, 0, 0), font=hooping._font(30))
    by_num = {p['number']: p for p in parts}
    for num, pts in hooping.global_stitches(result):
        p = by_num[num]
        sx = ox + p['bx'] * (side + gap) * k
        sy = oy + p['by'] * (side + gap) * k

        def P(x, y, p=p, sx=sx, sy=sy):
            return (sx + (x - p['rect'][0]) * k, sy + (y - p['rect'][1]) * k)
        d.rectangle([P(p['rect'][0], p['rect'][1]), P(p['rect'][2], p['rect'][3])], fill=(250, 248, 244))
        prev = None
        for n_, (x, y, kind, rgb, ti) in enumerate(pts):
            inside = p['rect'][0] - 1e-6 <= x <= p['rect'][2] + 1e-6 and p['rect'][1] - 1e-6 <= y <= p['rect'][3] + 1e-6
            q = P(x, y)
            if prev is not None and kind == 'stitch' and inside and prev[1]:
                d.line([prev[0], q], fill=rgb, width=max(1, int(round(k * 0.35))))
            prev = (q, inside)
        d.rectangle([P(p['rect'][0], p['rect'][1]), P(p['rect'][2], p['rect'][3])], outline=(120, 120, 120), width=2)
        lx, ly = P(p['rect'][0] + side / 2, p['rect'][1] + side / 2)
        r = big.size if hasattr(big, 'size') else 30
        d.rounded_rectangle([lx - r * 1.1, ly - r * 0.7, lx + r * 1.1, ly + r * 0.7], radius=8,
                            fill=(255, 255, 255), outline=(194, 24, 91), width=3)
        d.text((lx, ly), p['label'], fill=(194, 24, 91), font=big, anchor='mm')
    ty = oy + draw_h + 40
    for ln in wrapped:
        d.text((40, ty), ln, fill=(0, 0, 0), font=font)
        ty += 30
    buf = io.BytesIO()
    img.save(buf, 'PNG', optimize=True)
    return buf.getvalue()


def zip_bytes(result, base, lines, png):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for p, nm in zip(result['parts'], part_names(base, result['parts'])):
            z.writestr(nm, p.get('data', p['pes']))
        z.writestr(f'{base}_tiles.png', png)
        z.writestr(f'{base}_tiles.txt', '\r\n'.join(lines) + '\r\n')
    return buf.getvalue()


def run_cli(args):
    out = args.output or os.path.splitext(args.input)[0] + '.pes'
    base_path = os.path.splitext(out)[0]
    base = os.path.basename(base_path)
    folder = os.path.dirname(base_path)
    res = split(args)
    lines = plan_lines(res, base)
    for p, nm in zip(res['parts'], part_names(base, res['parts'])):
        with open(os.path.join(folder, nm), 'wb') as f:
            f.write(p.get('data', p['pes']))
        print(f'wrote {os.path.join(folder, nm)}')
    png = plan_png(res, base, lines)
    with open(base_path + '_tiles.png', 'wb') as f:
        f.write(png)
    with open(base_path + '_tiles.txt', 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    print(f'plan {base_path}_tiles.png, {base_path}_tiles.txt')
    print()
    for ln in lines:
        print(ln)


def convert(path, base='design', **options):
    """library entry point for the website, like hooping.convert"""
    opts = svg2pes.default_options()
    opts.update(options)
    args = argparse.Namespace(input=path, output=None, preview=None, no_preview=True, **opts)
    res = split(args)
    lines = plan_lines(res, base)
    png = plan_png(res, base, lines)
    return dict(result=res, lines=lines, png=png, zip=zip_bytes(res, base, lines, png))
