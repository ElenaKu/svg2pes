#!/usr/bin/env python3
"""
realistic.py - a photo-like picture of the finished embroidery: shiny thread lying
on woven fabric, with shadows. The same look as the site's "Realistic" view
(web/static/realistic.js); this is the Python twin for the command line and for
other code (pictures for listings, batch results).

Each stitch is drawn as a small cylinder of thread: a soft shadow on the fabric,
a darker rim, the thread colour and a highlight whose strength depends on the
stitch direction (thread catches the light most when it lies across the light),
so satin and fill areas shimmer like real embroidery. The ends stay dark where
the thread goes down into the fabric. Only Pillow and numpy are needed.

Library
    import realistic
    png = realistic.render_png(pes_bytes_or_pattern, size_px=1600, fabric='linen')
    img = realistic.render(pattern, size_px=1600, fabric='white')    # PIL.Image

Command line
    python realistic.py design.pes [picture.png] [--fabric linen] [--size 1600]
"""
import argparse
import io
import math
import os

import numpy as np
from PIL import Image, ImageDraw

FABRICS = {
    'white': '#f3f0ea',
    'linen': '#d8ccb3',
    'black': '#232220',
    'denim': '#3e5878',
    'red': '#8e1f27',
    'green': '#4d6b4a',
}
THREAD_MM = 0.42                 # visible width of a 40 wt embroidery thread lying flat
WEAVE_MM = 0.32                  # fabric thread pitch
_l = math.hypot(-0.62, -0.78)
LIGHT = (-0.62 / _l, -0.78 / _l)  # light from the upper left (image y goes down)
LEVELS = 12
SS = 3                           # supersampling: drawn 3x bigger, then scaled down


def _rgb(c):
    if isinstance(c, (tuple, list)):
        return tuple(int(v) for v in c[:3])
    c = str(c).lstrip('#')
    if len(c) == 3:
        c = ''.join(ch * 2 for ch in c)
    v = int(c[:6], 16)
    return ((v >> 16) & 255, (v >> 8) & 255, v & 255)


