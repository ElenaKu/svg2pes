"""
chart.py - hand cross-stitch charts (Pattern Maker .xsd, read by xsdpattern.py) made ready to sew:
the chosen part (--chart-region), erased cells and stitches (--chart-erase), cropping, fewer
colours (--chart-colors) and blended threads. crossstitch.py and chartstyles.py sew the result.
"""
import math

import numpy as np

CHART_EXTS = ('.xsd',)


def is_chart(path):
    """True for hand cross-stitch chart files (Pattern Maker .xsd) instead of an SVG"""
    return str(path).lower().endswith(CHART_EXTS)


def chart_cell(width, height, cross, size):
    """Cross size for a chart of width x height cells: --cross, made smaller when the
    chart would be larger than --size (the longest side, mm). Never above --cross."""
    return min(float(cross), float(size) / max(width, height))


def merge_chart_colours(palette, cells, lines, knots, k):
    """Map every chart colour to the most used colour of its group when the chart uses
    more than k colours (weighted k-means in CIELAB). Returns an index array or None."""
    use = np.bincount(cells[cells >= 0].ravel(), minlength=len(palette)).astype(float)
    for *_, p in lines:
        use[p] += 0.5
    for *_, p in knots:
        use[p] += 0.5
    present = np.flatnonzero(use > 0)
    if k <= 0 or len(present) <= k:
        return None
    import handfill
    a, _ = handfill.reduce_palette([palette[i]['rgb'] for i in present], use[present], k)
    remap = np.arange(len(palette))
    for g in set(a.tolist()):
        members = present[a == g]
        head = members[np.argmax(use[members])]
        remap[members] = head
    return remap


def parse_region(text):
    """--chart-region 'x,y,w,h' (chart cells) -> (x, y, w, h) or None"""
    text = str(text).strip()
    if not text:
        return None
    try:
        x, y, w, h = (int(round(float(v))) for v in text.replace(';', ',').split(','))
    except ValueError:
        raise SystemExit('--chart-region must be x,y,width,height in chart cells, e.g. 10,0,47,47')
    if w <= 0 or h <= 0:
        raise SystemExit('--chart-region: width and height must be positive')
    return max(0, x), max(0, y), w, h


def _clip_segment(x1, y1, x2, y2, x0, y0, xa, ya):
    """Liang-Barsky: the part of a segment inside [x0, xa] x [y0, ya], or None"""
    dx, dy = x2 - x1, y2 - y1
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x1 - x0), (dx, xa - x1), (-dy, y1 - y0), (dy, ya - y1)):
        if p == 0:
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
    return None if a == b else (*a, *b)


def chart_part(cells, lines, knots, region):
    """Cut a part (x, y, w, h in chart cells) out of a chart: crosses inside it, back
    stitches clipped at its border, knots inside it. Coordinates stay chart coordinates
    shifted to the part's corner."""
    x, y, w, h = region
    rows, cols = cells.shape
    xa, ya = min(cols, x + w), min(rows, y + h)
    if x >= xa or y >= ya:
        raise SystemExit(f'--chart-region is outside the {cols} x {rows} chart')
    part = cells[y:ya, x:xa]
    out_lines = []
    for x1, y1, x2, y2, p in lines:
        c = _clip_segment(x1, y1, x2, y2, x, y, xa, ya)
        if c:
            out_lines.append((c[0] - x, c[1] - y, c[2] - x, c[3] - y, p))
    out_knots = [(a - x, b - y, p) for a, b, p in knots if x <= a <= xa and y <= b <= ya]
    return part, out_lines, out_knots


ERASE_KINDS = 'xlk'     # crosses, back stitches (lines), french knots


def parse_erase(text):
    """--chart-erase -> (rects [(x, y, w, h, kinds)], colours {index: kinds})"""
    rects, colours = [], {}
    for item in str(text or '').replace('\n', ';').split(';'):
        item = item.strip().lower()
        if not item:
            continue
        body, _, kinds = item.partition('/')
        kinds = ''.join(k for k in ERASE_KINDS if k in kinds) if kinds else ERASE_KINDS
        try:
            if body.startswith('c'):
                n = int(body[1:])
                colours[n] = ''.join(k for k in ERASE_KINDS if k in colours.get(n, '') + kinds)
                continue
            x, y, w, h = (int(round(float(v))) for v in body.split(','))
        except ValueError:
            raise SystemExit(f'--chart-erase: cannot read "{item}" (use X,Y,W,H or cN, optionally with /x, /l, /k)')
        if w > 0 and h > 0:
            rects.append((x, y, w, h, kinds))
    return rects, colours


