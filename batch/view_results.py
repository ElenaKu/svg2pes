"""view_results.py - look through the results of cross_folder.bat in the browser and delete
the variants you do not like (used by view_results.bat).

    py batch/view_results.py FOLDER [--port 8765]

FOLDER is the folder with the SVG files that cross_folder.bat was run on. For every SVG
the page shows its result folder (drawing/preview/*.png) as a grid of previews, with
filters by style, number of colours and hoop. Deleting a variant moves its files from
every format folder (PES, DST, JEF, ... and preview) into drawing/_deleted/, so nothing is
lost: "Undo" puts the last deleted variant back, and you can empty _deleted by hand.

Only this computer can open the page (it listens on 127.0.0.1). Close the window to stop.
"""
import argparse
import json
import os
import re
import secrets
import shutil
import socket
import sys
import threading
import time
import urllib.parse
import webbrowser
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DELETED = '_deleted'
QC_PLACES = ('ready', 'review')
STYLE_NAMES = {'cross': 'Cross-stitch', 'cross-big': 'Big crosses', 'cross-small': 'Small crosses',
               'cross-outline': 'With outline', 'cross-lines': 'Lines of crosses',
               'cross-sale': 'For sale', 'cross-sale-outline': 'For sale, outline', 'cross-sale-half': 'For sale, half crosses', 'sketch': 'Sketch', 'sketch-tatami': 'Sketch, soft tatami', 'sketch-crosshatch': 'Sketch, cross-hatching',
               'botanical-sketch': 'Botanical sketch'}
TAG_RE = re.compile(r'^(?P<name>.+)_(?P<style>cross(?:-[a-z]+)*|sketch(?:-[a-z]+)*|botanical-sketch)(?:_(?P<colors>\d+)col)?(?:_(?P<shades>blend|nearest))?_(?P<hoop>\d+x\d+)$')


class Store:
    def __init__(self, root):
        self.root = os.path.abspath(root)
        self.undo = []          # [(design, [(from, to), ...])]
        self.lock = threading.Lock()
        self.id = secrets.token_hex(8)   # tells this server from an older one left on the same port

    def design_dir(self, design):
        if not design or design in ('.', '..') or '/' in design or '\\' in design or design.startswith(DELETED):
            raise ValueError('bad design name')
        d = os.path.join(self.root, design)
        if not os.path.isdir(os.path.join(d, 'preview')):
            raise ValueError('no such design')
        return d

    @staticmethod
    def check_tag(tag):
        if not tag or '/' in tag or '\\' in tag or tag.startswith('.'):
            raise ValueError('bad variant name')
        return tag

    def listing(self):
        designs = []
        for entry in sorted(os.listdir(self.root), key=str.lower):
            prev = os.path.join(self.root, entry, 'preview')
            if entry.startswith(DELETED) or not os.path.isdir(prev):
                continue
            variants = []
            for f in sorted(os.listdir(prev), key=str.lower):
                stem, ext = os.path.splitext(f)
                if ext.lower() != '.png':
                    continue
                m = TAG_RE.match(stem)
                variants.append(dict(tag=stem,
                                     style=m.group('style') if m else '',
                                     colors=int(m.group('colors')) if m and m.group('colors') else None,
                                     shades=(m.group('shades') or '') if m else '',
                                     hoop=m.group('hoop') if m else ''))
            svg = entry + '.svg'
            deleted = os.path.join(self.root, entry, DELETED, 'preview')
            designs.append(dict(name=entry, variants=variants,
                                svg=svg if os.path.exists(os.path.join(self.root, svg)) else None,
                                deleted=len(os.listdir(deleted)) if os.path.isdir(deleted) else 0))
        return dict(root=self.root, designs=designs, styles=STYLE_NAMES, can_undo=bool(self.undo), id=self.id)

    def files_of(self, d, tag):
        """every file of the variant: <format folder>/<tag>.<ext>, also in ready/<format folder>
        and review/<format folder> (a batch with the quality check, cross_batch.py --sale)"""
        out = []
        for sub in os.listdir(d):
            p = os.path.join(d, sub)
            if sub == DELETED or not os.path.isdir(p):
                continue
            if sub in QC_PLACES:
                for fmt in os.listdir(p):
                    q = os.path.join(p, fmt)
                    if os.path.isdir(q):
                        out += [(os.path.join(sub, fmt), f) for f in os.listdir(q) if os.path.splitext(f)[0] == tag]
                continue
            for f in os.listdir(p):
                if os.path.splitext(f)[0] == tag:
                    out.append((sub, f))
        return out

    def delete(self, design, tag):
        with self.lock:
            d = self.design_dir(design)
            tag = self.check_tag(tag)
            moves = []
            for sub, f in self.files_of(d, tag):
                dst_dir = os.path.join(d, DELETED, sub)
                os.makedirs(dst_dir, exist_ok=True)
                src, dst = os.path.join(d, sub, f), os.path.join(dst_dir, f)
                if os.path.exists(dst):
                    os.remove(dst)
                shutil.move(src, dst)
                moves.append((src, dst))
            if not moves:
                raise ValueError('nothing to delete')
            self.undo.append((design, moves))
            return len(moves)

    def undo_last(self):
        with self.lock:
            if not self.undo:
                raise ValueError('nothing to undo')
            design, moves = self.undo.pop()
            for src, dst in moves:
                if os.path.exists(dst):
                    shutil.move(dst, src)
            return design, os.path.splitext(os.path.basename(moves[0][0]))[0]


