"""picture.py - a raster picture (PNG, JPG ...) as the input of svg2pes.

The lineart vectorizer, installed as a library (requirements.txt), does it in two steps:
  1. vectorize: the picture becomes a layered SVG (background / fills / outlines, the layers
     svg2pes reads), "detailed" style, lines and fills in one pass: seconds. Kept next to the
     picture as <name>_lineart.svg and used again while it is newer than the picture.
  2. for_field: that SVG is made ready to be sewn at the size of the design: a thread of fabric
     stays between two lines, colour pieces too small for the needle join a neighbour, colours
     overlap. Another size or hoop is only this step again: <name>_lineart_<field>.svg.

Without --trace-colors the number of colours follows the picture; with it the older engine of
lineart does the tracing (minutes). Its first run after an installation takes about two minutes
longer: parts of it are compiled then.

lineart may start worker processes; on Windows a script that calls it must keep its entry point
under `if __name__ == "__main__":` (svg2pes.py does), or it would start itself over and over.
Upscayl is optional: without it small pictures are enlarged without a neural network.
"""
import functools
import importlib.util
import os
import re
import sys
import time

import hooping

PICTURE_EXT = ('.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff')
MARK = 'data-svg2pes="picture"'       # on the root of a traced SVG that is not made ready for a size yet
BLACK = '#000000'                       # the default of --outline-color
MISSING = ('a picture input needs the lineart vectorizer: pip install -r requirements.txt '
           '(git must be installed and signed in to GitHub, the lineart repo is private)')


def available():
    """is lineart installed here?"""
    return importlib.util.find_spec('lineart') is not None


def is_picture(path):
    """True for a raster picture file that has to be traced first"""
    return isinstance(path, str) and os.path.splitext(path)[1].lower() in PICTURE_EXT


def picture_ext(data):
    """file ending of a picture by its first bytes (PNG, JPG, WebP), or None"""
    if data[:8] == b'\x89PNG\r\n\x1a\n':
        return '.png'
    if data[:3] == b'\xff\xd8\xff':
        return '.jpg'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return '.webp'
    return None


def add_arguments(ap):
    g = ap.add_argument_group('picture input (PNG, JPG ...): traced to SVG with lineart first')
    g.add_argument('--upscayl', metavar='FOLDER', default=None,
                   help='Upscayl install folder used by lineart to enlarge small pictures '
                        '(default: lineart\'s own setting, C:\\Program Files\\Upscayl); '
                        'without Upscayl the picture is enlarged without a neural network')
    g.add_argument('--trace-colors', type=int, default=None, metavar='N',
                   help='number of fill colours lineart keeps (0 = automatic, the default). '
                        'A fixed number is traced by the older engine and takes minutes')
    g.add_argument('--retrace', action='store_true',
                   help='trace the picture again even when <name>_lineart.svg is already there')
    g.add_argument('--sketch-lines', action='store_true',
                   help='sketch embroidery: the picture straight as stitch lines and zigzag hatching for the size of '
                        'the design, without fills (--colors: how many threads, 6 when not given)')
    g.add_argument('--as-drawn', action='store_true',
                   help='sew the traced picture as it is: do not thin out its lines and join its small '
                        'colour pieces for the size of the design')


def svg_name(path):
    return os.path.splitext(path)[0] + '_lineart.svg'


def _lineart():
    try:
        import lineart
    except ImportError:
        raise SystemExit(MISSING)
    return lineart


def vectorize(image, upscayl=None, colors=None, progress=None):
    """picture path or BGR/BGRA numpy array -> SVG text (lineart, "detailed" style, one pass)"""
    opts = {k: v for k, v in (('upscayl', upscayl), ('colors', colors), ('progress', progress)) if v is not None}
    svg = _lineart().vectorize(image, style='detailed', **opts).svg
    colour = _lineart().line_colour(svg)
    line = f' data-line-color="{colour}"' if colour else ''
    return re.sub(r'<svg\b', f'<svg {MARK}{line}', svg, count=1)


