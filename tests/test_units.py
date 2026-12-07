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
        out = tmp_path / f'o{seed}.dst'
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
