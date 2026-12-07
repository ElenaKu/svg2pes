"""
chartstyles.py - sew a hand cross-stitch chart (.xsd) in another machine embroidery style.

A chart is a grid of coloured cells. For every style except cross-stitch, cells of one
colour that touch are merged into colour areas, the pixel stairs of the grid are smoothed
into curves, and the areas are written into an SVG with the usual layers:

  fills      one shape per colour area, in the chart's thread colours
  outlines   back stitches and french knots of the chart (if any)
  c0, c1...  the areas, back stitches and knots of one thread colour each

Every thread colour is then sewn on its own through svg2pes.build: lines up to about
1.5 cells wide along their middle, wider areas outlined and filled. Single cells become
round dots. Styles (--chart-style):

  satin      machine fill: lines as narrow satin, wider areas satin or tatami
  stem       stem-stitch lines and a light sparse fill in wider areas, like hand embroidery

    python svg2pes.py chart.xsd --chart-style satin

Pure Python (numpy / scipy / opencv-headless / shapely / pyembroidery), runs in Pyodide.
"""
import argparse
import io
import os
import tempfile

import numpy as np
from scipy import ndimage as ndi

import pyembroidery as pe

import svg2pes

CELL = 10.0          # SVG units per chart cell
SUB = 8              # raster px per cell while smoothing


def _hex(rgb):
    return '#%02x%02x%02x' % tuple(int(v) for v in rgb[:3])


def _lum(rgb):
    r, g, b = [v / 255.0 for v in rgb[:3]]
    return 0.299 * r + 0.587 * g + 0.114 * b


def smooth_labels(cells, sub=SUB, sigma=0.38, level=0.42):
    """Label image (sub px per cell, -1 empty) with the grid stairs rounded off.
    Every colour is blurred on its own and kept where it is strong enough, so a line
    of cells that only touch at corners (diagonal arms) stays one connected line."""
    rows, cols = cells.shape
    pad = 1
    big = np.kron(np.pad(cells, pad, constant_values=-1), np.ones((sub, sub), int))
    used = [int(c) for c in np.unique(cells) if c >= 0]
    best = np.zeros(big.shape, float)
    lab = np.full(big.shape, -1, int)
    for c in used:
        b = ndi.gaussian_filter((big == c).astype(float), sigma * sub)
        take = (b >= level) & (b > best)
        lab[take] = c
        best = np.maximum(best, np.where(take, b, best))
    return lab, pad * sub


