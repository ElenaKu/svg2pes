"""
Framework-free core of the svg2pes web interface.

Used by two front ends that share web/static/index.html:
  * web/app.py      FastAPI server (conversion on the server)
  * web/static/worker.js   Pyodide in the browser (GitHub Pages, no server)

Errors meant for the user are raised as UserError(status, message).
"""
import argparse
import base64
import io
import os
import sys
import xml.etree.ElementTree as ET

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import svg2pes  # noqa: E402
import handfill  # noqa: E402
import crossstitch  # noqa: E402
import crewel  # noqa: E402
import lace  # noqa: E402
import layers as layerfix  # noqa: E402

LIMITS = {'size_mm': 300.0, 'ppmm': 30.0}


class UserError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


# options that are internal to the CLI and never shown in the form
HIDDEN = {'help', 'input', 'output', 'preview', 'no_preview', 'save_layers'}
# shown at the top of the form, in this order; everything else goes to "advanced"
PRIMARY = ['mode', 'layer', 'fills_layer', 'size', 'line', 'fill', 'colors', 'hand_style', 'angle',
           'cross', 'cross_passes', 'crewel_colors', 'crewel_outline', 'pearl_rows', 'lace_border',
           'lace_spacing', 'bridge', 'stitch']
# options used by both modes; handfill options come from handfill.OPTION_DESTS,
# everything else belongs to the outlines mode (the form hides the other mode's fields)
SHARED = {'mode', 'size', 'ppmm'}
# display names for choice values
CHOICE_LABELS = {
    'mode': {'outlines': 'outlines: running stitch along the outlines layer',
             'handfill': 'colour hand-style fill from the fills layer',
             'both': 'fill and outline: colours first, then outlines on top',
             'cross': 'machine cross-stitch from the fills layer',
             'cross-outline': 'cross-stitch and outline: crosses first, then outlines on top',
             'crewel': 'crewel: long-and-short along the form, knots, stem-stitch outlines',
             'lace': 'lace: tied diamond net, cord border, big and small pearls along the edge'},
    'lace_border': {'auto': 'auto: triple-stitch cord for a simple frame, running stitch for detailed drawings',
                    'triple': 'triple-stitch cord', 'satin': 'narrow satin cord', 'run': 'running stitch',
                    'none': 'none'},
    'pearl_pattern': {'alternate': 'big and small in turn', 'even': 'all the same size'},
    'pearl_rows': {'auto': 'auto: outside the border',
                   'both': 'inside and outside the border', 'inner': 'inside only',
                   'outer': 'outside only', 'none': 'no pearls'},
    'crewel_pattern': {'auto': 'auto: a different filling for each large area, seeding for small ones',
                       'trellis': 'trellis (tied with crosses) everywhere it fits',
                       'lattice': 'lattice tied with French knots everywhere it fits',
                       'brick': 'brick (small satin blocks) everywhere it fits',
                       'seeding': 'seeding everywhere it fits', 'none': 'none: long-and-short everywhere'},
    'cross_passes': {4: 'bold: each arm sewn 3 times, like floss', 2: 'light: each arm once'},
    'hand_style': {'hatch': 'hatching: sparse light rows',
                   'longshort': 'long-and-short, like hand embroidery',
                   'satin': 'hand satin, denser'},
    'outline_source': {'auto': 'auto', 'strokes': 'stroked lines', 'ink': 'near-black fills',
                       'edges': 'borders between colours'},
    'fill': {'none': 'none, outlines only', 'auto': 'auto: satin or tatami',
             'satin': 'satin', 'tatami': 'tatami',
             'contour': 'contour (follows the shape)', 'spiral': 'spiral', 'waves': 'waves',
             'grid': 'grid', 'circles': 'circles', 'light': 'light sparse', 'applique': 'appliqué'},
    'line': {'run': 'running stitch', 'triple': 'triple stitch', 'stem': 'stem stitch, like a twisted cord', 'satin': 'narrow satin',
             'satin-var': 'variable-width satin', 'filigree': 'filigree: sparse satin, like in scrolls',
             'zigzag': 'zigzag', 'feather': 'feather stitch',
             'blanket': 'blanket stitch', 'wave': 'wave'},
}
# form labels and hints; options without a label here show their --help text
LABELS = {
    'mode': ('What to embroider', 'The colour fill is sewn with soft slanted stitches; in "fill and outline" mode the outlines go '
             'on top in a separate thread. Cross-stitch turns the fills layer into a grid of crosses. '
             'Crewel lays long-and-short stitches along the shapes (petals towards the centre, leaves '
             'lengthwise), knots in round centres, outlines in stem stitch. Crewel takes a minute or two. '
             'Lace fills the colour areas with a light see-through diamond net tied at every other crossing, '
             'sews the outlines as a cord and frames the design with big and small star-stitch pearls'),
    'layer': ('SVG layer', 'Which layer to take the outlines from'),
    'outline_source': ('Make missing outlines from',
                       'Only used when the SVG has no "outlines" layer. Auto: stroked lines if there are any, '
                       'otherwise near-black fills, otherwise the borders between colours'),
    'size': ('Size, mm', 'Long side of the design'),
    'bridge': ('Longest bridge, mm',
               'Separate pieces are joined by stitches no longer than this. '
               'Over 100 means no jumps at all; 1.5 keeps only invisible bridges'),
    'stitch': ('Stitch length, mm', 'Longest running stitch'),
    'min_stitch': ('Min. stitch on curves, mm', 'On bends the stitch gets shorter, down to this length'),
    'min_drop': ('Merge stitches shorter than, mm', 'Short stitches are merged when this does not spoil the shape'),
    'tol': ('Accuracy on curves, mm', 'How far a stitch may stray from the line'),
    'blob_width': ('Blobs wider than, mm', 'Black blobs wider than this are stitched around their outline'),
    'speck': ('Drop specks smaller than, mm', ''),
    'spur': ('Drop spurs shorter than, mm', ''),
    'min_piece': ('Drop pieces shorter than, mm', ''),
    'smooth': ('Line smoothing', ''),
    'ppmm': ('Raster resolution, px/mm', 'Higher is more accurate but slower'),
    # fill mode
    'fill': ('Fill for black blobs', 'Auto: satin for narrow areas, tatami for wide ones; appliqué with machine stops'),
    'satin_max': ('Satin no wider than, mm', 'Wider areas get tatami'),
    'density': ('Fill density, mm', 'Distance between rows'),
    'tatami_stitch': ('Tatami stitch, mm', ''),
    'pull_comp': ('Pull compensation, mm', ''),
    'underlay': ('Underlay', 'Underlay below satin and tatami'),
    'line': ('Line style', 'How to sew the lines of the drawing'),
    'pearl': ('Pearls up to, mm', 'Small round dots up to this diameter are sewn as a star, not outlined. 0: off'),
    'passes': ('Passes per line', '1: once where possible, repeated only where the route needs it. '
               '2: like redwork, every line exactly twice in the same holes, all lines equally bold'),
    'line_width': ('Line width, mm', 'For satin, zigzag and decorative stitches'),
    'deco_step': ('Pattern step, mm', 'For zigzag, feather, blanket and wave'),
    'pattern_spacing': ('Pattern fill spacing, mm', 'Distance between lines of waves, grid, circles and light fill'),
    'applique_min': ('Appliqué from, mm²', 'Smaller areas are sewn in satin'),
    'no_underlay': ('No underlay', 'Do not sew underlay below satin and tatami'),
    # hand-stitch fill mode (handfill.py)
    'fills_layer': ('Fills layer', 'Coloured areas, usually "fills"'),
    'colors': ('Thread colours', 'Similar shades are merged into this many colours'),
    'hand_style': ('Stitch style', 'All styles are soft, not a dense machine fill'),
    'angle': ('Stitch angle, °', 'From horizontal. Plus: slanting right to left (top of the stitch on the left, like \\), '
              'minus: the other way (/)'),
    'spacing': ('Row spacing, mm', 'Empty: by stitch style (1 / 0.6 / 0.45)'),
    'hand_stitch': ('Stitch length, mm', 'Empty: by stitch style (3 / 4.5 / 6)'),
    'jitter': ('Stitch irregularity', 'From 0 to 0.6. Empty: by stitch style'),
    'min_area': ('Remove specks smaller than, mm²', 'They merge into the neighbouring colour'),
    'grow': ('Close gaps between colours up to, mm', ''),
    'max_connect': ('Join pieces with a stitch when closer than, mm', 'Further apart: jump with trim'),
    'outline_color': ('Outline thread colour', 'As #rrggbb, e.g. #000000 (black) or #5a3b2e'),
    'hidden_travel': ('Travel under later colours',
                      'Pieces of one colour are joined by stitches that a later colour covers. '
                      'Without this there will be jumps with trims'),
    # machine cross-stitch mode (crossstitch.py)
    'cross': ('Cross size, mm', 'Grid step: one cross per cell. 2 mm gives about 47 crosses across a 4x4" hoop'),
    'cross_passes': ('Cross thickness', 'How many times each arm is covered. The thread travels only along the '
                     'arms of crosses, so no travel lines are visible'),
    'cross_cover': ('Cross when cell is filled at least', 'Share of a grid cell, 0..1, that must be coloured to get a cross'),
    'cross_travel': ('Hidden travel up to, mm', 'Separate pieces of one colour are joined under crosses of a colour '
                     'sewn later. Farther apart: jump with trim. 0: always trim'),
    'cross_max_trims': ('Most trims', 'When a design needs more jumps with trims, travel is hidden further '
                        'and then small pieces are merged until it fits. 0: no limit'),
    'chart_colors': ('Merge chart colours down to', 'Cross-stitch charts (.xsd) only: similar threads are '
                     'merged into this many colours, each group takes its most used thread. Fewer colours = '
                     'fewer thread changes and trims. 0: keep every colour of the chart'),
    'chart_region': ('Part of the chart to sew', 'Cross-stitch charts (.xsd) only: column, row, width, height in '
                     'chart cells. Set by dragging the hoop frame over the chart; empty = the whole chart'),
    'cross_min_piece': ('Merge pieces smaller than, crosses', 'Tiny pieces take the colour around them, '
                        'so they need no trim. 1: keep everything'),
    # crewel mode (crewel.py)
    'crewel_colors': ('Thread colours', 'Similar shades are merged into this many fill colours'),
    'crewel_pattern': ('Open fillings for plain areas', 'Plain areas are one colour and not part of a shaded shape. '
                       'Auto: large ones take trellis, lattice with knots and brick in turn, '
                       'middle-sized ones seeding (fillings from Jacobean crewel work)'),
    'crewel_outline': ('Sew the outlines in stem stitch', 'Only when the SVG has an "outlines" layer; '
                       'without one the dark lines are sewn as a fill colour'),
    # lace mode (lace.py)
    'lace_spacing': ('Net spacing, mm', 'Distance between the lines of the diamond net'),
    'lace_angle': ('Net angle, °', 'The net lines run at plus and minus this angle from horizontal. '
                   '45: square diamonds, 60: tall diamonds'),
    'lace_border': ('Border', 'How the outlines are sewn on top of the net'),
    'lace_ties': ('Tie the net', 'Every other crossing of the net gets a small bar across it'),
    'pearl_pattern': ('Pearl pattern', 'Big and small pearls in turn, or all the same size'),
    'lace_border_width': ('Satin border width, mm', ''),
    'pearl_rows': ('Pearl rows', 'Rows of small star-stitch pearls along the outer edge of the design. '
                   'The inner row is sewn in the outline colour'),
    'pearl_size': ('Pearl size, mm', 'Diameter of one pearl'),
    'pearl_gap': ('Gap between pearls, mm', ''),
    'pearl_color': ('Outer pearl colour', 'As #rrggbb'),
    'seed': ('Random pattern variant', 'A different number gives a different pattern of irregularities'),
}

