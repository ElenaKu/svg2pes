"""
outlines.py - the default mode: the "outlines" layer as running stitch with a route
that minimises jumps and trims (see svg2pes.py for the steps).
"""
import argparse
import heapq
import math

import networkx as nx
import numpy as np
import pyembroidery as pe
from scipy import ndimage as ndi
from scipy.spatial import cKDTree
from skimage.morphology import disk, skeletonize

import fills
import pesio
import raster
import styles
from raster import remove_small_holes, remove_small_objects

# ----------------------------------------------------------------------------
# 2. centre lines
# ----------------------------------------------------------------------------
def centerline(mask, ppmm, blob_w_mm, speck_mm, thread_mm=0.4, dots_mm=0.0):
    """returns skeleton of the thin lines + outline contours of solid blobs.
    dots_mm: separate roundish pieces no longer than this (the dot of an i, a full stop) are
    blobs too, whatever their width (lettering)"""
    import cv2
    mask = remove_small_holes(mask, max_size=int((0.35 * ppmm) ** 2))
    mask = remove_small_objects(mask, max_size=int((speck_mm * ppmm) ** 2))
    r = max(1, int(round(blob_w_mm * ppmm / 2)))
    thick = ndi.binary_opening(mask, structure=disk(r))
    thick = remove_small_objects(thick, max_size=int((blob_w_mm * ppmm) ** 2))
    if dots_mm > 0:
        lab, n = ndi.label(mask)
        for i, sl in enumerate(ndi.find_objects(lab), 1):
            h, w = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
            if max(h, w) <= dots_mm * ppmm and min(h, w) >= 0.5 * max(h, w):
                thick[sl] |= lab[sl] == i
    loops = []
    labels, n_labels = ndi.label(thick)
    if thick.any():
        # outline runs half a thread width inside the blob edge
        inner = ndi.binary_erosion(thick, structure=disk(max(1, int(round(thread_mm / 2 * ppmm)))))
        cs, _ = cv2.findContours(inner.astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
        for c in cs:
            c = c[:, 0, ::-1].astype(float)          # (y, x)
            if len(c) < 8:
                continue
            lab = int(labels[int(c[0][0]), int(c[0][1])])
            loops.append((np.vstack([c, c[:1]]), lab))
        thin = mask & ~ndi.binary_dilation(thick, structure=disk(1))
    else:
        thin = mask
    thin = remove_small_objects(thin, max_size=int((speck_mm * ppmm) ** 2))
    return skeletonize(thin), loops, labels, n_labels


# ----------------------------------------------------------------------------
# 2b. line weights (--line-weights): fine details, main contours, shadow lines
# ----------------------------------------------------------------------------
# An engraving-like drawing draws with three weights of line: hair lines for the details inside
# (hatching, veins, the folds of a petal), a medium line for the main contours, and wide strokes
# only where there is shadow. Sewn all alike, and with the route going back over many fine lines
# (every short hatching stroke is a dead end: the needle comes back along it), the fine lines
# come out as bold as the contours and dense hatching turns into a dark mass. With line weights
# each line of the graph gets its weight from the drawing:
#   thin   - drawn thinner than THIN x the typical line, or a short separate stroke (< DETAIL_PIECE
#            mm long all together): sewn once; the route goes back over it only where it cannot
#            do otherwise (a dead end) - doubling it costs WEIGHT_DUP_COST['thin'] x its length
#   medium - the typical line: once, the route's extra passes go here first
#   heavy  - drawn HEAVY x the typical line or wider (at least HEAVY_MIN mm), longer than
#            HEAVY_LEN: bean stitch (3 passes in the same holes); solid ink spots count as heavy
#            for the route but keep their outline in running stitch
WEIGHT_THIN = 0.6
WEIGHT_HEAVY = 1.85
WEIGHT_HEAVY_MIN = 0.5
WEIGHT_HEAVY_LEN = 1.5
WEIGHT_DETAIL_PIECE = 8.0
WEIGHT_SPUR = 6.0
WEIGHT_DUP_COST = {'thin': 4.0, 'medium': 2.5, 'heavy': 0.3}
WEIGHT_LINK = 1.5           # mm: longest straight link between two free line ends
WEIGHT_LOOP_MIN = 6.0      # mm: a link may close a loop only this long or longer
WEIGHT_LINK_COST = 3.0


def line_width_mm(p, dtm, ppmm):
    """drawn width (mm) of the line under polyline p (mm): median of 2 x the distance to the edge"""
    r = np.clip(np.round(p[:, 1] * ppmm).astype(int), 0, dtm.shape[0] - 1)
    c = np.clip(np.round(p[:, 0] * ppmm).astype(int), 0, dtm.shape[1] - 1)
    return float(2 * np.median(dtm[r, c]))


def assign_weights(G, mask, ppmm):
    """d['lw'] = 'thin' / 'medium' / 'heavy' for every edge of G (mm graph of build_graph);
    returns the typical line width, mm"""
    dtm = ndi.maximum_filter(ndi.distance_transform_edt(mask) / ppmm, size=3)
    ws, ls = [], []
    for u, v, k, d in G.edges(keys=True, data=True):
        d['_w'] = line_width_mm(d['pts'], dtm, ppmm)
        d['_l'] = edge_len(d['pts'])
        if d.get('blob') is None:
            ws.append(d['_w']); ls.append(d['_l'])
    if not ws:
        return 0.0
    o = np.argsort(ws)
    cl = np.cumsum(np.asarray(ls)[o])
    ref = float(np.asarray(ws)[o][np.searchsorted(cl, cl[-1] / 2)])     # length-weighted median
    piece_len = {}
    for pi, comp in enumerate(sorted(nx.connected_components(G), key=lambda c: min(c))):
        L = sum(d['_l'] for _, _, d in G.subgraph(comp).edges(data=True))
        for n in comp:
            piece_len[n] = L
        for _, _, d in G.subgraph(comp).edges(data=True):
            d['piece'] = pi         # the separate line it belongs to (before any bridge)
    for u, v, k, d in G.edges(keys=True, data=True):
        w, L = d.pop('_w'), d.pop('_l')
        if d.get('blob') is not None:
            d['lw'] = 'heavy'
        elif w >= max(WEIGHT_HEAVY * ref, WEIGHT_HEAVY_MIN) and L >= WEIGHT_HEAVY_LEN:
            d['lw'] = 'heavy'
        elif (w < WEIGHT_THIN * ref or piece_len[u] < WEIGHT_DETAIL_PIECE
              or (L < WEIGHT_SPUR and min(G.degree(u), G.degree(v)) == 1)):
            d['lw'] = 'thin'
        else:
            d['lw'] = 'medium'
    G.graph['line_ref_mm'] = ref
    G.graph['lw_mask'] = mask; G.graph['lw_ppmm'] = ppmm
    return ref


# ----------------------------------------------------------------------------
# 3. skeleton -> graph
# ----------------------------------------------------------------------------
N8 = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def skeleton_graph(skel):
    H, W = skel.shape
    pts = set(zip(*np.nonzero(skel)))

    def nbrs(p):
        y, x = p
        out = []
        for dy, dx in N8:
            q = (y + dy, x + dx)
            if q not in pts:
                continue
            if dy and dx and ((y + dy, x) in pts or (y, x + dx) in pts):
                continue        # diagonal shortcut of an existing 4-path
            out.append(q)
        return out

    adj = {p: nbrs(p) for p in pts}
    key = {p for p, n in adj.items() if len(n) != 2}
    G = nx.MultiGraph()
    seen_edges = set()
    for k in key:
        G.add_node(k)
        for q in adj[k]:
            if (k, q) in seen_edges:
                continue
            path = [k, q]; prev = k; cur = q
            while cur not in key:
                nxt = [n for n in adj[cur] if n != prev]
                if not nxt:
                    break
                prev, cur = cur, nxt[0]
                path.append(cur)
            seen_edges.add((path[-1], path[-2])); seen_edges.add((k, q))
            G.add_edge(k, path[-1], pts=np.array(path, float))
    # closed loops without any key point
    covered = set()
    for _, _, d in G.edges(data=True):
        covered.update(map(tuple, d['pts'].astype(int)))
    rest = pts - covered - key
    while rest:
        s = rest.pop()
        path = [s]; prev = None; cur = s
        while True:
            nxt = [n for n in adj[cur] if n != prev and (n in rest or (n == s and len(path) > 2))]
            if not nxt:
                break
            prev, cur = cur, nxt[0]
            path.append(cur)
            if cur == s:
                break
            rest.discard(cur)
        if len(path) > 3:
            G.add_edge(s, s, pts=np.array(path, float))
    return G


def edge_len(p):
    return float(np.sum(np.hypot(*np.diff(p, axis=0).T))) if len(p) > 1 else 0.0


def orient(d, u):
    p = d['pts']
    if np.allclose(p[0], node_xy(u)):
        return p
    return p[::-1]


def clean_graph(G, ppmm, spur_mm, min_comp_mm, merge_mm):
    # contract tiny edges between junctions (junction clusters)
    changed = True
    while changed:
        changed = False
        for u, v, k, d in list(G.edges(keys=True, data=True)):
            if u != v and edge_len(d['pts']) < merge_mm * ppmm and G.degree(u) > 2 and G.degree(v) > 2:
                G.remove_edge(u, v, k)
                for a, b, kk, dd in list(G.edges(v, keys=True, data=True)):
                    other = b if a == v else a
                    p = orient(dd, v)
                    newp = np.vstack([np.array(u, float)[None], p])
                    G.remove_edge(a, b, kk)
                    G.add_edge(u, u if other == v else other, pts=newp)
                G.remove_node(v)
                changed = True
                break
    # prune short spurs (repeat to catch new ones)
    for _ in range(3):
        rm = []
        for u, v, k, d in G.edges(keys=True, data=True):
            if u == v:
                continue
            if (G.degree(u) == 1) != (G.degree(v) == 1) and edge_len(d['pts']) < spur_mm * ppmm:
                rm.append((u, v, k))
        if not rm:
            break
        G.remove_edges_from(rm)
        G.remove_nodes_from([n for n in list(G.nodes) if G.degree(n) == 0])
        merge_deg2(G)
    # remove tiny components
    for comp in list(nx.connected_components(G)):
        L = sum(edge_len(d['pts']) for _, _, d in G.subgraph(comp).edges(data=True))
        if L < min_comp_mm * ppmm:
            G.remove_nodes_from(comp)
    merge_deg2(G)
    return G


def merge_deg2(G):
    for n in list(G.nodes):
        if n in G and G.degree(n) == 2:
            es = list(G.edges(n, keys=True, data=True))
            if len(es) != 2 or any(a == b for a, b, _, _ in es):
                continue
            (a1, b1, k1, d1), (a2, b2, k2, d2) = es
            o1 = b1 if a1 == n else a1
            o2 = b2 if a2 == n else a2
            p1 = orient(d1, o1); p2 = orient(d2, n)
            G.remove_edge(a1, b1, k1); G.remove_edge(a2, b2, k2)
            G.remove_node(n)
            G.add_edge(o1, o2, pts=np.vstack([p1, p2[1:]]))


# ----------------------------------------------------------------------------
# geometry helpers
# ----------------------------------------------------------------------------
def smooth(p, sigma):
    if len(p) < 5 or sigma <= 0:
        return p
    closed = np.allclose(p[0], p[-1])
    if closed:
        q = p[:-1]
        s = np.column_stack([ndi.gaussian_filter1d(q[:, i], sigma, mode='wrap') for i in range(2)])
        return np.vstack([s, s[:1]])
    s = np.column_stack([ndi.gaussian_filter1d(p[:, i], sigma, mode='nearest') for i in range(2)])
    # keep end points fixed, blend in smoothly
    n = len(p); w = np.clip(np.minimum(np.arange(n), np.arange(n)[::-1]) / (2 * sigma), 0, 1)[:, None]
    return p * (1 - w) + s * w


def chaikin(p, n):
    """corner cutting (Chaikin) n times; the end points stay, a closed line (first == last) stays closed"""
    p = np.asarray(p, float)
    for _ in range(n):
        if len(p) < 3:
            return p
        q = np.empty((2 * (len(p) - 1), 2))
        q[0::2] = 0.75 * p[:-1] + 0.25 * p[1:]
        q[1::2] = 0.25 * p[:-1] + 0.75 * p[1:]
        p = np.vstack([p[:1], q, p[-1:]])
    return p


def rdp(p, eps):
    if len(p) < 3:
        return p
    a, b = p[0], p[-1]
    ab = b - a; L = np.hypot(*ab)
    if L < 1e-9:
        d = np.hypot(*(p - a).T)
    else:
        d = np.abs(ab[0] * (p[:, 1] - a[1]) - ab[1] * (p[:, 0] - a[0])) / L
    i = int(np.argmax(d))
    if d[i] > eps:
        return np.vstack([rdp(p[:i + 1], eps)[:-1], rdp(p[i:], eps)])
    return np.vstack([a, b])


def catmull_rom(p, step=0.1):
    """centripetal Catmull-Rom curve through the points p (mm), sampled about every step mm; the
    curve passes through every point, so corners that the simplification kept stay corners"""
    p = np.asarray(p, float)
    if len(p) < 3:
        return p
    closed = np.allclose(p[0], p[-1])
    if closed:
        ext = np.vstack([p[-2], p, p[1]])
    else:
        ext = np.vstack([2 * p[0] - p[1], p, 2 * p[-1] - p[-2]])
    out = [p[0]]
    for i in range(1, len(ext) - 2):
        P0, P1, P2, P3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        t0 = 0.0
        t1 = t0 + max(np.hypot(*(P1 - P0)), 1e-6) ** 0.5
        t2 = t1 + max(np.hypot(*(P2 - P1)), 1e-6) ** 0.5
        t3 = t2 + max(np.hypot(*(P3 - P2)), 1e-6) ** 0.5
        n = max(2, int(math.ceil(np.hypot(*(P2 - P1)) / step)))
        for t in np.linspace(t1, t2, n + 1)[1:]:
            A1 = (t1 - t) / (t1 - t0) * P0 + (t - t0) / (t1 - t0) * P1
            A2 = (t2 - t) / (t2 - t1) * P1 + (t - t1) / (t2 - t1) * P2
            A3 = (t3 - t) / (t3 - t2) * P2 + (t - t2) / (t3 - t2) * P3
            B1 = (t2 - t) / (t2 - t0) * A1 + (t - t0) / (t2 - t0) * A2
            B2 = (t3 - t) / (t3 - t1) * A2 + (t - t1) / (t3 - t1) * A3
            out.append((t2 - t) / (t2 - t1) * B1 + (t - t1) / (t2 - t1) * B2)
    out[-1] = p[-1]
    return np.array(out)


def cumlen(p):
    return np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])


