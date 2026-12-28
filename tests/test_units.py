"""Fast checks that need no long conversion: python -m pytest tests"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'web')]


def test_site_loads_every_python_module():
    """the browser version loads the files web/build_pages.py lists; a missing one breaks the site"""
    import build_pages
    listed = set(build_pages.SOURCES)
    assert {'svg2pes.py', 'web/core.py', 'common.py', 'crossstitch.py', 'xsdpattern.py', 'areas.py'} <= listed
    for src in listed:
        assert os.path.exists(os.path.join(ROOT, src))


def test_worker_reads_the_list_from_the_build():
    js = open(os.path.join(ROOT, 'web', 'static', 'worker.js'), encoding='utf-8').read()
    assert 'sources.json' in js and 'const SOURCES' not in js


def test_default_options_match_the_parser():
    import svg2pes
    opts = svg2pes.default_options()
    assert opts['mode'] == 'outlines' and opts['size'] == 95.0 and opts['stitch'] == 3.0


def test_unknown_option_is_refused():
    import pytest
    import svg2pes
    with pytest.raises(ValueError):
        svg2pes.convert('none.svg', no_such_option=1)


def test_option_schema_covers_every_mode():
    import core
    schema = {o['name']: o for o in core.option_schema()}
    assert {'outlines', 'handfill', 'both', 'cross', 'crewel', 'lace'} <= set(schema['mode']['choices'])


def test_clean_options_limits():
    import pytest
    import core
    assert core.clean_options({'size': '80'})['size'] == 80.0
    with pytest.raises(core.UserError):
        core.clean_options({'size': 1000})


def test_chart_region_and_erase_parsing():
    import chart
    assert chart.parse_region('') is None
    assert chart.parse_region('1,2,10,20') is not None
    assert chart.parse_erase('') == ([], {})


def test_formats_export_a_pes():
    import io
    import pyembroidery as pe
    import pesio
    pat = pe.EmbPattern()
    pat.add_thread({'color': 0x112233})
    for x, y in ((0, 0), (20, 0), (20, 20), (0, 20)):
        pat.add_stitch_absolute(pe.STITCH, x, y)
    pat.end()
    buf = io.BytesIO()
    pesio.write_pes(pat, buf)
    for fmt in pesio.FORMATS:
        assert pesio.export(buf.getvalue(), fmt)


def test_fill_of_an_area_that_falls_apart():
    """a pinched outline becomes a MultiPolygon after buffer(0); every fill style must cope"""
    import fills
    from shapely.geometry import MultiPolygon, Polygon, box
    bowtie = Polygon([(0, 0), (10, 6), (10, 0), (0, 6)])
    two = MultiPolygon([box(0, 0, 10, 3), box(12, 0, 15, 10)])
    for g in (bowtie, two):
        for mode in ('auto', 'satin', 'tatami', 'contour', 'spiral', 'circles', 'light', 'applique'):
            out, kind = fills.region_fill(g, (0, 0), mode=mode, applique_min=5.0)
            assert out and kind, (mode, g.geom_type)
            assert abs(out[-1][0]) < 1e-6 and abs(out[-1][1]) < 1e-6      # ends at the entry


def test_route_does_not_depend_on_the_hash_seed(tmp_path):
    """bridges split edges at new nodes; their keys must hash the same in every Python start"""
    import hashlib
    import subprocess
    src = os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg')
    digests = set()
    for seed in ('0', '5'):          # seed 5 gave another route before the fix
        (tmp_path / seed).mkdir()
        out = tmp_path / seed / 'o.dst'          # one file name: the design name in the file comes from it
        env = dict(os.environ, PYTHONHASHSEED=seed)
        subprocess.run([sys.executable, os.path.join(ROOT, 'svg2pes.py'), src, str(out), '--no-preview',
                        '--format', 'dst'], check=True, env=env, capture_output=True)
        digests.add(hashlib.sha256(out.read_bytes()).hexdigest())
    assert len(digests) == 1


def test_fewer_threads_keep_colours_as_blends():
    """a colour between two kept threads is made as their blend, not dropped (shades.py)"""
    import numpy as np
    import shades
    white, blue, mid = (240, 240, 240), (70, 110, 190), shades.mix([(240, 240, 240), (70, 110, 190)])
    sel, rec = shades.choose([white, blue, mid], [10, 10, 10], [white, blue, mid], 2)
    assert sorted(sel) == [0, 1] and rec[2] == (0, 1)
    cells = np.array([[0, 1, 2, 2], [0, 1, 2, 2]])
    out, pal, blends = shades.reduce_cells(cells, [white, blue, mid], 2)
    assert len(pal) == 3 and list(blends) == [2] and [r for r, _ in blends[2]] == [white, blue]
    out, pal, blends = shades.reduce_cells(cells, [white, blue, mid], 2, mode='merge')
    assert len(pal) == 2 and not blends


def test_each_thread_is_sewn_once_with_blends():
    """a blend's threads are sewn together with the plain crosses of the same thread: no extra stops"""
    import argparse
    import numpy as np
    import crossstitch
    cells = np.array([[0, 0, 2, 2, 1, 1]] * 3)
    pal = [(240, 240, 240), (40, 80, 160), (150, 160, 200)]
    blends = {2: [(pal[0], 'white'), (pal[1], 'blue')]}
    a = argparse.Namespace(cross_max_trims=10, cross_min_piece=1, cross_travel=10.0)
    _, _, _, st, _, _ = crossstitch.sew_cells(a, cells, pal, 2.0, 4, 6.0, 1.0, 1.0, 12.0, 6.0, (50, 86),
                                              keep_crosses=True, blends=blends)
    assert st['colors'] == 2 and st['blends'] == 1
    assert sorted(p['crosses'] for p in st['palette']) == [12, 12]


def test_cross_as_sews_a_colour_with_another_thread():
    """--cross-as: a colour given up is sewn by another thread (light or half crosses), no own stop"""
    import argparse
    import numpy as np
    import crossstitch
    assert crossstitch.parse_cross_as('#EE8FAB=#d51542:half; a0a0a0=#b0b0b0') == {
        '#ee8fab': ('#d51542', 'half'), '#a0a0a0': ('#b0b0b0', 'full')}
    cells = np.array([[0, 0, 0, 1, 1, 1]] * 3)
    pal = [(238, 143, 171), (213, 21, 66)]

    def sew(cross_as):
        a = argparse.Namespace(cross_max_trims=10, cross_min_piece=1, cross_travel=10.0, cross_as=cross_as)
        pat, _, _, st, _, _ = crossstitch.sew_cells(a, cells, pal, 2.0, 4, 6.0, 1.0, 1.0, 12.0, 6.0, (50, 86),
                                                    keep_crosses=True)
        return sum(1 for s_ in pat.stitches if s_[2] == 0), st
    n_full, st0 = sew('')
    assert st0['colors'] == 2
    for style in ('full', 'light', 'half'):
        n, st = sew(f'#ee8fab=#d51542:{style}')
        assert st['colors'] == 1 and st['cross_as'] == 1
        assert st['palette'][0]['crosses'] == 18
        assert st['palette'][0]['sews_also'][0]['style'] == style
        if style != 'full':
            assert n < n_full          # fewer stitches: a lighter look


def test_random_satin():
    import numpy as np
    import randsatin
    import styles
    import fills
    from shapely.geometry import Polygon
    line = np.array([[0, 0], [20, 0], [30, 8]], float)
    randsatin.configure('off')
    even = styles.satin_column(line, 5.0)
    randsatin.configure('strong', 3)
    a = styles.satin_column(line, 5.0)
    randsatin.configure('strong', 3)
    b = styles.satin_column(line, 5.0)
    randsatin.configure('strong', 4)
    c = styles.satin_column(line, 5.0)
    assert np.allclose(a, b)                        # same seed, same stitches
    assert len(a) != len(c) or not np.allclose(a, c)
    assert len(a) > len(even)                       # long stitches were split
    assert np.allclose(a[-1], line[-1])             # still ends at the end of the line
    pts = np.vstack([line[:1], a])
    d = np.hypot(*np.diff(pts, axis=0).T)
    lv = randsatin.LEVELS['strong']
    assert d.max() <= lv['split'] * (1 + lv['jitter']) + 1e-6    # split points wander by the jitter
    assert d.min() > 0.05
    # applique cover stays even
    randsatin.configure('strong', 3)
    assert np.allclose(styles.satin_column(line, 5.0, random=False), even)
    # a 10 mm wide band: tatami without random satin, satin with it (split stitches)
    band = Polygon([(0, 0), (40, 0), (40, 10), (0, 10)])
    randsatin.configure('off')
    assert fills.region_fill(band, (0, 0))[1] == 'tatami'
    randsatin.configure('medium', 1)
    out, kind = fills.region_fill(band, (0, 0))
    assert kind == 'satin'
    sat = np.array([(x, y) for x, y, k in out if k == 'satin'])
    assert np.hypot(*np.diff(sat, axis=0).T).max() < 12
    randsatin.configure('off')


