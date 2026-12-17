"""
crossstitch.py - machine cross-stitch from the *fills* layer.

The colour areas of the fills layer are cut into a square grid (default 2 mm);
every grid cell becomes one cross in the colour that covers most of it. The
stair-steps stay on purpose: the result should look like cross-stitch.

How the thread runs (the structure of a classic machine cross-stitch file):

  * every half-arm of every cross (grid corner -> cell centre) is covered
    exactly --cross-passes times (by default 4 for crosses of 2 mm and more, 2 for smaller). Within one cross the first leg
    "/" is sewn as three full diagonal stitches and the top leg "\\" as three
    more, so every arm looks like a 3-strand floss; the fourth pass is the
    thread travelling on to the next cross;
  * all crosses, of every colour, are sewn exactly on one grid: neighbouring
    crosses share their corner holes and the three passes of a leg go into the
    same holes (--cross-overlap / --cross-spread can move them apart instead);
    --cross-underlay adds a "+" under every cross for the bare spots at the
    middles of the cell edges;
  * crosses of one colour that touch (share an edge or a corner) are sewn in
    one continuous run: a depth-first walk over the cells, travelling only
    along the diagonals of crosses of the same colour. No travel line is ever
    visible next to a cross, and there are no jumps inside a piece;
  * separate pieces of one colour are joined by travel under crosses of a
    colour sewn later (it gets covered), up to --cross-travel mm; farther
    pieces get a jump with a trim;
  * every cross has "\\" on top, colours go from light to dark.

    python crossstitch.py flower.svg                 # -> flower_cross.pes + flower_cross_preview.png
    python crossstitch.py flower.svg --cross 2.5 --colors 6
    python svg2pes.py flower.svg --mode cross        # same, through the main CLI
    python svg2pes.py flower.svg --mode cross-outline   # crosses, then the outlines layer on top
    python svg2pes.py flower.svg --mode cross-lines     # only the outlines layer, as lines of crosses

Pure Python (numpy / scipy / pyembroidery), shares the colour handling of
handfill.py (--fills-layer, --colors, --min-area, --grow, --seed).
"""
import argparse
import math
import os
import heapq
import re

import numpy as np
from scipy import ndimage as ndi

import pyembroidery as pe

import chart
import common
import handfill
import styles
import outlines
import pesio
import raster
import svg2pes

# options added to the svg2pes parser (dest names); the web UI shows them only in this mode
OPTION_DESTS = ('cross', 'cross_passes', 'cross_overlap', 'cross_spread', 'cross_underlay', 'cross_cover',
                'cross_travel', 'cross_min_piece', 'cross_min_stitch', 'cross_background', 'cross_max_trims', 'cross_small_line',
                'chart_colors', 'chart_region', 'chart_blends', 'chart.chart_erase', 'shades', 'cross_as',
                'cross_merge_de', 'cross_min_colour', 'cross_drop_white', 'cross_min_island', 'cross_half', 'cross_order')
# handfill options this mode uses too
SHARED_DESTS = ('fills_layer', 'colors', 'min_area', 'grow', 'seed')
OWN_COST = 0.2      # travel over crosses of the same colour (same holes) costs this per cell, under later colours 1


def add_arguments(ap):
    g = ap.add_argument_group('machine cross-stitch mode (--mode cross)')
    g.add_argument('--cross', type=float, default=2.0,
                   help='size of one cross (grid step), mm (default 2.0: about 47 crosses across a 4x4" hoop)')
    g.add_argument('--cross-small-line', choices=['same'] + list(styles.LINE_STYLES), default='stem',
                   help='--mode cross-outline with crosses smaller than 2 mm: the outline in this line style '
                        'instead of --line (a light line on light small crosses); same = --line (default stem)')
    g.add_argument('--cross-passes', choices=['auto', '2', '4'], default='auto',
                   help='times every arm of a cross is covered: auto = by cross size (default): crosses of '
                        '2 mm and more are bold, smaller ones light, so small holes are not punched over and over; '
                        '4 = each arm sewn 3x plus one pass of the travelling thread, bold like floss; 2 = light, each arm once')
    g.add_argument('--cross-overlap', type=float, default=0.0,
                   help='bold crosses (see --cross-passes; light crosses are sewn exactly on the grid, in shared '
                        'holes, with no tiny steps between crosses): '
                        'every cross reaches this far, mm, past its grid cell on each side, so neighbouring '
                        'crosses overlap: the fabric pulls in under dense stitching and without overlap thin '
                        'bare lines open along the cell edges. Also gives the four crosses around a grid corner '
                        'four needle holes instead of one shared, much punched hole (default 0 = off: neighbouring '
                        'crosses share their corner holes, all on one grid; 0.2 = the old look)')
    g.add_argument('--cross-spread', type=float, default=0.0,
                   help='bold crosses: the three passes of each leg lie side by side this far apart, mm, instead '
                        'of in the same holes, so every leg is wider (like floss strands) and covers more fabric. '
                        'Legs about 1 mm wide; at most 1/5 of the cross size (default 0 = crisp legs, all passes in the same holes; 0.3 = the old look)')
    g.add_argument('--cross-order', choices=['rows', 'cells'], default='rows',
                   help='order of the crosses inside one piece of a colour: rows = row by row (default): along '
                        'each row the "/" legs of all its crosses, then straight back along the same row the '
                        '"\\" legs that close them, the next row starting where the last one ended, so the fabric '
                        'is pulled evenly and the crosses register on the grid; cells = cross by cross (each cross '
                        'finished before the next, in a branching walk over the piece, as before)')
    g.add_argument('--cross-underlay', action=argparse.BooleanOptionalAction, default=False,
                   help='sew a small "+" under every cross (edge middle to edge middle, in the same colour, only '
                        'towards neighbours of the same colour): an "x" leaves the fabric bare at the middles of '
                        'the cell edges, this hides those white specks between crosses (default off)')
    g.add_argument('--cross-min-stitch', type=float, default=0.5,
                   help='no stitch inside the crosses shorter than this, mm (the step from one cross\'s needle '
                        'hole to its neighbour\'s, see --cross-overlap): the stitch before it goes straight '
                        'into the next hole instead. Very short stitches break and knot the thread '
                        '(default 0.5; 0 = keep them; tie-in and tie-off stitches are not affected)')
    g.add_argument('--cross-background', choices=['auto', 'sew'], default='auto',
                   help='crosses in white or in the background colour of the drawing (its "background" layer, '
                        'the fabric): auto = sewn only where they are enclosed by crosses of other colours (a white '
                        'eye, a highlight); white areas open to the outside or to bare fabric are left as fabric '
                        '(default); sew = sew them all (as before)')
    g.add_argument('--cross-cover', type=float, default=0.5,
                   help='a grid cell gets a cross when at least this share of it is coloured (default 0.5)')
    g.add_argument('--cross-travel', type=float, default=10.0,
                   help='separate pieces of one colour closer than this, mm, are joined by travel '
                        'hidden under crosses of a later colour; farther ones get a jump with trim. '
                        '0 = always trim (default 10). --mode cross-lines: gaps between pieces of the line up to '
                        'this are closed with extra crosses while there are more trims than --cross-max-trims')
    g.add_argument('--cross-min-piece', type=int, default=2,
                   help='pieces of one colour with fewer crosses than this take the colour around them, '
                        'so they need no jump and trim (default 2: single crosses; 1 = keep all)')
    g.add_argument('--chart-colors', type=int, default=0,
                   help='cross-stitch charts (.xsd) only: sew the chart with only this many threads. Colours that '
                        'lose their own thread are made as blends of two kept threads (see --shades). Fewer threads = '
                        'fewer colour changes (default: as many as the chart has, every thread is kept; 0 means the same)')
    g.add_argument('--shades', choices=['blend', 'merge'], default='blend',
                   help='when there are fewer threads than colours (--colors, --chart-colors): blend = keep the colours '
                        'that lose their thread as blends of two kept threads, both sewn over the same crosses '
                        '(2 passes each) or, for 3/4 of one thread, every other cross plain (default); '
                        'merge = such a colour takes the nearest kept thread')
    g.add_argument('--chart-blends', choices=['split', 'mixed'], default='split',
                   help='cross-stitch charts (.xsd) only: blends (two threads in one needle in hand embroidery). '
                        'split = every blended cross is sewn once with each thread, both lighter, so both colours '
                        'show like in a hand blend (default; one more thread change per blend); '
                        'mixed = one thread in the mixed colour of the blend')
    g.add_argument('--chart-region', default='', metavar='X,Y,W,H',
                   help='cross-stitch charts (.xsd) only: sew just this part of the chart, in chart cells '
                        '(column, row of the top-left cell, width, height), with crosses of exactly --cross mm. '
                        'For charts bigger than the hoop; the website sets it with a frame you drag over the chart')
    g.add_argument('--chart-erase', default='', metavar='ITEMS',
                   help='cross-stitch charts (.xsd) only: parts of the chart not to sew, separated by ";". '
                        'X,Y,W,H = a rectangle of chart cells (column, row of its top-left cell, width, height); '
                        'cN = thread colour N of the chart palette (0 = first, as python xsdpattern.py lists it). '
                        'Add /x (crosses), /l (back stitches) or /k (french knots), e.g. c3/l or 0,0,5,5/xk, '
                        'to erase only those; without it all three are erased. The website sets it with its chart editor')
    g.add_argument('--cross-as', default='', metavar='ITEMS',
                   help='fewer threads: sew a colour with another thread of the design, in a lighter kind of '
                        'cross, so it needs no thread of its own. Items "#from=#to:style" separated by ";", '
                        '#from = the colour (its design colour, as the thread list shows it), #to = the thread '
                        'that sews it, style = full (a whole cross, the same look as #to), light (a whole cross, '
                        'each arm covered half as often: a lighter tone of #to; crosses smaller than 2 mm are '
                        'light already, then it is the same as full) or half (a half cross "/", only one leg: '
                        'lighter still). E.g. "#f4a0b0=#e03050:half". The website sets it from the thread colours')
    g.add_argument('--cross-merge-de', type=float, default=5.0,
                   help='drawings: colours of the crosses closer than this colour difference (Delta E in Lab) are '
                        'made one thread, the colour with more crosses wins: two threads nobody can tell apart '
                        'cost a thread change and trims. 12 = shades a buyer hardly tells apart become one thread '
                        '(default 5; 0 = off)')
    g.add_argument('--cross-min-colour', type=int, default=15,
                   help='drawings: a colour with fewer crosses than this is sewn in the most alike colour next to '
                        'it: a thread change for a handful of crosses is not worth it (default 15; 0 = keep every '
                        'colour)')
    g.add_argument('--cross-drop-white', action=argparse.BooleanOptionalAction, default=False,
                   help='drawings: no crosses in white and light cream (lightness L* over 88, almost no colour): '
                        'the fabric shows there instead (default off)')
    g.add_argument('--cross-min-island', type=int, default=4,
                   help='drawings: pieces of one colour with fewer crosses than this (crosses touching at a side '
                        'or a corner count as one piece) are cleaned up before sewing: a piece mostly on bare '
                        'fabric is left out, a piece inside other colours takes the most common colour around '
                        'it. Removes single-cross noise (confetti) and the trims it costs (default 4; 0 = off)')
    g.add_argument('--cross-half', choices=['off', 'auto'], default='off',
                   help='half crosses for quiet colours: auto = light, pastel and grey colours (leaves, haze, '
                        'shadows, background) are sewn as half crosses, a single leg along the top leg "\\" '
                        'of the full crosses, and the saturated accent colours as full crosses. About half the '
                        'stitches in the half-cross areas and the accents stand out (default off)')
    g.add_argument('--cross-max-trims', type=int, default=10,
                   help='at most this many jumps with trims inside the colours: when there are more, '
                        'the hidden travel gets longer (up to 4x --cross-travel), then small pieces are '
                        'merged into the colour around them (default 10; 0 = no limit)')
    return ap


