"""
Outlines in the colour of their area (--outline-match): instead of one black thread on top of the
colours, every piece of a line is sewn in the thread of the colour area it lies in or borders, so
a line in the green leaf is green and a line in the pink petal is pink (same), or a deeper shade
of that thread, so the line still reads as a line (darker).

Used by the modes that sew colour areas first and the outlines on top: --mode both (hand-style
fill and outline) and --mode cross-outline (crosses and outline).

How it works
  1. the outlines layer becomes one graph of lines (outlines.build_graph), as for a black outline;
  2. the colour areas just sewn give a map of thread colours; each line is sampled every
     0.25 mm and every sample takes the colour most common within 0.8 mm of it (a line on the
     border of two colours takes one of them, the samples of a line are then evened out so no
     piece of one colour is shorter than 3 mm: no flickering between the two sides);
  3. the lines are cut where their colour changes and each colour's lines are routed and stitched
     on their own (outlines.sew_graph), joined by bridges like the black outline. The longest
     bridges over 3 mm become trims while the trim budget allows;
  4. same: each colour's outlines are sewn with the same thread right after the last block of that
     colour (no extra thread change); a line on the border of two colours takes the colour sewn
     later, so the later area cannot cover it. darker: the outlines are sewn after all the areas,
     one block per thread (so the machine can be stopped there to leave the outline out); in
     cross-outline a thread of the design that is a close darker shade is used again, alike new
     shades are one thread, and every bridge over 3 mm is a trim (the crosses are made again with
     fewer trims to make room).
A closed black spot (leopard spot) is not split: all of its outline takes one colour, the one
around it (and with --fill the spot is filled in that colour too).
"""
import argparse
import math

import networkx as nx
import numpy as np
from scipy import ndimage as ndi

import common
import outlines

STEP = 0.25        # mm between colour samples along a line
REACH = 0.8        # mm: a sample takes the most common colour within this distance
MIN_RUN = 3.0      # mm: shorter pieces of one colour along a line take the colour of their neighbour
DARKER_L = 18.0
OUTER_REACH = 1.0  # mm: with outline_skip_outer, line samples this close to the bare fabric are not sewn    # --outline-match darker: this much lower Lab lightness (0..100)


def add_arguments(g):
    g.add_argument('--outline-match', choices=['off', 'same', 'darker'], default='off',
                   help='--mode both / cross-outline: off = all outlines in --outline-color; same = every piece of '
                        'a line in the thread of the colour area it lies in (green on green, pink on pink), sewn '
                        'right after that colour with the same thread: no extra thread change (a bold --line such '
                        'as triple or chain makes it stand out); darker = a deeper shade of that thread, one more '
                        'thread change per colour, sewn after all the areas (in cross-outline: darker threads of the '
                        'design used again where close; the "Cross-stitch with outline" style uses it) (default off)')


REUSE_DE = 14.0     # darker outline: a thread of the design this close (Lab) to the ideal shade is used
REUSE_DL = 6.0      # ... if it is at least this much darker than the area


