#!/usr/bin/env python3
"""
svg2pes.py - convert the "outlines" layer of a line-art SVG into a
machine-embroidery PES file using running stitch only, with a route that
minimises jumps/trims (travel goes along already-stitched lines).

Pipeline
  1. Render only the outlines layer to a bitmap, scaled to the hoop.
  2. Thin lines -> centre line (skeleton).  Solid blobs wider than
     --blob-width are hollowed so that only their outline is stitched.
  3. Skeleton -> graph (junctions / ends = nodes, line pieces = edges);
     remove skeleton spurs and specks shorter than the limits.
  4. Join separate pieces with short stitched bridges (<= --bridge mm),
     choosing the shortest connections (minimum spanning tree).
  5. Each connected piece is made traversable in one go (Chinese postman):
     the cheapest set of lines is sewn twice (double run) so the whole
     piece can be stitched as one Eulerian path without jumps.
  6. Lines are smoothed, turned into running stitches 1..2.5 mm long with
     a stitch on every sharp corner; repeated passes use the same holes.
  7. Lock stitches at start/end (and around any unavoidable jump), PES out.

The steps live in outlines.py (raster.py reads the layer, pesio.py writes the file); this
file is the command line and the library entry point convert(), which hands the other
modes (--mode) to their own modules.

Usage
  python svg2pes.py input.svg [output.pes] [--size 95] [--bridge 1.5] ...
Requires: pip install pyembroidery scikit-image opencv-python-headless
          networkx svgelements scipy numpy matplotlib
"""
import argparse
import os
import sys

import pyembroidery as pe

import common
import fills
import layers
import outlines
import pesio
import raster
import styles
import threads


def output_format(args):
    """--format, or the output file's extension when it names a known format"""
    if getattr(args, 'format', None):
        return args.format
    ext = os.path.splitext(args.output or '')[1].lower().lstrip('.')
    return ext if ext in pesio.FORMATS else 'pes'


