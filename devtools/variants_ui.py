#!/usr/bin/env python3
"""Developer page for svg2pes: sew drawings in many variants and compare them.

    python devtools/variants_ui.py            # opens http://localhost:8790

Not part of the site and not published: a local tool for debugging only.
The form picks the drawings (files or a whole folder), the variants (checkbox groups)
and extra options added to every variant. Results appear as they finish, one row each:
the preview on the left, the variant and every option used on the right, with the PES.
Everything is kept in devtools/output/<run>/, with the same subfolders as the input.
Only the Python standard library is used besides the converter itself.
"""
import json
import os
import shlex
import sys
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import variants  # noqa: E402

PORT = int(os.environ.get('PORT', 8790))
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'output')
JOBS = max(1, (os.cpu_count() or 2) - 1)
RUNS = {}          # run id -> {total, results, done}
LOCK = threading.Lock()
POOL = ThreadPoolExecutor(JOBS)


def start_run(files, chosen, extra):
    """files: [(relative path, bytes)]; chosen: variant indexes; extra: options added to every variant"""
    rid = time.strftime('%Y%m%d-%H%M%S')
    root = os.path.join(OUT, rid)
    jobs = []
    for rel, data in files:
        rel = os.path.normpath(rel).lstrip(os.sep).replace('..', '_')
        src = os.path.join(root, '_input', rel)
        os.makedirs(os.path.dirname(src), exist_ok=True)
        with open(src, 'wb') as f:
            f.write(data)
        out_dir = os.path.join(root, os.path.splitext(rel)[0])
        os.makedirs(out_dir, exist_ok=True)
        for k in chosen:
            name, opts = variants.VARIANTS[k]
            jobs.append((src, out_dir, k + 1, name, list(opts), extra))
    RUNS[rid] = dict(total=len(jobs), results=[], root=root)

    def one(job):
        r = variants.run_one(job)
        r['file'] = os.path.relpath(job[0], os.path.join(root, '_input'))
        r['png_url'] = '/out/' + os.path.relpath(os.path.join(r['out_dir'], r['png']), OUT).replace(os.sep, '/')
        r['pes_url'] = '/out/' + os.path.relpath(os.path.join(r['out_dir'], r['pes']), OUT).replace(os.sep, '/')
        with LOCK:
            RUNS[rid]['results'].append(r)
    for j in jobs:
        POOL.submit(one, j)
    return rid


