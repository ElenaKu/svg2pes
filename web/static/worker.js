// svg2pes in the browser: runs the same Python converter (svg2pes.py + web/core.py)
// inside Pyodide, in a Web Worker so the page stays responsive.
//
// Messages from the page:
//   {id, cmd: 'init', pyBase}            load Python, packages and the converter sources
//   {id, cmd: 'options'}                 option schema (same as GET /api/options)
//   {id, cmd: 'inspect', svg, layer, fills_layer, mode}   (same as POST /api/inspect)
//   {id, cmd: 'convert', svg, options}   (same as POST /api/convert)
//   {id, cmd: 'recolour', req}           (same as POST /api/recolour)
//   {id, cmd: 'reorder', req}            (same as POST /api/reorder)
//   {id, cmd: 'view', pes}               PES bytes for the viewer (same as POST /api/view)
//   {id, cmd: 'cfpack', svg, req}        Creative Fabrica listing pack (same as POST /api/cfpack)
//   {id, cmd: 'text', req, font}         text in a font as an SVG (same as POST /api/text); font: bytes
// svg is the SVG text, or a Uint8Array with a Pattern Maker .xsd chart.
// Replies: {id, ok: true, result} | {id, ok: false, error}; while loading also
// {progress: 'text', pct: 0..100}.
'use strict';

const PYODIDE_VERSION = '0.29.5';
const PYODIDE_URL = `https://cdn.jsdelivr.net/pyodide/v${PYODIDE_VERSION}/full/`;
const PACKAGES = ['numpy', 'scipy', 'scikit-image', 'networkx', 'shapely', 'pillow',
                  'opencv-python', 'micropip'];
const PYPI = ['pyembroidery==1.5.1', 'svgelements==1.9.6'];

let py = null, loading = null;

function progress(text, pct) { postMessage({ progress: text, pct }); }

async function load(pyBase) {
  progress('Loading Python…', 2);
  importScripts(PYODIDE_URL + 'pyodide.js');
  const p = await loadPyodide({ indexURL: PYODIDE_URL });
  // loadPackage reports all wheels in one message, so show time-based progress
  const t0 = Date.now();
  const tick = setInterval(() => progress('Loading libraries…',
    10 + Math.round(75 * (1 - Math.exp(-(Date.now() - t0) / 15000)))), 700);
  try {
    await p.loadPackage(PACKAGES, { messageCallback: () => {}, errorCallback: m => console.warn(m) });
  } finally {
    clearInterval(tick);
  }
  progress('Loading embroidery libraries…', 88);
  const micropip = p.pyimport('micropip');
  await micropip.install(PYPI);
  progress('Loading the converter…', 94);
  p.FS.mkdirTree('/app/web');
  // the converter's Python files, listed by web/build_pages.py
  const lst = await fetchRetry(new URL('sources.json', pyBase), 'sources.json');
  const sources = await lst.json();
  await Promise.all(sources.map(async f => {
    const r = await fetchRetry(new URL(f, pyBase), f);
    p.FS.writeFile('/app/' + f, await r.text());
  }));
  p.runPython(`
import sys, json
sys.path[:0] = ['/app', '/app/web']
import core

def _call(fn, *a):
    try:
        return json.dumps({'ok': True, 'result': fn(*a)})
    except core.UserError as e:
        return json.dumps({'ok': False, 'error': e.message})

_inspect = core.inspect
_parts = core.group_parts

def _cleanup(path, raw):
    return core.clean_svg(path, json.loads(raw))
_view = core.view_pes

def _export(raw):
    return core.export(json.loads(raw))

def _recolour(raw):
    return core.recolour(json.loads(raw))

def _reorder(raw):
    return core.reorder(json.loads(raw))

def _cf_pack(path, raw):
    return core.cf_pack(path, json.loads(raw))

def _text(raw, font_path):
    data = None
    if font_path:
        with open(font_path, 'rb') as f:
            data = f.read()
    return core.make_text(json.loads(raw), data)

def _clean_and_convert(path, raw):
    return core.convert(path, core.clean_options(json.loads(raw)))
`);
  progress('Ready', 100);
  py = p;
}

