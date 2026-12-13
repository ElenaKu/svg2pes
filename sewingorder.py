"""
sewingorder.py - sew the thread colours of a finished design in another order.

The PES is cut into its colour blocks (one block per thread, between colour changes) and
written again with the blocks in the new order. The stitches of every block stay exactly as
they were, so the trims inside the blocks do not change; only the moves between blocks do.

What can change is what lies on top of what. The converters hide some travel stitches (the
thread running from one shape to the next) under colours that are sewn later. When such a
colour now comes first, the travel shows on top of it. check() measures that: every stitch
that is not part of a dense area of its own thread (lines, outlines, travel), and that was
under a dense area (fill, crosses) of a later thread before, but is not now. It also measures
the opposite: lines that now get sewn over by a fill that came before them.
"""
import io

import numpy as np
import pyembroidery as pe

import pesio

CELL = 10          # density grid cell: 1 mm (pattern units are 0.1 mm)
DENSE = 1.2        # mm of thread per mm2 (3 x 3 mm average): fills, hand fills and crosses 1.3-7, a line 0.3


def blocks(pat):
    """the colour blocks of a pattern: [list of (x, y, command)], the moves at the block
    edges (colour change, trim and jump before the first stitch, end) left out"""
    out, cur = [], []
    for x, y, c in pat.stitches:
        cmd = c & pe.COMMAND_MASK
        if cmd == pe.COLOR_CHANGE:
            out.append(cur); cur = []
            continue
        if cmd == pe.END:
            break
        cur.append((x, y, cmd))
    out.append(cur)
    while len(out) > max(1, len(pat.threadlist)) and not any(c == pe.STITCH for _, _, c in out[-1]):
        out.pop()                                  # a colour change right before the end
    trimmed = []
    for b in out:
        i, j = 0, len(b)
        while i < j and b[i][2] in (pe.TRIM, pe.JUMP):
            i += 1
        while j > i and b[j - 1][2] in (pe.TRIM, pe.JUMP):
            j -= 1
        trimmed.append(b[i:j])
    return trimmed


def parse_order(text, threads):
    """--thread-order text -> block order. text: thread numbers (1 = sewn first now) or
    #rrggbb colours, comma separated; the threads named are sewn first, in that order (a colour
    names every thread of that colour), the others after them in the order they had.
    threads: the thread list in sewing order (dicts with hex and design, as stats give it)"""
    n = len(threads)
    order = []
    for item in [s.strip() for s in str(text or '').replace(';', ',').split(',') if s.strip()]:
        if item.startswith('#'):
            h = item.lower()
            idx = [i for i, t in enumerate(threads)
                   if h in (str(t.get('hex', '')).lower(), str(t.get('design', '')).lower())]
            if not idx:
                raise ValueError(f'no thread of colour {item} in the design '
                                 f'({", ".join(sorted({t["hex"] for t in threads}))})')
        else:
            try:
                k = int(item)
            except ValueError:
                raise ValueError(f'{item!r} is neither a thread number nor a colour like #rrggbb')
            if not 1 <= k <= n:
                raise ValueError(f'no thread {k}: the design has threads 1 to {n}')
            idx = [k - 1]
        order += [i for i in idx if i not in order]
    return order + [i for i in range(n) if i not in order]