def _erase_grids(rects, rows, cols):
    """{kind: boolean grid of erased chart cells} for the rectangles of --chart-erase"""
    grids = {k: np.zeros((rows, cols), bool) for k in ERASE_KINDS}
    for x, y, w, h, kinds in rects:
        ys, xs = slice(max(0, y), max(0, min(rows, y + h))), slice(max(0, x), max(0, min(cols, x + w)))
        for k in kinds:
            grids[k][ys, xs] = True
    return grids


def _cut_line(x1, y1, x2, y2, grid):
    """the pieces of a back stitch that are not over erased cells. The stitch is cut at the
    cell grid; a piece is erased when the cells on both of its sides are erased, so a stitch
    along the border of an erased area stays (it belongs to the cells next to it)."""
    rows, cols = grid.shape
    ts = {0.0, 1.0}
    for a, b, n in ((x1, x2, cols), (y1, y2, rows)):
        if a != b:
            lo, hi = sorted((a, b))
            for g in range(math.ceil(lo), math.floor(hi) + 1):
                t = (g - a) / (b - a)
                if 0 < t < 1:
                    ts.add(t)
    ts = sorted(ts)
    L = math.hypot(x2 - x1, y2 - y1) or 1.0
    nx, ny = -(y2 - y1) / L * 1e-4, (x2 - x1) / L * 1e-4

    def erased(px, py):
        cx, cy = math.floor(px), math.floor(py)
        return 0 <= cx < cols and 0 <= cy < rows and bool(grid[cy, cx])
    out, cur = [], None
    for t0, t1 in zip(ts, ts[1:]):
        mx, my = x1 + (x2 - x1) * (t0 + t1) / 2, y1 + (y2 - y1) * (t0 + t1) / 2
        if erased(mx + nx, my + ny) and erased(mx - nx, my - ny):
            cur = None
        elif cur is not None and cur[1] == t0:
            cur[1] = t1
        else:
            cur = [t0, t1]
            out.append(cur)
    r = lambda v: round(v, 4)
    return [(r(x1 + (x2 - x1) * a), r(y1 + (y2 - y1) * a), r(x1 + (x2 - x1) * b), r(y1 + (y2 - y1) * b))
            for a, b in out]


def chart_erase(cells, lines, knots, text):
    """Leave out of a chart what --chart-erase names (see parse_erase): crosses in erased
    cells, back stitches over them (see _cut_line), knots in them, and whole thread
    colours. Coordinates are chart cells."""
    rects, colours = parse_erase(text)
    if not rects and not colours:
        return cells, lines, knots
    rows, cols = cells.shape
    g = _erase_grids(rects, rows, cols)
    cells = cells.copy()
    for n, kinds in colours.items():
        if 'x' in kinds:
            cells[cells == n] = -1
    cells[g['x']] = -1
    out = []
    for x1, y1, x2, y2, p in lines:
        if 'l' in colours.get(p, ''):
            continue
        if g['l'].any():
            out += [(*seg, p) for seg in _cut_line(x1, y1, x2, y2, g['l'])]
        else:
            out.append((x1, y1, x2, y2, p))

    def knot_kept(a, b, p):
        if 'k' in colours.get(p, ''):
            return False
        cx, cy = math.floor(a), math.floor(b)
        return not (0 <= cx < cols and 0 <= cy < rows and g['k'][cy, cx])
    return cells, out, [k for k in knots if knot_kept(*k)]