PAGE = r'''<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>svg2pes results</title>
<style>
:root { --bg:#f6f4f1; --card:#fff; --ink:#2b2824; --mute:#7a736b; --line:#e3ded7; --acc:#b0413e; }
* { box-sizing:border-box; }
body { margin:0; font:14px/1.4 system-ui, "Segoe UI", sans-serif; background:var(--bg); color:var(--ink); display:flex; height:100vh; }
#side { width:260px; flex:none; border-right:1px solid var(--line); overflow:auto; background:#fbfaf8; }
#side h1 { font-size:15px; margin:14px 14px 4px; }
#side .root { color:var(--mute); font-size:12px; margin:0 14px 10px; word-break:break-all; }
#side input { margin:0 14px 8px; width:calc(100% - 28px); padding:6px 8px; border:1px solid var(--line); border-radius:6px; }
.d { padding:7px 14px; cursor:pointer; display:flex; justify-content:space-between; gap:8px; border-left:3px solid transparent; }
.d:hover { background:#f0ece6; }
.d.on { background:#ece6dd; border-left-color:var(--acc); font-weight:600; }
.d span { color:var(--mute); font-weight:400; font-size:12px; flex:none; }
.d .nm { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
#main { flex:1; overflow:auto; padding:0 18px 40px; }
#bar { position:sticky; top:0; background:var(--bg); padding:12px 0 10px; z-index:2; border-bottom:1px solid var(--line); margin-bottom:14px; }
#bar h2 { margin:0 0 8px; font-size:17px; display:flex; align-items:center; gap:12px; }
#bar h2 img { height:44px; background:#fff; border:1px solid var(--line); border-radius:4px; }
.row { display:flex; flex-wrap:wrap; gap:6px 14px; align-items:center; margin-top:4px; }
.grp { display:flex; gap:4px; align-items:center; flex-wrap:wrap; }
.grp b { font-weight:600; color:var(--mute); font-size:12px; margin-right:2px; }
.chip { border:1px solid var(--line); background:#fff; border-radius:14px; padding:3px 10px; cursor:pointer; font-size:12.5px; user-select:none; }
.chip.on { background:var(--ink); color:#fff; border-color:var(--ink); }
button { font:inherit; border:1px solid var(--line); background:#fff; border-radius:6px; padding:5px 10px; cursor:pointer; }
button:disabled { opacity:.45; cursor:default; }
#grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(var(--w, 240px), 1fr)); gap:14px; }
.card { background:var(--card); border:1px solid var(--line); border-radius:8px; overflow:hidden; position:relative; }
.card img { width:100%; aspect-ratio:1; object-fit:contain; display:block; background:#fff; cursor:zoom-in; }
.card .lab { padding:6px 9px; font-size:12.5px; display:flex; justify-content:space-between; gap:6px; border-top:1px solid var(--line); }
.card .lab span { color:var(--mute); }
.card .del { position:absolute; top:6px; right:6px; background:rgba(255,255,255,.92); color:var(--acc); border-color:#e6c9c8; font-weight:700; padding:2px 9px; }
.card .del:hover { background:var(--acc); color:#fff; }
.empty { color:var(--mute); padding:40px 0; }
#lb { position:fixed; inset:0; background:rgba(20,18,16,.88); display:none; align-items:center; justify-content:center; z-index:9; flex-direction:column; gap:10px; }
#lb.on { display:flex; }
#lb img { max-width:92vw; max-height:82vh; background:#fff; border-radius:6px; }
#lb .cap { color:#fff; font-size:14px; }
#lb .btns { display:flex; gap:8px; }
#lb .btns button.d2 { color:#fff; background:var(--acc); border-color:var(--acc); }
#toast { position:fixed; bottom:18px; left:50%; transform:translateX(-50%); background:var(--ink); color:#fff; padding:8px 14px; border-radius:8px; display:none; z-index:10; }
</style></head><body>
<div id="side"><h1>Results</h1><div class="root" id="root"></div>
<input id="q" placeholder="Find a drawing"><div id="list"></div></div>
<div id="main"><div id="bar"></div><div id="grid"></div></div>
<div id="lb"><img id="lbimg" alt=""><div class="cap" id="lbcap"></div>
<div class="btns"><button id="lbprev">&larr; Previous</button><button class="d2" id="lbdel">Delete (Del)</button>
<button id="lbnext">Next &rarr;</button><button id="lbclose">Close (Esc)</button></div></div>
<div id="toast"></div>
<script>
let data = null, cur = null, shown = [], lbi = -1;
const F = { style: new Set(), colors: new Set(), shades: new Set(), hoop: new Set() };
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const img = (d, t) => '/img/' + encodeURIComponent(d) + '/' + encodeURIComponent(t) + '.png';

async function load(keep) {
  data = await (await fetch('/api/list')).json();
  $('root').textContent = data.root;
  if (!keep || !data.designs.find(d => d.name === cur)) cur = data.designs.length ? data.designs[0].name : null;
  side(); show();
}
function side() {
  const q = $('q').value.toLowerCase();
  $('list').innerHTML = data.designs.filter(d => d.name.toLowerCase().includes(q)).map(d =>
    `<div class="d${d.name === cur ? ' on' : ''}" data-n="${esc(d.name)}"><span class="nm" title="${esc(d.name)}">${esc(d.name)}</span><span>${d.variants.length}</span></div>`).join('')
    || '<div class="d">Nothing found</div>';
}
function design() { return data.designs.find(d => d.name === cur); }
function chips(key, values, label) {
  return `<div class="grp"><b>${label}</b>` + values.map(v =>
    `<span class="chip${F[key].has(String(v)) ? ' on' : ''}" data-k="${key}" data-v="${esc(v)}">${esc(label === 'Style' ? (data.styles[v] || v) : v)}</span>`).join('') + '</div>';
}
function show() {
  const d = design();
  if (!d) { $('bar').innerHTML = '<h2>No results here</h2>'; $('grid').innerHTML =
    '<div class="empty">Run view_results.bat in the folder where you ran cross_folder.bat or sketch_folder.bat.</div>'; return; }
  const uniq = k => [...new Set(d.variants.map(v => v[k]).filter(v => v !== null && v !== ''))].sort((a, b) => a > b ? 1 : -1);
  shown = d.variants.filter(v => (!F.style.size || F.style.has(v.style)) &&
    (!F.colors.size || F.colors.has(String(v.colors)) || v.colors === null) &&
    (!F.shades.size || F.shades.has(v.shades) || !v.shades) && (!F.hoop.size || F.hoop.has(v.hoop)));
  $('bar').innerHTML = `<h2>${d.svg ? `<img src="/svg/${encodeURIComponent(d.svg)}" alt="">` : ''}${esc(d.name)}
    <span style="font-weight:400;color:var(--mute);font-size:13px">${shown.length} of ${d.variants.length} shown${d.deleted ? ', ' + d.deleted + ' deleted' : ''}</span></h2>
    <div class="row">${chips('style', uniq('style'), 'Style')}${chips('colors', uniq('colors'), 'Colours')}${chips('shades', uniq('shades'), 'Lost colours')}${chips('hoop', uniq('hoop'), 'Hoop')}
    <div class="grp"><b>Size</b><input type="range" id="sz" min="140" max="520" value="${parseInt(getComputedStyle($('grid')).getPropertyValue('--w')) || 240}"></div>
    <button id="undo"${data.can_undo ? '' : ' disabled'}>Undo delete</button></div>`;
  $('grid').innerHTML = shown.map((v, i) => `<div class="card"><img loading="lazy" src="${img(d.name, v.tag)}" data-i="${i}" alt="">
    <button class="del" data-t="${esc(v.tag)}" title="Delete this variant in every format">&times;</button>
    <div class="lab">${esc(data.styles[v.style] || v.style || v.tag)}<span>${v.colors ? v.colors + ' col · ' : ''}${v.shades ? esc(v.shades) + ' · ' : ''}${esc(v.hoop)}</span></div></div>`).join('')
    || '<div class="empty">No variants match the filters.</div>';
}
function toast(t) { const e = $('toast'); e.textContent = t; e.style.display = 'block'; clearTimeout(e._t); e._t = setTimeout(() => e.style.display = 'none', 2500); }
async function post(url, body) {
  const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  const j = await r.json(); if (!r.ok) throw new Error(j.error || r.statusText); return j;
}
async function del(tag) {
  try { const j = await post('/api/delete', { design: cur, tag }); toast(`Deleted ${tag} (${j.files} files moved to _deleted)`); }
  catch (e) { toast('Error: ' + e.message); }
  await load(true);
}
function lbShow(i) {
  if (!shown.length) { lbClose(); return; }
  lbi = Math.max(0, Math.min(i, shown.length - 1)); const v = shown[lbi];
  $('lbimg').src = img(cur, v.tag); $('lbcap').textContent = `${lbi + 1} / ${shown.length}   ${v.tag}`; $('lb').classList.add('on');
}
function lbClose() { $('lb').classList.remove('on'); lbi = -1; }

$('list').onclick = e => { const n = e.target.closest('.d'); if (n && n.dataset.n) { cur = n.dataset.n; side(); show(); $('main').scrollTop = 0; } };
$('q').oninput = side;
$('bar').onclick = async e => {
  const c = e.target.closest('.chip');
  if (c) { const s = F[c.dataset.k]; s.has(c.dataset.v) ? s.delete(c.dataset.v) : s.add(c.dataset.v); show(); }
  if (e.target.id === 'undo') { try { const j = await post('/api/undo'); toast('Restored ' + j.tag); cur = j.design; } catch (er) { toast('Error: ' + er.message); } load(true); }
};
$('bar').oninput = e => { if (e.target.id === 'sz') $('grid').style.setProperty('--w', e.target.value + 'px'); };
$('grid').onclick = e => {
  const b = e.target.closest('.del'); if (b) return del(b.dataset.t);
  const i = e.target.closest('img'); if (i) lbShow(+i.dataset.i);
};
$('lbprev').onclick = () => lbShow(lbi - 1); $('lbnext').onclick = () => lbShow(lbi + 1); $('lbclose').onclick = lbClose;
$('lbdel').onclick = async () => { const i = lbi; await del(shown[i].tag); lbShow(i); };
$('lb').onclick = e => { if (e.target.id === 'lb') lbClose(); };
document.onkeydown = async e => {
  if (lbi < 0) return;
  if (e.key === 'Escape') lbClose();
  else if (e.key === 'ArrowRight') lbShow(lbi + 1);
  else if (e.key === 'ArrowLeft') lbShow(lbi - 1);
  else if (e.key === 'Delete') { const i = lbi; await del(shown[i].tag); lbShow(i); }
};
load();
</script></body></html>
'''


