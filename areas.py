"""
areas.py - a stitch style of their own for chosen areas of the drawing (option
--area-style, and the site editor's "Stitch style" for selected shapes).

Some coloured shapes of the fills layer can be sewn in another style than the
rest of the design, whatever --mode is:

  applique  placement line -> stop (lay the fabric) -> tack-down -> stop (trim
            the fabric) -> satin border; areas smaller than --applique-min get
            satin instead (too small to cut fabric for)
  satin     satin across the narrow side of the area; parts wider than
            --satin-max are sewn in tatami
  tatami    rows of short stitches with a staggered offset (a dense machine fill)

A shape gets a style from its own SVG attribute data-stitch="applique" (written
by the site editor), by its fill colour: --area-style "#f12570=applique;
#ffbb01=satin", or by an area drawn on the embroidery preview (--area-region,
written by the site's "Stitch style for an area" tool): the fill shapes at least
half inside the drawn outline, optionally only those whose colour becomes one
of the chosen threads (nearest colour of the design's thread palette). Shapes
in the outlines and background layers are not changed.

How it works: the chosen shapes are taken out of the SVG and the rest is
converted as usual by the chosen mode, in the frame (scale and centre) of the
whole drawing, so the parts register. The areas are sewn first, colour by
colour (applique first: the fabric lies under everything), then the design on
top of them, so outlines are sewn over the edges of the areas.
"""
import copy
import math
import os
import re
import tempfile
import xml.etree.ElementTree as ET

import numpy as np

AREA_STYLES = ('applique', 'satin', 'tatami')
ATTR = 'data-stitch'
SHAPES = {'path', 'rect', 'circle', 'ellipse', 'polygon'}
STYLE_ORDER = {'applique': 0, 'satin': 1, 'tatami': 1}
CONNECT_MM = 1.5
# (gap closed, smaller holes filled in mm2, smaller pieces dropped in mm2): appliqué fabric
# is cut as one piece over small gaps and spots; fills only close hairline seams
CLOSE_APPLIQUE = (0.8, 12.0, 4.0)
CLOSE_FILL = (0.35, 2.0, 1.0)          # pieces of one colour closer than this are joined by a stitch, not a trim


def parse_regions(text):
    """'style|#c1,#c2|#p1,#p2,...|x,y,x,y,...;...' -> [dict(style, colours, palette, poly)]
    (points in SVG units; colours: the chosen threads, empty = every colour; palette:
    all the threads of the design, to tell which thread a shape's colour became)"""
    from shapely.geometry import Polygon
    out = []
    for item in (text or '').split(';'):
        item = item.strip()
        if not item:
            continue
        parts = item.split('|')
        if len(parts) != 4:
            raise ValueError('area region: write it as style|colours|palette|x,y,x,y,...')
        style, cols, pal, pts = (p.strip() for p in parts)
        if style.lower() not in AREA_STYLES + ('none',):
            raise ValueError(f'area region: the style must be one of {", ".join(AREA_STYLES)} or none')
        hexes = lambda t: [c.strip().lower() for c in t.split(',') if re.fullmatch(r'#[0-9a-fA-F]{6}', c.strip())]
        v = [float(x) for x in pts.split(',') if x.strip()]
        if len(v) < 6 or len(v) % 2:
            raise ValueError('area region: at least 3 points (x,y pairs) are needed')
        poly = Polygon(list(zip(v[0::2], v[1::2]))).buffer(0)
        if poly.is_empty:
            continue
        out.append(dict(style=style.lower(), colours=set(hexes(cols)), palette=hexes(pal), poly=poly))
    return out


def _shape_geom(it, tol=0.5):
    from shapely.geometry import Polygon
    rings = [Polygon(p).buffer(0) for p, _ in it.polys(tol) if len(p) >= 3]
    rings = [r for r in rings if not r.is_empty]
    if not rings:
        return None
    g = rings[0]
    for r in rings[1:]:
        g = g.symmetric_difference(r)
    return g