def build_parser():
    """all converter options; the web UI builds its form from this parser"""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('input', nargs='?', help='SVG drawing, or a picture (PNG, JPG: traced to SVG with lineart first), or a Pattern Maker cross-stitch chart (.xsd), '
                    'or a ready-made lace frame: oval, square, rhombus, circle (with --text: leave it out)'); ap.add_argument('output', nargs='?', help='default: same name as input, with the extension of --format')
    ap.add_argument('--format', choices=list(pesio.FORMATS), default=None,
                    help='output file format: ' + '; '.join(pesio.FORMATS.values()) +
                         '. Default: the extension of the output file, else pes')
    import presets
    ap.add_argument('--style', choices=presets.names(), default=None, help=presets.help_text())
    ap.add_argument('--mode', choices=['outlines', 'handfill', 'both', 'cross', 'cross-outline', 'cross-lines', 'crewel', 'jacobean', 'lace', 'botanical'], default='outlines',
                    help='outlines: running stitch along the outlines layer (default); '
                         'handfill: colour areas of the fills layer as soft hand-like stitches (see handfill.py); '
                         'both: the colour areas first, then the outlines on top in --outline-color (or each in the colour of its area: --outline-match); '
                         'cross: machine cross-stitch from the fills layer (see crossstitch.py); '
                         'cross-outline: the crosses first, then the outlines on top in --outline-color or --outline-match; '
                         'cross-lines: only the outlines layer, as lines of crosses one cross wide in --outline-color; '
                         'crewel: Jacobean crewel look, long-and-short stitches along the form, knots, '
                         'stem-stitch outlines (see crewel.py); '
                         'jacobean: a la Jacobean, every part of the drawing in its own filling stitch, '
                         'neighbouring parts always different (see jacobean.py); '
                         'lace: open diamond lattice net in the colour areas, satin border, rows of '
                         'star-stitch pearls along the outer edge (see lace.py)')
    ap.add_argument('--layer', default='outlines', help='SVG layer id (default outlines)')
    ap.add_argument('--outline-source', choices=list(layers.OUTLINE_SOURCES), default='auto',
                    help='when the SVG has no "outlines" layer, make one from: strokes = stroked lines; '
                         'ink = near-black fills; edges = borders between colour areas; '
                         'auto = strokes if any, else ink, else edges (default). '
                         'A missing "fills" or "background" layer is made from the other shapes')
    ap.add_argument('--save-layers', metavar='SVG',
                    help='also save the reorganized SVG (with background / fills / outlines layers) here')
    ap.add_argument('--size', type=float, default=95.0, help='longest side, mm (4x4" hoop = 100 mm field; default 95)')
    ap.add_argument('--fit-hoop', metavar='HOOP', default=None,
                    help='set --size so the drawing fills this hoop in one hooping: 4x4, 5x7, 6x8, 6x10, 8x8, 8x12 '
                         'or the field in mm, e.g. 100x130 (long side of the design along the long side of the hoop, '
                         '2.5 mm free on every side)')
    ap.add_argument('--cross-grow', type=float, default=0.0, metavar='MM',
                    help='machine cross stitch with --fit-hoop: the --cross size is for a design this long on its '
                         'long side (95 = the 4x4 hoop); a bigger design gets crosses bigger in proportion (at most '
                         '5 mm), so it looks the same in every hoop (default 0 = the same size in every hoop)')
    ap.add_argument('--stitch', type=float, default=3.0, help='max running stitch length, mm (default 3.0)')
    ap.add_argument('--min-stitch', type=float, default=1.0, help='shortest stitch used on curves, mm (default 1.0)')
    ap.add_argument('--min-drop', type=float, default=1.0, help='stitches shorter than this are merged where the shape allows, mm')
    ap.add_argument('--simplify', type=float, default=0.04,
                    help='Douglas-Peucker tolerance for the lines before they become stitches, mm: corners and '
                         'wiggles smaller than this are straightened, so there are no tiny stitches and jagged '
                         'bits (default 0.04 = keep every detail; 0.5 = smooth lines for sale files)')
    ap.add_argument('--tie-len', type=float, default=0.7,
                    help='length of the small tie-in / tie-off stitches at the start and end of every thread run, mm '
                         '(default 0.7; 0.8 or more = no stitch in the file shorter than 0.8 mm)')
    ap.add_argument('--fabric', default='light',
                    help='fabric the design is sewn on: light (default), dark, or its colour as #rrggbb. '
                         'On light fabric white areas of the drawing are paper and are left bare; on dark '
                         'fabric they are sewn in white thread, and a dark outline thread becomes cream')
    ap.add_argument('--drop-short', type=float, default=0.0,
                    help='at the end, leave out every needle point that would make a stitch '
                         'shorter than this, mm (the first and last point of every run stay). 0.8 = no tiny '
                         'stitches that make thread nests or fray the thread (default 0 = off)')
    ap.add_argument('--tol', type=float, default=0.15, help='max deviation of a stitch from the curve, mm')
    ap.add_argument('--bridge', type=float, default=1000.0, help='longest stitched connection between separate pieces, mm. Default: unlimited = no jumps at all. E.g. 1.0 = bridge only invisible gaps, longer gaps become jump+trim')
    ap.add_argument('--blob-width', type=float, default=0.9, help='ink areas wider than this get outlined instead of centre line, mm')
    ap.add_argument('--speck', type=float, default=0.35, help='drop ink specks smaller than this, mm')
    ap.add_argument('--spur', type=float, default=1.0, help='drop skeleton spurs shorter than this, mm')
    ap.add_argument('--min-piece', type=float, default=1.5, help='drop separate pieces shorter than this, mm')
    ap.add_argument('--smooth', type=float, default=3.0, help='line smoothing strength')
    ap.add_argument('--line-curve', action=argparse.BooleanOptionalAction, default=False,
                    help='lines follow the drawing closely: a light smoothing (0.3 mm), simplified by --simplify, '
                         'then a smooth curve through the points (centripetal Catmull-Rom) instead of --smooth')
    ap.add_argument('--ppmm', type=float, default=20.0, help='raster resolution, px per mm')
    ap.add_argument('--pearl', type=float, default=3.5,
                    help='small round dots up to this diameter, mm, are sewn as a star-stitch pearl '
                         'instead of an outline ring (default 3.5; 0 = off; not used with --fill)')
    ap.add_argument('--passes', type=int, choices=[1, 2], default=1,
                    help='1: each line once, extra passes only where the route needs them (default). '
                         '2: redwork style, every line sewn exactly twice, so all lines look equally bold')
    ap.add_argument('--line-weights', action=argparse.BooleanOptionalAction, default=False,
                    help='three weights of line, from the drawing: fine detail lines (drawn thinner than the '
                         'typical line, or short separate strokes) sewn once, the route not going back over them '
                         'where it can avoid it; main contours in running stitch; wide shadow strokes in bean stitch '
                         '(3 passes). With --line run')
    ap.add_argument('--line', choices=list(styles.LINE_STYLES), default='run',
                    help='line style: run = running stitch; triple = bean stitch (3 passes); stem = stem stitch; chain = chain stitch, a row of oval loops --line-width wide; satin = narrow satin of --line-width; satin-var = satin following the original line thickness; filigree = airy open satin about 2.5 x --line-width wide following the line thickness (best with --passes 2); zigzag, feather, blanket, wave = decorative')
    ap.add_argument('--tip-pearls', type=float, default=0.0,
                    help='--line taper: a star-stitch pearl of this diameter (mm) at the sharp free end of every '
                         'line longer than 5 mm, like a dew drop on a scroll (default 0 = none; try 1.4)')
    ap.add_argument('--line-width', type=float, default=1.0, help='width of satin / zigzag / decorative lines, mm (satin-var: width of a typical line)')
    ap.add_argument('--deco-step', type=float, default=1.5, help='repeat length of zigzag / feather / blanket / wave, mm')
    ap.add_argument('--fill', choices=list(fills.FILL_MODES), default='none',
                    help='solid ink areas: none = outline only; auto = satin up to --satin-max wide, tatami wider; satin; tatami; contour = concentric lines; spiral; waves, grid, circles = pattern fills; light = sparse tatami; applique = placement line, stop, tack-down, stop, cover satin')
    ap.add_argument('--pattern-spacing', type=float, default=1.5, help='line spacing of waves / grid / circles / light fills, mm')
    ap.add_argument('--applique-min', type=float, default=25.0, help='applique only for areas of at least this many mm2 (smaller ones get satin)')
    ap.add_argument('--satin-max', type=float, default=7.0, help='widest satin stitch, mm (wider areas get tatami)')
    ap.add_argument('--density', type=float, default=0.4, help='fill density: spacing between satin zig-zags / tatami rows, mm')
    ap.add_argument('--tatami-stitch', type=float, default=3.0, help='tatami stitch length, mm')
    ap.add_argument('--pull-comp', type=float, default=0.2, help='pull compensation for fills, mm per side')
    ap.add_argument('--no-underlay', action='store_true', help='no underlay under fills')
    ap.add_argument('--preview', help='preview PNG path (default: <output>_preview.png)')
    ap.add_argument('--no-preview', action='store_true')
    ap.add_argument('--preview-plain', action='store_true',
                    help='machine cross-stitch: the preview without the line of text and the colour swatches, cut '
                         'to the design with a small margin of fabric: a picture ready for a listing')
    ap.add_argument('--realistic', nargs='?', const='auto', metavar='FABRIC',
                    help='also save a photo-like picture of the sewn design (<output>_realistic.png) '
                         'on this fabric: white, linen, black, denim, red, green or #rrggbb '
                         '(default: as --fabric)')
    threads.add_arguments(ap)
    import handfill
    handfill.add_arguments(ap)
    import crossstitch
    crossstitch.add_arguments(ap)
    import sketchprep
    sketchprep.add_arguments(ap)
    import crewel
    crewel.add_arguments(ap)
    import jacobean
    jacobean.add_arguments(ap)
    import lace
    lace.add_arguments(ap)
    import botanical
    botanical.add_arguments(ap)
    import hooping
    hooping.add_arguments(ap)
    import chartstyles
    chartstyles.add_arguments(ap)
    import areas
    areas.add_arguments(ap)
    import randsatin
    randsatin.add_arguments(ap)
    import budget
    budget.add_arguments(ap)
    import cfpack
    cfpack.add_arguments(ap)
    import sewingorder
    sewingorder.add_arguments(ap)
    import picture
    picture.add_arguments(ap)
    import lettering
    lettering.add_arguments(ap)
    import patch
    patch.add_arguments(ap)
    return ap


