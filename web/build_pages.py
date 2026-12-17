"""
Build the server-less version of the site for GitHub Pages.

    python web/build_pages.py [out_dir]        (default: _site)

The page is the same web/static/index.html; it runs the converter in the
browser with Pyodide (web/static/worker.js), so the Python sources are copied
next to it and config.js switches the page to the browser backend.
options.json (the form) is generated here so the form appears before Python
has finished loading in the browser.
"""
import datetime
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_URL = 'https://github.com/ElenaKu/svg2pes/'
SITE_URL = 'https://elenaku.github.io/svg2pes/'
# Google Search Console: paste the content="..." value of its HTML-tag verification here
GOOGLE_SITE_VERIFICATION = ''
# Visitor stats with GoatCounter (free, no cookies, no consent banner): the code is the
# first part of your GoatCounter address, e.g. 'svg2pes' for https://svg2pes.goatcounter.com.
# A GOATCOUNTER_CODE repository variable (Settings -> Secrets and variables -> Actions ->
# Variables) overrides it without a code change; set the variable to 'off' (or this to '')
# to turn the stats off.
GOATCOUNTER_CODE = 'svg2pes'


def python_sources():
    """the converter's Python files the browser loads: every module of this repository that
    svg2pes.py or web/core.py imports, directly or through another module (found by reading
    their import statements, so a new module never has to be added to a list by hand)"""
    import ast
    seen, todo = [], ['svg2pes.py', 'web/core.py']
    while todo:
        rel = todo.pop(0)
        if rel in seen:
            continue
        seen.append(rel)
        with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
            tree = ast.parse(f.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                names = [node.module]
            else:
                continue
            for name in names:
                cand = name.split('.')[0] + '.py'
                if os.path.exists(os.path.join(ROOT, cand)):
                    todo.append(cand)
    return sorted(seen, key=lambda r: (r.startswith('web/'), r))


SOURCES = python_sources()


def write_seo_files(out):
    """sitemap.xml for search engines (submit it in Google Search Console).
    robots.txt is only read at the domain root, so a project site cannot set one."""
    today = datetime.date.today().isoformat()
    with open(os.path.join(out, 'sitemap.xml'), 'w', encoding='utf-8') as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n'
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                '  <url><loc>%s</loc><lastmod>%s</lastmod></url>\n'
                '  <url><loc>%slegend.html</loc><lastmod>%s</lastmod></url>\n'
                '</urlset>\n' % (SITE_URL, today, SITE_URL, today))


def build_commit():
    """Full hash of the commit being built: GITHUB_SHA in Actions, else local git."""
    sha = os.environ.get('GITHUB_SHA', '')
    if not sha:
        try:
            sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
        except (OSError, subprocess.CalledProcessError):
            sha = ''
    return sha


def main(out):
    out = os.path.abspath(out)
    if os.path.isdir(out):
        shutil.rmtree(out)
    static = os.path.join(out, 'static')
    os.makedirs(static)
    with open(os.path.join(ROOT, 'web/static/index.html'), encoding='utf-8') as f:
        html = f.read()
    if GOOGLE_SITE_VERIFICATION:
        tag = '<meta name="google-site-verification" content="%s">\n' % GOOGLE_SITE_VERIFICATION
        html = html.replace('<title>', tag + '<title>', 1)
    code = os.environ.get('GOATCOUNTER_CODE', '').strip() or GOATCOUNTER_CODE
    if code and code.lower() != 'off':
        tag = ('<script data-goatcounter="https://%s.goatcounter.com/count" async '
               'src="https://gc.zgo.at/count.js"></script>\n' % code)
        html = html.replace('</head>', tag + '</head>', 1)
    sha = build_commit()
    if sha:
        # faint short commit hash in the header corner, to check which version is live
        stamp = '<a class="build" href="%scommit/%s" title="Built from commit %s">%s</a>' % (
            REPO_URL, sha, sha, sha[:7])
        html = html.replace('<!--BUILD-->', stamp, 1)
        # a new build must not run with an old page script from the browser cache
        html = html.replace('src="static/app.js"', 'src="static/app.js?v=%s"' % sha[:12], 1)
        html = html.replace('href="static/look.css"', 'href="static/look.css?v=%s"' % sha[:12], 1)
        html = html.replace('src="static/look.js"', 'src="static/look.js?v=%s"' % sha[:12], 1)
    with open(os.path.join(out, 'index.html'), 'w', encoding='utf-8') as f:
        f.write(html)
    shutil.copy(os.path.join(ROOT, 'web/static/og.png'), static)
    # Google Search Console ownership file, must be served at the site root
    shutil.copy(os.path.join(ROOT, 'web/static/google2935bab37ff3248f.html'), out)
    write_seo_files(out)
    shutil.copy(os.path.join(ROOT, 'web/static/worker.js'), static)
    shutil.copy(os.path.join(ROOT, 'web/static/editor.js'), static)
    shutil.copy(os.path.join(ROOT, 'web/static/realistic.js'), static)
    shutil.copy(os.path.join(ROOT, 'web/static/app.js'), static)
    shutil.copy(os.path.join(ROOT, 'web/static/look.js'), static)
    shutil.copy(os.path.join(ROOT, 'web/static/look.css'), static)
    with open(os.path.join(static, 'config.js'), 'w') as f:
        f.write("window.SVG2PES = { backend: 'browser', py: 'py/', static: 'static/' };\n")
    for src in SOURCES:
        dst = os.path.join(out, 'py', src)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy(os.path.join(ROOT, src), dst)
    with open(os.path.join(out, 'py', 'sources.json'), 'w') as f:
        json.dump(SOURCES, f)               # the list worker.js loads
    sys.path.insert(0, os.path.join(ROOT, 'web'))
    import core
    with open(os.path.join(static, 'options.json'), 'w', encoding='utf-8') as f:
        json.dump(core.options_payload(), f, ensure_ascii=False)
    write_fonts(out)
    write_samples(static)
    write_legend(out)
    open(os.path.join(out, '.nojekyll'), 'w').close()
    print('built', out)