# ----------------------------------------------------------------------------
# 1. grid
# ----------------------------------------------------------------------------
def cell_grid(cl, n_colours, ppmm, cell, w_mm, h_mm, cover):
    """Colour of every grid cell, -1 = empty. The grid is centred on the design.
    cl: label map with a 1 mm margin (handfill.label_map).
    Returns (cells (rows, cols), x of grid column 0 in raster mm, y of row 0)."""
    cols = max(1, math.ceil(w_mm / cell - 1e-6))
    rows = max(1, math.ceil(h_mm / cell - 1e-6))
    gx = 1.0 + (w_mm - cols * cell) / 2
    gy = 1.0 + (h_mm - rows * cell) / 2
    h, w = cl.shape
    xs = np.clip(np.round((gx + np.arange(cols + 1) * cell) * ppmm).astype(int), 0, w)
    ys = np.clip(np.round((gy + np.arange(rows + 1) * cell) * ppmm).astype(int), 0, h)
    cells = np.full((rows, cols), -1, np.int32)
    for j in range(rows):
        band = cl[ys[j]:ys[j + 1]]
        for i in range(cols):
            block = band[:, xs[i]:xs[i + 1]]
            filled = block[block >= 0]
            full = cell * cell * ppmm * ppmm
            if len(filled) and len(filled) >= cover * full:
                cells[j, i] = np.bincount(filled, minlength=n_colours).argmax()
    return cells, gx, gy


BACKGROUND_DE = 8.0     # a thread this close (CIE76) to white or to the background colour looks like the fabric


def background_colour(svg_path):
    """fill colour of the first shape in the drawing's "background" layer, or None"""
    import xml.etree.ElementTree as ET
    try:
        root = ET.parse(svg_path).getroot()
    except (ET.ParseError, OSError, TypeError):
        return None

    def find(el, inside):
        if common.local_tag(el.tag) == 'g':
            lab = el.get('{http://www.inkscape.org/namespaces/inkscape}label') or ''
            if el.get('id') == 'background' or lab == 'background':
                inside = True
        c = handfill._color(el)
        if inside and isinstance(c, tuple) and common.local_tag(el.tag) != 'g':
            return c
        for ch in el:
            r = find(ch, inside)
            if r:
                return r
        return None
    return find(root, False)


def drop_background(cells, palette, bg=None):
    """--cross-background auto: crosses in white or in the background colour look like the
    fabric. They are kept only where they are enclosed by crosses of other colours (a white eye,
    a highlight in a petal); a white area that touches bare fabric or the edge of the design
    is the paper of the drawing and is left out."""
    refs = [(255, 255, 255)] + ([tuple(bg)] if bg else [])
    lab = common.rgb_to_lab(np.array(palette, float))
    ref = common.rgb_to_lab(np.array(refs, float))
    d = np.sqrt(((lab[:, None, :] - ref[None]) ** 2).sum(-1)).min(1)
    paper_cols = [c for c in range(len(palette)) if d[c] < BACKGROUND_DE]
    paper = np.isin(cells, paper_cols)
    if not paper.any():
        return cells
    comp, n = ndi.label(paper)                      # 4-connected areas of paper-coloured crosses
    empty = np.pad(cells < 0, 1, constant_values=True)   # bare fabric, and outside the grid
    touch = ndi.binary_dilation(empty)[1:-1, 1:-1]       # cells next to bare fabric (4-neighbours)
    bad = np.unique(comp[touch & paper])
    cells = cells.copy()
    cells[np.isin(comp, bad[bad > 0])] = -1
    return cells


def cross_ties(pts, at_start):
    """tie-in / tie-off stitches of a run of crosses: back and forth along the first / last
    stitch (a -> 0.7 -> 0.2 of the way to the next point, then on), not back into the corner hole
    a: that hole is shared with up to three neighbouring crosses and with other runs that start
    or end there, and every extra hit makes it bigger (pesio.lock goes back to a twice). The
    tie stitches are at least half the first stitch long (0.5 mm on 1.5 mm crosses)"""
    if len(pts) < 2:
        return []
    a, b = (pts[0], pts[1]) if at_start else (pts[-1], pts[-2])
    d = b - a
    if math.hypot(*d) < 0.65:
        return []
    return [a + 0.7 * d, a + 0.2 * d]


def no_short_stitches(pts, min_len):
    """Indices of the points of one run of thread to keep so that no stitch is shorter than
    min_len mm. The short stitches of a cross run are the steps from one cross's own needle
    hole to its neighbour's at a shared grid corner (--cross-overlap gives every cross its own
    holes, 2 x overlap apart) and the step from a travel corner into a cross: the point before
    the step is dropped, so the stitch arriving there goes straight into the next hole (a
    0.4 mm shift at the end of a 2 mm arm, not seen) instead of a tiny stitch that can make the
    thread break or knot. The first and the last point of the run always stay."""
    n = len(pts)
    if min_len <= 0 or n < 3:
        return list(range(n))
    keep = [0]
    for k in range(1, n):
        p = pts[k]
        while len(keep) > 1 and math.hypot(*(p - pts[keep[-1]])) < min_len:
            keep.pop()                      # the previous point moves into this one
        if math.hypot(*(p - pts[keep[-1]])) < min_len and k < n - 1:
            continue                        # right after the start: the start stays, skip this one
        keep.append(k)
    if keep[-1] != n - 1:
        keep.append(n - 1)
    return keep


def fill_small_holes(cells, max_cells=2):
    """Empty cells enclosed by crosses, in holes of at most max_cells, take the most
    common colour around them: a missing cross in a solid area shows as bare fabric."""
    empty = cells < 0
    holes = empty & ndi.binary_fill_holes(~empty)
    if not holes.any():
        return cells
    cells = cells.copy()
    lab, n = ndi.label(holes)
    sizes = np.bincount(lab.ravel())
    for idx in range(1, n + 1):
        if sizes[idx] > max_cells:
            continue
        m = lab == idx
        around = cells[ndi.binary_dilation(m) & ~m]
        around = around[around >= 0]
        if len(around):
            cells[m] = np.bincount(around).argmax()
    return cells


# ----------------------------------------------------------------------------
# 2. route
# ----------------------------------------------------------------------------
# Points are in half-cell units: grid corner (i, j) of the cell grid is (2i, 2j),
# the centre of cell (col i, row j) is (2i + 1, 2j + 1).

def cell_corners(i, j):
    return (2 * i, 2 * j), (2 * i + 2, 2 * j), (2 * i, 2 * j + 2), (2 * i + 2, 2 * j + 2)   # TL TR BL BR


# kind of a cell in a part of a design sewn in several hoopings (hooping.py):
FULL, FWD, BACK = 0, 1, 2   # whole cross; only the bottom "/" leg; only the top "\\" leg
# a half cross "/" on purpose (--cross-as half: a lighter look of a thread): sewn like FWD, but
# it is all there is of that cross, so travel may run only along its "/" leg, which covers it
HALF = 3
# a half cross "\\" on purpose (--cross-half auto): the same leg as the top leg of a full cross
HALF_B = 4
HALFS = (HALF, HALF_B)
SEAM = (FWD, BACK)
CROSS_AS_STYLES = ('full', 'light', 'half')


def parse_cross_as(text):
    """--cross-as "#from=#to:style;..." -> {'#from': ('#to', style)} (lower case hex)"""
    out = {}
    for item in str(text or '').replace(',', ';').split(';'):
        item = item.strip()
        if not item:
            continue
        m = re.fullmatch(r'(#?[0-9a-fA-F]{6})\s*=\s*(#?[0-9a-fA-F]{6})\s*(?::\s*(\w+))?', item)
        if not m:
            raise SystemExit(f'--cross-as: cannot read "{item}" (want #from=#to:style)')
        a, b, st = m.group(1), m.group(2), (m.group(3) or 'full').lower()
        if st not in CROSS_AS_STYLES:
            raise SystemExit(f'--cross-as: style must be one of {", ".join(CROSS_AS_STYLES)}, not "{st}"')
        a, b = '#' + a.lstrip('#').lower(), '#' + b.lstrip('#').lower()
        if a != b:
            out[a] = (b, st)
    # a chain (a -> b, b -> c): a goes straight to c, with the lighter of the styles
    for a in list(out):
        b, st = out[a]
        seen = {a}
        while b in out and b not in seen:
            seen.add(b)
            b2, st2 = out[b]
            st = max(st, st2, key=CROSS_AS_STYLES.index)
            b = b2
        out[a] = (b, st)
    return {a: v for a, v in out.items() if v[0] != a}


def cell_sequence(i, j, e, passes, kind=FULL, underlay=False, spread=False):
    # underlay: False, or the sides (subset of 'LRTB') that have a cross of the same colour
    """Closed walk through cell (i, j) from grid corner e back to e that covers each
    half-arm exactly `passes` times; "/" is sewn first, "\\" ends on top.
    kind FWD / BACK: a half cross on a seam between two hoopings, only "/" (from BL
    or TR) or only "\\" (from TL or BR), sewn back and forth along the same holes.
    underlay: a "+" (edge middles through the centre) is sewn at the first visit of the
    centre, before the "\\" leg (and before "/" too when entering on "\\").
    spread (bold full crosses): the three passes of each leg are meant to lie side by
    side; each leg gets a corner visited twice in a row where the needle steps across.
    Returns (points, lanes): lane -1 / 0 / +1 is the side of the leg a corner visit
    belongs to (see cell_offsets), 0 for everything else."""
    tl, tr, bl, br = cell_corners(i, j)
    c = (2 * i + 1, 2 * j + 1)
    if kind != FULL:                        # FWD, BACK, HALF: one leg back and forth
        e2 = {bl: tr, tr: bl, tl: br, br: tl}[e]
        seq = [e, e2, e, e2, e] if passes == 4 else [e, e2, e]
        return seq, [0] * len(seq)
    spread = spread and passes == 4
    if e in (bl, tr):                       # entering on the "/" leg
        e2 = tr if e == bl else bl
        b1, b2 = tl, br
        if spread:
            seq = [e, e2, e2, e, e, e2, c, b1, b2, b2, b1, b1, b2, c, e]
            lanes = [-1, -1, 0, 0, 1, 1, 0, -1, -1, 0, 0, 1, 1, 0, 0]
        elif passes == 4:
            seq = [e, e2, e, e2, c, b1, b2, b1, b2, c, e]
        else:
            seq = [e, e2, c, b1, b2, c, e]
    else:
        e2 = br if e == tl else tl          # entering on the "\\" leg
        b1, b2 = bl, tr
        if spread:
            seq = [e, c, b1, b2, b2, b1, b1, b2, c, e2, e, e, e2, c, e]
            lanes = [0, 0, -1, -1, 0, 0, 1, 1, 0, -1, -1, 1, 1, 0, 0]
        elif passes == 4:
            seq = [e, c, b1, b2, b1, b2, c, e2, e, e2, c, e]
        else:
            seq = [e, c, b1, b2, c, e2, c, e]
    if not spread:
        lanes = [0] * len(seq)
    if underlay:
        # arms of the "+" only towards crosses of the same colour: towards empty fabric or
        # another colour the stub would show past the edge of the "x"
        sides = 'LRTB' if underlay is True else underlay
        mid = {'L': (2 * i, 2 * j + 1), 'R': (2 * i + 2, 2 * j + 1), 'T': (2 * i + 1, 2 * j), 'B': (2 * i + 1, 2 * j + 2)}
        ins = []
        for axis in ('LR', 'TB'):
            arms = [mid[a] for a in axis if a in sides]
            if arms:
                ins += arms + [c]
        k = seq.index(c)
        seq[k + 1:k + 1] = ins
        lanes[k + 1:k + 1] = [0] * len(ins)
    return seq, lanes


def cell_offsets(i, j, seq, lanes, geo):
    """Small shifts (half-cell units) of the points of cell_sequence(): every corner and
    edge middle moves `ov` outwards (crosses overlap their neighbours), and a corner
    visit on lane -1 / +1 moves `fan` across its leg, so the three passes of a bold leg
    lie side by side (a wider leg, like floss strands) instead of in the same holes."""
    ov, fan = geo
    c = (2 * i + 1, 2 * j + 1)
    h = fan / math.sqrt(2)
    out = []
    for p, lane in zip(seq, lanes):
        ux, uy = p[0] - c[0], p[1] - c[1]
        dx, dy = ux * ov, uy * ov
        if lane and ux and uy:
            # across the leg: "/" (ux = -uy) runs along (1, -1), so across is (1, 1); "\\" across is (1, -1)
            nx, ny = (1, 1) if ux == -uy else (1, -1)
            dx += lane * h * nx
            dy += lane * h * ny
        out.append((dx, dy))
    return out


