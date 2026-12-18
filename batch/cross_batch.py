"""cross_batch.py - every SVG in a folder in all cross-stitch styles, several numbers of
thread colours, two hoops and every machine format (used by cross_folder.bat).

    py batch/cross_batch.py FOLDER --colors 3 4 6 [--hoops 4x4 5x7] [--formats pes dst ...]
                            [--shades blend|merge|both] [--fabric light dark] [--threads madeira-polyneon|madeira-rayon|floriani|brother|isacord|dmc|design]

For drawing.svg the results go into FOLDER/drawing/, one subfolder per format:
    drawing/PES/drawing_cross_4col_5x7.pes
    drawing/DST/drawing_cross_4col_5x7.dst
    ...
    drawing/preview/drawing_cross_4col_5x7.png
--sale: only the styles for sale files (sketch, sketch-tatami, sketch-crosshatch, cross-sale, cross-sale-outline, cross-sale-half), 5 colours
and the 4x4 hoop unless given, and every design is checked (qc.py): one that keeps the limits
(13000 stitches in 4x4, more in bigger hoops, 8 colours, 20 trims, no stitch under 0.8 mm) goes into drawing/ready/<FORMAT>/,
one that does not into drawing/review/<FORMAT>/; FOLDER/qc.csv lists every design with its
numbers and why it is in review. --qc / --no-qc turn the check on or off for any batch.
"Lines of crosses" (cross-lines) is sewn in one colour, so it is made once per hoop.
--shades: colours that lose their own thread take the nearest thread (merge, the default:
every cross is one thread, files for sale), are kept as blends of two threads sewn over the
same crosses (blend), or both versions are made (both: file names end in _blend / _nearest).
--fabric light dark: every design is made for light fabric and again for dark fabric (white areas
sewn in white, dark outlines in cream, charcoal preview); the dark files end in _dark_<hoop>.
--threads: every colour becomes the nearest thread of this brand, with its number and name in
the file (default madeira-polyneon; design = the exact design colours, no thread numbers).
--hoops auto: 4x4 for a design the crosses keep readable at that size, 5x7 when its readability
(the share of the drawing's edges the crosses keep, see crossstitch.readability) is under 0.8.
--pack: one ZIP per design for buyers, drawing/ready/ZIP/<file>.zip (drawing/ZIP/ without the
check): every format with clean names and the design name in the files, a colour chart PDF and a
preview picture on the fabric (cfpack.design_zip).
The check (qc.py) also tests the size against the hoop, the longest stitch, needle holes hit more
than 8 times and, for crosses, crosses off the common grid and grid cells sewn in two colours.
--overwrite: what to do with designs whose files are already there from an earlier run
(in drawing/<FORMAT>/, ready/, review/ or _deleted/ of the results viewer): ask (the default:
asks once, before the work starts), yes (make them again and overwrite the files) or
no (skip them, only the missing designs are made).
"""
import argparse
import concurrent.futures as cf
import glob
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import pesio      # noqa: E402
import presets    # noqa: E402
import qc         # noqa: E402
import threads    # noqa: E402

SVG2PES = os.path.join(ROOT, 'svg2pes.py')
FIT_JOBS = 1     # tries of the trim budget at the same time per design: 1 while designs share the cores
ONE_COLOUR = ('cross-lines',)
FIXED_THREADS = ('botanical-sketch',)    # its own six rose threads: no --colors
DEFAULT_THREADS = 'madeira-polyneon'     # thread brand written into the files (numbers and names)
CROSS_GROW = 0.0     # --cross-grow: cross size grows with the design past this length (95 = 4x4)
PACK = False     # --pack: a ZIP for buyers per design
AUTO_HOOPS = ('4x4', '5x7')     # --hoops auto: the small hoop, and the one for designs it makes unreadable


SALE_STYLES = ('sketch', 'sketch-tatami', 'sketch-crosshatch', 'sketch-mixed', 'cross-sale', 'cross-sale-outline', 'cross-sale-half')


