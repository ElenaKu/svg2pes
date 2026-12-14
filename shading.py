"""
Shaded tones inside each part, as in machine Jacobean crewel work (--crewel-shade, style "jacobean").

A drawing gives one flat colour per part (a petal, a leaf). Jacobean embroidery sews each part in
two or three tones of that colour that blend into each other in long-and-short: a deep tone round
the edge of a petal, the main tone, a light heart; a leaf darker on one side of its vein than on
the other. This module splits the colour label map into such tone bands, before the stitches are
planned: the long-and-short of crewel.py then sews every tone as a colour of its own, the later
(darker) ones reaching ragged into the earlier ones, so the tones blend with a serrated border.

    bands(cl, palette, ppmm, lines, tones, seed) -> new label map, new palette

The stitch directions are found from the label map BEFORE this split (crewel.build does that), so
the stitches still run along the petal, across the tone borders, as in long-and-short shading.
"""
import math

import numpy as np
from scipy import ndimage as ndi

import common

DARK_DL, LIGHT_DL = -17.0, 13.0   # Lab lightness of the deep and the light tone against the main one
DARK_CHROMA = 1.12              # deep tones a little richer, light ones a little paler
LIGHT_CHROMA = 0.85
SAME_DE = 7.0                   # a tone this close (CIE76) to a thread already in the design reuses that thread
MIN_WIDTH = 3.0                 # mm: narrower parts (thin stems, small dots) stay one tone
THREE_WIDTH = 7.0               # mm: parts at least this wide get three tones, narrower ones two
EDGE_SHARE, HEART_SHARE = 0.36, 0.74   # depth (0 edge .. 1 middle) where the deep and the light tone end/start
NOISE = 0.07                    # ragged tone borders: random shift of the depth
NOISE_MM = 1.2                  # size of the raggedness (mm)
MIN_PIECE = 8.0                 # mm2: tone islands smaller than this are not sewn as a tone of their own
MAX_THREADS = 16                # tones beyond this many threads in all fall back to the nearest thread


def tone(rgb, dl, chroma=1.0):
    """rgb (3,) with its Lab lightness moved by dl and chroma scaled"""
    lab = common.rgb_to_lab(np.array([rgb], float))
    lab[0][0] = float(np.clip(lab[0][0] + dl, 6, 96))
    lab[0][1] *= chroma; lab[0][2] *= chroma
    return np.clip(common.lab_to_rgb(lab)[0], 0, 255)


def _lab(rgb):
    return common.rgb_to_lab(np.array([rgb], float))[0]