def test_jacobean_fillings_and_neighbours():
    """every filling sews something inside a plain part; touching parts never share a filling"""
    import numpy as np
    import pytest
    import crewel
    import jacobean
    ppmm = jacobean.PPMM
    yy, xx = np.mgrid[0:30 * ppmm, 0:40 * ppmm] / ppmm
    leaf = ((xx - 20) / 17) ** 2 + ((yy - 15) / 10) ** 2 <= 1
    rng = np.random.default_rng(1)
    T = crewel.flow_field(np.where(leaf, 0, -1), ppmm)
    ctx = dict(F=crewel.Field(T, ppmm), ppmm=ppmm, rng=rng, ink=np.zeros(leaf.shape, bool))
    from scipy import ndimage as ndi
    near = ndi.binary_dilation(leaf, iterations=ppmm // 2)      # satin edges sit on the border
    for name, fn in jacobean.FILLERS.items():
        lines, tops = fn(leaf, ctx)
        pts = np.array([q[:2] for l in lines + tops for q in l])
        assert len(pts) > 10, name
        i = np.clip((pts[:, 1] * ppmm).astype(int), 0, leaf.shape[0] - 1)
        j = np.clip((pts[:, 0] * ppmm).astype(int), 0, leaf.shape[1] - 1)
        assert near[i, j].mean() > 0.97, name
        steps = [np.hypot(*np.diff(np.array([q[:2] for q in l]), axis=0).T) for l in lines + tops if len(l) > 1]
        assert max(s.max() for s in steps) <= 6.5, name       # no long floats
    # a row of five touching squares, divided by ink lines: neighbours differ
    cl = np.full((20 * ppmm, 100 * ppmm), 0, np.int32)
    ink = np.zeros(cl.shape, bool)
    for k in range(1, 5):
        ink[:, k * 20 * ppmm - 8:k * 20 * ppmm + 8] = True
    sec = jacobean.sectors(cl, ink, ppmm)
    assert sec.max() == 5
    nb = jacobean.neighbours(sec, ppmm)
    choice, _ = jacobean.assign(sec, nb, jacobean.parse_stitches('all'), np.random.default_rng(0), ppmm)
    assert all(choice[a] != choice[b] for a in nb for b in nb[a])
    assert len(set(choice.values())) == 5
    assert jacobean.parse_stitches('satin, knots') == ['satin', 'knots']
    with pytest.raises(ValueError):
        jacobean.parse_stitches('satin,nope')


def test_jacobean_one_filling_per_colour():
    """every part of one colour gets the same filling, the colours get different ones"""
    import numpy as np
    import jacobean
    ppmm = jacobean.PPMM
    # six squares in a row, three colours alternating, divided by ink lines
    cl = np.zeros((20 * ppmm, 120 * ppmm), np.int32)
    ink = np.zeros(cl.shape, bool)
    for k in range(6):
        cl[:, k * 20 * ppmm:(k + 1) * 20 * ppmm] = k % 3
        if k:
            ink[:, k * 20 * ppmm - 8:k * 20 * ppmm + 8] = True
    sec = jacobean.sectors(cl, ink, ppmm, min_sector=8.0, split_from=0.0, split_piece=8.0)
    nb = jacobean.neighbours(sec, ppmm)
    choice, _, by_col = jacobean.assign_by_colour(sec, nb, cl, jacobean.parse_stitches('all'),
                                                  np.random.default_rng(0), ppmm)
    assert len(choice) == 6 and len(by_col) == 3
    pcol = jacobean.part_colours(sec, cl)
    assert all(choice[i] == by_col[pcol[i]] for i in choice)
    assert len(set(by_col.values())) == 3


def test_chain_stitch_line():
    import numpy as np
    import styles
    p = np.array([[0.0, 0.0], [6.0, 0.0], [10.0, 3.0]])
    out = np.array(styles.chain(p, width=1.2))
    assert np.allclose(out[-1], p[-1])                       # ends where the line ends
    seg = np.hypot(*np.diff(np.vstack([p[:1], out]), axis=0).T)
    assert seg.max() < 1.5 and seg.min() > 0.05              # no long or zero stitches
    assert np.abs(out[:, 1] - np.interp(out[:, 0], p[:, 0], p[:, 1])).max() > 0.4   # loops stand out
    short = styles.chain(np.array([[0.0, 0.0], [0.8, 0.0]]), width=1.2)
    assert len(short) == 1                                   # too short for a loop: one stitch


def test_recolour_keeps_stitches():
    import base64
    import io
    import core
    import pyembroidery as pe
    path = os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg')
    for brand in ('design', 'madeira-polyneon'):
        r = core.convert(path, core.clean_options({'mode': 'cross', 'threads': brand}))
        out = core.recolour({'pes': r['pes'], 'colours': {'0': '#8e24aa'}, 'threads': brand})
        a = pe.read_pes(io.BytesIO(base64.b64decode(r['pes'])))
        b = pe.read_pes(io.BytesIO(base64.b64decode(out['pes'])))
        assert a.stitches == b.stitches
        assert [t['hex'] for t in out['threads']][1:] == [t.hex_color() for t in a.threadlist][1:]
        if brand == 'design':
            assert b.threadlist[0].hex_color() == '#8e24aa'
        else:
            assert out['threads'][0]['number'] and out['threads'][0]['brand']
    try:
        core.recolour({'pes': r['pes'], 'colours': {'9': '#000000'}})
        assert False, 'thread 10 does not exist'
    except core.UserError:
        pass


def test_jacobean_dark_areas_are_parts_not_outlines():
    """a drawing without an outlines layer: its dark colour becomes the outlines; wide dark
    areas are still parts with fillings, only the thin strokes count as outlines"""
    import numpy as np
    import jacobean
    ppmm = jacobean.PPMM
    cl = np.zeros((30 * ppmm, 30 * ppmm), np.int32)
    cl[:, 15 * ppmm:] = 1                              # right half dark
    palette = np.array([[250, 130, 40], [5, 3, 3]])
    ink = cl == 1
    ink[:, 7 * ppmm:7 * ppmm + 4] = True               # a thin dark stroke on the left
    painted = jacobean.painted_ink(ink, cl, palette, ppmm)
    assert painted[:, 16 * ppmm:].all() and not painted[:, 7 * ppmm].any()
    sec = jacobean.sectors(cl, ink & ~painted, ppmm, min_sector=jacobean.MIN_SECTOR_PAINTED, across=True)
    assert len(np.unique(sec[sec > 0])) >= 2 and (sec[:, 20 * ppmm] > 0).all()
    assert jacobean._borders(sec).any()


def test_styles_name_real_options():
    import presets
    presets.check()
    assert presets.DEFAULT['svg'] in presets.names() and presets.DEFAULT['chart'] in presets.names()


def test_site_accepts_every_style():
    """the site sends a style's options through its form check: every value of every style must pass
    (sketch-crosshatch has --base-angle -45)"""
    import core
    import presets
    for sid in presets.names():
        opts = {k: v for k, v in presets.options(sid).items() if k in {o['name'] for o in core.option_schema()}}
        core.clean_options(opts)
    assert core.clean_options({'base_angle': -45})['base_angle'] == -45.0


def test_style_on_the_command_line_and_options_by_hand_win():
    import svg2pes
    a = svg2pes.parse_args(['x.svg', '--style', 'fluffy'])
    assert (a.mode, a.line, a.random_satin, a.hand_style) == ('both', 'chain', 'strong', 'satin')
    b = svg2pes.parse_args(['x.svg', '--style', 'fluffy', '--line', 'run', '--colors', '6'])
    assert (b.mode, b.line, b.colors) == ('both', 'run', 6)
    c = svg2pes.parse_args(['x.svg'])
    assert c.style is None and c.mode == 'outlines'


def test_web_payload_lists_styles():
    import core
    p = core.options_payload()
    names = {o['name'] for o in p['options']}
    assert 'style' not in names and 'mode' in names
    assert {s['id'] for s in p['styles']} >= {'lines', 'fluffy', 'jacobean', 'chart-cross'}
    for s in p['styles']:
        assert set(s['options']) <= names


def test_trim_budget_merges_until_it_fits_but_keeps_every_colour():
    import argparse
    import budget

    def build(a):            # fewer trims for bigger merged pieces; at 30 mm2 the blue goes
        pal = [dict(hex='#ff0000', area_mm2=900.0), dict(hex='#0000ff', area_mm2=100.0)]
        if a.min_area >= 30:
            pal = pal[:1]
        return (None, dict(palette=pal, trims={3: 25, 12: 14, 30: 4}[a.min_area]))
    res, v = budget.fit(build, argparse.Namespace(min_area=3, max_trims=10), lambda r: r[1]['trims'])
    assert v == 12 and res[1]['trims'] == 14          # the blue stays, at the cost of 4 more trims
    res, v = budget.fit(build, argparse.Namespace(min_area=3, max_trims=0), lambda r: r[1]['trims'])
    assert v == 3                                       # no limit: built once


def test_bridge_cuts_turn_the_longest_bridges_into_jumps():
    import networkx as nx
    import numpy as np
    import outlines
    G = nx.MultiGraph()
    for x in (0.0, 10.0, 12.5):                         # three short lines: gaps of 9 mm and 1.5 mm
        G.add_edge((0.0, x), (0.0, x + 1.0), pts=np.array([[0.0, x], [0.0, x + 1.0]]))
    nb, comps = outlines.add_bridges(G, 1000, 1.0)
    assert nb == 2 and len(comps) == 1
    G2 = nx.MultiGraph()
    for x in (0.0, 10.0, 12.5):
        G2.add_edge((0.0, x), (0.0, x + 1.0), pts=np.array([[0.0, x], [0.0, x + 1.0]]))
    nb, comps = outlines.add_bridges(G2, 1000, 1.0, cuts=5)
    assert nb == 1 and len(comps) == 2                  # the 9 mm bridge is cut, the 1.5 mm one stays


def test_white_inside_sews_enclosed_paper_only():
    """a red ring around white paper with pink dashes in it: the paper inside becomes white
    thread, the outside stays bare; a clean white hole (background between stems) stays bare"""
    import numpy as np
    import handfill
    sq = lambda a, b: np.array([[a, a], [b, a], [b, b], [a, b]], float)
    ring = [sq(0, 100), sq(30, 70)[::-1]]          # outer square and its hole (opposite direction)
    dashes = [sq(x, x + 3) + [0, 6] for x in range(34, 66, 8)] + [sq(x, x + 3) - [0, 6] for x in range(34, 66, 8)]
    groups = [((200, 30, 30), ring), ((240, 150, 200), dashes)]
    cl, pal, *_ = handfill.label_map(groups, 50, 4, 4, 0.5, 0.0, 1)
    h, w = cl.shape
    assert cl[h // 2, w // 2] == -1 and len(pal) == 2
    cl, pal, *_ = handfill.label_map(groups, 50, 4, 4, 0.5, 0.0, 1, white_inside=True)
    assert len(pal) == 3 and tuple(pal[cl[h // 2, w // 2]]) == (255, 255, 255)
    assert cl[0, 0] == -1 and cl[h // 2, w // 2] != cl[h // 2, 6]
    cl, pal, *_ = handfill.label_map(groups[:1], 50, 4, 4, 0.5, 0.0, 1, white_inside=True)
    assert len(pal) == 1 and cl[h // 2, w // 2] == -1


def test_outline_colour_runs_are_evened_out():
    """a line on the border of two colours must not flicker between them"""
    import outlinecolour
    labs = [0] * 20 + [1, 1] + [0] * 5 + [1] * 30
    out = outlinecolour._even_out(labs, 0.25, 3.0)
    assert out == [0] * 27 + [1] * 30


def test_outline_colour_darker_shade():
    import common
    import outlinecolour
    g = outlinecolour.darker((63, 143, 71))
    assert common.rgb_to_lab([g])[0][0] < common.rgb_to_lab([(63, 143, 71)])[0][0] - 10
    assert g[1] > g[0] and g[1] > g[2]          # still green


def test_outline_match_both_modes():
    """--outline-match sews one outline block per area colour, in that colour, within the trim budget"""
    import argparse
    import svg2pes
    import crossstitch
    import pyembroidery as pe
    svg = os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg')
    args = svg2pes.build_parser().parse_args([svg, '--mode', 'cross-outline', '--outline-match', 'same'])
    args.ppmm = getattr(args, 'ppmm', 10)
    pat, sp, ti, stats, mask, rgb = crossstitch.build_with_outlines(args)
    # same thread right after each colour: no outline palette entries, no extra colour change
    assert not [p for p in stats['palette'] if p.get('outline')]
    cmds = [s[2] & pe.COMMAND_MASK for s in pat.stitches]
    assert cmds.count(pe.COLOR_CHANGE) == len(pat.threadlist) - 1
    assert stats['outline_mm'] > 0 and stats['trims'] <= 10
    args.outline_match = 'darker'
    pat, sp, ti, stats, mask, rgb = crossstitch.build_with_outlines(args)
    lines = [p['hex'] for p in stats['palette'] if p.get('outline')]
    assert len(lines) >= 2


def test_gradient_fills_are_kept_when_layers_are_made(tmp_path):
    # a traced drawing: gradient paths inside groups of their flat colour, no outlines layer;
    # the reorganized copy must keep them (they were dropped: a pink flower centre came out bare)
    import layers
    svg = tmp_path / 'g.svg'
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        '<defs><linearGradient id="a"><stop offset="0" stop-color="#ff0000"/>'
        '<stop offset="1" stop-color="#0000ff"/></linearGradient>'
        '<linearGradient id="b" href="#a"/></defs>'
        '<g id="fills"><g fill="#fdc1d8"><path fill="url(#a)" d="M10 10H40V40H10Z"/></g>'
        '<path fill="url(#b)" d="M50 50H90V90H50Z"/>'
        '<path fill="#000000" d="M0 0H5V100H0Z"/></g></svg>')
    items, _, _ = layers.read(str(svg))
    cols = [it.fill for it in items]
    assert cols == [(253, 193, 216), (128, 0, 128), (0, 0, 0)]


def test_outline_bridge_runs_hidden_under_later_crosses_or_is_cut():
    """cross-outline: a long bridge between two pieces of one colour's outline follows the arms of
    crosses sewn later (covered), and is left out (a trim) where there are none - never a straight
    line across the design"""
    import networkx as nx
    import numpy as np
    import crossstitch
    import outlines
    cells = np.full((5, 10), -1)
    cells[2, :] = 1                      # a row of crosses of colour 1, sewn after colour 0
    cells[2, 0] = cells[2, 9] = 0
    grid = dict(cells=cells, order=[0, 1], gx=0.0, gy=0.0, cell=2.0, kinds=None, hexes=['#ff0000', '#00ff00'])
    hide = crossstitch.under_later(grid, '#ff0000', 80.0)

    def two_pieces():
        G = nx.MultiGraph()
        G.add_edge((0.5, 5.0), (1.5, 5.0), pts=np.array([[0.5, 5.0], [1.5, 5.0]]), blob=None)
        G.add_edge((18.5, 5.0), (19.5, 5.0), pts=np.array([[18.5, 5.0], [19.5, 5.0]]), blob=None)
        return G
    G = two_pieces()
    nb, comps = outlines.add_bridges(G, 1000.0, 1.0, hide=hide)
    assert nb == 1 and len(comps) == 1
    br = [d['pts'] for _, _, d in G.edges(data=True) if d.get('bridge')][0]
    assert len(br) > 3 and np.all(np.abs(br[:, 1] - 5.0) <= 1.0 + 1e-9)     # inside the row of crosses
    cells[2, 1:9] = -1                   # no crosses in between: no bridge, a trim instead
    G = two_pieces()
    nb, comps = outlines.add_bridges(G, 1000.0, 1.0, hide=crossstitch.under_later(grid, '#ff0000', 80.0))
    assert nb == 0 and len(comps) == 2
def test_site_options_are_converter_options():
    # every option the page shows must be accepted by svg2pes.convert()
    import core
    import svg2pes
    opts = svg2pes.default_options()
    assert [o['name'] for o in core.option_schema() if o['name'] not in opts] == []


def test_realistic_preview_draws_thread_on_fabric():
    """realistic.py: a few satin-like stitches become a picture with thread colour on the fabric"""
    import io
    import pyembroidery as pe
    from PIL import Image
    import realistic
    pat = pe.EmbPattern()
    pat.add_thread(pe.EmbThread('#c0392b'))
    for i in range(40):                        # a 10 x 4 mm satin block
        pat.add_stitch_absolute(pe.STITCH, i * 2.5, 0 if i % 2 == 0 else 40)
    pat.add_command(pe.END)
    png = realistic.render_png(pat, size_px=300, fabric='linen')
    img = Image.open(io.BytesIO(png)).convert('RGB')
    assert max(img.size) == 300
    w, h = img.size
    centre = img.getpixel((w // 2, h // 2))
    corner = img.getpixel((3, 3))
    assert centre[0] > centre[1] + 40            # red thread in the middle
    assert abs(corner[0] - corner[2]) < 60 and corner[0] > 150   # linen around it
    assert realistic.fabric_colour('denim') == (0x3e, 0x58, 0x78)


def test_creative_fabrica_pack():
    """--cf-pack: every hoop x format, three 1200x800 pictures, a PDF and the texts; each size fits its hoop"""
    import io
    import zipfile
    from PIL import Image
    import cfpack
    import hooping
    svg = os.path.join(ROOT, 'tests', 'fixtures', 'flower_plain.svg')
    res = cfpack.build(svg, {}, hoops=['4x4', '5x7'], formats=['pes', 'dst'], name='flower', title='Test Flower')
    z = zipfile.ZipFile(io.BytesIO(res['zip']))
    names = set(z.namelist())
    root = 'flower_creative_fabrica/'
    for h in ('4x4', '5x7'):
        for f in ('pes', 'dst'):
            assert f'{root}embroidery_files/flower_{h}.{f}' in names
    for p in ('01_cover', '02_sizes', '03_colours'):
        assert Image.open(io.BytesIO(z.read(f'{root}previews/{p}.jpg'))).size == (1200, 800)
    pdf = z.read(f'{root}flower_sewing_info.pdf')
    assert pdf.startswith(b'%PDF') and pdf.count(b'/Type /Page ') == 2
    listing = z.read(f'{root}listing.txt').decode()
    assert listing.startswith('TITLE\r\nTest Flower') and 'stitches' in listing and 'PES, DST' in listing
    for s in res['sizes']:
        field = hooping.parse_hoop(s['hoop'])
        assert cfpack.fits((s['w_mm'], s['h_mm']), field)
        assert max(s['w_mm'], s['h_mm']) > min(field) - 15 or max(s['w_mm'], s['h_mm']) > max(field) - 15
    assert res['sizes'][0]['stitches'] < res['sizes'][1]['stitches']


def test_sewing_order_keeps_every_colour_block(tmp_path):
    """sewingorder.reorder: the blocks move with their threads, unchanged; back again gives the same file"""
    import io
    import pyembroidery as pe
    import svg2pes
    import sewingorder
    opts = svg2pes.default_options(); opts['mode'] = 'both'
    data = svg2pes.convert(os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg'), **opts)['pes']
    pat = pe.read_pes(io.BytesIO(data)); bl = sewingorder.blocks(pat)
    n = len(pat.threadlist)
    order = [n - 1] + list(range(n - 1))           # the outline first
    new, th, rep = sewingorder.reorder(data, order)
    back = pe.read_pes(io.BytesIO(new))
    assert [b for b in sewingorder.blocks(back)] == [bl[b] for b in order]
    assert th[0]['hex'] == pat.threadlist[n - 1].hex_color()
    assert rep['trims'] == rep['trims_before'] and rep['buried_mm'] > 100   # the outline now lies under the fill
    again, _, rep2 = sewingorder.reorder(new, [order.index(i) for i in range(n)], base=rep['base'])
    assert again == data and rep2['exposed_mm'] == rep2['buried_mm'] == 0
    assert sewingorder.parse_order('#000000', [{'hex': t.hex_color()} for t in pat.threadlist])[0] == n - 1


def test_sale_grid_cleanup():
    """--cross-merge-de, --cross-drop-white, --cross-min-island and --cross-half auto on a small grid"""
    import argparse
    import numpy as np
    import crossstitch
    pal = [(250, 250, 248), (150, 30, 40), (155, 33, 42), (180, 175, 170)]   # white, red, almost red, grey
    g = np.full((8, 8), -1)
    g[1:7, 1:7] = 1
    g[2:4, 2:4] = 2          # almost the same red: merged
    g[5, 5] = 0              # white inside the red: dropped, then the 1-cell hole is filled again
    g[0, 7] = 3              # a single grey cross on the edge: left out
    g[3, 5] = 3              # a single grey cross inside the red: takes the red
    a = argparse.Namespace(cross_drop_white=True, cross_merge_de=12, cross_min_island=4, cross_half='auto')
    out, _ = crossstitch.clean_grid(g, pal, a)
    assert set(np.unique(out).tolist()) == {-1, 1}
    assert (out[1:7, 1:7] == 1).all() and out[0, 7] == -1
    g2 = np.full((4, 4), 1); g2[:2] = 3
    assert crossstitch.half_colours(g2, pal, a) == {3}            # grey: half crosses, red stays full


def test_drop_short_and_qc():
    """pesio.drop_short leaves no stitch shorter than the limit and keeps the ends of a run; qc.measure counts"""
    import pyembroidery as pe
    import pesio
    import qc
    pat = pe.EmbPattern()
    # 0.1 mm units: tie-in 3 mm, 3 mm, then 0.3, 0.3, 3.4, 0.2 in the middle, tie-off 3 mm, 3 mm
    for x in (-60, -30, 0, 30, 33, 36, 70, 72, 102, 132):
        pat.add_stitch_absolute(pe.STITCH, x, 0)
    pat.add_command(pe.TRIM)
    pat.add_stitch_absolute(pe.JUMP, 200, 0)
    pat.add_stitch_absolute(pe.STITCH, 200, 0)
    pat.add_stitch_absolute(pe.STITCH, 203, 0)       # a short tie stitch: not counted
    pat.add_stitch_absolute(pe.STITCH, 233, 0)
    pat.add_command(pe.END)
    m = qc.measure(pat)
    assert m['trims'] == 1 and m['colors'] == 1 and m['short'] == 3
    assert not qc.check(m)                      # up to max_short short stitches are fine
    assert qc.check(m, dict(max_short=2)) == ['3 stitches shorter than 0.8 mm (shortest 0.2; up to 2 are fine)']
    assert qc.check(dict(m, short=11, min_stitch=0.4)) == ['11 stitches shorter than 0.8 mm (shortest 0.4; up to 10 are fine)']
    assert qc.stitches_word(1) == '1 stitch'
    pesio.drop_short(pat, 0.8)
    xs = [s[0] for s in pat.stitches if s[2] == pe.STITCH]
    assert xs[0] == -60 and 132 in xs and xs[-1] == 233
    m = qc.measure(pat)
    assert m['short'] == 0 and m['min_stitch'] >= 0.8 and not qc.check(m)


def test_clean_svg_sketch(tmp_path):
    """sketchprep.clean writes fills / outlines layers in mm; the sketch style converts it within the QC limits"""
    import io
    import pyembroidery as pe
    import handfill
    import qc
    import sketchprep
    import svg2pes
    src = os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg')
    out, rep = sketchprep.clean(src, 95.0, 4, out_path=str(tmp_path / 'clean.svg'))
    groups = handfill.fill_groups(out)
    assert 1 <= len(groups) <= 4 and rep['colours'] <= 4
    res = svg2pes.convert(src, style='sketch')
    m = qc.measure(pe.read_pes(io.BytesIO(res['pes'])))
    assert m['min_stitch'] >= 0.8 and m['stitches'] > 100


def test_cross_runs_have_no_short_stitches_and_one_colour_per_cell():
    """machine cross-stitch for sale: no stitch under 0.5 mm except the jump landing, one thread per
    cross (--shades merge), white crosses that touch bare fabric left out (--cross-background auto)"""
    import io
    import numpy as np
    import pyembroidery as pe
    import svg2pes
    for style_opts in (dict(cross=1.5), dict(cross=2.0)):
        opts = svg2pes.default_options()
        opts.update(mode='cross', shades='merge', colors=4, **style_opts)
        data = svg2pes.convert(os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg'), **opts)['pes']
        st = pe.read_pes(io.BytesIO(data)).stitches
        for a, b in zip(st, st[1:]):
            if (b[2] & pe.COMMAND_MASK) == pe.STITCH and (a[2] & pe.COMMAND_MASK) == pe.STITCH:
                assert np.hypot(b[0] - a[0], b[1] - a[1]) >= 4.99, (a, b)


def test_cross_background_kept_only_when_enclosed():
    import numpy as np
    import crossstitch
    W, R = 0, 1                     # palette: white, red
    cells = np.array([[-1, 0, 0, -1, -1],
                      [-1, 1, 1, 1, -1],
                      [-1, 1, 0, 1, -1],
                      [-1, 1, 1, 1, -1]])
    out = crossstitch.drop_background(cells, [(255, 255, 255), (200, 30, 40)], bg=(254, 253, 251))
    assert out[2, 2] == W           # a white eye inside red stays
    assert (out[0] == -1).all()     # white along the edge of the design is fabric
    assert (out[1:] == cells[1:]).all()


def test_no_short_stitches_and_cross_ties():
    import numpy as np
    import crossstitch
    pts = np.array([(0, 0), (2, 0), (2.3, 0), (2.3, 2), (2.3, 2.2), (0, 2.2)], float)
    keep = crossstitch.no_short_stitches(pts, 0.5)
    q = pts[keep]
    assert keep[0] == 0 and keep[-1] == len(pts) - 1
    assert (np.hypot(*np.diff(q, axis=0).T) >= 0.5).all()
    ties = crossstitch.cross_ties(np.array([(0, 0), (1.06, 1.06)]), True)
    seq = np.array([(0, 0)] + ties + [(1.06, 1.06)])
    assert (np.hypot(*np.diff(seq, axis=0).T) >= 0.5).all()


def test_fabric_dark():
    import common
    assert not common.fabric_dark('light') and common.fabric_dark('dark')
    assert common.fabric_dark('#1e2634') and not common.fabric_dark('#f4efe6')


def test_dark_fabric_makes_dark_outline_cream():
    import common
    assert common.outline_for_fabric('#3b3230', 'dark') == common.CREAM
    assert common.outline_for_fabric('#3b3230', 'light') == '#3b3230'
    assert common.outline_for_fabric('#c03040', 'dark') == '#c03040'     # a colour that shows stays


def test_botanical_threads_families_and_darker_lines():
    """her six rose threads: reds, greens and the neutral taupe are three families; every line takes
    the next darker thread of its family"""
    import numpy as np
    import botanical
    import common
    thr = botanical.parse_threads(botanical.ROSE_THREADS)
    lab = common.rgb_to_lab(np.array(thr, float))
    fam = botanical.families(lab)
    burg, anti, powd, olive, sage, taupe = range(6)
    assert fam[burg] == fam[anti] == fam[powd] and fam[olive] == fam[sage] and len(set(fam)) == 3
    dk = botanical.darker_map(lab)
    assert dk[powd] == anti and dk[anti] == burg and dk[burg] == burg and dk[sage] == olive and dk[taupe] == taupe
    src = common.rgb_to_lab(np.array([(140, 20, 30), (240, 200, 195), (128, 136, 120), (215, 211, 206)], float))
    assert list(botanical.match_threads(src, lab)) == [burg, powd, sage, taupe]


def test_botanical_shape_map_keeps_every_shape_and_the_painting_order():
    """two touching petals of one colour stay two shapes; a later shape covers an earlier one"""
    import numpy as np
    import botanical
    sq = lambda x0, y0, x1, y1: [np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)], float)]  # noqa: E731
    groups = [('#ff0000', sq(0, 0, 10, 10)), ('#ff0000', sq(10, 0, 20, 10)), ('#00ff00', sq(5, 2, 15, 8))]
    obj = botanical.shape_map(groups, 0, 0, 1.0, 20, 10)
    assert obj[1, 2] == 0 and obj[1, 17] == 1 and obj[5, 10] == 2


def test_catmull_rom_passes_through_the_points():
    import numpy as np
    import botanical
    p = np.array([(0, 0), (2, 1), (4, 0), (5, 3)], float)
    q = botanical.catmull_rom(p, 0.05)
    for pt in p:
        assert np.min(np.hypot(*(q - pt).T)) < 1e-6


def test_botanical_style_converts():
    import svg2pes
    res = svg2pes.convert(os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg'), style='botanical-sketch',
                          size=40.0)
    st = res['stats']
    assert res['pes'][:4] == b'#PES' and st['stitches'] > 100 and st['colors'] <= 6


def test_area_fillings_of_other_modes():
    """every decorative filling (areafill.py) can be chosen for an area, in the site list too"""
    import areafill
    import areas
    import svg2pes
    js = open(os.path.join(ROOT, 'web', 'static', 'editor.js'), encoding='utf-8').read()
    for k in areafill.FILLINGS:
        assert k in areas.AREA_STYLES
        assert (f"'{k}':" in js) or (f'  {k}:' in js), k
    assert areas.parse('#66bb6a=trellis;#fdd835=fluffy') == {'#66bb6a': 'trellis', '#fdd835': 'fluffy'}
    svg = os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg')
    for st in ('fluffy', 'trellis', 'lace-net', 'cross'):
        r = svg2pes.convert(svg, mode='outlines', area_style=f'#66bb6a={st};#fdd835={st}')
        blocks = r['stats']['area_blocks']
        assert blocks and all(b['style'] in (st, 'satin') for b in blocks), (st, blocks)
        assert r['stats']['trims'] <= 10, (st, r['stats']['trims'])


def test_batch_files_carry_thread_numbers(tmp_path):
    """the folder batch (cross_batch.py, the .bat files) writes brand thread numbers by default"""
    import shutil
    import pyembroidery as pe
    sys.path.insert(0, os.path.join(ROOT, 'batch'))
    import cross_batch
    svg = str(tmp_path / 'flower.svg')
    shutil.copy(os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg'), svg)
    job = next(cross_batch.jobs(svg, [4], ['4x4'], styles=['cross-sale']))
    tag, err, _ = cross_batch.run(job, ['pes'])
    assert err is None
    pat = pe.read(os.path.join(str(tmp_path), 'flower', 'PES', tag + '.pes'))
    assert all(t.catalog_number and t.brand == 'Madeira' for t in pat.threadlist)
    for b in ('cross_folder', 'sale_folder', 'sketch_folder', 'sketch_mixed_folder'):
        with open(os.path.join(ROOT, 'batch', b + '.bat')) as f:
            assert '--threads %THREADS%' in f.read()


def test_results_viewer_makes_a_creative_fabrica_pack(tmp_path):
    """view_results.py "CF": the variant is converted again in its style, colours and thread brand,
    and the pack's files land in <drawing>/creative_fabrica/<variant>/"""
    import json
    import shutil
    import time
    sys.path.insert(0, os.path.join(ROOT, 'batch'))
    import cross_batch
    import view_results
    svg = str(tmp_path / 'flower.svg')
    shutil.copy(os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg'), svg)
    job = next(cross_batch.jobs(svg, [4], ['4x4'], styles=['cross-sale']))
    tag, err, _ = cross_batch.run(job, ['pes'])
    assert err is None
    store = view_results.Store(str(tmp_path))
    v = store.variant_info('flower', tag)
    assert (v['style'], v['colors'], v['threads']) == ('cross-sale', 4, 'madeira-polyneon')
    jobs = view_results.CFJobs(store)
    jid = jobs.start(dict(design='flower', tag=tag, hoops=['4x4'], formats=['pes', 'dst']))
    for _ in range(600):
        if jobs.status(jid)['state'] not in ('working', 'waiting'):
            break
        time.sleep(0.5)
    st = jobs.status(jid)
    assert st['state'] == 'done', st
    out = os.path.join(str(tmp_path), 'flower', 'creative_fabrica', tag)
    assert sorted(os.listdir(out)) == sorted(st['files']) and any(f.endswith('.zip') for f in st['files'])
    listed = store.listing()['designs'][0]['variants'][0]
    assert listed['cf'] is True
    # deleting the variant leaves its pack alone
    store.delete('flower', tag)
    assert os.path.isdir(out)
    json.dumps(st)
    import pytest
    with pytest.raises(ValueError):
        jobs.start(dict(design='flower', tag=tag, hoops=[], formats=['pes']))


def test_cf_pack_pictures_can_look_like_the_previews():
    """cfpack look='preview' draws plain thread lines on plain fabric (as --preview); the default stays realistic"""
    import cfpack
    import pytest
    assert not cfpack._flat()
    cfpack._look.value = 'preview'
    try:
        assert cfpack._flat() and cfpack._realistic() is None
        assert cfpack._fabric(20, 20).getextrema() == ((243, 243), (240, 240), (234, 234))
        info = dict(w=5.0, h=5.0, blocks=[(0, [(0, 0), (5, 5)])], threads=[dict(rgb=(200, 30, 90))])
        assert cfpack.draw_design(info, 10).mode == 'RGBA'
    finally:
        cfpack._look.value = 'realistic'
    with pytest.raises(ValueError):
        cfpack.build('x.svg', {}, look='photo')


def test_cf_pack_names_madeira_threads_for_a_design_without_brand():
    """a pack for sale always names real threads: --threads design becomes Madeira Polyneon"""
    import cfpack
    seen = []

    def convert(path, **o):
        seen.append(o.get('threads'))
        raise ValueError('stop')
    import pytest
    with pytest.raises(ValueError):
        cfpack.convert_for_hoops('x.svg', dict(threads='design'), ['4x4'], convert)
    assert seen == ['madeira-polyneon']


def test_textured_style():
    """--style textured: stitches along the parts between the lines, the inner lines in darker shades
    of their areas (no black thread), no line round the outside, within the trim budget"""
    import common
    import crewel
    import numpy as np
    import svg2pes
    svg = os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg')
    r = svg2pes.convert(svg, style='textured')
    st = r['stats']
    assert r['pes'][:4] == b'#PES' and st['trims'] <= 10
    lines = [p for p in st['palette'] if p.get('outline')]
    areas = [p for p in st['palette'] if not p.get('outline') and not p.get('base')]
    assert lines and areas
    L = lambda h: common.rgb_to_lab([common.parse_hex(h)])[0][0]
    assert all(L(p['hex']) > 5 for p in lines)          # no black outline thread
    assert min(L(p['hex']) for p in lines) < min(L(p['hex']) for p in areas)
    # in a long part away from its edges the stitches turn to the part's long axis
    cl = np.full((80, 40), -1); cl[5:75, 5:35] = 0
    T = np.zeros(cl.shape + (2,)); T[..., 1] = 1.0                 # field: across the part
    T2 = crewel.part_axes(T, cl, np.zeros(cl.shape, bool), 4)
    assert abs(T2[40, 20, 0]) > 0.9                                # now along it (vertical)
    T3 = crewel.part_axes(np.stack([T[..., 1], T[..., 0]], -1), cl, np.zeros(cl.shape, bool), 4, across=True)
    assert abs(T3[40, 20, 1]) > 0.9                                # across: turned back across it
    # a leaf with a vein down the middle: fishbone, the stitches slant to the vein from both sides
    lines = np.zeros(cl.shape, bool); lines[8:72, 19:21] = True
    T4 = crewel.fishbone_field(T, cl, 4, lines)
    a, b = T4[40, 10], T4[40, 30]
    assert 0.5 < abs(a[0]) < 0.95 and a[1] * b[1] < 0              # slanted, mirrored on the two sides
    # tatami: stitches of one length, neighbouring rows shifted
    F = crewel.Field(T, 4)
    r0 = crewel.tatami_cut(np.array([[0.0, 0.0], [20.0, 0.0]]), F, 3.0, 0.25)
    r1 = crewel.tatami_cut(np.array([[0.0, 0.25], [20.0, 0.25]]), F, 3.0, 0.25)
    assert all(abs(q2[0] - q1[0] - 3.0) < 1e-6 for q1, q2 in zip(r0[1:-2], r0[2:-1]))
    assert abs((r0[1][0] - r1[1][0]) % 3.0 - 0.0) > 0.5
    # machine tatami: ONE direction per part (straight rows), across it; a leaf in two mirrored halves
    lab, T5 = crewel.tatami_parts(cl, np.zeros(cl.shape, bool), 4, fishbone=False)
    assert len(set(np.unique(lab[cl >= 0]).tolist())) == 1
    assert np.allclose(np.abs(T5[cl >= 0, 1]), 1.0)                   # across the long part
    lab, T6 = crewel.tatami_parts(cl, lines, 4)
    a, b = T6[40, 10], T6[40, 30]
    assert lab[40, 10] != lab[40, 30] and 0.5 < abs(a[0]) < 0.95 and a[1] * b[1] < 0
    assert np.allclose(T6[20:60, 8], T6[40, 8]) and np.allclose(T6[20:60, 32], T6[40, 32])


def test_picked_thread_colours_replace_the_automatic_choice():
    """--pick-colors: every colour takes the nearest picked thread; unused picked threads drop out,
    and the automatic k-means is back once the option is empty"""
    import numpy as np
    import handfill
    assert handfill.parse_picked('#FF0000; #00f, #ff0000') == [(255, 0, 0), (0, 0, 255)]
    assert handfill.parse_picked('') is None
    rgbs = [(250, 10, 10), (200, 0, 30), (10, 10, 240), (20, 40, 200), (240, 240, 0)]
    try:
        handfill.configure_from({'pick_colors': '#ff0000,#0000ff,#00ff00'})
        a, pal = handfill.reduce_palette(rgbs, [1] * 5, 2)
        assert [tuple(p) for p in pal] == [(255, 0, 0), (0, 0, 255), (0, 255, 0)]
        assert list(a[:4]) == [0, 0, 1, 1]
        a, pal = handfill.reduce_palette(rgbs[:4], [1] * 4, 9)
        assert [tuple(p) for p in pal] == [(255, 0, 0), (0, 0, 255)]      # green: no area near it
    finally:
        handfill.configure_from({})
    a, pal = handfill.reduce_palette(rgbs, [1] * 5, 2)
    assert len(pal) == 2 and handfill.PICKED is None


def test_cross_rows_cover_every_half_arm_and_end_on_top():
    """--cross-order rows: a row of crosses gets every half-arm legs + 1 times (the first
    cross's left half-arms legs times), "/" before "\\", and stays on the arms"""
    import collections
    import crossstitch as cs
    for turned in (False, True):
        seq = cs.run_sequence(3, 2, 6, 3, turned)
        cnt = collections.Counter()
        last = {}
        for t, (a, b) in enumerate(zip(seq, seq[1:])):
            dx, dy = b[0] - a[0], b[1] - a[1]
            assert abs(dx) == abs(dy) and abs(dx) in (1, 2)
            n = abs(dx)
            for k in range(n):
                p = (a[0] + k * dx // n, a[1] + k * dy // n)
                q = (p[0] + dx // n, p[1] + dy // n)
                cnt[tuple(sorted([p, q]))] += 1
                centre = p if p[0] % 2 else q
                last[centre] = '/' if dx * dy < 0 else '\\'
        assert len(cnt) == 5 * 4
        assert sorted(collections.Counter(cnt.values()).items()) == [(3, 2), (4, 18)]
        assert set(last.values()) == {'\\'}


def test_legend_has_every_stitch():
    """the stitch legend (legend.py) shows every line style, black-area fill and area stitch:
    a new stitch must get a legend entry"""
    import legend
    import styles
    import fills
    import areas
    ids = {e['id'] for e in legend.entries()}
    assert len(ids) == len(legend.entries())
    assert {'line-' + s for s in styles.LINE_STYLES} <= ids
    assert {'fill-' + s for s in fills.FILL_MODES if s not in ('none', 'auto')} <= ids
    assert {'area-' + s for s in areas.AREA_STYLES} <= ids
    groups = {g for g, _, _ in legend.GROUPS}
    assert all(e['group'] in groups and e['shape'] in legend.SHAPES for e in legend.entries())


def test_legend_page_sews_samples(tmp_path, monkeypatch):
    import legend
    few = [e for e in legend.entries() if e['id'] in ('line-chain', 'fill-tatami', 'area-trellis')]
    monkeypatch.setattr(legend, 'entries', lambda: few)
    items = legend.write(str(tmp_path), size_px=120)
    assert [i['id'] for i in items] == [e['id'] for e in few]
    page = (tmp_path / 'legend.html').read_text(encoding='utf-8')
    for i in items:
        assert (tmp_path / i['img']).is_file() and i['img'] in page


def test_hoopings_on_the_site_with_a_base_layer():
    """the site's 'base' option (layer under hand stitches) must not clash with the file name
    hooping.convert / tiles.convert take as their second argument"""
    import core
    for key in ('hoopings', 'tiles'):
        o = core.clean_options({key: True, 'size': 150, 'mode': 'handfill', 'base': 'light', 'name': 'flw'})
        assert o.get('base') == 'light'
        r = core.convert(os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg'), o)
        assert len(r['hoopings']['parts']) > 1 and r['hoopings']['parts'][0]['file'].startswith('flw_')


def test_results_viewer_shows_colours_and_trims_and_makes_several_packs(tmp_path):
    """view_results.py: every card gets the PES numbers (colours, trims as qc.py counts them, stitches,
    size), and ticked variants each get their own Creative Fabrica pack, CF_PARALLEL at a time"""
    import shutil
    import time
    sys.path.insert(0, os.path.join(ROOT, 'batch'))
    import cross_batch
    import qc
    import view_results
    svg = str(tmp_path / 'flower.svg')
    shutil.copy(os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg'), svg)
    tags = []
    for job in cross_batch.jobs(svg, [4], ['4x4'], styles=['cross-sale', 'cross-small']):
        tag, err, _ = cross_batch.run(job, ['pes'])
        assert err is None
        tags.append(tag)
    store = view_results.Store(str(tmp_path))
    st = store.stats('flower')
    assert sorted(st) == sorted(tags)
    for tag in tags:
        pes = os.path.join(str(tmp_path), 'flower', 'PES', tag + '.pes')
        m = qc.measure(pes)
        assert (st[tag]['trims'], st[tag]['blocks'], st[tag]['stitches']) == (m['trims'], m['colors'], m['stitches'])
        assert 1 <= st[tag]['colors'] <= st[tag]['blocks'] and st[tag]['w_mm'] > 0
    assert store.listing()['max_trims'] == 10
    jobs = view_results.CFJobs(store, parallel=1)
    ids = [jobs.start(dict(design='flower', tag=t, hoops=['4x4'], formats=['pes'], name='flower_' + t[7:])) for t in tags]
    assert jobs.status(ids[1])['state'] in ('waiting', 'working')
    for _ in range(600):
        if all(jobs.status(i)['state'] not in ('working', 'waiting') for i in ids):
            break
        assert sum(jobs.status(i)['state'] == 'working' for i in ids) <= 1
        time.sleep(0.2)
    for i, t in zip(ids, tags):
        s = jobs.status(i)
        assert s['state'] == 'done', s
        assert any(f.startswith('flower_' + t[7:]) for f in s['files'])
    assert all(v['cf'] for v in store.listing()['designs'][0]['variants'])


def test_parts_groups_every_petal_and_keeps_the_picture(tmp_path):
    """parts.py: one group per closed area of the line art, every colour patch kept"""
    import xml.etree.ElementTree as ET
    import parts
    for name, n in (('flower_plain.svg', 10), ('flower_layers.svg', 10)):
        out = str(tmp_path / name)
        notes = parts.regroup(os.path.join(ROOT, 'tests', 'fixtures', name), out)
        root = ET.parse(out).getroot()
        groups = [g for g in root.iter('{http://www.w3.org/2000/svg}g') if (g.get('id') or '').startswith('part-')]
        assert len(groups) == n, notes
        pink = [g for g in groups if any(p.get('fill') == '#f06292' for p in g)]
        assert len(pink) == 6                       # six petals, each its own part
        assert all(len({p.get('fill') for p in g}) == 1 for g in pink)
    ids = {g.get('id') for g in root.iter('{http://www.w3.org/2000/svg}g')}
    assert 'outlines' in ids and 'background' in ids


def test_site_groups_an_svg_into_parts():
    """web/core.group_parts (the site's "Group into parts" button) answers the regrouped SVG"""
    import core
    j = core.group_parts(os.path.join(ROOT, 'tests', 'fixtures', 'flower_plain.svg'))
    assert j['parts'] == 10 and '<g id="part-01"' in j['svg'] and j['notes']
    for name in ('app.js', 'worker.js', 'index.html', 'editor.js'):
        js = open(os.path.join(ROOT, 'web', 'static', name), encoding='utf-8').read()
        assert 'part' in js
    assert "'parts'" in open(os.path.join(ROOT, 'web', 'static', 'worker.js'), encoding='utf-8').read()


def test_cleanup_joins_specks_and_slivers_and_moves_colours_to_threads(tmp_path):
    """cleanup.py: a speck island disappears into its neighbour, a sliver takes its neighbour's
    colour, a strip between black lines stays, colours become Madeira threads; core.clean_svg too"""
    import xml.etree.ElementTree as ET
    import cleanup
    import core
    src = tmp_path / 'in.svg'
    src.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        '<path fill="#e03030" d="M0,0 H60 V60 H0 Z M30,30 V31 H31 V30 Z"/>'     # red with a hole for the speck
        '<path fill="#3050e0" d="M30,30 H31 V31 H30 Z"/>'                         # speck: 1x1 units = ~0.9 mm2
        '<path fill="#d04848" d="M60,0 H60.6 V60 H60 Z"/>'                        # sliver 0.6 units wide
        '<path fill="#30e050" d="M60.6,0 H100 V60 H60.6 Z"/>'
        '<path fill="#000000" d="M0,70 H100 V72 H0 Z"/>'                          # black line
        '<path fill="#f8f0d0" d="M0,72 H100 V72.6 H0 Z"/>'                        # strip between lines
        '<path fill="#000000" d="M0,72.6 H100 V75 H0 Z"/>'
        '<path fill="#e03030" d="M0,75 H100 V100 H0 Z"/>'
        '</svg>')
    out = tmp_path / 'out.svg'
    notes = cleanup.cleanup(str(src), str(out), size_mm=95)
    root = ET.parse(out).getroot()
    paths = list(root.iter('{http://www.w3.org/2000/svg}path'))
    fills = {p.get('fill') for p in paths}
    blue = threads_hex('#3050e0')
    assert blue not in fills and '#3050e0' not in fills, notes         # the speck is gone
    assert any(n.startswith('1 sliver') for n in notes), notes          # the sliver joined
    assert threads_hex('#f8f0d0') in fills                              # the strip between lines stays
    assert '#000000' in fills                                           # the line art keeps its colour
    assert all(p.get('data-thread', '').startswith('Madeira') for p in paths if p.get('fill') != '#000000')
    j = core.clean_svg(str(src), {'size': 95})
    assert '<svg' in j['svg'] and j['notes']


def threads_hex(h):
    import common
    import threads
    return common.hex_color(threads.nearest('madeira-polyneon', common.parse_hex(h))[2])

def test_cf_set_pack_holds_several_variants_and_viewer_lights_good_files(tmp_path):
    """view_results.py: ticked variants go into ONE Creative Fabrica pack (cfpack.build_set), every
    variant in every hoop and format; cards say which files look good (qc limits, at most 10 trims)"""
    import json
    import shutil
    import time
    import zipfile
    sys.path.insert(0, os.path.join(ROOT, 'batch'))
    import cross_batch
    import view_results
    svg = str(tmp_path / 'flower.svg')
    shutil.copy(os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg'), svg)
    tags = []
    for job in cross_batch.jobs(svg, [4], ['4x4', '5x7'], styles=['cross-sale', 'cross-big']):
        tag, err, _ = cross_batch.run(job, ['pes'])
        assert err is None
        tags.append(tag)
    store = view_results.Store(str(tmp_path))
    st = store.stats('flower')
    for t in tags:
        assert st[t]['good'] == (not st[t]['why']) and st[t]['jumps'] >= st[t]['loose_jumps']
    bad = dict(st[tags[0]], trims=11, loose_jumps=0)
    assert view_results.verdict(bad, '4x4') == ['11 trims (most 10)']
    assert view_results.verdict(dict(bad, trims=0, short=1, min_stitch=0.5), '4x4') == []
    assert view_results.verdict(dict(bad, trims=0, short=12, min_stitch=0.5), '4x4') == \
        ['12 stitches shorter than 0.8 mm (most 10)']
    assert view_results.good_limits('5x7')['stitches'] > view_results.good_limits('4x4')['stitches']
    jobs = view_results.CFJobs(store)
    jid = jobs.start(dict(design='flower', tags=tags, hoops=['4x4', '5x7'], formats=['pes', 'dst'], name='flower'))
    for _ in range(900):
        if jobs.status(jid)['state'] not in ('working', 'waiting'):
            break
        time.sleep(0.3)
    s = jobs.status(jid)
    assert s['state'] == 'done', s
    out = os.path.join(str(tmp_path), 'flower', 'creative_fabrica', 'flower')
    with open(os.path.join(out, 'pack.json')) as f:
        pack = json.load(f)
    assert [v['key'] for v in pack['contents']] == ['cross-sale_4col', 'cross-big_4col']   # 5x7 twins in once
    with zipfile.ZipFile(os.path.join(out, 'flower_creative_fabrica.zip')) as z:
        emb = sorted(n.rsplit('/', 1)[1] for n in z.namelist() if '/embroidery_files/' in n)
        pics = [n for n in z.namelist() if '/previews/' in n]
    assert len(emb) == 2 * 2 * 2 and 'flower_cross-big_4col_4x4.pes' in emb and 'flower_cross-sale_4col_5x7.dst' in emb
    assert any(p.endswith('01_cover.jpg') for p in pics) and len(pics) == 1 + 2 * 2 + 1
    assert all(v['cf'] for v in store.listing()['designs'][0]['variants'])


def _picture_on_background(tmp_path, bg):
    """a full-bleed picture: the background layer is one rect, the colours are cut out on top,
    a dark silhouette (the background colour) shows in the middle"""
    ink = 'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"'
    p = tmp_path / f'bg_{bg[1:]}.svg'
    p.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" {ink} viewBox="0 0 100 120">'
        f'<g id="background" inkscape:groupmode="layer"><rect width="100" height="120" fill="{bg}"/></g>'
        '<g id="fills" inkscape:groupmode="layer">'
        '<path d="M0,0 H100 V60 H0 Z M35,20 H65 V60 H35 Z" fill="#eca546" fill-rule="evenodd"/>'
        '<path d="M0,60 H35 V120 H0 Z" fill="#db474d"/><path d="M65,60 H100 V120 H65 Z" fill="#89545e"/>'
        '</g></svg>', encoding='utf-8')
    return str(p)


def test_coloured_background_of_a_full_picture_is_sewn(tmp_path):
    """a traced picture without an outlines layer had its dark silhouette in the background
    layer: it was never sewn (cross-stitch also dropped it as the fabric colour)"""
    import handfill
    import svg2pes
    dark = _picture_on_background(tmp_path, '#2e0613')
    assert handfill.background_sewn(dark)
    assert handfill.fill_groups(dark)[0][0] == (46, 6, 19)
    res = svg2pes.convert(dark, mode='cross', colors=6)
    assert '#2e0613' in [h.lower() for h in res['palette']]
    # white or cream paper stays the fabric
    for paper in ('#ffffff', '#f6ecdd'):
        f = _picture_on_background(tmp_path, paper)
        assert not handfill.background_sewn(f)
        assert len(handfill.fill_groups(f)) == 3


def test_picture_input_reuses_a_newer_svg(tmp_path):
    """a PNG input is traced to <name>_lineart.svg; a traced SVG newer than the picture is used again"""
    import picture
    png = tmp_path / 'flower.png'
    png.write_bytes(b'png')
    svg = tmp_path / 'flower_lineart.svg'
    svg.write_text('<svg/>')
    os.utime(png, (1, 1))
    assert picture.is_picture(str(png)) and picture.is_picture('A.JPG') and not picture.is_picture('a.svg')
    assert picture.to_svg(str(png)) == str(svg)
    assert svg.read_text() == '<svg/>'


def test_picture_is_made_ready_for_the_size_it_is_sewn_at(tmp_path, monkeypatch):
    """the traced drawing is kept as it is; the converter gets the one lineart made ready for the hoop or the size"""
    import types
    import picture
    asked = []

    def vectorize(image, style, **opts):
        asked.append((style, opts))
        return types.SimpleNamespace(svg='<?xml version="1.0"?><svg viewBox="0 0 9 9"><g id="fills"/></svg>')

    def embroidery(svg, hoop):
        asked.append(hoop)
        return svg.replace('<g', f'<g data-hoop="{hoop}"')
    monkeypatch.setitem(sys.modules, 'lineart', types.SimpleNamespace(vectorize=vectorize, embroidery=embroidery,
                                                                       line_colour=lambda svg: '#85807b'))
    picture.for_field.cache_clear()
    png = tmp_path / 'flower.png'
    png.write_bytes(b'png')

    def run(**kw):
        args = types.SimpleNamespace(**{**dict(input=str(png), size=95.0, fit_hoop=None, outline_color='#000000'), **kw})
        picture.cli_input(args)
        assert args.outline_color == kw.get('outline_color', '#85807b')
        return os.path.basename(args.input), open(args.input, encoding='utf-8').read()
    name, svg = run(fit_hoop='5x7')
    assert name == 'flower_lineart_130x180.svg' and 'data-hoop="130x180"' in svg and not picture.is_traced(svg)
    assert asked == [('detailed', {}), '130x180']
    assert run(outline_color='#112233')[0] == 'flower_lineart_100x100.svg'
    assert run()[0] == 'flower_lineart_100x100.svg'             # 95 mm and 2.5 mm on every side
    for plain in (run(as_drawn=True), run(cf_pack=['4x4'])):
        assert plain[0] == 'flower_lineart.svg' and picture.is_traced(plain[1])
    assert asked == [('detailed', {}), '130x180', '100x100']    # traced once
    assert [picture.picture_ext(b) for b in (b'\x89PNG\r\n\x1a\n..', b'\xff\xd8\xff\xe0', b'RIFF1234WEBPVP8 ', b'RIFF1234WAVE', b'<svg')] \
        == ['.png', '.jpg', '.webp', None, None]


def _lines_svg(tmp_path):
    """two threads: a zigzag and an arc in red, a far line in black that a red one crosses"""
    f = tmp_path / 'lines.svg'
    zig = 'M' + 'L'.join(f'{10 + i} {10 + 15 * (i % 2)}' for i in range(20))
    f.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="95mm" height="95mm" viewBox="0 0 95 95" data-sew="lines">'
                 f'<g fill="none" stroke="#c02020" stroke-width="0.4"><path d="{zig}"/><path d="M8 10C2 10 2 24 8 24"/><path d="M95 95L85 95"/></g>'
                 '<g fill="none" stroke="#000000" stroke-width="0.4"><path d="M0 0L40 0"/></g></svg>', encoding='utf-8')
    return str(f)


def test_stitch_lines_are_sewn_as_drawn(tmp_path):
    """data-sew="lines" (sketch embroidery): needle points on the lines, corners kept, whatever the mode; near lines without a trim"""
    import numpy as np
    import pytest
    import strokes
    import svg2pes
    f = _lines_svg(tmp_path)
    plain = tmp_path / 'plain.svg'
    plain.write_text('<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0H9V9Z"/></svg>', encoding='utf-8')
    assert strokes.is_lines(f) and not strokes.is_lines(str(plain))
    a, b = svg2pes.convert(f, mode='cross'), svg2pes.convert(f)
    assert a['pes'] == b['pes'] and a['palette'] == ['#c02020', '#000000'] and a['stats']['trims'] == 1      # to the far corner only
    pts = np.array([p[:2] for p in a['stitch_pts']]) - 1.0                # 1 mm of fabric round the drawing
    for i in range(20):
        assert np.hypot(*(pts - (10 + i, 10 + 15 * (i % 2))).T).min() < 0.31
    arc = [strokes.needle_points(p * 25.4 / 96) for _, p in strokes.read(f)][1]
    assert np.hypot(*np.diff(arc, axis=0).T).max() < 2.0      # shorter stitches in a bend
    with pytest.raises(SystemExit):
        svg2pes.convert(f, hoopings=True)
    from web import core
    seen = core.inspect(f)
    assert seen['aspect'] == 1.0 and 'sewn as drawn' in seen['notes'][0]
    half = svg2pes.convert(f, size=47.5)
    assert abs(max(half['stats']['bbox_mm']) - 47.5) < 0.5


def test_sketch_lines_from_a_picture(tmp_path, monkeypatch):
    import types
    import picture
    asked = []
    text = open(_lines_svg(tmp_path), encoding='utf-8').read()
    monkeypatch.setitem(sys.modules, 'lineart', types.SimpleNamespace(sketch=lambda im, hoop, n: asked.append((hoop, n)) or text))
    monkeypatch.setattr(sys, 'argv', ['svg2pes.py'])
    args = types.SimpleNamespace(input=str(tmp_path / 'cat.png'), size=95.0, fit_hoop='5x7', sketch_lines=True, colors=4)
    picture.cli_input(args)
    assert os.path.basename(args.input) == 'cat_sketch_130x180.svg' and asked == [('130x180', None)]
    monkeypatch.setattr(sys, 'argv', ['svg2pes.py', '--colors=4'])
    args.input, args.fit_hoop = str(tmp_path / 'cat.png'), None
    picture.cli_input(args)
    assert asked[1] == ('100x100', 4)


def test_picture_options_are_command_line_only():
    import core
    import svg2pes
    assert not {'upscayl', 'trace_colors', 'retrace', 'as_drawn'} & set(svg2pes.default_options())
    assert not {'upscayl', 'trace_colors', 'retrace', 'as_drawn'} & {o['name'] for o in core.option_schema()}

# ---------------------------------------------------------------- lettering (text in a font)
def test_font_list_is_up_to_date_and_every_font_reads():
    """fonts/fonts.json (the site's font list) matches lettering.FONTS; every font has a licence"""
    import json
    import lettering
    listed = json.load(open(os.path.join(lettering.FONT_DIR, 'fonts.json'), encoding='utf-8'))
    assert listed == json.loads(json.dumps(lettering.font_list()))
    for fid, (file, *_r) in lettering.FONTS.items():
        assert os.path.exists(os.path.join(lettering.FONT_DIR, file)), fid
        lic = 'OFL_' + os.path.splitext(file)[0].split('-')[0].split('[')[0].lower() + '.txt'
        assert os.path.exists(os.path.join(lettering.FONT_DIR, lic)), lic


def test_text_becomes_letter_shapes_in_both_layers():
    import re
    import lettering
    svg, notes = lettering.text_svg('Ab\nc', font='montserrat', weight=700, colour='#aa2233')
    assert notes == [] and 'data-svg2pes="lettering"' in svg
    fills = re.search(r'id="fills"[^>]*>(.*?)</g>', svg).group(1)
    outl = re.search(r'id="outlines"[^>]*>(.*?)</g>', svg).group(1)
    assert fills == outl and fills.count('<path') == 3 and 'fill="#aa2233"' in svg
    # kerning pairs are read (AV closer than A then V apart)
    kern = lettering._kerning(lettering._open('montserrat'))
    assert kern('A', 'V') < 0


def test_letters_the_font_lacks_are_named():
    import pytest
    import lettering
    svg, notes = lettering.text_svg('Hi ж', font='allura')
    assert notes and 'ж' in notes[0]
    with pytest.raises(lettering.LetteringError):
        lettering.text_svg('жжж', font='allura')
    with pytest.raises(lettering.LetteringError):
        lettering.text_svg('   ', font='allura')


def test_text_converts_with_the_lettering_styles(tmp_path):
    import presets
    import svg2pes
    import lettering
    p = tmp_path / 'love.svg'
    lettering.write_svg(str(p), 'Love', font='pacifico')
    for sid in ('text-satin', 'text-line'):
        st = svg2pes.convert(str(p), **presets.options(sid))['stats']
        assert st['stitches'] > 100 and st['trims'] <= 10, sid

def test_patch_any_design():
    """--patch: background first, the design, the border last; the whole patch has --size"""
    import io
    import pyembroidery as pe
    import svg2pes
    path = os.path.join(os.path.dirname(__file__), 'fixtures', 'flower_layers.svg')
    for shape in ('outline', 'circle'):
        res = svg2pes.convert(path, patch=True, patch_shape=shape, size=60)
        p = res['stats']['patch']
        assert max(p['size_mm']) <= 60.3
        pat = pe.read_pes(io.BytesIO(res['pes']))
        assert pat.threadlist[0].hex_color().lower() == p['background']
        assert pat.threadlist[-1].hex_color().lower() == p['border'].lower()
        assert len(res['thread_idx']) == len(res['stitch_pts'])
        assert max(res['thread_idx']) < len(res['palette'])


def test_batch_makes_dark_fabric_files(tmp_path):
    """the folder bats make every design for light and dark fabric: the dark files end in
    _dark_<hoop>, the results viewer reads the fabric back from the name"""
    import shutil
    sys.path.insert(0, os.path.join(ROOT, 'batch'))
    import cross_batch
    import view_results
    svg = str(tmp_path / 'flower.svg')
    shutil.copy(os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg'), svg)
    todo = list(cross_batch.jobs(svg, [4], ['4x4'], styles=['cross-sale'], fabrics=['light', 'dark']))
    assert [j[2] for j in todo] == ['flower_cross-sale_4col_4x4', 'flower_cross-sale_4col_dark_4x4']
    for job in todo:
        tag, err, _ = cross_batch.run(job, ['pes'])
        assert err is None, err
        assert os.path.exists(os.path.join(str(tmp_path), 'flower', 'PES', tag + '.pes'))
    store = view_results.Store(str(tmp_path))
    vs = {v['tag']: v for v in store.listing()['designs'][0]['variants']}
    assert vs['flower_cross-sale_4col_dark_4x4']['fabric'] == 'dark'
    assert vs['flower_cross-sale_4col_dark_4x4']['hoop'] == '4x4'
    assert vs['flower_cross-sale_4col_4x4']['fabric'] == ''
    assert store.variant_info('flower', 'flower_cross-sale_4col_dark_4x4')['fabric'] == 'dark'
    assert cross_batch.check_fabric('1F2A44') == '#1f2a44' and cross_batch.fabric_tag('#1f2a44') == '_fab1f2a44'
    for b in ('cross_folder', 'sale_folder', 'sketch_folder', 'sketch_mixed_folder'):
        with open(os.path.join(ROOT, 'batch', b + '.bat')) as f:
            t = f.read()
        assert 'set "FABRIC=light dark"' in t and '--fabric %FABRIC%' in t


def test_qc_cross_grid_off_grid_and_two_colour_cells():
    """qc.cross_grid finds the cross size and one grid for all colours: a cross shifted by 0.5 mm is off
    the grid, a cell with whole crosses of two threads is a two-colour cell; travel along the arms is not"""
    import pyembroidery as pe
    import qc

    def cross(pat, cx, cy, s=16):      # 0.1 mm units, one cross: "/" then "\\", 2 passes each
        h = s // 2
        a, b, c, d = (cx - h, cy + h), (cx + h, cy - h), (cx - h, cy - h), (cx + h, cy + h)
        for p in (a, b, a, b, c, d, c, d):
            pat.add_stitch_absolute(pe.STITCH, *p)

    def design(shift=0, second=False):
        pat = pe.EmbPattern()
        for i in range(12):
            for j in range(3):
                cross(pat, i * 16, j * 16)
        pat.add_command(pe.TRIM)
        pat.add_command(pe.COLOR_CHANGE)
        for i in range(12):
            cross(pat, i * 16 + shift, 64)
        if second:                           # the same cells again in another thread
            for i in range(12):
                cross(pat, i * 16, 0)
        pat.add_command(pe.END)
        return qc.measure(pat)
    m = design()
    assert m['cross_mm'] == 1.6 and m['off_grid'] == 0 and m['two_colour'] == 0 and m['crosses'] == 48
    assert not [b for b in qc.check(m) if 'grid' in b or 'two colours' in b]
    m = design(shift=5)
    assert m['off_grid'] > 0.15 and any('off the grid' in b for b in qc.check(m))
    m = design(second=True)
    assert m['two_colour'] > 0.2 and any('two colours' in b for b in qc.check(m))
    assert qc.check(dict(m, width=120.0, height=50.0), hoop='4x4')[0].startswith('120 x 50 mm does not fit')


def test_design_names_in_files_and_buyer_zip():
    """our file names give a clean design name; it goes into the DST label (16 characters) and the PES;
    cfpack.design_zip holds every format, the colour chart PDF and the preview with clean names"""
    import io
    import zipfile
    import pyembroidery as pe
    import cfpack
    import pesio
    import svg2pes
    assert pesio.design_name('rose27_006_romeo_balcony_v02_seed_20330217_cross-small_12col_4x4') == '006 Romeo Balcony'
    assert pesio.design_name('flower_dark_5x7.pes') == 'Flower'
    assert cfpack.file_stem('006 Romeo Balcony', '4x4') == '006_Romeo_Balcony_4x4'
    res = svg2pes.convert(os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg'), style='cross-small',
                          threads='brother')
    assert all(t['brand'].startswith('Brother') and t['number'] for t in res['stats']['threads'])
    data = cfpack.design_zip(res['pes'], 'Romeo Balcony Rose', '4x4', ['pes', 'dst'])
    z = zipfile.ZipFile(io.BytesIO(data))
    assert sorted(z.namelist()) == ['Romeo_Balcony_Rose_4x4.dst', 'Romeo_Balcony_Rose_4x4.pes',
                                    'Romeo_Balcony_Rose_4x4_colour_chart.pdf', 'Romeo_Balcony_Rose_4x4_preview.png']
    dst = z.read('Romeo_Balcony_Rose_4x4.dst')
    assert dst.startswith(b'LA:Romeo Balcony R') and dst[19:20] == b'\r'      # 16 characters, then the next field
    assert pe.read_pes(io.BytesIO(z.read('Romeo_Balcony_Rose_4x4.pes'))).extras['name'] == 'Romeo Balcony Rose'
    assert z.read('Romeo_Balcony_Rose_4x4_colour_chart.pdf').startswith(b'%PDF')


def test_cross_colour_cleanup_keeps_thin_lines():
    """rare colours take their neighbour; a lone speck goes; a short piece of a thin line in another
    shade takes the line's colour instead of leaving a gap; readability is in the stats"""
    import numpy as np
    import crossstitch
    pal = [(60, 60, 60), (90, 90, 90), (200, 30, 40)]
    g = np.full((12, 12), -1)
    g[:, 5] = 0                  # a stem, one cross wide
    g[5:7, 5] = 1                # two crosses of it in another grey
    g[0, 0] = 2                  # a lone red speck, far from everything
    out = crossstitch.clean_islands(g, 4)
    assert (out[:, 5] == 0).all() and out[0, 0] == -1
    g = np.full((6, 6), 0)
    g[2, 2] = 2                  # one red cross in the grey: fewer than 15 crosses, takes the grey
    out = crossstitch.rare_colours(g, pal, 15)
    assert (out == 0).all()
    import svg2pes
    st = svg2pes.convert(os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg'), style='cross-small')['stats']
    assert 0.5 < st['readability'] <= 1.0


def test_patch_centred_in_picture():
    """the page draws the hoop round the middle of the picture: the patch must sit there"""
    import numpy as np
    import svg2pes
    path = os.path.join(os.path.dirname(__file__), 'fixtures', 'flower_layers.svg')
    res = svg2pes.convert(path, patch=True, size=60)
    ppmm = res.get('ppmm') or 20.0
    img = res['rgb'] if 'rgb' in res else res['mask']
    pts = np.array([(x, y) for x, y, k in res['stitch_pts'] if k not in ('jump', 'stop')])
    mid = (pts.min(0) + pts.max(0)) / 2
    assert np.allclose(mid, (img.shape[1] / ppmm / 2, img.shape[0] / ppmm / 2), atol=0.3)


def test_patch_fabric_and_back():
    """--patch-base fabric: placement, stop, tack-down; --patch-back: a stop before the border"""
    import io
    import pyembroidery as pe
    import svg2pes
    path = os.path.join(os.path.dirname(__file__), 'fixtures', 'flower_layers.svg')
    res = svg2pes.convert(path, patch=True, patch_base='fabric', patch_back=True, patch_color='#cfe3f0', size=60)
    p = res['stats']['patch']
    assert p['base'] == 'fabric' and p['back'] and p['outline']
    pat = pe.read_pes(io.BytesIO(res['pes']))
    names = [t.description for t in pat.threadlist]
    assert names[0] == 'Patch fabric placement' and names[1] == 'Patch fabric tack-down'
    assert names[-1].startswith('Patch border')
    assert res['stats']['stops'] == 3
    hooped = svg2pes.convert(path, patch=True, patch_base='hooped', size=60)
    assert hooped['stats']['patch']['background'] is None


def test_mode_table_and_option_combinations():
    """svg2pes.MODES names every --mode with its module; one-hooping modes refuse --hoopings / --tiles"""
    import svg2pes
    ap = svg2pes.build_parser()
    modes = next(a.choices for a in ap._actions if a.dest == 'mode')
    assert list(svg2pes.MODES) == list(modes)
    for m, v in svg2pes.MODES.items():
        mod = svg2pes.mode_module(m)
        assert (mod is None) == (v['module'] is None) and (mod is None or hasattr(mod, 'run_cli')), m
    svg = os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg')

    def refused(*extra):
        try:
            svg2pes.check_combination(svg2pes.parse_args([svg] + list(extra)))
        except SystemExit as e:
            return str(e)
        return None
    assert refused('--mode', 'both', '--hoopings') is None
    assert refused('--mode', 'lace', '--tiles') == 'lace mode is sewn in one hooping: leave out --tiles'
    assert refused('--mode', 'jacobean', '--hoopings').startswith('a la Jacobean is sewn in one hooping')
    assert refused('--hoopings', '--tiles').startswith('choose one')
    assert refused('--patch', '--tiles').startswith('a patch is sewn in one hooping')


def test_line_weights_three_tiers():
    """--line-weights: a long typical line is medium, a short stroke thin, a wide stroke heavy"""
    import networkx as nx
    import numpy as np
    import outlines
    ppmm = 10
    mask = np.zeros((300, 300), bool)
    mask[50:53, 20:280] = True          # long main line, 0.3 mm
    mask[100:103, 20:50] = True         # short separate stroke, 3 mm
    mask[150:157, 20:120] = True        # wide shadow stroke, 0.7 mm
    G = nx.MultiGraph()
    for y, x0, x1 in ((5.15, 2.0, 28.0), (10.15, 2.0, 5.0), (15.35, 2.0, 12.0)):
        p = np.array([[x, y] for x in np.linspace(x0, x1, 20)])
        G.add_edge(tuple(p[0]), tuple(p[-1]), pts=p)
    outlines.assign_weights(G, mask, ppmm)
    got = {round(float(d['pts'][0][1]), 2): d['lw'] for _, _, d in G.edges(data=True)}
    assert got == {5.15: 'medium', 10.15: 'thin', 15.35: 'heavy'}


def test_batch_overwrite_skips_designs_already_made(tmp_path):
    """the folder batch finds designs made by an earlier run (also ones the viewer moved to
    _deleted) and, with --overwrite no, makes only the missing ones"""
    import shutil
    import subprocess
    sys.path.insert(0, os.path.join(ROOT, 'batch'))
    import cross_batch
    svg = str(tmp_path / 'flower.svg')
    shutil.copy(os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg'), svg)
    a, b = list(cross_batch.jobs(svg, [4], ['4x4', '5x7'], styles=['cross-sale']))
    assert not cross_batch.already_made(a, ['pes'])
    tag, err, _ = cross_batch.run(a, ['pes'])
    assert err is None and cross_batch.already_made(a, ['pes']) and not cross_batch.already_made(b, ['pes'])
    assert not cross_batch.already_made(a, ['pes', 'dst'])
    deleted = tmp_path / 'flower' / '_deleted' / 'PES'
    deleted.mkdir(parents=True)
    shutil.move(str(tmp_path / 'flower' / 'PES' / (tag + '.pes')), str(deleted))
    assert cross_batch.already_made(a, ['pes'])
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'batch', 'cross_batch.py'), str(tmp_path),
                        '--styles', 'cross-sale', '--colors', '4', '--hoops', '4x4', '--formats', 'pes',
                        '--overwrite', 'no'], capture_output=True, text=True)
    assert r.returncode == 0 and 'Nothing to make' in r.stdout
    assert not (tmp_path / 'flower' / 'PES' / (tag + '.pes')).exists()


def test_batch_6x8_hoop_and_bad_hoop_names():
    """6x8 is a known hoop (150 x 200 mm field), not a 6 x 8 mm field (every design of a 6x8 batch failed);
    a hoop the converter cannot use stops the batch before it starts"""
    import pytest
    import hooping
    import qc
    sys.path.insert(0, os.path.join(ROOT, 'batch'))
    import cross_batch
    import view_results
    assert hooping.parse_hoop('6x8') == qc.hoop_field('6x8') == (150.0, 200.0)
    assert set(qc.HOOPS) == set(hooping.HOOPS) and all(qc.HOOPS[h] == hooping.HOOPS[h] for h in qc.HOOPS)
    assert [cross_batch.check_hoop(h) for h in ('6x8', '5X7', 'auto', '150x200mm')] == ['6x8', '5x7', 'auto', '150x200']
    for bad in ('7x9', '6x', 'big'):
        with pytest.raises(SystemExit):
            cross_batch.check_hoop(bad)
    assert view_results.good_limits('100x100')['stitches'] < view_results.good_limits('6x8')['stitches'] < 50000
    assert [qc.stitch_limit(13000, h) for h in (None, '4x4', '5x7', '6x8')] == [13000, 13000, 30400, 39000]
    m = dict(stitches=20000, colors=5, trims=3, min_stitch=1.0, short=0, width=140, height=190)
    assert qc.check(m, hoop='6x8') == [] and any('stitches' in b for b in qc.check(dict(m, width=90, height=90), hoop='4x4'))


def test_batch_out_of_memory_runs_again_one_at_a_time(tmp_path, monkeypatch, capsys):
    """16 big-hoop conversions at once ran out of memory: --jobs 0 fits the free memory, and a design that
    still runs out of memory is made again at the end, alone"""
    import shutil
    sys.path.insert(0, os.path.join(ROOT, 'batch'))
    import cross_batch
    assert cross_batch.default_jobs(['4x4'], cores=16, free=None) >= 1
    assert cross_batch.default_jobs(['4x4', '5x7', '6x8'], cores=16, free=24000) < 16
    assert cross_batch.default_jobs(['4x4'], cores=4, free=64000) == 4
    assert cross_batch.default_jobs(['6x8'], cores=8, free=500) == 1
    shutil.copy(os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg'), tmp_path / 'a.svg')
    calls = []

    def fake_run(job, formats, check=False, limits=None, brand=None):
        calls.append(job[2])
        if job[5] == '6x8' and calls.count(job[2]) == 1:
            return job[2], ['numpy._core._exceptions._ArrayMemoryError: Unable to allocate 2.00 MiB'], None
        return job[2], None, None
    monkeypatch.setattr(cross_batch, 'run', fake_run)
    monkeypatch.setattr(sys, 'argv', ['cross_batch.py', str(tmp_path), '--sale', '--styles', 'sketch-tatami',
                                      '--hoops', '4x4', '6x8', '--jobs', '2', '--no-qc', '--overwrite', 'yes'])
    try:
        cross_batch.main()
    except SystemExit as e:
        assert not e.code
    out = capsys.readouterr().out
    assert 'one at a time' in out and '[again 1/1] a_sketch-tatami_5col_6x8' in out
    assert '0 failed' in out and calls.count('a_sketch-tatami_5col_6x8') == 2


def test_sketch_mixed_crosshatches_big_areas_only():
    """--crosshatch-area (style sketch-mixed): a wide piece of one colour is big (its colour is then
    cross-hatched everywhere), a small piece and a long thin one are not"""
    import numpy as np
    import handfill
    import presets
    ppmm = 4
    m = np.zeros((400, 400), bool)
    m[20:220, 20:220] = True          # 50 x 50 mm block
    m[300:320, 20:60] = True          # 5 x 10 mm petal
    m[350:362, 20:380] = True         # 3 x 90 mm vine
    big = handfill.big_pieces(m, 300.0, 5.0, ppmm)
    assert big[100, 100] and not big[310, 30] and not big[355, 200]
    assert presets.BY_ID['sketch-mixed']['options']['crosshatch_area'] > 0
    svg = os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg')
    import svg2pes
    plain = svg2pes.convert(svg, mode='handfill', hand_style='hatch', colors=3, base='light', size=60)
    mixed = svg2pes.convert(svg, mode='handfill', hand_style='hatch', colors=3, base='light', size=60,
                            crosshatch_area=0.5)
    assert mixed['stats']['crosshatch_pieces'] >= 1
    assert mixed['stats']['crosshatch_mm2'] > 0 and 'crosshatch_pieces' not in plain['stats']
    crosses = svg2pes.convert(svg, mode='handfill', hand_style='hatch', colors=3, base='light', size=60,
                              crosshatch_area=0.5, crosshatch_cross=1.5)
    assert crosses['stats']['crosshatch_pieces'] >= 1 and crosses['pes'] != mixed['pes']


def test_strokes_in_the_outlines_layer(tmp_path):
    """a line given as centre line + width covers what the same line covers as a thin filled shape,
    also where it meets a filled shape drawn the other way round"""
    import numpy as np
    import raster
    head = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><g id="outlines">'
    spot = '<path fill="#000000" d="M60,40 L60,60 L80,60 L80,40 Z"/>'         # anticlockwise on the screen
    line = ('<g transform="scale(2)" fill="none" stroke="#000000" stroke-width="2"><path d="M10 25H35"/></g>',
            '<path fill="#000000" d="M20,48 L70,48 L70,52 L20,52 Z"/><path d="M20,48 a2,2 0 0 0 0,4 Z"/>')
    ink = []
    for i, s in enumerate(line):
        f = tmp_path / f'{i}.svg'
        f.write_text(head + (spot if i == 0 else spot.replace('M60,40 L60,60 L80,60 L80,40', 'M60,40 L80,40 L80,60 L60,60')) + s + '</g></svg>')
        polys, _ = raster.outline_polygons(str(f), 'outlines')
        ink.append(raster.fill_nonzero(polys, 0, 0, 10, 1000, 1000))
    assert ink[0].sum() > 0 and (ink[0] != ink[1]).sum() < 0.01 * ink[1].sum()


def test_a_curved_stroke_is_not_closed(tmp_path):
    """an open arc stays an arc: the area between its ends holds no ink"""
    import raster
    f = tmp_path / 'arc.svg'
    f.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><g id="outlines">'
                 '<path style="fill:none;stroke:#000000;stroke-width:2" d="M10,50 C10,0 90,0 90,50"/></g></svg>')
    polys, _ = raster.outline_polygons(str(f), 'outlines')
    ink = raster.fill_nonzero(polys, 0, 0, 10, 1000, 1000)
    assert ink[500 - 3, 100] and not ink[400, 500] and not ink[500 - 3, 500]
