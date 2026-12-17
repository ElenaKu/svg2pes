"""
cleanup.py - tidy a traced flat-colour SVG before it is turned into embroidery.

A traced picture has details that sew badly. This module fixes three of them,
at the size the design will be sewn (--size, the long side in mm):

  specks   colour patches smaller than --min-area mm2 are given the colour of
           the neighbour they share the longest border with (an island inside
           one neighbour simply disappears into it); a lone speck that touches
           nothing is removed. Tiny patches become short stitches and extra
           trims. A small patch that stands out strongly from everything
           around it (an eye highlight) is kept unless it is really tiny.
  thin     patches narrower than --min-width mm everywhere (slivers between
           two colours) are joined to their neighbour the same way: a fill
           cannot be sewn that narrow. A strip that lies mostly between the
           black lines (the rolled edge of a petal) or stands out from its
           neighbour is a drawn detail and is kept. The line art (the
           near-black ink) is never changed: lines are meant to be thin.
  threads  every colour becomes the colour of its nearest real thread
           (--threads brand, Madeira Polyneon by default), so the picture shows
           what will be sewn, and shades that would become the same thread are
           merged already in the SVG. The thread number and name are written
           on each path (data-thread, inkscape:label).

Shapes are never redrawn: a patch keeps its outline and only changes colour
(or is left out), so the picture keeps its curves. Groups are kept (a drawing
grouped by parts with parts.py stays grouped), transforms are applied.

    python cleanup.py drawing.svg                    -> drawing_clean.svg
    python cleanup.py drawing.svg --size 95 --min-area 1.5 --min-width 1.0
    python cleanup.py folder\\                        -> every SVG in the folder
"""
import argparse
import os
import sys
import xml.etree.ElementTree as ET

import numpy as np

import common
import layers
import parts
import threads as threadlib

SIZE_MM = 95.0
MIN_AREA = 1.5            # mm2: smaller colour patches are specks
MIN_WIDTH = 1.0           # mm: patches narrower than this everywhere are slivers
KEEP_CONTRAST = 45.0      # CIEDE2000: a speck this different from all its neighbours is kept...
KEEP_AREA = 0.5           # ...unless it is smaller than this many mm2
THIN_CONTRAST = 30.0      # a sliver this different from its neighbour is a detail (a highlight): kept
STEPS = ('specks', 'thin', 'threads')


def _polygon(pc):
    from shapely.geometry import Polygon
    try:
        p = Polygon(pc.rings[0], [r for r in pc.rings[1:] if len(r) >= 3]).buffer(0)
    except Exception:  # noqa: BLE001
        return None
    return None if p.is_empty else p


def _lab(rgb):
    return threadlib.rgb_to_lab(np.array(rgb, float))