def make_handler(store):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body, ctype):
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def json(self, obj, code=200):
            self.send(code, json.dumps(obj).encode('utf-8'), 'application/json; charset=utf-8')

        def do_GET(self):
            path = urllib.parse.unquote(urllib.parse.urlparse(self.path).path)
            try:
                if path == '/':
                    return self.send(200, PAGE.encode('utf-8'), 'text/html; charset=utf-8')
                if path == '/api/id':
                    return self.json({'id': store.id, 'root': store.root})
                if path == '/api/list':
                    return self.json(store.listing())
                if path.startswith('/img/'):
                    design, _, tag = path[5:].partition('/')
                    f = os.path.join(store.design_dir(design), 'preview', store.check_tag(tag))
                    if not f.lower().endswith('.png'):
                        raise ValueError('not a preview')
                    with open(f, 'rb') as fh:
                        return self.send(200, fh.read(), 'image/png')
                if path.startswith('/svg/'):
                    name = path[5:]
                    if '/' in name or '\\' in name or not name.lower().endswith('.svg'):
                        raise ValueError('bad name')
                    with open(os.path.join(store.root, name), 'rb') as fh:
                        return self.send(200, fh.read(), 'image/svg+xml')
                self.json({'error': 'not found'}, 404)
            except (ValueError, OSError) as e:
                self.json({'error': str(e)}, 404)

        def do_POST(self):
            # the page is the only client: refuse requests sent from other sites
            origin = self.headers.get('Origin')
            if origin and urllib.parse.urlparse(origin).netloc != self.headers.get('Host'):
                return self.json({'error': 'forbidden'}, 403)
            n = int(self.headers.get('Content-Length') or 0)
            try:
                body = json.loads(self.rfile.read(n) or b'{}')
                if self.path == '/api/delete':
                    return self.json({'files': store.delete(body.get('design', ''), body.get('tag', ''))})
                if self.path == '/api/undo':
                    design, tag = store.undo_last()
                    return self.json({'design': design, 'tag': tag})
                self.json({'error': 'not found'}, 404)
            except (ValueError, OSError) as e:
                self.json({'error': str(e)}, 400)
    return H