def cross_styles(sale=False):
    """ids of the ready-made cross-stitch styles for drawings (presets.py): the styles for sale
    files with sale=True, else all the others"""
    if sale:
        return list(SALE_STYLES)
    return [s['id'] for s in presets.STYLES
            if s['kind'] == 'svg' and str(s['options'].get('mode', '')).startswith('cross')
            and s['id'] not in SALE_STYLES]


SHADE_TAGS = {'blend': 'blend', 'merge': 'nearest'}


def fabric_tag(fabric):
    """the part of a file name that tells the fabric: nothing for light fabric, _dark for dark
    fabric, _fab<rrggbb> for a fabric colour of its own"""
    f = str(fabric).strip().lower()
    if f in ('', 'light'):
        return ''
    if f == 'dark':
        return '_dark'
    return '_fab' + f.lstrip('#')


def check_fabric(fabric):
    """light, dark or #rrggbb (the # may be left out: a bat file eats it less easily)"""
    f = str(fabric).strip().lower()
    if f in ('light', 'dark'):
        return f
    if re.fullmatch(r'#?[0-9a-f]{6}', f):
        return '#' + f.lstrip('#')
    raise SystemExit(f'--fabric: light, dark or #rrggbb, not {fabric!r}')


def check_hoop(hoop):
    """a hoop name svg2pes.py knows (4x4, 5x7, 6x8, ...), auto, or a sewing field in mm like 150x200;
    checked once before the run, so a hoop it cannot use stops it at once instead of failing every design"""
    h = str(hoop).strip().lower().replace('×', 'x').replace('"', '').replace('mm', '').replace(' ', '')
    if h == 'auto' or h in qc.HOOPS:
        return h
    m = re.fullmatch(r'(\d+)x(\d+)', h)
    if not m or min(int(m[1]), int(m[2])) < 20:
        raise SystemExit(f'--hoops: {hoop!r} is not a hoop known here ({" ".join(qc.HOOPS)}); give its sewing '
                         f'field in mm instead, e.g. 150x200, or edit the HOOPS line of the bat')
    return h


def jobs(svg, colours, hoops, shades='merge', sale=False, styles=None, fabrics=('light',)):
    name = os.path.splitext(os.path.basename(svg))[0]
    out = os.path.join(os.path.dirname(svg), name)
    for style in (styles or cross_styles(sale)):
        for k in ([None] if style in ONE_COLOUR + FIXED_THREADS else colours):
            for sh in (['blend'] if not k else ['blend', 'merge'] if shades == 'both' else [shades]):
                for fabric in fabrics:
                    for hoop in hoops:
                        tag = (f'{name}_{style}' + (f'_{k}col' if k else '')
                               + (f'_{SHADE_TAGS[sh]}' if k and shades == 'both' else '')
                               + fabric_tag(fabric) + f'_{hoop}')
                        yield svg, out, tag, style, k, hoop, sh, fabric


def svg2pes_cmd(job, hoop, pes, brand):
    svg, out, tag, style, k, _, shades, fabric = job
    cmd = [sys.executable, SVG2PES, svg, pes, '--style', style, '--fit-hoop', hoop,
           '--fabric', fabric, '--fit-jobs', str(FIT_JOBS), '--threads', brand]
    if CROSS_GROW > 0 and style.startswith('cross'):
        cmd += ['--cross-grow', f'{CROSS_GROW:g}']
    if k:
        cmd += ['--colors', str(k)]
        if style not in SALE_STYLES:        # the sale styles always take the nearest thread
            cmd += ['--shades', shades]
    return cmd


def readability_of(text):
    """the readability the converter printed (machine cross-stitch), or None"""
    m = re.search(r'readability ([0-9.]+)', text or '')
    return float(m.group(1)) if m else None


def pick_hoop(job, brand):
    """--hoops auto: the small hoop, unless the design made for it loses too much of the drawing
    (readability under crossstitch.READABLE_MIN): then the big one"""
    import tempfile
    import crossstitch
    small, big = AUTO_HOOPS
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run(svg2pes_cmd(job, small, os.path.join(tmp, 'probe.pes'), brand) + ['--no-preview'],
                           capture_output=True, text=True)
    score = readability_of(r.stdout)
    return big if score is not None and score < crossstitch.READABLE_MIN else small