def default_options():
    """{dest: default} for every converter option (no input/output)"""
    ap = build_parser()
    return {a.dest: a.default for a in ap._actions
            if a.dest not in ('help', 'input', 'output', 'preview', 'no_preview', 'preview_plain', 'realistic', 'save_layers', 'format', 'style',
                              'fit_hoop', 'cf_pack', 'cf_formats', 'cf_title', 'thread_order',
                              'upscayl', 'trace_colors', 'retrace')}


# every --mode: the module that sews it (imported only when used; None = outlines.py, sewn here),
# the output file suffix on the command line when no output name is given, and whether it can be
# split over several hoopings (--hoopings) / separate squares (--tiles)
MODES = {
    'outlines': dict(module=None, suffix='.pes'),
    'handfill': dict(module='handfill', suffix='_hand.pes'),
    'both': dict(module='handfill', suffix='_both.pes'),
    'cross': dict(module='crossstitch', suffix='_cross.pes'),
    'cross-outline': dict(module='crossstitch', suffix='_cross_outline.pes'),
    'cross-lines': dict(module='crossstitch', suffix='_cross_lines.pes'),
    'crewel': dict(module='crewel', suffix='_crewel.pes'),
    'jacobean': dict(module='jacobean', suffix='_jacobean.pes', one_hooping='a la Jacobean is'),
    'lace': dict(module='lace', suffix='_lace.pes', one_hooping='lace mode is'),
    'botanical': dict(module='botanical', suffix='_botanical.pes', one_hooping='botanical sketch is'),
}
MODE_SUFFIX = {m: v['suffix'] for m, v in MODES.items()}