def _jsonable(v):
    if isinstance(v, (np.floating, np.integer)):
        return v.item()
    if isinstance(v, tuple):
        return [_jsonable(x) for x in v]
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_jsonable(x) for x in v]
    return v


def _modes(dest):
    """modes in which the form shows an option (None = all)"""
    if dest in SHARED:
        return None
    if dest in crewel.OPTION_DESTS:
        return ['crewel']
    if dest in lace.OPTION_DESTS:
        return ['lace']
    extra = (['crewel'] if dest in crewel.SHARED_DESTS else []) + (['lace'] if dest in lace.SHARED_DESTS else [])
    if dest == 'outline_color':
        return ['both', 'cross-outline'] + extra
    if dest in crossstitch.OPTION_DESTS:
        return ['cross', 'cross-outline']
    if dest in handfill.OPTION_DESTS:
        return ['handfill', 'both'] + (['cross', 'cross-outline'] if dest in crossstitch.SHARED_DESTS else []) + extra
    return ['outlines', 'both', 'cross-outline'] + extra


def option_schema():
    out = []
    for a in svg2pes.build_parser()._actions:
        if a.dest in HIDDEN or not a.option_strings:
            continue
        if isinstance(a, (argparse._StoreTrueAction, argparse._StoreFalseAction,
                          argparse.BooleanOptionalAction)):
            kind = 'bool'
        elif a.choices:
            kind = 'choice'
        elif a.type in (float, int):
            kind = 'number'
        else:
            kind = 'text'
        label, hint = LABELS.get(a.dest, (a.dest.replace('_', ' '), ''))
        out.append(dict(name=a.dest, kind=kind, default=_jsonable(a.default),
                        choices=list(a.choices) if a.choices else None,
                        choice_labels=CHOICE_LABELS.get(a.dest, {}),
                        integer=a.type is int, label=label, hint=hint or (a.help or ''),
                        flag=a.option_strings[-1], primary=a.dest in PRIMARY,
                        modes=_modes(a.dest)))
    out.sort(key=lambda o: (not o['primary'],
                            PRIMARY.index(o['name']) if o['primary'] else 0))
    return out


