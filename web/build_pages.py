"""
Build the server-less version of the site for GitHub Pages.

    python web/build_pages.py [out_dir]        (default: _site)

The page is the same web/static/index.html; it runs the converter in the
browser with Pyodide (web/static/worker.js), so the Python sources are copied
next to it and config.js switches the page to the browser backend.
options.json (the form) is generated here so the form appears before Python
has finished loading in the browser.
"""
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCES = ['svg2pes.py', 'fills.py', 'styles.py', 'handfill.py', 'crossstitch.py', 'crewel.py', 'layers.py', 'web/core.py']


def main(out):
    out = os.path.abspath(out)
    if os.path.isdir(out):
        shutil.rmtree(out)
    static = os.path.join(out, 'static')
    os.makedirs(static)
    shutil.copy(os.path.join(ROOT, 'web/static/index.html'), out)
    shutil.copy(os.path.join(ROOT, 'web/static/worker.js'), static)
    with open(os.path.join(static, 'config.js'), 'w') as f:
        f.write("window.SVG2PES = { backend: 'browser', py: 'py/', static: 'static/' };\n")
    for src in SOURCES:
        dst = os.path.join(out, 'py', src)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy(os.path.join(ROOT, src), dst)
    sys.path.insert(0, os.path.join(ROOT, 'web'))
    import core
    with open(os.path.join(static, 'options.json'), 'w', encoding='utf-8') as f:
        json.dump({'options': core.option_schema()}, f, ensure_ascii=False)
    open(os.path.join(out, '.nojekyll'), 'w').close()
    print('built', out)


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, '_site'))