def mode_module(mode):
    """the module that sews a --mode (imported only when used); None for the outline mode"""
    name = MODES.get(mode, {}).get('module')
    if not name:
        return None
    # plain import statements: the site build finds the modules to load by reading them
    import botanical, crewel, crossstitch, handfill, jacobean, lace  # noqa: E401,F401
    return sys.modules[name]


def configure(opts):
    """module-wide settings of one conversion, from an options dict or argparse namespace:
    random satin, the picked thread colours, the tie-in length and the short-stitch limit"""
    get = common.option_getter(opts)
    import randsatin
    randsatin.configure_from(opts)
    import handfill
    handfill.configure_from(opts)        # --pick-colors: the user's thread colours
    pesio.TIE_MM = float(get('tie_len') or 0.7)
    pesio.DROP_SHORT = float(get('drop_short') or 0.0)


def check_combination(args):
    """command line: refuse options that do not go together (SystemExit with the reason)"""
    import chart
    one = MODES.get(args.mode, {}).get('one_hooping')
    if one and (args.hoopings or args.tiles):
        what = '--hoopings / --tiles' if args.mode != 'lace' else '--hoopings' if args.hoopings else '--tiles'
        raise SystemExit(f'{one} sewn in one hooping: leave out {what}')
    if args.tiles and args.hoopings:
        raise SystemExit('choose one: --hoopings (one fabric, re-hooped) or --tiles (separate squares sewn together)')
    if args.patch and (args.tiles or args.hoopings):
        raise SystemExit('a patch is sewn in one hooping: leave out --hoopings / --tiles')
    if (args.tiles or args.hoopings) and chart.is_chart(args.input) and args.chart_style != 'cross':
        raise SystemExit('a chart in several hoopings or squares is sewn as cross-stitch only: '
                         'leave out --chart-style, or sew a part of the chart (--chart-region)')


