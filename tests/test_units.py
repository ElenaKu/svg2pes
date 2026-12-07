"""Fast checks that need no long conversion: python -m pytest tests"""
import ast
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, 'web')]


def _local_imports(path):
    tree = ast.parse(open(path, encoding='utf-8').read())
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name.split('.')[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names.add(node.module.split('.')[0])
    return {n for n in names if os.path.exists(os.path.join(ROOT, n + '.py'))}


def test_site_loads_every_module_the_converter_imports():
    """the browser version fetches a fixed list of files; a missing one breaks the site"""
    import build_pages
    listed = {os.path.splitext(os.path.basename(s))[0] for s in build_pages.SOURCES}
    seen, todo = set(), ['svg2pes', 'core']
    while todo:
        m = todo.pop()
        if m in seen:
            continue
        seen.add(m)
        path = os.path.join(ROOT, 'web', 'core.py') if m == 'core' else os.path.join(ROOT, m + '.py')
        todo += sorted(_local_imports(path))
    assert seen <= listed, f'missing in SOURCES: {sorted(seen - listed)}'


def test_worker_and_build_list_the_same_sources():
    import build_pages
    js = open(os.path.join(ROOT, 'web', 'static', 'worker.js'), encoding='utf-8').read()
    m = re.search(r'const SOURCES = \[([^\]]*)\]', js)
    if m:                                    # the worker may also read the list from a file
        listed = re.findall(r"'([^']+)'", m.group(1))
        assert listed == list(build_pages.SOURCES)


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