def run(job, formats, check=False, limits=None, brand=DEFAULT_THREADS):
    """make one design; with check, measure it (qc.py) and put its files into ready/ or review/.
    Returns (tag, error lines or None, qc row or None)"""
    svg, out, tag, style, k, hoop, shades, fabric = job
    if hoop == 'auto':
        hoop = pick_hoop(job, brand)
        tag = re.sub(r'_auto$', '_' + hoop, tag)
    pes_dir = os.path.join(out, 'PES')
    if check:
        # made in a scratch folder first, then moved into ready/ or review/
        pes_dir = os.path.join(out, '_making', tag)
    prev_dir = os.path.join(out, 'preview')
    os.makedirs(pes_dir, exist_ok=True)
    os.makedirs(prev_dir, exist_ok=True)
    pes = os.path.join(pes_dir, tag + '.pes')
    cmd = svg2pes_cmd(job, hoop, pes, brand) + ['--preview', os.path.join(prev_dir, tag + '.png')]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(pes):
        return tag, (r.stderr or r.stdout).strip().splitlines()[-1:] or ['failed'], None
    row = None
    base = out
    if check:
        m = qc.measure(pes)
        if not style.startswith('cross'):
            # sketch cross-hatching is diagonal stitches too; it is not cross-stitch, so no grid check
            m.update(cross_mm=None, crosses=None, off_grid=None, two_colour=None)
        m['readability'] = readability_of(r.stdout)
        bad = qc.check(m, limits, hoop=hoop)
        place = 'review' if bad else 'ready'
        row = dict(design=os.path.basename(out), file=tag, result=place, **m, why='; '.join(bad))
        base = os.path.join(out, place)
        for other in ('ready', 'review'):       # a design made again may change its place
            if other != place:
                for fmt in pesio.FORMATS:
                    old = os.path.join(out, other, fmt.upper(), f'{tag}.{fmt}')
                    if os.path.exists(old):
                        os.remove(old)
        final = os.path.join(base, 'PES')
        os.makedirs(final, exist_ok=True)
        os.replace(pes, os.path.join(final, tag + '.pes'))
        for d_ in (pes_dir, os.path.dirname(pes_dir)):
            try:
                os.rmdir(d_)
            except OSError:         # another design is still being made there
                pass
        pes = os.path.join(final, tag + '.pes')
    for fmt in formats:
        if fmt == 'pes':
            continue
        d = os.path.join(base, fmt.upper())
        os.makedirs(d, exist_ok=True)
        with open(pes, 'rb') as f:
            data = pesio.export(f.read(), fmt)
        with open(os.path.join(d, f'{tag}.{fmt}'), 'wb') as f:
            f.write(data)
    if PACK and (row is None or row['result'] == 'ready'):
        import cfpack
        import common
        zdir = os.path.join(base, 'ZIP')
        os.makedirs(zdir, exist_ok=True)
        with open(pes, 'rb') as f:
            data = cfpack.design_zip(f.read(), pesio.design_name(tag), hoop, formats,
                                     fabric=common.fabric_rgb(fabric), fabric_name=fabric)
        with open(os.path.join(zdir, tag + '.zip'), 'wb') as f:
            f.write(data)
    if 'pes' not in formats:
        os.remove(pes)
    return tag, None, row


DONE_PLACES = ('', 'ready', 'review')    # where a design's files may be: drawing/<FMT>, ready/<FMT>, review/<FMT>
DELETED = '_deleted'                     # the results viewer (view_results.py) moves deleted variants here


def already_made(job, formats):
    """True when every format of this design is already there (also moved to _deleted by the viewer)"""
    _, out, tag, *_ = job
    for fmt in formats:
        name = f'{tag}.{fmt}'
        if not any(os.path.exists(os.path.join(out, top, place, fmt.upper(), name))
                   for top in ('', DELETED) for place in DONE_PLACES):
            return False
    return True


def ask_overwrite(n, total):
    """ask once whether the n designs already made are made again; no answer (Enter) = no"""
    print(f'{n} of {total} designs are already there from an earlier run.')
    try:
        ans = input('Make them again and overwrite the files? y = overwrite, n = skip them [n]: ')
    except EOFError:
        ans = ''
    return ans.strip().lower() in ('y', 'yes')