def mode_args(path, options):
    """(options, argparse namespace) for a library call: every option at its default,
    updated with options; nothing is written to disk"""
    opts = default_options()
    opts.update(options)
    return opts, argparse.Namespace(input=path, output=None, preview=None, no_preview=True, **opts)


def cli_paths(args, suffix):
    """command line: the output name from the input name, and the preview next to the output"""
    if not args.output:
        args.output = os.path.splitext(args.input)[0] + suffix
    if not args.preview and not args.no_preview:
        args.preview = os.path.splitext(args.output)[0] + '_preview.png'


def grow_cross(args):
    """--cross-grow: the cross size grows with the design (--size) past the reference length"""
    ref = float(getattr(args, 'cross_grow', 0) or 0)
    if ref > 0 and args.mode in ('cross', 'cross-outline', 'cross-lines') and args.size > ref:
        if str(getattr(args, 'cross_passes', 'auto') or 'auto') == 'auto':
            # the same light / bold crosses as at the reference size: only bigger
            args.cross_passes = str(common.cross_passes(args, float(args.cross)))
        args.cross = min(5.0, round(float(args.cross) * args.size / ref, 2))
        print(f'--cross-grow {ref:g}: crosses {args.cross:.2f} mm for {args.size:.1f} mm')


def convert(svg_path, **options):
    """library entry point: convert an SVG file, nothing is written to disk.
    options: any build_parser() option by its dest name (size, bridge, stitch,
    layer, ...); unknown names raise ValueError.
    style: a ready-made style (presets.py); its options are used unless given here.
    Returns dict(pes=bytes, stats=dict, stitch_pts=[(x_mm, y_mm, kind)], mask=ndarray)"""
    opts = default_options()
    options = dict(options)
    style = options.pop('style', None)
    if style:
        import presets
        opts.update(presets.options(style))
    # bbox: (x0, y0, x1, y1) in SVG units, the frame of one hooping of a large design (hooping.py)
    opts['bbox'] = None
    # extra_silhouette: [(N,2) polygons in SVG units] that belong to the design's silhouette
    # although this conversion does not sew them (areas sewn in a style of their own, areas.py)
    opts['extra_silhouette'] = None
    unknown = set(options) - set(opts)
    if unknown:
        raise ValueError(f'unknown option(s): {", ".join(sorted(unknown))}')
    opts.update(options)
    if opts.get('patch'):
        # a patch: background under the design, satin border round it (patch.py)
        import patch
        import chart
        return patch.run(lambda p, o: convert(p, **o), svg_path, opts, chart.is_chart(svg_path))
    configure(opts)
    import crossstitch
    import chart
    if chart.is_chart(svg_path):
        # a hand cross-stitch chart (.xsd): machine cross-stitch, or --chart-style; no SVG layers
        opts['mode'] = 'cross'
        if opts['chart_style'] != 'cross':
            import chartstyles
            res = chartstyles.convert(svg_path, **opts)
        else:
            res = crossstitch.convert(svg_path, **opts)
        res['stats']['layer_notes'] = []
        return res
    import areas
    res = areas.convert(svg_path, opts, lambda p, o: convert(p, **o))
    if res is not None:
        return res
    raster.FRAME.last = None
    src, notes, tmp = layers.prepare(svg_path, layers.needed_layers(opts['mode'], opts['layer'],
                                                                    opts['fills_layer'], opts.get('outline_match')),
                                     opts['outline_source'])
    try:
        import sketchprep
        opts['outline_color'] = common.outline_for_fabric(opts.get('outline_color'), opts.get('fabric'))
        clean, rep = sketchprep.clean_for(opts, src)
        to_clean = None
        if clean:
            if tmp:
                os.remove(tmp)
            tmp = src = clean
            if opts.get('bbox') is not None or opts.get('extra_silhouette'):
                # the frame came in the source SVG's units (areas sewn in a style of their own):
                # into the cleaned SVG's units, and the result's frame back again
                to_clean = rep['to_clean']
                opts = dict(opts)
                opts['bbox'] = _to_clean_bbox(opts['bbox'], to_clean)
                if opts.get('extra_silhouette'):
                    ox, oy, sc = to_clean
                    import numpy as np
                    opts['extra_silhouette'] = [(np.asarray(r, float) - (ox, oy)) * sc for r in opts['extra_silhouette']]
            if rep.get('white_sewn_mm2'):       # dark fabric: white is a thread of its own
                opts['colors'] = int(opts.get('colors') or 5) + 1
        mod = mode_module(opts['mode'])
        if mod is not None:
            res = mod.convert(src, **opts)
        else:
            args = argparse.Namespace(input=src, output=None, preview=None, no_preview=True, **opts)
            pat, sp, stats, mask = outlines.build(args)
            data = pesio.pes_bytes(pat, stats, opts['threads'])
            res = dict(pes=data, stats=stats, stitch_pts=sp, mask=mask)
    finally:
        if tmp:
            os.remove(tmp)
    res['stats']['layer_notes'] = notes
    if res['stats'].get('frame') is None and getattr(raster.FRAME, 'last', None) is not None:
        res['stats']['frame'] = raster.FRAME.last
    if to_clean is not None and res['stats'].get('frame') is not None:
        ox, oy, sc = to_clean
        xc, yc, fs = res['stats']['frame']
        res['stats']['frame'] = (xc / sc + ox, yc / sc + oy, fs * sc)
    return res


