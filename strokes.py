"""
strokes.py - an SVG whose open lines are the embroidery: every path is sewn as it is drawn, as a running stitch in its own
colour. Such an SVG has data-sew="lines" on its root (Line Art's sketch embroidery writes it: zigzag hatching and lines, one
layer per thread); the mode and the fill options do not matter for it, --size scales it.

  stitches   corners keep a needle point; between them the stitch is as long as the bend allows (0.05 mm off the line), 0.9-2.2 mm
  order      threads as they come in the file. In a thread the next line is the one that is reached with the least thread in view:
             back along lines of the same thread, along lines that a later thread will sew over, or over a gap of up to 2.6 mm.
             Where there is no such way the thread is trimmed.
"""
import math
import os
import re

import numpy as np
import pyembroidery as pe

import common
import pesio

MARK = re.compile(r'<svg\b[^>]*\bdata-sew="lines"')
GAP = 2.6                # mm: a stitch over bare fabric
GAP_COST = 2.5           # ... shows, so it counts this much more than a way along lines
WAY = 40.0               # mm: a longer way back costs more time and thread than a trim
OFF = 0.05               # mm a stitch may leave the line
STEP = (0.9, 2.2)        # mm
CORNER = math.radians(50)
PPMM = 10.0
THREAD = 0.4


def is_lines(path):
    """an SVG that is sewn line by line?"""
    if not str(path).lower().endswith('.svg'):
        return False
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            return bool(MARK.search(f.read(4096)))
    except OSError:
        return False


def read(path):
    """[('#rrggbb', (n, 2) points in SVG units)] in the order of the file"""
    from svgelements import SVG, Close, Line, Move, Path, Shape
    out = []
    for el in SVG.parse(path, reify=True).elements():
        if not isinstance(el, Shape) or el.values.get('visibility') == 'hidden' or el.values.get('display') == 'none':
            continue
        col = el.stroke
        if col is None or col.value is None:
            continue
        for sub in (el if isinstance(el, Path) else Path(el)).as_subpaths():
            pts = []
            for seg in Path(sub):
                if isinstance(seg, Move):
                    pts.append((seg.end.x, seg.end.y))
                elif isinstance(seg, (Line, Close)):
                    if seg.end is not None:
                        pts.append((seg.end.x, seg.end.y))
                else:
                    pts += [(p.x, p.y) for p in (seg.point(t) for t in np.linspace(0, 1, 17)[1:])]
            p = np.array(pts, float).reshape(-1, 2)
            if len(p) > 1:
                p = p[np.r_[True, np.hypot(*np.diff(p, axis=0).T) > 1e-9]]
            if len(p) > 1:
                out.append((common.hex_color((col.red, col.green, col.blue)), p))
    return out


def fit_size(path, hoop):
    """--fit-hoop: the longest side (mm) at which the drawing fills the hoop, 2.5 mm free on every side"""
    import hooping
    p = np.vstack([p for _, p in read(path)] or [np.zeros((1, 2))])
    long_, short = sorted(np.ptp(p, axis=0), reverse=True)
    field = sorted((v - 2 * hooping.FIT_MARGIN for v in hooping.parse_hoop(hoop)), reverse=True)
    return float(min(field[0], field[1] * long_ / max(short, 1e-9)))


def needle_points(p):
    """the needle points along one line (mm)"""
    d = np.diff(p, axis=0)
    turn = np.abs((np.diff(np.arctan2(d[:, 1], d[:, 0])) + np.pi) % (2 * np.pi) - np.pi)
    at = np.r_[0, 1 + np.flatnonzero(turn > CORNER), len(p) - 1]
    out = [p[:1]]
    for a, b in zip(at[:-1], at[1:]):
        q = p[a:b + 1]
        s = np.r_[0, np.cumsum(np.hypot(*np.diff(q, axis=0).T))]
        bend = turn[a:b - 1].sum()
        step = min(STEP[1], max(STEP[0], math.sqrt(8 * OFF * s[-1] / bend))) if bend > 0.05 else STEP[1]
        t = np.linspace(0, s[-1], max(1, int(round(s[-1] / step))) + 1)[1:]
        out.append(np.c_[np.interp(t, s, q[:, 0]), np.interp(t, s, q[:, 1])])
    return np.vstack(out)