def _region_styles(svg_path, regions, outline_layer):
    """{shape number (data-area-n): (style, thread hex or None)} for the drawn regions;
    later regions win"""
    import layers
    items, _, _ = layers.read(svg_path)
    labs = {}

    def thread_of(rgb, palette):
        if not palette:
            return None
        key = tuple(rgb)
        if key not in labs:
            labs[key] = layers._lab1(rgb)
        lab = labs[key]
        d = [float(np.sum((layers._lab1(tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))) - lab) ** 2)) for h in palette]
        return palette[int(np.argmin(d))]
    out = {}
    for it in items:
        if it.el is None or it.fill is None or it.el.get('data-area-n') is None:
            continue
        if outline_layer in it.layers or 'background' in it.layers:
            continue
        g = None
        for r in regions:
            if g is None:
                g = _shape_geom(it)
                if g is None or g.area <= 0:
                    break
            if not g.intersects(r['poly']) or g.intersection(r['poly']).area < 0.5 * g.area:
                continue
            th = thread_of(it.fill, r['palette'])
            if r['colours'] and th not in r['colours']:
                continue
            # sewn in the thread the design gave this colour (fewer colours than the SVG)
            out[int(it.el.get('data-area-n'))] = (r['style'], th)
    return out


def add_arguments(ap):
    ap.add_argument('--area-style', default='', metavar='COLOUR=STYLE;...',
                    help='sew the fill shapes of a colour in a style of their own, whatever --mode is: '
                         'e.g. "#f12570=applique;#ffbb01=satin". Styles: ' + ', '.join(AREA_STYLES)
                         + '. A shape can also carry its own style as the SVG attribute data-stitch="applique" '
                         '(the site editor writes it). The areas are sewn first, the rest of the design on top')
    ap.add_argument('--area-region', default='', metavar='STYLE|COLOURS|PALETTE|X,Y,...;...',
                    help='areas drawn on the embroidery preview (the site writes this): fill shapes at least '
                         'half inside the outline (points in SVG units) get the style; COLOURS limits it to shapes '
                         'whose colour becomes one of those threads (nearest colour in PALETTE, the design\'s threads); '
                         'empty COLOURS = every colour. Style none puts shapes back to the chosen mode')


def _local(tag):
    return tag.rsplit('}', 1)[-1] if isinstance(tag, str) else ''


def parse(text):
    """'#f12570=applique; #ffbb01 = satin' -> {'#f12570': 'applique', ...}"""
    out = {}
    for part in re.split(r'[;,\n]+', text or ''):
        part = part.strip()
        if not part:
            continue
        if '=' not in part:
            raise ValueError(f'area style "{part}": write it as #rrggbb=style')
        c, s = (x.strip().lower() for x in part.split('=', 1))
        if not c.startswith('#'):
            c = '#' + c
        if len(c) == 4:
            c = '#' + ''.join(ch * 2 for ch in c[1:])
        if not re.fullmatch(r'#[0-9a-f]{6}', c):
            raise ValueError(f'area style "{part}": the colour must be #rrggbb')
        if s not in AREA_STYLES:
            raise ValueError(f'area style "{part}": the style must be one of {", ".join(AREA_STYLES)}')
        out[c] = s
    return out


def has_styles(svg_path, by_colour, regions=None):
    """True when the SVG has shapes with data-stitch or colour styles were given"""
    if by_colour or regions:
        return True
    try:
        root = ET.parse(svg_path).getroot()
    except (ET.ParseError, OSError):
        return False
    return any(el.get(ATTR) for el in root.iter())