def _to_clean_bbox(bbox, to_clean):
    """(x0, y0, x1, y1) in source SVG units -> units of the --clean-svg SVG"""
    if bbox is None:
        return None
    ox, oy, sc = to_clean
    return ((bbox[0] - ox) * sc, (bbox[1] - oy) * sc, (bbox[2] - ox) * sc, (bbox[3] - oy) * sc)


def prepare_layers(args):
    """CLI: reorganize the input SVG when a layer it needs is missing.
    Returns the temp file to delete afterwards (or None); args.input is updated."""
    src, notes, tmp = layers.prepare(args.input, layers.needed_layers(args.mode, args.layer, args.fills_layer,
                                                                             getattr(args, 'outline_match', 'off')),
                                     args.outline_source)
    for n in notes:
        print(f'layers: {n}')
    if args.save_layers:
        if tmp:
            import shutil
            shutil.copy(tmp, args.save_layers)
        else:
            layers.reorganize(args.input, args.save_layers, args.outline_source)
        print(f'reorganized SVG: {args.save_layers}')
    args.input = src
    return tmp


def parse_args(argv=None):
    """command line options; --style sets the defaults, options given by hand win over it"""
    ap = build_parser()
    pre, _ = ap.parse_known_args(argv)
    if pre.text is not None and not pre.style:
        pre.style = 'text-satin'          # words: satin letters unless a style is named
    if pre.style:
        import presets
        ap.set_defaults(**presets.options(pre.style))
    return ap.parse_args(argv)


def text_input(args):
    """--text: the text written in --font becomes the drawing (lettering.py), a temp SVG.
    The one file name given is then the output. Returns the temp file or None."""
    if args.text is None:
        if not args.input:
            raise SystemExit('give an SVG drawing, a picture (PNG, JPG), a .xsd chart, a lace frame name, or --text "..."')
        return None
    import lettering
    import tempfile
    if args.input and not args.output:
        args.output, args.input = args.input, None
    if args.input:
        raise SystemExit('with --text give only the output file, not a drawing')
    try:
        svg, notes = lettering.text_svg(args.text, font=args.font, weight=args.text_weight,
                                        align=args.text_align, line_gap=args.line_gap,
                                        letter_space=args.letter_space, colour=args.text_color)
    except lettering.LetteringError as e:
        raise SystemExit(f'error: {e}')
    for n in notes:
        print('  ' + n)
    fd, tmp = tempfile.mkstemp(suffix='.svg', prefix='text_')
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(svg)
    if not args.output:
        import re
        args.output = (re.sub(r'[^A-Za-z0-9]+', '_', args.text.replace('\\n', ' ')).strip('_')[:40] or 'text') + '.pes'
    args.input = tmp
    return tmp