// GitHub Pages answers 503 for a moment now and then (for example while the site
// is being updated): try again a few times before giving up
async function fetchRetry(url, name) {
  let status = 0;
  for (let i = 0; i < 4; i++) {
    if (i) await new Promise(res => setTimeout(res, 1500 * i));
    const r = await fetch(url, { cache: 'no-cache' });
    if (r.ok) return r;
    status = r.status;
    if (status < 500) break;
  }
  if (status >= 500)
    throw new Error(`The site did not answer (${name}: ${status}). It may be updating right now: wait a minute and reload the page.`);
  throw new Error(`${name}: ${status}`);
}

function call(fn, ...args) {
  const f = py.globals.get(fn), c = py.globals.get('_call');
  const out = JSON.parse(c(f, ...args));
  f.destroy(); c.destroy();
  if (!out.ok) throw new Error(out.error);
  return out.result;
}

function writeSvg(svg) {
  if (svg instanceof Uint8Array) {         // binary cross-stitch chart (.xsd)
    if (svg.length > 15 * 1024 * 1024) throw new Error('File is larger than 15 MB');
    if (svg[0] !== 0x10 || svg[1] !== 0x05) throw new Error('This does not look like a Pattern Maker .xsd chart');
    py.FS.writeFile('/tmp/in.xsd', svg);
    return '/tmp/in.xsd';
  }
  if (svg.length > 15 * 1024 * 1024) throw new Error('File is larger than 15 MB');
  if (!svg.slice(0, 65536).includes('<svg')) throw new Error('This does not look like an SVG file');
  py.FS.writeFile('/tmp/in.svg', svg);
  return '/tmp/in.svg';
}

onmessage = async ({ data: m }) => {
  try {
    let result;
    if (m.cmd === 'init') {
      loading = loading || load(m.pyBase);
      await loading;
      result = { version: PYODIDE_VERSION };
    } else {
      if (!loading) throw new Error('worker not initialised');
      await loading;
      if (m.cmd === 'options') {
        result = JSON.parse(py.runPython('json.dumps(core.options_payload())'));
      } else if (m.cmd === 'inspect') {
        result = call('_inspect', writeSvg(m.svg), m.layer || '', m.fills_layer || '', m.mode || 'outlines');
      } else if (m.cmd === 'view') {
        const pes = m.pes;
        if (!(pes instanceof Uint8Array) || pes.length > 15 * 1024 * 1024) throw new Error('The PES file is missing or larger than 15 MB');
        if (String.fromCharCode(...pes.slice(0, 4)) !== '#PES') throw new Error('This does not look like a PES embroidery file');
        py.FS.writeFile('/tmp/in.pes', pes);
        result = call('_view', '/tmp/in.pes');
      } else if (m.cmd === 'cleanup') {
        result = call('_cleanup', writeSvg(m.svg), JSON.stringify(m.req || {}));
      } else if (m.cmd === 'parts') {
        result = call('_parts', writeSvg(m.svg));
      } else if (m.cmd === 'convert') {
        result = call('_clean_and_convert', writeSvg(m.svg), JSON.stringify(m.options || {}));
      } else if (m.cmd === 'recolour') {
        result = call('_recolour', JSON.stringify(m.req || {}));
      } else if (m.cmd === 'reorder') {
        result = call('_reorder', JSON.stringify(m.req || {}));
      } else if (m.cmd === 'cfpack') {
        result = call('_cf_pack', writeSvg(m.svg), JSON.stringify(m.req || {}));
      } else if (m.cmd === 'text') {
        // fontTools is only needed for lettering: loaded the first time text is written
        if (!py._fonttools) { await py.loadPackage('fonttools'); py._fonttools = true; }
        let fontPath = '';
        if (m.font instanceof Uint8Array) {
          if (m.font.length > 30 * 1024 * 1024) throw new Error('The font file is larger than 30 MB');
          py.FS.writeFile('/tmp/font.bin', m.font);
          fontPath = '/tmp/font.bin';
        }
        result = call('_text', JSON.stringify(m.req || {}), fontPath);
      } else if (m.cmd === 'export') {
        result = call('_export', JSON.stringify(m.req || {}));
      } else {
        throw new Error('unknown command ' + m.cmd);
      }
    }
    postMessage({ id: m.id, ok: true, result });
  } catch (e) {
    let msg = String(e && e.message || e);
    if (/Failed to fetch|NetworkError|importScripts/.test(msg))
      msg = 'Could not load the program. Check your internet connection and reload the page.';
    postMessage({ id: m.id, ok: false, error: msg });
  }
};