def split(svg_path, by_colour, outline_layer='outlines', regions=None):
    """(rest_svg, areas_svg, styles) temp files: the SVG without the styled shapes, and
    one with only them (each carrying data-stitch). Returns (None, None, 0) when nothing
    is styled. Shapes in the outline/background layers keep their place."""
    import layers
    tree = ET.parse(svg_path)
    root = tree.getroot()
    # resolve every shape's style; inherited fill colour for the colour rule
    marked = []
    by_region = {}
    if regions:
        n = 0
        for el in root.iter():
            if _local(el.tag) in SHAPES:
                el.set('data-area-n', str(n)); n += 1
        fd, tmp = tempfile.mkstemp(suffix='.svg', prefix='svg2pes_area_')
        os.close(fd)
        try:
            tree.write(tmp, encoding='utf-8', xml_declaration=True)
            by_region = _region_styles(tmp, regions, outline_layer)
        finally:
            os.remove(tmp)

    def walk(el, fill, skip):
        tag = _local(el.tag)
        st = layers._style(el)
        if st.get('fill') and st['fill'] != 'inherit':
            fill = st['fill']
        if tag == 'g' and el.get('id') in (outline_layer, 'background'):
            skip = True
        if tag in SHAPES:
            style = (el.get(ATTR) or '').strip().lower()
            if not style and by_colour:
                rgb = layers._color(fill or 'black')
                if rgb is not None:
                    style = by_colour.get(layers._hex(rgb), '')
            n = el.get('data-area-n')
            if n is not None:
                if int(n) in by_region:
                    style, th = by_region[int(n)]
                    if th:
                        el.set('data-thread', th)
                del el.attrib['data-area-n']
            if style in AREA_STYLES and not skip and fill != 'none':
                marked.append((el, style))
            elif el.get(ATTR) is not None:
                del el.attrib[ATTR]
        for c in el:
            walk(c, fill, skip)

    walk(root, None, False)
    if not marked:
        return None, None, 0
    for el, style in marked:
        el.set(ATTR, style)
        el.set('data-area-i', '1')
    ET.register_namespace('', 'http://www.w3.org/2000/svg')
    ET.register_namespace('inkscape', 'http://www.inkscape.org/namespaces/inkscape')
    rest = copy.deepcopy(root)
    only = copy.deepcopy(root)

    def prune(r, keep_marked):
        for parent in list(r.iter()):
            for c in list(parent):
                if _local(c.tag) in SHAPES:
                    if (c.get('data-area-i') is not None) != keep_marked:
                        parent.remove(c)
    prune(rest, False)
    prune(only, True)
    files = []
    for r in (rest, only):
        fd, p = tempfile.mkstemp(suffix='.svg', prefix='svg2pes_area_')
        os.close(fd)
        ET.ElementTree(r).write(p, encoding='utf-8', xml_declaration=True)
        files.append(p)
    return files[0], files[1], len(marked)


def read_areas(areas_svg, tol=0.5):
    """[(style, (r, g, b), shapely geometry in SVG units)], one per style and colour"""
    import layers
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    root = ET.parse(areas_svg).getroot()
    items, _, _ = layers.read(areas_svg)
    groups = {}
    for it in items:
        if it.fill is None or it.el is None:
            continue
        style = it.el.get(ATTR)
        th = it.el.get('data-thread')
        rgb = tuple(int(th[i:i + 2], 16) for i in (1, 3, 5)) if th else tuple(it.fill)
        rings = [Polygon(p).buffer(0) for p, _ in it.polys(tol) if len(p) >= 3]
        rings = [r for r in rings if not r.is_empty]
        if not rings:
            continue
        g = rings[0]
        for r in rings[1:]:
            g = g.symmetric_difference(r)       # holes cut out (even-odd)
        groups.setdefault((style, rgb), []).append(g)
    out = []
    for (style, rgb), gs in groups.items():
        out.append((style, rgb, unary_union(gs).buffer(0)))
    return out


def frame_bbox(svg_path, mode, opts, extra):
    """SVG-unit frame (x0, y0, x1, y1) of the whole drawing as the mode frames it: the
    outlines layer for the outline modes, else the fills and outlines; plus the areas"""
    import svg2pes
    import handfill
    import layers
    src, _, tmp = layers.prepare(svg_path, layers.needed_layers(mode, opts['layer'], opts['fills_layer']),
                                 opts['outline_source'])
    try:
        return _frame_bbox(src, mode, opts, extra)
    finally:
        if tmp:
            os.remove(tmp)


def _frame_bbox(svg_path, mode, opts, extra):
    import svg2pes
    import handfill
    pts = []
    try:
        polys, _ = svg2pes.outline_polygons(svg_path, opts['layer'])
        pts += list(polys)
    except SystemExit:
        pass
    if mode != 'outlines' or not pts:
        try:
            pts += [p for _, ps in handfill.fill_groups(svg_path, opts['fills_layer']) for p in ps]
        except SystemExit:
            pass
    b = [g.bounds for g in extra if not g.is_empty]
    if pts:
        a = np.vstack(pts)
        b.append((*a.min(0), *a.max(0)))
    if not b:
        raise SystemExit('nothing to embroider')
    b = np.array(b)
    return (float(b[:, 0].min()), float(b[:, 1].min()), float(b[:, 2].max()), float(b[:, 3].max()))


# ---------------------------------------------------------------------------
# stitches for the areas (mm, centred on the design's centre like the PES)
# ---------------------------------------------------------------------------
def _parts(g):
    import fills
    return [p for p in fills._parts(g) if p.area > 0.5]