def shade_map(palette_hex, new=None):
    """--outline-match darker: {area thread hex: outline thread hex}. The outline of each colour
    is a darker thread of the design itself when one is close to the ideal darker shade (no new
    spool); the others get new darker threads: their own ideal shade each (new=None), or at most
    `new` threads shared by them (the ideal shades grouped); with new=0, or where no shared thread
    is darker, the nearest darker thread of the design, else the area's own thread"""
    lab = {h: common.rgb_to_lab([common.parse_hex(h)])[0] for h in palette_hex}
    ideal = {h: darker(common.parse_hex(h)) for h in palette_hex}
    il = {h: common.rgb_to_lab([ideal[h]])[0] for h in palette_hex}

    def best_of(h, cands, limit):
        best, best_d = None, limit
        for q, ql in cands:
            if ql[0] > lab[h][0] - REUSE_DL:
                continue
            d = float(np.linalg.norm(ql - il[h]))
            if d <= best_d:
                best, best_d = q, d
        return best
    own = [(q, lab[q]) for q in palette_hex]
    out, missing = {}, []
    for h in palette_hex:
        q = best_of(h, [c for c in own if c[0] != h], REUSE_DE)
        if q:
            out[h] = q
        else:
            missing.append(h)
    if new is None or len(missing) <= (new or 0):
        # new shades: one thread for areas whose darker shades would look alike
        made = []
        for h in sorted(missing, key=lambda h: lab[h][0]):
            q = best_of(h, made, REUSE_DE)
            if q is None:
                q = common.hex_color(ideal[h])
                made.append((q, common.rgb_to_lab([ideal[h]])[0]))
            out[h] = q
        return out
    extra = []
    if new:
        from scipy.cluster.vq import kmeans2
        pts = np.array([il[h] for h in missing], float)
        cen, _ = kmeans2(pts, new, minit='++', seed=1)
        for c in cen:
            if np.isfinite(c).all():
                hx = common.hex_color(tuple(int(v) for v in common.lab_to_rgb([c])[0]))
                extra.append((hx, common.rgb_to_lab([common.parse_hex(hx)])[0]))
    for h in missing:
        out[h] = (best_of(h, extra, np.inf) or best_of(h, [c for c in own if c[0] != h], np.inf) or h)
    return out


SHARED_DE = 25.0    # darker outline: a thread this far (Lab) from the ideal shade still reads as one


def shade_error(area_hex, outline_hex):
    """how far (Lab) an outline thread is from the ideal darker shade of its area (inf: its own thread)"""
    if area_hex == outline_hex:
        return np.inf
    a = common.rgb_to_lab([darker(common.parse_hex(area_hex))])[0]
    return float(np.linalg.norm(common.rgb_to_lab([common.parse_hex(outline_hex)])[0] - a))


def new_threads(shades, palette_hex):
    """how many outline threads of shade_map are not threads of the design already"""
    return len({v for v in shades.values() if v not in set(palette_hex)})


def darker(rgb, amount=DARKER_L):
    """a deeper shade of a thread colour: lower lightness, a little more colour"""
    lab = common.rgb_to_lab([rgb])[0]
    L = lab[0]
    lab[0] = max(8.0, L - amount if L > 30 else L * 0.6)
    lab[1:] *= 1.12
    return tuple(int(v) for v in common.lab_to_rgb([lab])[0])


def label_map(rgb, mask, palette_hex):
    """thread index per pixel of a colour-area render (rgb, mask = sewn) -> int map, every pixel
    taking its nearest sewn colour (outside the areas too: an outer outline takes the colour
    inside it)"""
    pal = np.array([common.parse_hex(h) for h in palette_hex], float)
    h, w = mask.shape
    lbl = np.full((h, w), -1, np.int32)
    if mask.any():
        px = rgb[mask].astype(float)
        d = ((px[:, None, :] - pal[None, :, :]) ** 2).sum(-1)
        lbl[mask] = np.argmin(d, 1)
        _, (ri, ci) = ndi.distance_transform_edt(~mask, return_indices=True)
        lbl = lbl[ri, ci]
    return lbl


def _majority(lbl, k, r):
    """per pixel: the most common label within radius r pixels (labels 0..k-1)"""
    if r < 1:
        return lbl
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    fp = (xx * xx + yy * yy) <= r * r
    best = np.zeros(lbl.shape, float) - 1
    out = lbl.copy()
    for c in range(k):
        cnt = ndi.convolve((lbl == c).astype(float), fp.astype(float), mode='nearest')
        better = cnt > best
        out[better] = c; best[better] = cnt[better]
    return out


def _latest(lbl, rank, r):
    """per pixel: of the labels within radius r pixels, the one with the highest rank (sewn last)"""
    if r < 1:
        return lbl
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    fp = (xx * xx + yy * yy) <= r * r
    out = lbl.copy()
    best = np.full(lbl.shape, -1)
    for c in sorted(range(len(rank)), key=lambda c: rank[c]):
        near = ndi.binary_dilation(lbl == c, structure=fp)
        out[near] = c; best[near] = rank[c]
    return out


