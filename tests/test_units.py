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
    import crossstitch
    assert crossstitch.parse_region('') is None
    assert crossstitch.parse_region('1,2,10,20') is not None
    assert crossstitch.parse_erase('') == ([], {})


def test_formats_export_a_pes():
    import io
    import pyembroidery as pe
    import svg2pes
    pat = pe.EmbPattern()
    pat.add_thread({'color': 0x112233})
    for x, y in ((0, 0), (20, 0), (20, 20), (0, 20)):
        pat.add_stitch_absolute(pe.STITCH, x, y)
    pat.end()
    buf = io.BytesIO()
    svg2pes.write_pes(pat, buf)
    for fmt in svg2pes.FORMATS:
        assert svg2pes.export(buf.getvalue(), fmt)