def route(lines, later, pos):
    """lines, later: needle points of the lines of this thread and of the threads after it -> runs [[(x, y, kind)]]:
    a trim between two runs, kind 'run' on a line for the first time, 'travel' on the way to the next one"""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra
    from scipy.spatial import cKDTree
    every = lines + later
    first = np.r_[0, np.cumsum([len(p) for p in every])]
    pts = np.vstack(every)
    own = np.repeat(np.arange(len(every)), np.diff(first))
    a = np.flatnonzero(own[:-1] == own[1:])
    along = np.hypot(*(pts[a] - pts[a + 1]).T)
    pairs = cKDTree(pts).query_pairs(GAP, output_type='ndarray')
    mine = own < len(lines)
    pairs = pairs[(own[pairs[:, 0]] != own[pairs[:, 1]]) | (np.abs(pairs[:, 0] - pairs[:, 1]) > 1)]
    pairs = pairs[mine[pairs[:, 0]] | mine[pairs[:, 1]]]
    gap = np.hypot(*(pts[pairs[:, 0]] - pts[pairs[:, 1]]).T)
    # a point of the same place (a closed line, a crossing) costs next to nothing, but never 0: that would be no way at all
    graph = coo_matrix((np.r_[along + 1e-3, gap * GAP_COST + 0.05], (np.r_[a, pairs[:, 0]], np.r_[a + 1, pairs[:, 1]])), shape=(len(pts),) * 2).tocsr()
    todo = np.ones(len(lines), bool)
    head, tail = first[:len(lines)], first[1:len(lines) + 1] - 1
    runs, run, cur = [], [], None
    while todo.any():
        ends = np.r_[head[todo], tail[todo]]
        go = None
        if cur is not None:
            cost, before = dijkstra(graph, directed=False, indices=cur, return_predecessors=True, limit=WAY)
            j = ends[cost[ends].argmin()]
            if np.isfinite(cost[j]):
                way = [j]
                while way[-1] != cur:
                    way.append(before[way[-1]])
                run += [(*pts[k], 'travel') for k in way[-2::-1]]
                go = j
        if go is None:
            if run:
                runs.append(run)
                pos = run[-1][:2]
            go = ends[np.hypot(*(pts[ends] - pos).T).argmin()]
            run = [(*pts[go], 'run')]
        k = own[go]
        ks = range(head[k] + 1, tail[k] + 1) if go == head[k] else range(tail[k] - 1, head[k] - 1, -1)
        run += [(*pts[j], 'run') for j in ks]
        cur, todo[k] = ks[-1], False
    return runs + [run]


def _near_free(run, least=0.3):
    """without needle points closer than this to the one before"""
    out = [run[0]]
    for q in run[1:]:
        if math.hypot(q[0] - out[-1][0], q[1] - out[-1][1]) >= least:
            out.append(q)
    return out


