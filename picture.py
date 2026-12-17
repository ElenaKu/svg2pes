"""picture.py - a raster picture (PNG, JPG ...) as the input of svg2pes.

The picture is traced into a layered SVG (background / fills / outlines, the same layers
svg2pes reads) by the lineart vectorizer, "detailed" style, installed as a library:

    lineart @ git+https://github.com/ElenaKu/lineart@svg2pes-v1     (requirements.txt)

The SVG is saved next to the picture as <name>_lineart.svg and used again on the next run
while it is newer than the picture (tracing takes minutes); --retrace makes a new one.

lineart starts worker processes; on Windows a script that calls it must keep its entry point
under `if __name__ == "__main__":` (svg2pes.py does), or it would start itself over and over.
Upscayl is optional: without it small pictures are enlarged with Lanczos.
"""
import os
import time

PICTURE_EXT = ('.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff')


def is_picture(path):
    """True for a raster picture file that has to be traced first"""
    return isinstance(path, str) and os.path.splitext(path)[1].lower() in PICTURE_EXT


def add_arguments(ap):
    g = ap.add_argument_group('picture input (PNG, JPG ...): traced to SVG with lineart first')
    g.add_argument('--upscayl', metavar='FOLDER', default=None,
                   help='Upscayl install folder used by lineart to enlarge small pictures '
                        '(default: lineart\'s own setting, C:\\Program Files\\Upscayl); '
                        'without Upscayl the picture is enlarged with Lanczos')
    g.add_argument('--trace-colors', type=int, default=None, metavar='N',
                   help='number of fill colours lineart keeps (0 = automatic; default: lineart\'s own)')
    g.add_argument('--retrace', action='store_true',
                   help='trace the picture again even when <name>_lineart.svg is already there')


def svg_name(path):
    return os.path.splitext(path)[0] + '_lineart.svg'


def vectorize(image, upscayl=None, colors=None, progress=None):
    """picture path or BGR/BGRA numpy array -> SVG text (lineart, "detailed" style)"""
    try:
        import lineart
    except ImportError:
        raise SystemExit('a picture input needs the lineart vectorizer: pip install -r requirements.txt '
                         '(git must be installed and signed in to GitHub, the lineart repo is private)')
    opts = {}
    if upscayl is not None:
        opts['upscayl'] = upscayl
    if colors is not None:
        opts['colors'] = colors
    if progress is not None:
        opts['progress'] = progress
    return lineart.vectorize(image, style='detailed', **opts).svg


def to_svg(path, upscayl=None, colors=None, retrace=False, out=None):
    """trace a picture file into <name>_lineart.svg (or out); returns the SVG path.
    An SVG newer than the picture is used again unless retrace."""
    out = out or svg_name(path)
    if not retrace and os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(path):
        print(f'picture: using {out} traced before (--retrace to trace again)')
        return out
    print(f'picture: tracing {path} with lineart (detailed), this takes a few minutes ...')
    t = time.time()
    svg = vectorize(path, upscayl=upscayl, colors=colors)
    with open(out, 'w', encoding='utf-8') as f:
        f.write(svg)
    print(f'picture: {out} ({time.time() - t:.0f} s)')
    return out


def cli_input(args):
    """command line: when args.input is a picture, trace it and put the SVG in its place"""
    if is_picture(args.input):
        args.input = to_svg(args.input, getattr(args, 'upscayl', None), getattr(args, 'trace_colors', None),
                            getattr(args, 'retrace', False))
