#!/usr/bin/env python3
"""Debug mode: sew one drawing in every embroidery variant and look at them side by side.

    python devtools/variants.py drawing.svg            # results in drawing_variants/
    python devtools/variants.py folder_of_svgs out_dir # every SVG in the folder and its subfolders

The same runs with a form and a results page: python devtools/variants_ui.py

For each drawing it writes one PES and one preview PNG per variant, and index.html:
a grid of all previews with the options used, the time taken and any error.
A folder input is walked recursively and the output keeps the same subfolder structure.
This is a developer tool only; the site does not use it.
"""
import argparse
import html
import os
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # repo root, where svg2pes.py is

# Variant groups: (group, [(name, options)]). Every mode with its defaults, then the
# variations that matter in each. The UI shows the groups as checkbox sections.
GROUPS = [
    ('Modes', [(f'mode {m}', ['--mode', m]) for m in
               ['outlines', 'handfill', 'both', 'cross', 'cross-outline', 'cross-lines', 'crewel', 'jacobean', 'lace']]),
    ('Cross: size x thickness', [(f'cross {s} mm, thickness {p}', ['--mode', 'cross', '--cross', s, '--cross-passes', p])
                                 for s in ['1.5', '2', '2.5', '3', '4'] for p in ['auto', '2', '4']]),
    ('Outlines: line styles', [(f'outlines, line {l}', ['--mode', 'outlines', '--line', l]) for l in
                               ['run', 'triple', 'stem', 'chain', 'satin', 'satin-var', 'filigree', 'zigzag', 'feather',
                                'blanket', 'wave']]),
    ('Outlines: fills for black blobs', [(f'outlines, blobs {f}', ['--mode', 'outlines', '--fill', f]) for f in
                                         ['auto', 'satin', 'tatami', 'contour', 'spiral', 'waves', 'grid', 'circles',
                                          'light', 'applique']]),
    ('Hand fill', [(f'handfill, random satin {r}', ['--mode', 'handfill', '--random-satin', r])
                   for r in ['light', 'medium', 'strong']]
     + [(f'handfill, base {b}', ['--mode', 'handfill', '--base', b]) for b in ['light', 'dense']]
     + [('handfill, cover the lines', ['--mode', 'handfill', '--under-lines', 'fill'])]),
]
VARIANTS = [v for _, vs in GROUPS for v in vs]

def slug(name):
    return ''.join(c if c.isalnum() else '_' for c in name).strip('_')


def run_one(job):
    svg, out_dir, i, name, opts = job[:5]
    extra = job[5] if len(job) > 5 else []
    opts = opts + extra
    base = os.path.join(out_dir, f'{i:02d}_{slug(name)}')
    cmd = [sys.executable, os.path.join(HERE, 'svg2pes.py'), svg, base + '.pes',
           '--preview', base + '.png'] + opts
    t = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True, cwd=HERE)
    dt = time.time() - t
    msg = (p.stdout.strip().splitlines() or [''])[-1] if p.returncode == 0 else \
        ((p.stderr.strip().splitlines() or ['failed'])[-1])
    out = (p.stdout if p.returncode == 0 else p.stderr).strip().splitlines()
    out = [l for l in out if not l.lstrip().startswith(('wrote ', 'preview '))]   # file paths: noise on the page
    return dict(i=i, name=name, opts=' '.join(opts), opt_list=opts, ok=p.returncode == 0, secs=dt, msg=msg,
                notes=out[-8:], svg=svg, png=os.path.basename(base + '.png'), pes=os.path.basename(base + '.pes'),
                has_png=os.path.exists(base + '.png'), out_dir=out_dir)


def write_index(out_dir, svg, results):
    cards = []
    for r in sorted(results, key=lambda r: r['i']):
        img = f'<img src="{html.escape(r["png"])}" loading="lazy">' if r['has_png'] else '<div class="noimg">no preview</div>'
        cls = '' if r['ok'] else ' bad'
        cards.append(f'<figure class="card{cls}">{img}<figcaption><b>{r["i"]:02d}. {html.escape(r["name"])}</b>'
                     f'<code>{html.escape(r["opts"])}</code><span>{r["secs"]:.1f} s · {html.escape(r["msg"])}</span>'
                     f'</figcaption></figure>')
    ok = sum(r['ok'] for r in results)
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Variants: {html.escape(os.path.basename(svg))}</title>
<style>body{{font:14px system-ui,sans-serif;margin:20px;background:#f4f2ee}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:14px}}
.card{{margin:0;background:#fff;border-radius:10px;overflow:hidden;box-shadow:0 1px 2px #0002}}
.card img{{width:100%;display:block;background:#fff}} .noimg{{height:200px;display:grid;place-items:center;color:#999}}
figcaption{{padding:8px 10px;display:grid;gap:4px}} code{{font-size:12px;color:#555}} span{{font-size:12px;color:#777}}
.bad{{outline:2px solid #c33}} .bad span{{color:#c33}}</style></head><body>
<h1>{html.escape(os.path.basename(svg))}</h1><p>{ok} of {len(results)} variants sewn. Red frame: the variant failed.</p>
<div class="grid">{''.join(cards)}</div></body></html>"""
    with open(os.path.join(out_dir, 'index.html'), 'w', encoding='utf-8') as f:
        f.write(page)


def drawings(src, out_root):
    """(svg path, its output folder): one file, or every SVG under a folder, same structure"""
    if os.path.isfile(src):
        yield src, os.path.join(out_root, os.path.splitext(os.path.basename(src))[0])
        return
    for root, _, files in os.walk(src):
        for f in sorted(files):
            if f.lower().endswith('.svg'):
                rel = os.path.relpath(os.path.join(root, os.path.splitext(f)[0]), src)
                yield os.path.join(root, f), os.path.join(out_root, rel)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('input', help='an SVG drawing, or a folder of them (searched recursively)')
    ap.add_argument('out', nargs='?', help='output folder (default: <input>_variants)')
    ap.add_argument('--jobs', type=int, default=max(1, (os.cpu_count() or 2) - 1), help='variants sewn at the same time')
    args = ap.parse_args()
    src = os.path.abspath(args.input)
    out_root = os.path.abspath(args.out or os.path.splitext(src.rstrip(os.sep))[0] + '_variants')
    with ProcessPoolExecutor(args.jobs) as pool:
        for svg, out_dir in drawings(src, out_root):
            os.makedirs(out_dir, exist_ok=True)
            print(f'{svg}: {len(VARIANTS)} variants…', flush=True)
            jobs = [(svg, out_dir, i + 1, n, o) for i, (n, o) in enumerate(VARIANTS)]
            results = []
            for r in pool.map(run_one, jobs):
                results.append(r)
                print(f'  {r["i"]:02d} {"ok  " if r["ok"] else "FAIL"} {r["name"]} ({r["secs"]:.1f} s)', flush=True)
                write_index(out_dir, svg, results)    # the page grows as variants finish
            print(f'  -> {os.path.join(out_dir, "index.html")}')


if __name__ == '__main__':
    main()
