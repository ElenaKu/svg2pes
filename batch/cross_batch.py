"""cross_batch.py - every SVG in a folder in all cross-stitch styles, several numbers of
thread colours, two hoops and every machine format (used by cross_folder.bat).

    py batch/cross_batch.py FOLDER --colors 3 4 6 [--hoops 4x5 5x7] [--formats pes dst ...]

For drawing.svg the results go into FOLDER/drawing/, one subfolder per format:
    drawing/PES/drawing_cross_4col_5x7.pes
    drawing/DST/drawing_cross_4col_5x7.dst
    ...
    drawing/preview/drawing_cross_4col_5x7.png
"Lines of crosses" (cross-lines) is sewn in one colour, so it is made once per hoop.
"""
import argparse
import concurrent.futures as cf
import glob
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import pesio      # noqa: E402
import presets    # noqa: E402

SVG2PES = os.path.join(ROOT, 'svg2pes.py')
ONE_COLOUR = ('cross-lines',)


def cross_styles():
    """ids of the ready-made cross-stitch styles for drawings (presets.py)"""
    return [s['id'] for s in presets.STYLES
            if s['kind'] == 'svg' and str(s['options'].get('mode', '')).startswith('cross')]


def jobs(svg, colours, hoops):
    name = os.path.splitext(os.path.basename(svg))[0]
    out = os.path.join(os.path.dirname(svg), name)
    for style in cross_styles():
        for k in ([None] if style in ONE_COLOUR else colours):
            for hoop in hoops:
                tag = f'{name}_{style}' + (f'_{k}col' if k else '') + f'_{hoop}'
                yield svg, out, tag, style, k, hoop


def run(job, formats):
    svg, out, tag, style, k, hoop = job
    pes_dir = os.path.join(out, 'PES')
    prev_dir = os.path.join(out, 'preview')
    os.makedirs(pes_dir, exist_ok=True)
    os.makedirs(prev_dir, exist_ok=True)
    pes = os.path.join(pes_dir, tag + '.pes')
    cmd = [sys.executable, SVG2PES, svg, pes, '--style', style, '--fit-hoop', hoop,
           '--preview', os.path.join(prev_dir, tag + '.png')]
    if k:
        cmd += ['--colors', str(k)]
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


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('folder', nargs='?', default='.', help='folder with the SVG files (default: current)')
    ap.add_argument('--colors', type=int, nargs='+', default=[4], help='numbers of thread colours, e.g. 3 4 6')
    ap.add_argument('--hoops', nargs='+', default=['4x5', '5x7'], help='hoops (default 4x5 5x7)')
    ap.add_argument('--formats', nargs='+', choices=list(pesio.FORMATS), default=list(pesio.FORMATS),
                    help='output formats (default: all)')
    ap.add_argument('--workers', type=int, default=max(1, (os.cpu_count() or 2) - 1),
                    help='conversions run at the same time (default: processor cores - 1)')
    a = ap.parse_args()
    svgs = sorted(glob.glob(os.path.join(os.path.abspath(a.folder), '*.svg')))
    if not svgs:
        raise SystemExit(f'no SVG files in {os.path.abspath(a.folder)}')
    todo = [j for s in svgs for j in jobs(s, a.colors, a.hoops)]
    print(f'{len(svgs)} SVG file(s), {len(todo)} designs, styles: {", ".join(cross_styles())}, '
          f'colours: {" ".join(map(str, a.colors))}, hoops: {" ".join(a.hoops)}, '
          f'formats: {" ".join(f.upper() for f in a.formats)}')
    failed = []
    with cf.ThreadPoolExecutor(a.workers) as ex:
        for n, (tag, err) in enumerate(ex.map(lambda j: run(j, a.formats), todo), 1):
            print(f'[{n}/{len(todo)}] {tag}' + (f'  FAILED: {err[0]}' if err else ''))
            if err:
                failed.append(tag)
    print(f'Done: {len(todo) - len(failed)} made, {len(failed)} failed.')
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