def _entry(poly, cur):
    from shapely.geometry import Point
    from shapely.ops import nearest_points
    return np.array(nearest_points(poly.exterior, Point(*cur))[0].coords[0])


def _order(parts, cur):
    """nearest-neighbour order of the pieces from cur"""
    from shapely.geometry import Point
    left = list(parts); out = []
    while left:
        i = min(range(len(left)), key=lambda k: left[k].distance(Point(*cur)))
        p = left.pop(i); out.append(p)
        cur = _entry(p, cur)
    return out


def _rings(g):
    import fills
    gs = fills._parts(g)
    if not gs:
        return []
    out = []
    for p in gs:
        out += [r for r in [p.exterior] + list(p.interiors) if r.length > 1.0]
    return out


def _applique(parts, cur):
    """one colour of appliqué: every piece's placement line, stop, tack-downs, stop,
    satin borders. Returns blocks [(points [(x, y, kind)], ...)] split at jumps."""
    import fills
    from styles import satin_column
    seq = []                                  # (x, y, kind); kind 'jump' starts a new run

    def go(rings, poly, step, kind):
        nonlocal cur
        for ri, r in enumerate(rings):
            pts = fills._ring_from(r, cur, step)
            gap = math.hypot(*(pts[0] - cur))
            # holes of one piece are reached by travel inside it (under the fabric)
            if seq and ri == 0 and gap > CONNECT_MM:
                seq.append((pts[0][0], pts[0][1], 'jump'))
            else:
                seq.extend((q[0], q[1], 'travel') for q in fills.travel(poly, cur, pts[0]))
            if kind == 'satin':
                seq.extend((q[0], q[1], 'satin') for q in satin_column(np.array(pts), 2.2, closed=True))
            else:
                seq.extend((q[0], q[1], kind) for q in pts[1:])
            cur = np.array(seq[-1][:2])
    order = _order(parts, cur)
    for p in order:
        go(_rings(p), p, 2.0, 'applique')                       # placement line
    seq.append((cur[0], cur[1], 'stop'))                        # lay the fabric
    for p in order:
        go(_rings(p.buffer(-0.5)) or _rings(p), p, 2.0, 'applique')   # tack-down
    seq.append((cur[0], cur[1], 'stop'))                        # trim the fabric
    for p in order:
        go(_rings(p.buffer(-0.4)) or _rings(p), p, 0.5, 'satin')   # cover
    return seq, cur


def _filled(parts, cur, mode, opts):
    import fills
    seq = []
    for p in _order(parts, cur):
        e = _entry(p, cur)
        if seq and math.hypot(*(e - cur)) > CONNECT_MM:
            seq.append((e[0], e[1], 'jump'))
        elif seq:
            seq.append((e[0], e[1], 'travel'))
        fp, _ = fills.region_fill(p, e, mode=mode, satin_max=opts['satin_max'], density=opts['density'],
                                  tatami_stitch=opts['tatami_stitch'], pull_comp=opts['pull_comp'],
                                  underlay=not opts['no_underlay'], pattern_spacing=opts['pattern_spacing'],
                                  applique_min=opts['applique_min'])
        if not seq:
            seq.append((e[0], e[1], 'start'))
        seq.extend(fp)
        cur = np.array(seq[-1][:2]) if fp else e
    return seq, cur


def _tidy(g, style):
    """one colour's areas in mm, made sewable: fragments closer than a gap are joined,
    small holes filled (the outlines and spots sewn on top cover them), slivers dropped"""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    close, hole, sliver = (CLOSE_APPLIQUE if style == 'applique' else CLOSE_FILL)
    g = g.buffer(close, join_style=1).buffer(-close, join_style=1)
    out = []
    for p in _parts(g):
        keep = [r for r in p.interiors if Polygon(r).area >= hole]
        q = Polygon(p.exterior, keep)
        if q.area >= sliver and q.buffer(-0.3).area > 0:
            out.append(q)
    return unary_union(out) if out else Polygon()


def _lum(rgb):
    return 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]