QC_COLUMNS = ['design', 'file', 'result', 'width', 'height', 'stitches', 'colors', 'trims', 'min_stitch', 'short',
              'max_stitch', 'needle_hits', 'cross_mm', 'crosses', 'off_grid', 'two_colour', 'readability', 'why']


def write_qc(folder, rows):
    """FOLDER/qc.csv: the rows of this batch, plus earlier rows of files not made again"""
    import csv
    path = os.path.join(folder, 'qc.csv')
    old = []
    if os.path.exists(path):
        with open(path, newline='', encoding='utf-8') as f:
            made = {r['file'] for r in rows}
            old = [r for r in csv.DictReader(f) if r.get('file') not in made]
    allr = sorted(old + rows, key=lambda r: (r['design'], r['file']))
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, QC_COLUMNS, extrasaction='ignore')
        w.writeheader()
        w.writerows(allr)
    ok = sum(1 for r in rows if r['result'] == 'ready')
    print(f'Quality check: {ok} ready, {len(rows) - ok} for review (list: {path})')


JOB_MB_4X4 = 1200     # memory of one conversion in the 4x4 hoop (sketch styles on a detailed rose), MB
OUT_OF_MEMORY = re.compile(r'MemoryError|Unable to allocate|bad_alloc|out of memory', re.I)


def free_memory_mb():
    """memory free for new programs now, MB (None when it cannot be read)"""
    try:
        if sys.platform == 'win32':
            import ctypes

            class MemStatus(ctypes.Structure):
                _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong),
                            ('ullTotalPhys', ctypes.c_ulonglong), ('ullAvailPhys', ctypes.c_ulonglong),
                            ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong),
                            ('ullTotalVirtual', ctypes.c_ulonglong), ('ullAvailVirtual', ctypes.c_ulonglong),
                            ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]
            st = MemStatus()
            st.dwLength = ctypes.sizeof(MemStatus)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                return st.ullAvailPhys // 2 ** 20
            return None
        with open('/proc/meminfo') as f:
            for line in f:
                if line.startswith('MemAvailable:'):
                    return int(line.split()[1]) // 1024
    except (OSError, ValueError, AttributeError):
        pass
    return None


def job_memory_mb(hoops):
    """about how much memory one conversion takes in the biggest of these hoops, MB: it grows with the
    field (the drawing is rasterised at the size it is sewn)"""
    area = 1.0
    for h in hoops:
        w, hh = qc.hoop_field(AUTO_HOOPS[1] if h == 'auto' else h)
        area = max(area, w * hh / 10000.0)
    return int(JOB_MB_4X4 * (0.4 + 0.6 * area))