def write_fonts(out):
    """the lettering fonts (fonts/, with their licences) and fonts.json, the list the page's
    text panel shows; the page loads a font file only when it is chosen"""
    import lettering
    dst = os.path.join(out, 'fonts')
    os.makedirs(dst, exist_ok=True)
    for name in os.listdir(lettering.FONT_DIR):
        if name.lower().endswith(('.ttf', '.otf', '.txt', '.md')):
            shutil.copy(os.path.join(lettering.FONT_DIR, name), dst)
    lettering.write_list(os.path.join(dst, 'fonts.json'))


# "Choose a look" samples: the test flower sewn in each look, made at every build so the
# pictures always match the current stitching. Only looks that give a good file in one click.
SAMPLE_SVG = os.path.join(ROOT, 'tests', 'fixtures', 'flower_layers.svg')
SAMPLE_TEXT = 'Ab'          # the text styles: this word in the default font


def write_samples(static):
    """a picture of every drawing style (presets.py) on the test flower, shown on the style buttons;
    samples.json maps style id -> picture"""
    import subprocess
    import tempfile
    from concurrent.futures import ThreadPoolExecutor
    from PIL import Image
    import presets
    folder = os.path.join(static, 'samples')
    os.makedirs(folder, exist_ok=True)
    made = {}
    with tempfile.TemporaryDirectory() as tmp:
        def one(sid):
            pes, png = os.path.join(tmp, sid + '.pes'), os.path.join(tmp, sid + '.png')
            src = [SAMPLE_SVG, pes] if presets.BY_ID[sid]['kind'] == 'svg' else ['--text', SAMPLE_TEXT, pes]
            r = subprocess.run([sys.executable, os.path.join(ROOT, 'svg2pes.py')] + src +
                               ['--preview', png, '--size', '80', '--style', sid], capture_output=True, text=True)
            if not os.path.exists(png):          # crewel and Jacobean name their preview after the PES
                png = os.path.splitext(pes)[0] + '_preview.png'
            if r.returncode or not os.path.exists(png):
                print('sample failed:', sid, (r.stderr.strip().splitlines() or [''])[-1])
                return
            im = Image.open(png).convert('RGB')
            w, h = im.size
            if w > 1.6 * h:                      # the outline mode preview: embroidery left, route right
                im = im.crop((0, 0, w // 2, h))
                w, h = im.size                   # without its frame and title line
                im = im.crop((int(w * .04), int(h * .06), int(w * .96), int(h * .97)))
            im.thumbnail((240, 240))
            im.save(os.path.join(folder, sid + '.jpg'), quality=85)
            made[sid] = 'samples/%s.jpg' % sid
        ids = [s['id'] for s in presets.STYLES if s['kind'] in ('svg', 'text')]
        with ThreadPoolExecutor(os.cpu_count() or 2) as ex:
            list(ex.map(one, ids))
    with open(os.path.join(static, 'samples.json'), 'w', encoding='utf-8') as f:
        json.dump(made, f)


def write_legend(out):
    """the stitch legend page (legend.py): out/legend.html with a sewn sample of every stitch"""
    sys.path.insert(0, ROOT)
    import legend
    items = legend.write(out)
    print('legend: %d of %d stitches' % (len(items), len(legend.entries())))


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, '_site'))