def build(groups, frame, opts):
    """groups: read_areas() output; frame: (xc, yc, scale mm per SVG unit).
    Returns [(rgb, style, seq)] in sewing order, seq = [(x_mm, y_mm, kind)] around (0, 0)."""
    from shapely import affinity
    xc, yc, sc = frame
    blocks = []
    cur = np.array([0.0, 0.0])
    for style, rgb, g in sorted(groups, key=lambda t: (STYLE_ORDER[t[0]], -_lum(t[1]))):
        g = _tidy(affinity.affine_transform(g, [sc, 0, 0, sc, -xc * sc, -yc * sc]).buffer(0), style)
        parts = _parts(g)
        if not parts:
            continue
        if style == 'applique':
            big = [p for p in parts if p.area >= opts['applique_min']]
            small = [p for p in parts if p.area < opts['applique_min']]
            if big:
                seq, cur = _applique(big, cur)
                blocks.append((rgb, 'applique', seq))
            if small:
                seq, cur = _filled(small, cur, 'auto', opts)
                blocks.append((rgb, 'satin', seq))
        else:
            seq, cur = _filled(parts, cur, 'satin' if style == 'satin' else 'tatami', opts)
            blocks.append((rgb, style, seq))
    return blocks


# ---------------------------------------------------------------------------
# put the areas under the converted design
# ---------------------------------------------------------------------------
def _centre(res):
    """mm offset c with PES (x, y) / 10 + c = the result's preview point (x, y)"""
    import io
    import pyembroidery as pe
    pat = pe.read_pes(io.BytesIO(res['pes']))
    st = np.array([(x, y) for x, y, c in pat.stitches if (c & pe.COMMAND_MASK) == pe.STITCH], float) / 10
    sp = np.array([(x, y) for x, y, k in res['stitch_pts'] if k not in ('jump', 'stop')], float)
    if not len(st) or not len(sp):
        return np.zeros(2)
    return (sp.min(0) + sp.max(0)) / 2 - (st.min(0) + st.max(0)) / 2


def combine(res, blocks, opts, polys_mm=None):
    """res: a mode's result (pes, stats, stitch_pts, mask, ...). The areas are sewn first,
    each colour block followed by a colour change, then the design. Updates res in place."""
    import io
    import pyembroidery as pe
    import svg2pes
    U = 10.0
    c = _centre(res)
    main = pe.read_pes(io.BytesIO(res['pes']))
    pat = pe.EmbPattern()
    pts, tidx, palette = [], [], []
    trims = stops = jumps = 0
    for bi, (rgb, style, seq) in enumerate(blocks):
        hexc = '#%02x%02x%02x' % tuple(rgb)
        names = {'applique': ['Appliqué placement', 'Appliqué tack-down', 'Appliqué border'],
                 'satin': ['Satin'], 'tatami': ['Tatami']}[style]
        ti = len(palette)
        palette.append(hexc)
        if bi:
            pat.add_command(pe.COLOR_CHANGE)
        pat.add_thread({'color': int(hexc[1:], 16), 'name': names[0]})
        run = []
        part = 0

        def flush():
            if not run:
                return
            for q in svg2pes.lock(np.array(run), True):
                pat.add_stitch_absolute(pe.STITCH, q[0] * U, q[1] * U)
            for q in run:
                pat.add_stitch_absolute(pe.STITCH, q[0] * U, q[1] * U)
            for q in svg2pes.lock(np.array(run), False):
                pat.add_stitch_absolute(pe.STITCH, q[0] * U, q[1] * U)
        first = True
        for x, y, k in seq:
            if k == 'jump':
                flush(); run = []
                pat.add_command(pe.TRIM)
                pat.add_stitch_absolute(pe.JUMP, x * U, y * U)
                trims += 1; jumps += 1
                pts.append((x + c[0], y + c[1], 'jump')); tidx.append(ti)
                continue
            if k == 'stop':
                flush(); run = [(x, y)]
                part += 1
                stops += 1
                pat.add_command(pe.COLOR_CHANGE)
                pat.add_thread({'color': int(hexc[1:], 16), 'name': names[min(part, len(names) - 1)]})
                palette.append(hexc); ti = len(palette) - 1
                pts.append((x + c[0], y + c[1], 'stop')); tidx.append(ti)
                continue
            if first:
                pat.add_stitch_absolute(pe.JUMP, x * U, y * U)
                first = False
            run.append((x, y))
            pts.append((x + c[0], y + c[1], 'start' if len(pts) == 0 else k)); tidx.append(ti)
        flush()
    n_area = len(palette)
    # the design on top
    pat.add_command(pe.COLOR_CHANGE)
    for th in main.threadlist:
        pat.add_thread(th)
    body = [s for s in main.stitches if (s[2] & pe.COMMAND_MASK) != pe.END]
    for x, y, cmd in body:
        pat.stitches.append([x, y, cmd])
    pat.add_command(pe.END)
    buf = io.BytesIO()
    th = svg2pes.write_pes(pat, buf, opts.get('threads', 'design'))
    res['pes'] = buf.getvalue()
    st = res['stats']
    st['threads'] = th
    st.update(svg2pes.stitch_stats(pe.read_pes(io.BytesIO(res['pes']))))
    st['trims'] = st.get('trims', 0) + trims
    st['jumps'] = st.get('jumps', 0) + jumps
    st['stops'] = st.get('stops', 0) + stops
    main_cols = max(1, len(main.threadlist))
    st['colors'] = n_area + main_cols
    st['color_changes'] = st['colors'] - 1
    st['area_blocks'] = [dict(style=s, color='#%02x%02x%02x' % tuple(r)) for r, s, _ in blocks]
    # preview: area points first, a thread per point
    if 'thread_idx' in res and 'palette' in res:
        mt = [int(t) + n_area for t in res['thread_idx']]
        mpal = list(res['palette'])
    else:
        mt = [n_area] * len(res['stitch_pts'])
        mpal = [main.threadlist[0].hex_color() if main.threadlist else '#000000']
    res['stitch_pts'] = pts + list(res['stitch_pts'])
    res['thread_idx'] = tidx + mt
    res['palette'] = palette + mpal
    # the areas on the picture under the stitches
    if polys_mm:
        _paint(res, polys_mm, c, opts)
    return res


