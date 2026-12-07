#!/usr/bin/env python3
"""
svg2pes.py - convert the "outlines" layer of a line-art SVG into a
machine-embroidery PES file using running stitch only, with a route that
minimises jumps/trims (travel goes along already-stitched lines).

Pipeline
  1. Render only the outlines layer to a bitmap, scaled to the hoop.
  2. Thin lines -> centre line (skeleton).  Solid blobs wider than
     --blob-width are hollowed so that only their outline is stitched.
  3. Skeleton -> graph (junctions / ends = nodes, line pieces = edges);
     remove skeleton spurs and specks shorter than the limits.
  4. Join separate pieces with short stitched bridges (<= --bridge mm),
     choosing the shortest connections (minimum spanning tree).
  5. Each connected piece is made traversable in one go (Chinese postman):
     the cheapest set of lines is sewn twice (double run) so the whole
     piece can be stitched as one Eulerian path without jumps.
  6. Lines are smoothed, turned into running stitches 1..2.5 mm long with
     a stitch on every sharp corner; repeated passes use the same holes.
  7. Lock stitches at start/end (and around any unavoidable jump), PES out.

Usage
  python svg2pes.py input.svg [output.pes] [--size 95] [--bridge 1.5] ...
Requires: pip install pyembroidery scikit-image opencv-python-headless
          networkx svgelements scipy numpy matplotlib
"""
import argparse, math, io, heapq, os, threading
from collections import defaultdict
import numpy as np
from PIL import Image
from scipy import ndimage as ndi
from scipy.spatial import cKDTree
from skimage.morphology import skeletonize, disk
from skimage import morphology as _morph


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
import networkx as nx
import pyembroidery as pe
import fills
import layers
import styles
import threads


# ----------------------------------------------------------------------------
# 1. read the outlines layer and rasterise it (pure Python, no cairo needed)
# ----------------------------------------------------------------------------
def _local(tag):
    return tag.rsplit('}', 1)[-1] if isinstance(tag, str) else ''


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
        if _local(el.tag) == 'g' and el.get('id') == layer:
            inside = True
        if inside and _local(el.tag) == 'path' and el.get('d'):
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
# the site uses it to turn an area drawn on the preview into SVG units (areas.py)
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


# ----------------------------------------------------------------------------
# 2. centre lines
# ----------------------------------------------------------------------------
def centerline(mask, ppmm, blob_w_mm, speck_mm, thread_mm=0.4):
    """returns skeleton of the thin lines + outline contours of solid blobs"""
    import cv2
    mask = remove_small_holes(mask, max_size=int((0.35 * ppmm) ** 2))
    mask = remove_small_objects(mask, max_size=int((speck_mm * ppmm) ** 2))
    r = max(1, int(round(blob_w_mm * ppmm / 2)))
    thick = ndi.binary_opening(mask, structure=disk(r))
    thick = remove_small_objects(thick, max_size=int((blob_w_mm * ppmm) ** 2))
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
    hd = np.arctan2(*(np.roll(q, -1, 0) - q)[:-1].T[::-1])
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
def split_edge_at(G, u, v, k, idx):
    d = G.edges[u, v, k]
    p = d['pts']
    node = ('s', float(p[idx][0]), float(p[idx][1]))
    blob = d.get('blob')
    if u == v:      # loop: becomes two edges u -> node -> u
        if not np.allclose(p[0], node_xy(u)):
            p = p[::-1]; idx = len(p) - 1 - idx
        G.remove_edge(u, v, k)
        G.add_edge(u, node, pts=p[:idx + 1], blob=blob)
        G.add_edge(node, u, pts=p[idx:], blob=blob)
        return node
    if not np.allclose(p[0], node_xy(u)):
        p = p[::-1]; idx = len(p) - 1 - idx
    G.remove_edge(u, v, k)
    G.add_edge(u, node, pts=p[:idx + 1], blob=blob)
    G.add_edge(node, v, pts=p[idx:], blob=blob)
    return node


def node_xy(n):
    return np.array(n[-2:], float) if len(n) == 3 else np.array(n, float)


