"""
qc.py - quality check of a finished embroidery file against limits for selling it
(home single-needle machines, 4x4" hoop): size against the hoop, stitches, thread colours,
trims, shortest and longest stitch, needle holes hit many times and, for machine
cross-stitch, crosses off the grid and grid cells sewn in two colours.

    py qc.py design.pes [more.pes ...] [--hoop 4x4]   # the numbers and PASS / REVIEW
    py qc.py ready\\*.pes --csv qc.csv                  # the same as a table

cross_batch.py uses measure() and check() to sort the files of a batch into ready/ and review/.
"""
import argparse
import glob
import math
import sys
from collections import Counter, defaultdict

import pyembroidery as pe

# default limits (cross_batch.py --qc-* options change them)
LIMITS = dict(stitches=13000, colors=8, trims=20, min_stitch=0.8, max_stitch=12.1, needle_hits=8,
              off_grid=0.0, two_colour=0.0, max_short=10)
# max_short: a few stitches under min_stitch do no harm (one tiny step does not knot the thread or
# make a hole); a file fails only when it has more than this many
# standard hoops, sewing field in mm (as hooping.HOOPS; kept here so qc.py stays light)
HOOPS = {'4x4': (100.0, 100.0), '5x7': (130.0, 180.0), '6x8': (150.0, 200.0), '6x10': (160.0, 260.0),
         '8x8': (200.0, 200.0), '8x12': (200.0, 300.0)}

TIE_STITCHES = 2    # stitches at each end of a run that tie the thread in / off
GRID_TOL = 0.2      # mm: a cross whose middle is farther than this from the design's grid is off the grid


def hoop_field(hoop):
    """'4x4' or '100x100' (mm) -> (w, h) mm"""
    t = str(hoop).strip().lower().replace('"', '').replace('mm', '').replace(' ', '')
    if t in HOOPS:
        return HOOPS[t]
    w, h = (float(v) for v in t.split('x'))
    return w, h


def stitch_limit(stitches, hoop):
    """the stitch limit for a hoop: the limit is set for the 4x4 hoop (100 x 100 mm field) and grows with the
    field's area, so a 5x7 or 6x8 design that fills its hoop is not sent to review for its size alone"""
    if not hoop:
        return stitches
    try:
        w, h = hoop_field(hoop)
    except ValueError:
        return stitches
    return int(round(stitches * max(1.0, w * h / 10000.0), -2))


def _runs(pattern):
    """[(thread index, [(x, y) mm, ...]), ...]: the runs of needle points between jumps / trims"""
    runs, cur, col = [], [], 0
    for x, y, c in pattern.stitches:
        c &= pe.COMMAND_MASK
        if c == pe.STITCH:
            cur.append((x / 10.0, y / 10.0))
            continue
        if cur:
            runs.append((col, cur))
            cur = []
        if c == pe.COLOR_CHANGE:
            col += 1
    if cur:
        runs.append((col, cur))
    return runs


def _phase(values, pitch):
    """the offset of a lattice with this pitch that the values sit on best (circular mean)"""
    if not values:
        return 0.0
    s = sum(math.sin(2 * math.pi * v / pitch) for v in values)
    c = sum(math.cos(2 * math.pi * v / pitch) for v in values)
    return (math.atan2(s, c) / (2 * math.pi) * pitch) % pitch