def _paint(res, polys_mm, c, opts):
    import cv2
    ppmm = res.get('ppmm') or opts.get('ppmm', 20.0)
    key = 'rgb' if 'rgb' in res else 'mask'
    img = res[key]
    if key == 'mask':
        img = img.astype(np.uint8)
    for rgb, g in polys_mm:
        for p in _parts(g):
            rings = [np.round((np.asarray(r.coords) + c) * ppmm).astype(np.int32)
                     for r in [p.exterior] + list(p.interiors)]
            col = (tuple(int(v) for v in rgb) if key == 'rgb' else 1)
            if key == 'rgb':
                light = tuple(int(v + (255 - v) * 0.45) for v in rgb)
                cv2.fillPoly(img, rings, light)
            else:
                cv2.fillPoly(img, rings, col)
    res[key] = img.astype(bool) if key == 'mask' else img


def convert(svg_path, opts, run_mode):
    """svg2pes.convert with area styles. run_mode(path, opts) converts the rest of
    the design. Returns the result, or None when no shape is styled."""
    by_colour = parse(opts.get('area_style', ''))
    regions = parse_regions(opts.get('area_region', ''))
    if not has_styles(svg_path, by_colour, regions):
        return None
    if opts.get('hoopings') or opts.get('tiles') or opts.get('bbox') is not None:
        raise SystemExit('stitch styles for chosen areas work in one hooping: leave out hoopings / separate squares')
    rest, only, n = split(svg_path, by_colour, opts['layer'], regions)
    if not n:
        return None
    try:
        groups = read_areas(only)
        if not groups:
            return None
        bbox = frame_bbox(rest, opts['mode'], opts, [g for _, _, g in groups])
        o = dict(opts)
        o['bbox'] = bbox
        o['area_style'] = o['area_region'] = ''
        o['extra_silhouette'] = [np.asarray(r.coords) for _, _, g in groups for p in _parts(g)
                                 for r in [p.exterior]]
        res = run_mode(rest, o)
        fr = res['stats'].get('frame')
        if fr is None:
            sc = float(opts['size']) / max(bbox[2] - bbox[0], bbox[3] - bbox[1])
            fr = ((bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2, sc)
        blocks = build(groups, fr, opts)
        from shapely import affinity
        xc, yc, sc = fr
        polys_mm = [(rgb, affinity.affine_transform(g, [sc, 0, 0, sc, -xc * sc, -yc * sc]))
                    for _, rgb, g in groups]
        combine(res, blocks, opts, polys_mm)
        res['stats']['area_shapes'] = n
        return res
    finally:
        for p in (rest, only):
            if p and os.path.exists(p):
                os.remove(p)