def default_jobs(hoops, cores=None, free=None):
    """--jobs 0: one conversion per processor core, but no more than the free memory holds
    (16 big-hoop conversions at once ran a 16-core computer out of memory)"""
    cores = cores or os.cpu_count() or 2
    free = free_memory_mb() if free is None else free
    if not free:
        return cores
    return max(1, min(cores, int(free * 0.8 // job_memory_mb(hoops))))


def _hms(sec):
    sec = int(sec)
    return f'{sec // 3600}:{sec // 60 % 60:02d}:{sec % 60:02d}'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('folder', nargs='?', default='.', help='folder with the SVG files (default: current)')
    ap.add_argument('--sale', action='store_true',
                    help='only the styles for sale files (sketch, sketch-tatami, sketch-crosshatch, cross-sale, cross-sale-outline, cross-sale-half), '
                         'default 5 colours and the 4x4 hoop, checked against the limits (see --qc)')
    ap.add_argument('--styles', nargs='+', default=None,
                    help='only these styles, e.g. --sale --styles sketch-tatami sketch-crosshatch '
                         '(default: all of --sale, or all the cross-stitch styles)')
    ap.add_argument('--qc', action=argparse.BooleanOptionalAction, default=None,
                    help='check every design (qc.py) and put it into <design>/ready/ or <design>/review/, '
                         'with FOLDER/qc.csv (default: on with --sale, off without)')
    ap.add_argument('--qc-stitches', type=int, default=qc.LIMITS['stitches'], help='QC: most stitches in the 4x4 hoop; bigger hoops get more by field area (default 13000: 5x7 30400, 6x8 39000)')
    ap.add_argument('--qc-colors', type=int, default=qc.LIMITS['colors'], help='QC: most thread colours (default 8)')
    ap.add_argument('--qc-trims', type=int, default=qc.LIMITS['trims'], help='QC: most trims (default 20)')
    ap.add_argument('--qc-min-stitch', type=float, default=qc.LIMITS['min_stitch'],
                    help='QC: shortest stitch allowed, mm (default 0.8)')
    ap.add_argument('--qc-max-short', type=int, default=qc.LIMITS['max_short'],
                    help='QC: how many stitches shorter than --qc-min-stitch are still fine (default 10)')
    ap.add_argument('--colors', type=int, nargs='+', default=None,
                    help='numbers of thread colours, e.g. 3 4 6 (default 4; 5 with --sale)')
    ap.add_argument('--shades', choices=['blend', 'merge', 'both'], default='merge',
                    help='colours without their own thread: merge = the nearest kept thread, one thread per '
                         'cross (default); blend = blends of two kept threads over the same crosses; '
                         'both = make both versions')
    ap.add_argument('--threads', choices=threads.CHOICES, default=DEFAULT_THREADS,
                    help='thread brand: every colour becomes the nearest thread of this brand, with its number '
                         f'and name in the file (default {DEFAULT_THREADS}); design = exact design colours, no numbers')
    ap.add_argument('--hoops', nargs='+', default=None,
                    help=f'hoops: {", ".join(qc.HOOPS)} or a field in mm like 150x200 '
                         '(default 4x4 5x7; 4x4 with --sale); auto = 4x4, or 5x7 for a design whose details '
                         'the 4x4 crosses lose (readability under 0.8)')
    ap.add_argument('--cross-grow', type=float, default=0.0, metavar='MM',
                    help='cross styles: the crosses grow with the design in the bigger hoops, so a 5x7 or 6x8 file '
                         'looks like the 4x4 one (95 = sizes of the styles are for the 4x4 hoop: small crosses '
                         '1.5 mm in 4x4, about 2.1 mm in 5x7, 2.4 mm in 6x8). 0 = same cross size in every hoop '
                         '(default 0)')
    ap.add_argument('--pack', action='store_true',
                    help='also one ZIP per design for buyers (<design>/ready/ZIP/): every format with clean names, '
                         'a colour chart PDF and a preview on the fabric')
    ap.add_argument('--qc-needle-hits', type=int, default=qc.LIMITS['needle_hits'],
                    help='QC: most stitches into one needle hole (default 8)')
    ap.add_argument('--fabric', nargs='+', default=['light'],
                    help='fabrics, each its own set of files: light (default; white areas left bare), dark (white '
                         'areas sewn in white, dark outlines in cream; file names end in _dark_<hoop>) or #rrggbb; '
                         'e.g. --fabric light dark')
    ap.add_argument('--formats', nargs='+', choices=list(pesio.FORMATS), default=list(pesio.FORMATS),
                    help='output formats (default: all)')
    ap.add_argument('--jobs', '--workers', dest='jobs', type=int, default=0,
                    help='conversions run at the same time, each in its own process '
                         '(default 0 = one per processor core, fewer when the free memory holds fewer)')
    ap.add_argument('--overwrite', choices=['ask', 'yes', 'no'], default='ask',
                    help='designs already made by an earlier run: ask (default), yes = make them again '
                         'and overwrite the files, no = skip them')
    a = ap.parse_args()
    a.colors = a.colors or ([5] if a.sale else [4])
    a.hoops = a.hoops or (['4x4'] if a.sale else ['4x4', '5x7'])
    a.hoops = list(dict.fromkeys(check_hoop(h) for h in a.hoops))
    a.fabric = list(dict.fromkeys(check_fabric(f) for f in a.fabric))
    check = a.sale if a.qc is None else a.qc
    limits = dict(stitches=a.qc_stitches, colors=a.qc_colors, trims=a.qc_trims, min_stitch=a.qc_min_stitch,
                  needle_hits=a.qc_needle_hits, max_short=a.qc_max_short)
    global PACK, CROSS_GROW
    PACK = a.pack
    CROSS_GROW = max(0.0, a.cross_grow)
    svgs = sorted(glob.glob(os.path.join(os.path.abspath(a.folder), '*.svg')))
    if not svgs:
        raise SystemExit(f'no SVG files in {os.path.abspath(a.folder)}')
    if a.styles:
        import presets
        bad = [s for s in a.styles if s not in presets.names()]
        if bad:
            raise SystemExit(f'unknown style(s): {" ".join(bad)}; known: {" ".join(presets.names())}')
    todo = [j for s in svgs for j in jobs(s, a.colors, a.hoops, a.shades, a.sale, a.styles, a.fabric)]
    print(f'{len(svgs)} SVG file(s), {len(todo)} designs, styles: {", ".join(a.styles or cross_styles(a.sale))}, '
          f'colours: {" ".join(map(str, a.colors))}' + ('' if a.sale else f' ({a.shades})') + f', hoops: {" ".join(a.hoops)}, '
          f'fabrics: {" ".join(a.fabric)}, formats: {" ".join(f.upper() for f in a.formats)}, threads: {a.threads}')
    done = [j for j in todo if already_made(j, a.formats)]
    if done:
        again = a.overwrite == 'yes' or (a.overwrite == 'ask' and ask_overwrite(len(done), len(todo)))
        if again:
            print(f'{len(done)} designs already there will be made again (files overwritten).')
        else:
            skip = set(id(j) for j in done)
            todo = [j for j in todo if id(j) not in skip]
            print(f'{len(done)} designs already there are skipped; {len(todo)} to make.')
            if not todo:
                print('Nothing to make.')
                sys.exit(0)
    jobs_n = a.jobs if a.jobs > 0 else default_jobs(a.hoops)
    cores = os.cpu_count() or 2
    print(f'{jobs_n} conversions at the same time (--jobs)'
          + (f', fewer than the {cores} processor cores so they fit in the free memory' if a.jobs <= 0 and jobs_n < cores else '')
          + '; each line appears when its design is ready')
    failed, rows, short = [], [], []
    t0 = time.time()
    # every conversion is its own python process (svg2pes.py); threads here only start and
    # wait for them, so the work really runs on all processor cores
    with cf.ThreadPoolExecutor(jobs_n) as ex:
        futs = {ex.submit(run, j, a.formats, check, limits, a.threads): j for j in todo}
        for n, fut in enumerate(cf.as_completed(futs), 1):
            tag, err, row = fut.result()
            el = time.time() - t0
            left = el / n * (len(todo) - n)
            if err and OUT_OF_MEMORY.search(err[0]) and jobs_n > 1:
                print(f'[{n}/{len(todo)}] {tag}  out of memory: made again at the end, one at a time', flush=True)
                short.append(futs[fut])
                continue
            print(f'[{n}/{len(todo)}] {tag}' + (f'  FAILED: {err[0]}' if err else '')
                  + (f'  {row["result"].upper()}' + (f' ({row["why"]})' if row['why'] else '') if row else '')
                  + f'   ({_hms(el)} so far, about {_hms(left)} left)', flush=True)
            if err:
                failed.append(tag)
            elif row:
                rows.append(row)
    if short:
        # the computer ran out of memory with several conversions at once: these alone, one after another
        print(f'{len(short)} design(s) ran out of memory with {jobs_n} conversions at once; making them one at a time '
              f'(set JOBS lower in the bat to avoid this)', flush=True)
        for i, j in enumerate(short, 1):
            tag, err, row = run(j, a.formats, check, limits, a.threads)
            if row:
                rows.append(row)
            print(f'[again {i}/{len(short)}] {tag}' + (f'  FAILED: {err[0]}' if err else '')
                  + (f'  {row["result"].upper()}' + (f' ({row["why"]})' if row['why'] else '') if row else ''), flush=True)
            if err:
                failed.append(tag)
    print(f'Done in {_hms(time.time() - t0)}: {len(todo) - len(failed)} made, {len(failed)} failed.')
    if check:
        write_qc(os.path.abspath(a.folder), rows)
    for tag in failed:
        print(f'  failed: {tag}')
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