def cross_grid(pattern):
    """Machine cross-stitch: the legs of the crosses are diagonal stitches from corner to corner of
    a grid cell, or from a corner to the middle of the cell (the thread travels along the arms).
    Finds the cross size (diagonal stitches of one cell, or of half a cell), one grid for the whole
    design (all colours) and counts
    off_grid: share of those stitches that do not start and end in a corner or the middle of a
    cell of that grid (more than GRID_TOL mm away): a cross shifted against the others;
    two_colour: share of the grid cells with whole crosses (both legs) of more than one thread
    (a blend of two threads over the same crosses, or one colour sewn over another).
    None when the design is not cross-stitch (fewer than a third of the stitches are legs).
    Tie-in / tie-off stitches (part of an arm) are left out."""
    segs = []
    n = 0
    for col, pts in _runs(pattern):
        last = len(pts) - 2
        for i, (a, b) in enumerate(zip(pts, pts[1:])):
            n += 1
            if i < 3 or i > last - 3:           # the tie-in / tie-off stitches at both ends of a run
                continue
            dx, dy = b[0] - a[0], b[1] - a[1]
            if abs(dx) > 0.3 and abs(dy) > 0.3 and abs(abs(dx) - abs(dy)) < 0.15 * max(abs(dx), abs(dy)):
                segs.append((col, a, b, (abs(dx) + abs(dy)) / 2))
    if n == 0 or len(segs) < max(10, n / 3):
        return None
    sizes = Counter(round(s[3] * 20) / 20 for s in segs)        # 0.05 mm bins

    def near(k):
        return sum(sizes.get(round((k + d) * 20) / 20, 0) for d in (-0.05, 0, 0.05))
    cell = max(sizes, key=lambda k: (near(k), k))
    big = round(2 * cell * 20) / 20         # the commonest may be the half legs (travel along the arms)
    if near(big) >= 0.1 * near(cell):
        cell = big
    full = [s for s in segs if abs(s[3] - cell) <= 0.15 * cell]
    half = [s for s in segs if abs(s[3] - cell / 2) <= 0.15 * cell / 2]
    legs = full + half
    if len(full) < 10 or len(legs) < n / 3:
        return None
    # corners and middles of the cells: a lattice of half the cell; the middles: the middle of the
    # full legs
    ends = [p for s in legs for p in (s[1], s[2])]
    hx = _phase([p[0] for p in ends], cell / 2)
    hy = _phase([p[1] for p in ends], cell / 2)
    cx = _phase([(s[1][0] + s[2][0]) / 2 for s in full], cell)
    cy = _phase([(s[1][1] + s[2][1]) / 2 for s in full], cell)

    def on(p):
        q = cell / 2
        return math.hypot(p[0] - hx - round((p[0] - hx) / q) * q, p[1] - hy - round((p[1] - hy) / q) * q) <= GRID_TOL
    off = 0
    cells = defaultdict(lambda: defaultdict(set))
    for col, a, b, length in legs:
        if not (on(a) and on(b)):
            off += 1
            continue
        mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        here = cells[(round((mx - cx) / cell), round((my - cy) / cell))][col]
        if abs(length - cell) <= 0.15 * cell:
            here.add((b[0] - a[0]) * (b[1] - a[1]) > 0)     # "/" or "\" (in stitch coordinates)
    # a thread makes a cross in a cell when it sews both legs there corner to corner; half legs
    # (corner to middle) are the travel of the thread along the arms, hidden under the cross of a
    # later colour
    two = sum(1 for v in cells.values() if sum(1 for legs_ in v.values() if len(legs_) == 2) > 1)
    crosses = sum(1 for v in cells.values() if any(v.values()))
    return dict(cross_mm=round(cell, 2), crosses=crosses, off_grid=round(off / len(legs), 4),
                two_colour=round(two / max(1, len(cells)), 4))


def needle_hits(pattern, spot_mm=0.3):
    """the most needle penetrations in one 0.3 mm spot (as pesio.needle_hits)"""
    c = Counter((round(x / (spot_mm * 10)), round(y / (spot_mm * 10)))
                for x, y, cmd in pattern.stitches if (cmd & pe.COMMAND_MASK) == pe.STITCH)
    return max(c.values()) if c else 0


def measure(pattern):
    """numbers of an EmbPattern (or a path to any file pyembroidery reads):
    stitches, colors (thread changes + 1), trims (cuts inside a colour: a trim that is not just
    before or after a thread change, nor before the end), min_stitch / max_stitch (mm, shortest / longest needle
    move between two stitches, exact repeats in the same hole left out; min_stitch and short
    leave out the tie-in / tie-off stitches), short (stitches under LIMITS min_stitch), width / height (mm), needle_hits (most stitches into one 0.3 mm spot),
    and for cross-stitch cross_mm, crosses, off_grid, two_colour (see cross_grid; else None)"""
    if isinstance(pattern, str):
        pattern = pe.read(pattern)
    st = pattern.stitches
    n, trims, colors = 0, 0, 1
    after_change = True
    for k, (x, y, c) in enumerate(st):
        c &= pe.COMMAND_MASK
        if c == pe.STITCH:
            n += 1
        elif c == pe.TRIM:
            nxt = next((s[2] & pe.COMMAND_MASK for s in st[k + 1:]
                        if s[2] & pe.COMMAND_MASK not in (pe.TRIM, pe.JUMP)), pe.END)
            if nxt == pe.STITCH and not after_change:
                trims += 1
        elif c == pe.COLOR_CHANGE:
            colors += 1
        if c == pe.COLOR_CHANGE:
            after_change = True         # the cut of a thread change (writers add a trim after it)
        elif c == pe.STITCH:
            after_change = False
    # stitch lengths; the tie-in and tie-off (TIE_STITCHES stitches at both ends of every run of
    # thread) are short on purpose and left out of min_stitch / short
    min_len, max_len, short = math.inf, 0.0, 0
    for _, run in _runs(pattern):
        last = len(run) - 2
        for i, (a, b) in enumerate(zip(run, run[1:])):
            d = math.hypot(b[0] - a[0], b[1] - a[1])
            if d <= 0.05:
                continue
            max_len = max(max_len, d)
            if TIE_STITCHES <= i <= last - TIE_STITCHES:
                min_len = min(min_len, d)
                if d < LIMITS['min_stitch'] - 1e-6:
                    short += 1
    pts = [(x, y) for x, y, c in st if (c & pe.COMMAND_MASK) == pe.STITCH]
    w = h = 0.0
    if pts:
        w = (max(p[0] for p in pts) - min(p[0] for p in pts)) / 10.0
        h = (max(p[1] for p in pts) - min(p[1] for p in pts)) / 10.0
    out = dict(stitches=n, colors=colors, trims=trims,
               min_stitch=round(min_len, 2) if min_len < math.inf else 0.0, short=short,
               max_stitch=round(max_len, 2), width=round(w, 1), height=round(h, 1),
               needle_hits=needle_hits(pattern), cross_mm=None, crosses=None, off_grid=None, two_colour=None)
    g = cross_grid(pattern)
    if g:
        out.update(g)
    return out


