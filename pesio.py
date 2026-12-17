"""
pesio.py - writing embroidery files: tie-in / tie-off stitches, the PES file with its threads,
the other machine formats, and the statistics of a finished design.
"""
import io
import math
import os
import re

import numpy as np
import pyembroidery as pe

import threads

# length of the tie stitches, mm (--tie-len sets it for one conversion)
TIE_MM = 0.7
# write_pes leaves out needle points that make stitches shorter than this, mm (--drop-short; 0 = off)
DROP_SHORT = 0.0


def lock(points, at_start, n=2, l=None):
    """small back-and-forth tie stitches along the first/last segment"""
    l = TIE_MM if l is None else l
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


def drop_short(pattern, min_mm):
    """remove needle points that make a stitch shorter than min_mm (mm): such a point is skipped and
    the next stitch goes on from the last kept one. The first and the last point of every run (between
    jumps, trims and thread changes) stay where they are. Returns the number of points removed.
    min_mm 0 = nothing changes."""
    if not min_mm or min_mm <= 0:
        return 0
    lim = min_mm * 10.0 - 1e-6
    out, removed = [], 0
    run, pending = [], None         # kept stitches of the current run; the last skipped point

    def dist(a, b):
        return math.hypot(a[0] - b[0], a[1] - b[1])

    def close_run():
        nonlocal removed, pending
        if pending is not None:
            # the run ends on a skipped point: it must stay, the kept points before it give way
            while len(run) >= 2 and dist(run[-1], pending) < lim:
                run.pop()
                removed += 1
            run.append(pending)
            removed -= 1
            pending = None
        out.extend(run)
        run.clear()

    for x, y, c in pattern.stitches:
        if (c & pe.COMMAND_MASK) == pe.STITCH:
            p = [x, y, c]
            if run and dist(run[-1], p) < lim:
                pending = p
                removed += 1
                continue
            pending = None
            run.append(p)
        else:
            close_run()
            out.append([x, y, c])
    close_run()
    pattern.stitches = out
    return removed


MACHINE_MAX_STITCH_MM = 12.1


def pes_settings():
    """settings for pe.write_pes (a fresh dict: the writer adds keys to it)"""
    return {'pes version': 6, 'max_stitch': int(MACHINE_MAX_STITCH_MM * 10)}


# tokens of our file names that are not part of the design's name (see design_name)
_NOT_NAME = re.compile(r'^(v\d+|seed|\d{6,}|\d+col|\d+(\.\d+)?x\d+(\.\d+)?|\d+(\.\d+)?mm|blend|nearest|light|dark|'
                       r'preview|final|copy|p\d)$', re.I)


def design_name(path_or_stem):
    """A design name for buyers from our file name: 'rose27_006_romeo_balcony_v02_seed_20330217_
    cross-small_12col_4x4' -> '006 Romeo Balcony'. Leaves out variant / seed / colour count / hoop /
    fabric tokens, style ids (anything with a hyphen) and series tags that mix letters and digits."""
    stem = os.path.splitext(os.path.basename(str(path_or_stem)))[0]
    words = []
    for t in re.split(r'[_\s]+', stem):
        if not t or '-' in t or _NOT_NAME.match(t) or (re.search(r'\d', t) and re.search(r'[a-z]', t, re.I)):
            continue
        words.append(t if t.isdigit() else t.capitalize())
    return ' '.join(words) or stem


def write_pes(pat, out, brand='design', name=None):
    """write the PES (file path or stream) with the threads of --threads brand
    (threads.py); returns the thread list in sewing order. name: the design name kept in the
    file (shown by the machine and the software, the label of a DST); default: design_name of
    the file path, when out is a path"""
    if name or (isinstance(out, str) and not pat.extras.get('name')):
        pat.extras['name'] = name or design_name(out)
    th = threads.apply(pat, brand)
    drop_short(pat, DROP_SHORT)
    pe.write_pes(pat, out, pes_settings())
    return th


def recolour(pes, colours, brand='design'):
    """the PES bytes with some threads changed: colours = {thread index (0 = first
    colour block): '#rrggbb'}. With a thread brand the new colour is matched to the
    nearest thread of that brand (the other threads keep theirs). The stitches are
    not touched. Returns (PES bytes, thread list as threads.apply gives it)."""
    pat = pe.read_pes(io.BytesIO(pes))
    for i, hexc in colours.items():
        i = int(i)
        if not 0 <= i < len(pat.threadlist):
            raise ValueError(f'no thread {i + 1} in the design')
        hexc = str(hexc).strip().lower()
        if not re.fullmatch(r'#[0-9a-f]{6}', hexc):
            raise ValueError(f'{hexc!r} is not a colour like #rrggbb')
        th = pat.threadlist[i]
        th.color = int(hexc[1:], 16)
        th.design_hex = hexc                     # the brand thread is matched to the new colour
        th.catalog_number = th.brand = th.chart = None
        th.description = f'Thread {i + 1}'
    buf = io.BytesIO()
    th = write_pes(pat, buf, brand)
    return buf.getvalue(), th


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
DST_LABEL = 16     # characters of the design name a DST header holds


def export(pes, fmt='pes', name=None):
    """the PES bytes rewritten in format fmt (a FORMATS key); bytes. name: the design name to
    write into the file (DST label, PES / JEF / VP3 name); default: the one the PES has"""
    fmt = (fmt or 'pes').lower()
    if fmt not in FORMATS:
        raise ValueError(f'unknown format {fmt}: use one of {", ".join(FORMATS)}')
    if fmt == 'pes' and not name:
        return pes
    pat = pe.read_pes(io.BytesIO(pes))
    if name:
        pat.extras['name'] = name
    if fmt == 'dst' and pat.extras.get('name'):
        # the DST label field has 16 characters; a longer one shifts the rest of the header
        pat.extras['name'] = str(pat.extras['name'])[:DST_LABEL].rstrip()
    if fmt == 'pes':
        buf = io.BytesIO()
        pe.write_pes(pat, buf, pes_settings())
        return buf.getvalue()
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


def pes_bytes(pat, stats, brand='design'):
    """the finished design as PES bytes, read back to check it: stats get the threads
    (with brand names) and the statistics of the file as written"""
    buf = io.BytesIO()
    stats['threads'] = write_pes(pat, buf, brand)
    data = buf.getvalue()
    stats.update(stitch_stats(pe.read_pes(io.BytesIO(data))))
    return data


def save_pes(pat, stats, path, brand='design'):
    """write the PES file, read it back and add its statistics to stats (command line)"""
    stats['threads'] = write_pes(pat, path, brand)
    stats.update(stitch_stats(pe.read_pes(path)))


def mode_result(pat, stats, brand, stitch_pts, thread_idx, mask, rgb, ppmm, palette=None):
    """what a colour mode's convert() returns (the shape of handfill.convert): the PES bytes
    (stats get the threads and the file's statistics), the stitches and their thread
    numbers, the palette (#rrggbb; default: the hex of stats['palette']), the design's mask
    and colour picture at ppmm pixels per mm"""
    data = pes_bytes(pat, stats, brand)
    if palette is None:
        palette = [p['hex'] for p in stats['palette']]
    return dict(pes=data, stats=stats, stitch_pts=stitch_pts, thread_idx=thread_idx, palette=palette,
                mask=mask, rgb=rgb, ppmm=ppmm)
