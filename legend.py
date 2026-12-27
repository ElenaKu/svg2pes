"""
legend.py - a legend of every stitch the converter can sew: a small sample of each, sewn by
the real code on a simple shape and drawn as thread on fabric (realistic.py), with its name,
what it is, and where to choose it.

    python legend.py out_folder        writes out_folder/legend.html and out_folder/legend/*.jpg

The site build (web/build_pages.py) makes it at every deploy, so the samples always match
the current stitching. tests/test_legend.py checks that every line style, fill and area
stitch of the program has an entry here: a new stitch must be added to ENTRIES.
"""
import html
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.abspath(__file__))

_HEAD = ('<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
         'viewBox="0 0 {w} {h}" width="{w}mm" height="{h}mm">\n'
         '<g id="background" inkscape:groupmode="layer" inkscape:label="background">'
         '<path fill="#ffffff" d="M0 0H{w}V{h}H0Z"/></g>\n')
_LAYER = '<g id="{0}" inkscape:groupmode="layer" inkscape:label="{0}">{1}</g>\n'
LEAF = 'M4 15 C 10 2, 30 2, 36 15 C 30 28, 10 28, 4 15 Z'
COLOUR = '#d0567a'



def _stroke(curve, w0, w1):
    """a drawn line as the outlines layer has it (traced line art: a filled shape): the
    cubic curve(s) `curve` [(p0, c1, c2, p1)...], w0 mm wide at the ends, w1 mm in the middle"""
    import numpy as np
    pts = []
    for p0, c1, c2, p1 in curve:
        t = np.linspace(0, 1, 60)[:, None]
        pts.append((1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * c1 + 3 * (1 - t) * t ** 2 * c2 + t ** 3 * p1)
    p = np.vstack(pts).astype(float)
    d = np.gradient(p, axis=0)
    n = np.column_stack([-d[:, 1], d[:, 0]]) / np.hypot(d[:, 0], d[:, 1])[:, None]
    s = np.linspace(0, 1, len(p))
    w = (w0 + (w1 - w0) * np.sin(np.pi * s)) / 2
    ring = np.vstack([p + n * w[:, None], (p - n * w[:, None])[::-1]])
    return 'M' + ' L'.join('%.3f %.3f' % tuple(q) for q in ring) + ' Z'


def _shapes():
    import numpy as np
    a = np.array
    S = [(a([3, 13]), a([8, 0]), a([15, 1]), a([18, 8])), (a([18, 8]), a([21, 15]), a([28, 17]), a([33, 4]))]
    wave = [(a([3, 9]), a([12, 3]), a([24, 15]), a([33, 9]))]
    dots = ''.join('<circle cx="%g" cy="%g" r="1.1" fill="#000"/>' % q for q in ((7, 13.5), (13, 3.5), (18, 13.5),
                                                                                    (24, 4.5), (29, 14)))
    ink = '<path fill="#000" d="%s"/>'
    return {
        'line': (36, 18, _LAYER.format('outlines', ink % _stroke(S, 0.4, 0.9))),
        'blob': (40, 30, _LAYER.format('outlines', ink % LEAF)),
        'area': (40, 30, _LAYER.format('fills', '<path fill="%s" d="%s"/>' % (COLOUR, LEAF))
                 + _LAYER.format('outlines', '<path fill="none" stroke="#000" stroke-width="0.6" d="%s"/>' % LEAF)),
        'pearls': (36, 18, _LAYER.format('outlines', ink % _stroke(wave, 0.5, 0.7) + dots)),
    }


# the sample drawings: an S-curve line (thicker in the middle, as drawn with a pen), a black
# leaf (a solid black area of the drawing), a coloured leaf with a thin outline (an area of
# colour), a line with dots (pearls)
SHAPES = _shapes()

# where the site offers each group
WHERE_LINE = 'Fine-tune the style → Line style'
WHERE_FILL = 'Fine-tune the style → Fill for black blobs'
WHERE_AREA = '✎ Stitch styles (tap a part of the result)'
WHERE_MORE = '✎ Stitch styles → More stitches…'

GROUPS = [
    ('lines', 'Lines', 'How the lines of the drawing are sewn.'),
    ('black', 'Solid black areas', 'Wide black spots and strokes of the drawing, filled instead of outlined.'),
    ('areas', 'Machine fills for a coloured area', 'Tap a part of the result in Stitch styles and choose one of '
     'these.'),
    ('hand', 'Hand-stitch look', 'Soft fillings that look sewn by hand.'),
    ('jacobean', 'Jacobean fillings', 'Decorative open fillings of crewel work; the "Decorative fillings" style '
     'gives every colour its own.'),
    ('lace', 'Lace', 'Free-standing lace: sew on water-soluble stabiliser.'),
    ('cross', 'Cross stitch', 'Machine cross stitch on a grid.'),
]


def _e(id, group, name, about, shape, args, where):
    return dict(id=id, group=group, name=name, about=about, shape=shape, args=args, where=where)


def _entries():
    import areafill
    out = []
    line = [
        ('run', 'Running stitch', 'Single stitches along the line, like a pen drawing. The default.'),
        ('triple', 'Triple stitch', 'Every stitch sewn three times (forward, back, forward): a bolder line.'),
        ('stem', 'Stem stitch', 'Short overlapping slanted stitches, like a twisted cord.'),
        ('chain', 'Chain stitch', 'A row of small loops, like hand chain stitch.'),
        ('satin', 'Narrow satin', 'A dense satin column of even width.'),
        ('satin-var', 'Variable-width satin', 'A satin column, wider where the drawn line is thicker.'),
        ('filigree', 'Filigree', 'Open, sparse satin, like in scrolls and filigree designs.'),
        ('taper', 'Tapered satin', 'Dense satin that swells in the middle and ends in sharp points.'),
        ('letter', 'Lettering satin', 'A satin column exactly as wide as the drawn stroke, with its thick and thin: '
                                      'used for text (Satin letters).'),
        ('zigzag', 'Zigzag', 'An open zigzag along the line.'),
        ('feather', 'Feather stitch', 'Branches alternating on both sides of the line.'),
        ('blanket', 'Blanket stitch', 'Short teeth on one side of the line.'),
        ('wave', 'Wave', 'A wavy line weaving across the drawn line.'),
    ]
    for lid, name, about in line:
        out.append(_e('line-' + lid, 'lines', name, about, 'line', ['--line', lid, '--pearl', '0'], WHERE_LINE))
    out += [
        _e('line-bold', 'lines', 'Bold line (redwork)', 'Every line sewn exactly twice in the same holes, so all '
           'lines are equally bold.', 'line', ['--passes', '2', '--pearl', '0'], 'Style: Bold lines (redwork)'),
        _e('line-random-satin', 'lines', 'Random satin', 'Satin with ragged edges, uneven spacing and split long '
           'stitches, fluffy like fur or feathers (strong; also light and medium).', 'line',
           ['--line', 'satin', '--line-width', '2.0', '--random-satin', 'strong', '--pearl', '0'],
           'Fine-tune the style → Random satin'),
        _e('line-cross', 'lines', 'Line of crosses', 'Only the lines of the drawing, one cross wide.', 'line',
           ['--mode', 'cross-lines'], 'Style: Lines of crosses'),
        _e('pearls', 'lines', 'Pearls', 'Small round dots of the drawing sewn as a star of stitches, not '
           'outlined.', 'pearls', [], 'Fine-tune the style → Pearls up to, mm'),
    ]
    fill = [
        ('satin', 'Satin', 'Dense parallel stitches from edge to edge: smooth and shiny. For narrow areas.'),
        ('tatami', 'Tatami', 'Dense rows of short stitches in a brick pattern: a flat, even cover for wide areas.'),
        ('contour', 'Contour', 'Rows that follow the outline, one inside the other.'),
        ('spiral', 'Spiral', 'One line spiralling in to the middle.'),
        ('waves', 'Waves', 'Open rows of waves.'),
        ('grid', 'Grid', 'An open square grid.'),
        ('circles', 'Circles', 'Open rings round the middle.'),
        ('light', 'Light sparse', 'Sparse rows: a light, see-through cover.'),
        ('applique', 'Appliqué', 'A piece of fabric: placement line, stop, tack-down, stop, satin edge. '
         'The machine stops so you can lay and trim the fabric.'),
    ]
    for fid, name, about in fill:
        out.append(_e('fill-' + fid, 'black', name, about, 'blob', ['--fill', fid], WHERE_FILL))
    out += [
        _e('area-applique', 'areas', 'Appliqué', 'The area as a piece of fabric: placement line, stop, '
           'tack-down, stop, satin edge.', 'area', ['--area-style', COLOUR + '=applique'], WHERE_AREA),
        _e('area-satin', 'areas', 'Satin', 'Dense satin across the area; wide areas get tatami.', 'area',
           ['--area-style', COLOUR + '=satin'], WHERE_AREA),
        _e('area-tatami', 'areas', 'Tatami', 'A flat, even machine fill; the density is set by a slider.', 'area',
           ['--area-style', COLOUR + '=tatami'], WHERE_AREA),
        _e('crewel-shaded', 'hand', 'Shaded long-and-short', 'Dense long-and-short in two or three tones of the '
           'colour blended into each other, like Jacobean crewel work.', 'area',
           ['--mode', 'crewel', '--crewel-shade', '3', '--no-crewel-knots', '--crewel-pattern', 'none',
            '--base', 'light'], 'Style: Jacobean, shaded'),
    ]
    for fid, (name, group, about) in areafill.FILLINGS.items():
        out.append(_e('area-' + fid, group, name, about + '.', 'area', ['--area-style', COLOUR + '=' + fid],
                      WHERE_MORE))
    out += [
        _e('cross-3', 'cross', 'Big crosses, 3 mm', 'Bold crosses, quick to sew.', 'area',
           ['--mode', 'cross', '--cross', '3'], 'Style: Big crosses'),
        _e('cross-2', 'cross', 'Crosses, 2 mm', 'Bold crosses: about 47 across a 4x4" hoop.', 'area',
           ['--mode', 'cross'], 'Style: Cross-stitch'),
        _e('cross-1.5', 'cross', 'Small crosses, 1.5 mm', 'Lighter crosses with more detail.', 'area',
           ['--mode', 'cross', '--cross', '1.5'], 'Style: Small crosses'),
        _e('cross-light', 'cross', 'Light double cross, 2.2 mm', 'Every arm sewn twice: fewer stitches, '
           'for files to sell.', 'area', ['--style', 'cross-sale'], 'Style: Cross-stitch for sale'),
    ]
    # the order of the page: by group, as GROUPS
    order = [g for g, _, _ in GROUPS]
    return sorted(out, key=lambda e: order.index(e['group']))


def entries():
    return _entries()


def make(folder, size_px=540, jobs=None):
    """sew every entry and save its picture as folder/legend/<id>.jpg; returns the entries that
    worked, each with 'img' (path relative to folder)"""
    import realistic
    pics = os.path.join(folder, 'legend')
    os.makedirs(pics, exist_ok=True)
    done = {}
    with tempfile.TemporaryDirectory() as tmp:
        svgs = {}
        for k, (w, h, body) in SHAPES.items():
            svgs[k] = os.path.join(tmp, k + '.svg')
            with open(svgs[k], 'w', encoding='utf-8') as f:
                f.write(_HEAD.format(w=w, h=h) + body + '</svg>\n')

        def one(e):
            pes = os.path.join(tmp, e['id'] + '.pes')
            w = SHAPES[e['shape']][0]
            cmd = [sys.executable, os.path.join(ROOT, 'svg2pes.py'), svgs[e['shape']], pes, '--no-preview',
                   '--size', str(w)] + e['args']
            if e['shape'] == 'line':      # the whole S is one line, also where it is drawn thicker
                cmd += ['--blob-width', '2.0']
            r = subprocess.run(cmd, capture_output=True, text=True, cwd=tmp)
            if r.returncode or not os.path.exists(pes):
                print('legend sample failed:', e['id'], (r.stderr.strip().splitlines() or [''])[-1])
                return
            im = realistic.render(pes, size_px=size_px, margin_mm=2.0)
            im.convert('RGB').save(os.path.join(pics, e['id'] + '.jpg'), quality=86)
            done[e['id']] = 'legend/%s.jpg' % e['id']

        with ThreadPoolExecutor(jobs or os.cpu_count() or 2) as ex:
            list(ex.map(one, entries()))
    return [dict(e, img=done[e['id']]) for e in entries() if e['id'] in done]


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Stitch legend: every stitch of Embry Stitch, the SVG to PES converter</title>
<meta name="description" content="Every stitch Embry Stitch, the SVG to PES embroidery converter, can sew, with a sewn sample of each: line stitches, satin and tatami fills, hand-stitch fillings, Jacobean fillings, lace and cross stitch.">
<link rel="canonical" href="https://elenaku.github.io/svg2pes/legend.html">
<meta name="theme-color" content="#c2185b">
<style>
:root { --bg: #f6f4f1; --panel: #fff; --ink: #1d1b19; --muted: #6b665f; --line: #e3ded7; --accent: #c2185b; color-scheme: light; }
@media (prefers-color-scheme: dark) {
  :root { --bg: #161514; --panel: #201f1d; --ink: #ece8e2; --muted: #a39d94; --line: #34312d; --accent: #f06292; color-scheme: dark; }
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--ink); font: 15px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
header { padding: 18px 24px 4px; }
header h1 { margin: 0 0 4px; font-size: 22px; }
header p { margin: 0; color: var(--muted); }
a { color: var(--accent); }
nav { position: sticky; top: 0; z-index: 1; background: var(--bg); padding: 8px 24px; display: flex; gap: 6px; flex-wrap: wrap; border-bottom: 1px solid var(--line); }
nav a { text-decoration: none; padding: 3px 10px; border: 1px solid var(--line); border-radius: 999px; background: var(--panel); font-size: 14px; }
main { padding: 6px 24px 32px; }
section { scroll-margin-top: 52px; }
h2 { margin: 22px 0 2px; font-size: 18px; }
section > p { margin: 0 0 10px; color: var(--muted); }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 12px; }
.card { background: var(--panel); border: 1px solid var(--line); border-radius: 12px; overflow: hidden; display: flex; flex-direction: column; }
.card img { display: block; width: 100%; aspect-ratio: 4 / 3; object-fit: contain; background: #efece6; cursor: zoom-in; }
.card.line img { aspect-ratio: 5 / 2.6; }
.card div { padding: 8px 10px 10px; }
.card b { display: block; }
.card p { margin: 2px 0 6px; font-size: 13.5px; }
.card small { color: var(--muted); font-size: 12px; }
dialog { border: 0; padding: 0; border-radius: 10px; max-width: 94vw; background: #000; }
dialog img { display: block; max-width: 94vw; max-height: 90vh; }
dialog::backdrop { background: rgba(0, 0, 0, .7); }
@media (max-width: 600px) { header, main, nav { padding-left: 14px; padding-right: 14px; } .grid { grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); } }
</style>
</head>
<body>
<header>
  <h1>Stitch legend</h1>
  <p>Every stitch the converter can sew, each on a small sample sewn by the converter itself and drawn as thread on fabric.
  Tap a picture to see it bigger. <a href="./">← Back to Embry Stitch</a></p>
</header>
<nav>{{NAV}}</nav>
<main>
{{BODY}}
</main>
<dialog id="big"><img alt=""></dialog>
<script>
const dlg = document.getElementById('big');
document.querySelectorAll('.card img').forEach(im => im.addEventListener('click', () => {
  dlg.querySelector('img').src = im.src; dlg.querySelector('img').alt = im.alt; dlg.showModal();
}));
dlg.addEventListener('click', () => dlg.close());
</script>
</body>
</html>
"""


def page(items):
    """the legend page (HTML) for the entries that have pictures"""
    e = html.escape
    nav, body = [], []
    for gid, gname, gabout in GROUPS:
        cards = [i for i in items if i['group'] == gid]
        if not cards:
            continue
        nav.append('<a href="#%s">%s</a>' % (gid, e(gname)))
        body.append('<section id="%s"><h2>%s</h2><p>%s</p><div class="grid">' % (gid, e(gname), e(gabout)))
        for c in cards:
            body.append('<div class="card%s" id="%s"><img src="%s" alt="%s" loading="lazy"><div><b>%s</b>'
                        '<p>%s</p><small>%s</small></div></div>'
                        % (' line' if c['shape'] in ('line', 'pearls') else '', e(c['id']), e(c['img']),
                           e(c['name'] + ' (sewn sample)'), e(c['name']), e(c['about']), e(c['where'])))
        body.append('</div></section>')
    return PAGE.replace('{{NAV}}', ''.join(nav)).replace('{{BODY}}', '\n'.join(body))


def write(folder, **kw):
    """legend.html, legend.json and the pictures in folder"""
    items = make(folder, **kw)
    with open(os.path.join(folder, 'legend.html'), 'w', encoding='utf-8') as f:
        f.write(page(items))
    with open(os.path.join(folder, 'legend.json'), 'w', encoding='utf-8') as f:
        json.dump([{k: i[k] for k in ('id', 'group', 'name', 'about', 'where', 'img')} for i in items], f,
                  ensure_ascii=False)
    return items


if __name__ == '__main__':
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, '_legend')
    os.makedirs(out, exist_ok=True)
    n = len(write(out))
    print('legend: %d of %d stitches -> %s' % (n, len(entries()), os.path.join(out, 'legend.html')))