def colour_polygons(lab, c, sub, off):
    """shapely (Multi)Polygon of colour c, in SVG units (CELL per chart cell)"""
    import cv2
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    m = (lab == c).astype(np.uint8)
    cs, hier = cv2.findContours(m, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    if hier is None:
        return None
    hier = hier[0]
    k = CELL / sub
    polys = []
    for i, cn in enumerate(cs):
        if hier[i][3] != -1 or len(cn) < 3:
            continue
        shell = (cn[:, 0, :].astype(float) + 0.5 - off) * k
        holes = []
        j = hier[i][2]
        while j != -1:
            if len(cs[j]) >= 3:
                holes.append((cs[j][:, 0, :].astype(float) + 0.5 - off) * k)
            j = hier[j][0]
        pg = Polygon(shell, holes).buffer(0)
        if not pg.is_empty:
            polys.append(pg.simplify(0.15 * k * sub / 8))
    return unary_union(polys) if polys else None


def _d(geom):
    parts = getattr(geom, 'geoms', [geom])
    out = []
    for p in parts:
        for ring in [p.exterior] + list(p.interiors):
            xy = np.asarray(ring.coords)[:-1]
            if len(xy) < 3:
                continue
            out.append('M' + ' L'.join(f'{x:.2f},{y:.2f}' for x, y in xy) + ' Z')
    return ' '.join(out)


def chart_svg(cells, palette, lines=(), knots=(), line_w=2.0, knot_d=6.0):
    """SVG text of a chart as smooth colour areas: layer fills (every area), c<i> (the
    areas of thread colour i, with its back stitches as thin lines line_w wide and its
    french knots as dots knot_d across, SVG units) and outlines (back stitches and knots)"""
    from shapely.geometry import LineString, Point
    from shapely.ops import unary_union
    rows, cols = cells.shape
    lab, off = smooth_labels(cells)
    W, H = cols * CELL, rows * CELL
    extra = {}
    for x1, y1, x2, y2, p in lines:
        g = LineString([(x1 * CELL, y1 * CELL), (x2 * CELL, y2 * CELL)]).buffer(line_w / 2, cap_style=1)
        extra.setdefault(int(p), []).append(g)
    for x, y, p in knots:
        extra.setdefault(int(p), []).append(Point(x * CELL, y * CELL).buffer(knot_d / 2))
    fills, per, outl = [], [], []
    colours = sorted({int(c) for c in np.unique(cells) if c >= 0} | set(extra))
    for c in colours:
        col = _hex(palette[c])
        g = colour_polygons(lab, c, SUB, off) if (cells == c).any() else None
        if g is not None and not g.is_empty:
            fills.append(f'<path fill="{col}" d="{_d(g)}"/>')
        e = unary_union(extra[c]) if c in extra else None
        if e is not None:
            outl.append(f'<path fill="{col}" d="{_d(e)}"/>')
        both = [x for x in (g, e) if x is not None and not x.is_empty]
        if both:
            per.append(f'<g id="c{c}"><path fill="{col}" d="{_d(unary_union(both))}"/></g>')
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:g} {H:g}" width="{W:g}" height="{H:g}">',
           '<g id="fills">' + ''.join(fills) + '</g>'] + per
    if outl:
        out.append('<g id="outlines">' + ''.join(outl) + '</g>')
    out.append('</svg>')
    return '\n'.join(out), colours


# ----------------------------------------------------------------------------
# styles
# ----------------------------------------------------------------------------
STYLES = ('cross', 'satin', 'stem')
# per-colour line styles: options of svg2pes.build for the areas of one thread colour.
# blob_width: lines up to about 1.5 cells wide are sewn along their middle, wider areas
# are outlined (and filled where the style fills); small spurs and pieces are kept,
# because in a chart every cell is drawn on purpose
_LINE_STYLE = {
    'satin':   dict(line='satin', fill='auto'),
    'stem':    dict(line='stem', fill='light'),
}
MIN_CELL = 0.6       # mm: smaller chart cells can not be sewn as separate lines


def add_arguments(ap):
    g = ap.add_argument_group('cross-stitch charts (.xsd) in other styles')
    g.add_argument('--chart-style', choices=list(STYLES), default='cross',
                   help='cross-stitch charts (.xsd) only: how to sew the chart. cross = machine cross-stitch, '
                        'one cross per cell (default). The other styles merge touching cells of one colour into '
                        'smooth areas: satin = machine fill, lines one cell wide as narrow satin, wider areas '
                        'satin or tatami; stem = stem-stitch lines and a light sparse fill in wider areas, '
                        'like hand embroidery. Single cells become round dots')
    return ap


def _rgb_image(cells, palette, shape, ppmm, cell, bg=(255, 255, 255)):
    """picture of the smoothed chart colours in the raster frame (1 mm margin)"""
    lab, off = smooth_labels(cells)
    h, w = shape
    k = SUB / cell                                   # label px per mm
    yy = ((np.arange(h) / ppmm - 1.0) * k + off).astype(int)
    xx = ((np.arange(w) / ppmm - 1.0) * k + off).astype(int)
    ok_y = (yy >= 0) & (yy < lab.shape[0]); ok_x = (xx >= 0) & (xx < lab.shape[1])
    sub = np.full((h, w), -1, int)
    sub[np.ix_(ok_y, ok_x)] = lab[np.ix_(yy[ok_y], xx[ok_x])]
    rgb = np.empty((h, w, 3), np.uint8); rgb[:] = bg
    for c in np.unique(sub[sub >= 0]):
        col = np.array(palette[c][:3], float)
        rgb[sub == c] = (0.35 * col + 0.65 * 255).astype(np.uint8)    # pale: the stitches go on top
    return rgb


