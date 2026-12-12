"""cross_batch.py - every SVG in a folder in all cross-stitch styles, several numbers of
thread colours, two hoops and every machine format (used by cross_folder.bat).

    py batch/cross_batch.py FOLDER --colors 3 4 6 [--hoops 4x4 5x7] [--formats pes dst ...]
                            [--shades blend|merge|both]

For drawing.svg the results go into FOLDER/drawing/, one subfolder per format:
    drawing/PES/drawing_cross_4col_5x7.pes
    drawing/DST/drawing_cross_4col_5x7.dst
    ...
    drawing/preview/drawing_cross_4col_5x7.png
"Lines of crosses" (cross-lines) is sewn in one colour, so it is made once per hoop.
--shades: colours that lose their own thread take the nearest thread (merge, the default:
every cross is one thread, files for sale), are kept as blends of two threads sewn over the
same crosses (blend), or both versions are made (both: file names end in _blend / _nearest).
"""
import argparse
import concurrent.futures as cf
import glob
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import pesio      # noqa: E402
import presets    # noqa: E402

SVG2PES = os.path.join(ROOT, 'svg2pes.py')
ONE_COLOUR = ('cross-lines',)
FABRIC = None       # --fabric for every design (set from the command line)
PLAIN = False       # --plain-preview


def cross_styles():
    """ids of the ready-made cross-stitch styles for drawings (presets.py)"""
    return [s['id'] for s in presets.STYLES
            if s['kind'] == 'svg' and str(s['options'].get('mode', '')).startswith('cross')]


SHADE_TAGS = {'blend': 'blend', 'merge': 'nearest'}


def jobs(svg, colours, hoops, shades='merge'):
    name = os.path.splitext(os.path.basename(svg))[0]
    out = os.path.join(os.path.dirname(svg), name)
    for style in cross_styles():
        for k in ([None] if style in ONE_COLOUR else colours):
            for sh in (['blend'] if not k else ['blend', 'merge'] if shades == 'both' else [shades]):
                for hoop in hoops:
                    tag = (f'{name}_{style}' + (f'_{k}col' if k else '')
                           + (f'_{SHADE_TAGS[sh]}' if k and shades == 'both' else '') + f'_{hoop}')
                    yield svg, out, tag, style, k, hoop, sh


def run(job, formats):
    svg, out, tag, style, k, hoop, shades = job
    pes_dir = os.path.join(out, 'PES')
    prev_dir = os.path.join(out, 'preview')
    os.makedirs(pes_dir, exist_ok=True)
    os.makedirs(prev_dir, exist_ok=True)
    pes = os.path.join(pes_dir, tag + '.pes')
    cmd = [sys.executable, SVG2PES, svg, pes, '--style', style, '--fit-hoop', hoop,
           '--preview', os.path.join(prev_dir, tag + '.png')]
    if k:
        cmd += ['--colors', str(k), '--shades', shades]
    if FABRIC:
        cmd += ['--fabric', FABRIC]
    if PLAIN:
        cmd += ['--preview-plain']
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(pes):
        return tag, (r.stderr or r.stdout).strip().splitlines()[-1:] or ['failed']
    for fmt in formats:
        if fmt == 'pes':
            continue
        d = os.path.join(out, fmt.upper())
        os.makedirs(d, exist_ok=True)
        with open(pes, 'rb') as f:
            data = pesio.export(f.read(), fmt)
        with open(os.path.join(d, f'{tag}.{fmt}'), 'wb') as f:
            f.write(data)
    if 'pes' not in formats:
        os.remove(pes)
    return tag, None


def _hms(sec):
    sec = int(sec)
    return f'{sec // 3600}:{sec // 60 % 60:02d}:{sec % 60:02d}'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('folder', nargs='?', default='.', help='folder with the SVG files (default: current)')
    ap.add_argument('--colors', type=int, nargs='+', default=[4], help='numbers of thread colours, e.g. 3 4 6')
    ap.add_argument('--shades', choices=['blend', 'merge', 'both'], default='merge',
                    help='colours without their own thread: merge = the nearest kept thread, one thread per '
                         'cross (default); blend = blends of two kept threads over the same crosses; '
                         'both = make both versions')
    ap.add_argument('--hoops', nargs='+', default=['4x4', '5x7'], help='hoops (default 4x4 5x7)')
    ap.add_argument('--formats', nargs='+', choices=list(pesio.FORMATS), default=list(pesio.FORMATS),
                    help='output formats (default: all)')
    ap.add_argument('--fabric', default='light', metavar='light|dark|#rrggbb',
                    help='the fabric the designs are for (default light): crosses that would not show on it are '
                         'left out (on light fabric white, on dark fabric the colours close to it; white is sewn), '
                         'previews are drawn on it')
    ap.add_argument('--plain-preview', action='store_true',
                    help='previews without the line of text and the swatches, cut to the design: ready for a listing')
    ap.add_argument('--jobs', '--workers', dest='jobs', type=int, default=0,
                    help='conversions run at the same time, each in its own process '
                         '(default 0 = one per processor core)')
    a = ap.parse_args()
    global FABRIC, PLAIN
    FABRIC, PLAIN = a.fabric, a.plain_preview
    svgs = sorted(glob.glob(os.path.join(os.path.abspath(a.folder), '*.svg')))
    if not svgs:
        raise SystemExit(f'no SVG files in {os.path.abspath(a.folder)}')
    todo = [j for s in svgs for j in jobs(s, a.colors, a.hoops, a.shades)]
    print(f'{len(svgs)} SVG file(s), {len(todo)} designs, styles: {", ".join(cross_styles())}, '
          f'colours: {" ".join(map(str, a.colors))} ({a.shades}), hoops: {" ".join(a.hoops)}, '
          f'formats: {" ".join(f.upper() for f in a.formats)}')
    jobs_n = a.jobs if a.jobs > 0 else (os.cpu_count() or 2)
    print(f'{jobs_n} conversions at the same time (--jobs); each line appears when its design is ready')
    failed = []
    t0 = time.time()
    # every conversion is its own python process (svg2pes.py); threads here only start and
    # wait for them, so the work really runs on all processor cores
    with cf.ThreadPoolExecutor(jobs_n) as ex:
        futs = [ex.submit(run, j, a.formats) for j in todo]
        for n, fut in enumerate(cf.as_completed(futs), 1):
            tag, err = fut.result()
            el = time.time() - t0
            left = el / n * (len(todo) - n)
            print(f'[{n}/{len(todo)}] {tag}' + (f'  FAILED: {err[0]}' if err else '')
                  + f'   ({_hms(el)} so far, about {_hms(left)} left)', flush=True)
            if err:
                failed.append(tag)
    print(f'Done in {_hms(time.time() - t0)}: {len(todo) - len(failed)} made, {len(failed)} failed.')
    for tag in failed:
        print(f'  failed: {tag}')
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