def blend_threads(palette):
    """{colour: [(rgb, name), ...]} for the blends of a chart palette. The colour of a
    blended thread is taken from the plain colour with the same number in the chart; one
    missing colour is worked out from the mixed colour, more missing ones get the mixed colour."""
    solid = {}
    for p in palette:
        if not p.get('blend'):
            solid.setdefault((p['brand'], p['number'].strip().lstrip('0')), (p['rgb'], (p['number'] + ' ' + p['name']).strip()))
    out = {}
    for i, p in enumerate(palette):
        bl = p.get('blend') or []
        if len(bl) < 2:
            continue
        found = [solid.get((b['brand'], b['number'].strip().lstrip('0'))) for b in bl]
        wts = [max(1, b['strands']) for b in bl]
        mix = np.array(p['rgb'], float)
        missing = [k for k, f in enumerate(found) if f is None]
        comps = []
        for k, b in enumerate(bl):
            if found[k]:
                comps.append((tuple(found[k][0]), found[k][1]))
                continue
            if len(missing) == 1:
                rest = sum(np.array(found[j][0], float) * wts[j] for j in range(len(bl)) if j != k)
                rgb = np.clip((mix * sum(wts) - rest) / wts[k], 0, 255).round().astype(int)
            else:
                rgb = mix.round().astype(int)
            comps.append((tuple(int(v) for v in rgb), b['number'].strip()))
        out[i] = comps
    return out


def chart_data(args):
    """Read a hand cross-stitch chart (.xsd), cut the chosen part (--chart-region), crop it
    to what is stitched and merge colours (--chart-colors). Returns dict(cells, lines,
    knots, palette (rgb list), chart (as read), region)."""
    import xsdpattern
    with open(args.input, 'rb') as f:
        try:
            chart = xsdpattern.read_xsd(f.read())
        except xsdpattern.XsdError as e:
            raise SystemExit(str(e))
    cells = chart['cells']
    lines, knots = chart['lines'], chart['knots']
    erase = getattr(args, 'chart_erase', '') or ''
    if erase:
        cells, lines, knots = chart_erase(cells, lines, knots, erase)
        if not (cells >= 0).any() and not lines and not knots:
            raise SystemExit('everything in the chart is erased: nothing is left to sew')
    region = parse_region(getattr(args, 'chart_region', '') or '')
    if region:
        cells, lines, knots = chart_part(cells, lines, knots, region)
        if not (cells >= 0).any() and not lines and not knots:
            raise SystemExit('the chosen part of the chart has no stitches')
    used = np.flatnonzero(np.any(cells >= 0, axis=1))
    usedc = np.flatnonzero(np.any(cells >= 0, axis=0))
    # crop to what is stitched (crosses, lines and knots)
    xs = [usedc.min(), usedc.max() + 1] if len(usedc) else []
    ys = [used.min(), used.max() + 1] if len(used) else []
    for x1, y1, x2, y2, _ in lines:
        xs += [math.floor(min(x1, x2)), math.ceil(max(x1, x2))]
        ys += [math.floor(min(y1, y2)), math.ceil(max(y1, y2))]
    for x, y, _ in knots:
        xs += [math.floor(x), math.ceil(x)]
        ys += [math.floor(y), math.ceil(y)]
    if not xs:
        raise SystemExit('the chart has no stitches')
    x0, x1_, y0, y1_ = int(min(xs)), int(max(xs)), int(min(ys)), int(max(ys))
    x1_, y1_ = max(x1_, x0 + 1), max(y1_, y0 + 1)
    cells = cells[y0:y1_, x0:x1_]
    lines = [(a - x0, b - y0, c - x0, d - y0, p) for a, b, c, d, p in lines]
    knots = [(a - x0, b - y0, p) for a, b, p in knots]
    merged = merge_chart_colours(chart['palette'], cells, lines, knots, int(getattr(args, 'chart_colors', 0) or 0))
    if merged is not None:
        remap = merged
        cells = np.where(cells >= 0, remap[np.clip(cells, 0, None)], -1)
        lines = [(a, b, c, d, int(remap[p])) for a, b, c, d, p in lines]
        knots = [(a, b, int(remap[p])) for a, b, p in knots]
    palette = [p['rgb'] for p in chart['palette']] or [(0, 0, 0)]
    return dict(cells=cells, lines=lines, knots=knots, palette=palette, chart=chart, region=region)


def chart_names(chart):
    """{hex: 'number name'} of the chart's threads"""
    names = {}
    for p in chart['palette']:
        if p.get('blend'):
            names.setdefault(p['hex'].lower(), 'blend ' + ' + '.join(b['number'] for b in p['blend']))
        else:
            names[p['hex'].lower()] = (p['number'] + ' ' + p['name']).strip()
    return names