def lone_cells(cells, knots):
    """cells with no neighbour of their colour (not even at a corner) are dots: smoothed
    alone they would melt away, so they are sewn like french knots (a round dot)"""
    cells = cells.copy()
    knots = list(knots)
    pad = np.pad(cells, 1, constant_values=-1)
    same = np.zeros(cells.shape, int)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy or dx:
                same += pad[1 + dy:1 + dy + cells.shape[0], 1 + dx:1 + dx + cells.shape[1]] == cells
    for r, c in zip(*np.nonzero((cells >= 0) & (same == 0))):
        knots.append((c + 0.5, r + 0.5, int(cells[r, c])))
        cells[r, c] = -1
    return cells, knots


def chart_cell_mm(cols, rows, args, region):
    """chart cell size, mm: like the crosses, a picked part uses --cross, the whole chart
    is made to fit --size"""
    import crossstitch
    cell = float(args.cross) if region else crossstitch.chart_cell(cols, rows, args.cross, args.size)
    if cell < MIN_CELL:
        raise SystemExit(f'the chart is {cols} x {rows} cells: in {args.size:g} mm one cell would be '
                         f'{cell:.2f} mm, too small to sew. Use a bigger --size (hoop) or a part of the chart')
    return cell


def _sew_lines(svg, colours, palette, names, cell, W, H, args):
    """each thread colour through svg2pes.build (its own layer c<i>), light to dark"""
    style = args.chart_style
    ppmm = min(float(args.ppmm), 12.0)
    order = sorted(colours, key=lambda c: -_lum(palette[c]))
    size = max(W, H) / CELL * cell
    out = pe.EmbPattern()
    sp, ti, pal, mask = [], [], [], None
    stats = dict(jumps=0, trims=0, travel_mm=0.0, travel_hidden_mm=0.0, total_mm=0.0, bridges=0)
    for n, c in enumerate(order):
        o = dict(vars(args))
        o.update(input=svg, output=None, preview=None, no_preview=True, layer=f'c{c}', bbox=(0, 0, W, H),
                 size=size, ppmm=ppmm, blob_width=1.5 * cell, bridge=2.8 * cell, spur=0.45 * cell,
                 min_piece=0.65 * cell, speck=min(0.3, 0.3 * cell), line_width=0.85 * cell,
                 passes=1, **_LINE_STYLE[style])
        a = argparse.Namespace(**o)
        try:
            pat, csp, st, m = svg2pes.build(a)
        except (ValueError, SystemExit):
            continue                               # nothing of this colour survives (specks only)
        if n and out.stitches:
            out.add_command(pe.COLOR_CHANGE)
        r, g, b = [int(v) for v in palette[c][:3]]
        out.add_thread({'color': (r << 16) | (g << 8) | b, 'name': names.get(_hex(palette[c]), '')})
        out.stitches.extend([list(s) for s in pat.stitches if s[2] & pe.COMMAND_MASK != pe.END])
        k = len(pal)
        pal.append(dict(hex=_hex(palette[c]), name=names.get(_hex(palette[c]), ''), runs=st['runs']))
        sp.extend(csp); ti.extend([k] * len(csp))
        stats['jumps'] += st['jumps']; stats['trims'] += st['trims']
        stats['total_mm'] += st['total_mm']; stats['bridges'] += st['bridges']
        mask = m if mask is None else (mask | m[:mask.shape[0], :mask.shape[1]])
    if not out.stitches:
        raise SystemExit('nothing to sew in the chart')
    out.add_command(pe.END)
    stats.update(palette=pal, style=style)
    return out, sp, ti, stats, mask