def build(args):
    """pat, stitch_pts, thread_idx, stats, mask, rgb: the shapes of handfill.build"""
    import cv2
    import raster
    found = read(args.input)
    if not found:
        raise SystemExit('nothing to embroider: the drawing has no lines')
    allp = np.vstack([p for _, p in found])
    lo, hi = allp.min(0), allp.max(0)
    scale = float(args.size) / max((hi - lo).max(), 1e-9)
    raster.FRAME.last = (*((lo + hi) / 2), scale)
    pad = 1.0
    w, h = (hi - lo) * scale + 2 * pad
    cols = list(dict.fromkeys(c for c, _ in found))
    sewn = {c: [needle_points((p - lo) * scale + pad) for k, p in found if k == c] for c in cols}
    pat = pe.EmbPattern()
    stats = dict(style='lines', total_mm=0.0, travel_mm=0.0, jumps=0, trims=0, colors=len(cols), runs=0, width_mm=w - 2 * pad,
                 height_mm=h - 2 * pad, palette=[], lines=len(found))
    sp, ti = [], []
    c0 = np.array([w / 2, h / 2])
    put = lambda cmd, q: pat.add_stitch_absolute(cmd, *((np.asarray(q[:2], float) - c0) * 10))
    pos = c0
    rgb = np.full((int(math.ceil(h * PPMM)), int(math.ceil(w * PPMM)), 3), 255, np.uint8)
    mask = np.zeros(rgb.shape[:2], np.uint8)
    for t, c in enumerate(cols):
        runs = [r for r in map(_near_free, route(sewn[c], [p for k in cols[t + 1:] for p in sewn[k]], pos)) if len(r) > 1]
        rgbc = common.parse_hex(c)
        if t:
            pat.add_command(pe.COLOR_CHANGE)
        pat.add_thread({'color': common.rgb_int(rgbc), 'name': f'Thread {t + 1}', 'hex': c})
        length = 0.0
        for n, run in enumerate(runs):
            p = np.array([q[:2] for q in run])
            if t or n:
                put(pe.JUMP, p[0])
                sp.append((*p[0], 'jump'))
                ti.append(t)
            put(pe.STITCH, p[0])
            sp.append((*p[0], 'start'))
            ti.append(t)
            for q in pesio.lock(p, True):
                put(pe.STITCH, q)
            for q in run[1:]:
                put(pe.STITCH, q)
            sp += run[1:]
            ti += [t] * (len(run) - 1)
            for q in pesio.lock(p, False):
                put(pe.STITCH, q)
            pat.add_command(pe.TRIM)
            d = np.hypot(*np.diff(p, axis=0).T)
            length += d.sum()
            stats['travel_mm'] += float(d[[q[2] == 'travel' for q in run[1:]]].sum())
            line = [np.round(p * PPMM).astype(np.int32)]
            cv2.polylines(rgb, line, False, tuple(int(v) for v in rgbc), int(THREAD * PPMM))
            cv2.polylines(mask, line, False, 1, int(THREAD * PPMM))
            pos = p[-1]
        stats['total_mm'] += float(length)
        stats['runs'] += len(runs)
        stats['jumps'] += max(len(runs) - 1, 0)
        stats['palette'].append(dict(hex=c, area_mm2=round(float(length) * THREAD, 1), runs=len(runs), name=f'Thread {t + 1}'))
    stats['trims'] = stats['jumps']
    pat.add_command(pe.END)
    return pat, sp, ti, stats, mask > 0, rgb


def convert(svg_path, **options):
    """library entry point (same shape as handfill.convert)"""
    import svg2pes
    opts, args = svg2pes.mode_args(svg_path, options)
    if opts.get('hoopings') or opts.get('tiles'):
        raise SystemExit('A drawing made of stitch lines is made for one hoop: choose a size that fits it')
    pat, sp, ti, stats, mask, rgb = build(args)
    return pesio.mode_result(pat, stats, opts['threads'], sp, ti, mask, rgb, PPMM)


def run_cli(args):
    import handfill
    import svg2pes
    if args.hoopings or args.tiles:
        raise SystemExit('a drawing made of stitch lines is made for one hoop: use --size or --fit-hoop')
    svg2pes.cli_paths(args, '.pes')
    pat, sp, ti, stats, mask, _ = build(args)
    pesio.save_pes(pat, stats, args.output, args.threads)
    print(f"wrote {args.output}")
    print(f"  size {stats['bbox_mm'][0]:.1f} x {stats['bbox_mm'][1]:.1f} mm, {stats['stitches']} stitches, {stats['colors']} colours, "
          f"{stats['trims']} trims inside colours, {stats['travel_mm'] / 10:.0f} of {stats['total_mm'] / 10:.0f} cm on the way between lines")
    pesio.print_threads(stats)
    if args.preview:
        handfill.preview(sp, ti, [p['hex'] for p in stats['palette']], mask.shape, PPMM, args.preview, fabric=common.preview_fabric(args),
                         title=f"{os.path.basename(args.output)}: {stats['stitches']} st, {stats['colors']} colours, {stats['trims']} trims")
        print(f"preview {args.preview}")