def _even_out(labels, step, min_run):
    """runs of one label shorter than min_run take the label of the longer neighbouring run"""
    labels = list(labels)
    while True:
        runs = []
        for i, c in enumerate(labels):
            if runs and runs[-1][0] == c:
                runs[-1][2] = i + 1
            else:
                runs.append([c, i, i + 1])
        if len(runs) < 2:
            return labels
        short = [j for j, (c, a, b) in enumerate(runs) if (b - a) * step < min_run]
        if not short:
            return labels
        j = min(short, key=lambda j: runs[j][2] - runs[j][1])
        nb = [runs[t] for t in (j - 1, j + 1) if 0 <= t < len(runs)]
        c = max(nb, key=lambda r: r[2] - r[1])[0]
        for i in range(runs[j][1], runs[j][2]):
            labels[i] = c


def _resample(p, step):
    seg = np.hypot(*np.diff(p, axis=0).T)
    cl = np.concatenate([[0], np.cumsum(seg)])
    L = cl[-1]
    n = max(2, int(np.ceil(L / step)) + 1)
    s = np.linspace(0, L, n)
    return np.column_stack([np.interp(s, cl, p[:, 0]), np.interp(s, cl, p[:, 1])]), s, cl


def _cut(p, cl, a, b):
    """the piece of polyline p (cumulative lengths cl) between arc lengths a and b"""
    inner = [q for q, c in zip(p, cl) if a < c < b]
    pa = np.array([np.interp(a, cl, p[:, 0]), np.interp(a, cl, p[:, 1])])
    pb = np.array([np.interp(b, cl, p[:, 0]), np.interp(b, cl, p[:, 1])])
    return np.vstack([pa] + inner + [pb])


def split_by_colour(G, colour_at, k):
    """{label: MultiGraph} - the edges of G cut where the colour along them changes"""
    parts = {c: nx.MultiGraph() for c in range(k)}
    nid = [0]

    def node_at(xy, cache):
        key = (round(float(xy[0]), 4), round(float(xy[1]), 4))
        if key not in cache:
            cache[key] = (-2.0, float(xy[0]), float(xy[1]))
        return cache[key]
    for u, v, key, d in G.edges(keys=True, data=True):
        p = np.asarray(d['pts'], float)
        if not np.allclose(p[0], outlines.node_xy(u)):
            p = p[::-1]
        if len(p) < 2:
            continue
        q, s, cl = _resample(p, STEP)
        labs = [colour_at(x, y) for x, y in q]
        if d.get('blob') is not None or u == v:
            # a closed spot or loop keeps one colour all round
            c = max(set(labs), key=labs.count)
            parts[c].add_edge(u, v, pts=p, blob=d.get('blob'))
            continue
        labs = _even_out(labs, s[1] - s[0] if len(s) > 1 else STEP, MIN_RUN)
        cache = {}
        a = 0; cur = labs[0]; start_node = u
        bounds = []
        for i in range(1, len(labs)):
            if labs[i] != cur:
                bounds.append(((s[i - 1] + s[i]) / 2, cur))
                cur = labs[i]
        bounds.append((cl[-1], cur))
        for b, c in bounds:
            end_node = v if b >= cl[-1] else node_at(np.array([np.interp(b, cl, p[:, 0]), np.interp(b, cl, p[:, 1])]), cache)
            piece = _cut(p, cl, a, b)
            piece[0] = outlines.node_xy(start_node); piece[-1] = outlines.node_xy(end_node)
            parts[c].add_edge(start_node, end_node, pts=piece, blob=None)
            a = b; start_node = end_node
    return {c: g for c, g in parts.items() if g.number_of_edges()}


def _bridge_lengths(H, bridge_mm):
    """lengths of the bridges that would join the pieces of H, mm"""
    H2 = nx.MultiGraph(H)
    outlines.add_bridges(H2, bridge_mm, 1.0)
    return [float(np.hypot(*(d['pts'][-1] - d['pts'][0]))) for _, _, d in H2.edges(data=True) if d.get('bridge')]