PAGE = r"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>svg2pes · developer variants</title>
<style>
body{font:14px system-ui,sans-serif;margin:0;background:#f4f2ee;color:#222}
header{padding:14px 20px;background:#2b2b2b;color:#fff}header b{font-size:17px}header span{opacity:.7;margin-left:10px}
main{display:grid;grid-template-columns:340px 1fr;gap:20px;padding:20px}
form{background:#fff;border-radius:10px;padding:16px;display:grid;gap:14px;align-self:start;position:sticky;top:20px;max-height:calc(100vh - 80px);overflow:auto}
fieldset{border:1px solid #ddd;border-radius:8px;padding:8px 10px}legend{font-weight:600}
fieldset label{display:block;padding:2px 0}.all{font-size:12px;color:#06c;cursor:pointer;margin-left:6px}
input[type=text]{width:100%;box-sizing:border-box;padding:7px;border:1px solid #ccc;border-radius:6px;font:13px monospace}
button{padding:10px;border:0;border-radius:8px;background:#2b6;color:#fff;font-weight:600;font-size:15px;cursor:pointer}
.hint{font-size:12px;color:#777}
#status{font-weight:600;margin-bottom:10px}
.row{display:grid;grid-template-columns:minmax(240px,420px) 1fr;gap:16px;background:#fff;border-radius:10px;padding:12px;margin-bottom:12px}
.row img{width:100%;border:1px solid #eee;border-radius:6px;background:#fff}
.row.bad{outline:2px solid #c33}.noimg{height:200px;display:grid;place-items:center;color:#999;border:1px dashed #ccc;border-radius:6px}
h3{margin:0 0 4px}.file{color:#777;margin-bottom:8px}
table{border-collapse:collapse;font:13px monospace}td{padding:2px 10px 2px 0;vertical-align:top}td:first-child{color:#06c}
pre{white-space:pre-wrap;font-size:12px;color:#555;background:#faf9f6;padding:8px;border-radius:6px;margin:8px 0 0}
.bad pre{color:#c33}
</style></head><body>
<header><b>svg2pes · developer variants</b><span>debug only, not part of the site</span></header>
<main>
<form id="f">
  <div><b>Drawings</b><br><label>Files <input type="file" id="files" accept=".svg,.xsd" multiple></label><br>
    <label>or a folder <input type="file" id="folder" webkitdirectory></label>
    <div class="hint">A folder is read with its subfolders; results keep the same structure.</div></div>
  <div id="groups"></div>
  <div><b>Extra options for every variant</b><input type="text" id="extra" placeholder="e.g. --size 80 --threads madeira">
    <div class="hint">Any svg2pes.py option, added after the variant's own.</div></div>
  <button>Run</button>
</form>
<section><div id="status">Choose drawings and variants, then Run.</div><div id="res"></div></section>
</main>
<script>
const $=s=>document.querySelector(s);let RID=null,shown=0,timer=null;
fetch('/api/presets').then(r=>r.json()).then(groups=>{let k=0;$('#groups').innerHTML=groups.map(([g,vs])=>
  `<fieldset><legend>${g}<span class="all">all / none</span></legend>`+vs.map(([n,o])=>
  `<label title="${o.join(' ')}"><input type="checkbox" name="v" value="${k++}"> ${n}</label>`).join('')+`</fieldset>`).join('');
  document.querySelectorAll('.all').forEach(a=>a.onclick=()=>{const b=[...a.closest('fieldset').querySelectorAll('input')];
    const on=!b.every(x=>x.checked);b.forEach(x=>x.checked=on)});
  document.querySelector('fieldset input').checked=true;});
const esc=s=>String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
function optTable(list){const rows=[];for(let i=0;i<list.length;i++){const a=list[i];
  if(a.startsWith('--')&&i+1<list.length&&!list[i+1].startsWith('--')){rows.push([a,list[++i]])}else rows.push([a,''])}
  return '<table>'+rows.map(([a,b])=>`<tr><td>${esc(a)}</td><td>${esc(b)}</td></tr>`).join('')+'</table>'}
$('#f').onsubmit=async e=>{e.preventDefault();
  const files=[...$('#files').files,...$('#folder').files].filter(f=>/\.(svg|xsd)$/i.test(f.name));
  const v=[...document.querySelectorAll('input[name=v]:checked')].map(x=>x.value);
  if(!files.length||!v.length){$('#status').textContent='Choose at least one drawing and one variant.';return}
  const fd=new FormData();files.forEach(f=>fd.append('file',f,f.webkitRelativePath||f.name));
  fd.append('variants',v.join(','));fd.append('extra',$('#extra').value);
  $('#status').textContent='Uploading…';$('#res').innerHTML='';shown=0;
  const r=await(await fetch('/api/run',{method:'POST',body:fd})).json();RID=r.run;clearInterval(timer);timer=setInterval(poll,1500);poll()};
async function poll(){const s=await(await fetch('/api/status?run='+RID)).json();
  $('#status').textContent=`Run ${RID}: ${s.results.length} of ${s.total} done`+(s.results.length>=s.total?` · saved in devtools/output/${RID}`:'…');
  for(const r of s.results.slice(shown)){const d=document.createElement('div');d.className='row'+(r.ok?'':' bad');
    d.innerHTML=(r.has_png?`<a href="${r.png_url}" target="_blank"><img src="${r.png_url}"></a>`:'<div class="noimg">no preview</div>')+
    `<div><h3>${String(r.i).padStart(2,'0')}. ${esc(r.name)}</h3><div class="file">${esc(r.file)} · ${r.secs.toFixed(1)} s · `+
    (r.ok?`<a href="${r.pes_url}" download>PES</a>`:'failed')+`</div>${optTable(r.opt_list)}<pre>${esc(r.notes.join('\n'))}</pre></div>`;
    $('#res').append(d)}
  shown=s.results.length;if(shown>=s.total)clearInterval(timer)}
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype='application/json'):
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == '/':
            return self.send(200, PAGE, 'text/html; charset=utf-8')
        if u.path == '/api/presets':
            return self.send(200, json.dumps(variants.GROUPS))
        if u.path == '/api/status':
            rid = parse_qs(u.query).get('run', [''])[0]
            run = RUNS.get(rid)
            if not run:
                return self.send(404, '{}')
            with LOCK:
                res = sorted(run['results'], key=lambda r: (r['file'], r['i']))
            return self.send(200, json.dumps(dict(total=run['total'], results=res)))
        if u.path.startswith('/out/'):
            path = os.path.realpath(os.path.join(OUT, unquote(u.path[5:])))
            if not path.startswith(os.path.realpath(OUT)) or not os.path.isfile(path):
                return self.send(404, 'not found', 'text/plain')
            ctype = 'image/png' if path.endswith('.png') else 'application/octet-stream'
            with open(path, 'rb') as f:
                return self.send(200, f.read(), ctype)
        self.send(404, 'not found', 'text/plain')

    def do_POST(self):
        if urlparse(self.path).path != '/api/run':
            return self.send(404, '{}')
        body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
        msg = BytesParser(policy=policy.default).parsebytes(
            b'Content-Type: ' + self.headers['Content-Type'].encode() + b'\r\n\r\n' + body)
        files, chosen, extra = [], [], []
        for part in msg.iter_parts():
            name = part.get_param('name', header='content-disposition')
            if name == 'file':
                files.append((part.get_filename(), part.get_payload(decode=True)))
            elif name == 'variants':
                chosen = [int(x) for x in part.get_content().split(',') if x.strip().isdigit()]
            elif name == 'extra':
                extra = shlex.split(part.get_content())
        chosen = [k for k in chosen if 0 <= k < len(variants.VARIANTS)]
        if not files or not chosen:
            return self.send(400, json.dumps(dict(error='no drawings or no variants')))
        self.send(200, json.dumps(dict(run=start_run(files, chosen, extra))))


def main():
    os.makedirs(OUT, exist_ok=True)
    srv = ThreadingHTTPServer(('127.0.0.1', PORT), Handler)
    url = f'http://localhost:{PORT}'
    print(f'svg2pes developer variants: {url}  (Ctrl+C to stop; results in {OUT})')
    threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
