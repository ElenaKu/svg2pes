"""
shades.py - fewer threads without losing colours. When a design has more colours than
threads, the colours that lose their own thread are made as blends: two of the kept
threads sewn over the same crosses (2 passes each), like two strands of different
colours in one needle in hand cross-stitch. The kept threads are chosen together with
the blends so that every colour of the design is as close as possible.
"""
import itertools
import math

import numpy as np

import common

# a blend is used only when it is clearly closer than the nearest single thread
# (CIELAB delta E): it adds a second thread to every cross of the colour
BLEND_PENALTY = 1.5
# blends of very different threads speckle instead of mixing: penalty per delta E between the
# two threads, and more per delta E of hue (white + blue makes a light blue, blue + pink a
# blue and pink speckle)
SPREAD_PENALTY = 0.02
HUE_PENALTY = 0.3
# no blend of threads further apart than this (delta E)
MAX_SPREAD = 85.0
MODES = ('blend', 'merge')
# up to this many sets of threads are all tried; more: greedy choice and swaps
EXHAUSTIVE = 20000


def _linear(rgb):
    c = np.asarray(rgb, float) / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _srgb(lin):
    lin = np.clip(lin, 0, 1)
    c = np.where(lin <= 0.0031308, lin * 12.92, 1.055 * lin ** (1 / 2.4) - 0.055)
    return np.clip(np.round(c * 255), 0, 255).astype(int)


def mix(rgbs):
    """the colour two (or more) threads sewn over the same crosses look like: the average of
    the light they reflect (linear RGB), as an rgb tuple"""
    return tuple(int(v) for v in _srgb(_linear(np.asarray(rgbs, float)).mean(0)))


# shares of the first thread a blend can have: 1/2 (both threads in every cross) and 3/4
# (every other cross plain first thread, the rest the 1/2 blend: a mix of stitches)
SHARES = (0.5, 0.75)
# a 3/4 mix is a pattern of two kinds of crosses: a little more than a plain blend
MIX_PENALTY = 2.5


# colour error: a shade lighter or darker matters less than a change of colour (a pink sail
# made grey from navy and white is wrong even when its lightness is right)
L_WEIGHT, C_WEIGHT = 0.85, 1.25


def _err(a, b):
    """colour difference of CIELAB arrays a and b (broadcast), lightness weighted L_WEIGHT,
    chroma and hue C_WEIGHT"""
    dl = a[..., 0] - b[..., 0]
    ca, cb = np.hypot(a[..., 1], a[..., 2]), np.hypot(b[..., 1], b[..., 2])
    dab2 = (a[..., 1] - b[..., 1]) ** 2 + (a[..., 2] - b[..., 2]) ** 2
    dh2 = np.clip(dab2 - (ca - cb) ** 2, 0, None)
    return np.sqrt((L_WEIGHT * dl) ** 2 + C_WEIGHT ** 2 * ((ca - cb) ** 2 + dh2))


def _costs(targets, cands, blends):
    """single[i, t]: delta E of target i made with thread t; pair[i, t, u, s]: of target i
    made with threads t and u, t's share SHARES[s] (inf on the diagonal and when blends
    are off)"""
    lt = common.rgb_to_lab(np.asarray(targets, float))
    lc = common.rgb_to_lab(np.asarray(cands, float))
    single = _err(lt[:, None], lc[None])
    n = len(cands)
    pair = np.full((len(targets), n, n, len(SHARES)), np.inf)
    if blends and n > 1:
        lin = _linear(np.asarray(cands, float))
        spread = np.sqrt(((lc[:, None] - lc[None]) ** 2).sum(-1))
        chroma = np.hypot(lc[:, 1], lc[:, 2])
        dh2 = spread ** 2 - (lc[:, None, 0] - lc[None, :, 0]) ** 2 - (chroma[:, None] - chroma[None]) ** 2
        hue = np.sqrt(np.clip(dh2, 0, None))
        for s, share in enumerate(SHARES):
            mixed = _srgb(share * lin[:, None] + (1 - share) * lin[None]).reshape(-1, 3)
            lm = common.rgb_to_lab(mixed.astype(float)).reshape(n, n, 3)
            d = _err(lt[:, None, None], lm[None])
            pair[..., s] = d + BLEND_PENALTY + (SPREAD_PENALTY * spread + HUE_PENALTY * hue)[None] + (MIX_PENALTY if share != 0.5 else 0)
        pair[:, (spread > MAX_SPREAD) | np.eye(n, dtype=bool)] = np.inf
    return single, pair


def _score(sel, single, pair, w):
    """total squared colour error of the targets with the threads sel, weighted: one colour far
    off (a pink sail made grey) costs more than several colours a little off"""
    s = single[:, sel].min(1)
    if len(sel) > 1:
        p = pair[:, sel][:, :, sel].reshape(len(w), -1).min(1)
        s = np.minimum(s, p)
    return float((s * s * w).sum())


def recipe_rgb(recipe, cands):
    """the colour a recipe looks like: (t,) one thread, (t, u) half and half, (t, t, u) 3/4 t"""
    lin = _linear(np.asarray([cands[t] for t in recipe], float))
    if len(recipe) == 3:
        lin = np.array([lin[0], lin[0], lin[0], lin[2]])
    return tuple(int(v) for v in _srgb(lin.mean(0)))