def cleanup(svg_path, out_path, size_mm=SIZE_MM, min_area=MIN_AREA, min_width=MIN_WIDTH,
            brand='madeira-polyneon', steps=STEPS):
    """write the tidied SVG; returns a list of notes"""
    from shapely.strtree import STRtree
    steps = set(steps)
    items, canvas, root = layers.read(svg_path)
    if not items:
        raise SystemExit('the SVG has no shapes')
    if canvas is None:
        bb = [b for b in (it.path.bbox() for it in items) if b is not None]
        (cx0, cy0), (cx1, cy1) = np.min([b[:2] for b in bb], 0), np.max([b[2:] for b in bb], 0)
        canvas = [cx0, cy0, cx1 - cx0, cy1 - cy0]
    tol = max(canvas[2], canvas[3]) / 4000.0
    carea = canvas[2] * canvas[3]
    background = [it for it in items if 'background' in it.layers or (
        'outlines' not in it.layers and it.fill is not None and it.area(tol) >= 0.85 * carea)]
    rest = [it for it in items if it not in background]
    outl = [it for it in rest if 'outlines' in it.layers]
    fills = [it for it in rest if 'outlines' not in it.layers and it.fill is not None]
    strokes = [it for it in rest if 'outlines' not in it.layers and it.fill is None]
    if not fills:
        raise SystemExit('the SVG has no colour areas to tidy')
    inkc = layers.ink_colours([it.fill for it in fills]) if not outl else set()
    rules = parts._fill_rules(root)

    pieces = []
    for it in fills:
        for pc in parts._pieces(it, tol, rules.get(id(it.el)) == 'evenodd'):
            pc.fill = tuple(it.fill[:3])
            pc.gone, pc.poly = False, _polygon(pc)
            pc.ink = tuple(it.fill[:3]) in {tuple(c[:3]) for c in inkc}
            pc.order = it.order
            pieces.append(pc)
    pieces = [pc for pc in pieces if pc.poly is not None]

    # the drawing's size in SVG units -> mm
    allb = np.array([pc.poly.bounds for pc in pieces])
    extent = max(allb[:, 2].max() - allb[:, 0].min(), allb[:, 3].max() - allb[:, 1].min())
    mm = size_mm / extent                     # mm per SVG unit
    notes = []

    # --- specks and slivers
    if steps & {'specks', 'thin'}:
        tree = STRtree([pc.poly for pc in pieces])
        eps = 0.15 / mm
        r = min_width / 2 / mm
        cand = []
        for k, pc in enumerate(pieces):
            if pc.ink:
                continue
            a = pc.poly.area * mm * mm
            if 'specks' in steps and a < min_area:
                cand.append((a, k, 'speck'))
            elif 'thin' in steps:
                core = pc.poly.buffer(-r)
                if core.is_empty or core.buffer(r).area < 0.25 * pc.poly.area:
                    cand.append((a, k, 'thin'))
        cand.sort()
        n_speck = n_thin = n_removed = n_kept = n_kept_thin = 0
        for a, k, why in cand:
            pc = pieces[k]
            grown = pc.poly.buffer(eps)
            near = []                     # (shared border, piece)
            ink_len = col_len = 0.0
            for j in tree.query(grown):
                j = int(j)
                nb = pieces[j]
                if j == k or nb.gone:
                    continue
                shared = grown.intersection(nb.poly).area
                if shared <= 0:
                    continue
                near.append((shared, nb))
                if nb.ink:
                    ink_len += shared
                else:
                    col_len += shared
            # the neighbour: a colour one rather than the line art; of those sharing a long border
            # (at least half of the longest), the closest in colour
            pool = [x for x in near if not x[1].ink] or near
            best = None
            if pool:
                top = max(x[0] for x in pool)
                pool = [nb for sh, nb in pool if sh >= 0.5 * top]
                if len(pool) > 1:
                    d = threadlib.delta_e2000(_lab(pc.fill), np.array([_lab(nb.fill) for nb in pool]))
                    best = pool[int(np.argmin(d))]
                else:
                    best = pool[0]
            if best is None:
                if why == 'speck':
                    pc.gone = True
                    n_removed += 1
                continue
            if why == 'thin' and ink_len > col_len:
                n_kept_thin += 1          # a strip drawn between lines (a petal's rolled edge): a detail
                continue
            if why == 'thin' or a >= KEEP_AREA:
                d = threadlib.delta_e2000(_lab(pc.fill), np.array([_lab(best.fill)]))[0]
                if d > (KEEP_CONTRAST if why == 'speck' else THIN_CONTRAST):
                    if why == 'speck':
                        n_kept += 1
                    else:
                        n_kept_thin += 1
                    continue
            # an island inside best: drop best's hole and the island, best covers it
            hole = None
            ca, cc = pc.poly.area, pc.poly.representative_point()
            for hi, ring in enumerate(best.rings[1:], 1):
                from shapely.geometry import Polygon
                try:
                    hp = Polygon(ring).buffer(0)
                except Exception:  # noqa: BLE001
                    continue
                if abs(hp.area - ca) <= 0.2 * ca and hp.contains(cc):
                    hole = hi
                    break
            if hole is not None:
                del best.ds[hole], best.rings[hole]
                best.poly = _polygon(best) or best.poly
                pc.gone = True
            else:
                pc.fill = best.fill
                pc.order = best.order
                pc.item = best.item           # sewn with that patch: same group, next to it
            if why == 'speck':
                n_speck += 1
            else:
                n_thin += 1
        if 'specks' in steps:
            notes.append(f'{n_speck} speck(s) under {min_area:g} mm² joined to a neighbour'
                         + (f', {n_removed} lone speck(s) removed' if n_removed else '')
                         + (f', {n_kept} contrasting kept' if n_kept else ''))
        if 'thin' in steps:
            notes.append(f'{n_thin} sliver(s) narrower than {min_width:g} mm joined to a neighbour'
                         + (f', {n_kept_thin} kept (drawn between lines or contrasting)' if n_kept_thin else ''))

    # --- thread colours
    thread_of = {}
    if 'threads' in steps and brand and brand != 'design':
        cols = sorted({pc.fill for pc in pieces if not pc.gone})
        for c in cols:
            num, name, rgb, _ = threadlib.nearest(brand, c)
            thread_of[c] = (tuple(rgb), f'{threadlib.BRANDS[brand][0]} {num} {name}')
        before = len(cols)
        after = len({v[0] for v in thread_of.values()})
        notes.append(f'{before} colours -> {after} {threadlib.BRANDS[brand][0]} threads')

    # --- write: same groups as the input, patches in their painting order
    ET.register_namespace('', layers.SVG_NS)
    ET.register_namespace('inkscape', layers.INK_NS)
    S = '{%s}' % layers.SVG_NS
    lbl = '{%s}label' % layers.INK_NS
    gm = '{%s}groupmode' % layers.INK_NS
    labels = {g.get('id'): g.get(lbl) for g in root.iter() if common.local_tag(g.tag) == 'g' and g.get('id')}
    for el in list(root):
        if common.local_tag(el.tag) not in ('defs', 'metadata', 'title', 'desc', 'namedview', 'style'):
            root.remove(el)
    if background:
        bg = ET.SubElement(root, S + 'g', {'id': 'background', gm: 'layer', lbl: 'background'})
        for it in background:
            ET.SubElement(bg, S + 'path', {'d': it.path.d(), 'fill': common.hex_color(it.fill)})
    fl = ET.SubElement(root, S + 'g', {'id': 'fills', gm: 'layer', lbl: 'fills'})
    groups = {}

    def group_of(it):
        key = next((g for g in reversed(it.layers) if g not in layers.STANDARD), None)
        if key is None:
            return fl
        if key not in groups:
            a = {'id': key}
            if labels.get(key):
                a[lbl] = labels[key]
            groups[key] = ET.SubElement(fl, S + 'g', a)
        return groups[key]

    def colour(c, ink=False):
        if c not in thread_of:
            return c, None
        rgb, name = thread_of[c]
        return (c if ink else rgb), name      # the line art stays as dark as it is: it is found by that

    live = sorted((pc for pc in pieces if not pc.gone), key=lambda p: (p.order, p.item.order))
    # paths: a run of patches of one shape with one colour
    run = []
    for pc in live + [None]:
        if run and (pc is None or pc.item is not run[0].item or pc.fill != run[0].fill or pc.ink != run[0].ink):
            it = run[0].item
            rgb, tname = colour(run[0].fill, run[0].ink)
            a = {'d': ' '.join(d for p in run for d in p.ds), 'fill': common.hex_color(rgb), 'fill-rule': 'evenodd'}
            if tname:
                a['data-thread'] = tname
                a[lbl] = tname
            if it.stroke is not None and it.width > 0:
                a.update({'stroke': common.hex_color(it.stroke), 'stroke-width': f'{it.width:.4g}'})
            ET.SubElement(group_of(it), S + 'path', a)
            run = []
        if pc is not None:
            run.append(pc)
    for it in strokes:
        ET.SubElement(group_of(it), S + 'path', {'d': it.path.d(), 'fill': 'none',
                                                'stroke': common.hex_color(it.stroke),
                                                'stroke-width': f'{it.width:.4g}'})
    if outl:
        ol = ET.SubElement(root, S + 'g', {'id': 'outlines', gm: 'layer', lbl: 'outlines'})
        for it in outl:
            a = {'d': it.path.d()}
            if it.fill is not None:
                a['fill'] = common.hex_color(it.fill)
            else:
                a.update({'fill': 'none', 'stroke': common.hex_color(it.stroke), 'stroke-width': f'{it.width:.4g}'})
            ET.SubElement(ol, S + 'path', a)
    root.set('viewBox', ' '.join(f'{v:g}' for v in canvas))
    ET.ElementTree(root).write(out_path, encoding='utf-8', xml_declaration=False)
    return notes