def build(args, rgb, mask_f, palette_hex, cuts=0, rank=None, hides=None, starts=None):
    """the outlines layer split by the colour areas: [(thread rgb, pat, stitch_pts, stats, mask), ...]
    in the order of palette_hex. rgb/mask_f: the render of the colour areas in the same frame.
    rank: sewing order of each colour; given, a line on the border of two colours takes the one sewn
    later (its outline is sewn with that colour, so the other area cannot cover it).
    hides: {colour index: hide(a, b)} - a bridge longer than outlines.VISIBLE_BRIDGE is only made
    where it can run hidden (see outlines.add_bridges), every other one is a trim; starts:
    {colour index: (x, y) mm} where that colour's outline starts (nearest line point)"""
    g = outlines.build_graph(args)
    sh = g['mask'].shape
    lbl = label_map(rgb, mask_f, palette_hex)
    ppmm_l = lbl.shape[1] / sh[1] * g['ppmm']
    r = int(round(REACH * ppmm_l))
    if rank is None:
        lbl = _majority(lbl, len(palette_hex), r)
    else:
        lbl = _latest(lbl, rank, r)

    k = len(palette_hex)
    if getattr(args, 'outline_skip_outer', False):
        # lines round the outside of the design are left out: they take an extra label, dropped
        bare, _ = ndi.label(~mask_f)
        edge = set(np.unique(np.concatenate([bare[0], bare[-1], bare[:, 0], bare[:, -1]]).tolist())) - {0}
        fabric = np.isin(bare, list(edge))         # the fabric round the design (not holes in it)
        outer = ndi.distance_transform_edt(~fabric) <= OUTER_REACH * ppmm_l
        lbl = np.where(outer, k, lbl)

    def colour_at(x, y):
        r = min(max(int(round(y * ppmm_l)), 0), lbl.shape[0] - 1)
        c = min(max(int(round(x * ppmm_l)), 0), lbl.shape[1] - 1)
        return int(lbl[r, c])
    parts = split_by_colour(g['G'], colour_at, k + 1)
    parts.pop(k, None)
    # colours whose outlines share one thread: sewn together in one go, at the colour given
    for c, t in (getattr(args, 'outline_merge', None) or {}).items():
        if t != c and c in parts and t in parts:
            parts[t] = nx.compose(parts[t], parts[c])
            parts[c] = nx.MultiGraph()
    # the trims left in the budget cut the longest visible bridges, wherever they are
    hides = hides or {}
    over_design = getattr(args, 'outline_fabric_trim', False) and not hides
    if over_design:
        # a bridge may run over the sewn areas, never across bare fabric: a trim there
        fill_ok = ndi.distance_transform_edt(~mask_f) <= OUTER_REACH * ppmm_l

        def over(a_, b_):
            n_ = max(2, int(math.hypot(b_[0] - a_[0], b_[1] - a_[1]) * ppmm_l) + 1)
            xs = np.clip(np.round(np.linspace(a_[0], b_[0], n_) * ppmm_l).astype(int), 0, fill_ok.shape[1] - 1)
            ys = np.clip(np.round(np.linspace(a_[1], b_[1], n_) * ppmm_l).astype(int), 0, fill_ok.shape[0] - 1)
            return [tuple(a_), tuple(b_)] if fill_ok[ys, xs].all() else None
        hides = {c: over for c in parts}
        args = argparse.Namespace(**vars(args)); args.bridge_cuts_with_hide = True
    starts = starts or {}
    per = {c: 0 for c in parts}
    if cuts > 0 and (not hides or over_design):
        lens = sorted(((L, c) for c, H in parts.items() for L in _bridge_lengths(H, args.bridge)
                       if L > outlines.VISIBLE_BRIDGE), reverse=True)
        for L, c in lens[:cuts]:
            per[c] += 1
    tone = getattr(args, 'outline_match', 'same')
    import cv2
    sh = g['mask'].shape
    drawn = np.full(sh, -1, np.int32)
    out = []
    for j, c in enumerate(range(len(palette_hex))):
        col = common.parse_hex(palette_hex[c])
        if tone == 'darker':
            shades = getattr(args, 'outline_shades', None) or {}
            col = common.parse_hex(shades[palette_hex[c]]) if palette_hex[c] in shades else darker(col)
        if c not in parts or parts[c].number_of_edges() == 0:
            out.append([col, None, [], {}, None])       # no lines (or sewn with another colour's)
            continue
        a = argparse.Namespace(**vars(args)); a.bridge_cuts = per[c]
        pat, sp, st, _ = outlines.sew_graph(a, g, parts[c], thread=col, name='Outline ' + common.hex_color(col),
                                            hide=hides.get(c), start_xy=starts.get(c))
        run = []
        for x, y, kd in sp + [(0, 0, 'jump')]:
            if kd in ('jump', 'start', 'bridge') and len(run) > 1:
                cv2.polylines(drawn, [np.round(np.array(run) * g['ppmm']).astype(np.int32).reshape(-1, 1, 2)],
                              False, j, 2)
            run = [] if kd in ('jump', 'bridge') else (run if kd != 'start' else [])
            if kd not in ('jump',):
                run.append((x, y))
        out.append([col, pat, sp, st, None])
    # every line pixel of the drawing shows the colour of the nearest sewn line
    if (drawn >= 0).any():
        _, (ri, ci) = ndi.distance_transform_edt(drawn < 0, return_indices=True)
        near = drawn[ri, ci]
    else:
        near = drawn
    for j, o in enumerate(out):
        o[4] = g['mask'] & (near == j)
    return [tuple(o) for o in out]