def interp(p, cl, s):
    x = np.interp(s, cl, p[:, 0]); y = np.interp(s, cl, p[:, 1])
    return np.column_stack([x, y])


def _chord_dev(seg, i, j):
    A, B = seg[i], seg[j]; AB = B - A; l = math.hypot(*AB)
    if j - i < 2 or l < 1e-9:
        return 0.0
    pp = seg[i + 1:j]
    return float((np.abs(AB[0] * (pp[:, 1] - A[1]) - AB[1] * (pp[:, 0] - A[0])) / l).max())


def _adaptive_breaks(seg, s0, Lmax, Lmin, tol):
    """indices into the dense polyline seg where needle points go: each stitch
    is as long as possible (<= Lmax) while the thread stays within tol of the
    line, so gentle curves keep long stitches and only tight bends get short
    ones (never shorter than Lmin). The last two stitches are evened out."""
    n = len(seg) - 1
    if n <= 0:
        return [0]
    br = [0]
    i = 0
    while i < n:
        hi = int(np.searchsorted(s0, s0[i] + Lmax + 1e-9, 'right')) - 1
        hi = min(max(hi, i + 1), n)
        lo = min(int(np.searchsorted(s0, s0[i] + Lmin - 1e-9, 'left')), hi)
        lo = max(lo, i + 1)
        if _chord_dev(seg, i, hi) <= tol:
            j = hi
        else:
            j = lo
            a, b = lo, hi            # largest j in [lo, hi] with dev <= tol
            while a <= b:
                m = (a + b) // 2
                if _chord_dev(seg, i, m) <= tol:
                    j = m; a = m + 1
                else:
                    b = m - 1
        br.append(j); i = j
    # even out a short last stitch with the one before it
    if len(br) >= 3:
        k0, k1, k2 = br[-3], br[-2], br[-1]
        if s0[k2] - s0[k1] < 0.6 * (s0[k1] - s0[k0]):
            mid = int(np.searchsorted(s0, (s0[k0] + s0[k2]) / 2))
            if k0 < mid < k2 and _chord_dev(seg, k0, mid) <= tol and _chord_dev(seg, mid, k2) <= tol:
                br[-2] = mid
    return br


