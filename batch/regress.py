"""regress.py - a fixed set of designs made again after every change of the converter, their
numbers compared with the run before (used by regress_folder.bat).

    py batch/regress.py FOLDER [--style cross-small] [--colors 12] [--hoop 4x4] [--designs a.svg b.svg ...]

FOLDER holds the test drawings (SVG). The set is the first 6 SVGs by name, or --designs, and is
written into FOLDER/_regression/set.txt on the first run, so later runs use the same designs
(delete set.txt to choose again). Every run makes the designs with svg2pes.py into
FOLDER/_regression/<date_time>/ (PES and preview), measures them with qc.py and keeps the numbers
in FOLDER/_regression/runs.json. The table shows each number with its change against the last run;
a number that got worse is marked with !, a check that newly fails with FAIL.

Your drawings stay in your folder: nothing of them goes into the repository.
"""
import argparse
import datetime
import glob
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import qc    # noqa: E402

SVG2PES = os.path.join(ROOT, 'svg2pes.py')
SET_SIZE = 6
# number -> True when bigger is worse, False when smaller is worse
WORSE_UP = dict(stitches=True, colors=True, trims=True, short=True, needle_hits=True, off_grid=True,
                two_colour=True, max_stitch=True, min_stitch=False, readability=False)
SHOWN = ['stitches', 'colors', 'trims', 'min_stitch', 'needle_hits', 'off_grid', 'two_colour', 'readability']


def design_set(folder, designs=None):
    reg = os.path.join(folder, '_regression')
    os.makedirs(reg, exist_ok=True)
    path = os.path.join(reg, 'set.txt')
    if designs:
        names = [os.path.basename(d) for d in designs]
    elif os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            names = [ln.strip() for ln in f if ln.strip()]
    else:
        names = [os.path.basename(p) for p in sorted(glob.glob(os.path.join(folder, '*.svg')))[:SET_SIZE]]
    missing = [n for n in names if not os.path.exists(os.path.join(folder, n))]
    if missing:
        raise SystemExit(f'not in {folder}: {", ".join(missing)}')
    if not names:
        raise SystemExit(f'no SVG files in {folder}')
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(names) + '\n')
    return names


def make(folder, name, out, style, colors, hoop, shades='merge', converter=SVG2PES):
    stem = os.path.splitext(name)[0]
    pes = os.path.join(out, stem + '.pes')
    cmd = [sys.executable, converter, os.path.join(folder, name), pes, '--style', style, '--fit-hoop', hoop,
           '--preview', os.path.join(out, stem + '.png')]
    if colors:
        cmd += ['--colors', str(colors), '--shades', shades]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(pes):
        return dict(error=((r.stderr or r.stdout).strip().splitlines() or ['failed'])[-1])
    m = qc.measure(pes)
    s = re.search(r'readability ([0-9.]+)', r.stdout)
    m['readability'] = float(s.group(1)) if s else None
    m['fails'] = qc.check(m, hoop=hoop)
    return m


def fmt(v):
    if v is None:
        return '-'
    if isinstance(v, float):
        return f'{v:.3g}' if abs(v) < 1 else f'{v:.1f}'
    return str(v)


def compare(now, before):
    """lines of the table: every design, every number with its change"""
    lines = []
    for name, m in now.items():
        b = (before or {}).get(name, {})
        if 'error' in m:
            lines.append(f'{name}: FAILED {m["error"]}')
            continue
        cells = []
        for k in SHOWN:
            v, w = m.get(k), b.get(k)
            cell = f'{k} {fmt(v)}'
            if isinstance(v, (int, float)) and isinstance(w, (int, float)) and v != w:
                d = v - w
                worse = (d > 0) == WORSE_UP[k]
                cell += f' ({"+" if d > 0 else ""}{fmt(d)}{"!" if worse else ""})'
            cells.append(cell)
        lines.append(f'{name}: ' + ', '.join(cells)
                     + ('  PASS' if not m['fails'] else '  FAIL: ' + '; '.join(m['fails']))
                     + ('  NEW FAIL' if b and not b.get('fails') and m['fails'] else ''))
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument('folder', nargs='?', default='.', help='folder with the test drawings (default: current)')
    ap.add_argument('--style', default='cross-small', help='style to make them in (default cross-small)')
    ap.add_argument('--colors', type=int, default=12, help='thread colours (default 12; 0 = the style\'s own)')
    ap.add_argument('--hoop', default='4x4', help='hoop (default 4x4)')
    ap.add_argument('--shades', choices=['merge', 'blend'], default='merge',
                    help='colours without their own thread: merge = nearest thread, one per cross (default, as '
                         'the folder batch); blend = blends of two threads')
    ap.add_argument('--converter', default=SVG2PES,
                    help='the svg2pes.py to run (default: this one); another copy, e.g. the version before a '
                         'change, to compare the two')
    ap.add_argument('--designs', nargs='+', default=None, help='the SVG files of the set (default: kept set, '
                                                                'or the first 6)')
    a = ap.parse_args(argv)
    folder = os.path.abspath(a.folder)
    names = design_set(folder, a.designs)
    reg = os.path.join(folder, '_regression')
    stamp = datetime.datetime.now().strftime('%Y-%m-%d_%H%M')
    out = os.path.join(reg, stamp)
    os.makedirs(out, exist_ok=True)
    runs_path = os.path.join(reg, 'runs.json')
    runs = []
    if os.path.exists(runs_path):
        with open(runs_path, encoding='utf-8') as f:
            runs = json.load(f)
    key = dict(style=a.style, colors=a.colors, hoop=a.hoop, shades=a.shades)
    before = next((r['designs'] for r in reversed(runs) if r['settings'] == key), None)
    now = {}
    for n in names:
        print(f'making {n} ...', flush=True)
        now[n] = make(folder, n, out, a.style, a.colors, a.hoop, a.shades, os.path.abspath(a.converter))
    commit = subprocess.run(['git', '-C', os.path.dirname(os.path.abspath(a.converter)), 'rev-parse', '--short', 'HEAD'], capture_output=True, text=True).stdout.strip()
    runs.append(dict(time=stamp, commit=commit or None, settings=key, designs=now))
    with open(runs_path, 'w', encoding='utf-8') as f:
        json.dump(runs, f, indent=1)
    print(f'\n{a.style}, {a.colors or "style"} colours, {a.hoop}' + (', compared with the last run' if before else
                                                                    ', first run (nothing to compare with)'))
    for ln in compare(now, before):
        print(ln)
    print(f'\nfiles: {out}\nnumbers of every run: {runs_path}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