def clean_options(raw):
    """validate user options against the schema: types, choices, sane limits"""
    schema = {o['name']: o for o in option_schema()}
    opts = {}
    for k, v in raw.items():
        o = schema.get(k)
        if o is None or v is None:
            continue                     # UI-only fields (hoop, ...) / empty = default
        try:
            if o['kind'] == 'bool':
                v = bool(v)
            elif o['kind'] == 'number':
                v = int(v) if o['integer'] else float(v)
                if not np.isfinite(v) or v < 0:
                    raise ValueError
            elif o['kind'] == 'choice':
                # the form sends select values as strings; match int choices too
                c = [c for c in o['choices'] if str(c) == str(v)]
                if not c:
                    raise ValueError
                v = c[0]
            else:
                v = str(v)[:200]
        except (TypeError, ValueError):
            raise UserError(400, f'Invalid value for "{o["label"]}": {v!r}')
        opts[k] = v
    if 'size' in opts and not 5 <= opts['size'] <= LIMITS['size_mm']:
        raise UserError(400, f'Size must be between 5 and {LIMITS['size_mm']:g} mm')
    if 'ppmm' in opts and not 5 <= opts['ppmm'] <= LIMITS['ppmm']:
        raise UserError(400, f'Resolution must be between 5 and {LIMITS['ppmm']:g} px/mm')
    if 'stitch' in opts and opts['stitch'] < 0.5:
        raise UserError(400, 'Stitch cannot be shorter than 0.5 mm')
    return opts