def stitches_for(p, Lmax, Lmin, tol, corner_deg):
    """running-stitch points along polyline p (mm): equal stitches <= Lmax,
    shortened on curves so the thread deviates < tol from the line,
    a needle point exactly on every sharp corner."""
    cl = cumlen(p); L = cl[-1]
    if len(p) < 2 or L < 1e-6:
        return p
    # dense resample, detect corners by heading change over +-0.5 mm
    step = 0.1
    m = max(2, int(math.ceil(L / step)) + 1)
    sd = np.linspace(0, L, m)
    q = interp(p, cl, sd)
    w = max(1, int(round(0.5 / (L / (m - 1)))))
    cuts = [0]
    if m > 2 * w + 2:
        ang = np.zeros(m)
        for i in range(w, m - w - 1):
            a1 = math.atan2(q[i, 1] - q[i - w, 1], q[i, 0] - q[i - w, 0])
            a2 = math.atan2(q[i + w, 1] - q[i, 1], q[i + w, 0] - q[i, 0])
            ang[i] = abs((math.degrees(a2 - a1) + 180) % 360 - 180)
        for i in range(w, m - w - 1):
            if ang[i] > corner_deg and ang[i] == ang[max(0, i - w):i + w + 1].max() and sd[i] - sd[cuts[-1]] > 0.4:
                cuts.append(i)
    if sd[-1] - sd[cuts[-1]] < 0.4 and len(cuts) > 1:
        cuts.pop()
    cuts.append(m - 1)
    out = [p[0]]
    for a, b in zip(cuts[:-1], cuts[1:]):
        seg = q[a:b + 1]
        out.extend(seg[_adaptive_breaks(seg, sd[a:b + 1] - sd[a], Lmax, Lmin, tol)[1:]])
    out[-1] = p[-1]
    return np.array(out)


# ----------------------------------------------------------------------------
# 4. bridges between separate pieces
# ----------------------------------------------------------------------------
VISIBLE_BRIDGE = 3.0     # mm: shorter bridges hardly show; longer ones may become trims (bridge_cuts)

def split_edge_at(G, u, v, k, idx):
    d = G.edges[u, v, k]
    p = d['pts']
    # split node: a 3-tuple of numbers (the -1 tells it from pixel nodes (row, col)). No string
    # in the key: str hashes change with every Python start and would change set order -> route
    node = (-1.0, float(p[idx][0]), float(p[idx][1]))
    keep = dict(blob=d.get('blob'))
    for a_ in ('lw', 'piece'):
        if a_ in d:
            keep[a_] = d[a_]        # --line-weights: both halves keep the line's weight
    if u == v:      # loop: becomes two edges u -> node -> u
        if not np.allclose(p[0], node_xy(u)):
            p = p[::-1]; idx = len(p) - 1 - idx
        G.remove_edge(u, v, k)
        G.add_edge(u, node, pts=p[:idx + 1], **keep)
        G.add_edge(node, u, pts=p[idx:], **keep)
        return node
    if not np.allclose(p[0], node_xy(u)):
        p = p[::-1]; idx = len(p) - 1 - idx
    G.remove_edge(u, v, k)
    G.add_edge(u, node, pts=p[:idx + 1], **keep)
    G.add_edge(node, v, pts=p[idx:], **keep)
    return node


def node_xy(n):
    return np.array(n[-2:], float) if len(n) == 3 else np.array(n, float)