def corner_ok(kinds, i, j, p):
    """can the thread enter cell (i, j) at grid corner p? (half crosses only at the
    ends of their one leg)"""
    k = 0 if kinds is None else kinds[j, i]
    if k == FULL:
        return True
    tl, tr, bl, br = cell_corners(i, j)
    return p in ((bl, tr) if k in (FWD, HALF) else (tl, br))     # BACK, HALF_B: the "\\" leg


def cell_entries(kinds, i, j):
    return [q for q in cell_corners(i, j) if corner_ok(kinds, i, j, q)]


def cells_at(p, rows, cols):
    """grid cells (col, row) that have grid corner p as a corner"""
    ci, cj = p[0] // 2, p[1] // 2
    return [(i, j) for i, j in ((ci - 1, cj - 1), (ci, cj - 1), (ci - 1, cj), (ci, cj))
            if 0 <= i < cols and 0 <= j < rows]


def sew_piece(own, done, start, entry, passes, kinds=None, geo=None, offs=None, underlay=False):
    """Depth-first walk over the touching cells of `own` (bool rows x cols) from cell
    `start`, entering at grid corner `entry`. Every cell is sewn by cell_sequence();
    whenever the needle is at a grid corner, the not yet sewn cells around that
    corner are sewn first (each returns to the corner). Iterative, so large pieces
    do not hit the recursion limit (Pyodide has a small stack).
    Marks the cells in `done`; returns the points, starting with `entry`.
    geo (overlap, spread) in half-cell units: the shift of every point is appended to `offs`."""
    rows, cols = own.shape
    out = [entry]
    done[start[1], start[0]] = True
    kind = (lambda q: FULL if kinds is None else kinds[q[1], q[0]])
    # passes: one number, or one per cell (a blend's share of a cross is 2 passes)
    npass = (lambda q: passes) if np.isscalar(passes) else (lambda q: int(passes[q[1], q[0]]))

    def frame(q, p):
        k = kind(q)
        ul = False
        if underlay and k == FULL:
            i, j = q
            ul = ''.join(a for a, (di, dj) in zip('LRTB', ((-1, 0), (1, 0), (0, -1), (0, 1)))
                         if 0 <= i + di < cols and 0 <= j + dj < rows and own[j + dj, i + di]) or False
        seq, lanes = cell_sequence(q[0], q[1], p, npass(q), k, ul, bool(geo and geo[1]))
        return [seq, 0, None, cell_offsets(q[0], q[1], seq, lanes, geo) if geo else None]

    shifted = offs is not None and geo is not None and any(geo)
    stack = [frame(start, entry)]
    if offs is not None:
        offs.append(stack[0][3][0] if geo else (0.0, 0.0))
    while stack:
        f = stack[-1]
        seq, k = f[0], f[1]
        p = seq[k]
        if f[2] is None:
            f[2] = [] if p[0] % 2 or p[1] % 2 else [q for q in cells_at(p, rows, cols)
                                        if own[q[1], q[0]] and not done[q[1], q[0]]
                                        and corner_ok(kinds, q[0], q[1], p)]
        kids = f[2]
        while kids and done[kids[-1][1], kids[-1][0]]:
            kids.pop()
        if kids:
            q = kids.pop()
            done[q[1], q[0]] = True
            stack.append(frame(q, p))
            if shifted:                 # step into the kid's own hole at this corner
                out.append(p)
                offs.append(stack[-1][3][0])
            continue
        f[1] = k + 1
        if f[1] == len(seq):
            stack.pop()
            if shifted and stack:       # back into the parent's own hole
                g = stack[-1]
                out.append(g[0][g[1]])
                offs.append(g[3][g[1]])
            continue
        out.append(seq[f[1]])
        if offs is not None:
            offs.append(f[3][f[1]] if geo else (0.0, 0.0))
        f[2] = None
    return out


# a step along a cell edge between two half crosses of the thread (see hidden_path): "/" legs
# never share a hole with the next row of "/", so a field of half crosses needs a short step
# from one diagonal to the next. It shows a little (one pass, one cell long), so it costs more
# than hidden travel but it is far better than a trim
EDGE_COST = 1.5


def row_runs(own):
    """rows of crosses: [(row, first col, last col)] of every run of touching cells of a row"""
    runs = []
    for j in range(own.shape[0]):
        row = np.concatenate([[False], own[j], [False]]).astype(np.int8)
        d = np.diff(row)
        for a, b in zip(np.flatnonzero(d == 1).tolist(), np.flatnonzero(d == -1).tolist()):
            runs.append((j, a, b - 1))
    return runs


def run_sequence(j, i0, i1, legs, turned=False):
    """A row of crosses (row j, cells i0..i1) sewn the way a hand embroiderer does it:
    there along the row the "/" legs, back along the same row the "\\" legs on top.
    Each leg is `legs` stitches (odd) between its two corners; between two crosses the thread
    goes corner -> centre -> corner along the next cross's other leg (covered by it later on the
    way there, already under it on the way back), so every half-arm gets legs + 1 passes, like a
    cross of the cross-by-cross walk (the first cross's two left half-arms only `legs`).
    Starts at the bottom left corner of the row and ends at its top left corner; turned: the
    same turned 180 degrees (starts top right, ends bottom right), which keeps "/" and "\\"
    as they are."""
    t = lambda k: (2 * k, 2 * j)
    b = lambda k: (2 * k, 2 * j + 2)
    c = lambda k: (2 * k + 1, 2 * j + 1)
    seq = [b(i0)]
    for k in range(i0, i1 + 1):                    # there: "/" of cell k is b(k) - t(k + 1)
        for n in range(legs):
            seq.append(t(k + 1) if n % 2 == 0 else b(k))
        if k < i1:
            seq += [c(k + 1), b(k + 1)]
    seq += [c(i1), b(i1 + 1)]
    for k in range(i1, i0 - 1, -1):                # back: "\\" of cell k is t(k) - b(k + 1)
        for n in range(legs):
            seq.append(t(k) if n % 2 == 0 else b(k + 1))
        if k > i0:
            seq += [c(k - 1), b(k)]
    if turned:
        sx, sy = 2 * i0 + 2 * i1 + 2, 4 * j + 2
        seq = [(sx - x, sy - y) for x, y in seq]
    return seq


def rows_ok(own, passes, kinds=None, geo=None, underlay=False):
    """can this piece be sewn row by row (whole crosses, one cross thickness, on the grid)?"""
    if underlay or (geo and any(geo)):
        return False
    if kinds is not None and (kinds[own] != FULL).any():
        return False
    if not np.isscalar(passes):
        v = np.unique(passes[own])
        if len(v) != 1:
            return False
        passes = int(v[0])
    return int(passes) in (2, 4)


def sew_piece_rows(own, done, entry, passes):
    """Row by row walk over the touching cells of `own` (one piece) from grid corner `entry`
    (see run_sequence): the next row is always the one whose start is nearest, so the rows
    follow one another up or down the piece; the thread gets to it along the legs of the
    piece's crosses (hidden_path). Marks the cells in `done`; returns the points from `entry`."""
    if not np.isscalar(passes):
        passes = int(np.unique(passes[own])[0])
    legs = int(passes) - 1
    runs = row_runs(own & ~done)
    out = [entry]
    pos = entry
    while runs:
        best = None
        for n, (j, i0, i1) in enumerate(runs):
            for turned, st in ((False, (2 * i0, 2 * j + 2)), (True, (2 * i1 + 2, 2 * j))):
                d = (st[0] - pos[0]) ** 2 + (st[1] - pos[1]) ** 2
                key = (d, j, i0, turned)
                if best is None or key < best[0]:
                    best = (key, n, turned, st)
        _, n, turned, st = best
        j, i0, i1 = runs.pop(n)
        if st != pos:
            # along the crosses of the piece: not yet sewn ones cover the thread, sewn ones
            # take it in their own holes
            cost = np.where(own, np.where(done, 1.5, 1.0), np.inf)
            path = hidden_path(pos, cost, {st}, math.inf)
            out += path if path else [st]
        done[j, i0:i1 + 1] = True
        seq = run_sequence(j, i0, i1, legs, turned)
        out += seq[1:]
        pos = seq[-1]
    return out