def _mix(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def _lum(c):
    return (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) / 255


def fabric_colour(fabric):
    return _rgb(FABRICS.get(fabric, fabric))


# ---------------------------------------------------------------- fabric
def _weave_tile(base, s):
    """one plain-weave tile, 16 x 16 threads, s px per thread (float ok), as float RGB"""
    N = 16
    rng = np.random.default_rng(7)
    rowv = (rng.random(N) - 0.5) * 0.08          # slubs: threads a bit lighter / darker
    colv = (rng.random(N) - 0.5) * 0.08
    cell = (rng.random((N, N)) - 0.5) * 0.05
    size = max(2, int(round(N * s)))
    yy, xx = np.mgrid[0:size, 0:size] + 0.5
    fy, fx = yy / size * N, xx / size * N
    i, j = fy.astype(int) % N, fx.astype(int) % N
    uy, ux = fy - np.floor(fy), fx - np.floor(fx)  # position inside the cell 0..1
    over = (i + j) % 2 == 0                      # weft (horizontal) thread on top here
    v = np.where(over, rowv[i], colv[j]) + cell[i, j]
    u = np.where(over, uy, ux)                   # across the thread on top
    # cylinder shading across the thread: darker at its edges, lit a bit before the middle
    prof = np.where(u < 0.45, -0.09 + (0.05 + 0.09) * (u / 0.45),
                    0.05 - (0.05 + 0.12) * ((u - 0.45) / 0.55))
    gap = (u < 0.1) | (u > 0.9)
    shade = np.where(gap, -0.14, prof + v)
    b = np.array(base, float)
    dark = _lum(base) < 0.3
    up = np.clip(shade, 0, None)[..., None] * (1.6 if dark else 1.0)
    down = np.clip(-shade, 0, None)[..., None]
    return b + (255 - b) * up - b * down


def _fabric(w, h, base, ppmm, weave=1.0, falloff=0.10):
    """woven fabric; weave < 1 makes the weave calmer (product pictures: the design stands out)"""
    s = max(1.6, WEAVE_MM * ppmm)               # never finer than 1.6 px (it would only flicker)
    tile = _weave_tile(base, s)
    if weave != 1.0:
        b = np.array(base, float)
        tile = b + (tile - b) * weave
    th, tw = tile.shape[:2]
    img = np.tile(tile, (h // th + 1, w // tw + 1, 1))[:h, :w]
    # soft light falloff from the upper left, as on a photo
    yy, xx = np.mgrid[0:h, 0:w]
    d = np.hypot(xx - w * 0.3, yy - h * 0.25) / (math.hypot(w, h) * 0.75)
    d = np.clip(d, 0, 1)[..., None]
    img = img * (1 - falloff * d) + 255 * 0.06 * (1 - d)
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), 'RGB')


# ---------------------------------------------------------------- thread
def _styles(col, vivid=False):
    """thread shades; vivid: cleaner colours (lighter rim, no darkening of the body) for product pictures"""
    c = _rgb(col)
    L = _lum(c)
    sheen = (200, 200, 205) if L < 0.15 else (255, 255, 255)
    mid, hi = [], []
    for i in range(LEVELS):
        t = i / (LEVELS - 1)
        mid.append(_mix(c, sheen, 0.04 + 0.14 * t))
        hi.append(_mix(c, sheen, (0.14 if L < 0.15 else 0.1) + t * (0.32 if L < 0.15 else 0.48)))
    if vivid:
        return dict(rim=_mix(c, (0, 0, 0), 0.18 if L > 0.8 else 0.26), body=c, mid=mid, hi=hi)
    return dict(rim=_mix(c, (0, 0, 0), 0.3 if L > 0.8 else 0.42), body=_mix(c, (0, 0, 0), 0.08),
                mid=mid, hi=hi)


def segments(pattern):
    """the visible stitches of a pyembroidery pattern: [(x0, y0, x1, y1, colour index)] in mm,
    and the thread colours. Jumps, trims and colour changes are not thread on the fabric."""
    import pyembroidery as pe
    segs, prev, col = [], None, 0
    for x, y, c in pattern.stitches:
        cmd = c & pe.COMMAND_MASK
        if cmd == pe.STITCH:
            if prev is not None:
                segs.append((prev[0] / 10, prev[1] / 10, x / 10, y / 10, col))
            prev = (x, y)
        elif cmd == pe.COLOR_CHANGE:
            col += 1
            prev = None
        elif cmd in (pe.JUMP, pe.TRIM):
            prev = None
        elif cmd == pe.END:
            break
    n = max(len(pattern.threadlist), col + 1)
    pal = [pattern.threadlist[i].hex_color() if i < len(pattern.threadlist) else '#000000' for i in range(n)]
    return segs, pal


def _cap_line(d, a, b, w, col):
    """a line with round ends"""
    d.line([a, b], fill=col, width=max(1, int(round(w))))
    r = w / 2
    for x, y in (a, b):
        d.ellipse([x - r, y - r, x + r, y + r], fill=col)


def render(pes, size_px=1600, fabric='white', margin_mm=4.0, thick=1.0, weave=1.0, vivid=False, falloff=0.10):
    """picture of the embroidery as it will look sewn. pes: PES bytes, a file path or a
    pyembroidery EmbPattern; fabric: a name from FABRICS or '#rrggbb'. Returns a PIL.Image
    size_px on its longer side. thick: thread width factor; weave: contrast of the fabric weave;
    vivid: cleaner, brighter thread colours (product pictures)."""
    import pyembroidery as pe
    if isinstance(pes, (bytes, bytearray)):
        pattern = pe.read_pes(io.BytesIO(bytes(pes)))
    elif isinstance(pes, str):
        pattern = pe.read(pes)
    else:
        pattern = pes
    if pattern is None:
        raise ValueError('could not read the embroidery')
    segs, pal = segments(pattern)
    if not segs:
        raise ValueError('the embroidery has no stitches')
    xs = [v for s in segs for v in (s[0], s[2])]
    ys = [v for s in segs for v in (s[1], s[3])]
    x0, y0, x1, y1 = min(xs) - margin_mm, min(ys) - margin_mm, max(xs) + margin_mm, max(ys) + margin_mm
    ppmm = size_px / max(x1 - x0, y1 - y0)
    W, H = max(1, int(round((x1 - x0) * ppmm))), max(1, int(round((y1 - y0) * ppmm)))
    base = fabric_colour(fabric)
    k = ppmm * SS
    img = _fabric(W, H, base, ppmm, weave, falloff).resize((W * SS, H * SS), Image.BILINEAR)
    d = ImageDraw.Draw(img, 'RGBA')
    dark = _lum(base) < 0.3
    shA = (0, 0, 0, 72) if dark else (40, 28, 15, 31)
    shB = (0, 0, 0, 102) if dark else (40, 28, 15, 51)
    styles = [_styles(c, vivid) for c in pal]
    w = THREAD_MM * thick * k
    sdx, sdy = 0.06 * k, 0.09 * k
    for i, (ax, ay, bx, by, c) in enumerate(segs):
        ax, ay, bx, by = (ax - x0) * k, (ay - y0) * k, (bx - x0) * k, (by - y0) * k
        dx, dy = bx - ax, by - ay
        ln = math.hypot(dx, dy)
        if ln < 0.05 * k:
            continue
        st = styles[c]
        tx, ty = dx / ln, dy / ln
        # 1. soft shadow (extended by half a width: round ends without double blending)
        for sw, sc, f in ((w * 1.6, shA, 1.4), (w * 1.12, shB, 1.0)):
            e = sw / 2
            d.line([(ax - tx * e + sdx * f, ay - ty * e + sdy * f), (bx + tx * e + sdx * f, by + ty * e + sdy * f)],
                   fill=sc, width=max(1, int(round(sw))))
        # 2. rim: the whole thread, darker
        _cap_line(d, (ax, ay), (bx, by), w, st['rim'])
        cut = min(w * 0.3, ln * 0.28)
        px, py, qx, qy = ax + tx * cut, ay + ty * cut, bx - tx * cut, by - ty * cut
        nx, ny = -ty, tx                          # normal pointing to the light
        if nx * LIGHT[0] + ny * LIGHT[1] < 0:
            nx, ny = -nx, -ny
        a = (tx * LIGHT[0] + ty * LIGHT[1]) * 0.85
        jit = ((((i + 1) * 2654435761) & 0xffffffff) / 4294967296) - 0.5
        spec = max(0.0, min(1.0, (1 - a * a) ** 4 + jit * 0.16))
        lv = int(round(spec * (LEVELS - 1)))
        for o, lw, col in ((0.03, 0.8, st['body']), (0.08, 0.5, st['mid'][lv]),
                           (0.14, 0.14 + 0.1 * spec, st['hi'][lv])):
            o *= w
            _cap_line(d, (px + nx * o, py + ny * o), (qx + nx * o, qy + ny * o), w * lw, col)
    return img.resize((W, H), Image.LANCZOS)


def render_png(pes, size_px=1600, fabric='white', **kw):
    """render() as PNG bytes"""
    buf = io.BytesIO()
    render(pes, size_px, fabric, **kw).save(buf, 'PNG', optimize=True)
    return buf.getvalue()


def main(argv=None):
    ap = argparse.ArgumentParser(description='Photo-like picture of a sewn embroidery file (PES, DST, JEF ...)')
    ap.add_argument('input', help='embroidery file')
    ap.add_argument('output', nargs='?', help='PNG path (default: <input>_realistic.png)')
    ap.add_argument('--fabric', default='white', help='fabric: %s, or #rrggbb' % ', '.join(FABRICS))
    ap.add_argument('--size', type=int, default=1600, help='picture size in pixels, longer side')
    a = ap.parse_args(argv)
    out = a.output or os.path.splitext(a.input)[0] + '_realistic.png'
    render(a.input, a.size, a.fabric).save(out, optimize=True)
    print(f'realistic preview: {out}')


if __name__ == '__main__':
    main()