def add_bridges(G, max_mm, ppmm):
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
    for key, (dist, a, b) in sorted(best.items(), key=lambda kv: kv[1][0]):
        ra, rb = find(key[0]), find(key[1])
        if ra != rb:
            parent[ra] = rb
            chosen.append((a, b))
    # apply: find current edge containing each sample point (edges get split)
    nb = 0
    for a, b in chosen:
        na = locate_node(G, P[a]); nbn = locate_node(G, P[b])
        if na is None or nbn is None:
            continue
        pa, pb = node_xy(na), node_xy(nbn)
        G.add_edge(na, nbn, pts=np.vstack([pa, pb]), bridge=True)
        nb += 1
    return nb, list(nx.connected_components(G))


def locate_node(G, xy):
    for n in G.nodes:
        if np.allclose(node_xy(n), xy):
            return n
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
    W = nx.Graph()
    for u, v, d in H.edges(data=True):
        w = edge_len(d['pts'])
        if not W.has_edge(u, v) or W[u][v]['weight'] > w:
            W.add_edge(u, v, weight=w)
    odd = {n for n in H.nodes if H.degree(n) % 2}
    pairs = match_odd(W, odd)
    # leave the most expensive pair open -> Euler path between its ends
    start_end = None
    if pairs:
        pairs.sort(key=lambda t: t[0])
        cost, path = pairs.pop()
        start_end = (path[0], path[-1])
    for _, path in pairs:
        for a, b in zip(path[:-1], path[1:]):
            # duplicate the shortest parallel edge
            ks = min(H[a][b], key=lambda kk: edge_len(H[a][b][kk]['pts']))
            d = dict(H[a][b][ks]); d['dup'] = True
            H.add_edge(a, b, **d)
    return H, start_end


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
                             blob=d.get('blob'), eid=d.get('eid'), free0=f0, free1=f1))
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


def lock(points, at_start, n=2, l=0.7):
    """small back-and-forth tie stitches along the first/last segment"""
    if len(points) < 2:
        return []
    if at_start:
        a, b = points[0], points[1]
    else:
        a, b = points[-1], points[-2]
    d = b - a; L = np.hypot(*d)
    if L < 1e-6:
        return []
    u = d / L * min(l, L * 0.9)
    seq = []
    for _ in range(n):
        seq += [a + u, a]
    return seq