def bands(cl, palette, ppmm, lines=None, tones=3, seed=0, keep=None, leaves=None, min_piece=MIN_PIECE):
    """split every part of the label map cl (-1 = fabric) into tone bands.
    lines: mask of the drawing's lines (they split parts, a petal from its neighbour);
    keep: mask left as it is (open fillings); leaves: crewel.leaves() list, shaded by halves;
    min_piece: mm2, smaller islands of a tone go back to the main tone and smaller parts stay
    flat (each island is a piece the machine must reach: fewer trims)
    Returns (cl, palette, info) with palette an (n, 3) array that starts with the old one"""
    if tones < 2:
        return cl, palette, dict(tones=0)
    rng = np.random.default_rng(seed)
    noise = ndi.gaussian_filter(rng.standard_normal(cl.shape), NOISE_MM * ppmm)
    noise /= noise.std() + 1e-12
    pal = [np.asarray(p, float) for p in palette]
    base_n = len(pal)
    labs = [_lab(p) for p in pal]
    want = np.full(cl.shape, -1, np.int8)            # -1 main tone, 0 deep, 1 light (per pixel)
    free = cl >= 0
    if keep is not None:
        free &= ~keep
    if lines is not None and lines.any():
        near = ndi.distance_transform_edt(~lines) <= 0.4 * ppmm
    else:
        near = np.zeros(cl.shape, bool)
    done = np.zeros(cl.shape, bool)
    # leaves: one half (side of the vein) deep, the other the main tone
    for piece, sl, c0, d, n in (leaves or []):
        yy, xx = np.mgrid[sl[0], sl[1]]
        u = (xx - c0[0]) * d[0] + (yy - c0[1]) * d[1]
        v = (xx - c0[0]) * n[0] + (yy - c0[1]) * n[1] + 0.6 * ppmm * noise[sl]
        p = piece & free[sl]
        w = want[sl]
        # the deep half on the side away from the light (upper left), as in the photo-like samples
        side = 1.0 if (n[0] + n[1]) > 0 else -1.0
        w[p & (side * v > 0)] = 0
        # a light tip on the main half of big leaves
        L = (u[piece].max() - u[piece].min()) or 1.0
        tip = (u - u[piece].min()) / L > 0.78 + 0.08 * noise[sl]
        if piece.sum() > 120 * ppmm ** 2:
            w[p & (side * v <= 0) & tip] = 1
        done[sl] |= piece
    # every other part: deep edge, main, light heart
    parts = free & ~near & ~done
    for c in sorted(set(np.unique(cl[parts]).tolist())):
        lab, k = ndi.label(parts & (cl == c))
        for i, sl in enumerate(ndi.find_objects(lab), 1):
            piece = lab[sl] == i
            if piece.sum() < 3 * min_piece * ppmm ** 2:
                continue
            dist = ndi.distance_transform_edt(np.pad(piece, 1))[1:-1, 1:-1]
            D = dist.max()
            if 2 * D / ppmm < MIN_WIDTH:
                continue
            t = dist / D + NOISE * noise[sl]
            w = want[sl]
            w[piece & (t < EDGE_SHARE)] = 0
            if tones >= 3 and 2 * D / ppmm >= THREE_WIDTH:
                w[piece & (t > HEART_SHARE)] = 1
    # small islands of a tone: back to the main tone
    for k in (0, 1):
        lab, n = ndi.label((want == k) & ~near)
        if n:
            sizes = ndi.sum(np.ones(cl.shape), lab, np.arange(1, n + 1))
            small = np.isin(lab, 1 + np.flatnonzero(sizes < min_piece * ppmm ** 2))
            want[small] = -1
    # pixels near the lines (and other leftovers of a shaded colour) take the tone of the nearest
    # shaded pixel of the same colour: no slivers of the main tone along the lines
    for c in range(base_n):
        mc = (cl == c) & free
        src = mc & ~near
        if not src.any() or not (mc & near).any():
            continue
        _, (iy, ix) = ndi.distance_transform_edt(~src, return_indices=True)
        fill = mc & near
        want[fill] = want[iy[fill], ix[fill]]

    # tone colours: reuse a thread of the design that is close enough, else a new thread
    out = cl.copy()
    index = {}
    area = {}
    for c in range(base_n):
        for k in (0, 1):
            a = int(((cl == c) & (want == k)).sum())
            if a:
                area[(c, k)] = a
    extra = 0
    for (c, k), a in sorted(area.items(), key=lambda kv: -kv[1]):
        if k == 0:
            col = tone(pal[c], DARK_DL, DARK_CHROMA)
        else:
            col = tone(pal[c], LIGHT_DL, LIGHT_CHROMA)
        if np.abs(col - pal[c]).max() < 6:       # already at the end of the scale (white, black)
            index[(c, k)] = c
            continue
        l_ = _lab(col)
        de = [float(np.linalg.norm(l_ - q)) for q in labs]
        j = int(np.argmin(de))
        if de[j] < SAME_DE or len(pal) >= MAX_THREADS:
            index[(c, k)] = j if (de[j] < SAME_DE or j != c) else c
            continue
        pal.append(col); labs.append(l_); index[(c, k)] = len(pal) - 1
        extra += 1
    for (c, k), j in index.items():
        out[(cl == c) & (want == k)] = j
    return out, np.array(pal).round().astype(int), dict(tones=tones, new_threads=extra)