def sketch(image, field, threads=None):
    """picture path or BGR/BGRA numpy array -> SVG text of its sketch embroidery in a field (w, h) mm:
    stitch lines, sewn as they are drawn (strokes.py)"""
    try:
        return _lineart().sketch(image, f'{field[0]:g}x{field[1]:g}', threads)
    except ValueError as e:
        raise SystemExit(f'sketch embroidery: {e}')


@functools.lru_cache(maxsize=4)          # the page converts one drawing in many styles
def for_field(svg, field):
    """SVG text of a drawing -> the same drawing made ready to be sewn in a field (w, h) mm"""
    w, h = field
    return _lineart().embroidery(svg, f'{w:g}x{h:g}').replace(' ' + MARK, '', 1)


def size_field(size):
    """the field that a design of this size (longest side, mm) fills"""
    side = max(size + 2 * hooping.FIT_MARGIN, 30)
    return side, side


def line_colour(svg):
    """the thread of most of the lines of a traced picture ('#rrggbb'), or None (SVG text)"""
    m = re.search(r'<svg\b[^>]*\bdata-line-color="(#[0-9a-fA-F]{6})"', svg)
    return m.group(1) if m else None


def is_traced(svg):
    """a drawing traced from a picture and not made ready for a size yet (SVG text)"""
    m = re.search(r'<svg\b[^>]*>', svg)
    return bool(m) and MARK in m.group()


def to_svg(path, upscayl=None, colors=None, retrace=False, out=None):
    """trace a picture file into <name>_lineart.svg (or out); returns the SVG path.
    An SVG newer than the picture is used again unless retrace."""
    out = out or svg_name(path)
    if not retrace and os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(path):
        print(f'picture: using {out} traced before (--retrace to trace again)')
        return out
    print(f'picture: tracing {path} with lineart (detailed) ...')
    t = time.time()
    svg = vectorize(path, upscayl=upscayl, colors=colors)
    with open(out, 'w', encoding='utf-8') as f:
        f.write(svg)
    print(f'picture: {out} ({time.time() - t:.0f} s)')
    return out


def ready_svg(path, field):
    """the traced SVG file made ready for the field (w, h) mm -> path of the new SVG file next to it"""
    out = f'{os.path.splitext(path)[0]}_{field[0]:g}x{field[1]:g}.svg'
    with open(path, encoding='utf-8') as f:
        svg = for_field(f.read(), field)
    with open(out, 'w', encoding='utf-8') as f:
        f.write(svg)
    print(f'picture: {out}, lines and colour pieces for a design of this size (--as-drawn to leave them)')
    return out


def _given(option):
    """was the option typed on the command line (not only its default)?"""
    return any(a == option or a.startswith(option + '=') for a in sys.argv)


def cli_input(args):
    """command line: when args.input is a picture, trace it, make it ready for the size of the design
    and put that SVG in its place. Lines get the colour they have in the picture unless --outline-color
    or the style names one. A pack of many sizes (--cf-pack) takes the drawing as it is."""
    if not is_picture(args.input):
        return
    fit = getattr(args, 'fit_hoop', None)
    field = hooping.parse_hoop(fit) if fit else size_field(args.size)
    if getattr(args, 'sketch_lines', False):
        if getattr(args, 'cf_pack', None):
            raise SystemExit('--sketch-lines draws the lines for one size: run it once per hoop instead of --cf-pack')
        out = f'{os.path.splitext(args.input)[0]}_sketch_{field[0]:g}x{field[1]:g}.svg'
        with open(out, 'w', encoding='utf-8') as f:
            f.write(sketch(args.input, field, args.colors if _given('--colors') else None))
        print(f'picture: {out}, stitch lines for a design of this size')
        args.input = out
        return
    svg = to_svg(args.input, getattr(args, 'upscayl', None), getattr(args, 'trace_colors', None),
                 getattr(args, 'retrace', False))
    if not getattr(args, 'as_drawn', False) and not getattr(args, 'cf_pack', None):
        svg = ready_svg(svg, field)
    args.input = svg
    if getattr(args, 'outline_color', None) == BLACK and not _given('--outline-color'):
        with open(svg, encoding='utf-8') as f:
            args.outline_color = line_colour(f.read()) or BLACK
        print(f'picture: outline thread {args.outline_color} (--outline-color to choose another)')