def hidden_path(p, cost, targets, budget, kinds=None, edge_ok=None):
    """Cheapest walk from grid corner p to a corner in `targets`, moving corner ->
    centre -> corner through cells with a finite cost[row, col] (cells of crosses
    sewn later, which cover the thread, and crosses of this colour already sewn,
    where the thread lies in the same holes). Total cost at most `budget`.
    edge_ok: cells (bool rows x cols) whose edges may be followed too: a step from a grid corner
    to the next one along an edge both of whose cells are in edge_ok (half crosses, EDGE_COST).
    Returns the points after p, or None."""
    if budget <= 0:
        return None
    rows, cols = cost.shape
    best = {p: 0.0}
    prev = {p: None}
    heap = [(0.0, p)]
    while heap:
        d, a = heapq.heappop(heap)
        if d > best.get(a, math.inf):
            continue
        if a in targets and a != p:
            path = [a]
            while prev[path[-1]] is not None:
                a2, centre = prev[path[-1]]
                path += [centre, a2] if centre is not None else [a2]
            return path[::-1][1:]
        if edge_ok is not None:
            x, y = a
            for dx, dy in ((2, 0), (-2, 0), (0, 2), (0, -2)):
                b = (x + dx, y + dy)
                # the two cells on either side of the edge a-b
                if dx:
                    i = min(x, b[0]) // 2
                    sides = ((i, y // 2 - 1), (i, y // 2))
                else:
                    j = min(y, b[1]) // 2
                    sides = ((x // 2 - 1, j), (x // 2, j))
                if not all(0 <= i_ < cols and 0 <= j_ < rows and edge_ok[j_, i_] for i_, j_ in sides):
                    continue
                nd = d + EDGE_COST
                if nd <= budget + 1e-9 and nd < best.get(b, math.inf):
                    best[b] = nd
                    prev[b] = (a, None)
                    heapq.heappush(heap, (nd, b))
        for i, j in cells_at(a, rows, cols):
            w = cost[j, i]
            if not np.isfinite(w):
                continue
            ends = cell_corners(i, j)
            if kinds is not None and kinds[j, i] != FULL:
                # a half cross on a hooping seam: travel only along its other leg, which the other
                # hooping sews on top ("\\" of a "/" cell) or which is sewn already ("/" of a "\\" cell);
                # a half cross on purpose (HALF): only along its one leg "/", the only cover there is
                tl, tr, bl, br = ends
                ends = (tl, br) if kinds[j, i] in (FWD, HALF_B) else (bl, tr)
                if a not in ends:
                    continue
            for b in ends:
                nd = d + w
                if b != a and nd <= budget + 1e-9 and nd < best.get(b, math.inf):
                    best[b] = nd
                    prev[b] = (a, (2 * i + 1, 2 * j + 1))
                    heapq.heappush(heap, (nd, b))
    return None


def under_later(grid, hex_, budget_mm, own_ok=True):
    """for a line sewn in thread hex_ right after the crosses of that colour (cross-outline):
    hide(a, b) -> a path in mm from point a to point b that runs, like the travel between
    crosses, along the arms of crosses sewn later (they cover it) or of this colour (same
    holes; not when own_ok is False: a line in another thread, e.g. a darker one, would show
    on them), at most budget_mm long under them; None when there is none. grid: args.cross_grid."""
    cells, order, cell = grid['cells'], grid['order'], grid['cell']
    gx, gy, kinds = grid['gx'], grid['gy'], grid['kinds']
    hexes = grid['hexes']
    mine = [c for c in order if hexes[c] == hex_]
    if not mine:
        return None
    k = max(order.index(c) for c in mine)
    later = np.isin(cells, order[k + 1:])
    own = np.isin(cells, mine) if own_ok else np.zeros(cells.shape, bool)
    cost = np.where(later, 1.0, np.where(own, OWN_COST, np.inf))
    if kinds is not None:
        cost = np.where(kinds != FULL, np.inf, cost)
    rows, cols = cells.shape
    budget = budget_mm / (cell * math.sqrt(2))
    half = cell / 2

    def corners(p):
        """grid corners of the cell under point p (mm) that touch a usable cell, nearest first"""
        i, j = int(math.floor((p[0] - gx) / cell)), int(math.floor((p[1] - gy) / cell))
        out = []
        for di in (0, 1):
            for dj in (0, 1):
                q = (2 * (i + di), 2 * (j + dj))
                if any(np.isfinite(cost[b, a]) for a, b in cells_at(q, rows, cols)):
                    d = math.hypot(gx + q[0] * half - p[0], gy + q[1] * half - p[1])
                    out.append((d, q))
        return [q for _, q in sorted(out)]

    def hide(a, b):
        ta = corners(b)
        if not ta:
            return None
        for s0 in corners(a):
            if s0 in ta:
                path = []
            else:
                path = hidden_path(s0, cost, set(ta), budget)
                if path is None:
                    continue
            pts = [np.asarray(a, float)] + [np.array([gx + q[0] * half, gy + q[1] * half]) for q in [s0] + path]
            pts.append(np.asarray(b, float))
            return np.array(pts)
        return None
    return hide


def merge_specks(cells, min_cells):
    """Pieces of one colour smaller than min_cells crosses take the most common colour
    around them (they would each need a jump and a trim); lone specks on empty
    fabric stay."""
    if min_cells <= 1:
        return cells
    cells = cells.copy()
    ring = np.ones((3, 3), int)
    for _ in range(3):
        changed = False
        for c in np.unique(cells[cells >= 0]).tolist():
            comp, n = ndi.label(cells == c, structure=ring)
            if n == 0:
                continue
            sizes = np.bincount(comp.ravel())
            for idx in np.flatnonzero(sizes < min_cells):
                if idx == 0:
                    continue
                m = comp == idx
                around = cells[ndi.binary_dilation(m, structure=ring) & ~m]
                around = around[(around >= 0) & (around != c)]
                if len(around):
                    cells[m] = np.bincount(around).argmax()
                    changed = True
        if not changed:
            break
    return cells


# sew_cells: pieces of one colour that cost less than this (crosses x colour difference to the
# colour around them) take that colour, tried in turn until the trims fit --cross-max-trims
MERGE_COSTS = (25, 50, 100, 200, 400)


def merge_cheap_pieces(cells, lab, limit):
    """Fewer pieces for fewer trims, losing as little of the picture as possible: a piece of one
    colour whose crosses x colour difference (Delta E) to the most alike colour touching it is
    under limit takes that colour. A big piece of a near-identical grey goes before a small piece
    of a dark line on a light leaf. The last piece of a colour is kept (no colour disappears);
    pieces alone on the fabric stay."""
    cells = cells.copy()
    ring = np.ones((3, 3), int)
    for _ in range(3):
        changed = False
        for c in np.unique(cells[cells >= 0]).tolist():
            comp, n = ndi.label(cells == c, structure=ring)
            if n <= 1:
                continue
            sizes = np.bincount(comp.ravel())
            cand = []
            for idx in range(1, n + 1):
                m = comp == idx
                around = cells[ndi.binary_dilation(m, structure=ring) & ~m]
                around = np.unique(around[(around >= 0) & (around != c)])
                if not len(around):
                    continue
                de = np.sqrt(((lab[around] - lab[c]) ** 2).sum(-1))
                k = int(np.argmin(de))
                cand.append((sizes[idx] * float(de[k]), idx, int(around[k])))
            left = n
            for cost, idx, to in sorted(cand):
                if cost >= limit or left <= 1:
                    break
                cells[comp == idx] = to
                left -= 1
                changed = True
        if not changed:
            break
    return cells


def colour_route(cells, colour, later, pos, passes, budget, kinds=None, geo=None, underlay=False, own=None,
                 order='cells'):
    """All crosses of one colour as pieces of continuous thread:
    [[(point, kind, shift), ...], ...], kind 'start', 'cross' or 'travel'; shift: small
    offset of the point in half-cell units (see cell_offsets). pos: last point or None.
    own: the cells of the thread when it is not just cells == colour (blends);
    passes: one number or one per cell.
    kinds: FULL / FWD / BACK per cell (half crosses on hooping seams), None = all full;
    travel crosses a half cross only along its other leg (see hidden_path).
    order: 'rows' sews every piece that allows it row by row (sew_piece_rows), 'cells' cross by cross."""
    rows, cols = cells.shape
    own = cells == colour if own is None else own
    half = np.zeros(cells.shape, bool) if kinds is None else np.isin(kinds, SEAM)
    hk = None if kinds is None else np.isin(kinds, HALFS)
    edge_ok = None if hk is None or not (own & hk).any() else own & hk
    done = np.zeros_like(own)
    comp, n = ndi.label(own, structure=np.ones((3, 3), int))

    def corners_of(mask):
        js, is_ = np.nonzero(mask)
        pts = set()
        for i, j in zip(is_.tolist(), js.tolist()):
            pts.update(cell_entries(kinds, i, j))
        return pts

    def nearest_start(pos):
        js, is_ = np.nonzero(own & ~done)
        best = None
        for i, j in zip(is_.tolist(), js.tolist()):
            for q in cell_entries(kinds, i, j):
                d = 0 if pos is None else (q[0] - pos[0]) ** 2 + (q[1] - pos[1]) ** 2
                key = (d, q[1], q[0])
                if best is None or key < best[0]:
                    best = (key, (i, j), q)
        return best[1], best[2]

    pieces = []
    piece = None
    while (own & ~done).any():
        path = None
        if piece is not None and budget > 0:
            cost = np.where(half & (cells >= 0), 1.0, np.where(later, 1.0, np.where(done, OWN_COST, np.inf)))
            path = hidden_path(pos, cost, corners_of(own & ~done), budget, kinds, edge_ok)
        if path:
            piece += [(q, 'travel', (0.0, 0.0)) for q in path]
            entry = path[-1]
            start = next(q for q in cells_at(entry, rows, cols) if own[q[1], q[0]] and not done[q[1], q[0]]
                         and corner_ok(kinds, q[0], q[1], entry))
        else:
            start, entry = nearest_start(pos)
            piece = [(entry, 'start', (0.0, 0.0))]
            pieces.append(piece)
        offs = []
        mine = comp == comp[start[1], start[0]]
        if order == 'rows' and rows_ok(mine, passes, kinds, geo, underlay):
            pts = sew_piece_rows(mine, done, entry, passes)
            offs = [(0.0, 0.0)] * len(pts)
        else:
            pts = sew_piece(mine, done, start, entry, passes, kinds, geo, offs, underlay)
        if piece[-1][1] == 'start':
            piece[-1] = (entry, 'start', offs[0])
        piece += [(q, 'cross', o) for q, o in zip(pts[1:], offs[1:])]
        pos = pts[-1]
    return pieces, pos


# a thread change (the machine stops, the thread is changed by hand) counts as this many trims
STOP_COST = 2.0
GREEDY_MAX = 16     # colour_order: greedy order for up to this many colours (above: light to dark)


def backstitch_cells(lines, knots, shape):
    """{colour: set of (i, j)}: the cells under the back stitches and knots of each colour.
    A back stitch along a cell edge lies on both cells beside it, a slanted one on the cells
    it crosses; the end points (shared corners, needle holes of the crosses) do not count."""
    rows, cols = shape
    out = {}
    eps = 1e-6
    for x1, y1, x2, y2, c in lines:
        s = out.setdefault(c, set())
        n = max(2, int(math.ceil(max(abs(x2 - x1), abs(y2 - y1)) * 4)))
        for k in range(1, n):
            t = k / n
            x, y = x1 + (x2 - x1) * t, y1 + (y2 - y1) * t
            for i in {math.floor(x - eps), math.floor(x + eps)}:
                for j in {math.floor(y - eps), math.floor(y + eps)}:
                    if 0 <= i < cols and 0 <= j < rows:
                        s.add((i, j))
    for x, y, c in knots:
        s = out.setdefault(c, set())
        for i in range(math.floor(x - 0.5), math.floor(x + 0.5) + 1):
            for j in range(math.floor(y - 0.5), math.floor(y + 0.5) + 1):
                if 0 <= i < cols and 0 <= j < rows:
                    s.add((i, j))
    return out


def backstitch_needs(cells, bs_cells):
    """{colour: frozenset of cross colours under its back stitches}: the back stitches of a
    colour can follow its own crosses in the same thread (no stop) once these are sewn."""
    return {c: frozenset(int(cells[j, i]) for i, j in pts if cells[j, i] >= 0) for c, pts in bs_cells.items()}


def stops_for(order, needs, solo=()):
    """thread changes that back stitches add to a cross colour order: one for each colour whose
    back stitches cannot follow its crosses right away (crosses under them still to come)."""
    done, extra = set(), 0
    for c in order:
        done.add(c)
        if c in needs and (c in solo or not needs[c] <= done):
            extra += 1
    return extra


def order_for_backstitch(order, needs, solo=(), rank=None):
    """Local search on a cross colour order (too many colours for the exact search): move
    single colours so that more back stitch colours follow their own crosses, each move
    must save a thread change; on a tie keep the order closest to the given one."""
    order = list(order)
    rank = rank or {c: n for n, c in enumerate(order)}

    def inv(o):
        return sum(1 for a in range(len(o)) for b in range(a + 1, len(o)) if rank[o[a]] > rank[o[b]])

    best = (stops_for(order, needs, solo), inv(order))
    for _ in range(4 * len(order)):
        improved = None
        for a in range(len(order)):
            for b in range(len(order)):
                if a == b:
                    continue
                o = order[:a] + order[a + 1:]
                o.insert(b, order[a])
                key = (stops_for(o, needs, solo), inv(o))
                if key[0] < best[0] and (improved is None or key < improved[0]):
                    improved = (key, o)
        if improved is None:
            break
        best, order = improved
    return order


def colour_order(cells, light_to_dark, passes, budget, max_search=6, kinds=None, needs=None, solo=(), masks=None):
    """Sewing order of the colours. The crosses do not overlap, so the order only
    decides which colours can hide travel under the ones sewn after them: pick the
    order with the fewest pieces (= trims), on a tie the one closest to light ->
    dark. Exact search over subsets (k * 2^(k-1) routes) up to max_search colours.
    needs: {colour: cross colours under its back stitches} (see backstitch_needs): a colour
    whose back stitches can follow its crosses saves a thread change (STOP_COST trims);
    solo: colours whose back stitches never share their thread;
    masks: {colour: (cells of its thread, function(later colours) -> (passes, kinds))} when
    not cells == colour (threads of blends, see sew_cells)."""
    k = len(light_to_dark)
    needs = needs or {}
    if k <= 1:
        return light_to_dark
    if budget <= 0 or (k > max_search and (needs or k > GREEDY_MAX)):
        return order_for_backstitch(light_to_dark, needs, solo) if needs else light_to_dark
    rank = {c: n for n, c in enumerate(light_to_dark)}
    full = frozenset(light_to_dark)
    memo = {}

    def pieces(c, later):
        key = (c, later)
        if key not in memo:
            if masks is None:
                memo[key] = len(colour_route(cells, c, np.isin(cells, list(later)), None, passes, budget, kinds)[0])
            else:
                lm = np.zeros(cells.shape, bool)
                for d in later:
                    lm |= masks[d][0]
                p_c, k_c = masks[c][1](later)
                memo[key] = len(colour_route(cells, c, lm, None, p_c, budget, k_c, own=masks[c][0])[0])
        return memo[key]

    if k > max_search:
        # too many colours for the exact search: greedy from the end. The last colour can hide
        # nothing, so it is the one in the fewest pieces on its own; then the one in the fewest
        # pieces with those after it, and so on: the most fragmented colours go first and hide
        # their travel under all the rest. On a tie the darker goes later. Kept only when it
        # needs fewer trims than light to dark
        tail, rest = [], list(light_to_dark)
        while rest:
            later = frozenset(tail)
            c = min(rest, key=lambda c: (pieces(c, later), -rank[c]))
            tail.insert(0, c)
            rest.remove(c)

        def cost(order):
            return sum(pieces(c, frozenset(order[i + 1:])) for i, c in enumerate(order))
        return tail if cost(tail) < cost(list(light_to_dark)) else list(light_to_dark)

    # best[R] = (cost, order) for sewing the set R first, everything else after it
    best = {frozenset(): (0.0, [])}
    for size in range(1, k + 1):
        nxt = {}
        for R, (cost, seq) in best.items():
            for c in light_to_dark:
                if c in R:
                    continue
                later = full - R - {c}
                # dark thread hidden under lighter crosses shows a little: tiny penalty per inversion
                inv = sum(1 for d in later if rank[d] < rank[c])
                v = cost + pieces(c, later) + 0.01 * inv
                if c in needs and (c in solo or not needs[c] <= full - later):
                    v += STOP_COST
                R2 = R | {c}
                if R2 not in nxt or v < nxt[R2][0] - 1e-9:
                    nxt[R2] = (v, seq + [c])
        best = nxt
    return best[full][1]



def backstitch_routes(lines, knots, cell, gx, gy, lab, pos=None, max_len=2.5):
    """Back stitches and french knots of a chart as running stitch, one thread per
    colour (light to dark): [(colour, [piece, ...])], piece = [(x_mm, y_mm), ...].
    Each connected group of lines is one continuous run (lines that end in more
    than two places are partly sewn twice, along the same holes); long straight
    stitches are split to max_len."""
    import networkx as nx
    by_colour = {}
    for x1, y1, x2, y2, c in lines:
        a, b = (int(round(x1 * 2)), int(round(y1 * 2))), (int(round(x2 * 2)), int(round(y2 * 2)))
        if a != b:
            by_colour.setdefault(c, [[], []])[0].append((a, b))
    for x, y, c in knots:
        by_colour.setdefault(c, [[], []])[1].append((x, y))

    def mm(q):
        return (gx + q[0] * cell / 2, gy + q[1] * cell / 2)

    out = []
    for c in sorted(by_colour, key=lambda c: -lab[c][0]):
        segs, kn = by_colour[c]
        G = nx.Graph()
        G.add_edges_from(segs)
        runs = []
        for comp in nx.connected_components(G):
            H = G.subgraph(comp).copy()
            if not nx.is_eulerian(H) and not nx.has_eulerian_path(H):
                H = nx.eulerize(H)
            src = None
            if not nx.is_eulerian(H):
                src = next(n for n in H if H.degree(n) % 2)
            edges = list(nx.eulerian_path(H, source=src))
            path = [edges[0][0]] + [v for _, v in edges]
            pts = [mm(path[0])]
            for q in path[1:]:
                a, b = np.array(pts[-1]), np.array(mm(q))
                n = max(1, math.ceil(math.hypot(*(b - a)) / max_len - 1e-9))
                pts += [tuple(a + (b - a) * k / n) for k in range(1, n + 1)]
            runs.append(pts)
        r = 0.8
        for x, y in kn:
            # two five-point stars on a 1.6 mm circle (chords 1.3-1.5 mm, each hole used
            # once), as crewel._knot: the old 0.45 mm star into one centre hole made the
            # thread fray and the top thread form loops on the back
            p = np.array((gx + x * cell, gy + y * cell))
            star = [tuple(p + r * np.array((math.cos(a), math.sin(a))))
                    for a1 in (math.pi / 2, math.pi / 2 + 3 * math.pi / 5)
                    for a in (a1 + j * 4 * math.pi / 5 for j in range(6))]
            runs.append(star)
        # nearest-neighbour order, each run may be sewn in either direction
        ordered = []
        while runs:
            if pos is None:
                k, rev = 0, False
            else:
                best = None
                for i, rr in enumerate(runs):
                    for rev, q in ((False, rr[0]), (True, rr[-1])):
                        d = (q[0] - pos[0]) ** 2 + (q[1] - pos[1]) ** 2
                        if best is None or d < best[0]:
                            best = (d, i, rev)
                _, k, rev = best
            rr = runs.pop(k)
            rr = rr[::-1] if rev else rr
            ordered.append(rr)
            pos = rr[-1]
        out.append((c, ordered))
    return out

# ----------------------------------------------------------------------------
# 3. build
# ----------------------------------------------------------------------------
def build(args):
    cell = float(args.cross)
    if not 1.0 <= cell <= 5.0:
        raise SystemExit('--cross must be between 1 and 5 mm')
    passes = common.cross_passes(args, cell)
    cover = min(1.0, max(0.05, float(args.cross_cover)))
    ppmm = min(float(args.ppmm), 12.0)
    groups = getattr(args, 'groups', None) or handfill.fill_groups(args.input, args.fills_layer)
    under = getattr(args, 'under_polys', None)
    if under is None:
        # the fills layer leaves gaps where the drawing has lines; in a grid of crosses those gaps
        # become stair-steps of missing crosses (bare fabric lines), so the colours are grown
        # under the outlines even when the outlines are not sewn
        try:
            under, _ = raster.outline_polygons(args.input, args.layer)
            under = list(under) or None
        except SystemExit:
            under = None
    cl, palette, w_mm, h_mm, _ = handfill.label_map(groups, args.size, ppmm, shade_count(args),
                                                    args.min_area, args.grow, args.seed,
                                                    getattr(args, 'bbox', None), under,
                                                    white_inside=handfill.white_inside(args))
    grid, gx, gy = cell_grid(cl, len(palette), ppmm, cell, w_mm, h_mm, cover)
    grid = fill_small_holes(grid)
    if getattr(args, 'cross_background', 'sew') == 'auto' and not common.fabric_dark(getattr(args, 'fabric', 'light')):
        # a background that is a colour of the picture (sewn as a fill) is not the fabric
        bg = None if handfill.background_sewn(args.input, args.fills_layer) else background_colour(args.input)
        grid = drop_background(grid, palette, bg)
    drawn = palette             # the colours of the label map cl
    grid, palette = clean_grid(grid, palette, args)
    if not (grid >= 0).any():
        raise SystemExit('nothing to embroider in the fills layer (try a smaller --cross)')
    grid, palette, blends = svg_shades(grid, palette, args)
    args.half_colours = half_colours(grid, palette, args)
    res = sew_cells(args, grid, palette, cell, passes, ppmm, gx, gy, w_mm, h_mm, cl.shape, blends=blends)
    fab = common.fabric_rgb(getattr(args, 'fabric', 'light'))
    shown = np.where(res[4][..., None], res[5], np.array(fab, np.uint8))     # the crosses on the fabric
    res[3]['readability'] = round(readability(cl, drawn, shown, ppmm, cell, fab), 3)
    return res


# --cross-drop-white: colours lighter than this L* with less chroma than WHITE_CHROMA are fabric
WHITE_L, WHITE_CHROMA = 88.0, 12.0


def merge_close_colours(grid, palette, de):
    """colours of the grid closer than de (Delta E 1976 in Lab) become one: the colour with
    more crosses takes the other's crosses (repeated until no pair is that close)"""
    grid = grid.copy()
    lab = common.rgb_to_lab(np.array(palette, float))
    while True:
        used = [c for c in range(len(palette)) if (grid == c).any()]
        best = None
        for a in used:
            for b in used:
                if a < b:
                    d = float(np.linalg.norm(lab[a] - lab[b]))
                    if d < de and (best is None or d < best[0]):
                        best = (d, a, b)
        if best is None:
            return grid
        _, a, b = best
        keep, lose = (a, b) if (grid == a).sum() >= (grid == b).sum() else (b, a)
        grid[grid == lose] = keep


ISLAND_GAP = 2      # clean_islands: a small group with other crosses this many cells away is not alone


def _bridge(filled, piece, ring):
    """does the piece join crosses that fall apart without it (a part of a thin line)?"""
    lab, _ = ndi.label(filled & ~piece, structure=np.ones((3, 3), int))
    return len(np.unique(lab[ring & filled])) > 1


def clean_islands(grid, min_cells):
    """Confetti clean-up. Groups of crosses alone on the fabric (any colours, touching at a side or
    a corner, no other crosses within ISLAND_GAP cells) smaller than min_cells are left out: each would cost a jump and a trim and reads as
    noise. A piece of one colour smaller than min_cells that touches crosses of other colours
    takes the most common colour around it; when it lies mostly on bare fabric (a speck on the
    edge of the motif) it is left out, unless the crosses on both sides of it would fall apart
    without it (a thin stem drawn in two greys becomes one grey instead of breaking)."""
    if min_cells <= 1:
        return grid
    grid = grid.copy()
    ring = np.ones((3, 3), int)
    comp, n = ndi.label(grid >= 0, structure=ring)
    if n:
        sizes = np.bincount(comp.ravel())
        drop = []
        for idx in np.flatnonzero(sizes < min_cells):
            if idx == 0:
                continue
            m = comp == idx
            # a piece of a broken line (a stem the grid cut) has crosses one or two cells away: kept
            if not ((grid >= 0) & ~m & ndi.binary_dilation(m, structure=ring, iterations=ISLAND_GAP)).any():
                drop.append(idx)
        if len(drop) < n:                               # never the whole design
            grid[np.isin(comp, drop)] = -1
    for _ in range(3):
        changed = False
        for c in np.unique(grid[grid >= 0]).tolist():
            comp, n = ndi.label(grid == c, structure=ring)
            if n == 0:
                continue
            sizes = np.bincount(comp.ravel())
            for idx in np.flatnonzero(sizes < min_cells):
                if idx == 0:
                    continue
                m = comp == idx
                if not (grid[m] == c).all():
                    continue
                ringm = ndi.binary_dilation(m, structure=ring) & ~m
                around = grid[ringm]
                other = around[(around >= 0) & (around != c)]
                if not len(other):
                    continue
                if (around < 0).sum() * 2 >= len(around) and not _bridge(grid >= 0, m, ringm):
                    grid[m] = -1                # a speck on the edge of the motif: the fabric shows there
                else:
                    grid[m] = np.bincount(other).argmax()
                changed = True
        if not changed:
            break
    return grid


def clean_grid(grid, palette, args):
    """--cross-drop-white, --cross-merge-de, --cross-min-island on the grid of a drawing"""
    palette = [tuple(int(v) for v in p) for p in palette]
    lab = common.rgb_to_lab(np.array(palette, float))
    if getattr(args, 'cross_drop_white', False) and not common.fabric_dark(getattr(args, 'fabric', 'light')):
        white = [c for c in range(len(palette))
                 if lab[c][0] > WHITE_L and math.hypot(lab[c][1], lab[c][2]) < WHITE_CHROMA]
        if white:
            grid = np.where(np.isin(grid, white), -1, grid)
    de = float(getattr(args, 'cross_merge_de', 0) or 0)
    if de > 0:
        grid = merge_close_colours(grid, palette, de)
    n = int(getattr(args, 'cross_min_island', 0) or 0)
    if n > 1:
        grid = fill_small_holes(clean_islands(grid, n))     # no single bare cells left inside an area
    m = int(getattr(args, 'cross_min_colour', 0) or 0)
    if m > 0:
        grid = rare_colours(grid, palette, m)
    return grid, palette


def rare_colours(grid, palette, min_cells):
    """a colour with fewer than min_cells crosses takes, all its crosses at once, the most alike
    colour touching it (or the most alike colour of the design when none touches it), fewest
    crosses first: a thread change for a handful of crosses is not worth it. One colour is
    always kept."""
    grid = grid.copy()
    lab = common.rgb_to_lab(np.array(palette, float))
    count = np.bincount(grid[grid >= 0], minlength=len(palette))
    ring = np.ones((3, 3), bool)
    for c in np.argsort(count, kind='stable').tolist():
        if not 0 < count[c] < min_cells or (count > 0).sum() <= 1:
            continue
        m = grid == c
        near = np.unique(grid[ndi.binary_dilation(m, structure=ring) & ~m])
        near = [int(x) for x in near if x >= 0 and x != c and count[x] > 0]
        pool = near or [x for x in range(len(palette)) if x != c and count[x] > 0]
        t = min(pool, key=lambda x: (float(np.linalg.norm(lab[x] - lab[c])), x))
        grid[m] = t
        count[t] += count[c]
        count[c] = 0
    return grid


READABLE_DE = 10.0      # colour difference that makes an edge of the picture
READABLE_MIN = 0.80     # below this the crosses lose too much of the drawing (see readability)


def readability(cl, palette, rgb, ppmm, cell, fabric=(255, 255, 255)):
    """How much of the drawing survives as crosses: the share of the drawing's colour edges (two
    colours that differ by more than READABLE_DE, or a colour and the fabric) that have an edge
    between crosses within one cross of them. Small details (an eye, a thin stem, a letter) that
    the grid loses take their edges with them. cl: label map of the fills (-1 = fabric), rgb: the
    crosses on the fabric as a picture in the same frame. 1 = every edge kept."""
    pal = np.vstack([np.array(palette, float), np.array(fabric, float)])
    src = common.rgb_to_lab(pal)[np.where(cl >= 0, cl, len(pal) - 1)]
    cols, inv = np.unique(rgb.reshape(-1, 3), axis=0, return_inverse=True)
    dst = common.rgb_to_lab(cols.astype(float))[inv.ravel()].reshape(rgb.shape)

    def edges(lab):
        e = np.zeros(lab.shape[:2], bool)
        dx = np.sqrt(((lab[:, 1:] - lab[:, :-1]) ** 2).sum(-1)) > READABLE_DE
        dy = np.sqrt(((lab[1:] - lab[:-1]) ** 2).sum(-1)) > READABLE_DE
        e[:, 1:] |= dx
        e[1:] |= dy
        return e
    es, ed = edges(src), edges(dst)
    if not es.any():
        return 1.0
    dist = ndi.distance_transform_edt(~ed)
    return float((dist[es] <= cell * ppmm).mean())


# --cross-half auto: a colour is quiet (half crosses) when it is grey (chroma under HALF_GREY) or
# light and soft (L* over HALF_LIGHT_L and chroma under HALF_PASTEL); the others are accents
# (a dark grey, L* under HALF_GREY_L, is a shadow line or a stem: full crosses)
HALF_GREY, HALF_GREY_L, HALF_LIGHT_L, HALF_PASTEL = 18.0, 50.0, 70.0, 40.0


def half_colours(grid, palette, args):
    """--cross-half auto: the colours sewn as half crosses (light, pastel and grey ones).
    At least one colour (the most saturated) stays in full crosses."""
    if getattr(args, 'cross_half', 'off') != 'auto':
        return set()
    used = [c for c in range(len(palette)) if (grid == c).any()]
    if len(used) < 2:
        return set()
    lab = common.rgb_to_lab(np.array(palette, float))
    chroma = {c: math.hypot(lab[c][1], lab[c][2]) for c in used}
    quiet = {c for c in used if (chroma[c] < HALF_GREY and lab[c][0] > HALF_GREY_L)
             or (lab[c][0] > HALF_LIGHT_L and chroma[c] < HALF_PASTEL)}
    if quiet == set(used):
        quiet.discard(max(used, key=lambda c: chroma[c]))
    return quiet


def shade_count(args):
    """colours the drawing's fills are reduced to: --colors, or twice as many with --shades blend
    (then made with --colors threads and blends of them, see svg_shades)"""
    k = max(1, int(args.colors))
    return 2 * k if getattr(args, 'shades', 'blend') == 'blend' else k


def svg_shades(grid, palette, args):
    """a grid in more colours than --colors threads (see shade_count): keep --colors of them as
    threads, the others as blends of two (shades.py). Returns (grid, palette, blends)."""
    import shades
    if getattr(args, 'shades', 'blend') != 'blend' or handfill.PICKED:   # picked threads: no blends
        return grid, palette, {}
    return shades.reduce_cells(grid, [tuple(int(v) for v in p) for p in palette], max(1, int(args.colors)))


def sew_cells(args, grid, palette, cell, passes, ppmm, gx, gy, w_mm, h_mm, shape, lines=(), knots=(),
              keep_crosses=False, kinds=None, blends=None):
    """Route and write the crosses of a cell grid (colour index per cell, -1 empty).
    gx, gy: position of grid column/row 0 in the raster frame, mm (1 mm margin);
    shape: raster frame size in px at ppmm (for the preview picture).
    lines: back stitches [(x1, y1, x2, y2, colour)] in cell units, sewn after the crosses;
    knots: french knots [(x, y, colour)] in cell units.
    keep_crosses: never recolour small pieces to save trims (charts: every cross is drawn
    on purpose), only make the hidden travel longer.
    kinds: FULL / FWD / BACK per cell, for a part of a design sewn in several hoopings.
    blends: {colour: [(rgb, name), ...]} colours that are blends (two threads in one needle
    in hand embroidery, or a colour made of two kept threads, see shades.py): their crosses
    are sewn by each thread with 2 passes, so both threads show in every cross. Every thread
    is sewn once, its plain crosses and its blend shares together.
    args.cross_as (--cross-as): colours sewn by another thread, as whole crosses, light crosses
    (2 passes) or half crosses "/" (HALF), in the same go as that thread's own crosses: no stop."""
    blends = blends or {}
    palette = [tuple(int(v) for v in p) for p in palette]
    subs = parse_cross_as(getattr(args, 'cross_as', ''))
    sub_rgb = {a: tuple(int(b[i:i + 2], 16) for i in (1, 3, 5)) for a, (b, _) in subs.items()}
    lab = common.rgb_to_lab(np.array(palette, float))
    max_trims = int(getattr(args, 'cross_max_trims', 0) or 0)
    min_piece = int(args.cross_min_piece)
    travel = float(args.cross_travel)
    half_cell = cell / 2
    # overlap only for bold crosses (4 passes): light crosses pull the fabric in much less, and in
    # their own holes the thread needs a 0.4 mm step from cross to cross at every shared corner
    bold = not np.isscalar(passes) or passes >= 4
    geo = ((max(0.0, float(getattr(args, 'cross_overlap', 0) or 0)) if bold else 0.0) / half_cell,
           min(max(0.0, float(getattr(args, 'cross_spread', 0) or 0)), 0.2 * cell) / half_cell)
    underlay = bool(getattr(args, 'cross_underlay', False))
    min_stitch = max(0.0, float(getattr(args, 'cross_min_stitch', 0.0) or 0.0))
    # tries in order until the trims fit: longer hidden travel first, then merging the pieces that
    # change the picture least (merge_cheap_pieces), then (charts) longer travel still
    tries = [(travel, min_piece, 0)]
    if max_trims > 0:
        tries += [(t, min_piece, 0) for t in (2 * travel, 4 * travel) if t > 0]
        if keep_crosses:
            tries += [(8 * travel, min_piece, 0)] if travel > 0 else []
        else:
            far = max(8 * travel, 10.0)
            tries += [(far, min_piece, 0)] + [(far, min_piece, lim) for lim in MERGE_COSTS]
    bs_cells = backstitch_cells(lines, knots, grid.shape)

    def mm(q, o=(0.0, 0.0)):
        return (gx + (q[0] + o[0]) * half_cell, gy + (q[1] + o[1]) * half_cell)

    for travel_mm, mp, merge_cost in tries:
        cells = merge_specks(grid, mp)
        if merge_cost:
            cells = merge_cheap_pieces(cells, lab, merge_cost)
        present = [c for c in range(len(palette)) if (cells == c).any()]
        # threads: a plain colour is one thread; a blend is sewn by each of its threads with 2 passes.
        # Every thread is sewn once, over all its crosses (plain and blend shares) - colours of the
        # same thread (a blend next to its plain colours, the same thread twice in a chart) need no stop
        th_rgb, th_name, th_of = [], [], {}
        cols_of = []

        def thread(rgb, name):
            rgb = tuple(int(v) for v in rgb)
            if rgb not in th_of:
                th_of[rgb] = len(th_rgb)
                th_rgb.append(rgb)
                th_name.append(name)
                cols_of.append([])
            elif name and not th_name[th_of[rgb]]:
                th_name[th_of[rgb]] = name
            return th_of[rgb]
        # --cross-as: a colour sewn by another thread (its crosses join that thread's), lighter
        sub_of = {}                     # colour -> (thread rgb, style)
        thread_hex = {}                 # colour -> hex of the thread that sews it (plain colours)
        for c in present:
            if c in blends:
                rec = [(sub_rgb.get(common.hex_color(rgb), rgb), name) for rgb, name in blends[c]]
                if len({tuple(r) for r, _ in rec}) == 1:     # both threads of the blend are now one
                    rec = rec[:1]
            elif common.hex_color(palette[c]) in subs:
                h = common.hex_color(palette[c])
                sub_of[c] = (sub_rgb[h], subs[h][1])
                rec = [(sub_rgb[h], None)]
            else:
                rec = [(palette[c], None)]
            for rgb, name in rec:
                cols_of[thread(rgb, name)].append(c)
            thread_hex[c] = common.hex_color(rec[0][0])
        shared = np.isin(cells, [c for c in present if c in blends and len(blends[c]) > 1])
        light = np.isin(cells, [c for c, (_, st) in sub_of.items() if st == 'light'])
        kinds_t = kinds
        halfs = np.isin(cells, [c for c, (_, st) in sub_of.items() if st == 'half'])
        quiet = np.isin(cells, sorted(getattr(args, 'half_colours', None) or ())) & ~halfs
        if halfs.any() or quiet.any():
            kinds_t = np.zeros(cells.shape, np.int8) if kinds is None else kinds.copy()
            kinds_t[halfs & (kinds_t == FULL)] = HALF       # a seam half stays a seam half
            kinds_t[quiet & (kinds_t == FULL)] = HALF_B     # --cross-half: along the top leg
        # a blend: each of its threads sews the whole cross with 2 passes (the same thread as a plain
        # cross with 4), so the cross is as full as a plain one and both colours show;
        # a light cross (--cross-as light) also has 2 passes, in one thread: a lighter tone of it
        masks = {}

        def thread_args(t, own):
            thin = (shared | light) & own
            pp = np.where(thin, min(2, passes) if np.isscalar(passes) else 2, passes) if thin.any() else passes
            return lambda later: (pp, kinds_t)
        for t in range(len(th_rgb)):
            own = np.isin(cells, cols_of[t])
            masks[t] = (own, thread_args(t, own))
        th_lab = common.rgb_to_lab(np.array(th_rgb, float)) if th_rgb else np.zeros((0, 3))
        # back stitches of a colour can follow the thread of the same colour once every cross under them is sewn
        line_th = {c: th_of.get(palette[c]) for c in bs_cells}
        cross_needs = backstitch_needs(cells, bs_cells)
        needs = {}
        for c, under in cross_needs.items():
            t = line_th[c]
            if t is None:
                continue
            ts = {u for cc in under for u in range(len(th_rgb)) if cc in cols_of[u]}
            needs[t] = needs.get(t, frozenset()) | frozenset(ts)
        budget = travel_mm / (cell * math.sqrt(2))     # in cells crossed under later colours
        order = colour_order(cells, sorted(range(len(th_rgb)), key=lambda t: -th_lab[t][0]), passes, budget,
                             kinds=kinds_t, needs=needs, masks=masks)
        # (colour, thread rgb, thread name, pieces, kind): kind 'cross' (pieces of (corner, kind))
        # or 'line' (back stitches of the colour right after its crosses, pieces of (x, y) mm)
        blocks, pos = [], None
        merged = set()
        for ti, t in enumerate(order):
            later = np.zeros(cells.shape, bool)
            for u in order[ti + 1:]:
                later |= masks[u][0]
            p_t, k_t = masks[t][1](set(order[ti + 1:]))
            pieces, pos = colour_route(cells, None, later, pos, p_t, budget, k_t, geo, underlay, own=masks[t][0],
                                       order=getattr(args, 'cross_order', 'rows'))
            blocks.append((t, th_rgb[t], th_name[t], pieces, 'cross'))
            # its back stitches in the same thread, when every cross under them is sewn already
            if t in needs and needs[t] <= set(order[:ti + 1]):
                mine = [c for c, u in line_th.items() if u == t]
                mine_l = [l for l in lines if l[4] in mine]
                mine_k = [q for q in knots if q[2] in mine]
                r = backstitch_routes(mine_l, mine_k, cell, gx, gy, lab, pos=mm(pos) if pos else None)
                for c, rp in r:
                    blocks.append((c, palette[c], None, rp, 'line'))
                    last = rp[-1][-1]
                    merged.add(c)
                    # back to grid half units for the next colour's nearest start
                    pos = (int(round((last[0] - gx) * 2 / cell)), int(round((last[1] - gy) * 2 / cell)))
        trims = sum(len(b[3]) - 1 for b in blocks if b[4] == 'cross')
        if max_trims <= 0 or trims <= max_trims:
            break
    # for a layer sewn on top (cross-outline): where its travel can hide under these crosses
    # order and hexes per colour of the grid: the colours of each thread in sewing order, and the
    # thread that sews each colour (another one for --cross-as colours)
    c_order = []
    for t in order:
        c_order += [c for c in cols_of[t] if c not in c_order]
    args.cross_grid = dict(cells=cells, order=c_order, gx=gx, gy=gy, cell=cell, kinds=kinds_t,
                           hexes=[thread_hex.get(c, common.hex_color(p)) for c, p in enumerate(palette)])
    cx, cy = w_mm / 2 + 1.0, h_mm / 2 + 1.0
    U = 10.0
    pat = pe.EmbPattern()
    stats = dict(total_mm=0.0, travel_mm=0.0, travel_hidden_mm=0.0, jumps=0, trims=0, colors=0, runs=0,
                 width_mm=w_mm, height_mm=h_mm, palette=[], crosses=int((cells >= 0).sum()),
                 cross_mm=cell, cross_passes=passes, grid=[int(cells.shape[1]), int(cells.shape[0])])
    stitch_pts, thread_idx = [], []

    def put(cmd, x, y):
        pat.add_stitch_absolute(cmd, (x - cx) * U, (y - cy) * U)

    stats.update(cross_overlap=round(geo[0] * half_cell, 3), cross_spread=round(geo[1] * half_cell, 3),
                 cross_underlay=underlay)
    stats.update(cross_travel_used=travel_mm, cross_min_piece_used=mp, cross_merge_cost_used=merge_cost)
    # back stitches that could not follow their crosses: at the end, light to dark
    rest_l = [l for l in lines if l[4] not in merged]
    rest_k = [q for q in knots if q[2] not in merged]
    end_pos = mm(pos) if pos else None
    for c, pieces in backstitch_routes(rest_l, rest_k, cell, gx, gy, lab, pos=end_pos):
        blocks.append((c, palette[c], None, pieces, 'line'))
    ti, prev = -1, None
    for c, col, tname, pieces, kind in blocks:
        col = tuple(int(v) for v in col)
        if col != prev:                 # the same thread twice in a row (a blend next to its solid,
            if ti >= 0:                 # back stitches after their crosses): no stop
                pat.add_command(pe.COLOR_CHANGE)
            ti += 1
            pat.add_thread({'color': (col[0] << 16) | (col[1] << 8) | col[2], 'name': f'Thread {ti + 1}',
                            'hex': common.hex_color(col)})
            stats['palette'].append(dict(hex=common.hex_color(col), crosses=0, area_mm2=0.0, runs=0))
            if kind == 'line':
                stats['palette'][-1]['outline'] = True
            if tname:
                stats['palette'][-1]['name'] = tname
            stats['colors'] += 1
        prev = col
        e = stats['palette'][-1]
        if kind == 'line':
            e['back_stitch'] = True
            for pi, pts in enumerate(pieces):
                pts = np.array(pts, float)
                if stitch_pts:
                    put(pe.JUMP, *pts[0])
                    stitch_pts.append((float(pts[0][0]), float(pts[0][1]), 'jump')); thread_idx.append(ti)
                    if e['runs']:
                        stats['jumps'] += 1; stats['trims'] += 1
                put(pe.STITCH, *pts[0])
                stitch_pts.append((float(pts[0][0]), float(pts[0][1]), 'start')); thread_idx.append(ti)
                if len(pts) > 2:
                    for q in pesio.lock(pts, True):
                        put(pe.STITCH, *q)
                for a, b in zip(pts[:-1], pts[1:]):
                    put(pe.STITCH, *b)
                    stitch_pts.append((float(b[0]), float(b[1]), 'line')); thread_idx.append(ti)
                    stats['total_mm'] += math.hypot(*(b - a))
                if len(pts) > 2:
                    for q in pesio.lock(pts, False):
                        put(pe.STITCH, *q)
                pat.add_command(pe.TRIM)
                e['runs'] += 1
            stats['runs'] += len(pieces)
            continue
        first_piece = True
        for pi, piece in enumerate(pieces):
            pts = np.array([mm(q, o) for q, _, o in piece])
            keep = no_short_stitches(pts, min_stitch)
            piece = [piece[k] for k in keep]
            pts = pts[keep]
            if stitch_pts:
                put(pe.JUMP, *pts[0])
                stitch_pts.append((float(pts[0][0]), float(pts[0][1]), 'jump')); thread_idx.append(ti)
                if not first_piece or e['runs']:
                    stats['jumps'] += 1; stats['trims'] += 1
            first_piece = False
            put(pe.STITCH, *pts[0])
            stitch_pts.append((float(pts[0][0]), float(pts[0][1]), 'start')); thread_idx.append(ti)
            for q in cross_ties(pts, True):
                put(pe.STITCH, *q)
            for (q, kind_q, _), a, b in zip(piece[1:], pts[:-1], pts[1:]):
                put(pe.STITCH, *b)
                stitch_pts.append((float(b[0]), float(b[1]), kind_q)); thread_idx.append(ti)
                d = math.hypot(*(b - a))
                stats['total_mm'] += d
                if kind_q == 'travel':
                    stats['travel_mm'] += d; stats['travel_hidden_mm'] += d
            for q in cross_ties(pts, False):
                put(pe.STITCH, *q)
            pat.add_command(pe.TRIM)
        n = int(masks[c][0].sum())
        e['crosses'] += n; e['area_mm2'] = round(e['crosses'] * cell * cell, 1); e['runs'] += len(pieces)
        if (shared & masks[c][0]).any():
            e['blend'] = True
        also = [dict(hex=common.hex_color(palette[d]), style=sub_of[d][1], crosses=int((cells == d).sum()))
                for d in cols_of[c] if d in sub_of]
        if also:
            e.setdefault('sews_also', []).extend(a_ for a_ in also if a_ not in e.get('sews_also', []))
        stats['runs'] += len(pieces)
    stats['blends'] = len([c for c in blends if (cells == c).any()])
    if sub_of:
        stats['cross_as'] = len(sub_of)
    extra = [(b[0], b[3]) for b in blocks if b[4] == 'line']
    stats['back_stitches'] = len(lines)
    stats['knots'] = len(knots)
    pat.add_command(pe.END)

    # what the crosses cover, as a picture in the raster frame (for previews and the web page)
    h, w = shape
    yy = np.floor((np.arange(h) / ppmm - gy) / cell).astype(int)
    xx = np.floor((np.arange(w) / ppmm - gx) / cell).astype(int)
    ok = (yy[:, None] >= 0) & (yy[:, None] < cells.shape[0]) & (xx[None] >= 0) & (xx[None] < cells.shape[1])
    lbl = np.where(ok, cells[np.clip(yy, 0, cells.shape[0] - 1)][:, np.clip(xx, 0, cells.shape[1] - 1)], -1)
    rgb = np.full((h, w, 3), 255, np.uint8)
    for c in present:
        # a blend shows its mixed colour, a --cross-as colour the thread that sews it
        rgb[lbl == c] = sub_of[c][0] if c in sub_of else palette[c]
    if extra:
        import cv2
        for c, pieces in extra:
            for pts in pieces:
                p = np.round(np.array(pts) * ppmm).astype(np.int32)
                cv2.polylines(rgb, [p.reshape(-1, 1, 2)], False, tuple(int(v) for v in palette[c]),
                              max(1, int(round(0.35 * ppmm))))
    return pat, stitch_pts, thread_idx, stats, lbl >= 0, rgb


def line_cells(mask, ppmm, cell, w_mm, h_mm, args):
    """Grid cells the drawing's lines run through, as a one-cross-wide line.
    mask: the outlines layer rasterized with a 1 mm margin (raster.rasterize).
    Thin lines are reduced to their centre line first, every cell that centre line
    passes through gets a cross, then the staircase is thinned so that a line is one
    cross wide (crosses touching at the corners, like a hand-charted back line).
    Solid ink areas (wider than --blob-width) keep a cross in every cell they cover."""
    import cv2
    from skimage.morphology import thin
    skel, loops, labels, _ = outlines.centerline(mask, ppmm, args.blob_width, args.speck)
    centre = skel.copy()
    for c, _lab in loops:
        p = np.round(c[:, ::-1]).astype(np.int32).reshape(-1, 1, 2)
        tmp = np.zeros(mask.shape, np.uint8)
        cv2.polylines(tmp, [p], False, 1, 1)
        centre |= tmp > 0
    cols = max(1, math.ceil(w_mm / cell - 1e-6))
    rows = max(1, math.ceil(h_mm / cell - 1e-6))
    gx = 1.0 + (w_mm - cols * cell) / 2
    gy = 1.0 + (h_mm - rows * cell) / 2
    ys, xs = np.nonzero(centre)
    i = np.floor((xs / ppmm - gx) / cell).astype(int)
    j = np.floor((ys / ppmm - gy) / cell).astype(int)
    ok = (i >= 0) & (i < cols) & (j >= 0) & (j < rows)
    hits = np.zeros((rows, cols), np.int32)
    np.add.at(hits, (j[ok], i[ok]), 1)
    # a cell the centre line only clips at a corner (under ~0.2 mm of line) gets no cross
    on = hits >= max(1, int(round(0.2 * ppmm)))
    # keep the line connected where that dropped a corner cell: re-add cells that join pieces
    weak = (hits > 0) & ~on
    if weak.any():
        ring = np.ones((3, 3), int)
        n0 = ndi.label(on, structure=ring)[1]
        for jj, ii in zip(*np.nonzero(weak)):
            trial = on.copy(); trial[jj, ii] = True
            if ndi.label(trial, structure=ring)[1] < n0:
                on, n0 = trial, n0 - 1
    on = thin(on)
    # solid ink areas: a cross wherever the ink covers most of the cell
    solid = labels > 0
    if solid.any():
        sg, _, _ = cell_grid(np.where(solid, 0, -1).astype(np.int32), 1, ppmm, cell, w_mm, h_mm, 0.6)
        on |= sg >= 0
    return on, gx, gy


def bridge_pieces(on, max_trims, max_gap):
    """Join separate pieces of the line with the fewest extra crosses (straight
    staircase of crosses across the gap, at most max_gap empty cells) while there are
    more than max_trims + 1 pieces: every separate piece costs a jump and a trim, and
    one colour has no other crosses to hide the travel under. Closest gaps first."""
    ring = np.ones((3, 3), int)
    on = on.copy()
    added = 0
    while True:
        lab, n = ndi.label(on, structure=ring)
        if n <= max_trims + 1 or n <= 1:
            return on, added
        # distance from every cell to the largest piece, find the nearest other piece
        sizes = np.bincount(lab.ravel()); sizes[0] = 0
        best = None
        for k in range(1, n + 1):
            others = (lab > 0) & (lab != k)
            dist, (pj, pi) = ndi.distance_transform_edt(~others, return_indices=True)
            ks = np.nonzero(lab == k)
            d = dist[ks]
            m = int(np.argmin(d))
            if best is None or d[m] < best[0]:
                a = (ks[0][m], ks[1][m]); b = (pj[a], pi[a])
                best = (d[m], a, b)
        gap, a, b = best
        if gap - 1 > max_gap:
            return on, added
        steps = int(max(abs(b[0] - a[0]), abs(b[1] - a[1])))
        for t in range(1, steps):
            q = (int(round(a[0] + (b[0] - a[0]) * t / steps)), int(round(a[1] + (b[1] - a[1]) * t / steps)))
            if not on[q]:
                on[q] = True; added += 1


def build_lines(args):
    """--mode cross-lines: only the outlines layer, as a line of crosses one cross
    wide in --outline-color (no fills, no running stitch)."""
    cell = float(args.cross)
    if not 1.0 <= cell <= 5.0:
        raise SystemExit('--cross must be between 1 and 5 mm')
    passes = common.cross_passes(args, cell)
    ppmm = min(float(args.ppmm), 12.0)
    mask, w_mm, h_mm = raster.rasterize(args.input, args.layer, args.size, ppmm, getattr(args, 'bbox', None))
    on, gx, gy = line_cells(mask, ppmm, cell, w_mm, h_mm, args)
    max_trims = int(getattr(args, 'cross_max_trims', 0) or 0)
    added = 0
    if max_trims > 0:
        on, added = bridge_pieces(on, max_trims, max(1, int(round(float(args.cross_travel) / cell))))
    if not on.any():
        raise SystemExit('nothing to embroider in the outlines layer (try a smaller --cross)')
    grid = np.where(on, 0, -1).astype(np.int32)
    col = common.parse_hex(args.outline_color)
    a1 = argparse.Namespace(**vars(args)); a1.cross_min_piece = 1; a1.cross_max_trims = 0
    res = sew_cells(a1, grid, [col], cell, passes, ppmm, gx, gy, w_mm, h_mm, mask.shape)
    res[3]['bridge_crosses'] = added
    return res


def outline_line(args):
    """line style of the outlines in cross-outline: --cross-small-line on crosses under 2 mm"""
    small = getattr(args, 'cross_small_line', 'same') or 'same'
    if small != 'same' and float(getattr(args, 'cross', 2.0) or 2.0) < 2.0:
        return small
    return getattr(args, 'line', 'run')


def build_with_outlines(args):
    """--mode cross-outline (see _with_outlines). With --outline-match darker every outline is a
    thread of its own and its bridges can hide only under crosses sewn later, so it may need more
    trims: then the crosses are made again with fewer trims (longer hidden travel, small pieces
    merged) until the whole design fits --cross-max-trims, if it can."""
    limit = int(getattr(args, 'cross_max_trims', 0) or 0)
    if getattr(args, 'outline_match', 'off') != 'darker' or limit <= 0:
        return _with_outlines(args)
    best, cross_limit = None, limit
    for _ in range(3):
        a = argparse.Namespace(**vars(args)); a.cross_max_trims = cross_limit
        res = _with_outlines(a)
        if best is None or res[3]['jumps'] < best[0][3]['jumps']:
            best = (res, a)
        over = res[3]['jumps'] - limit
        if over <= 0 or res[3]['cross_jumps'] <= 1:
            break
        cross_limit = max(1, min(cross_limit, res[3]['cross_jumps']) - over)
    res, a = best
    args.cross_grid = getattr(a, 'cross_grid', None)
    return res


def _with_outlines(args):
    """--mode cross-outline: the crosses first, then the outlines layer on top in
    --outline-color (running stitch or any --line style). Both layers share one frame
    so they register exactly; the colours are grown under the lines first, so the
    cells along a line get a cross instead of a gap."""
    import cv2
    groups = handfill.fill_groups(args.input, args.fills_layer)
    opolys, _ = raster.outline_polygons(args.input, args.layer)
    bbox = getattr(args, 'bbox', None)      # set for one hooping of a large design (hooping.py)
    if bbox is None:
        allp = np.vstack([p for _, ps in groups for p in ps] + list(opolys))
        bbox = (*allp.min(0), *allp.max(0))
    a1 = argparse.Namespace(**vars(args)); a1.bbox = bbox; a1.under_polys = opolys; a1.groups = groups
    pat, sp, ti, stats, mask_f, rgb = build(a1)
    # long outline bridges would show as straight lines across the crosses: the longest become
    # jumps with trims, as many as the trim budget leaves after the crosses
    a2 = argparse.Namespace(**vars(args)); a2.bbox = bbox
    a2.line = outline_line(args)
    a2.cross_grid = getattr(a1, 'cross_grid', None)
    if getattr(args, 'max_trims', 0):
        a2.bridge_cuts = max(0, args.max_trims - stats['jumps'])
    if getattr(args, 'outline_match', 'off') != 'off':
        import outlinecolour
        if args.outline_match == 'same':
            lines, st_o = outlinecolour.sew_inside(a2, pat, sp, ti, stats, rgb, mask_f, getattr(args, 'max_trims', 0))
        else:
            lines, st_o = outlinecolour.append(a2, pat, sp, ti, stats, rgb, mask_f, getattr(a2, 'bridge_cuts', 0))
        stats['cross_jumps'] = stats['jumps']
        stats['outline_jumps'] = st_o['jumps']
        stats['jumps'] += st_o['jumps']; stats['trims'] += st_o['trims']
        stats['outline_mm'] = st_o['total_mm']
        return pat, sp, ti, stats, mask_f | lines, rgb
    pat_o, sp_o, st_o, mask_o = outlines.build(a2)
    col = common.parse_hex(args.outline_color)
    while pat.stitches and (pat.stitches[-1][2] & pe.COMMAND_MASK) == pe.END:
        pat.stitches.pop()
    pat.add_command(pe.COLOR_CHANGE)
    pat.add_thread({'color': (col[0] << 16) | (col[1] << 8) | col[2], 'name': 'Outline', 'hex': common.hex_color(col)})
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
    lines = cv2.resize(mask_o.astype(np.uint8), (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_AREA) > 0
    rgb[lines] = col
    stats['palette'].append(dict(hex=common.hex_color(col), crosses=0, area_mm2=0.0, runs=st_o['runs'], outline=True))
    stats['colors'] += 1
    stats['cross_jumps'] = stats['jumps']
    stats['outline_jumps'] = st_o['jumps']
    stats['jumps'] += st_o['jumps']; stats['trims'] += st_o['trims']
    stats['outline_mm'] = st_o['total_mm']
    return pat, sp, ti, stats, mask_f | lines, rgb


def build_chart(args):
    """A hand cross-stitch chart (.xsd): one machine cross per chart cell in the
    chart's own thread colours, back stitches and french knots on top as running stitch."""
    d = chart.chart_data(args)
    cells, lines, knots, xsd, region = d['cells'], d['lines'], d['knots'], d['chart'], d['region']
    rows, cols = cells.shape
    # a chosen part is sewn with crosses of exactly --cross mm (it was picked to fit the hoop)
    cell = float(args.cross) if region else chart.chart_cell(cols, rows, args.cross, args.size)
    if cell < 1.0:
        raise SystemExit(f'the chart is {cols} x {rows} crosses: in {args.size:g} mm one cross would be '
                         f'{cell:.2f} mm, too small to sew. Use a bigger --size (hoop) or split the chart')
    passes = common.cross_passes(args, cell)
    ppmm = min(float(args.ppmm), 12.0)
    w_mm, h_mm = cols * cell, rows * cell
    shape = (int(math.ceil((h_mm + 2) * ppmm)), int(math.ceil((w_mm + 2) * ppmm)))
    palette = d['palette']
    blends = d['blends']
    a = argparse.Namespace(**vars(args))
    # every cross of a chart is drawn on purpose (eyes, highlights): keep single crosses
    a.cross_min_piece = 1
    pat, sp, ti, stats, mask, rgb = sew_cells(a, cells, palette, cell, passes, ppmm, 1.0, 1.0, w_mm, h_mm,
                                              shape, lines, knots, keep_crosses=True, blends=blends)
    names = {**chart.chart_names(xsd), **d['names']}
    for p in stats['palette']:
        if not p.get('name'):
            p['name'] = names.get(p['hex'].lower(), '')
    stats.update(chart=[int(xsd['width']), int(xsd['height'])], chart_cropped=[cols, rows],
                 chart_region=list(region) if region else None,
                 chart_fabric_count=xsd['fabric_count'], chart_part_stitches=xsd['parts'],
                 cross_fitted=cell < float(args.cross) - 1e-9)
    return pat, sp, ti, stats, mask, rgb


def _build_any(args):
    if chart.is_chart(args.input):
        return build_chart(args)
    mode = getattr(args, 'mode', 'cross')
    if mode == 'cross-lines':
        return build_lines(args)
    return build_with_outlines(args) if mode == 'cross-outline' else build(args)


# ----------------------------------------------------------------------------
# 4. entry points
# ----------------------------------------------------------------------------
def convert(svg_path, **options):
    """library entry point (same shape as handfill.convert)"""
    opts, args = svg2pes.mode_args(svg_path, options)
    pat, sp, ti, stats, mask, rgb = _build_any(args)
    data = pesio.pes_bytes(pat, stats, opts['threads'])
    return dict(pes=data, stats=stats, stitch_pts=sp, thread_idx=ti,
                palette=[p['hex'] for p in stats['palette']], mask=mask, rgb=rgb,
                ppmm=min(float(opts['ppmm']), 12.0))


def run_cli(args):
    svg2pes.cli_paths(args, '_cross.pes')
    pat, sp, ti, stats, mask, rgb = _build_any(args)
    pesio.save_pes(pat, stats, args.output, args.threads)
    pal = [p['hex'] for p in stats['palette']]
    print(f"wrote {args.output}")
    if 'chart' in stats:
        print(f"  chart {stats['chart'][0]} x {stats['chart'][1]} cells, stitched area "
              f"{stats['chart_cropped'][0]} x {stats['chart_cropped'][1]}"
              + (f", crosses made {stats['cross_mm']:.2f} mm to fit --size {args.size:g} mm"
                 if stats['cross_fitted'] else ''))
    print(f"  size {stats['bbox_mm'][0]:.1f} x {stats['bbox_mm'][1]:.1f} mm, grid {stats['grid'][0]} x "
          f"{stats['grid'][1]} of {stats['cross_mm']:g} mm, {stats['crosses']} crosses, "
          f"every arm covered {stats['cross_passes']}x")
    print(f"  {stats['stitches']} stitches, {stats['colors']} colours, jumps+trims inside colours: "
          f"{stats['jumps']}, hidden travel {stats['travel_hidden_mm'] / 10:.1f} cm")
    if 'readability' in stats:
        print(f"  readability {stats['readability']:.2f} (share of the drawing's edges kept by the crosses"
              + ('; LOW: details are lost at this size, try a bigger hoop or smaller crosses)'
                 if stats['readability'] < READABLE_MIN else ')'))
    if 'outline_jumps' in stats:
        print(f"  outlines on top ({outline_line(args)}): {stats['outline_mm'] / 10:.1f} cm, jumps+trims {stats['outline_jumps']}")
    for p in stats['palette']:
        print(f"    {p['hex']}  " + ('outlines' if p.get('outline') else f"{p['crosses']} crosses, pieces {p['runs']}")
              + (f"  {p['name']}" if p.get('name') else ''))
    pesio.print_threads(stats)
    if args.preview:
        plain = getattr(args, 'preview_plain', False)
        handfill.preview(sp, ti, pal, mask.shape, min(float(args.ppmm), 12.0), args.preview,
                         fabric=common.fabric_rgb(getattr(args, 'fabric', 'light')),
                         title=None if plain else f"{os.path.basename(args.output)}: {stats['stitches']} st, "
                               f"{stats['crosses']} crosses, {stats['colors']} colours, {stats['jumps']} trims",
                         crop_mm=3.0 if plain else None)
        print(f"preview {args.preview}")


def main():
    ap = svg2pes.build_parser()
    ap.description = __doc__
    args = ap.parse_args()
    args.mode = 'cross'
    run_cli(args)


if __name__ == '__main__':
    main()
