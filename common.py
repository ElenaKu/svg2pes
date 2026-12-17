"""common.py - small helpers shared by the stitch modes: colours, SVG tags, straight-line resampling.

Kept free of heavy imports (skimage is imported only when a colour is converted), so every module
can import it, in the command line and in the browser (Pyodide) alike.
"""
import math
import re

import numpy as np


def hex_color(rgb):
    """(r, g, b[, ...]) -> '#rrggbb'"""
    return '#%02x%02x%02x' % tuple(int(v) for v in rgb[:3])


def parse_hex(h):
    """'#rrggbb' or '#rgb' -> (r, g, b); a bad colour stops the program with a message"""
    h = h.strip().lstrip('#')
    if len(h) == 3:
        h = ''.join(c * 2 for c in h)
    if not re.fullmatch(r'[0-9a-fA-F]{6}', h):
        raise SystemExit(f'bad colour "{h}", use #rrggbb')
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def rgb_int(rgb):
    """(r, g, b) -> 0xrrggbb, the colour number pyembroidery threads use"""
    return (int(rgb[0]) << 16) | (int(rgb[1]) << 8) | int(rgb[2])


def rgb_to_lab(rgb):
    """one or more (r, g, b) colours, 0..255 -> CIE Lab rows, shape (n, 3)"""
    from skimage.color import rgb2lab
    return rgb2lab(np.asarray(rgb, float).reshape(-1, 1, 3) / 255.0).reshape(-1, 3)


def lab_to_rgb(lab):
    """CIE Lab rows -> (r, g, b) rows of ints 0..255"""
    from skimage.color import lab2rgb
    return np.clip(lab2rgb(np.asarray(lab, float).reshape(-1, 1, 3)).reshape(-1, 3) * 255, 0, 255).round().astype(int)


def local_tag(tag):
    """an XML tag without its namespace: '{http://www.w3.org/2000/svg}path' -> 'path'"""
    return tag.rsplit('}', 1)[-1] if isinstance(tag, str) else ''


def resample_segment(a, b, step):
    """points every <= step along the segment a -> b, without a, with b"""
    a = np.asarray(a, float); b = np.asarray(b, float)
    L = math.hypot(*(b - a))
    n = max(1, math.ceil(L / step))
    return [a + (b - a) * t for t in np.linspace(0, 1, n + 1)[1:]]


# Crosses at least this big get bold legs (each arm sewn 3 times); smaller crosses get
# one pass per arm, so a small hole is not punched again and again (the fabric tears there).
BOLD_CROSS_FROM_MM = 2.0


def cross_passes(args, cell):
    """Passes per cross arm for a cross of `cell` mm: --cross-passes, or by size when 'auto'."""
    v = str(getattr(args, 'cross_passes', 'auto') or 'auto')
    if v == 'auto':
        return 4 if cell >= BOLD_CROSS_FROM_MM else 2
    if v not in ('2', '4'):
        raise SystemExit('--cross-passes must be auto, 2 or 4')
    return int(v)


def fabric_dark(fabric):
    """--fabric: True for dark fabric ('dark' or a #rrggbb colour with L* under 50); then the white
    of the drawing is sewn in white thread instead of being left as bare fabric"""
    f = str(fabric or 'light').strip().lower()
    if f in ('light', 'white', ''):
        return False
    if f in ('dark', 'black'):
        return True
    try:
        return float(rgb_to_lab(np.array([parse_hex(f)], float))[0][0]) < 50
    except (ValueError, TypeError):
        raise SystemExit(f'--fabric: light, dark or #rrggbb, not {fabric!r}')


CREAM = '#efe6d2'     # outline thread on dark fabric
LIGHT_FABRIC = (246, 243, 236)    # preview background, light fabric
DARK_FABRIC = (43, 45, 51)        # preview background for --fabric dark (charcoal)


def preview_fabric(args):
    """the preview background of a command-line run (its --fabric)"""
    return fabric_rgb(getattr(args, 'fabric', 'light'))


def option_getter(opts):
    """get(name, default) for an options dict or an argparse namespace"""
    return opts.get if isinstance(opts, dict) else (lambda k, d=None: getattr(opts, k, d))


def fabric_rgb(fabric):
    """--fabric as the (r, g, b) of the preview background: light, dark (charcoal) or its own colour"""
    f = str(fabric or 'light').strip().lower()
    if f in ('light', 'white', ''):
        return LIGHT_FABRIC
    if f in ('dark', 'black'):
        return DARK_FABRIC
    try:
        return tuple(int(v) for v in parse_hex(f))
    except (ValueError, TypeError):
        return LIGHT_FABRIC


def outline_for_fabric(colour, fabric):
    """--fabric dark: a dark outline thread (L* under 40) would vanish on dark fabric; it becomes cream"""
    if not colour or not fabric_dark(fabric):
        return colour
    try:
        dark = float(rgb_to_lab(np.array([parse_hex(colour)], float))[0][0]) < 40
    except (ValueError, TypeError):
        return colour
    return CREAM if dark else colour


def paint_labels(labels, palette):
    """colour picture (H, W, 3) uint8 of a label map: label i in palette[i], -1 (fabric) white"""
    rgb = np.full(labels.shape + (3,), 255, np.uint8)
    for c in range(len(palette)):
        rgb[labels == c] = palette[c]
    return rgb