def main():
    args = parse_args()
    text_tmp = text_input(args)
    import picture
    picture.cli_input(args)      # PNG / JPG: traced to <name>_lineart.svg by lineart first
    import lace
    args.input, shape_tmp = lace.shape_file(args.input)
    if shape_tmp:
        args.mode = 'lace'
        if not args.output:
            args.output = os.path.basename(shape_tmp).split('_')[0] + '_lace.pes'
    if args.cf_pack:
        # a Creative Fabrica listing pack: every hoop size x format, pictures, PDF, texts (cfpack.py)
        import cfpack
        opts = {k: getattr(args, k) for k in default_options()}
        cfpack.run_cli(args, opts)
        return
    import budget
    budget.cli_jobs(args)     # the trim budget may build tries at the same time (--fit-jobs)
    # every mode writes a PES; another --format is made from it at the end
    args.format = output_format(args)
    want = args.output
    if args.output:
        args.output = os.path.splitext(args.output)[0] + '.pes'
    try:
        _main(args)
    finally:
        for tmp in (shape_tmp, text_tmp):
            if tmp:
                os.remove(tmp)
    if args.thread_order:
        if args.hoopings or args.tiles:
            raise SystemExit('--thread-order works on a design in one hooping: leave out --hoopings / --tiles')
        import sewingorder
        sewingorder.run_cli(args.output, args.thread_order, args.threads)
    if args.realistic and not args.hoopings and not args.tiles and args.output and os.path.exists(args.output):
        import realistic
        pic = os.path.splitext(args.output)[0] + '_realistic.png'
        fab = args.realistic
        if fab == 'auto':
            f = str(getattr(args, 'fabric', 'light') or 'light').lower()
            fab = 'black' if f in ('dark', 'black') else f if f.startswith('#') else 'white'
        realistic.render(args.output, fabric=fab).save(pic, optimize=True)
        print(f'realistic preview: {pic}')
    if args.format != 'pes' and not args.hoopings and not args.tiles:
        out = want if want and os.path.splitext(want)[1].lower() == '.' + args.format else None
        print(f'{args.format.upper()}: {pesio.export_file(args.output, args.format, out)}')


def _main(args):
    configure(args)
    check_combination(args)
    import chart
    import crossstitch
    if args.tiles:
        # separate squares, each on its own fabric, joined by hand (tiles.py)
        import tiles
        return tiles.run_cli(args)
    if args.hoopings:
        # a design bigger than the hoop: one PES per hooping and a plan (hooping.py)
        import hooping
        return hooping.run_cli(args)
    if args.patch:
        # a patch round the design (patch.py): converted as a whole, written here
        if chart.is_chart(args.input):
            args.mode = 'cross'
        cli_paths(args, '_patch.pes')
        if args.fit_hoop and not chart.is_chart(args.input):
            import hooping
            args.size = hooping.fit_size(args, args.input, args.fit_hoop)
            print(f'--fit-hoop {args.fit_hoop}: patch size {args.size:.1f} mm on the long side')
        return run_areas(args)
    if chart.is_chart(args.input):
        # a hand cross-stitch chart (.xsd): machine cross-stitch, or another --chart-style
        args.mode = 'cross'
        if args.chart_style != 'cross':
            import chartstyles
            return chartstyles.run_cli(args)
        return crossstitch.run_cli(args)
    cli_paths(args, MODE_SUFFIX.get(args.mode, '.pes'))
    name = os.path.basename(args.input)
    import areas
    try:
        styled = areas.has_styles(args.input, areas.parse(args.area_style))
    except ValueError as e:
        raise SystemExit(str(e))
    if styled:
        return run_areas(args)
    tmp = prepare_layers(args)
    try:
        if args.fit_hoop:
            import hooping
            args.size = hooping.fit_size(args, args.input, args.fit_hoop)
            print(f'--fit-hoop {args.fit_hoop}: size {args.size:.1f} mm on the long side')
            grow_cross(args)
        import sketchprep
        args.outline_color = common.outline_for_fabric(getattr(args, 'outline_color', None),
                                                       getattr(args, 'fabric', 'light'))
        clean, rep = sketchprep.clean_for(args, args.input)
        if clean:
            print(f'--clean-svg: {rep}')
            if tmp:
                os.remove(tmp)
            tmp = args.input = clean
            if rep.get('white_sewn_mm2'):       # dark fabric: white is a thread of its own
                args.colors = int(args.colors or 5) + 1
        mod = mode_module(args.mode)
        if mod is not None:
            return mod.run_cli(args)
        run_outlines(args, name)
    finally:
        if tmp:
            os.remove(tmp)