def build_chart_style(args):
    """a chart (.xsd) in another style than cross-stitch. Returns like crossstitch.build_chart:
    (pattern, stitch_pts, thread_idx, stats, mask, rgb)"""
    import crossstitch
    d = crossstitch.chart_data(args)
    cells, lines, knots, chart, region = d['cells'], d['lines'], d['knots'], d['chart'], d['region']
    rows, cols = cells.shape
    cell = chart_cell_mm(cols, rows, args, region)
    cells, knots = lone_cells(cells, knots)
    palette = d['palette']
    names = crossstitch.chart_names(chart)
    k = CELL / cell                                    # SVG units per mm
    text, colours = chart_svg(cells, palette, lines, knots, line_w=0.45 * k, knot_d=1.7 * cell * k)
    W, H = cols * CELL, rows * CELL
    fd, svg = tempfile.mkstemp(suffix='.svg', prefix='chart_')
    with os.fdopen(fd, 'w') as f:
        f.write(text)
    try:
        pat, sp, ti, stats, mask = _sew_lines(svg, colours, palette, names, cell, W, H, args)
        ppmm = min(float(args.ppmm), 12.0)
        rgb = _rgb_image(cells, palette, mask.shape, ppmm, cell)
    finally:
        os.remove(svg)
    stats.update(chart=[int(chart['width']), int(chart['height'])], chart_cropped=[cols, rows],
                 chart_region=list(region) if region else None, chart_style=args.chart_style,
                 chart_cell_mm=cell, colors=len(stats['palette']))
    stats.setdefault('travel_mm', 0.0); stats.setdefault('travel_hidden_mm', 0.0)
    return pat, sp, ti, stats, mask, rgb, ppmm


def convert(path, **options):
    """library entry point (same shape as handfill.convert)"""
    opts = svg2pes.default_options()
    opts.update(options)
    args = argparse.Namespace(input=path, output=None, preview=None, no_preview=True, **opts)
    pat, sp, ti, stats, mask, rgb, ppmm = build_chart_style(args)
    buf = io.BytesIO()
    stats['threads'] = svg2pes.write_pes(pat, buf, opts['threads'])
    data = buf.getvalue()
    stats.update(svg2pes.stitch_stats(pe.read_pes(io.BytesIO(data))))
    return dict(pes=data, stats=stats, stitch_pts=sp, thread_idx=ti,
                palette=[p['hex'] for p in stats['palette']], mask=mask, rgb=rgb, ppmm=ppmm)


def run_cli(args):
    import handfill
    if not args.output:
        args.output = os.path.splitext(args.input)[0] + f'_{args.chart_style}.pes'
    if not args.preview and not args.no_preview:
        args.preview = os.path.splitext(args.output)[0] + '_preview.png'
    pat, sp, ti, stats, mask, rgb, ppmm = build_chart_style(args)
    stats['threads'] = svg2pes.write_pes(pat, args.output, args.threads)
    stats.update(svg2pes.stitch_stats(pe.read_pes(args.output)))
    print(f"wrote {args.output}")
    print(f"  chart {stats['chart'][0]} x {stats['chart'][1]} cells, stitched area {stats['chart_cropped'][0]} x "
          f"{stats['chart_cropped'][1]}, one cell {stats['chart_cell_mm']:.2f} mm, style {stats['chart_style']}")
    print(f"  size {stats['bbox_mm'][0]:.1f} x {stats['bbox_mm'][1]:.1f} mm, {stats['stitches']} stitches, "
          f"{stats['colors']} colours, jumps+trims inside colours: {stats['jumps']}")
    for p in stats['palette']:
        print(f"    {p['hex']}  {p.get('name', '')}")
    svg2pes.print_threads(stats)
    if args.preview:
        handfill.preview(sp, ti, [p['hex'] for p in stats['palette']], mask.shape, ppmm, args.preview,
                         title=f"{os.path.basename(args.output)}: {stats['stitches']} st, "
                               f"{stats['colors']} colours, {stats['jumps']} trims")
        print(f"preview {args.preview}")