class Server(ThreadingHTTPServer):
    # http.server turns SO_REUSEADDR on. On Windows that lets a second server bind a port an
    # older one still listens on, and the browser keeps talking to the old one (showing the
    # old folder). Ask for the port exclusively instead, so a busy port is skipped.
    allow_reuse_address = os.name != 'nt'

    def server_bind(self):
        if os.name == 'nt' and hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def answers_as(url, store):
    """True when the server at url is this one (not an older one sharing the port)"""
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url + 'api/id', timeout=3) as r:
            return json.loads(r.read()).get('id') == store.id
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('folder', nargs='?', default='.', help='folder with the SVG files and their result folders')
    ap.add_argument('--port', type=int, default=8765)
    ap.add_argument('--no-browser', action='store_true', help='do not open the browser')
    a = ap.parse_args()
    store = Store(a.folder)
    if not os.path.isdir(store.root):
        raise SystemExit(f'folder not found: {store.root}')
    srv = url = None
    for port in range(a.port, a.port + 20):
        try:
            s = Server(('127.0.0.1', port), make_handler(store))
        except OSError:
            continue
        threading.Thread(target=s.serve_forever, daemon=True).start()
        if answers_as(f'http://127.0.0.1:{port}/', store):
            srv, url = s, f'http://127.0.0.1:{port}/'
            break
        s.shutdown()
        s.server_close()
    if srv is None:
        raise SystemExit('no free port')
    if port != a.port:
        print(f'Port {a.port} is taken (an older view_results window may still be open), using {port}')
    n = len(store.listing()['designs'])
    print(f'{n} drawing(s) with results in {store.root}')
    print(f'Open {url}  (close this window to stop)')
    if not a.no_browser:
        webbrowser.open(url)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    srv.shutdown()


if __name__ == '__main__':
    sys.exit(main())