def add_bridges(G, max_mm, ppmm, cuts=0, cut_min=VISIBLE_BRIDGE, hide=None, cuts_with_hide=False):
    """join the pieces of G by the shortest straight bridges (minimum spanning tree), none
    longer than max_mm. cuts: leave out up to this many of the longest bridges over cut_min
    (each becomes a jump with trim instead of a visible straight line).
    hide(a, b): given, a bridge longer than cut_min is only made where hide finds a covered
    path for it (the thread follows that path); the others are left out (jump with trim),
    whatever cuts says. cuts_with_hide: with hide given, cuts still leave out the longest of
    the bridges that were made"""
    comps = list(nx.connected_components(G))
    if len(comps) < 2:
        return 0, comps
    cid = {}
    for i, c in enumerate(comps):
        for n in c:
            cid[n] = i
    # sample points of every edge
    P, ref = [], []
    for u, v, k, d in G.edges(keys=True, data=True):
        p = d['pts']
        for j in range(len(p)):
            P.append(p[j]); ref.append((u, v, k, j, cid[u]))
    P = np.array(P)
    lim = max_mm * ppmm
    cidx = np.array([r[4] for r in ref])
    groups = [np.nonzero(cidx == i)[0] for i in range(len(comps))]
    trees = [cKDTree(P[g]) for g in groups]
    best = {}
    for i in range(len(comps)):
        for j in range(i + 1, len(comps)):
            dd, ii = trees[i].query(P[groups[j]], distance_upper_bound=lim)
            m = int(np.argmin(dd))
            if np.isfinite(dd[m]):
                best[(i, j)] = (float(dd[m]), int(groups[i][ii[m]]), int(groups[j][m]))
    # Kruskal
    parent = list(range(len(comps)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]; x = parent[x]
        return x
    chosen = []
    paths = {}
    for key, (dist, a, b) in sorted(best.items(), key=lambda kv: kv[1][0]):
        ra, rb = find(key[0]), find(key[1])
        if ra != rb:
            if hide is not None and dist > cut_min * ppmm:
                path = hide(P[a] / ppmm, P[b] / ppmm)
                if path is None:
                    continue
                paths[(a, b)] = np.asarray(path, float) * ppmm
            parent[ra] = rb
            chosen.append((a, b))
    # pieces no bridge may join (none short enough, or no covered path): trims whatever the budget
    if hide is not None:
        G.graph['forced_trims'] = len({find(i) for i in range(len(comps))}) - 1
    if cuts > 0 and (hide is None or cuts_with_hide):
        long_ = sorted((i for i, (a, b) in enumerate(chosen) if np.hypot(*(P[a] - P[b])) > cut_min * ppmm),
                       key=lambda i: -np.hypot(*(P[chosen[i][0]] - P[chosen[i][1]])))[:cuts]
        chosen = [c for i, c in enumerate(chosen) if i not in set(long_)]
    # apply: find current edge containing each sample point (edges get split)
    nb = 0
    for a, b in chosen:
        na = locate_node(G, P[a]); nbn = locate_node(G, P[b])
        if na is None or nbn is None:
            continue
        pa, pb = node_xy(na), node_xy(nbn)
        mid = paths.get((a, b))
        mid = mid[1:-1] if mid is not None and len(mid) > 2 else np.zeros((0, 2))
        G.add_edge(na, nbn, pts=np.vstack([pa, mid, pb]), bridge=True)
        nb += 1
    return nb, list(nx.connected_components(G))


def locate_node(G, xy):
    nodes = list(G.nodes)
    if nodes:
        # the first node at xy, as np.allclose(node_xy(n), xy) would find it, for all nodes at once
        c = np.array([n[-2:] if len(n) == 3 else n for n in nodes], float)
        xy_ = np.asarray(xy, float)
        hit = np.flatnonzero((np.abs(c - xy_) <= 1e-8 + 1e-5 * np.abs(xy_)).all(1))
        if len(hit):
            return nodes[int(hit[0])]
    for u, v, k, d in list(G.edges(keys=True, data=True)):
        p = d['pts']
        m = np.where((np.abs(p - xy) < 1e-6).all(1))[0]
        if len(m):
            idx = int(m[0])
            if idx == 0:
                return u if np.allclose(node_xy(u), p[0]) else v
            if idx == len(p) - 1:
                return v if np.allclose(node_xy(v), p[-1]) else u
            return split_edge_at(G, u, v, k, idx)
    return None


# ----------------------------------------------------------------------------
# 5. Eulerian routing (Chinese postman, greedy matching)
# ----------------------------------------------------------------------------
def _dijkstra(W, s, targets, k):
    """k nearest targets of s by graph distance -> {t: (dist, path)}"""
    dist = {s: 0.0}; prev = {}; pq = [(0.0, 0, s)]; done = set(); found = {}; cnt = 1
    while pq and len(found) < k:
        dd, _, x = heapq.heappop(pq)
        if x in done:
            continue
        done.add(x)
        if x in targets and x != s:
            path = [x]
            while path[-1] != s:
                path.append(prev[path[-1]])
            found[x] = (dd, path)
        for y, e in W[x].items():
            nd = dd + e['weight']
            if nd < dist.get(y, 1e18):
                dist[y] = nd; prev[y] = x; cnt += 1; heapq.heappush(pq, (nd, cnt, y))
    return found


def match_odd(W, odd, k=12):
    """pair odd-degree nodes with (near) minimum total travel length.
    Exact min-weight matching on the k-nearest-neighbour graph; greedy fallback."""
    if not odd:
        return []
    near = {n: _dijkstra(W, n, odd, k) for n in odd}
    M = nx.Graph()
    for n, f in near.items():
        for t, (d, path) in f.items():
            if not M.has_edge(n, t) or M[n][t]['weight'] > d:
                M.add_edge(n, t, weight=d, path=path)
    mate = nx.min_weight_matching(M) if M.number_of_edges() else set()
    pairs = []; used = set()
    for a, b in mate:
        pairs.append((M[a][b]['weight'], M[a][b]['path'])); used |= {a, b}
    rest = [n for n in odd if n not in used]
    while len(rest) > 1:          # greedy fallback for leftovers
        s = rest.pop()
        f = _dijkstra(W, s, set(rest), 1)
        if not f:
            break
        t, (d, path) = next(iter(f.items()))
        rest.remove(t); pairs.append((d, path))
    return pairs


def eulerize(G, comp, passes=1):
    H = G.subgraph(comp).copy()
    if passes == 2:
        # redwork / bluework: every line is sewn exactly twice (there and back
        # in the same holes), so all lines look equally bold. Doubling every
        # edge makes every node even -> no extra travel is needed.
        for u, v, d in list(H.edges(data=True)):
            H.add_edge(u, v, **dict(d))
    elif 'lw_mask' in H.graph:
        # --line-weights: a main contour is sewn there and back in the same holes (two threads),
        # a fine detail line once: the contours stand out from the details
        for u, v, d in list(H.edges(data=True)):
            if d.get('lw') == 'medium' and not d.get('bridge'):
                H.add_edge(u, v, **dict(d, dup=True))
    W = nx.Graph()
    for u, v, d in H.edges(data=True):
        # --line-weights: the route goes back over a heavy (shadow) line or a main contour rather
        # than over a fine detail line, which a second pass would make as bold as a contour
        w = edge_len(d['pts']) * WEIGHT_DUP_COST.get(d.get('lw'), 1.0)
        if not W.has_edge(u, v) or W[u][v]['weight'] > w:
            W.add_edge(u, v, weight=w)
    odd = {n for n in H.nodes if H.degree(n) % 2}
    if 'lw_mask' in H.graph:
        _link_candidates(H, W, odd)
    pairs = match_odd(W, odd)
    # leave the most expensive pair open -> Euler path between its ends
    start_end = None
    if pairs:
        pairs.sort(key=lambda t: t[0])
        cost, path = pairs.pop()
        start_end = (path[0], path[-1])
    for _, path in pairs:
        for a, b in zip(path[:-1], path[1:]):
            if W[a][b].get('link'):
                # --line-weights: one short straight stitch instead of going back (_link_candidates)
                pa, pb = node_xy(a), node_xy(b)
                H.add_edge(a, b, pts=np.array([pa, pb]), spts=np.array([pa, pb]), bridge=True, link=True,
                           eid=-1 - H.number_of_edges(), free=(False, False))
                continue
            # duplicate the shortest parallel edge
            ks = min(H[a][b], key=lambda kk: edge_len(H[a][b][kk]['pts'])
                     * WEIGHT_DUP_COST.get(H[a][b][kk].get('lw'), 1.0))
            d = dict(H[a][b][ks]); d['dup'] = True
            H.add_edge(a, b, **d)
    return H, start_end


def _link_candidates(H, W, odd):
    """--line-weights: two odd nodes (free ends of fine strokes, T joins) closer than WEIGHT_LINK
    mm may be joined by one short straight stitch instead of the route going back along the lines
    between them. The stitch shows, so it costs WEIGHT_LINK_COST x its length; it is only offered
    off the ink (it crosses no drawn line) and where the lines between the two ends are at least
    WEIGHT_LOOP_MIN mm long, so it never closes a small shape that is not in the drawing (two
    strokes side by side joined at both ends, a V closed into a triangle)"""
    mask, ppmm = H.graph['lw_mask'], H.graph['lw_ppmm']
    nodes = sorted(odd, key=str)
    if len(nodes) < 2:
        return 0
    L = nx.Graph()
    for u, v, d in H.edges(data=True):
        w = edge_len(d['pts'])
        if not L.has_edge(u, v) or L[u][v]['weight'] > w:
            L.add_edge(u, v, weight=w)
    xy = np.array([node_xy(n) for n in nodes])
    n_c = 0
    for i, j in sorted(cKDTree(xy).query_pairs(WEIGHT_LINK)):
        a, b = nodes[i], nodes[j]
        dd = float(np.hypot(*(xy[i] - xy[j])))
        if dd < 0.3:
            continue
        ts = np.linspace(0, 1, max(3, int(dd * ppmm)) + 1)[1:-1]
        ts = ts[(ts * dd > 0.35) & ((1 - ts) * dd > 0.35)]       # away from the line ends
        if len(ts):
            q = xy[i] + ts[:, None] * (xy[j] - xy[i])
            r = np.clip(np.round(q[:, 1] * ppmm).astype(int), 0, mask.shape[0] - 1)
            c = np.clip(np.round(q[:, 0] * ppmm).astype(int), 0, mask.shape[1] - 1)
            if mask[r, c].any():
                continue
        try:
            gd = nx.shortest_path_length(L, a, b, weight='weight')
        except nx.NetworkXNoPath:
            gd = np.inf
        if gd < WEIGHT_LOOP_MIN:
            continue
        w = dd * WEIGHT_LINK_COST
        if not W.has_edge(a, b) or W[a][b]['weight'] > w:
            W.add_edge(a, b, weight=w, link=True)
            n_c += 1
    return n_c


def _dir_from(p, at_start, dist=0.8):
    """unit direction of polyline p leaving its start (or arriving at its end)"""
    q = p if at_start else p[::-1]
    a = q[0]
    for b in q[1:]:
        if math.hypot(*(b - a)) >= dist:
            break
    d = (b - a) if at_start else (a - b)
    n = math.hypot(*d)
    return d / n if n > 1e-9 else None


def hierholzer_local(H, s):
    """Hierholzer Euler path/circuit; at each node the straightest unused
    continuation is taken, so lines are sewn in long smooth strokes."""
    adj = {n: {} for n in H.nodes}
    for u, v, k in H.edges(keys=True):
        adj[u][(u, v, k)] = v
        if u != v:
            adj[v][(v, u, k)] = u
    def edge_pts(u, v, k):
        p = H.edges[u, v, k]['spts']
        return p if np.allclose(p[0], node_xy(u)) else p[::-1]
    stack = [(s, None, None)]       # (node, edge used to get here, heading)
    out = []
    while stack:
        cur, e, hd = stack[-1]
        if adj[cur]:
            best = None
            for (u, v, k) in sorted(adj[cur], key=lambda t: (t[2], str(t[1]))):
                d = _dir_from(edge_pts(u, v, k), True)
                sc = 0.0 if hd is None or d is None else -float(hd @ d)
                if best is None or sc < best[0]:
                    best = (sc, u, v, k)
            _, u, v, k = best
            adj[u].pop((u, v, k), None); adj[v].pop((v, u, k), None)
            stack.append((v, (u, v, k), _dir_from(edge_pts(u, v, k), False)))
        else:
            stack.pop()
            if e is not None:
                out.append(e)
    out.reverse()
    return out


def dfs_double(H, s):
    """Euler circuit for --passes 2 (every edge present twice, same eid):
    depth-first walk that sews each line out and comes straight back along
    it only after everything beyond it is done. An area is therefore always
    finished before the needle leaves it, like hand redwork. At each node the
    branches are taken in a fixed sweep (sharpest right turn first)."""
    adj = {n: {} for n in H.nodes}
    for u, v, k in H.edges(keys=True):
        adj[u][(u, v, k)] = v
        if u != v:
            adj[v][(v, u, k)] = u
    def edge_pts(u, v, k):
        p = H.edges[u, v, k]['spts']
        return p if np.allclose(p[0], node_xy(u)) else p[::-1]
    def remove(e):
        u, v, k = e
        adj[u].pop((u, v, k), None); adj[v].pop((v, u, k), None)
    def twin(e):
        u, v, k = e
        eid = H.edges[u, v, k].get('eid')
        for (a, b, kk) in sorted(adj[v], key=lambda t: (t[2], str(t[1]))):
            if b == u and H.edges[a, b, kk].get('eid') == eid:
                return (a, b, kk)
        return None
    def turn(hd, e):
        d = _dir_from(edge_pts(*e), True)
        if hd is None or d is None:
            return 0.0
        return math.atan2(hd[0] * d[1] - hd[1] * d[0], float(hd @ d))   # signed, + = right (y down)
    visited = {s}
    out = []
    stack = [(s, None, None)]           # (node, edge to return by, heading on arrival)
    while stack:
        cur, back, hd = stack[-1]
        if adj[cur]:
            e = max(sorted(adj[cur], key=lambda t: (t[2], str(t[1]))), key=lambda t: turn(hd, t))
            remove(e)
            u, v, k = e
            out.append(e)
            tw = twin(e)
            if tw is None:              # single copy: just continue from v
                visited.add(v)
                stack.append((v, None, _dir_from(edge_pts(*e), False)))
                continue
            if v in visited:            # loop or line to a sewn node: there and back
                remove(tw); out.append(tw)
                continue
            remove(tw)
            visited.add(v)
            stack.append((v, tw, _dir_from(edge_pts(*e), False)))
        else:
            stack.pop()
            if back is not None:
                out.append(back)
    return out


def route(G, comps, start_xy, passes=1):
    """order components (nearest first) and produce list of polylines,
    each polyline = one continuous jump-free run."""
    runs = []
    todo = [eulerize(G, c, passes) for c in comps]
    cur = np.array(start_xy, float)
    while todo:
        best = None
        for i, (H, se) in enumerate(todo):
            cands = list(se) if se else list(H.nodes)
            for n in cands:
                dd = np.hypot(*(node_xy(n) - cur))
                if best is None or dd < best[0]:
                    best = (dd, i, n)
        _, i, s = best
        H, se = todo.pop(i)
        if H.number_of_edges() == 0:
            continue
        # deterministic, local edge order (networkx's order depends on the
        # Python hash seed, so the same SVG could give slightly different routes)
        circuit = dfs_double(H, s) if passes == 2 else hierholzer_local(H, s)
        segs = []
        for u, v, k in circuit:
            d = H.edges[u, v, k]
            p = d['spts']
            if not np.allclose(p[0], node_xy(u)):
                p = p[::-1]
            rev = not np.allclose(d['spts'][0], node_xy(u))
            f0, f1 = d.get('free', (False, False))
            if rev:
                f0, f1 = f1, f0
            segs.append(dict(p=p, dup=d.get('dup', False), bridge=d.get('bridge', False),
                             blob=d.get('blob'), eid=d.get('eid'), free0=f0, free1=f1, lw=d.get('lw'), link=d.get('link', False)))
        runs.append(segs)
        last = segs[-1]['p'][-1]
        cur = last
    return runs


# ----------------------------------------------------------------------------
# 6/7. stitches + pattern
# ----------------------------------------------------------------------------
def merge_short(pts, kinds, min_len, max_len, tol):
    """remove needle points that make a stitch shorter than min_len, when the
    point lies (almost) on the line between its neighbours and the merged
    stitch stays <= max_len. Points that are exact reversals (double run
    turnarounds) and corners are kept."""
    pts = [np.asarray(p) for p in pts]; kinds = list(kinds)
    changed = True
    while changed:
        changed = False
        i = 1
        while i < len(pts) - 1:
            a, b, c = pts[i - 1], pts[i], pts[i + 1]
            l1 = math.hypot(*(b - a)); l2 = math.hypot(*(c - b)); lac = math.hypot(*(c - a))
            if min(l1, l2) < min_len and lac <= max_len:
                dev = abs((c - a)[0] * (b - a)[1] - (c - a)[1] * (b - a)[0]) / lac if lac > 1e-9 else 99
                if dev <= tol and lac > 0.6 * (l1 + l2):
                    del pts[i]; kinds[i - 1] = kinds[i - 1] if kinds[i - 1] != 'run' else kinds[i]; del kinds[i]
                    changed = True
                    continue
            if l1 < 0.25:          # tiny stitch: just drop the point
                if i < len(pts) - 1 and math.hypot(*(c - a)) <= max_len + 0.5:
                    del pts[i]; del kinds[i - 1]; changed = True; continue
            i += 1
    return np.array(pts), kinds


LINE_CURVE_SMOOTH = 0.3     # mm: --line-curve smoothing (Gaussian) before the curve fit


def build(args, g=None):
    """the outlines layer as one colour of running stitch (or --line style): pat, stitch_pts, stats, mask.
    g: build_graph(args) when already made (sewing changes it: give a copy)"""
    if g is None:
        g = build_graph(args)
    if getattr(args, 'line', 'run') == 'taper' and not hasattr(args, 'bridge_cuts'):
        # a straight running-stitch bridge shows beside fine satin: the trim budget
        # goes to the longest ones instead
        args = argparse.Namespace(**vars(args))
        args.bridge_cuts = int(getattr(args, 'max_trims', 10) or 0)
    return sew_graph(args, g, g['G'])


def build_graph(args):
    """the lines of the outlines layer as a graph in mm (smoothed edges), with the raster it came
    from: dict(G, mask, skel, labels, n_labels, w_mm, h_mm, ppmm)"""
    ppmm = args.ppmm
    mask, w_mm, h_mm = raster.rasterize(args.input, args.layer, args.size, ppmm, getattr(args, 'bbox', None))
    blob_w = args.blob_width
    if getattr(args, 'line', 'run') == 'taper':
        # filigree satin follows the drawn line: bold lines get a centre line
        # too; only real spots stay blobs (filled, see sew_graph)
        # a satin column, not a centre line tangle: ink much thicker than the
        # usual line of the drawing is a spot (and is filled)
        dt = ndi.distance_transform_edt(mask) / ppmm
        sk = skeletonize(mask)
        med = float(np.median(2 * dt[sk])) if sk.any() else 0.5
        blob_w = min(max(blob_w, 2.2 * med), styles.TAPER_BLOB)
    bold = False
    if getattr(args, 'line', 'run') == 'letter':
        # lettering satin follows every stroke of the letters (centre line, true width). A bold
        # font's strokes are too wide for satin columns round its tight curves: the letters are
        # filled (satin or tatami by width) inside a running-stitch edge instead
        dt = ndi.distance_transform_edt(mask) / ppmm
        sk = skeletonize(mask)
        med = float(np.median(2 * dt[sk])) if sk.any() else 0.5
        bold = med > styles.LETTER_BOLD
        if bold:
            blob_w = 0.9
    dots = 2.5 * max(1.0, med) if getattr(args, 'line', 'run') == 'letter' and not bold else 0.0
    skel, loops, labels, n_labels = centerline(mask, ppmm, blob_w, args.speck, dots_mm=dots)
    G = skeleton_graph(skel)
    for c, lab in loops:
        n0 = tuple(c[0])
        G.add_edge(n0, n0, pts=c, blob=lab)
    G = clean_graph(G, ppmm, args.spur, args.min_piece, 0.3)
    # pixel -> mm (y down is fine for embroidery: PES uses y down too)
    for u, v, k, d in G.edges(keys=True, data=True):
        pass
    # relabel nodes into mm coordinates (x, y)
    mapping = {n: (n[1] / ppmm, n[0] / ppmm) for n in G.nodes}
    G2 = nx.MultiGraph()
    for n in G.nodes:
        G2.add_node(mapping[n])
    for u, v, d in G.edges(data=True):
        p = d['pts'][:, ::-1] / ppmm
        pu = np.array(mapping[u])
        if np.hypot(*(p[0] - pu)) > np.hypot(*(p[-1] - pu)):
            p = p[::-1]
        p[0] = mapping[u]; p[-1] = mapping[v]
        G2.add_edge(mapping[u], mapping[v], pts=p, blob=d.get('blob'))
    G = G2
    # smooth + simplify edges (in mm)
    if getattr(args, 'line_curve', False):
        # close to the drawing: only the pixel steps smoothed out (0.3 mm), simplified, then a smooth
        # curve through the points that stays on them (tight bends and leaf tips kept)
        tol = max(0.02, float(getattr(args, 'simplify', 0.04) or 0.0))
        for u, v, k, d in G.edges(keys=True, data=True):
            p = smooth(d['pts'], LINE_CURVE_SMOOTH * ppmm)
            p[0] = d['pts'][0]; p[-1] = d['pts'][-1]
            q = catmull_rom(rdp(p, tol))
            q[0] = d['pts'][0]; q[-1] = d['pts'][-1]
            d['pts'] = q
        if getattr(args, 'line_weights', False):
            assign_weights(G, mask, ppmm)
        return dict(G=G, mask=mask, skel=skel, labels=labels, n_labels=n_labels, w_mm=w_mm, h_mm=h_mm, ppmm=ppmm,
                    letter_bold=bold)
    for u, v, k, d in G.edges(keys=True, data=True):
        p = smooth(d['pts'], args.smooth * ppmm / 10)
        p[0] = d['pts'][0]; p[-1] = d['pts'][-1]
        tol = max(0.0, float(getattr(args, 'simplify', 0.04) or 0.0))
        d['pts'] = rdp(p, tol)
        if tol > 0.1:
            # a coarse Douglas-Peucker leaves long straight sides on big curves: round the corners off
            # again (Chaikin), the line moves less than the tolerance and stays free of tiny wiggles
            d['pts'] = chaikin(d['pts'], 2)
    if getattr(args, 'line_weights', False):
        assign_weights(G, mask, ppmm)
    return dict(G=G, mask=mask, skel=skel, labels=labels, n_labels=n_labels, w_mm=w_mm, h_mm=h_mm, ppmm=ppmm,
                letter_bold=bold)


def sew_graph(args, g, G, thread=(0, 0, 0), name='Black', hide=None, start_xy=None):
    """route and stitch the lines of G (the whole graph of build_graph(), or a part of it) in one
    thread: pat, stitch_pts, stats, mask. G is changed (bridges are added).
    hide: see add_bridges (long bridges only where covered); start_xy: start near this point (mm)"""
    ppmm, mask, skel, labels, n_labels = g['ppmm'], g['mask'], g['skel'], g['labels'], g['n_labels']
    w_mm, h_mm = g['w_mm'], g['h_mm']
    if g.get('letter_bold') and getattr(args, 'line', 'run') == 'letter':
        args = argparse.Namespace(**vars(args))      # bold letters: filled, see build_graph
        args.line = 'run'
        if args.fill == 'none':
            args.fill = 'auto'
    n_pieces0 = nx.number_connected_components(G)
    nbr, comps = add_bridges(G, args.bridge, 1.0, getattr(args, 'bridge_cuts', 0),
                             cut_min=getattr(args, 'bridge_cut_min', VISIBLE_BRIDGE), hide=hide,
                             cuts_with_hide=getattr(args, 'bridge_cuts_with_hide', False))
    # running-stitch points per edge (shared by every pass -> same holes)
    for u, v, k, d in G.edges(keys=True, data=True):
        d['spts'] = stitches_for(d['pts'], args.stitch, args.min_stitch, args.tol, 40)
    for i, (u, v, k, d) in enumerate(G.edges(keys=True, data=True)):
        d['eid'] = i
        a = u if np.allclose(d['spts'][0], node_xy(u)) else v
        b = v if a == u else u
        d['free'] = (G.degree(a) == 1, G.degree(b) == 1)
    cx, cy = w_mm / 2 + 1.0, h_mm / 2 + 1.0
    runs = route(G, comps, (cx, cy) if start_xy is None else start_xy, getattr(args, 'passes', 1))

    pat = pe.EmbPattern()
    tcol = (int(thread[0]) << 16) | (int(thread[1]) << 8) | int(thread[2])
    pat.add_thread({'color': tcol, 'name': name})
    U = 10.0  # mm -> 0.1 mm units
    stats = dict(total_mm=0.0, double_mm=0.0, bridge_mm=0.0, jumps=0, trims=0)
    if getattr(args, 'line_weights', False):
        stats.update(weight_mm={}, weight_dup_mm={})
    stitch_pts = []   # for preview: (x, y, kind)
    prev_end = None; prev_pts = None
    line_style = getattr(args, 'line', 'run')
    fill_on = args.fill != 'none' or line_style in ('taper', 'letter')   # dots of letters: satin
    fill_mode = args.fill if args.fill != 'none' else 'auto'   # taper: solid spots get a satin/tatami fill
    pearl_max = 0.0 if fill_on else getattr(args, 'pearl', 0.0)
    regions = fills.mask_regions(labels, n_labels, ppmm) if (fill_on or pearl_max > 0) else {}
    pearled = set()
    pearls = {lab for lab, pg in regions.items() if styles.pearl_ok(pg, pearl_max)} if pearl_max > 0 else set()
    filled = set()
    width_at, wscale = None, 1.0
    if line_style in ('satin-var', 'filigree', 'taper', 'letter'):
        dt = ndi.distance_transform_edt(mask) / ppmm          # half thickness, mm
        dtm = ndi.maximum_filter(dt, size=3)
        sk = skel if skel.any() else mask
        med = float(np.median(2 * dtm[sk])) or 0.3
        wscale = args.line_width * (styles.FILIGREE_SCALE if line_style == 'filigree' else 1.0) / med
        if line_style == 'taper':
            wscale = 1.0 / med     # relative thickness: the median line is 1
        if line_style == 'letter':
            wscale = 1.0           # the true thickness (lettering)

        def width_at(x, y):
            r = min(max(int(round(y * ppmm)), 0), dtm.shape[0] - 1)
            c = min(max(int(round(x * ppmm)), 0), dtm.shape[1] - 1)
            return 2 * dtm[r, c]
    for ri, segs in enumerate(runs):
        chunks = []          # [(points, kinds, keep_as_is)]
        last_pass = {sg['eid']: i for i, sg in enumerate(segs)}
        pts = [segs[0]['p'][0]]; kinds = []
        for si, sg in enumerate(segs):
            p, dup, br, blob = sg['p'], sg['dup'], sg['bridge'], sg['blob']
            if fill_on and blob in regions and blob not in filled:
                filled.add(blob)
                fp, fk = fills.region_fill(regions[blob], p[0], mode=fill_mode, satin_max=args.satin_max,
                                           density=args.density, tatami_stitch=args.tatami_stitch,
                                           pull_comp=args.pull_comp, underlay=not args.no_underlay,
                                           pattern_spacing=args.pattern_spacing,
                                           applique_min=args.applique_min)
                if fp:
                    stats['fill_' + fk] = stats.get('fill_' + fk, 0) + 1
                    chunks.append((np.array(pts), kinds, False))
                    chunks.append((np.array([q[:2] for q in fp]), [q[2] for q in fp], True))
                    pts = [np.asarray(p[0], float)]; kinds = []
            if blob in pearls:
                # small dot: a star-stitch pearl the first time the route reaches
                # it; every pass along the dot's outline becomes a straight stitch
                # through the dot instead, so the route itself is unchanged
                seq = []
                if blob not in pearled:
                    pearled.add(blob)
                    seq = styles.pearl(regions[blob], p[0])
                    stats['pearls'] = stats.get('pearls', 0) + 1
                if np.hypot(*(p[-1] - p[0])) > 0.05:
                    seq.append(np.asarray(p[-1], float))
                if seq:
                    chunks.append((np.array(pts), kinds, False))
                    chunks.append((np.array(seq), ['deco'] * len(seq), True))
                    pts = [np.asarray(p[-1], float)]; kinds = []
                continue
            L = edge_len(p)
            stats['total_mm'] += L
            if dup: stats['double_mm'] += L
            if br: stats['bridge_mm'] += L
            # outlines of solid spots keep running stitch (or bean stitch): a wide
            # decorative column around a 2 mm spot would bury it; use --fill for spots
            style = line_style if blob is None or line_style == 'triple' else 'run'
            if sg.get('lw') == 'heavy' and line_style == 'run' and not br:
                style = 'triple'     # --line-weights: shadow lines in bean stitch (3 passes)
            if sg.get('lw') and not br:
                stats['weight_mm'][sg['lw']] = stats['weight_mm'].get(sg['lw'], 0.0) + (0 if dup else edge_len(p))
                if dup:
                    stats['weight_dup_mm'][sg['lw']] = stats['weight_dup_mm'].get(sg['lw'], 0.0) + edge_len(p)
            if style != 'run' and not br and last_pass.get(sg['eid']) == si:
                # decorate the last pass over this line; earlier passes are plain
                # running stitch underneath it (they act as underlay)
                dp = styles.decorate(p, style, width=args.line_width, step=args.deco_step,
                                     width_at=width_at, width_scale=wscale,
                                     free0=sg['free0'], free1=sg['free1'],
                                     tip_pearl_d=getattr(args, 'tip_pearls', 0.0) or 0.0)
                chunks.append((np.array(pts), kinds, False))
                chunks.append((np.array(dp), ['deco'] * len(dp), True))
                pts = [np.asarray(p[-1], float)]; kinds = []
                continue
            for q in p[1:]:
                pts.append(q); kinds.append('bridge' if br else ('dup' if dup else 'run'))
        chunks.append((np.array(pts), kinds, False))
        allp = [chunks[0][0][0]]; allk = []
        for cp, ck, is_fill in chunks:
            if len(cp) == 0:
                continue
            if not is_fill and len(cp) > 1:
                cp, ck = merge_short(cp, ck, args.min_drop, args.stitch, args.tol + 0.05)
                cp, ck = cp[1:], list(ck)
            elif not is_fill:
                continue
            allp.extend(cp); allk.extend(ck)
        pts = np.array(allp); kinds = allk
        if prev_end is not None:
            for q in pesio.lock(prev_pts, False):
                pat.add_stitch_absolute(pe.STITCH, (q[0] - cx) * U, (q[1] - cy) * U)
            pat.add_command(pe.TRIM)
            pat.add_stitch_absolute(pe.JUMP, (pts[0][0] - cx) * U, (pts[0][1] - cy) * U)
            stats['jumps'] += 1; stats['trims'] += 1
            stitch_pts.append((pts[0][0], pts[0][1], 'jump'))
        pat.add_stitch_absolute(pe.STITCH, (pts[0][0] - cx) * U, (pts[0][1] - cy) * U)
        stitch_pts.append((pts[0][0], pts[0][1], 'start'))
        for q in pesio.lock(pts, True):
            pat.add_stitch_absolute(pe.STITCH, (q[0] - cx) * U, (q[1] - cy) * U)
        for q, kd in zip(pts[1:], kinds):
            if kd == 'stop':      # applique: machine stops (colour change) here
                pat.add_command(pe.COLOR_CHANGE)
                stats['stops'] = stats.get('stops', 0) + 1
                pat.add_thread({'color': tcol, 'name': '%s (after stop %d)' % (name, stats['stops'])})
                stitch_pts.append((q[0], q[1], 'stop'))
                continue
            pat.add_stitch_absolute(pe.STITCH, (q[0] - cx) * U, (q[1] - cy) * U)
            stitch_pts.append((q[0], q[1], kd))
        prev_end = pts[-1]; prev_pts = pts
    if prev_pts is None:
        raise SystemExit('nothing to embroider in the outlines layer')
    for q in pesio.lock(prev_pts, False):
        pat.add_stitch_absolute(pe.STITCH, (q[0] - cx) * U, (q[1] - cy) * U)
    pat.add_command(pe.TRIM)
    pat.add_command(pe.END)
    n_links = sum(1 for segs in runs for sg in segs if sg.get('link'))
    if n_links:
        stats['links'] = n_links
    stats.update(pieces_before_bridges=n_pieces0, bridges=nbr, runs=len(runs),
                 width_mm=w_mm, height_mm=h_mm)
    if 'forced_trims' in G.graph:
        stats['forced_trims'] = G.graph['forced_trims']
    return pat, stitch_pts, stats, mask


# Longest stitch any machine is given. The PES format itself allows 204.7 mm, but
# machine heads move at most 12.1 mm (ternary-coded, Tajima) or 12.7 mm (binary,
# Barudan) per stitch (Wilcom, "Stitch & jump length settings"). Brother does not
# publish a figure, so the smaller one is used: the writer splits any longer stitch.
# The modes themselves stay far below it (running stitch <= 3 mm, crewel <= 5.5 mm,
# satin columns are split by their own code), so this is only a safety net.
def preview(stitch_pts, mask, ppmm, path, title=''):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    fig, axs = plt.subplots(1, 2, figsize=(20, 10.6), dpi=110)
    h, w = mask.shape
    ext = [0, w / ppmm, h / ppmm, 0]
    for ax in axs:
        ax.set_xlim(0, w / ppmm); ax.set_ylim(h / ppmm, 0); ax.set_aspect('equal')
        ax.set_xticks([]); ax.set_yticks([])
    # left: realistic thread look (0.4 mm thread, needle holes)
    import cv2
    R = 16  # px per mm
    canvas = np.full((int(h / ppmm * R) + 1, int(w / ppmm * R) + 1, 3), 250, np.uint8)
    for i in range(1, len(stitch_pts)):
        x0, y0, _ = stitch_pts[i - 1]; x1, y1, k = stitch_pts[i]
        if k == 'jump':
            continue
        cv2.line(canvas, (int(x0 * R * 16), int(y0 * R * 16)), (int(x1 * R * 16), int(y1 * R * 16)),
                 (25, 25, 25), max(1, int(round(0.4 * R))), cv2.LINE_AA, shift=4)
    axs[0].imshow(canvas, extent=ext)
    axs[0].set_title('Embroidery view (black thread)')
    # right: route diagram
    axs[1].imshow(mask, cmap='Greys', alpha=0.18, extent=ext)
    cmap = plt.get_cmap('turbo')
    n = len(stitch_pts)
    S, C, LW = [], [], []
    J = []
    for i in range(1, n):
        x0, y0, _ = stitch_pts[i - 1]; x1, y1, k = stitch_pts[i]
        if k == 'jump':
            J.append([(x0, y0), (x1, y1)]); continue
        if k == 'stop':
            continue
        S.append([(x0, y0), (x1, y1)])
        if k == 'dup':
            C.append((0.85, 0.1, 0.6, 1)); LW.append(2.2)
        elif k == 'bridge':
            C.append((0.0, 0.7, 0.0, 1)); LW.append(2.6)
        elif k in ('satin', 'tatami', 'deco', 'fill'):
            C.append((0.25, 0.25, 0.3, 1)); LW.append(0.4)
        elif k == 'underlay':
            C.append((0.6, 0.75, 1.0, 1)); LW.append(0.4)
        elif k == 'travel':
            C.append((1.0, 0.55, 0.0, 1)); LW.append(0.6)
        elif k == 'applique':
            C.append((0.1, 0.6, 0.3, 1)); LW.append(1.2)

        else:
            C.append(cmap(0.1 + 0.8 * i / n)); LW.append(0.9)
    axs[1].add_collection(LineCollection(S, colors=C, linewidths=LW))
    if J:
        axs[1].add_collection(LineCollection(J, colors='red', linewidths=1.2, linestyles='dashed'))
    sx = [p for p in stitch_pts if p[2] == 'start']
    axs[1].scatter([p[0] for p in sx], [p[1] for p in sx], c='red', s=30, zorder=5)
    axs[1].set_title('Route: colour = order, pink = double pass, green = bridge, red = jump')
    fig.suptitle(title)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