def choose(targets, weights, cands, k, blends=True, fixed=()):
    """Pick k of the candidate threads (rgb list) and a recipe for every target colour.
    Returns (chosen candidate indices, recipes): recipe = (t,) for one thread, (t, u) for a
    blend of t and u, (t, t, u) for 3/4 t and 1/4 u (see SHARES), as candidate indices.
    weights: how much each target is used (crosses). fixed: candidates that must be kept."""
    cands = [tuple(int(v) for v in c) for c in cands]
    # square root: a small but distinct colour (a pink sail among big pale skies) still counts
    w = np.asarray(weights, float)
    single, pair = _costs(targets, cands, blends)
    n = len(cands)
    k = max(1, min(int(k), n))
    sel = list(dict.fromkeys(int(f) for f in fixed))[:k]
    free = [c for c in range(n) if c not in sel]
    if math.comb(len(free), k - len(sel)) <= EXHAUSTIVE:
        # few enough sets of threads: try them all
        best = min((_score(sel + list(extra), single, pair, w), extra)
                   for extra in itertools.combinations(free, k - len(sel)))
        sel = sel + list(best[1])
    # else greedy: add the thread that helps most, then swap threads while it helps
    while len(sel) < k:
        best = min((c for c in range(n) if c not in sel), key=lambda c: (_score(sel + [c], single, pair, w), c))
        sel.append(best)
    cur = _score(sel, single, pair, w)
    for _ in range(50):
        improved = False
        for a in range(len(sel)):
            if sel[a] in fixed:
                continue
            for c in range(n):
                if c in sel:
                    continue
                trial = sel[:a] + [c] + sel[a + 1:]
                sc = _score(trial, single, pair, w)
                if sc < cur - 1e-9:
                    sel, cur, improved = trial, sc, True
        if not improved:
            break
    sel = sorted(sel)
    recipes = []
    for i in range(len(targets)):
        t = min(sel, key=lambda c: single[i, c])
        r, best = (t,), single[i, t]
        for a in sel:
            for b in sel:
                for s, share in enumerate(SHARES):
                    if pair[i, a, b, s] < best - 1e-9 and (share != 0.5 or a < b):
                        r, best = ((a, b) if share == 0.5 else (a, a, b)), pair[i, a, b, s]
        recipes.append(r)
    return sel, recipes


def split_mix(cells, colour, plain, blend):
    """the cells of a 3/4 mix colour: every other cross (chequerboard) the plain thread,
    the others the half and half blend"""
    rows, cols = cells.shape
    jj, ii = np.mgrid[0:rows, 0:cols]
    m = cells == colour
    out = cells.copy()
    out[m & ((ii + jj) % 2 == 0)] = plain
    out[m & ((ii + jj) % 2 == 1)] = blend
    return out


def apply_recipes(cells, colour_recipes, cands, sel, names=None):
    """Recolour a grid: colour_recipes {old colour: recipe} (candidate indices). Returns
    (cells, palette, blends): the palette starts with the chosen threads, blend colours
    follow (rgb = their mixed colour); blends {colour: [(rgb, name), (rgb, name)]}."""
    names = names or {}
    out_pal = [cands[t] for t in sel]
    pos = {t: n for n, t in enumerate(sel)}
    blends, blend_idx = {}, {}

    def blend(a, b):
        key = (a, b)
        if key not in blend_idx:
            blend_idx[key] = len(out_pal)
            out_pal.append(recipe_rgb((a, b), cands))
            blends[blend_idx[key]] = [(cands[a], names.get(cands[a])), (cands[b], names.get(cands[b]))]
        return blend_idx[key]
    new = np.full(cells.shape, -1, cells.dtype)
    mixes = []
    for c, r in colour_recipes.items():
        m = cells == c
        if len(r) == 1:
            new[m] = pos[r[0]]
        elif len(r) == 2:
            new[m] = blend(*r)
        else:
            new[m] = -2 - len(mixes)        # marked, split below
            mixes.append(r)
    for n, r in enumerate(mixes):
        new = split_mix(new, -2 - n, pos[r[0]], blend(r[0], r[2]))
    return new, out_pal, blends


def reduce_cells(cells, palette, k, mode='blend', names=None):
    """A grid of crosses (colour index per cell, -1 empty) in more colours than k threads:
    every colour is made with one of k threads of the palette or with a blend of two.
    Returns (cells, palette, blends) for crossstitch.sew_cells (see apply_recipes).
    names: {rgb: thread name}."""
    use = np.bincount(cells[cells >= 0].ravel(), minlength=len(palette)).astype(float)
    used = np.flatnonzero(use > 0)
    distinct = list(dict.fromkeys(tuple(int(v) for v in palette[i]) for i in used))
    if k <= 0 or len(distinct) <= k:
        return cells, palette, {}
    w = [sum(use[i] for i in used if tuple(int(v) for v in palette[i]) == c) for c in distinct]
    sel, recipes = choose(distinct, w, distinct, k, blends=(mode == 'blend'))
    rec = dict(zip(distinct, recipes))
    colour_recipes = {int(i): rec[tuple(int(v) for v in palette[i])] for i in used}
    return apply_recipes(cells, colour_recipes, distinct, sel, names)