def main(argv=None):
    ap = argparse.ArgumentParser(description='Tidy a traced SVG for embroidery: join specks and slivers '
                                             'to their neighbours, colours to real threads.')
    ap.add_argument('svg', help='SVG file, or a folder of SVG files')
    ap.add_argument('-o', '--output', help='output SVG (default: NAME_clean.svg next to the input)')
    ap.add_argument('--size', type=float, default=SIZE_MM, help=f'long side of the design in mm (default {SIZE_MM:g})')
    ap.add_argument('--min-area', type=float, default=MIN_AREA,
                    help=f'colour patches smaller than this (mm2) are specks (default {MIN_AREA:g})')
    ap.add_argument('--min-width', type=float, default=MIN_WIDTH,
                    help=f'patches narrower than this (mm) everywhere are slivers (default {MIN_WIDTH:g})')
    ap.add_argument('--threads', default='madeira-polyneon', choices=threadlib.CHOICES,
                    help='thread brand the colours are moved to; design = keep the colours')
    ap.add_argument('--steps', default=','.join(STEPS),
                    help=f'what to do, comma separated (default {",".join(STEPS)})')
    a = ap.parse_args(argv)
    steps = [s.strip() for s in a.steps.split(',') if s.strip()]
    bad = [s for s in steps if s not in STEPS]
    if bad:
        ap.error(f'unknown step {bad[0]}: use {", ".join(STEPS)}')
    if os.path.isdir(a.svg):
        files = sorted(os.path.join(a.svg, f) for f in os.listdir(a.svg)
                       if f.lower().endswith('.svg') and not f.lower().endswith('_clean.svg'))
    else:
        files = [a.svg]
    for f in files:
        out = a.output if (a.output and len(files) == 1) else os.path.splitext(f)[0] + '_clean.svg'
        try:
            notes = cleanup(f, out, a.size, a.min_area, a.min_width, a.threads, steps)
            print(f'{os.path.basename(f)} -> {os.path.basename(out)}: ' + '; '.join(notes))
        except (Exception, SystemExit) as e:  # noqa: BLE001
            print(f'{os.path.basename(f)}: failed: {e}', file=sys.stderr)


if __name__ == '__main__':
    main()