def append(args, pat, sp, ti, stats, rgb, mask_f, cuts=0):
    """sew the outlines layer in the colours of the areas after the areas already in pat (a colour
    mode's pattern; sp/ti its preview stitches and their thread index; stats['palette'] its threads).
    Paints the lines into rgb. Returns (lines mask in rgb's frame, outline stats summed)"""
    import cv2
    import pyembroidery as pe
    area_hex = [p['hex'] for p in stats['palette'] if not p.get('outline') and not p.get('base')]
    seen = []
    for h in area_hex:
        if h not in seen:
            seen.append(h)
    a = argparse.Namespace(**vars(args))
    hides = None
    cross = getattr(args, 'cross_grid', None) is not None
    if getattr(args, 'outline_match', '') == 'darker' and (cross or getattr(args, 'outline_reuse', False)):
        # cross-outline: the darker outlines after all the crosses (stop the machine there to leave
        # them out). A thread of the design that is a close darker shade is used again, alike new
        # shades are one thread, colours sharing a thread are sewn in one go. Nothing is sewn later
        # to hide a bridge under: every bridge longer than 3 mm is a trim, never a line across
        shade = shade_map(seen)
        first = {}
        for c, h in enumerate(seen):
            first.setdefault(shade[h], c)
        a.outline_shades = shade
        a.outline_merge = {c: first[shade[h]] for c, h in enumerate(seen)}
        if cross:
            hides = {c: (lambda a_, b_: None) for c in range(len(seen))}
        stats['cross_threads'] = len(seen)
        stats['outline_threads'] = len(set(shade.values()))
        stats['outline_threads_new'] = new_threads(shade, seen)
    parts = build(a, rgb, mask_f, seen, cuts, hides=hides)
    tot = dict(jumps=0, trims=0, total_mm=0.0, bridges=0, bridge_mm=0.0, double_mm=0.0, runs=0, forced_trims=0)
    lines_all = np.zeros(rgb.shape[:2], bool)
    for col, pat_o, sp_o, st_o, m in parts:
        if pat_o is None:
            continue
        while pat.stitches and (pat.stitches[-1][2] & pe.COMMAND_MASK) == pe.END:
            pat.stitches.pop()
        pat.add_command(pe.COLOR_CHANGE)
        pat.add_thread({'color': common.rgb_int(col), 'name': 'Outline', 'hex': common.hex_color(col)})
        body = [s_ for s_ in pat_o.stitches if (s_[2] & pe.COMMAND_MASK) != pe.END]
        first = next(s_ for s_ in body if (s_[2] & pe.COMMAND_MASK) == pe.STITCH)
        pat.add_stitch_absolute(pe.JUMP, first[0], first[1])
        for x, y, c in body:
            pat.stitches.append([x, y, c])
        pat.add_command(pe.END)
        k = len(stats['palette'])
        if sp_o:
            sp.append((sp_o[0][0], sp_o[0][1], 'jump')); ti.append(k)
            sp.extend(sp_o); ti.extend([k] * len(sp_o))
        lines = cv2.resize(m.astype(np.uint8), (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_AREA) > 0
        rgb[lines] = col
        lines_all |= lines
        entry = dict(hex=common.hex_color(col), area_mm2=0.0, runs=st_o['runs'], outline=True)
        if any('crosses' in p for p in stats['palette']):
            entry['crosses'] = 0
        stats['palette'].append(entry)
        stats['colors'] += 1
        for kk in tot:
            tot[kk] += st_o.get(kk, 0)
    return lines_all, tot


def _split(path, max_len):
    """the points of a polyline with long segments split, none longer than max_len"""
    out = [np.asarray(path[0], float)]
    for a, b in zip(path[:-1], path[1:]):
        a = np.asarray(a, float); b = np.asarray(b, float)
        n = max(1, int(np.ceil(np.hypot(*(b - a)) / max_len)))
        out += [a + (b - a) * t / n for t in range(1, n + 1)]
    return out


def _blocks(pat):
    """the stitches of pat cut at its colour changes: [[stitch, ...], ...] (END dropped)"""
    import pyembroidery as pe
    blocks = [[]]
    for st in pat.stitches:
        cmd = st[2] & pe.COMMAND_MASK
        if cmd == pe.END:
            continue
        if cmd == pe.COLOR_CHANGE:
            blocks.append([])
            continue
        blocks[-1].append(list(st))
    return blocks


def _insert_threads(pat, sp, ti, stats, hexes, extra):
    """--outline-match darker: put the outline threads into the thread list, the palette and the
    preview right after the block each follows. extra: [(block index, rgb, preview stitches, stats)]"""
    after = {bi: (col, sp_o, st_o) for bi, col, sp_o, st_o in extra}
    threads = list(pat.threadlist)
    threads = (threads + [threads[-1]] * len(hexes))[:len(hexes)]
    new_t = []
    for bi, t in enumerate(threads):
        new_t.append(t)
        if bi in after:
            new_t.append(_thread(after[bi][0]))
    pat.threadlist[:] = new_t
    # palette: one entry per block of crosses, in sewing order -> the outline's entry after it
    pal = stats['palette']
    areas = [i for i, p in enumerate(pal) if not p.get('outline') and not p.get('base')]
    blk_of = {i: j for j, i in enumerate(areas)}
    remap, adds, new_p = {}, {}, []
    for i, p in enumerate(pal):
        remap[i] = len(new_p)
        new_p.append(p)
        bi = blk_of.get(i)
        if bi in after:
            col, sp_o, st_o = after[bi]
            adds[i] = len(new_p)
            new_p.append(dict(hex=common.hex_color(col), crosses=0, area_mm2=0.0, runs=st_o['runs'], outline=True))
    pal[:] = new_p
    stats['colors'] = len(new_p)
    ti[:] = [remap[t] for t in ti]
    # preview: the outline right after the last stitch of the block it follows
    for i in sorted(adds, key=lambda i: -remap[i]):
        sp_o = after[blk_of[i]][1]
        if not sp_o:
            continue
        at = max((n for n, t in enumerate(ti) if t == remap[i]), default=len(ti) - 1) + 1
        add = [(sp_o[0][0], sp_o[0][1], 'jump')] + list(sp_o)
        sp[at:at] = add; ti[at:at] = [adds[i]] * len(add)


def _thread(col):
    """a pyembroidery thread of colour rgb col"""
    import pyembroidery as pe
    t = pe.EmbThread()
    t.set(common.hex_color(col))
    t.description = 'Outline'
    return t


def sew_inside(args, pat, sp, ti, stats, rgb, mask_f, max_trims=0):
    """--outline-match same: every colour's outlines are sewn in the same thread right after the
    last block of that colour, so there is no extra thread change. A line on the border of two
    colours takes the colour sewn later, so the later area cannot cover it.
    --outline-match darker (cross-outline): the same order, but each colour's outlines in a darker
    shade of it, a thread of its own sewn right after that colour (a thread change instead of a
    trim); bridges hide only under the crosses sewn later. Paints the lines into rgb.
    Returns (lines mask in rgb's frame, outline stats summed)"""
    import cv2
    import pyembroidery as pe
    blocks = _blocks(pat)
    hexes = [common.hex_color(((t.color >> 16) & 255, (t.color >> 8) & 255, t.color & 255)) for t in pat.threadlist]
    hexes = (hexes + [hexes[-1]] * len(blocks))[:len(blocks)]
    area_hex = [p['hex'] for p in stats['palette'] if not p.get('outline') and not p.get('base')]
    seen = []
    for h in area_hex:
        if h not in seen and h in hexes:
            seen.append(h)
    last = {h: max(i for i, x in enumerate(hexes) if x == h) for h in seen}
    rank = [last[h] for h in seen]
    tone = 'darker' if getattr(args, 'outline_match', 'same') == 'darker' else 'same'
    # one trim to reach each colour's outline (none for darker: a thread change): the rest of the
    # budget cuts long bridges
    cuts = max(0, max_trims - stats['jumps'] - (len(seen) if tone == 'same' else 0)) if max_trims else 0
    a = argparse.Namespace(**vars(args)); a.outline_match = tone
    if tone == 'darker':
        # areas whose outlines take the same thread share one thread change, right after the one
        # of them sewn last (a line of an area is never covered by areas sewn later, see build)
        shade = shade_map(seen)
        anchor = {}
        for h in seen:
            v = shade[h]
            if v not in anchor or last[h] > last[anchor[v]]:
                anchor[v] = h
        a.outline_merge = {c: seen.index(anchor[shade[h]]) for c, h in enumerate(seen)}
        a.outline_shades = shade
        stats['cross_threads'] = len(seen)
        stats['outline_threads'] = len(set(shade.values()))
        stats['outline_threads_new'] = new_threads(shade, seen)
    U = 10.0
    ox, oy = stats['width_mm'] / 2 + 1.0, stats['height_mm'] / 2 + 1.0
    # crosses (cross-outline): a long bridge or the way from the crosses to the outline runs
    # hidden under the crosses sewn later, like the travel between crosses, or becomes a trim -
    # never a straight line across the design
    grid = getattr(args, 'cross_grid', None)
    hides, starts = {}, {}
    if grid is not None:
        import crossstitch
        budget = 8 * float(getattr(args, 'cross_travel', 10.0) or 10.0)
        for c, h in enumerate(seen):
            hides[c] = crossstitch.under_later(grid, h, budget, own_ok=tone == 'same') or (lambda a_, b_: None)
            blk = blocks[last[h]]
            ends = [s_ for s_ in blk if (s_[2] & pe.COMMAND_MASK) == pe.STITCH]
            if ends:
                starts[c] = (ends[-1][0] / U + ox, ends[-1][1] / U + oy)
    parts = build(a, rgb, mask_f, seen, cuts, rank=rank, hides=hides, starts=starts)
    # build gives one entry per colour of seen, in that order
    by_hex = {seen[j]: (pat_o, sp_o, st_o, m, col) for j, (col, pat_o, sp_o, st_o, m) in enumerate(parts)}
    tot = dict(jumps=0, trims=0, total_mm=0.0, bridges=0, bridge_mm=0.0, double_mm=0.0, runs=0)
    lines_all = np.zeros(rgb.shape[:2], bool)
    # palette entry of each colour for the preview (the last one of that colour)
    pidx = {}
    for i, p in enumerate(stats['palette']):
        if not p.get('outline') and not p.get('base'):
            pidx[p['hex']] = i
    new = []
    extra = []                          # darker: (block it follows, thread, preview stitches, stats)
    for bi, blk in enumerate(blocks):
        if bi:
            new.append([0, 0, pe.COLOR_CHANGE])
        new.extend(blk)
        h = hexes[bi]
        if h in by_hex and last.get(h) == bi:
            pat_o, sp_o, st_o, m, col = by_hex.pop(h)
            if pat_o is None:
                continue
            body = [list(s_) for s_ in pat_o.stitches if (s_[2] & pe.COMMAND_MASK) != pe.END]
            first = next((s_ for s_ in body if (s_[2] & pe.COMMAND_MASK) == pe.STITCH), None)
            if first is None:
                continue                # no lines of its own (sewn with another colour's outline)
            c_i = seen.index(h)
            path = None
            if tone == 'darker':
                # a thread of its own: the machine cuts at the thread change, no trim counted
                new.append([0, 0, pe.COLOR_CHANGE])
                new.append([first[0], first[1], pe.JUMP])
                extra.append((bi, col, sp_o, st_o))
            elif c_i in starts and c_i in hides:
                a_ = np.array(starts[c_i]); b_ = np.array([first[0] / U + ox, first[1] / U + oy])
                if np.hypot(*(b_ - a_)) <= outlines.VISIBLE_BRIDGE:
                    path = np.array([a_, b_])
                else:
                    path = hides[c_i](a_, b_)
            if path is not None:
                # on from the last cross to the outline: under crosses sewn later, no trim
                while new and (new[-1][2] & pe.COMMAND_MASK) == pe.TRIM:
                    new.pop()
                for q in _split(path, 2.5)[1:]:
                    new.append([(q[0] - ox) * U, (q[1] - oy) * U, pe.STITCH])
                tot['hidden_mm'] = tot.get('hidden_mm', 0.0) + float(np.hypot(*np.diff(path, axis=0).T).sum())
            elif tone == 'same':
                if blk:
                    new.append([blk[-1][0], blk[-1][1], pe.TRIM])
                new.append([first[0], first[1], pe.JUMP])
                tot['jumps'] += 1; tot['trims'] += 1
            new.extend(body)
            for kk in ('jumps', 'trims', 'total_mm', 'bridges', 'bridge_mm', 'double_mm', 'runs'):
                tot[kk] += st_o.get(kk, 0)
            if tone == 'darker':
                lines = cv2.resize(m.astype(np.uint8), (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_AREA) > 0
                rgb[lines] = col
                lines_all |= lines
                continue
            # preview: after the last stitch of this colour
            k = pidx[h]
            at = max((i for i, t in enumerate(ti) if t == k), default=len(ti) - 1) + 1
            if path is not None:
                add = [(float(q[0]), float(q[1]), 'travel') for q in _split(path, 2.5)[1:]] + list(sp_o[1:])
            else:
                add = [(sp_o[0][0], sp_o[0][1], 'jump')] + list(sp_o) if sp_o else []
            sp[at:at] = add; ti[at:at] = [k] * len(add)
            lines = cv2.resize(m.astype(np.uint8), (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_AREA) > 0
            rgb[lines] = common.parse_hex(h)
            lines_all |= lines
            stats['palette'][k]['outline_runs'] = st_o['runs']
    if extra:
        _insert_threads(pat, sp, ti, stats, hexes, extra)
    for h, (pat_o, sp_o, st_o, m, _c) in by_hex.items():     # (a colour with no block of its own: not expected)
        if pat_o is None:
            continue
        new.append([0, 0, pe.COLOR_CHANGE])
        pat.add_thread({'color': common.rgb_int(common.parse_hex(h)), 'name': 'Outline', 'hex': h})
        body = [list(s_) for s_ in pat_o.stitches if (s_[2] & pe.COMMAND_MASK) != pe.END]
        first = next(s_ for s_ in body if (s_[2] & pe.COMMAND_MASK) == pe.STITCH)
        new.append([first[0], first[1], pe.JUMP])
        new.extend(body)
        for kk in tot:
            tot[kk] += st_o.get(kk, 0)
    new.append([new[-1][0] if new else 0, new[-1][1] if new else 0, pe.END])
    pat.stitches = new
    return lines_all, tot