def stitches_word(n):
    """'1 stitch', '5 stitches'"""
    return f"{n} stitch" if n == 1 else f"{n} stitches"


def check(numbers, limits=None, hoop=None):
    """[reasons the file fails], empty = it passes. hoop: '4x4', '5x7' or '100x100' (mm)
    to check the size against (None = no size check)"""
    lim = dict(LIMITS, **(limits or {}))
    bad = []
    if hoop:
        fw, fh = hoop_field(hoop)
        w, h = numbers.get('width', 0), numbers.get('height', 0)
        if not ((w <= fw and h <= fh) or (h <= fw and w <= fh)):
            bad.append(f"{w:g} x {h:g} mm does not fit the {hoop} hoop ({fw:g} x {fh:g} mm)")
    most = stitch_limit(lim['stitches'], hoop)
    if numbers['stitches'] > most:
        bad.append(f"{numbers['stitches']} stitches > {most}")
    if numbers['colors'] > lim['colors']:
        bad.append(f"{numbers['colors']} colours > {lim['colors']}")
    if numbers['trims'] > lim['trims']:
        bad.append(f"{numbers['trims']} trims > {lim['trims']}")
    if numbers['short'] > lim['max_short']:
        bad.append(f"{stitches_word(numbers['short'])} shorter than {lim['min_stitch']:g} mm "
                   f"(shortest {numbers['min_stitch']:g}; up to {lim['max_short']} are fine)")
    if numbers.get('max_stitch', 0) > lim['max_stitch'] + 1e-6:
        bad.append(f"a stitch of {numbers['max_stitch']:g} mm > {lim['max_stitch']:g}")
    if numbers.get('needle_hits', 0) > lim['needle_hits']:
        bad.append(f"{numbers['needle_hits']} stitches into one needle hole > {lim['needle_hits']}")
    if numbers.get('off_grid') is not None and numbers['off_grid'] > lim['off_grid'] + 1e-9:
        bad.append(f"{numbers['off_grid']:.1%} of the crosses off the grid")
    if numbers.get('two_colour') is not None and numbers['two_colour'] > lim['two_colour'] + 1e-9:
        bad.append(f"{numbers['two_colour']:.1%} of the cells sewn in two colours")
    return bad


COLUMNS = ['file', 'result', 'width', 'height', 'stitches', 'colors', 'trims', 'min_stitch', 'short',
           'max_stitch', 'needle_hits', 'cross_mm', 'crosses', 'off_grid', 'two_colour', 'why']


def line(name, m, bad):
    s = (f"{name}: {m['width']:g} x {m['height']:g} mm, {m['stitches']} stitches, {m['colors']} colours, "
         f"{m['trims']} trims, stitches {m['min_stitch']:g}-{m['max_stitch']:g} mm, "
         f"most hits in one hole {m['needle_hits']}")
    if m.get('cross_mm'):
        s += (f", {m['crosses']} crosses of {m['cross_mm']:g} mm, off grid {m['off_grid']:.1%}, "
              f"two-colour cells {m['two_colour']:.1%}")
    return s + ' -> ' + ('PASS' if not bad else 'FAIL: ' + '; '.join(bad))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument('files', nargs='+', help='embroidery files (wildcards work)')
    ap.add_argument('--hoop', default=None, help='check the size against this hoop: 4x4, 5x7 or 100x100 (mm)')
    ap.add_argument('--csv', default=None, help='also write the numbers to this CSV table')
    a = ap.parse_args(argv)
    files = [f for p in a.files for f in (sorted(glob.glob(p)) or [p])]
    rows = []
    for f in files:
        m = measure(f)
        bad = check(m, hoop=a.hoop)
        print(line(f, m, bad))
        rows.append(dict(file=f, result='PASS' if not bad else 'FAIL', why='; '.join(bad), **m))
    if a.csv:
        import csv
        with open(a.csv, 'w', newline='', encoding='utf-8') as fh:
            w = csv.DictWriter(fh, COLUMNS, extrasaction='ignore')
            w.writeheader()
            w.writerows(rows)
    return 0 if all(r['result'] == 'PASS' for r in rows) else 1


if __name__ == '__main__':
    sys.exit(main())