# ---------------------------------------------------------------------------
# conversion steps
# ---------------------------------------------------------------------------
def _layers(path):
    """top-level groups: Inkscape layers first, otherwise any <g> with an id"""
    root = ET.parse(path).getroot()
    ink = '{http://www.inkscape.org/namespaces/inkscape}'
    layers, groups = [], []
    for el in root.iter():
        if svg2pes._local(el.tag) != 'g' or not el.get('id'):
            continue
        item = dict(id=el.get('id'), label=el.get(ink + 'label') or el.get('id'))
        (layers if el.get(ink + 'groupmode') == 'layer' else groups).append(item)
    return layers or groups[:50]


def _aspect(path, *layers):
    polys = []
    for layer in layers:
        polys += list(svg2pes.outline_polygons(path, layer, tol=5.0)[0])
    allp = np.vstack(polys)
    w, h = allp.max(0) - allp.min(0)
    return float(w / h) if h > 0 else 1.0


def _rgb_png(rgb, ppmm, out_ppmm=8):
    from PIL import Image
    k = max(1, int(round(ppmm / out_ppmm)))
    img = Image.fromarray(rgb[::k, ::k])
    buf = io.BytesIO()
    img.save(buf, 'PNG', optimize=True)
    return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()


def _mask_png(mask, ppmm, out_ppmm=8):
    from PIL import Image
    h, w = mask.shape
    k = max(1, int(round(ppmm / out_ppmm)))
    small = mask[: h - h % k, : w - w % k].reshape(h // k, k, w // k, k).max(axis=(1, 3))
    img = Image.fromarray(np.where(small, 0, 255).astype(np.uint8)).convert('1')
    buf = io.BytesIO()
    img.save(buf, 'PNG', optimize=True)
    return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()


def run(func, *a, **kw):
    """call a converter step, turning its failures into UserError"""
    try:
        return func(*a, **kw)
    except SystemExit as e:              # svg2pes reports bad input with SystemExit
        msg = str(e)
        if 'not found or empty' in msg:
            msg = f'Layer "{msg.split(chr(34))[1]}" not found or empty. Choose another layer.'
        raise UserError(422, msg or 'Could not read the SVG')
    except ET.ParseError as e:
        raise UserError(422, f'The SVG is damaged: {e}')
    except UserError:
        raise
    except MemoryError:
        raise UserError(422, 'Size or resolution is too large')
    except Exception as e:  # noqa: BLE001 - show the reason to the user
        raise UserError(422, f'Conversion error: {type(e).__name__}: {e}')


def _chart_info(path):
    """inspect() for a cross-stitch chart: size, colours and a picture of the chart"""
    import xsdpattern
    from PIL import Image
    with open(path, 'rb') as f:
        try:
            ch = xsdpattern.read_xsd(f.read())
        except xsdpattern.XsdError as e:
            raise UserError(422, str(e))
    cells = ch['cells']
    rows = np.flatnonzero((cells >= 0).any(1))
    cols = np.flatnonzero((cells >= 0).any(0))
    x0 = y0 = 0
    if len(rows):
        x0, y0 = int(cols[0]), int(rows[0])
        cells = cells[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
    h, w = cells.shape
    pal = np.array([p['rgb'] for p in ch['palette']] + [(255, 255, 255)], np.uint8)
    k = max(1, min(8, 400 // max(w, h)))
    img = Image.fromarray(pal[cells]).resize((w * k, h * k), Image.NEAREST)
    buf = io.BytesIO()
    img.save(buf, 'PNG', optimize=True)
    used = len(set(cells[cells >= 0].ravel().tolist()) | {l[4] for l in ch['lines']})
    note = (f'Cross-stitch chart: {w} × {h} crosses, {used} thread colours'
            + (f', {len(ch["lines"])} back stitches' if ch['lines'] else '')
            + (f', {len(ch["knots"])} french knots' if ch['knots'] else '')
            + '. It is sewn as machine cross-stitch, one cross per chart cell.')
    return {'layers': [], 'layer': 'outlines', 'fills_layer': 'fills', 'aspect': w / h, 'chart': True,
            'chart_box': [x0, y0, int(w), int(h)], 'chart_size': [int(ch['width']), int(ch['height'])],
            'notes': [note], 'thumb': 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()}


def inspect(path, layer='', fills_layer='', mode='outlines'):
    """layers of the SVG, the layers to preselect and the design aspect ratio.
    Missing "outlines" / "fills" layers are offered as automatic ones: the
    converter makes them (see layers.py)"""
    if crossstitch.is_chart(path):
        return run(_chart_info, path)
    layers = run(_layers, path)
    for name in ('fills', 'outlines'):
        if not run(layerfix.has_layer, path, name):
            layers = [l for l in layers if l['id'] != name] + [dict(id=name, label=f'{name} (auto)', auto=True)]
    ids = [l['id'] for l in layers]
    defaults = svg2pes.default_options()

    def pick(want, default):
        return want if want in ids else (default if default in ids else (ids[0] if ids else default))
    chosen = pick(layer, defaults.get('layer', 'outlines'))
    chosen_fills = pick(fills_layer, defaults.get('fills_layer', 'fills'))
    aspect, notes = None, []
    lays = layerfix.needed_layers(mode, chosen, chosen_fills)
    try:
        src, notes, tmp = run(layerfix.prepare, path, lays)
        try:
            aspect = run(_aspect, src, *lays)
        finally:
            if tmp:
                os.remove(tmp)
    except UserError as e:
        notes = [e.message]
    return {'layers': layers, 'layer': chosen, 'fills_layer': chosen_fills, 'aspect': aspect,
            'notes': notes}


def convert(path, opts):
    """run the converter with cleaned options; JSON-ready result for the page"""
    res = run(svg2pes.convert, path, **opts)
    ppmm = res.get('ppmm') or opts.get('ppmm', svg2pes.default_options()['ppmm'])
    kinds, idx, xs, ys = [], {}, [], []
    for x, y, k in res['stitch_pts']:
        if k not in idx:
            idx[k] = len(kinds); kinds.append(k)
        xs.append(round(float(x), 2)); ys.append(round(float(y), 2))
    h, w = res['mask'].shape
    path_json = {'x': xs, 'y': ys, 'k': [idx[k] for _, _, k in res['stitch_pts']], 'kinds': kinds}
    if 'thread_idx' in res:                  # colour mode: thread per point + palette
        path_json['c'] = [int(t) for t in res['thread_idx']]
        path_json['palette'] = res['palette']
    return {
        'pes': base64.b64encode(res['pes']).decode(),
        'stats': _jsonable(res['stats']),
        'options': opts,
        'path': path_json,
        'canvas_mm': [w / ppmm, h / ppmm],
        'mask': _rgb_png(res['rgb'], ppmm) if 'rgb' in res else _mask_png(res['mask'], ppmm),
    }