def module_main(mode, doc):
    """`python <mode module>.py drawing.svg [options]`: the same as svg2pes.py --mode <mode>, with
    that module's help text (the SVG's missing layers made as in svg2pes.py)"""
    ap = build_parser()
    ap.description = doc
    args = ap.parse_args()
    args.mode = mode
    tmp = prepare_layers(args)
    try:
        mode_module(mode).run_cli(args)
    finally:
        if tmp:
            os.remove(tmp)


def run_areas(args):
    """CLI: a design with areas in a stitch style of their own (areas.py)"""
    import handfill
    opts = {k: getattr(args, k) for k in default_options()}
    res = convert(args.input, **opts)
    with open(args.output, 'wb') as f:
        f.write(res['pes'])
    st = res['stats']
    print(f'PES: {args.output}')
    for b in st.get('area_blocks', []):
        print(f"area: {b['color']} {b['style']}")
    if st.get('patch'):
        p = st['patch']
        print(f"patch: {p['shape']} {p['size_mm'][0]:.1f} x {p['size_mm'][1]:.1f} mm, "
              f"background {p['background'] or 'none (fabric)'}, border {p['border']}")
    print(f"stitches: {st['stitches']}, colours: {st['colors']}, trims: {st['trims']}, "
          f"machine stops: {st.get('stops', 0)}, size {st['bbox_mm'][0]:.1f} x {st['bbox_mm'][1]:.1f} mm")
    pesio.print_threads(st)
    if args.preview:
        shape = (res['rgb'] if 'rgb' in res else res['mask']).shape[:2]
        handfill.preview(res['stitch_pts'], res['thread_idx'], res['palette'], shape,
                         res.get('ppmm') or args.ppmm, args.preview, fabric=common.preview_fabric(args),
                         title=f"{os.path.basename(args.output)}: {st['stitches']} st, {st['colors']} colours, "
                               f"{st['trims']} trims")
        print(f'preview: {args.preview}')


def run_outlines(args, name):
    pat, sp, stats, mask = outlines.build(args)
    stats['threads'] = pesio.write_pes(pat, args.output, args.threads)
    # also verify by reading back
    back = pe.read(args.output)
    ss = pesio.stitch_stats(back)
    stats.update(ss)
    if args.preview:
        outlines.preview(sp, mask, args.ppmm, args.preview,
                f"{name}: {ss['stitches']} stitches, {stats['jumps']} jumps, "
                f"{ss['bbox_mm'][0]:.1f}×{ss['bbox_mm'][1]:.1f} mm")
    print(f'PES: {args.output}')
    if args.preview:
        print(f'preview: {args.preview}')
    for k, v in stats.items():
        if k != 'threads':
            print(f'{k}: {v:.2f}' if isinstance(v, float) else f'{k}: {v}')
    pesio.print_threads(stats)


if __name__ == '__main__':     # required: lineart (picture input) starts worker processes ("spawn" on Windows)
    main()