def _density(block):
    """mm of thread per 1 mm cell of one block: {(cx, cy): mm}"""
    d = {}
    prev = None
    for x, y, cmd in block:
        if cmd != pe.STITCH:
            prev = None
            continue
        if prev is not None:
            L = float(np.hypot(x - prev[0], y - prev[1]))
            n = max(1, int(L / 2.5))                      # a sample every 0.25 mm
            for k in range(n):
                t = (k + 0.5) / n
                c = (int((prev[0] + (x - prev[0]) * t) // CELL), int((prev[1] + (y - prev[1]) * t) // CELL))
                d[c] = d.get(c, 0.0) + L / n / 10.0
        prev = (x, y)
    return d


def _dense_cells(block):
    """cells where the block is a dense area (3 x 3 mm average density >= DENSE)"""
    d = _density(block)
    out = set()
    for (cx, cy) in d:
        for ox in (-1, 0, 1):
            for oy in (-1, 0, 1):
                c = (cx + ox, cy + oy)
                if c in out:
                    continue
                s = sum(d.get((c[0] + i, c[1] + j), 0.0) for i in (-1, 0, 1) for j in (-1, 0, 1))
                if s / 9.0 >= DENSE:
                    out.add(c)
    return out


def _segments(block):
    """the stitch segments of a block: [(cell of the middle, length mm)]"""
    seg, prev = [], None
    for x, y, cmd in block:
        if cmd != pe.STITCH:
            prev = None
            continue
        if prev is not None:
            L = float(np.hypot(x - prev[0], y - prev[1])) / 10.0
            if L > 0.05:
                seg.append((((prev[0] + x) / 2 // CELL, (prev[1] + y) / 2 // CELL), L))
        prev = (x, y)
    return seg


def check(bl, old, new):
    """how the new order changes what is on top: bl = blocks, old / new = block orders.
    Returns {exposed_mm, buried_mm, exposed: {block: mm}, buried: {block: mm}}"""
    dense = [_dense_cells(b) for b in bl]
    pos_old = {b: i for i, b in enumerate(old)}
    pos_new = {b: i for i, b in enumerate(new)}

    def covered(b, cell, pos):
        return any(pos[o] > pos[b] and cell in dense[o] for o in range(len(bl)) if o != b)

    exposed, buried = {}, {}
    for b, blk in enumerate(bl):
        for cell, L in _segments(blk):
            cell = (int(cell[0]), int(cell[1]))
            if cell in dense[b]:
                continue                                    # part of its own fill
            was, now = covered(b, cell, pos_old), covered(b, cell, pos_new)
            if was and not now:
                exposed[b] = exposed.get(b, 0.0) + L
            elif now and not was:
                buried[b] = buried.get(b, 0.0) + L
    return {'exposed_mm': round(sum(exposed.values()), 1), 'buried_mm': round(sum(buried.values()), 1),
            'exposed': {b: round(v, 1) for b, v in exposed.items()},
            'buried': {b: round(v, 1) for b, v in buried.items()}}


def design_trims(pat):
    """trims inside the blocks (the cut at a colour change not counted)"""
    n, after_change = 0, False
    for _, _, c in pat.stitches:
        cmd = c & pe.COMMAND_MASK
        if cmd == pe.COLOR_CHANGE:
            after_change = True
        elif cmd == pe.TRIM:
            n += 0 if after_change else 1
        elif cmd == pe.STITCH:
            after_change = False
    return n


def rebuild(pat, bl, order):
    """a new pattern with the blocks in order (the threads go with their blocks)"""
    out = pe.EmbPattern()
    out.extras.update(pat.extras)
    first = True
    for b in order:
        blk = bl[b]
        out.add_thread(pat.threadlist[b])
        if not blk:
            continue
        x0, y0 = next(((x, y) for x, y, c in blk if c == pe.STITCH), blk[0][:2])
        if not first:
            last = out.stitches[-1]
            out.add_stitch_absolute(pe.COLOR_CHANGE, last[0], last[1])
            out.add_stitch_absolute(pe.TRIM, last[0], last[1])
        out.add_stitch_absolute(pe.JUMP, x0, y0)
        for x, y, c in blk:
            out.add_stitch_absolute(c, x, y)
        first = False
    out.add_stitch_relative(pe.END, 0, 0)
    return out


def reorder(pes, order, base=None, brand='design'):
    """the PES bytes with its colour blocks sewn in order (block indices of this PES, first
    sewn first; a permutation). base: for each block of this PES its place in the order of the
    conversion (to compare the new order with that one; default: this PES is in that order).
    Returns (PES bytes, thread list as threads.apply gives it, report)"""
    pat = pe.read_pes(io.BytesIO(pes))
    bl = blocks(pat)
    n = len(pat.threadlist)
    if len(bl) != n:
        raise ValueError(f'the file has {len(bl)} colour blocks but {n} threads')
    order = [int(i) for i in order]
    if sorted(order) != list(range(n)):
        raise ValueError(f'the order must name each of the {n} threads once')
    base = list(range(n)) if base is None else [int(v) for v in base]
    if sorted(base) != list(range(n)):
        raise ValueError('base must give each thread its place once')
    old = sorted(range(n), key=lambda b: base[b])
    new = rebuild(pat, bl, order)
    buf = io.BytesIO()
    th = pesio.write_pes(new, buf, brand)
    rep = check(bl, old, order)
    rep['trims_before'] = design_trims(pat)
    back = pe.read_pes(io.BytesIO(buf.getvalue()))
    rep['trims'] = design_trims(back)
    rep['base'] = [base[b] for b in order]
    rep['exposed'] = {order.index(b): v for b, v in rep['exposed'].items()}   # by new thread index
    rep['buried'] = {order.index(b): v for b, v in rep['buried'].items()}
    return buf.getvalue(), th, rep


def describe(rep, threads):
    """report lines for people (command line)"""
    lines = [f"trims inside the colours: {rep['trims']} (before {rep['trims_before']})"]
    if rep['exposed_mm'] >= 10:
        who = ', '.join(f"thread {i + 1} {threads[i]['hex']} {v / 10:.1f} cm"
                        for i, v in sorted(rep['exposed'].items()) if v >= 2)
        lines.append(f"warning: {rep['exposed_mm'] / 10:.1f} cm of lines and travel stitches that were hidden "
                     f"under a later colour now show on top ({who})")
    if rep['buried_mm'] >= 10:
        who = ', '.join(f"thread {i + 1} {threads[i]['hex']} {v / 10:.1f} cm"
                        for i, v in sorted(rep['buried'].items()) if v >= 2)
        lines.append(f"warning: {rep['buried_mm'] / 10:.1f} cm of lines are now sewn over by a fill or crosses ({who})")
    return lines


def add_arguments(ap):
    ap.add_argument('--thread-order', default=None,
                    help='sew the thread colours in another order: thread numbers (as the converter lists '
                         'them) or #rrggbb colours, comma separated, sewn first in that order; the other '
                         'threads follow in their own order. Example: --thread-order "#000000,3"')


def run_cli(path, text, brand='design'):
    """--thread-order on a written PES file: rewrite it in the new order and print the report"""
    with open(path, 'rb') as f:
        data = f.read()
    pat = pe.read_pes(io.BytesIO(data))
    import threads as thr
    current = thr.apply(pat, 'design')
    try:
        order = parse_order(text, current)
    except ValueError as e:
        raise SystemExit(f'--thread-order: {e}')
    if order == list(range(len(order))):
        print('--thread-order: the threads are already sewn in this order')
        return
    data, th, rep = reorder(data, order, brand=brand)
    with open(path, 'wb') as f:
        f.write(data)
    print('sewing order: ' + ', '.join(f"{i + 1} {t['hex']}" for i, t in enumerate(th)))
    for line in describe(rep, th):
        print(line)