def build(args):
    ppmm = args.ppmm
    mask, w_mm, h_mm = rasterize(args.input, args.layer, args.size, ppmm, getattr(args, 'bbox', None))
    skel, loops, labels, n_labels = centerline(mask, ppmm, args.blob_width, args.speck)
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
    for u, v, k, d in G.edges(keys=True, data=True):
        p = smooth(d['pts'], args.smooth * ppmm / 10)
        p[0] = d['pts'][0]; p[-1] = d['pts'][-1]
        d['pts'] = rdp(p, 0.04)
    n_pieces0 = nx.number_connected_components(G)
    nbr, comps = add_bridges(G, args.bridge, 1.0)
    # running-stitch points per edge (shared by every pass -> same holes)
    for u, v, k, d in G.edges(keys=True, data=True):
        d['spts'] = stitches_for(d['pts'], args.stitch, args.min_stitch, args.tol, 40)
    for i, (u, v, k, d) in enumerate(G.edges(keys=True, data=True)):
        d['eid'] = i
        a = u if np.allclose(d['spts'][0], node_xy(u)) else v
        b = v if a == u else u
        d['free'] = (G.degree(a) == 1, G.degree(b) == 1)
    cx, cy = w_mm / 2 + 1.0, h_mm / 2 + 1.0
    runs = route(G, comps, (cx, cy), getattr(args, 'passes', 1))

    pat = pe.EmbPattern()
    pat.add_thread({'color': 0x000000, 'name': 'Black'})
    U = 10.0  # mm -> 0.1 mm units
    stats = dict(total_mm=0.0, double_mm=0.0, bridge_mm=0.0, jumps=0, trims=0)
    stitch_pts = []   # for preview: (x, y, kind)
    prev_end = None
    fill_on = args.fill != 'none'
    pearl_max = 0.0 if fill_on else getattr(args, 'pearl', 0.0)
    regions = fills.mask_regions(labels, n_labels, ppmm) if (fill_on or pearl_max > 0) else {}
    pearled = set()
    pearls = {lab for lab, pg in regions.items() if styles.pearl_ok(pg, pearl_max)} if pearl_max > 0 else set()
    filled = set()
    line_style = getattr(args, 'line', 'run')
    width_at, wscale = None, 1.0
    if line_style in ('satin-var', 'filigree'):
        dt = ndi.distance_transform_edt(mask) / ppmm          # half thickness, mm
        dtm = ndi.maximum_filter(dt, size=3)
        sk = skel if skel.any() else mask
        med = float(np.median(2 * dtm[sk])) or 0.3
        wscale = args.line_width * (styles.FILIGREE_SCALE if line_style == 'filigree' else 1.0) / med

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
                fp, fk = fills.region_fill(regions[blob], p[0], mode=args.fill, satin_max=args.satin_max,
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
            if style != 'run' and not br and last_pass.get(sg['eid']) == si:
                # decorate the last pass over this line; earlier passes are plain
                # running stitch underneath it (they act as underlay)
                dp = styles.decorate(p, style, width=args.line_width, step=args.deco_step,
                                     width_at=width_at, width_scale=wscale,
                                     free0=sg['free0'], free1=sg['free1'])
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
            for q in lock(prev_pts, False):
                pat.add_stitch_absolute(pe.STITCH, (q[0] - cx) * U, (q[1] - cy) * U)
            pat.add_command(pe.TRIM)
            pat.add_stitch_absolute(pe.JUMP, (pts[0][0] - cx) * U, (pts[0][1] - cy) * U)
            stats['jumps'] += 1; stats['trims'] += 1
            stitch_pts.append((pts[0][0], pts[0][1], 'jump'))
        pat.add_stitch_absolute(pe.STITCH, (pts[0][0] - cx) * U, (pts[0][1] - cy) * U)
        stitch_pts.append((pts[0][0], pts[0][1], 'start'))
        for q in lock(pts, True):
            pat.add_stitch_absolute(pe.STITCH, (q[0] - cx) * U, (q[1] - cy) * U)
        for q, kd in zip(pts[1:], kinds):
            if kd == 'stop':      # applique: machine stops (colour change) here
                pat.add_command(pe.COLOR_CHANGE)
                stats['stops'] = stats.get('stops', 0) + 1
                pat.add_thread({'color': 0x000000, 'name': 'Black (after stop %d)' % stats['stops']})
                stitch_pts.append((q[0], q[1], 'stop'))
                continue
            pat.add_stitch_absolute(pe.STITCH, (q[0] - cx) * U, (q[1] - cy) * U)
            stitch_pts.append((q[0], q[1], kd))
        prev_end = pts[-1]; prev_pts = pts
    for q in lock(prev_pts, False):
        pat.add_stitch_absolute(pe.STITCH, (q[0] - cx) * U, (q[1] - cy) * U)
    pat.add_command(pe.TRIM)
    pat.add_command(pe.END)
    stats.update(pieces_before_bridges=n_pieces0, bridges=nbr, runs=len(runs),
                 width_mm=w_mm, height_mm=h_mm)
    return pat, stitch_pts, stats, mask


# Longest stitch any machine is given. The PES format itself allows 204.7 mm, but
# machine heads move at most 12.1 mm (ternary-coded, Tajima) or 12.7 mm (binary,
# Barudan) per stitch (Wilcom, "Stitch & jump length settings"). Brother does not
# publish a figure, so the smaller one is used: the writer splits any longer stitch.
# The modes themselves stay far below it (running stitch <= 3 mm, crewel <= 5.5 mm,
# satin columns are split by their own code), so this is only a safety net.
MACHINE_MAX_STITCH_MM = 12.1


def pes_settings():
    """settings for pe.write_pes (a fresh dict: the writer adds keys to it)"""
    return {'pes version': 6, 'max_stitch': int(MACHINE_MAX_STITCH_MM * 10)}


def write_pes(pat, out, brand='design'):
    """write the PES (file path or stream) with the threads of --threads brand
    (threads.py); returns the thread list in sewing order"""
    th = threads.apply(pat, brand)
    pe.write_pes(pat, out, pes_settings())
    return th


# Output formats besides PES. Every mode builds a PES; export() rewrites it in the
# format of another machine brand with pyembroidery (same settings as Ink/Stitch:
# explicit trims, a jump after every trim). Checked by reading each file back:
# stitches, colour changes and trims (other than the ones at a colour change, which
# the machine cuts anyway) are kept in every format.
FORMATS = {
    'pes': 'PES: Brother, Baby Lock (PES v6, thread colours and names)',
    'dst': 'DST: Tajima and almost every other machine (no thread colours: set them on the machine)',
    'jef': 'JEF: Janome, Elna (colours rounded to the Janome thread chart)',
    'exp': 'EXP: Melco, Bernina (no thread colours)',
    'vp3': 'VP3: Husqvarna Viking, Pfaff (thread colours kept)',
    'xxx': 'XXX: Singer (thread colours kept)',
    'pec': 'PEC: older Brother machines (the stitch part of a PES)',
}
EXPORT_SETTINGS = {'trims': True, 'full_jump': True}


def export(pes, fmt='pes'):
    """the PES bytes rewritten in format fmt (a FORMATS key); bytes"""
    fmt = (fmt or 'pes').lower()
    if fmt not in FORMATS:
        raise ValueError(f'unknown format {fmt}: use one of {", ".join(FORMATS)}')
    if fmt == 'pes':
        return pes
    pat = pe.read_pes(io.BytesIO(pes))
    buf = io.BytesIO()
    getattr(pe, 'write_' + fmt)(pat, buf, dict(EXPORT_SETTINGS))
    return buf.getvalue()


def export_file(pes_path, fmt, out_path=None):
    """rewrite a PES file on disk in format fmt; returns the new path (the PES is removed
    when the new file has another name)"""
    out_path = out_path or os.path.splitext(pes_path)[0] + '.' + fmt
    with open(pes_path, 'rb') as f:
        data = export(f.read(), fmt)
    with open(out_path, 'wb') as f:
        f.write(data)
    if os.path.abspath(out_path) != os.path.abspath(pes_path):
        os.remove(pes_path)
    return out_path


def output_format(args):
    """--format, or the output file's extension when it names a known format"""
    if getattr(args, 'format', None):
        return args.format
    ext = os.path.splitext(args.output or '')[1].lower().lstrip('.')
    return ext if ext in FORMATS else 'pes'


def print_threads(stats):
    for line in threads.describe(stats.get('threads')):
        print(line)


def needle_hits(pat, cell_mm=0.3):
    """(most needle penetrations in one 0.3 mm spot, number of spots hit 6+ times).
    Brother warns that 3+ stitches on top of each other can break thread or needle;
    knots and pearls hit their centre on purpose (5-6 and up to 32 times)"""
    from collections import Counter
    c = Counter((int(round(x / (cell_mm * 10))), int(round(y / (cell_mm * 10))))
                for x, y, cmd in pat.stitches if (cmd & pe.COMMAND_MASK) == pe.STITCH)
    if not c:
        return 0, 0
    return max(c.values()), sum(1 for v in c.values() if v >= 6)


def stitch_stats(pat):
    st = [(x, y) for x, y, c in pat.stitches if (c & pe.COMMAND_MASK) == pe.STITCH]
    d = []; prev = None
    for x, y, c in pat.stitches:
        cmd = c & pe.COMMAND_MASK
        if cmd == pe.STITCH:
            if prev is not None:
                d.append(math.hypot(x - prev[0], y - prev[1]) / 10.0)
            prev = (x, y)
        elif cmd in (pe.JUMP, pe.TRIM):
            prev = None
    d = np.array(d); d = d[d > 0.05]
    x0, y0, x1, y1 = pat.bounds()
    hmax, h6 = needle_hits(pat)
    return dict(stitches=len(st), min_len=float(d.min()), max_len=float(d.max()),
                median_len=float(np.median(d)), short_lt_1mm=int((d < 1.0).sum()),
                bbox_mm=((x1 - x0) / 10, (y1 - y0) / 10), needle_hits_max=hmax, spots_hit_6plus=h6)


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


def build_parser():
    """all converter options; the web UI builds its form from this parser"""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('input', help='SVG drawing, or a Pattern Maker cross-stitch chart (.xsd), '
                    'or a ready-made lace frame: oval, square, rhombus, circle'); ap.add_argument('output', nargs='?', help='default: same name as input, with the extension of --format')
    ap.add_argument('--format', choices=list(FORMATS), default=None,
                    help='output file format: ' + '; '.join(FORMATS.values()) +
                         '. Default: the extension of the output file, else pes')
    ap.add_argument('--mode', choices=['outlines', 'handfill', 'both', 'cross', 'cross-outline', 'cross-lines', 'crewel', 'lace'], default='outlines',
                    help='outlines: running stitch along the outlines layer (default); '
                         'handfill: colour areas of the fills layer as soft hand-like stitches (see handfill.py); '
                         'both: the colour areas first, then the outlines on top in --outline-color; '
                         'cross: machine cross-stitch from the fills layer (see crossstitch.py); '
                         'cross-outline: the crosses first, then the outlines on top in --outline-color; '
                         'cross-lines: only the outlines layer, as lines of crosses one cross wide in --outline-color; '
                         'crewel: Jacobean crewel look, long-and-short stitches along the form, knots, '
                         'stem-stitch outlines (see crewel.py); '
                         'lace: open diamond lattice net in the colour areas, satin border, rows of '
                         'star-stitch pearls along the outer edge (see lace.py)')
    ap.add_argument('--layer', default='outlines', help='SVG layer id (default outlines)')
    ap.add_argument('--outline-source', choices=list(layers.OUTLINE_SOURCES), default='auto',
                    help='when the SVG has no "outlines" layer, make one from: strokes = stroked lines; '
                         'ink = near-black fills; edges = borders between colour areas; '
                         'auto = strokes if any, else ink, else edges (default). '
                         'A missing "fills" or "background" layer is made from the other shapes')
    ap.add_argument('--save-layers', metavar='SVG',
                    help='also save the reorganized SVG (with background / fills / outlines layers) here')
    ap.add_argument('--size', type=float, default=95.0, help='longest side, mm (4x4" hoop = 100 mm field; default 95)')
    ap.add_argument('--stitch', type=float, default=3.0, help='max running stitch length, mm (default 3.0)')
    ap.add_argument('--min-stitch', type=float, default=1.0, help='shortest stitch used on curves, mm (default 1.0)')
    ap.add_argument('--min-drop', type=float, default=1.0, help='stitches shorter than this are merged where the shape allows, mm')
    ap.add_argument('--tol', type=float, default=0.15, help='max deviation of a stitch from the curve, mm')
    ap.add_argument('--bridge', type=float, default=1000.0, help='longest stitched connection between separate pieces, mm. Default: unlimited = no jumps at all. E.g. 1.0 = bridge only invisible gaps, longer gaps become jump+trim')
    ap.add_argument('--blob-width', type=float, default=0.9, help='ink areas wider than this get outlined instead of centre line, mm')
    ap.add_argument('--speck', type=float, default=0.35, help='drop ink specks smaller than this, mm')
    ap.add_argument('--spur', type=float, default=1.0, help='drop skeleton spurs shorter than this, mm')
    ap.add_argument('--min-piece', type=float, default=1.5, help='drop separate pieces shorter than this, mm')
    ap.add_argument('--smooth', type=float, default=3.0, help='line smoothing strength')
    ap.add_argument('--ppmm', type=float, default=20.0, help='raster resolution, px per mm')
    ap.add_argument('--pearl', type=float, default=3.5,
                    help='small round dots up to this diameter, mm, are sewn as a star-stitch pearl '
                         'instead of an outline ring (default 3.5; 0 = off; not used with --fill)')
    ap.add_argument('--passes', type=int, choices=[1, 2], default=1,
                    help='1: each line once, extra passes only where the route needs them (default). '
                         '2: redwork style, every line sewn exactly twice, so all lines look equally bold')
    ap.add_argument('--line', choices=list(styles.LINE_STYLES), default='run',
                    help='line style: run = running stitch; triple = bean stitch (3 passes); satin = narrow satin of --line-width; satin-var = satin following the original line thickness; filigree = airy open satin about 2.5 x --line-width wide following the line thickness (best with --passes 2); zigzag, feather, blanket, wave = decorative')
    ap.add_argument('--line-width', type=float, default=1.0, help='width of satin / zigzag / decorative lines, mm (satin-var: width of a typical line)')
    ap.add_argument('--deco-step', type=float, default=1.5, help='repeat length of zigzag / feather / blanket / wave, mm')
    ap.add_argument('--fill', choices=list(fills.FILL_MODES), default='none',
                    help='solid ink areas: none = outline only; auto = satin up to --satin-max wide, tatami wider; satin; tatami; contour = concentric lines; spiral; waves, grid, circles = pattern fills; light = sparse tatami; applique = placement line, stop, tack-down, stop, cover satin')
    ap.add_argument('--pattern-spacing', type=float, default=1.5, help='line spacing of waves / grid / circles / light fills, mm')
    ap.add_argument('--applique-min', type=float, default=25.0, help='applique only for areas of at least this many mm2 (smaller ones get satin)')
    ap.add_argument('--satin-max', type=float, default=7.0, help='widest satin stitch, mm (wider areas get tatami)')
    ap.add_argument('--density', type=float, default=0.4, help='fill density: spacing between satin zig-zags / tatami rows, mm')
    ap.add_argument('--tatami-stitch', type=float, default=3.0, help='tatami stitch length, mm')
    ap.add_argument('--pull-comp', type=float, default=0.2, help='pull compensation for fills, mm per side')
    ap.add_argument('--no-underlay', action='store_true', help='no underlay under fills')
    ap.add_argument('--preview', help='preview PNG path (default: <output>_preview.png)')
    ap.add_argument('--no-preview', action='store_true')
    threads.add_arguments(ap)
    import handfill
    handfill.add_arguments(ap)
    import crossstitch
    crossstitch.add_arguments(ap)
    import crewel
    crewel.add_arguments(ap)
    import lace
    lace.add_arguments(ap)
    import hooping
    hooping.add_arguments(ap)
    import chartstyles
    chartstyles.add_arguments(ap)
    import areas
    areas.add_arguments(ap)
    return ap


def default_options():
    """{dest: default} for every converter option (no input/output)"""
    ap = build_parser()
    return {a.dest: a.default for a in ap._actions
            if a.dest not in ('help', 'input', 'output', 'preview', 'no_preview', 'save_layers', 'format')}


def convert(svg_path, **options):
    """library entry point: convert an SVG file, nothing is written to disk.
    options: any build_parser() option by its dest name (size, bridge, stitch,
    layer, ...); unknown names raise ValueError.
    Returns dict(pes=bytes, stats=dict, stitch_pts=[(x_mm, y_mm, kind)], mask=ndarray)"""
    opts = default_options()
    # bbox: (x0, y0, x1, y1) in SVG units, the frame of one hooping of a large design (hooping.py)
    opts['bbox'] = None
    # extra_silhouette: [(N,2) polygons in SVG units] that belong to the design's silhouette
    # although this conversion does not sew them (areas sewn in a style of their own, areas.py)
    opts['extra_silhouette'] = None
    unknown = set(options) - set(opts)
    if unknown:
        raise ValueError(f'unknown option(s): {", ".join(sorted(unknown))}')
    opts.update(options)
    import crossstitch
    if crossstitch.is_chart(svg_path):
        # a hand cross-stitch chart (.xsd): machine cross-stitch, or --chart-style; no SVG layers
        opts['mode'] = 'cross'
        if opts['chart_style'] != 'cross':
            import chartstyles
            res = chartstyles.convert(svg_path, **opts)
        else:
            res = crossstitch.convert(svg_path, **opts)
        res['stats']['layer_notes'] = []
        return res
    import areas
    res = areas.convert(svg_path, opts, lambda p, o: convert(p, **o))
    if res is not None:
        return res
    FRAME.last = None
    src, notes, tmp = layers.prepare(svg_path, layers.needed_layers(opts['mode'], opts['layer'],
                                                                    opts['fills_layer']),
                                     opts['outline_source'])
    try:
        if opts['mode'] == 'crewel':
            import crewel
            res = crewel.convert(src, **opts)
        elif opts['mode'] == 'lace':
            import lace
            res = lace.convert(src, **opts)
        elif opts['mode'] in ('cross', 'cross-outline', 'cross-lines'):
            import crossstitch
            res = crossstitch.convert(src, **opts)
        elif opts['mode'] in ('handfill', 'both'):
            import handfill
            res = handfill.convert(src, **opts)
        else:
            args = argparse.Namespace(input=src, output=None, preview=None, no_preview=True, **opts)
            pat, sp, stats, mask = build(args)
            buf = io.BytesIO()
            stats['threads'] = write_pes(pat, buf, opts['threads'])
            data = buf.getvalue()
            stats.update(stitch_stats(pe.read_pes(io.BytesIO(data))))
            res = dict(pes=data, stats=stats, stitch_pts=sp, mask=mask)
    finally:
        if tmp:
            os.remove(tmp)
    res['stats']['layer_notes'] = notes
    if res['stats'].get('frame') is None and getattr(FRAME, 'last', None) is not None:
        res['stats']['frame'] = FRAME.last
    return res


def prepare_layers(args):
    """CLI: reorganize the input SVG when a layer it needs is missing.
    Returns the temp file to delete afterwards (or None); args.input is updated."""
    src, notes, tmp = layers.prepare(args.input, layers.needed_layers(args.mode, args.layer, args.fills_layer),
                                     args.outline_source)
    for n in notes:
        print(f'layers: {n}')
    if args.save_layers:
        if tmp:
            import shutil
            shutil.copy(tmp, args.save_layers)
        else:
            layers.reorganize(args.input, args.save_layers, args.outline_source)
        print(f'reorganized SVG: {args.save_layers}')
    args.input = src
    return tmp


def main():
    args = build_parser().parse_args()
    import lace
    args.input, shape_tmp = lace.shape_file(args.input)
    if shape_tmp:
        args.mode = 'lace'
        if not args.output:
            args.output = os.path.basename(shape_tmp).split('_')[0] + '_lace.pes'
    # every mode writes a PES; another --format is made from it at the end
    args.format = output_format(args)
    want = args.output
    if args.output:
        args.output = os.path.splitext(args.output)[0] + '.pes'
    try:
        _main(args)
    finally:
        if shape_tmp:
            os.remove(shape_tmp)
    if args.format != 'pes' and not args.hoopings and not args.tiles:
        out = want if want and os.path.splitext(want)[1].lower() == '.' + args.format else None
        print(f'{args.format.upper()}: {export_file(args.output, args.format, out)}')


def _main(args):
    if args.hoopings and args.mode == 'lace':
        raise SystemExit('lace mode is sewn in one hooping: leave out --hoopings')
    if args.tiles and args.mode == 'lace':
        raise SystemExit('lace mode is sewn in one hooping: leave out --tiles')
    if args.tiles and args.hoopings:
        raise SystemExit('choose one: --hoopings (one fabric, re-hooped) or --tiles (separate squares sewn together)')
    import crossstitch
    if (args.tiles or args.hoopings) and crossstitch.is_chart(args.input) and args.chart_style != 'cross':
        raise SystemExit('a chart in several hoopings or squares is sewn as cross-stitch only: '
                         'leave out --chart-style, or sew a part of the chart (--chart-region)')
    if args.tiles:
        # separate squares, each on its own fabric, joined by hand (tiles.py)
        import tiles
        return tiles.run_cli(args)
    if args.hoopings:
        # a design bigger than the hoop: one PES per hooping and a plan (hooping.py)
        import hooping
        return hooping.run_cli(args)
    import crossstitch
    if crossstitch.is_chart(args.input):
        # a hand cross-stitch chart (.xsd): machine cross-stitch, or another --chart-style
        args.mode = 'cross'
        if args.chart_style != 'cross':
            import chartstyles
            return chartstyles.run_cli(args)
        return crossstitch.run_cli(args)
    if not args.output:
        suffix = {'handfill': '_hand.pes', 'both': '_both.pes', 'cross': '_cross.pes',
                  'cross-outline': '_cross_outline.pes', 'cross-lines': '_cross_lines.pes', 'crewel': '_crewel.pes', 'lace': '_lace.pes'}.get(args.mode, '.pes')
        args.output = os.path.splitext(args.input)[0] + suffix
    if not args.preview and not args.no_preview:
        args.preview = os.path.splitext(args.output)[0] + '_preview.png'
    name = os.path.basename(args.input)
    import areas
    try:
        styled = areas.has_styles(args.input, areas.parse(args.area_style), areas.parse_regions(args.area_region))
    except ValueError as e:
        raise SystemExit(str(e))
    if styled:
        return run_areas(args)
    tmp = prepare_layers(args)
    try:
        if args.mode == 'crewel':
            import crewel
            return crewel.run_cli(args)
        if args.mode == 'lace':
            import lace
            return lace.run_cli(args)
        if args.mode in ('cross', 'cross-outline', 'cross-lines'):
            import crossstitch
            return crossstitch.run_cli(args)
        if args.mode in ('handfill', 'both'):
            import handfill
            return handfill.run_cli(args)
        run_outlines(args, name)
    finally:
        if tmp:
            os.remove(tmp)


def run_areas(args):
    """CLI: a design with areas in a stitch style of their own (areas.py)"""
    import handfill
    opts = {k: getattr(args, k) for k in default_options()}
    res = convert(args.input, **opts)
    with open(args.output, 'wb') as f:
        f.write(res['pes'])
    st = res['stats']
    print(f'PES: {args.output}')
    for b in st.get('area_blocks', []):
        print(f"area: {b['color']} {b['style']}")
    print(f"stitches: {st['stitches']}, colours: {st['colors']}, trims: {st['trims']}, "
          f"machine stops: {st.get('stops', 0)}, size {st['bbox_mm'][0]:.1f} x {st['bbox_mm'][1]:.1f} mm")
    print_threads(st)
    if args.preview:
        shape = (res['rgb'] if 'rgb' in res else res['mask']).shape[:2]
        handfill.preview(res['stitch_pts'], res['thread_idx'], res['palette'], shape,
                         res.get('ppmm') or args.ppmm, args.preview,
                         title=f"{os.path.basename(args.output)}: {st['stitches']} st, {st['colors']} colours, "
                               f"{st['trims']} trims")
        print(f'preview: {args.preview}')


def run_outlines(args, name):
    pat, sp, stats, mask = build(args)
    stats['threads'] = write_pes(pat, args.output, args.threads)
    # also verify by reading back
    back = pe.read(args.output)
    ss = stitch_stats(back)
    stats.update(ss)
    if args.preview:
        preview(sp, mask, args.ppmm, args.preview,
                f"{name}: {ss['stitches']} stitches, {stats['jumps']} jumps, "
                f"{ss['bbox_mm'][0]:.1f}×{ss['bbox_mm'][1]:.1f} mm")
    print(f'PES: {args.output}')
    if args.preview:
        print(f'preview: {args.preview}')
    for k, v in stats.items():
        if k != 'threads':
            print(f'{k}: {v:.2f}' if isinstance(v, float) else f'{k}: {v}')
    print_threads(stats)


if __name__ == '__main__':
    main()
