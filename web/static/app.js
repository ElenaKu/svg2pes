// The page logic of index.html (both backends: web/app.py and the browser-only site)
'use strict';
const $ = id => document.getElementById(id);
const fmt = (v, d = 1) => Number(v).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
const int = v => Number(v).toLocaleString('en-US');
const MARGIN = 2.5;           // mm free on each side of the hoop field
const BRIDGE_NONE = 1000;     // "no jumps" value of --bridge

let schema = [], file = null, aspect = null, layers = [], result = null;
let view = 'thread', sizeTouched = false;
let pickedColours = [];       // thread colours picked with the eyedropper ['#rrggbb']; [] = automatic

// ------------------------------------------------------------------ backend
// 'server': FastAPI (web/app.py). 'browser': the same Python converter in Pyodide,
// in a Web Worker (static/worker.js); used on GitHub Pages, where there is no server.
// static/config.js sets window.SVG2PES; ?backend=browser&py=...&static=... override it.
const CFG = Object.assign({ backend: 'server', py: 'py/', static: 'static/' }, window.SVG2PES || {});
for (const [k, v] of new URLSearchParams(location.search)) if (k in CFG) CFG[k] = v;
const BROWSER = CFG.backend === 'browser';
document.head.appendChild(Object.assign(document.createElement('script'), { src: CFG.static + 'editor.js' }));
document.head.appendChild(Object.assign(document.createElement('script'), { src: CFG.static + 'realistic.js', onload: () => draw() }));
let worker = null, wseq = 0, pyReady = false, pyLoad = '';
const wwait = {};

function startWorker() {
  worker = new Worker(CFG.static + 'worker.js');
  worker.onmessage = ({ data: m }) => {
    if (m.progress !== undefined) {
      pyLoad = m.pct >= 100 ? '' : `${m.progress} ${m.pct}%`;
      showLoad();
      return;
    }
    const w = wwait[m.id]; delete wwait[m.id];
    if (w) m.ok ? w.resolve(m.result) : w.reject(new Error(m.error));
  };
  worker.onerror = e => { pyLoad = ''; showLoad('Could not start the program: ' + (e.message || 'error')); };
  wcall('init', { pyBase: new URL(CFG.py, location.href).href })
    .then(() => { pyReady = true; showLoad(); })
    .catch(e => showLoad(e.message));
}
function wcall(cmd, args = {}) {
  return new Promise((resolve, reject) => {
    const id = ++wseq; wwait[id] = { resolve, reject };
    worker.postMessage(Object.assign({ id, cmd }, args));
  });
}
function showLoad(err) {
  const el = $('loadState');
  if (!el) return;
  const t = err || (pyLoad ? `${pyLoad}. The first time takes up to a minute; after that the program loads from the cache.` : '');
  el.textContent = t; el.style.display = t ? '' : 'none';
  el.style.color = err ? 'var(--err)' : '';
}

const api = BROWSER ? {
  async options() {
    try {                                  // pre-built at deploy time, so the form shows at once
      // no-cache: after a deploy the form must list the new options at once (Pages caches 10 min)
      const r = await fetch(CFG.static + 'options.json', { cache: 'no-cache' });
      if (r.ok) return await r.json();
    } catch (e) { /* fall back to Python */ }
    return wcall('options');
  },
  async inspect(f, layer, fills_layer, mode) {
    return wcall('inspect', { svg: await fileData(f), layer, fills_layer, mode });
  },
  async convert(f, options) {
    return wcall('convert', { svg: await fileData(f), options });
  },
  async view(f) { return wcall('view', { pes: new Uint8Array(await f.arrayBuffer()) }); },
  async parts(f) { return wcall('parts', { svg: await f.text() }); },
  async cleanup(f, req) { return wcall('cleanup', { svg: await f.text(), req }); },
  async export(req) { return wcall('export', { req }); },
  async recolour(req) { return wcall('recolour', { req }); },
  async reorder(req) { return wcall('reorder', { req }); },
  async cfpack(f, req) { return wcall('cfpack', { svg: await fileData(f), req }); },
  async text(req, font) { return wcall('text', { req, font: font ? new Uint8Array(await font.arrayBuffer()) : null }); },
} : {
  async options() { return (await fetch('api/options')).json(); },
  async inspect(f, layer, fills_layer, mode) {
    const fd = new FormData(); fd.append('file', f);
    fd.append('layer', layer); fd.append('fills_layer', fills_layer); fd.append('mode', mode);
    return post('api/inspect', fd);
  },
  async convert(f, options) {
    const fd = new FormData(); fd.append('file', f); fd.append('options', JSON.stringify(options));
    if ($('asDrawn').checked) fd.append('as_drawn', '1');
    return post('api/convert', fd);
  },
  async trace(f, sketch) { const fd = new FormData(); fd.append('file', f); if (sketch) fd.append('sketch', sketch); return post('api/trace', fd); },
  async view(f) { const fd = new FormData(); fd.append('file', f); return post('api/view', fd); },
  async parts(f) { const fd = new FormData(); fd.append('file', f); return post('api/parts', fd); },
  async cleanup(f, req) {
    const fd = new FormData(); fd.append('file', f); fd.append('req', JSON.stringify(req));
    return post('api/cleanup', fd);
  },
  async export(req) { return postJson('api/export', req); },
  async recolour(req) { return postJson('api/recolour', req); },
  async reorder(req) { return postJson('api/reorder', req); },
  async cfpack(f, req) {
    const fd = new FormData(); fd.append('file', f); fd.append('req', JSON.stringify(req));
    return post('api/cfpack', fd);
  },
  async text(req, font) {
    const fd = new FormData(); fd.append('req', JSON.stringify(req));
    if (font) fd.append('font', font);
    return post('api/text', fd);
  },
};
// cross-stitch charts (.xsd) are binary: sent to the worker as bytes, SVGs as text
// a chart is recognised by its first bytes (phones may hand over files without the .xsd ending)
const isChart = f => f._chart !== undefined ? f._chart : /\.xsd$/i.test(f.name);
async function fileData(f) { return isChart(f) ? new Uint8Array(await f.arrayBuffer()) : f.text(); }
async function postJson(url, req) {
  const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(req) });
  const j = await r.json().catch(() => ({ detail: r.statusText }));
  if (!r.ok) throw new Error(j.detail || r.statusText);
  return j;
}
async function post(url, fd) {
  const r = await fetch(url, { method: 'POST', body: fd });
  const j = await r.json().catch(() => ({ detail: r.statusText }));
  if (!r.ok) throw new Error(j.detail || r.statusText);
  return j;
}
if (BROWSER) {
  $('foot').textContent = 'Everything runs right in your browser; files are never uploaded anywhere. '
    + 'The first visit downloads the program (about 60 MB), after that it loads from the cache.';
  startWorker();
}

// ------------------------------------------------------------------ options
function store(k, v) { try { localStorage.setItem('svg2pes.' + k, JSON.stringify(v)); } catch (e) {} }
function load(k) { try { const v = localStorage.getItem('svg2pes.' + k); return v == null ? undefined : JSON.parse(v); } catch (e) { return undefined; } }

function inputFor(o) {
  const w = inputFor1(o);
  if (o.modes) w.dataset.modes = o.modes.join(' ');
  return w;
}

function inputFor1(o) {
  const wrap = document.createElement('div');
  wrap.className = 'field';
  const id = 'opt_' + o.name;
  let el;
  if (o.name === 'bridge') return bridgeField(o);
  if (o.name === 'layer' || o.name === 'fills_layer') {
    el = document.createElement('select'); el.id = id;
    el.innerHTML = `<option value="${o.default}">${o.default}</option>`;
  } else if (o.kind === 'bool') {
    wrap.innerHTML = `<label class="radios"><span style="display:flex;gap:8px"><input type="checkbox" id="${id}"> ${o.label}</span></label>`;
    const cb = wrap.querySelector('input'); cb.checked = !!o.default;
    if (o.hint) wrap.insertAdjacentHTML('beforeend', `<div class="hint">${o.hint}</div>`);
    return wrap;
  } else if (o.kind === 'choice') {
    el = document.createElement('select'); el.id = id;
    for (const c of o.choices) el.add(new Option((o.choice_labels || {})[c] || c, c));
    el.value = o.default;
  } else {
    el = document.createElement('input'); el.id = id;
    el.type = o.kind === 'number' ? 'number' : 'text';
    if (o.kind === 'number') { el.step = o.integer ? '1' : 'any'; if (!o.name.endsWith('angle')) el.min = '0'; }
    if (o.default === null) el.placeholder = 'default';
    el.value = o.default === null ? '' : o.default;
  }
  wrap.innerHTML = `<label for="${id}">${o.label}</label>`;
  wrap.appendChild(el);
  if (PATCH_COLOURS.has(o.name)) colourPicker(wrap, el);
  if (o.hint) wrap.insertAdjacentHTML('beforeend', `<div class="hint">${o.hint}</div>`);
  return wrap;
}

// the patch's thread colours: a text field (auto / none / #rrggbb) with a colour picker beside it
const PATCH_COLOURS = new Set(['patch_color', 'patch_border_color']);
function colourPicker(wrap, el) {
  const row = document.createElement('div');
  row.style.cssText = 'display:flex;gap:8px;align-items:center';
  const pick = document.createElement('input');
  pick.type = 'color'; pick.title = 'Pick a thread colour';
  pick.style.cssText = 'width:44px;height:34px;padding:2px;flex:none';
  const auto = document.createElement('button');
  auto.type = 'button'; auto.className = 'small'; auto.textContent = 'auto';
  el.style.flex = '1';
  row.append(el, pick, auto);
  wrap.appendChild(row);
  const sync = () => { if (/^#[0-9a-f]{6}$/i.test(el.value.trim())) pick.value = el.value.trim(); };
  pick.addEventListener('input', () => { el.value = pick.value; el.dispatchEvent(new Event('change', { bubbles: true })); });
  auto.addEventListener('click', () => { el.value = 'auto'; el.dispatchEvent(new Event('change', { bubbles: true })); });
  el.addEventListener('input', sync); el.addEventListener('change', sync);
  pick.value = el.id === 'opt_patch_color' ? '#f3ead8' : '#1f2a44';   // what auto usually gives
  setTimeout(sync, 0);
}
// "Make it a patch": its shape and threads are shown only when it is ticked
function patchFields() {
  const on = $('opt_patch') && $('opt_patch').checked;
  for (const n of ['patch_base', 'patch_back', 'patch_shape', 'patch_color', 'patch_border_color', 'patch_margin', 'patch_border'])
    if ($('opt_' + n)) $('opt_' + n).closest('.field').style.display = on ? '' : 'none';
}

function bridgeField(o) {
  const wrap = document.createElement('div');
  wrap.className = 'field';
  wrap.innerHTML = `<span class="lbl">Separate pieces</span>
    <div class="radios">
      <label><input type="radio" name="bridgeMode" value="none" checked> Join with stitches, no jumps</label>
      <label><input type="radio" name="bridgeMode" value="1.5"> Only invisible bridges up to 1.5 mm, the rest as jumps with trims</label>
      <label><input type="radio" name="bridgeMode" value="custom"> Bridges up to <input type="number" id="opt_bridge" value="3" min="0" step="any" style="width:80px;display:inline-block;margin:0 4px"> mm</label>
    </div>`;
  return wrap;
}

function getValue(o) {
  if (o.name === 'bridge') {
    const m = document.querySelector('input[name=bridgeMode]:checked').value;
    return m === 'none' ? BRIDGE_NONE : m === 'custom' ? Number($('opt_bridge').value) : Number(m);
  }
  const el = $('opt_' + o.name);
  if (!el) return o.default;
  if (o.kind === 'bool') return el.checked;
  if (o.kind === 'number') return el.value === '' ? null : Number(el.value);
  return el.value;
}

function setValue(o, v) {
  if (o.name === 'bridge') {
    const mode = v >= 100 ? 'none' : v === 1.5 ? '1.5' : 'custom';
    document.querySelector(`input[name=bridgeMode][value="${mode}"]`).checked = true;
    if (mode === 'custom') $('opt_bridge').value = v;
    return;
  }
  const el = $('opt_' + o.name);
  if (!el || v === undefined) return;
  if (o.kind === 'bool') el.checked = !!v; else el.value = v === null ? '' : v;
}

let chartColors = null, svgColors = null;   // see setChartColors()
function mode() { return $('opt_mode') ? $('opt_mode').value : 'outlines'; }
function applyMode() {
  const m = mode();
  document.querySelectorAll('[data-modes]').forEach(el => {
    el.style.display = el.dataset.modes.split(' ').includes(m) ? '' : 'none';
  });
  // charts: "Thread colours" stands for "Merge chart colours down to", which stays hidden
  if (chartColors && $('opt_chart_colors')) $('opt_chart_colors').closest('.field').style.display = 'none';
  if ($('opt_chart_erase')) $('opt_chart_erase').closest('.field').style.display = 'none';   // set by the chart editor
  if ($('opt_cross_as')) $('opt_cross_as').closest('.field').style.display = 'none';         // set under the result
  if ($('opt_pick_colors')) $('opt_pick_colors').closest('.field').style.display = 'none';   // set by the eyedropper
  pickFields();
  patchFields();
  chartStyleFields();
  styleNote();
  if ($('moreVar')) moreButton();
  densityShown();
}
// "Stitch style for the chart" is shown only for charts; in a style other than cross-stitch the
// cross-only fields are hidden, and the chart is sewn in one hooping (part or whole)
const CROSS_ONLY = ['cross_passes', 'cross_cover', 'cross_travel', 'cross_min_piece', 'cross_max_trims', 'chart_blends', 'shades'];
function chartStyle() { return chart && $('opt_chart_style') ? $('opt_chart_style').value : 'cross'; }
function chartStyleFields() {
  const el = $('opt_chart_style');
  if (!el) return;
  if (!chart) { el.closest('.field').style.display = 'none'; return; }
  el.closest('.field').style.display = '';
  if ($('opt_mode')) $('opt_mode').closest('.field').style.display = 'none';   // a chart is always sewn from its cells
  const other = chartStyle() !== 'cross';
  if (other) for (const n of CROSS_ONLY) if ($('opt_' + n)) $('opt_' + n).closest('.field').style.display = 'none';
  for (const v of ['hoop', 'tiles']) {
    const r = document.querySelector(`input[name=chartFit][value=${v}]`);
    if (!r) continue;
    r.disabled = other;
    r.closest('label').title = other ? 'Several hoopings and separate squares are for cross-stitch only' : '';
    if (other && r.checked) { document.querySelector('input[name=chartFit][value=part]').checked = true; chartLayout(); }
  }
}

function collect() {
  const out = {};
  for (const o of schema) out[o.name] = getValue(o);
  out.hoop = hoopField().join('x');           // the hoop for "several hoopings"
  out.name = baseName();                      // file names inside the ZIP of the hoopings
  if (chart) {
    out.hoopings = chartBig() && chartFitValue() === 'hoop';
    out.tiles = chartBig() && chartFitValue() === 'tiles';
  } else { out.hoopings = boxOn('opt_hoopings'); out.tiles = boxOn('opt_tiles'); }
  out.pick_colors = !chart && pickedColours.length ? pickedColours.join(',') : '';   // the eyedropper's threads
  if (chart && chartColors) {                 // chart colours: merge only when fewer are asked for
    const n = Math.round(Number(out.colors) || 0);
    out.chart_colors = n >= 1 && n < chartColors ? n : 0;
  }
  return out;
}
// "Bigger than the hoop" boxes count only where the form shows them: lace is always one hooping, so a
// box left ticked from earlier work (they are remembered between visits) must not block a lace frame
function boxOn(id) { const el = $(id), f = el && el.closest('.field'); return !!el && el.checked && f.style.display !== 'none'; }
function hoopings() {
  if (chart) return chartBig() && ['hoop', 'tiles'].includes(chartFitValue());
  return boxOn('opt_hoopings') || boxOn('opt_tiles');
}

// ------------------------------------------------------------------ ready-made styles
// A style (presets.py) is a tested set of options. Choosing one puts every option back to its
// default and then sets the style's own; only what belongs to the file and the hoop (layers,
// size, hoopings, thread brand...) is kept. "Fine-tune" shows the options; when some differ from
// the style, a note says so and offers to bring the style's settings back.
let styles = [], styleKeep = new Set(), styleDefault = { svg: 'lines', chart: 'chart-cross' };
let styleId = null, styleKind = 'svg';
let styleSamples = {};   // style id -> a picture of it on the test flower (made at build time, web/build_pages.py)
const COLOUR_FIELDS = new Set(['colors', 'crewel_colors', 'jacobean_colors', 'chart_colors']);
function styleOf(id) { return styles.find(s => s.id === id); }
function styleValues(id) {
  const v = {};
  for (const o of schema) if (!styleKeep.has(o.name)) v[o.name] = o.default;
  return Object.assign(v, (styleOf(id) || {}).options || {});
}
function renderStyles() {
  const box = $('styles');
  box.innerHTML = '';
  // text: the lettering styles first, then every drawing style (cross-stitch words, lace words...)
  for (const s of styles.filter(s => s.kind === styleKind || (styleKind === 'text' && s.kind === 'svg'))) {
    const b = document.createElement('button');
    b.type = 'button'; b.dataset.style = s.id; b.title = s.about;
    if (styleSamples[s.id]) { b.className = 'pic'; b.innerHTML = `<img src="${CFG.static + styleSamples[s.id]}" alt="" loading="lazy"><span>${esc(s.name)}</span>`; }
    else b.textContent = s.name;
    b.setAttribute('role', 'radio');
    b.onclick = () => { const was = hoopings(); applyStyle(s.id); if (was && !hoopings()) fitSize(); if (!chart) inspect(); };
    box.appendChild(b);
  }
  markStyle();
}
function markStyle() {
  for (const b of $('styles').children) b.setAttribute('aria-checked', String(b.dataset.style === styleId));
  const s = styleOf(styleId);
  $('styleAbout').textContent = s ? s.about : '';
  styleNote();
}
function applyStyle(id) {
  if (!styleOf(id)) id = styleDefault[styleKind];
  styleId = id;
  const v = styleValues(id);
  for (const o of schema) if (!styleKeep.has(o.name)) setValue(o, v[o.name]);
  // words keep the thread colour chosen for them in the text panel, whatever the style
  if (styleKind === 'text' && $('opt_outline_color')) $('opt_outline_color').value = textColour();
  pictureLine();
  if (chart) setChartColors();
  store('style_' + styleKind, id);
  applyMode();
  markStyle();
}
// lines of a traced picture get the colour they have in it, unless the style names a thread
function pictureLine() {
  const oc = $('opt_outline_color'), c = file && file._line;
  if (styleKind === 'svg' && c && oc && (!oc.value || oc.value.toLowerCase() === '#000000')) oc.value = c;
}
// options shown under "Fine-tune" that differ from the chosen style
function styleChanges() {
  if (!styleOf(styleId)) return [];
  const v = styleValues(styleId), norm = x => (x === null || x === undefined ? '' : String(x));
  return schema.filter(o => !styleKeep.has(o.name) && !o.primary && !COLOUR_FIELDS.has(o.name) && o.name !== 'chart_erase' && o.name !== 'cross_as' && o.name !== 'pick_colors'
    && (() => { const el = o.name === 'bridge' ? document.querySelector('input[name=bridgeMode]') : $('opt_' + o.name);
                const f = el && el.closest('.field'); return f && f.style.display !== 'none'; })()
    && norm(getValue(o)) !== norm(v[o.name]));
}
function styleNote() {
  const ch = styleChanges(), el = $('styleNote');
  el.classList.toggle('on', ch.length > 0);
  if (!ch.length) { el.innerHTML = ''; return; }
  el.innerHTML = `Changed by hand: ${ch.map(o => esc(o.label)).join(', ')}. ` +
    `<button class="small" type="button">Back to “${esc(styleOf(styleId).name)}”</button>`;
  el.querySelector('button').onclick = () => applyStyle(styleId);
}
// a chart takes the chart styles, an SVG the drawing styles; each kind remembers its last style
function setStyleKind(kind) {
  if (kind === styleKind && styleId) return;
  styleKind = kind;
  renderStyles();
  applyStyle(load('style_' + kind) || styleDefault[kind]);
}

let tracing = false;                       // the server has lineart: pictures (PNG, JPG, WebP) can be opened
async function initOptions() {
  const got = await api.options();
  schema = got.options; tracing = !!got.pictures;
  if (tracing) picturesOn();
  try { const r = await fetch(CFG.static + 'samples.json', { cache: 'no-cache' }); if (r.ok) styleSamples = await r.json(); } catch (e) { /* no pictures: text buttons */ }
  if (Array.isArray(styleSamples)) styleSamples = {};
  styles = got.styles || []; styleKeep = new Set(got.style_keep || []); Object.assign(styleDefault, got.style_default || {});
  for (const o of schema) (o.primary ? $('primary') : $('advanced')).appendChild(inputFor(o));
  // the style comes first, then what was changed by hand on the last visit. Settings saved before
  // there were styles are not brought back: mixed leftovers from other modes gave odd results.
  const saved = load('opts') || {}, sameStyle = saved._style && saved._style === load('style_svg');
  styleKind = 'svg'; renderStyles(); applyStyle(load('style_svg') || styleDefault.svg);
  for (const o of schema) if (o.name !== 'layer' && o.name !== 'fills_layer' && o.name !== 'size' && saved[o.name] !== undefined
                              && (sameStyle || styleKeep.has(o.name))) setValue(o, saved[o.name]);
  const hoop = load('hoop'); if (hoop) { $('hoop').value = hoop.sel; $('hoopW').value = hoop.w; $('hoopH').value = hoop.h; }
  $('hoopCustom').style.display = $('hoop').value === 'custom' ? 'flex' : 'none';
  $('opt_size').addEventListener('input', () => { sizeTouched = true; chartLayout(); });
  // "several hoopings" and "separate squares" are two ways to sew a big design: one at a time
  // a patch is sewn in one hooping: ticking it unticks "bigger than the hoop", and the other way round
  if ($('opt_patch')) $('opt_patch').addEventListener('change', () => {
    if ($('opt_patch').checked) {
      const was = hoopings();
      for (const id of ['opt_hoopings', 'opt_tiles']) if ($(id)) $(id).checked = false;
      if (was) fitSize();
    }
    patchFields();
  });
  for (const [id, other] of [['opt_hoopings', 'opt_tiles'], ['opt_tiles', 'opt_hoopings']]) if ($(id)) $(id).addEventListener('change', () => {
    if ($(id).checked && $(other)) $(other).checked = false;
    if ($(id).checked && $('opt_patch')) { $('opt_patch').checked = false; patchFields(); }
    if (!hoopings()) fitSize();
    else if (!chart && $(id).checked) { const [W, H] = hoopField(); $('opt_size').value = Math.round(Math.max(W, H) * 1.8); sizeTouched = true; }
  });
  if ($('opt_cross')) $('opt_cross').addEventListener('input', () => { if (chart) { chart.c = crossMax(); centerFrame(); chartLayout(); } });
  $('opt_layer').addEventListener('change', () => inspect());
  if ($('opt_fills_layer')) $('opt_fills_layer').addEventListener('change', () => inspect());
  if ($('opt_mode')) $('opt_mode').addEventListener('change', () => { const was = hoopings(); applyMode(); if (was && !hoopings()) fitSize(); inspect(); });
  if ($('opt_chart_style')) $('opt_chart_style').addEventListener('change', applyMode);
  for (const ev of ['input', 'change']) $('advanced').addEventListener(ev, styleNote);
  // typed by hand in "Fine-tune": the density sliders follow (and appear when the base is turned on)
  for (const n of ['opt_density', 'opt_base_spacing', 'opt_base']) if ($(n)) $(n).addEventListener('change', densityShown);
  applyMode();
  styleNote();
  fitSize();
}

function hoopField() {
  if ($('hoop').value === 'custom') return [Number($('hoopW').value) || 100, Number($('hoopH').value) || 100];
  return $('hoop').value.split('x').map(Number);
}

function fitSize() {
  if (!chart && hoopings()) return;          // several hoopings: the size is the whole design, set by hand
  const [W, H] = hoopField();
  const w = W - 2 * MARGIN, h = H - 2 * MARGIN;
  let s;
  if (aspect) s = aspect >= 1 ? Math.min(w, h * aspect) : Math.min(h, w / aspect);
  else s = Math.min(w, h);
  if ($('opt_size')) { $('opt_size').value = Math.floor(s * 10) / 10; sizeTouched = false; }
}

['hoop', 'hoopW', 'hoopH'].forEach(id => $(id).addEventListener('input', () => {
  $('hoopCustom').style.display = $('hoop').value === 'custom' ? 'flex' : 'none';
  store('hoop', { sel: $('hoop').value, w: $('hoopW').value, h: $('hoopH').value });
  fitSize(); if (result && result.viewed) showStats(); draw();
}));
$('reset').onclick = () => { const was = hoopings(); applyStyle(styleId); if (was && !hoopings()) fitSize(); inspect(); };

// ------------------------------------------------------------------ file
const drop = $('drop');
drop.onclick = () => $('file').click();
drop.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); $('file').click(); } };
drop.ondragover = e => { e.preventDefault(); drop.classList.add('over'); };
drop.ondragleave = () => drop.classList.remove('over');
drop.ondrop = e => { e.preventDefault(); drop.classList.remove('over'); if (e.dataTransfer.files[0]) pick(e.dataTransfer.files[0]); };
$('file').onchange = e => { if (e.target.files[0]) pick(e.target.files[0]); e.target.value = ''; };

// once a file is loaded its picture takes the place of the drop box: a tap on the picture
// (or dropping a file on it) chooses another file. On a chart, dragging the hoop frame does not.
function pictureShown(on) {
  drop.classList.toggle('loaded', on);
  $('dropHint').style.display = on ? 'none' : '';
  $('fileCap').classList.toggle('on', on);
}
function chooseOnTap(el, wrap) {
  let down = null;
  el.addEventListener('pointerdown', e => { down = [e.clientX, e.clientY]; });
  el.addEventListener('click', e => {
    if (e.target.closest('#hoopFrame')) return;
    if (down && Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 6) return;   // a drag, not a tap
    $('file').click();
  });
  wrap.addEventListener('dragover', e => { e.preventDefault(); wrap.classList.add('over'); });
  wrap.addEventListener('dragleave', () => wrap.classList.remove('over'));
  wrap.addEventListener('drop', e => { e.preventDefault(); wrap.classList.remove('over'); if (e.dataTransfer.files[0]) pick(e.dataTransfer.files[0]); });
}
for (const id of ['thumb', 'chartImg'])
  $(id).addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); $('file').click(); } });
chooseOnTap($('thumb'), $('thumbWrap'));
chooseOnTap($('chartBox'), $('chartPick'));

// ready-made lace frames (same shapes as lace.SHAPES in Python): one light colour area
const SHAPES = {
  oval: ['-5 -5 90 110', '<ellipse cx="40" cy="50" rx="40" ry="50"/>'],
  square: ['-5 -5 100 100', '<polygon points="0,0 90,0 90,90 0,90"/>'],
  rhombus: ['-5 -5 90 110', '<polygon points="40,0 80,50 40,100 0,50"/>'],
  circle: ['-5 -5 110 110', '<circle cx="50" cy="50" r="50"/>'],
};
document.querySelectorAll('#shapes button').forEach(b => b.addEventListener('click', () => {
  const [vb, el] = SHAPES[b.dataset.shape];
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" viewBox="${vb}">` +
              `<g inkscape:groupmode="layer" id="fills" fill="#ece6d6">${el}</g></svg>`;
  { const was = hoopings(); setStyleKind('svg'); applyStyle('lace'); if (was) fitSize(); }
  // a black cord looks harsh on a cream net: a soft beige unless the colour was changed
  const oc = $('opt_outline_color');
  if (oc && (!oc.value || oc.value.toLowerCase() === '#000000')) oc.value = '#c9bda4';
  pick(new File([svg], b.dataset.shape + '.svg', { type: 'image/svg+xml' }));
}));

// ------------------------------------------------------------------ text (lettering.py)
// The user writes words and picks a font; Python (fontTools) turns them into an SVG of the
// letters, which then becomes the file, with the lettering styles (satin, outlined, one line).
// The sample under the font list shows the text in the chosen font at once, in the browser.
let fonts = null, ownFont = null;
const FONT_KINDS = { script: 'Script', sans: 'Sans serif', serif: 'Serif', hand: 'Handwriting' };
const fontsBase = () => BROWSER ? new URL('fonts/', new URL(CFG.py, location.href)).href.replace(/py\/fonts\/$/, 'fonts/') : 'fonts/';
async function loadFonts() {
  if (fonts) return fonts;
  const r = await fetch(fontsBase() + 'fonts.json', { cache: 'no-cache' });
  if (!r.ok) throw new Error('fonts list: ' + r.status);
  fonts = await r.json();
  const sel = $('txtFont'); sel.innerHTML = '';
  for (const [k, label] of Object.entries(FONT_KINDS)) {
    const g = document.createElement('optgroup'); g.label = label;
    for (const f of fonts.filter(f => f.kind === k)) g.appendChild(new Option(f.name, f.id));
    sel.appendChild(g);
  }
  const g = document.createElement('optgroup'); g.label = 'Your own';
  g.appendChild(new Option('Font file from this device (.ttf, .otf)…', '_own'));
  sel.appendChild(g);
  const saved = load('text') || {};
  sel.value = fonts.some(f => f.id === saved.font) ? saved.font : 'great-vibes';
  if (saved.text) $('txtText').value = saved.text;
  if (saved.colour) $('txtColour').value = saved.colour;
  if (saved.align) $('txtAlign').value = saved.align;
  if (saved.space !== undefined) $('txtSpace').value = saved.space;
  if (saved.weight) $('txtWeight').value = saved.weight;
  return fonts;
}
// the thread colour of the words (the line styles sew them in the outline colour)
function textColour() { return (load('text') || {}).colour || $('txtColour').value; }
const faces = {};
async function showFont() {
  const sel = $('txtFont'), id = sel.value, f = (fonts || []).find(x => x.id === id);
  const w = f && f.weight;
  $('txtWeightBox').hidden = !w;
  if (w) {
    const wv = $('txtWeight');
    wv.min = w[0]; wv.max = w[2];
    if (+wv.value < w[0] || +wv.value > w[2]) wv.value = w[1];
    $('txtWeightVal').textContent = wv.value;
  }
  $('txtFontNote').textContent = id === '_own' ? (ownFont ? 'your font: ' + ownFont.name : 'Choose a font file') : f ? f.note : '';
  sampleText();
  let family = null;
  try {
    if (id === '_own' && ownFont) {
      family = 'svg2pes_own';
      if (!faces[family] || faces[family]._file !== ownFont) {
        const face = new FontFace(family, await ownFont.arrayBuffer());
        await face.load(); document.fonts.add(face); face._file = ownFont; faces[family] = face;
      }
    } else if (f) {
      family = 'svg2pes_' + f.id;
      if (!faces[family]) {
        const face = new FontFace(family, `url("${fontsBase() + encodeURIComponent(f.file)}")`, w ? { weight: `${w[0]} ${w[2]}` } : {});
        faces[family] = face; await face.load(); document.fonts.add(face);
      }
    }
  } catch (e) { family = null; }
  if (sel.value !== id) return;
  $('txtSample').style.fontFamily = family ? `"${family}", cursive` : '';
  $('txtSample').style.fontWeight = w ? $('txtWeight').value : '';
}
function sampleText() {
  const t = $('txtText').value.replace(/\s+$/, '');
  $('txtSample').textContent = t;
  $('txtSample').style.textAlign = $('txtAlign').value;
  $('txtSample').style.letterSpacing = (+$('txtSpace').value / 100) + 'em';
  $('txtAlignBox').hidden = !t.includes('\n');
}
$('textOpen').addEventListener('click', async () => {
  const p = $('textPanel'), open = p.hidden;
  p.hidden = !open; $('textOpen').setAttribute('aria-expanded', String(open));
  if (!open) return;
  try { await loadFonts(); showFont(); $('txtText').focus(); }
  catch (e) { $('txtState').textContent = 'Could not load the fonts: ' + e.message; }
});
$('txtFont').addEventListener('change', () => {
  if ($('txtFont').value === '_own' && !ownFont) $('txtFontFile').click();
  showFont();
});
$('txtFontFile').addEventListener('change', () => {
  const f = $('txtFontFile').files[0];
  if (f) {
    ownFont = f;
    $('txtFont').value = '_own';
    const o = $('txtFont').querySelector('option[value="_own"]');
    if (o) o.textContent = 'Your font: ' + f.name;
  } else if (!ownFont && $('txtFont').value === '_own') $('txtFont').value = 'great-vibes';
  $('txtFontFile').value = '';            // the same file can be chosen again
  showFont();
});
$('txtOwnBtn').addEventListener('click', () => $('txtFontFile').click());
$('txtFontNote').addEventListener('click', () => { if ($('txtFont').value === '_own') $('txtFontFile').click(); });
$('txtText').addEventListener('input', sampleText);
$('txtAlign').addEventListener('change', sampleText);
$('txtSpace').addEventListener('input', sampleText);
$('txtWeight').addEventListener('input', () => { $('txtWeightVal').textContent = $('txtWeight').value; $('txtSample').style.fontWeight = $('txtWeight').value; });
$('txtGo').addEventListener('click', async () => {
  const text = $('txtText').value, id = $('txtFont').value;
  if (!text.trim()) { $('txtState').textContent = 'Write some text first.'; $('txtText').focus(); return; }
  if (id === '_own' && !ownFont) { $('txtFontFile').click(); return; }
  const f = (fonts || []).find(x => x.id === id);
  const req = { text, font: id === '_own' ? '' : id, colour: $('txtColour').value, align: $('txtAlign').value,
                letter_space: +$('txtSpace').value, weight: f && f.weight ? +$('txtWeight').value : null };
  store('text', { text, font: id, colour: req.colour, align: req.align, space: req.letter_space, weight: $('txtWeight').value });
  $('txtGo').disabled = true; $('txtState').textContent = 'Writing the letters…';
  try {
    // the browser version has no font files in its Python: the chosen font is fetched and handed over
    let font = id === '_own' ? ownFont : null;
    if (!font && BROWSER && f) {
      const r = await fetch(fontsBase() + encodeURIComponent(f.file));
      if (!r.ok) throw new Error(`Could not load the font ${f.name} (${r.status})`);
      font = await r.blob();
    }
    const j = await api.text(req, font);
    $('txtState').textContent = (j.notes || []).join(' ');
    const name = (text.replace(/[^A-Za-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 30) || 'text') + '.svg';
    // the thread of the letters in the line styles is the outline colour
    sizeTouched = false;                   // the words fill the hoop
    await pick(new File([j.svg], name, { type: 'image/svg+xml' }));
    if ($('opt_outline_color')) $('opt_outline_color').value = req.colour;
    $('textPanel').hidden = true; $('textOpen').setAttribute('aria-expanded', 'false');
    $('textOpen').textContent = '✍ Change the text…';
  } catch (e) {
    $('txtState').textContent = e.message;
  } finally { $('txtGo').disabled = false; }
});

// a picture on a server with lineart: traced into an SVG drawing, which is opened like any other.
// The converter makes it ready for the size of the design (picture.py)
function picturesOn() {
  $('fname').textContent = 'Drop a picture, SVG, XSD or PES file here';
  $('drop').setAttribute('aria-label', 'Choose a picture, an SVG file, a cross-stitch chart or a PES embroidery file');
  $('dropHint').textContent = 'Pictures: PNG, JPG or WebP. ' + $('dropHint').textContent;
}
$('sketchLines').addEventListener('change', () => { if (file && file._pic) tracePicture(file._pic); });
let traceNo = 0;
async function tracePicture(f) {
  const no = ++traceNo, t0 = Date.now();
  const say = () => {
    const s = Math.round((Date.now() - t0) / 1000);
    setMsgs([['info', `Turning “${esc(f.name)}” into a drawing… ${s} s` + (s > 30 ? '. The first picture after an installation takes about two minutes longer.' : '')]]);
  };
  say();
  const tick = setInterval(() => { if (no === traceNo) say(); }, 1000);
  try {
    const size = $('sketchLines').checked ? Number($('opt_size').value) || 95 : 0;
    const j = await api.trace(f, size);
    if (no !== traceNo) return;            // another file was picked meanwhile
    const svg = new File([j.svg], f.name.replace(/\.[^.]*$/, '') + '.svg', { type: 'image/svg+xml' });
    svg._pic = f; svg._sketch = size;      // the picture itself, to draw it again in the other way or for another size
    return await pick(svg);
  } catch (e) {
    if (no === traceNo) setMsgs([['err', e.message]]);
  } finally { clearInterval(tick); }
}

async function pick(f) {
  traceNo++;
  let head = new Uint8Array(0);
  try { head = new Uint8Array(await f.slice(0, 65536).arrayBuffer()); } catch (e) { /* unreadable: inspect reports it */ }
  f._chart = head[0] === 0x10 && head[1] === 0x05;
  // text written in the text panel (lettering.py marks its SVG): the lettering styles
  f._line = (/<svg\b[^>]*\bdata-line-color="(#[0-9a-f]{6})"/i.exec(f._chart ? '' : new TextDecoder('utf-8', { fatal: false }).decode(head.slice(0, 2048))) || [])[1];
  f._traced = !f._chart && new TextDecoder('utf-8', { fatal: false }).decode(head.slice(0, 2048)).includes('data-svg2pes="picture"');
  f._text = !f._chart && new TextDecoder('utf-8', { fatal: false }).decode(head.slice(0, 2048)).includes('data-svg2pes="lettering"');
  // a PES embroidery file (by its first bytes: phones may drop the ending) is opened in the viewer
  f._pes = String.fromCharCode(...head.slice(0, 4)) === '#PES';
  // a picture (PNG, JPG ...): traced into an SVG on a computer first (lineart, README "Pictures")
  const sig = String.fromCharCode(...head.slice(0, 4));
  if (sig === '\x89PNG' || (head[0] === 0xff && head[1] === 0xd8 && head[2] === 0xff) || sig === 'RIFF') {
    if (tracing) return tracePicture(f);
    setMsgs([['err', `“${esc(f.name)}” is a picture. This site converts SVG drawings: trace the picture into an SVG first ` +
                     '(with the command line: <code>py svg2pes.py picture.png</code> makes <code>picture_lineart.svg</code>), then open that SVG here.']]);
    return;
  }
  if (!f._chart && !f._pes && head.length && !new TextDecoder('utf-8', { fatal: false }).decode(head).includes('<svg')) {
    setMsgs([['err', `“${esc(f.name)}” is not an SVG drawing, an XSD cross-stitch chart or a PES embroidery file. Choose an .svg, .xsd or .pes file.`]]);
    return;
  }
  file = f; result = null; crossAs = {}; crossPick = null; showColours(); allButton(); packButton(); varReset();
  $('go').style.display = f._pes ? 'none' : '';
  $('sketchRow').hidden = !(tracing && f._pic);
  $('asDrawnRow').hidden = !(tracing && f._traced);
  editReset(f);
  $('fname').textContent = f.name;
  $('fsub').textContent = (f.size / 1024).toFixed(0) + ' KB · tap to choose another';
  $('capName').textContent = f.name;
  $('capSub').textContent = '· ' + Math.max(1, Math.round(f.size / 1024)) + ' KB';
  $('capHint').textContent = 'Tap the picture to choose another file';
  pictureShown(false);
  $('go').disabled = false;
  setMsgs([]);
  chart = null; unsetChartColors(); $('chartPick').classList.remove('on');
  for (const id of ['opt_hoopings', 'opt_tiles']) if ($(id)) $(id).closest('.field').style.display = '';
  applyMode();
  if ($('opt_chart_region')) $('opt_chart_region').value = '';
  if (f._pes) {
    $('thumbWrap').classList.remove('on'); $('thumbLayers').innerHTML = ''; thumbSvg = null;
    $('capHint').textContent = 'A ready embroidery file: shown as it is, nothing to convert. Drop or tap above to choose another file.';
    $('fsub').textContent = (f.size / 1024).toFixed(0) + ' KB · PES embroidery · tap to choose another';
    workChanged(true);
    return viewPes(f);
  }
  setStyleKind(isChart(f) ? 'chart' : f._text ? 'text' : 'svg'); pictureLine();   // charts: the chart styles (cross-stitch, satin, stem)
  if (isChart(f)) {
    $('thumbWrap').classList.remove('on'); $('thumbLayers').innerHTML = ''; thumbSvg = null;
  } else showThumb(f);
  workChanged(true);
  return inspect(true);
}

// preview of the uploaded SVG itself, rendered in the browser (as <img>: no scripts run)
let thumbSvg = null, thumbUrl = null;
async function showThumb(f) {
  const want = f;
  $('thumbWrap').classList.remove('on'); $('thumbLayers').innerHTML = ''; thumbSvg = null;
  try {
    const doc = new DOMParser().parseFromString(await f.text(), 'image/svg+xml');
    if (doc.querySelector('parsererror') || doc.documentElement.localName !== 'svg') throw new Error('bad svg');
    thumbSvg = doc;
    const INK = 'http://www.inkscape.org/namespaces/inkscape';
    const ls = [...doc.querySelectorAll('g')].filter(g => g.getAttributeNS(INK, 'groupmode') === 'layer' && g.id);
    if (ls.length > 1) {
      const add = (label, id) => {
        const b = document.createElement('button'); b.type = 'button'; b.className = 'small';
        b.textContent = label; b.dataset.layer = id;
        b.onclick = () => renderThumb(id);
        $('thumbLayers').appendChild(b);
      };
      add('All layers', '');
      for (const g of ls) add(g.getAttributeNS(INK, 'label') || g.id, g.id);
    }
    renderThumb('');
    $('thumbWrap').classList.add('on');
    if (want === file) editShown(true);
    if (want === file) pictureShown(true);
  } catch (e) { /* the server's inspect reports unreadable files */ }
}
function renderThumb(only) {
  if (!thumbSvg) return;
  const doc = thumbSvg.cloneNode(true);
  if (only) for (const g of doc.querySelectorAll('g[id]'))
    if (g.parentNode && g.getAttributeNS('http://www.inkscape.org/namespaces/inkscape', 'groupmode') === 'layer')
      g.style.display = (g.id === only || g.querySelector('#' + CSS.escape(only)) || g.closest('#' + CSS.escape(only))) ? '' : 'none';
  if (thumbUrl) URL.revokeObjectURL(thumbUrl);
  thumbUrl = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(doc)], { type: 'image/svg+xml' }));
  $('thumb').src = thumbUrl;
  for (const b of $('thumbLayers').children) b.setAttribute('aria-pressed', b.dataset.layer === only);
}

async function inspect(fresh) {
  if (!file) return;
  const want = file;
  try {
    const j = await api.inspect(file, fresh ? '' : $('opt_layer').value,
                                fresh || !$('opt_fills_layer') ? '' : $('opt_fills_layer').value, mode());
    if (want !== file) return;             // another file was picked meanwhile
    layers = j.layers; aspect = j.aspect;
    if (j.chart) {
      chartData = j.chart_edit || null;
      if (chartData) Object.assign(chartData, { _box: j.chart_box, _thumb: j.thumb, _colors: j.chart_colors });
      showChart(chartView(j));
    }
    const sel = $('opt_layer'); sel.innerHTML = '';
    for (const l of layers) sel.add(new Option(l.label === l.id || l.auto ? l.label : `${l.label} (${l.id})`, l.id));
    if (!layers.some(l => l.id === j.layer)) sel.add(new Option(j.layer, j.layer));
    sel.value = j.layer;
    const fsel = $('opt_fills_layer');
    if (fsel) {
      fsel.innerHTML = '';
      for (const l of layers) fsel.add(new Option(l.label === l.id || l.auto ? l.label : `${l.label} (${l.id})`, l.id));
      if (!layers.some(l => l.id === j.fills_layer)) fsel.add(new Option(j.fills_layer, j.fills_layer));
      fsel.value = j.fills_layer;
    }
    if (!sizeTouched) fitSize();
    const lname = ['handfill', 'cross', 'crewel'].includes(mode()) ? j.fills_layer : ['both', 'cross-outline', 'lace', 'jacobean'].includes(mode()) ? `${j.fills_layer}" or "${j.layer}` : j.layer;
    const notes = (j.notes || []).map(n => ['ok', 'Layers: ' + esc(n)]);
    if (j.chart) setMsgs((j.notes || []).map(n => ['ok', esc(n)]));
    else if (aspect === null) setMsgs([['warn', `Nothing found in layer "${lname}". Choose another layer.`], ...notes]);
    else setMsgs(notes);
  } catch (e) { setMsgs([['err', 'Could not read the file: ' + e.message]]); }
}

// ------------------------------------------------------------------ remove parts (editor.js)
// SVG: the editor writes a new SVG without the removed shapes; it becomes the file that is
// converted (origFile is kept, and the editor always starts from it with the removed set).
// Chart: the editor gives the converter's chart_erase text; the chart picture, its stitched box
// and colour count are worked out again from what is left.
let origFile = null, svgText = null, svgGone = null, svgStyle = null, chartData = null, chartState = null, chartErase = '';
function editReset(f) {
  pickedColours = [];
  origFile = f; colourSwaps = {}; colourOrder = null; orderEdit = null; svgText = null; svgGone = null; svgStyle = null; tapEnd(); if (tapShapes) tapShapes.host.remove(); tapShapes = null; tapText = null; tapImg = null; chartData = null; chartState = null; chartErase = '';
  editShown(false);
}
function editShown(on) {
  $('editRow').classList.toggle('on', on);
  const forChart = !!(origFile && isChart(origFile));
  $('editBtn').textContent = '✂ Remove parts…';
  const n = svgGone ? svgGone.size : 0, styled = file && file._styled, edited = n > 0 || !!styled || !!chartState;
  const notes = [];
  if (n) notes.push(`${n} shape${n === 1 ? '' : 's'} removed`);
  if (styled) notes.push(styled);
  $('editNote').textContent = notes.length ? notes.join(', ') : chartState ? 'Parts of the chart erased' : '';
  $('editUndo').style.display = edited ? '' : 'none';
  pickShown();
  densityShown();
  partsShown();
}
function chartView(j) {          // inspect's chart answer, with the erased parts left out
  if (!chartState || !chartData || !window.Editor) return j;
  const s = Editor.chartSummary(chartData, chartState);
  return s ? Object.assign({}, j, { chart_box: s.box, thumb: s.thumb, chart_colors: s.colors }) : j;
}
function chartEdited(st) {
  chartState = st.state; chartErase = st.text;
  const s = chartState ? Editor.chartSummary(chartData, chartState) : null;
  unsetChartColors();
  showChart({ chart_box: s ? s.box : chartData._box, thumb: s ? s.thumb : chartData._thumb, chart_colors: s ? s.colors : chartData._colors });
  result = null; workChanged();
}
async function svgEdited(st) {
  svgGone = st.gone; svgStyle = null;
  const f = svgGone.size ? new File([st.text], origFile.name, { type: 'image/svg+xml' }) : origFile;
  f._chart = false;
  file = f; result = null; workChanged();
  await showThumb(f);
  editShown(true);
  inspect();
}
$('editBtn').onclick = async () => {
  if (!file || !window.Editor) return;
  try {
    if (chart && chartData) {
      Editor.chart({ data: chartData, state: chartState, done: chartEdited });
    } else {
      if (svgText === null) svgText = await origFile.text();
      Editor.svg({ text: svgText, name: origFile.name, gone: svgGone, styles: false, done: svgEdited });
    }
  } catch (e) { setMsgs([['err', 'Could not open the editor: ' + esc(e.message)]]); }
};
// SVG tools next to "Remove parts": "Group into parts" (parts.py) regroups the drawing by parts
// (petal, leaf...), "Clean up for embroidery" (cleanup.py) joins specks and slivers to their
// neighbours and moves the colours to real threads. The result becomes the file (a new pick);
// it remembers the file it was made from (_prev) and what was done (_done), so "Undo" steps back
// and "⬇ SVG" saves it. The editor's "Select same part" then picks a whole part.
const SVG_TOOLS = {
  parts: { btn: 'partsBtn', busy: '🧩 Grouping…', suffix: '_parts', label: 'Parts',
           call: f => api.parts(f), note: j => `grouped into ${j.parts} parts` },
  clean: { btn: 'cleanBtn', busy: '🧹 Cleaning up…', suffix: '_clean', label: 'Clean-up',
           call: f => api.cleanup(f, { size: Number($('opt_size') && $('opt_size').value) || 95,
                                       threads: ($('opt_threads') && $('opt_threads').value !== 'design') ? $('opt_threads').value : 'madeira-polyneon' }),
           note: () => 'cleaned up for embroidery' },
};
function svgDone(o) { const d = []; for (let f = o; f && f._done; f = f._prev) d.unshift(f._done); return d; }
function partsShown() {
  const o = origFile, svg = !!(o && !isChart(o) && !o._pes), made = !!(o && o._prev);
  const done = o ? svgDone(o) : [];
  for (const [k, t] of Object.entries(SVG_TOOLS)) $(t.btn).style.display = svg && !done.some(d => d.tool === k) ? '' : 'none';
  $('partsUndo').style.display = made ? '' : 'none';
  $('partsNote').textContent = made ? done.map(d => d.note).join(', ').replace(/^./, c => c.toUpperCase()) : '';
  $('partsDl').style.display = made ? '' : 'none';
}
for (const [k, t] of Object.entries(SVG_TOOLS)) $(t.btn).onclick = async () => {
  if (!origFile || isChart(origFile)) return;
  const b = $(t.btn), was = b.textContent;
  b.disabled = true; b.textContent = t.busy;
  try {
    const src = origFile;
    const j = await t.call(src);
    const name = src.name.replace(/\.svg$/i, '') + t.suffix + '.svg';
    const f = new File([j.svg], name, { type: 'image/svg+xml' });
    f._prev = src; f._done = { tool: k, note: t.note(j) };
    await pick(f);
    setMsgs((j.notes || []).map(n => ['ok', t.label + ': ' + esc(n)]));
  } catch (e) { setMsgs([['err', `${t.label}: ` + esc(e.message)]]); }
  finally { b.disabled = false; b.textContent = was; partsShown(); }
};
$('partsDl').onclick = () => {
  const o = origFile;
  if (!o || !o._prev) return;
  const a = document.createElement('a'), u = URL.createObjectURL(o);
  a.href = u; a.download = o.name; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(u), 10000);
};
$('partsUndo').onclick = () => { if (origFile && origFile._prev) pick(origFile._prev); };

$('editUndo').onclick = () => {
  if (chart && chartData) chartEdited({ state: null, text: '' });
  else svgEdited({ gone: new Set(), text: svgText });
};

// ------------------------------------------------------------------ thread colours by eyedropper
// The user picks the thread colours on the drawing (editor.js Editor.picker): sent as pick_colors,
// every colour area is then sewn in the nearest picked thread instead of the automatic choice.
// "Tatami density" next to the style: a slider for the row spacing of the tatami blocks chosen with
// Stitch styles (--density) and of the soft tatami base under the hatching (--base-spacing). It
// writes the same fields as "Fine-tune the style", so they stay in step.
const DENSITY_MM = [0.25, 0.9];             // closest / farthest rows the slider offers
const BASE_DEFAULT = { light: 0.55, dense: 0.35 };   // handfill base types: spacing when the field is empty
function densityRows() {
  const rows = [];
  const styled = (file && file._styled) || '';
  if (/\b(tatami|satin)\b/.test(styled) && $('opt_density'))
    rows.push({ id: 'opt_density', label: 'Tatami density (the blocks in tatami / satin)', def: 0.4 });
  const base = $('opt_base'), f = base && base.closest('.field');
  if (base && base.value !== 'none' && f && f.style.display !== 'none' && $('opt_base_spacing'))
    rows.push({ id: 'opt_base_spacing', label: styled ? 'Soft tatami density (under the hatching)' : 'Soft tatami density',
                def: BASE_DEFAULT[base.value] || 0.55 });
  return rows;
}
function densityShown() {
  const box = $('densityBox');
  if (!box) return;
  const rows = densityRows();
  box.innerHTML = '';
  for (const r of rows) {
    const src = $(r.id), cur = src.value === '' ? r.def : Number(src.value);
    const w = document.createElement('div'); w.className = 'field';
    w.innerHTML = `<label for="${r.id}_rng">${esc(r.label)}</label>
      <div class="dens"><small>lighter</small><input type="range" id="${r.id}_rng" min="${DENSITY_MM[0]}" max="${DENSITY_MM[1]}" step="0.05"><small>denser</small><b></b></div>
      <div class="hint">Rows <span></span> mm apart. Closer rows cover the fabric better but add stitches; 0.4 mm is a usual machine tatami.</div>`;
    const rng = w.querySelector('input'), out = w.querySelector('b'), mm = w.querySelector('.hint span');
    const show = v => { out.textContent = Number(v).toFixed(2) + ' mm'; mm.textContent = Number(v).toFixed(2); };
    rng.value = Math.min(DENSITY_MM[1], Math.max(DENSITY_MM[0], cur)); show(cur);
    rng.addEventListener('input', () => {
      src.value = rng.value; show(rng.value);
      src.dispatchEvent(new Event('input', { bubbles: true }));    // "Changed by hand" note, saved options
    });
    box.appendChild(w);
  }
}

function pickShown() {
  const on = $('editRow').classList.contains('on') && !!origFile && !isChart(origFile) && !(file && file._pes);
  $('pickRow').classList.toggle('on', on);
  const n = pickedColours.length;
  $('pickSw').innerHTML = pickedColours.map(c => `<i style="background:${esc(c)}" title="${esc(c)}"></i>`).join('');
  $('pickNote').textContent = n ? `${n} thread ${colWord(n)} picked: each part is sewn in the nearest one` : '';
  $('pickBtn').textContent = n ? '💧 Change picked colours…' : '💧 Pick thread colours…';
  $('pickAuto').style.display = n ? '' : 'none';
  pickFields();
}
// while colours are picked the colour counts are not used: their fields say so
function pickFields() {
  for (const name of ['colors', 'crewel_colors', 'jacobean_colors']) {
    const el = $('opt_' + name);
    if (!el) continue;
    const f = el.closest('.field'), on = pickedColours.length > 0 && !chart;
    el.disabled = on;
    f.title = on ? 'Your picked thread colours are used (💧 under the picture)' : '';
    f.style.opacity = on ? '.55' : '';
  }
}
function pickSet(list) {
  pickedColours = list; result = null; varReset(); pickShown(); workChanged();
  setMsgs([['ok', list.length ? `${list.length} thread ${colWord(list.length)} picked. Press Convert to sew with them.`
                              : 'The converter chooses the thread colours again. Press Convert.']]);
}
$('pickBtn').onclick = async () => {
  if (!file || !window.Editor || !Editor.picker) return;
  try { Editor.picker({ text: await file.text(), picked: pickedColours, done: pickSet }); }
  catch (e) { setMsgs([['err', 'Could not open the colour picker: ' + esc(e.message)]]); }
};
$('pickAuto').onclick = () => pickSet([]);

// ------------------------------------------------------------------ chart bigger than the hoop
// A frame the size of the hoop is dragged over the chart picture; only the cells inside it are
// sewn (option chart_region, in chart cells). Dragging its corner makes it bigger or smaller:
// the part always fills the hoop, so a bigger part means smaller crosses, from the "cross size"
// setting (2 mm) down to CROSS_MIN.
const CROSS_MIN = 1.0;
let chart = null;          // {box: [x0, y0, w, h] stitched area in chart cells, fx, fy: frame corner in it, c: cross mm}
function showChart(j) {
  chartColors = j.chart_colors || null;
  setChartColors();
  chart = { box: j.chart_box, fx: 0, fy: 0, c: crossMax() };
  $('chartImg').onload = () => { chart.c = crossMax(); centerFrame(); chartLayout(); };
  $('chartImg').src = j.thumb;
  $('chartPick').classList.add('on');
  pictureShown(true);
  editShown(!!chartData);
  applyMode();
}
// Charts: the "Thread colours" field shows the chart's own number of colours after upload (all
// colours kept). A smaller number typed there merges similar threads down to it (sent as chart_colors).
// The SVG value of the field is kept aside and comes back when an SVG is picked again.
function setChartColors() {
  const el = $('opt_colors');
  if (!el || !chartColors) return;
  if (svgColors === null) svgColors = el.value;
  el.value = chartColors; el.max = chartColors; el.min = '1';
  const adv = $('opt_chart_colors');                   // the same thing; one field is enough
  if (adv) adv.closest('.field').style.display = 'none';
}
function unsetChartColors() {
  chartColors = null;
  const el = $('opt_colors');
  if (el) { el.removeAttribute('max'); if (svgColors !== null) el.value = svgColors; }
  svgColors = null;
  const adv = $('opt_chart_colors');
  if (adv) { adv.value = 0; adv.closest('.field').style.display = ''; }
}
function field() { const [W, H] = hoopField(); return [W - 2 * MARGIN, H - 2 * MARGIN]; }
function crossMax() { return Math.max(CROSS_MIN, Number($('opt_cross') && $('opt_cross').value) || 2); }
function capAt(c) { const [w, h] = field(); return [Math.max(1, Math.floor(w / c + 1e-6)), Math.max(1, Math.floor(h / c + 1e-6))]; }
// smallest useful cross: below it the frame would already hold the whole chart
function crossLow() { const [w, h] = field(); return Math.min(crossMax(), Math.max(CROSS_MIN, Math.min(w / chart.box[2], h / chart.box[3]))); }
function clampCross() { chart.c = Math.min(crossMax(), Math.max(crossLow(), chart.c)); }
function chartBig() { const [cw, ch] = capAt(crossMax()); return chart.box[2] > cw || chart.box[3] > ch; }
function chartFitValue() { return document.querySelector('input[name=chartFit]:checked').value; }
function partMode() { return chartBig() && chartFitValue() === 'part'; }
// hoopings a chart needs with crosses of c mm (as hooping.py cuts it: margin on every side, one ring of shared crosses)
function hoopCount(c) {
  const [W, H] = hoopField(), m = Number($('opt_hoop_margin') && $('opt_hoop_margin').value) || 5;
  const lc = Math.floor((W - 2 * m) / c + 1e-6) - 1, lr = Math.floor((H - 2 * m) / c + 1e-6) - 1;
  if (chart.box[2] <= lc + 1 && chart.box[3] <= lr + 1) return [1, 1];
  return [Math.max(1, Math.ceil(chart.box[2] / lc - 1e-9)), Math.max(1, Math.ceil(chart.box[3] / lr - 1e-9))];
}
// separate squares a chart needs with crosses of c mm (as tiles.py cuts it: 1 mm free, seam allowance on every side)
function tileCount(c) {
  const [W, H] = hoopField(), s = Number($('opt_tile_seam') && $('opt_tile_seam').value) || 7;
  const lim = Math.max(4, Math.floor((Math.min(W, H) - 2 - 2 * s) / c + 1e-6));
  const tx = Math.max(1, Math.ceil(chart.box[2] / lim - 1e-9)), ty = Math.max(1, Math.ceil(chart.box[3] / lim - 1e-9));
  return [tx, ty, Math.ceil(Math.max(chart.box[2] / tx, chart.box[3] / ty) - 1e-9)];
}
function frameSize() { const [cw, ch] = capAt(chart.c); return [Math.min(cw, chart.box[2]), Math.min(ch, chart.box[3])]; }
function centerFrame() {
  const [fw, fh] = frameSize();
  chart.fx = Math.max(0, Math.round((chart.box[2] - fw) / 2)); chart.fy = Math.max(0, Math.round((chart.box[3] - fh) / 2));
}
function clampFrame() {
  const [fw, fh] = frameSize();
  chart.fx = Math.min(Math.max(0, chart.fx), chart.box[2] - fw); chart.fy = Math.min(Math.max(0, chart.fy), chart.box[3] - fh);
}
function partCross() { return Math.floor(chart.c * 100 + 1e-6) / 100; }   // what is sent: never larger than shown
function chartLayout() {
  if (!chart) return;
  workChanged();
  clampCross();
  const big = chartBig(), part = partMode(), cmax = crossMax();
  const [W, H] = hoopField();
  const [cw, ch] = capAt(cmax);
  // the whole chart is sized to --size (longest side), like the converter does
  const fitWhole = Math.min(cmax, (Number($('opt_size').value) || Math.min(W, H) - 2 * MARGIN) / Math.max(chart.box[2], chart.box[3]));
  const [fw, fh] = frameSize();
  $('chartFit').style.display = big ? '' : 'none';
  $('cfPart').textContent = `Sew a part of the chart: ${fw} × ${fh} crosses of ${fmt(partCross(), 2)} mm`;
  $('cfWhole').textContent = `Sew the whole chart with smaller crosses (about ${fmt(fitWhole, 2)} mm)`;
  const [hx, hy] = hoopCount(cmax);
  $('cfHoop').textContent = `Sew the whole chart in ${hx * hy} hoopings (${hx} × ${hy}) with crosses of ${fmt(cmax)} mm`;
  const [tx, ty, tc] = tileCount(cmax);
  $('cfTiles').textContent = `Sew the whole chart as ${tx * ty} separate squares (${tx} × ${ty}, ${fmt(tc * cmax, 0)} mm each), join them by hand`;
  for (const id of ['opt_hoopings', 'opt_tiles']) if ($(id)) $(id).closest('.field').style.display = 'none';
  $('cfTools').style.display = part ? '' : 'none';
  $('capHint').textContent = part ? 'Drag the frame to choose the part; tap the picture outside it to choose another file'
                                  : 'Tap the picture to choose another file';
  $('chartHint').textContent = big
    ? `The chart is ${chart.box[2]} × ${chart.box[3]} crosses; the hoop holds ${cw} × ${ch} crosses of ${fmt(cmax)} mm. `
      + (part ? `Drag the frame's corner: a bigger part gets smaller crosses (down to ${fmt(Math.max(CROSS_MIN, crossLow()), 2)} mm), a smaller part bigger ones (up to ${fmt(cmax)} mm).` : '')
    : `The whole chart fits the hoop with crosses of ${fmt(cmax)} mm.`;
  const img = $('chartImg'), s = img.clientWidth / chart.box[2];
  const fr = $('hoopFrame'), sh = [0, 1, 2, 3].map(i => $('sh' + i));
  if (!part) { fr.style.display = 'none'; sh.forEach(e => (e.style.display = 'none')); }
  else {
    clampFrame();
    const L = chart.fx * s, T = chart.fy * s, R = (chart.fx + fw) * s, B = (chart.fy + fh) * s, IW = img.clientWidth, IH = img.clientHeight;
    Object.assign(fr.style, { display: '', left: L + 'px', top: T + 'px', width: (R - L) + 'px', height: (B - T) + 'px' });
    const box = (e, l, t, w, h) => Object.assign(e.style, { display: '', left: l + 'px', top: t + 'px', width: Math.max(0, w) + 'px', height: Math.max(0, h) + 'px' });
    box(sh[0], 0, 0, IW, T); box(sh[1], 0, B, IW, IH - B); box(sh[2], 0, T, L, B - T); box(sh[3], R, T, IW - R, B - T);
    $('cfPos').textContent = `columns ${chart.box[0] + chart.fx + 1}–${chart.box[0] + chart.fx + fw}, rows ${chart.box[1] + chart.fy + 1}–${chart.box[1] + chart.fy + fh} · ${fmt(fw * partCross(), 0)} × ${fmt(fh * partCross(), 0)} mm`;
    $('cfCross').textContent = `${fmt(partCross(), 2)} mm`;
  }
  if ($('opt_chart_region')) $('opt_chart_region').value = part ? `${chart.box[0] + chart.fx},${chart.box[1] + chart.fy},${fw},${fh}` : '';
}
function setCross(c, anchor) {     // anchor: keep this chart point (cells) under the same spot of the frame
  const [fw0, fh0] = frameSize();
  const ax = anchor ? anchor[0] : 0, ay = anchor ? anchor[1] : 0;
  chart.c = c; clampCross();
  const [fw, fh] = frameSize();
  chart.fx = Math.round(chart.fx + (fw0 - fw) * ax); chart.fy = Math.round(chart.fy + (fh0 - fh) * ay);
  chartLayout();
}
(() => {
  const fr = $('hoopFrame'), hd = $('hoopHandle');
  let start = null, rs = null;
  fr.addEventListener('pointerdown', e => {
    if (e.target === hd) return;
    fr.setPointerCapture(e.pointerId); fr.classList.add('drag');
    start = { x: e.clientX, y: e.clientY, fx: chart.fx, fy: chart.fy };
  });
  fr.addEventListener('pointermove', e => {
    if (!start) return;
    const s = $('chartImg').clientWidth / chart.box[2];
    chart.fx = Math.round(start.fx + (e.clientX - start.x) / s); chart.fy = Math.round(start.fy + (e.clientY - start.y) / s);
    chartLayout();
  });
  const end = () => { start = null; fr.classList.remove('drag'); };
  fr.addEventListener('pointerup', end); fr.addEventListener('pointercancel', end);
  // corner handle: the frame grows or shrinks from its top-left corner, the cross size follows
  hd.addEventListener('pointerdown', e => {
    e.stopPropagation(); hd.setPointerCapture(e.pointerId);
    const r = fr.getBoundingClientRect();
    rs = { x: e.clientX, y: e.clientY, w: r.width, h: r.height, c: chart.c, fx: chart.fx, fy: chart.fy };
  });
  hd.addEventListener('pointermove', e => {
    if (!rs) return;
    const k = Math.max(0.05, ((rs.w + e.clientX - rs.x) / rs.w + (rs.h + e.clientY - rs.y) / rs.h) / 2);
    chart.fx = rs.fx; chart.fy = rs.fy;
    chart.c = rs.c / k; clampCross(); chartLayout();
  });
  const rend = () => { rs = null; };
  hd.addEventListener('pointerup', rend); hd.addEventListener('pointercancel', rend);
  hd.addEventListener('click', e => e.stopPropagation());
  // mouse wheel over the frame, two-finger pinch on the picture: same, around the centre
  fr.addEventListener('wheel', e => { e.preventDefault(); setCross(chart.c * Math.exp(e.deltaY * 0.0015), [0.5, 0.5]); }, { passive: false });
  const touches = new Map(); let pinch0 = null;
  $('chartBox').addEventListener('pointerdown', e => { if (e.pointerType === 'touch') touches.set(e.pointerId, [e.clientX, e.clientY]); });
  $('chartBox').addEventListener('pointermove', e => {
    if (!touches.has(e.pointerId)) return;
    touches.set(e.pointerId, [e.clientX, e.clientY]);
    if (touches.size !== 2 || !partMode()) return;
    const [a, b] = [...touches.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
    if (!pinch0) { pinch0 = { d, c: chart.c }; start = null; return; }
    setCross(pinch0.c * pinch0.d / Math.max(10, d), [0.5, 0.5]);
  });
  const tend = e => { touches.delete(e.pointerId); if (touches.size < 2) pinch0 = null; };
  $('chartBox').addEventListener('pointerup', tend); $('chartBox').addEventListener('pointercancel', tend);
  fr.addEventListener('keydown', e => {
    if (e.key === '+' || e.key === '=') { e.preventDefault(); setCross(chart.c - 0.05, [0.5, 0.5]); return; }
    if (e.key === '-' || e.key === '_') { e.preventDefault(); setCross(chart.c + 0.05, [0.5, 0.5]); return; }
    const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
    if (!d) return;
    e.preventDefault(); const k = e.shiftKey ? 10 : 1;
    chart.fx += d[0] * k; chart.fy += d[1] * k; chartLayout();
  });
  $('cfBigger').onclick = () => setCross(chart.c - 0.1, [0.5, 0.5]);
  $('cfSmaller').onclick = () => setCross(chart.c + 0.1, [0.5, 0.5]);
  document.querySelectorAll('input[name=chartFit]').forEach(r => r.addEventListener('change', chartLayout));
  new ResizeObserver(chartLayout).observe($('chartImg'));
  ['hoop', 'hoopW', 'hoopH'].forEach(id => $(id).addEventListener('input', () => { if (chart) { clampFrame(); chartLayout(); } }));
})();

// ------------------------------------------------------------------ convert
// one conversion with the options on the form; the busy veil shows `what` and the seconds
async function convertNow(what = 'Converting…') {
  if (chart) chartLayout();               // writes the chosen part into the options
  // sketch embroidery is drawn for one size: another size, another drawing (unless parts were removed from it by hand)
  if (file._sketch && file === origFile && file._sketch !== Number($('opt_size').value)) { await tracePicture(file._pic); sizeTouched = true; }
  const opts = collect();
  opts.chart_erase = chart ? chartErase : '';
  opts.cross_as = crossAsText();
  store('opts', Object.assign({}, opts, { chart_region: '', chart_erase: '', cross_as: '', pick_colors: '', _style: styleId }, chart && svgColors !== null ? { colors: Number(svgColors) || null, chart_colors: 0 } : {}));
  if (chart && partMode()) opts.cross = partCross();   // the part fills the hoop with the frame's cross size
  $('busy').classList.add('on');
  const t0 = Date.now();
  let t1 = BROWSER && !pyReady ? 0 : t0;     // conversion time excludes loading the program
  const tick = setInterval(() => {
    if (!t1 && pyReady) t1 = Date.now();
    $('busyText').textContent = !t1 ? (pyLoad || 'Loading the program…')
      : `${what.replace(/…$/, '')}… ${Math.round((Date.now() - t1) / 1000)} s`;
  }, 500);
  try {
    const j = await api.convert(file, opts);
    j.secs = (Date.now() - (t1 || t0)) / 1000;
    return j;
  } finally {
    clearInterval(tick); $('busyText').textContent = 'Converting…';
    $('busy').classList.remove('on');
  }
}
$('go').onclick = async () => {
  if (!file) return;
  $('go').disabled = true; varReset();      // the variants were of the settings before
  try { showResult(await convertNow()); }
  catch (e) { setMsgs([['err', e.message]]); }
  finally { $('go').disabled = false; moreButton(); }
};

// ------------------------------------------------------------------ more variants (à la Jacobean)
// Each press converts again with the next "Random pattern variant" number: the fillings go to
// other colours (trellis here, seeding there...). Every variant is kept with a small picture;
// a tap on one shows it again (ready to download) and puts its number back in the form.
let variants = [];                        // [{seed, result}] for the loaded drawing
function moreUsable() { return !!(file && !file._pes && !isChart(file) && mode() === 'jacobean' && $('opt_seed')); }
function moreButton() {
  const on = moreUsable();
  $('moreVar').hidden = !on;
  $('moreVar').disabled = !on || $('go').disabled;
  $('varPanel').hidden = !on || !variants.length;
}
function seedNow() { const v = Number($('opt_seed').value); return Number.isFinite(v) && $('opt_seed').value !== '' ? Math.round(v) : 1; }
function varCard(v) {
  const b = document.createElement('button');
  b.type = 'button'; b.dataset.seed = v.seed;
  const s = v.result.stats || {};
  b.innerHTML = `<img alt="" src="${v.img}"><b>Variant ${v.seed}</b><small>${s.jumps != null ? s.jumps + (s.jumps === 1 ? ' trim' : ' trims') : ''}</small>`;
  b.title = 'Show this variant again';
  b.onclick = () => {
    if ($('go').disabled) return;
    $('opt_seed').value = v.seed;
    store('opts', Object.assign(load('opts') || {}, { seed: v.seed }));
    showResult(v.result);
    varMark(v.seed);
  };
  return b;
}
function varMark(seed) { $('varGrid').querySelectorAll('button').forEach(x => x.classList.toggle('on', Number(x.dataset.seed) === seed)); }
function varKeep(seed, j) {
  if (variants.some(v => v.seed === seed)) return;
  const v = { seed, result: j, img: snapshot() };
  variants.push(v);
  $('varGrid').appendChild(varCard(v));
}
$('moreVar').onclick = async () => {
  if (!moreUsable() || $('go').disabled) return;
  const want = file;
  // the result on screen is the first variant, when it is à la Jacobean with the number in the form
  if (result && !variants.length && result.options && result.options.mode === 'jacobean' && !result.viewed)
    varKeep(Number(result.options.seed) || seedNow(), result);
  const used = new Set(variants.map(v => v.seed));
  let seed = seedNow() + 1;
  while (used.has(seed)) seed++;
  $('opt_seed').value = seed;
  $('go').disabled = true; moreButton();
  try {
    const j = await convertNow(`Variant ${seed}…`);
    if (file !== want) return;
    showResult(j);
    varKeep(seed, j);
    varMark(seed);
  } catch (e) { setMsgs([['err', e.message]]); }
  finally { $('go').disabled = false; moreButton(); }
};
function varReset() { variants = []; $('varGrid').innerHTML = ''; moreButton(); }

// ------------------------------------------------------------------ every style at once
// The loaded drawing is converted in every drawing style, one after another; each result is shown
// as it comes and kept with a small picture. A tap on a picture chooses that style and its result
// (ready to download); nothing is converted again.
let allRun = null;                        // {stop, results: {style id: result}}
function allUsable() { return !!(file && !file._pes && !isChart(file)); }
function allButton() {
  $('tryAll').disabled = !allUsable() && !allRun;
  $('tryAll').textContent = allRun ? '■ Stop trying styles' : '▦ Try every style on my drawing';
}
function snapshot() {                     // the embroidery preview as a small picture
  const cv = $('cv'), k = 240 / Math.max(cv.width, cv.height), c = document.createElement('canvas');
  c.width = Math.round(cv.width * k); c.height = Math.round(cv.height * k);
  c.getContext('2d').drawImage(cv, 0, 0, c.width, c.height);
  return c.toDataURL('image/jpeg', .85);
}
function allCard(st) {
  const b = document.createElement('button');
  b.type = 'button'; b.className = 'wait'; b.dataset.style = st.id; b.title = st.about;
  b.innerHTML = `<img alt=""><b>${esc(st.name)}</b><small>waiting</small>`;
  b.onclick = () => {
    const j = allRun ? null : (allResults[st.id] || null);
    if (!j) return;
    applyStyle(st.id);
    showResult(j);
    $('allGrid').querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b));
  };
  return b;
}
let allResults = {};
$('tryAll').onclick = async () => {
  if (allRun) { allRun.stop = true; $('allState').textContent = 'Stopping after this style…'; return; }
  if (!allUsable()) return;
  const list = styles.filter(s => s.kind === 'svg'), keep = styleId, want = file;
  allRun = { stop: false }; allResults = {}; allButton();
  if (view === 'route') setView('thread');    // the pictures show the embroidery, not the route
  $('go').disabled = true;
  $('allPanel').hidden = false;
  const grid = $('allGrid'); grid.innerHTML = '';
  const cards = {};
  for (const st of list) grid.appendChild(cards[st.id] = allCard(st));
  $('allPanel').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  let n = 0;
  for (const st of list) {
    if (allRun.stop || file !== want) break;
    n++;
    $('allState').textContent = `${n} of ${list.length}: ${st.name}… Crewel and à la Jacobean take longest.`;
    const card = cards[st.id];
    card.querySelector('small').textContent = 'converting…';
    applyStyle(st.id);
    try {
      const j = await convertNow(`${st.name} (${n} of ${list.length})…`);
      if (file !== want) break;
      allResults[st.id] = j;
      showResult(j);
      card.querySelector('img').src = snapshot();
      const s = j.stats || {};
      card.querySelector('small').textContent = [s.stitches != null ? int(s.stitches) + ' stitches' : '',
        s.jumps != null ? s.jumps + (s.jumps === 1 ? ' trim' : ' trims') : ''].filter(Boolean).join(' · ');
    } catch (e) {
      card.classList.add('fail'); card.querySelector('small').textContent = 'failed: ' + e.message.slice(0, 60);
    }
    card.classList.remove('wait');
  }
  const stopped = allRun.stop, done = Object.keys(allResults).length;
  allRun = null; allButton(); $('go').disabled = false; moreButton();
  for (const c of grid.querySelectorAll('button.wait')) c.querySelector('small').textContent = 'not converted';
  // back to the style chosen before, with its result when there is one
  applyStyle(keep);
  if (allResults[keep]) { showResult(allResults[keep]); cards[keep].classList.add('on'); }
  $('allState').textContent = (stopped ? 'Stopped. ' : '') + `${done} style(s) converted. Tap a picture to choose that style: ` +
    'its embroidery opens above, ready to download.';
  if (file === want) allSave(list, cards);
};

function showResult(j, restored) {
  result = j; workChanged();
  if (j.thread_svg && tapShapes && tapText !== j.thread_svg) tapLoad(j.thread_svg);
  tapShow();
  $('empty').style.display = 'none';
  const n = j.path.x.length;
  $('prog').max = n; $('prog').value = n; $('prog').disabled = false; $('play').disabled = false;
  $('dlPes').disabled = false; $('dlPng').disabled = false; $('clearResult').disabled = false;
  dlLabel(); packButton();
  maskImg = null;
  if (j.mask) { maskImg = new Image(); maskImg.onload = draw; maskImg.src = j.mask; }
  showStats(); resetView(); draw();
  if (restored) { showColours(); return; }   // brought back after a reload: colours/order are in it already
  colourStart();
  // on a phone the preview is below the settings: bring it into view
  if (window.matchMedia("(max-width: 900px)").matches) $("stage").scrollIntoView({ behavior: "smooth", block: "start" });
}

// ------------------------------------------------------------------ PES viewer
async function viewPes(f) {
  $('busy').classList.add('on');
  const tick = setInterval(() => { $('busyText').textContent = BROWSER && !pyReady ? (pyLoad || 'Loading the program…') : 'Reading the PES…'; }, 300);
  try {
    const j = await api.view(f);
    if (f !== file) return;                  // another file was picked meanwhile
    showResult(j);
  } catch (e) {
    if (f === file) setMsgs([['err', 'Could not read the PES file: ' + esc(e.message)]]);
  } finally {
    clearInterval(tick); $('busyText').textContent = 'Converting…';
    $('busy').classList.remove('on');
  }
}
function showPesStats() {
  const s = result.stats, [bw, bh] = s.bbox_mm, [W, H] = hoopField();
  const minutes = s.stitches / 600 + s.trims * 0.1 + s.color_changes * 0.5;
  const tiles = [
    [`${fmt(bw)} × ${fmt(bh)}`, 'size, mm'],
    [int(s.stitches), 'stitches'],
    [result.path.palette.map(h => `<i class="sw" style="background:${h}"></i>`).join(''), `${s.colors} thread ${colWord(s.colors)}, in sewing order`],
    [int(s.color_changes), 'colour changes'],
    [int(s.trims), 'trims'],
    [int(s.jumps), 'jumps' + (s.loose_jumps ? ` (${s.loose_jumps} without a trim)` : '')],
    [`${fmt(s.min_len)} / ${fmt(s.median_len)} / ${fmt(s.max_len)}`, 'stitch min / median / max, mm'],
    [int(s.short_lt_1mm), 'stitches shorter than 1 mm'],
    [fmt(s.total_m, 1), 'thread on top, m'],
    [`≈ ${Math.max(1, Math.round(minutes))} min`, 'sewing time (600 st/min)'],
  ];
  if (s.stops) tiles.push([int(s.stops), 'machine stops']);
  const rows = s.threads.map(t => `<tr><td>${t.n}</td><td><i class="sw" style="background:${t.hex}"></i></td>`
    + `<td>${t.number ? `<b>${esc(t.number)}</b> ` : ''}${esc(t.name || '—')}</td><td>${esc(t.brand)}</td>`
    + `<td>${int(t.stitches)}</td><td>${fmt(t.length_m, 1)}</td></tr>`).join('');
  $('stats').innerHTML = tiles.map(([b, t]) => `<div class="stat"><b>${b}</b><span>${t}</span></div>`).join('')
    + `<div style="grid-column:1/-1;overflow-x:auto"><table class="parts"><tr><th>#</th><th>colour</th><th>thread in the file</th>`
    + `<th>chart</th><th>stitches</th><th>thread, m</th></tr>${rows}</table>`
    + `<div class="hint">Thread names and numbers are as saved in the file; screen colours are approximate.</div></div>`;
  const msgs = [['ok', `PES ${s.version ? 'version ' + esc(s.version) + ' ' : ''}file${s.name && s.name !== 'Untitled' ? ` “${esc(s.name)}”` : ''}: shown as it is, nothing was changed. To save it in another format (DST, JEF…), pick the format under the result and press Download.`]];
  if (bw > W || bh > H) msgs.push(['err', `The ${fmt(bw)}×${fmt(bh)} mm design does not fit the ${W}×${H} mm hoop chosen in Settings.`]);
  else msgs.push(['ok', `Fits the ${W}×${H} mm hoop chosen in Settings.`]);
  if (s.loose_jumps) msgs.push(['warn', `${s.loose_jumps} jump(s) without a trim: the thread stays across the fabric and is cut by hand. Red dashes on the route.`]);
  if (s.trims > 10) msgs.push(['warn', `Many trims (${s.trims}).`]);
  if (s.max_len > 7) msgs.push(['warn', `${int(s.long_gt_7mm)} stitch(es) longer than 7 mm: they can snag.`]);
  if (s.spots_hit_6plus) msgs.push(['warn', `${int(s.spots_hit_6plus)} spot(s) where the needle goes in 6 or more times (up to ${s.needle_hits_max}): fine for knots and crosses, elsewhere it can break the thread.`]);
  setMsgs(msgs);
}

function colWord(n) { return n === 1 ? 'colour' : 'colours'; }
function esc(t) { return String(t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]); }
function setMsgs(list) { $('msgs').innerHTML = list.map(([c, t]) => `<li class="${c}">${t}</li>`).join(''); }

function showTiles() {
  const hp = result.hoopings, [W, H] = hp.field, parts = hp.parts;
  const st = parts.reduce((a, p) => a + p.stitches, 0);
  const tiles = [
    [int(parts.length), `squares (${hp.grid[0]} × ${hp.grid[1]}) for the ${W}×${H} mm hoop`],
    [`${fmt(hp.side, 1)} mm`, `each square finished; cut ${fmt(hp.side + 2 * hp.seam, 1)} mm`],
    [`${fmt(hp.size_mm[0], 0)} × ${fmt(hp.size_mm[1], 0)}`, 'finished piece, mm'],
    [int(st), 'stitches in all squares'],
    ...(hp.cross_mm ? [[fmt(hp.cross_mm), 'cross size, mm']] : []),
  ];
  const rows = parts.map(p => `<tr><td><b>${esc(p.label)}</b></td><td>${esc(p.file)}</td>`
    + `<td>${p.empty ? 'plain: only the guide' : int(p.stitches)}</td><td>${p.colors}</td><td>${p.design_trims}</td>`
    + `<td><button class="small" data-part="${p.number - 1}">${fmtExt().toUpperCase()}</button></td></tr>`).join('');
  $('stats').innerHTML = tiles.map(([b, t]) => `<div class="stat"><b>${b}</b><span>${t}</span></div>`).join('')
    + `<div style="grid-column:1/-1;overflow-x:auto"><table class="parts"><tr><th>square</th><th>file</th><th>stitches</th>`
    + `<th>thread blocks</th><th>trims</th><th></th></tr>${rows}</table></div>`
    + `<div style="grid-column:1/-1"><a href="${hp.plan}" target="_blank" download="${esc(baseName())}_tiles.png">`
    + `<img src="${hp.plan}" alt="Assembly plan: the squares, their labels and how to sew them together" style="width:100%;border:1px solid #ddd;border-radius:6px"></a>`
    + `<div class="hint">The plan to print: where every square goes and how to join them. It is in the ZIP too.</div></div>`
    + threadTable(parts.flatMap(p => p.threads || []).filter((t, i, a) => a.findIndex(u => u.number === t.number) === i)
      .map((t, i) => ({ ...t, n: i + 1 })));
  $('stats').querySelectorAll('button[data-part]').forEach(b => b.onclick = () => {
    const p = parts[Number(b.dataset.part)];
    exportAndDownload({ pes: p.pes }, p.file.replace(/\.pes$/i, ''));
  });
  const msgs = [['ok', `Done in ${fmt(result.secs, 0)} s. ${parts.length} squares, one ${fmtExt().toUpperCase()} file each, every one on its own piece of fabric. `
    + `Each file ends with a guide in its last thread: the label (A1 is top left) in the seam allowance, the cut line and the seam line. `
    + `Cut the squares on the outer line and sew them together by hand along the seam lines.`]];
  for (const p of parts) if (!p.fits) msgs.push(['err', `Square ${esc(p.label)} is ${fmt(p.bbox_mm[0])}×${fmt(p.bbox_mm[1])} mm and does not fit the ${W}×${H} mm hoop.`]);
  for (const p of parts) if (p.design_trims > 10) msgs.push(['warn', `Square ${esc(p.label)} has ${p.design_trims} jumps with trims.` + (hp.cross_mm ? ' Fewer thread colours means fewer trims.' : '')]);
  for (const n of result.stats.layer_notes || []) msgs.push(['ok', 'Layers: ' + esc(n)]);
  setMsgs(msgs);
}
function showHoopings() {
  const hp = result.hoopings, [W, H] = hp.field, parts = hp.parts;
  const st = parts.reduce((a, p) => a + p.stitches, 0);
  const tiles = [
    [int(parts.length), `hoopings (${hp.grid[0]} × ${hp.grid[1]}) in the ${W}×${H} mm hoop`],
    [`${fmt(hp.size_mm[0], 0)} × ${fmt(hp.size_mm[1], 0)}`, 'whole design, mm'],
    [int(st), 'stitches in all parts'],
    ...(hp.cross_mm ? [[fmt(hp.cross_mm), 'cross size, mm']] : []),
  ];
  const rows = parts.map(p => `<tr><td><b>${p.number}</b></td><td>${esc(p.file)}</td>`
    + `<td>x ${fmt(p.centre[0])}, y ${fmt(p.centre[1])}</td><td>${fmt(p.bbox_mm[0], 0)}×${fmt(p.bbox_mm[1], 0)}</td>`
    + `<td>${p.design_trims}</td><td>${p.checks ? 'closing legs' : p.marks ? '“+” marks' : '—'}</td>`
    + `<td><button class="small" data-part="${p.number - 1}">${fmtExt().toUpperCase()}</button></td></tr>`).join('');
  $('stats').innerHTML = tiles.map(([b, t]) => `<div class="stat"><b>${b}</b><span>${t}</span></div>`).join('')
    + `<div style="grid-column:1/-1;overflow-x:auto"><table class="parts"><tr><th>#</th><th>file</th><th>hoop centre, mm from the top-left corner</th>`
    + `<th>size, mm</th><th>trims</th><th>check at the start</th><th></th></tr>${rows}</table></div>`
    + `<div style="grid-column:1/-1"><a href="${hp.plan}" target="_blank" download="${esc(baseName())}_hoopings.png">`
    + `<img src="${hp.plan}" alt="Plan of the hoopings: order, where the hoop goes, checks" style="width:100%;border:1px solid #ddd;border-radius:6px"></a>`
    + `<div class="hint">The plan to print: sewing order, where the hoop centre goes for each part, and how to check the position. It is in the ZIP too.</div></div>`
    + threadTable(parts.flatMap(p => p.threads || []).filter((t, i, a) => a.findIndex(u => u.number === t.number) === i)
      .map((t, i) => ({ ...t, n: i + 1 })));
  $('stats').querySelectorAll('button[data-part]').forEach(b => b.onclick = () => {
    const p = parts[Number(b.dataset.part)];
    exportAndDownload({ pes: p.pes }, p.file.replace(/\.pes$/i, ''));
  });
  const msgs = [['ok', `Done in ${fmt(result.secs, 0)} s. ${parts.length} hoopings, one ${fmtExt().toUpperCase()} file each, sewn in the order of their numbers. Every part after the first starts with a check of its position and a stop.`]];
  for (const p of parts) if (!p.fits) msgs.push(['err', `Part ${p.number} is ${fmt(p.bbox_mm[0])}×${fmt(p.bbox_mm[1])} mm and does not fit the ${W}×${H} mm hoop. Make the margin smaller.`]);
  for (const p of parts) if (p.design_trims > 10) msgs.push(['warn', `Part ${p.number} has ${p.design_trims} jumps with trims.` + (hp.cross_mm ? ' Fewer thread colours means fewer trims.' : '')]);
  for (const n of result.stats.layer_notes || []) msgs.push(['ok', 'Layers: ' + esc(n)]);
  setMsgs(msgs);
}
// thread brand ("Thread brand"): the threads in sewing order and the spools to buy
function threadTable(threads) {
  if (!threads || !threads.length || !threads[0].brand) return '';
  const buy = new Map();
  for (const t of threads) if (!buy.has(t.number)) buy.set(t.number, t);
  const rows = threads.map(t => `<tr><td>${t.n}</td><td><i class="sw" style="background:${t.design}"></i></td>`
    + `<td><i class="sw" style="background:${t.hex}"></i></td><td><b>${esc(t.number)}</b> ${esc(t.name)}</td>`
    + `<td>${t.delta_e < 3 ? 'very close' : t.delta_e < 7 ? 'close' : 'noticeably different'}</td></tr>`).join('');
  return `<div style="grid-column:1/-1;overflow-x:auto"><table class="parts"><tr><th>#</th><th>design</th>`
    + `<th>thread</th><th>${esc(threads[0].brand)}</th><th>match</th></tr>${rows}</table>`
    + `<div class="hint">To buy: ${buy.size} spool(s) of ${esc(threads[0].brand)}: `
    + [...buy.values()].map(t => `<b>${esc(t.number)}</b> ${esc(t.name)}`).join(', ')
    + '. Screen colours are approximate: check a real shade card.</div></div>';
}
function b64bytes(b64) {
  const bin = atob(b64), u8 = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
  return u8;
}

function showStats() {
  if (result.hoopings) return result.hoopings.tiles ? showTiles() : showHoopings();
  if (result.viewed) return showPesStats();
  const s = result.stats;
  const [bw, bh] = s.bbox_mm;
  const [W, H] = hoopField();
  const fits = (bw <= W && bh <= H);
  const minutes = s.stitches / 600 + s.trims * 0.1 + (s.colors > 1 ? (s.colors - 1) * 0.5 : 0);
  const pal = result.path.palette;
  const tiles = pal ? [
    [int(s.stitches), 'stitches'],
    [pal.map(h => `<i class="sw" style="background:${h}"></i>`).join(''), `${s.colors} thread ${colWord(s.colors)}, in sewing order`],
    [int(s.jumps), 'jumps with trims'],
    [`${fmt(bw)} × ${fmt(bh)}`, 'size, mm'],
    ...(s.crosses ? [[int(s.crosses), `crosses of ${fmt(s.cross_mm)} mm, grid ${s.grid[0]} × ${s.grid[1]}`]] : []),
    s.travel_mm === undefined ? ['–', 'travel, cm'] :
    s.crosses ? [fmt(s.travel_mm / 10, 0), 'travel between pieces, cm, all of it hidden under crosses']
      : [fmt(s.travel_mm / 10, 0), (result.orderReport ? 'travel, cm (in the order of the conversion)' : `travel, cm (${fmt((s.travel_hidden_mm || 0) / 10, 0)} of it under later colours)`)],
    [`${fmt(s.min_len)} / ${fmt(s.median_len)} / ${fmt(s.max_len)}`, 'stitch min / median / max, mm'],
    [`≈ ${Math.max(1, Math.round(minutes))} min`, 'sewing time (600 st/min)'],
  ] : [
    [int(s.stitches), 'stitches'],
    [int(s.jumps), 'jumps and trims'],
    [`${fmt(bw)} × ${fmt(bh)}`, 'size, mm'],
    [fmt(s.total_mm / 1000, 2), 'line length, m'],
    [fmt(s.double_mm / 1000, 2), 'of it double pass, m'],
    [`${int(s.bridges)}`, `bridges (${fmt(s.bridge_mm / 10, 0)} cm)`],
    [`${fmt(s.min_len)} / ${fmt(s.median_len)} / ${fmt(s.max_len)}`, 'stitch min / median / max, mm'],
    [int(s.short_lt_1mm), 'stitches shorter than 1 mm'],
    [`≈ ${Math.max(1, Math.round(minutes))} min`, 'sewing time (600 st/min)'],
  ];
  if (s.stops) tiles.push([int(s.stops), s.patch ? 'machine stops (fabric / backing)' : 'machine stops (appliqué)']);
  if (s.patch) tiles.push([`${fmt(s.patch.size_mm[0])} × ${fmt(s.patch.size_mm[1])}`,
    `patch, mm: ${esc(s.patch.shape)}, ` + ({ fabric: 'fabric appliqué (2 stops: lay the fabric, trim it), border last',
      hooped: 'on the hooped fabric, border last' }[s.patch.base] || 'stitched background first, border last')
    + (s.patch.back ? '; stop before the border: backing under the hoop' : '')]);
  if (s.fillings) tiles.push([int(s.parts), 'parts: ' + Object.entries(s.fillings).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${esc(k)} ${v}`).join(', ')]);
  $('stats').innerHTML = tiles.map(([b, t]) => `<div class="stat"><b>${b}</b><span>${t}</span></div>`).join('')
    + threadTable(s.threads);
  const msgs = [];
  if (!fits) msgs.push(['err', `The ${fmt(bw)}×${fmt(bh)} mm design does not fit the ${W}×${H} mm hoop. Reduce the size.`]);
  if (pal) msgs.push(['ok', `Done in ${fmt(result.secs, 0)} s. ${s.colors} ${colWord(s.colors)}; the machine will stop ${s.colors - 1} time(s) for a thread change. Jumps with trims: ${s.jumps}.`]);
  else if (s.jumps === 0) msgs.push(['ok', `Done in ${fmt(result.secs, 0)} s. No jumps: everything is sewn in one continuous thread.`]);
  else msgs.push(['warn', `Done in ${fmt(result.secs, 0)} s. Jumps with trims: ${s.jumps}. They are shown as red dashes on the route.`]);
  for (const n of s.layer_notes || []) msgs.push(['ok', 'Layers: ' + esc(n)]);
  if (s.outline_threads) {
    const reuse = s.outline_threads - s.outline_threads_new;
    msgs.push(['ok', `Threads: ${s.cross_threads} for the crosses + ${s.outline_threads_new} darker one(s) only for the outline`
      + ` = ${s.cross_threads + s.outline_threads_new} spools` + (reuse ? ` (${reuse} outline thread(s) are threads of the crosses)` : '')
      + `. The outline threads come after all the crosses: stop the machine there to leave the outline out. A spool can come up in the list of thread changes more than once.`]);
  }
  if (s.budget_note) msgs.push(['ok', 'Fewer trims: ' + esc(s.budget_note) + '.']);
  if (s.chart) {
    if (s.chart_style && s.chart_style !== 'cross') msgs.push(['ok', `Chart ${s.chart[0]} × ${s.chart[1]} sewn in ${s.chart_style === 'satin' ? 'satin and tatami' : 'stem stitch with a light fill'}: one chart cell is ${fmt(s.chart_cell_mm, 2)} mm. Touching cells of one colour are merged into smooth areas; single cells are round dots.`]);
    else msgs.push(['ok', `Chart ${s.chart[0]} × ${s.chart[1]}: ${int(s.crosses)} crosses` + (s.back_stitches ? `, ${int(s.back_stitches)} back stitches sewn on top as running stitch` : '')
      + (s.knots ? `, ${int(s.knots)} french knots` : '') + '.']);
    if (s.blends) msgs.push(['ok', `${s.blends} blend(s): every blended cross is sewn with both of its threads, one after the other (Fine-tune: “Blends in charts”).`]);
    if (s.chart_region) msgs.push(['ok', `Part of the chart: columns ${s.chart_region[0] + 1}–${s.chart_region[0] + s.chart_region[2]}, rows ${s.chart_region[1] + 1}–${s.chart_region[1] + s.chart_region[3]}.`]);
    if (s.cross_fitted) msgs.push(['warn', `Crosses were made ${fmt(s.cross_mm, 2)} mm so the chart fits the hoop. A bigger hoop gives bigger crosses (up to the “size of one cross” setting).`]);
    if (s.jumps > 10) msgs.push(['warn', s.chart_style && s.chart_style !== 'cross'
      ? `Many trims (${s.jumps}): every separate motif of a colour (a snowflake, a dot) is sewn on its own. Fewer thread colours means fewer trims; “Remove parts” can leave out small motifs.`
      : `Many trims (${s.jumps}). Fewer thread colours means fewer trims; 6 or fewer colours also gets the best sewing order.`]);
  }
  if (s.stops) msgs.push(['warn', `Appliqué: the machine will stop ${s.stops} time(s) so you can place and trim the fabric. Stops are marked on the route with purple squares.`]);
  setMsgs(msgs);
}

// ------------------------------------------------------------------ thread colours of the result
// Tap a colour above the result to pick another one: the preview changes at once, then the PES
// is rewritten with the new thread (web/core.recolour: same stitches, other colours; with a
// thread brand the nearest thread of that brand). The choices are remembered for the file, so a
// new conversion with other settings gets the same colours (colour as converted -> chosen colour).
let colourSwaps = {}, colourQueue = Promise.resolve();
const lc = h => String(h || '').toLowerCase();
function colourUsable() { return !!(result && !result.hoopings && result.pes && result.stats.threads && result.stats.threads.length); }
function colourBrand() { return result.viewed ? 'design' : (result.options && result.options.threads) || 'design'; }
function colourStart() {
  if (!colourUsable()) { showColours(); return; }
  result.origHex = result.stats.threads.map(t => lc(t.hex));
  result.origDesign = result.stats.threads.map(t => lc(t.design || t.hex));
  result.base = result.origHex.map((h, i) => i);   // place of each thread in the order of the conversion
  result.orderReport = null; orderEdit = null;
  const want = {};
  if (!result.viewed) result.origHex.forEach((h, i) => { if (colourSwaps[h] && colourSwaps[h] !== h) want[i] = colourSwaps[h]; });
  showColours();
  if (Object.keys(want).length) setColours(want, true);
  if (!result.viewed && colourOrder) {               // the sewing order chosen for this drawing before
    const order = orderAgain(colourOrder);
    if (order.some((b, i) => b !== i)) setOrder(order, true);
  }
}
function previewColours(idx, hex) {          // the preview only, while the picker is open
  const P = result.path;
  if (P.palette && P.palette.length === result.stats.threads.length) for (const i of idx) P.palette[i] = hex;
  else if (P.palette) { const old = new Set(idx.map(i => lc(result.stats.threads[i].hex))); P.palette = P.palette.map(h => old.has(lc(h)) ? hex : h); }
  else P.ink = hex;
  draw();
}
function setColours(want, quiet) {           // want: {thread index: '#rrggbb'}
  const r = result;
  colourQueue = colourQueue.then(async () => {
    if (result !== r) return;
    $('colourNote').textContent = 'Changing the colours in the file…';
    try {
      const out = await api.recolour({ pes: r.pes, colours: want, threads: colourBrand() });
      if (result !== r) return;
      r.pes = out.pes;
      out.threads.forEach((t, i) => {
        if (!r.viewed) r.stats.threads[i] = Object.assign({}, r.stats.threads[i], t);
        // a viewed PES keeps its own thread names; a changed thread has a colour only
        else if (i in want) Object.assign(r.stats.threads[i], { hex: t.hex, name: t.name, number: '', brand: '' });
      });
      const P = r.path, hx = r.stats.threads.map(t => t.hex);
      if (P.palette && P.palette.length === hx.length) P.palette = hx.slice();
      else if (P.palette) P.palette = P.palette.map(h => { const i = (r.origHex || []).indexOf(lc(h)); return i >= 0 ? hx[i] : h; });
      else if (new Set(hx.map(lc)).size === 1) P.ink = hx[0];
      for (const i in want) if (r.origHex) colourSwaps[r.origHex[i]] = lc(want[i]);
      showStats(); showColours(); draw(); workChanged();
      if (!quiet) $('colourNote').textContent = colourBrand() !== 'design'
        ? 'Done: the nearest thread of the chosen brand is used, see the list below.' : 'Done: the file to download has the new colours.';
      else $('colourNote').textContent = 'Your colour choices for this drawing were applied again.';
    } catch (e) {
      if (result === r) { $('colourNote').textContent = ''; setMsgs([['err', 'Could not change the colours: ' + esc(e.message)]]); }
    }
  });
  return colourQueue;
}
function showColours() {
  const box = $('colours');
  if (!colourUsable()) { box.style.display = 'none'; box.innerHTML = ''; return; }
  const th = result.stats.threads, groups = new Map();
  th.forEach((t, i) => { const h = lc(t.hex); if (!groups.has(h)) groups.set(h, []); groups.get(h).push(i); });
  box.style.display = '';
  if (orderEdit) { orderUI(box, th); return; }
  box.innerHTML = `<div class="colhead"><b>Thread colours</b><span class="hint">In sewing order. Tap a colour to change it.</span></div><div class="colrow"></div>`
    + `<div class="hint" id="colourNote"></div>` + orderReportHtml();
  const row = box.querySelector('.colrow');
  for (const [h, idx] of groups) {
    const t = th[idx[0]];
    const lab = document.createElement('label');
    lab.className = 'colsw'; lab.style.background = h;
    lab.title = `Thread ${idx.map(i => i + 1).join(', ')}${t.number ? ': ' + t.number : ''}${t.name ? ' ' + t.name : ''} (${h}). Tap to change.`;
    const inp = document.createElement('input');
    inp.type = 'color'; inp.value = h; inp.setAttribute('aria-label', lab.title);
    inp.oninput = () => { if (!result) return; lab.style.background = inp.value; previewColours(idx, inp.value); };
    inp.onchange = () => { if (result && lc(inp.value) !== h) setColours(Object.fromEntries(idx.map(i => [i, inp.value]))); };
    lab.appendChild(inp);
    row.appendChild(lab);
  }
  crossAsUI(box);
  const changed = (result.origHex || []).some((h, i) => lc(th[i].hex) !== h);
  if (changed) {
    const b = document.createElement('button');
    b.className = 'small'; b.type = 'button'; b.textContent = 'Original colours';
    b.title = 'Put back the colours of the conversion';
    b.onclick = () => {
      const want = {};
      result.origHex.forEach((h, i) => { if (lc(th[i].hex) !== h) want[i] = h; colourSwaps[h] = h; });
      setColours(want);
    };
    row.appendChild(b);
  }
  if (groups.size > 1) {
    const b = document.createElement('button');
    b.className = 'small'; b.type = 'button'; b.id = 'orderBtn'; b.textContent = '⇄ Change sewing order…';
    b.title = 'Choose which thread colour the machine sews first, second and so on';
    b.onclick = () => { orderEdit = [...groups.keys()]; showColours(); };
    row.appendChild(b);
  }
  if (result.base && result.base.some((v, i) => v !== i)) {
    const b = document.createElement('button');
    b.className = 'small'; b.type = 'button'; b.textContent = 'Original order';
    b.title = 'Sew the threads in the order of the conversion again';
    b.onclick = () => { const back = result.base.map((v, i) => i).sort((a, c) => result.base[a] - result.base[c]); setOrder(back); };
    row.appendChild(b);
  }
}

// ------------------------------------------------------------------ sewing order of the threads
// "Change sewing order": move a colour earlier or later, then the PES is written again with the
// colour blocks in that order (web/core.reorder -> sewingorder.py: the stitches of every colour
// stay as they are, so trims do not change). The page warns when lines or travel stitches that a
// later colour covered now show on top, or when lines now get sewn over by a fill.
// colourOrder: the colours as converted (origHex), in the chosen order, kept for the file.
let colourOrder = null, orderEdit = null;      // orderEdit: colour groups (hex) while arranging them
function orderAgain(keys) {                    // block order for this result from a remembered colour order
  const oh = result.origHex, groups = new Map();
  oh.forEach((h, i) => { if (!groups.has(h)) groups.set(h, []); groups.get(h).push(i); });
  const known = keys.filter(h => groups.has(h));
  let k = 0;
  const seq = [...groups.keys()].map(h => known.includes(h) ? known[k++] : h);   // unknown colours keep their place
  return seq.flatMap(h => groups.get(h));
}
function orderUI(box, th) {
  const groups = new Map();
  th.forEach((t, i) => { const h = lc(t.hex); if (!groups.has(h)) groups.set(h, []); groups.get(h).push(i); });
  orderEdit = orderEdit.filter(h => groups.has(h)).concat([...groups.keys()].filter(h => !orderEdit.includes(h)));
  box.innerHTML = `<div class="colhead"><b>Sewing order</b><span class="hint">Move a colour with the arrows: number 1 is sewn first.</span></div>`
    + `<ol class="orderList">${orderEdit.map((h, i) => {
      const idx = groups.get(h), t = th[idx[0]];
      const name = [t.number, t.name].filter(Boolean).join(' ') || h;
      return `<li><span class="onum">${i + 1}</span><span class="colsw" style="background:${h}"></span>`
        + `<span class="oname">${esc(name)}${idx.length > 1 ? ` <span class="hint">(${idx.length} parts)</span>` : ''}</span>`
        + `<button type="button" class="small" data-up="${i}" ${i ? '' : 'disabled'} aria-label="Sew earlier" title="Sew earlier">↑</button>`
        + `<button type="button" class="small" data-down="${i}" ${i < orderEdit.length - 1 ? '' : 'disabled'} aria-label="Sew later" title="Sew later">↓</button></li>`;
    }).join('')}</ol>`
    + `<div class="hint">Colours sewn later lie on top. Outlines usually go last; the converter hides some thread moves under colours sewn after them.</div>`
    + `<div class="colrow"><button type="button" id="orderApply">Sew in this order</button><button type="button" class="small" id="orderCancel">Cancel</button></div>`;
  const move = (i, d) => { const o = orderEdit; [o[i], o[i + d]] = [o[i + d], o[i]]; showColours(); };
  box.querySelectorAll('[data-up]').forEach(b => b.onclick = () => move(+b.dataset.up, -1));
  box.querySelectorAll('[data-down]').forEach(b => b.onclick = () => move(+b.dataset.down, 1));
  $('orderCancel').onclick = () => { orderEdit = null; showColours(); };
  $('orderApply').onclick = () => {
    const order = orderEdit.flatMap(h => groups.get(h));
    orderEdit = null;
    if (order.every((b, i) => b === i)) { showColours(); return; }
    setOrder(order);
  };
}
function orderReportHtml() {
  const rep = result.orderReport;
  if (!rep) return '';
  const th = result.stats.threads, who = m => Object.entries(m || {}).filter(([, v]) => v >= 2)
    .map(([i, v]) => `<span class="sw" style="background:${th[i] ? th[i].hex : '#000'}"></span> ${(v / 10).toFixed(1)} cm`).join(', ');
  const out = [`Sewing order changed. Trims stay the same (${rep.trims}): every colour keeps its own stitches.`];
  if (rep.exposed_mm >= 10) out.push(`<b>Check:</b> about ${(rep.exposed_mm / 10).toFixed(1)} cm of lines and thread moves that a later colour covered now lie on top and may show (${who(rep.exposed)}). Look at it in the Route view, or sew that colour later again.`);
  if (rep.buried_mm >= 10) out.push(`<b>Check:</b> about ${(rep.buried_mm / 10).toFixed(1)} cm of lines are now sewn first and covered by a fill or crosses sewn later (${who(rep.buried)}).`);
  if (rep.exposed_mm < 10 && rep.buried_mm < 10) out.push('Nothing that was hidden comes to the top.');
  return `<div class="orderRep ${rep.exposed_mm >= 10 || rep.buried_mm >= 10 ? 'warn' : ''}">${out.join('<br>')}</div>`;
}
function reorderPath(P, order, groupOf) {      // the preview path in the new sewing order
  if (!P || !P.c) return;
  const perBlock = P.palette && P.palette.length === order.length;
  const runs = [];
  for (let i = 0; i < P.x.length; i++) {
    if (!runs.length || P.c[i] !== P.c[runs[runs.length - 1].s]) runs.push({ s: i, e: i + 1 });
    else runs[runs.length - 1].e = i + 1;
  }
  const seq = [], used = new Set();
  if (perBlock) {
    for (const b of order) runs.forEach((r, ri) => { if (P.c[r.s] === b && !used.has(ri)) { used.add(ri); seq.push(ri); } });
  } else {
    const keys = []; for (const b of order) { const g = groupOf(b); if (!keys.includes(g)) keys.push(g); }
    for (const g of keys) runs.forEach((r, ri) => { if (lc(P.palette[P.c[r.s]]) === g && !used.has(ri)) { used.add(ri); seq.push(ri); } });
  }
  runs.forEach((r, ri) => { if (!used.has(ri)) seq.push(ri); });
  let KJ = P.kinds.indexOf('jump');
  if (KJ < 0) { P.kinds.push('jump'); KJ = P.kinds.length - 1; }
  const KS = P.kinds.indexOf('start');
  const nx = [], ny = [], nk = [], nc = [];
  for (const ri of seq) {
    const r = runs[ri];
    for (let i = r.s; i < r.e; i++) {
      nx.push(P.x[i]); ny.push(P.y[i]); nc.push(perBlock ? order.indexOf(P.c[i]) : P.c[i]);
      nk.push(i === r.s && nk.length && P.k[i] !== KS ? KJ : P.k[i]);
    }
  }
  if (perBlock) P.palette = order.map(b => P.palette[b]);
  P.x = nx; P.y = ny; P.k = nk; P.c = nc;
}
function setOrder(order, quiet) {             // order: thread indices of the current file, first sewn first
  const r = result;
  colourQueue = colourQueue.then(async () => {
    if (result !== r) return;
    $('colourNote') && ($('colourNote').textContent = 'Changing the sewing order in the file…');
    try {
      const out = await api.reorder({ pes: r.pes, order, base: r.base, threads: colourBrand() });
      if (result !== r) return;
      const old = r.stats.threads, hexOf = b => lc(old[b].hex);
      r.pes = out.pes;
      r.stats.threads = order.map((b, i) => Object.assign({}, old[b], r.viewed ? {} : out.threads[i], { n: i + 1 }));
      r.origHex = order.map(b => r.origHex[b]);
      r.origDesign = order.map(b => r.origDesign[b]);
      r.base = out.report.base;
      reorderPath(r.path, order, hexOf);
      r.orderReport = r.base.some((v, i) => v !== i) ? out.report : null;
      if (!r.viewed) colourOrder = r.base.some((v, i) => v !== i) ? [...new Set(r.origHex)] : null;
      showStats(); showColours(); draw(); workChanged();
      if (quiet) $('colourNote').textContent = 'Your sewing order for this drawing was applied again.';
    } catch (e) {
      if (result === r) { showColours(); setMsgs([['err', 'Could not change the sewing order: ' + esc(e.message)]]); }
    }
  });
  return colourQueue;
}

// ------------------------------------------------------------------ a colour sewn with another thread
// Machine cross-stitch, to save threads: a colour gives up its own thread and is sewn by another
// thread of the design, as whole crosses, light crosses (each arm covered half as often: a lighter
// tone) or half crosses "/" (lighter still). Its crosses join that thread's: no extra stop.
// crossAs: {design hex of the colour: {to: design hex of the thread, style}}, kept for the file.
let crossAs = {}, crossPick = null;        // crossPick: {from, to} while choosing
const CROSS_STYLES = [
  ['full', 'Whole cross', 'Whole crosses in the other thread: the colour becomes that thread.'],
  ['light', 'Light cross', 'Whole crosses with each arm sewn half as often: a lighter, airier tone of the thread (crosses of 2 mm and more).'],
  ['half', 'Half cross', 'Only one leg "/" of each cross: the fabric shows between the stitches, the lightest tone of the thread.'],
];
function crossAsText() {
  if (!['cross', 'cross-outline'].includes(mode()) && !chart) return '';
  return Object.entries(crossAs).map(([a, v]) => `${a}=${v.to}:${v.style}`).join(';');
}
function crossAsApply(next) {
  crossAs = next; crossPick = null; workChanged();
  if (!file || $('go').disabled) { showColours(); return; }
  $('go').click();
}
function crossAsUI(box) {
  const s = result.stats;
  if (result.viewed || !s.cross_mm || !result.origDesign) return;
  const th = s.threads, pal = s.palette || [];
  const aligned = pal.length === th.length;
  // the crosses' threads (not outline or back-stitch threads), each design colour once
  const sw = [];
  th.forEach((t, i) => {
    if (aligned && (pal[i].outline || pal[i].back_stitch)) return;
    const d = result.origDesign[i];
    if (!sw.some(x => x.d === d)) sw.push({ d, hex: lc(t.hex), i });
  });
  const wrap = document.createElement('div');
  wrap.className = 'crossas';
  const items = Object.entries(crossAs);
  const name = h => { const x = sw.find(q => q.d === h); return x ? x.hex : h; };
  const dot = h => `<i class="sw" style="background:${h}"></i>`;
  let html = '';
  if (items.length) {
    html += '<div class="caList">' + items.map(([a, v]) =>
      `<span class="caItem">${dot(a)} sewn with ${dot(name(v.to))} as ${esc(CROSS_STYLES.find(c => c[0] === v.style)[1].toLowerCase())}es `
      + `<button class="small" type="button" data-undo="${a}" title="Give this colour its own thread again">✕</button></span>`).join('') + '</div>';
  }
  if (!crossPick) {
    html += `<button class="small" type="button" data-start="1">Sew a colour with another thread…</button>`
      + `<span class="hint"> Fewer threads: a colour is sewn by another thread as whole, light or half crosses.</span>`;
  } else {
    const step = !crossPick.from ? 1 : !crossPick.to ? 2 : 3;
    html += `<div class="caStep"><b>${step === 1 ? '1. Tap the colour that gives up its thread' : step === 2
      ? `2. ${dot(name(crossPick.from))} is sewn with which thread?` : `3. ${dot(name(crossPick.from))} with ${dot(name(crossPick.to))} as:`}</b> `
      + `<button class="small" type="button" data-cancel="1">Cancel</button></div><div class="caRow"></div>`;
  }
  wrap.innerHTML = html;
  box.appendChild(wrap);
  wrap.querySelectorAll('[data-undo]').forEach(b => b.onclick = () => {
    const next = Object.assign({}, crossAs); delete next[b.dataset.undo]; crossAsApply(next);
  });
  const st = wrap.querySelector('[data-start]');
  if (st) st.onclick = () => { crossPick = {}; showColours(); };
  const cc = wrap.querySelector('[data-cancel]');
  if (cc) cc.onclick = () => { crossPick = null; showColours(); };
  const row = wrap.querySelector('.caRow');
  if (!row) return;
  if (!crossPick.from || !crossPick.to) {
    // step 1: the colour (one of the threads); step 2: any other thread
    for (const x of sw) {
      if (crossPick.from && x.d === crossPick.from) continue;
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'colsw'; b.style.background = x.hex;
      b.title = `Thread ${x.i + 1} (${x.hex})`;
      b.onclick = () => { if (!crossPick.from) crossPick.from = x.d; else crossPick.to = x.d; showColours(); };
      row.appendChild(b);
    }
    return;
  }
  const lightSame = Number(s.cross_passes) <= 2;
  for (const [id, label, about] of CROSS_STYLES) {
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'small'; b.textContent = label;
    b.title = id === 'light' && lightSame ? 'These crosses (under 2 mm) are light already: a light cross looks like a whole one. Try a half cross.' : about;
    if (id === 'light' && lightSame) b.disabled = true;
    b.onclick = () => {
      const next = Object.assign({}, crossAs, { [crossPick.from]: { to: crossPick.to, style: id } });
      // a colour that now sews others gives them to its own thread
      for (const k in next) if (next[k].to === crossPick.from) next[k] = { to: crossPick.to, style: next[k].style };
      crossAsApply(next);
    };
    row.appendChild(b);
  }
}

function download(blob, name) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob); a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  countEvent('download-' + (name.split('.').pop() || 'file').toLowerCase());
}
// visitor stats (GoatCounter, added only to the GitHub Pages build): count downloads
// as events, by file type only; never the file name
function countEvent(path) {
  if (window.goatcounter && window.goatcounter.count) window.goatcounter.count({ path, event: true });
}
const baseName = () => (file ? file.name.replace(/\.(svg|xsd|pes)$/i, '') : 'design');
// output format (pes is made by the converter; the others are rewritten from it on download)
const FMT_HINTS = {
  pes: 'PES version 6 with the thread colours and names.',
  dst: 'DST keeps the stitches, trims and colour stops but not the thread colours: choose the threads on the machine, in the order of the preview.',
  jef: 'Colours are rounded to the nearest Janome thread.',
  exp: 'EXP keeps the stitches, trims and colour stops but not the thread colours: choose the threads on the machine, in the order of the preview.',
  vp3: 'Thread colours are kept.',
  xxx: 'Thread colours are kept.',
  pec: 'Only for machines that ask for PEC; most Brother machines read PES.',
};
const fmtExt = () => $('fmt').value;
function dlLabel() {
  const f = fmtExt().toUpperCase();
  $('dlPes').textContent = result && result.hoopings
    ? `Download all ${result.hoopings.tiles ? 'squares' : 'hoopings'} (${f}, ZIP)` : `Download ${f}`;
  $('fmtHint').textContent = FMT_HINTS[fmtExt()] || '';
}
if (load('format') in FMT_HINTS) $('fmt').value = load('format');
$('fmt').onchange = () => {
  store('format', fmtExt()); dlLabel();
  if (result && result.hoopings) showStats();
};
dlLabel();
async function exportAndDownload(req, base) {
  const f = fmtExt();
  try {
    if (f === 'pes' && req.pes) {
      download(new Blob([b64bytes(req.pes)], { type: 'application/octet-stream' }), base + '.pes');
      return;
    }
    const out = await api.export(Object.assign({ format: f, base }, req));
    const zip = out.name.endsWith('.zip');
    download(new Blob([b64bytes(out.data)], { type: zip ? 'application/zip' : 'application/octet-stream' }),
      base + out.name);
  } catch (e) {
    setMsgs([['err', e.message]]);
  }
}
$('dlPes').onclick = () => {
  if (result.hoopings) {
    const hp = result.hoopings;
    if (fmtExt() === 'pes') {
      download(new Blob([b64bytes(hp.zip)], { type: 'application/zip' }), baseName() + (hp.tiles ? '_tiles.zip' : '_hoopings.zip'));
      return;
    }
    exportAndDownload({ hoopings: { tiles: !!hp.tiles, parts: hp.parts.map(p => ({ number: p.number, file: p.file, pes: p.pes })), plan: hp.plan, lines: hp.lines } },
      baseName());
    return;
  }
  exportAndDownload({ pes: result.pes }, baseName());
};
// ------------------------------------------------------------------ Creative Fabrica listing pack
// The drawing is converted again for every ticked hoop with the options of the result shown,
// then every file format, pictures, PDF and texts go into one ZIP (cfpack.py).
function packUsable() { return !!(result && !result.viewed && !result.hoopings && file && !file._pes && !isChart(file)); }
function packTicked(id) { return [...$(id).querySelectorAll('input:checked')].map(i => i.value); }
function packButton() {
  const ok = packUsable(), h = packTicked('packHoops').length, f = packTicked('packFormats').length;
  $('packGo').disabled = !ok || !h || !f;
  $('packGo').textContent = h && f ? `Make the pack: ${h} size${h > 1 ? 's' : ''} × ${f} format${f > 1 ? 's' : ''} (ZIP)` : 'Make the pack (ZIP)';
  const why = !ok ? (file && isChart(file) ? 'The pack is made from SVG drawings, not from charts.'
    : result && result.hoopings
      ? 'The pack is made of designs that fit one hoop: switch off several hoopings / separate squares and convert again.'
      : 'Convert a drawing first.')
    : !h || !f ? 'Tick at least one size and one format.' : '';
  if (why) { $('packState').textContent = why; packWhy = true; }
  else if (packWhy && !packBusy) { $('packState').textContent = ''; packWhy = false; }
}
let packBusy = false, packWhy = false;
(function packInit() {
  const saved = load('cfpack') || { hoops: ['4x4', '5x7'], formats: ['pes', 'dst', 'jef', 'exp', 'vp3', 'xxx'] };
  for (const [id, key] of [['packHoops', 'hoops'], ['packFormats', 'formats']])
    $(id).querySelectorAll('input').forEach(i => {
      i.checked = (saved[key] || []).includes(i.value);
      i.onchange = () => { store('cfpack', { hoops: packTicked('packHoops'), formats: packTicked('packFormats') }); packButton(); };
    });
  packButton();
})();
$('packGo').onclick = async () => {
  if (!packUsable() || packBusy) return;
  const hoops = packTicked('packHoops'), formats = packTicked('packFormats');
  const req = { options: Object.assign({}, result.options), hoops, formats, title: $('packTitle').value.trim(),
                style: styleId, name: baseName() };
  packBusy = true; $('packGo').disabled = true; $('packSummary').innerHTML = '';
  const t0 = Date.now();
  const tick = setInterval(() => {
    $('packState').textContent = `Making ${hoops.length} size${hoops.length > 1 ? 's' : ''} and the pictures… `
      + `${Math.round((Date.now() - t0) / 1000)} s (one conversion per size)`;
  }, 500);
  try {
    const out = await api.cfpack(file, req);
    download(new Blob([b64bytes(out.data)], { type: 'application/zip' }), out.name);
    $('packState').textContent = `Done in ${Math.round((Date.now() - t0) / 1000)} s: ${out.name}`;
    $('packSummary').innerHTML = '<table><tr><th>Hoop</th><th>Size</th><th>Stitches</th><th>Colours</th></tr>'
      + out.sizes.map(s => `<tr><td>${esc(s.label)}</td><td>${s.w_in.toFixed(2)} × ${s.h_in.toFixed(2)} in `
        + `(${Math.round(s.w_mm)} × ${Math.round(s.h_mm)} mm)</td><td>${s.stitches.toLocaleString('en')}</td><td>${s.colours}</td></tr>`).join('')
      + '</table>';
  } catch (e) {
    $('packState').textContent = e.message;
  } finally {
    clearInterval(tick); packBusy = false; packButton();
  }
};

$('dlPng').onclick = () => cv.toBlob(b => download(b, baseName() + (view === 'thread' ? '' : '_' + view) + '.png'));

// ------------------------------------------------------------------ preview
const cv = $('cv'), ctx = cv.getContext('2d');
let maskImg = null, zoom = 1, panX = 0, panY = 0, base = 1;
const COLORS = {
  dup: '#d81b9a', bridge: '#00a83a', jump: '#e53935', travel: '#fb8c00',
  underlay: '#b0aaa2', satin: '#262626', tatami: '#3a3a3a',
  deco: '#262626', fill: '#3a3a3a', applique: '#00897b',
};
const LEGEND_TEXT = {
  run: 'sewing order (blue → red)', dup: 'double pass', bridge: 'bridge', jump: 'jump', trim: 'trim',
  travel: 'travel', underlay: 'underlay', satin: 'satin', tatami: 'tatami',
  deco: 'decorative line', fill: 'pattern fill', applique: 'appliqué',
};

function turbo(t) {   // compact rainbow for stitch order
  const h = 250 - 250 * t;
  return `hsl(${h} 85% 45%)`;
}

function resize() {
  const r = cv.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
  cv.width = Math.round(r.width * dpr); cv.height = Math.round(r.height * dpr);
  draw();
}
new ResizeObserver(resize).observe($('stage'));

function worldBox() {
  const [cw, ch] = result.canvas_mm;
  if (result.hoopings) {
    const [W, H] = result.hoopings.field, show = $('showHoop').checked;
    let x0 = 0, y0 = 0, x1 = cw, y1 = ch;
    if (show && !result.hoopings.tiles) for (const p of result.hoopings.parts) {
      x0 = Math.min(x0, p.centre[0] - W / 2); y0 = Math.min(y0, p.centre[1] - H / 2);
      x1 = Math.max(x1, p.centre[0] + W / 2); y1 = Math.max(y1, p.centre[1] + H / 2);
    }
    return { cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, w: x1 - x0 + 6, h: y1 - y0 + 6 };
  }
  const [W, H] = hoopField();
  const w = $('showHoop').checked ? Math.max(cw, W) : cw, h = $('showHoop').checked ? Math.max(ch, H) : ch;
  return { cx: cw / 2, cy: ch / 2, w: w + 6, h: h + 6 };
}
function resetView() { zoom = 1; panX = 0; panY = 0; }

function transform() {
  const b = worldBox();
  base = Math.min(cv.width / b.w, cv.height / b.h);
  const k = base * zoom;
  return { k, ox: cv.width / 2 + panX - b.cx * k, oy: cv.height / 2 + panY - b.cy * k };
}

// the preview background is the fabric (--fabric): light, dark (charcoal) or its own #rrggbb
function fabricColour() {
  const f = String((result && result.options && result.options.fabric) || 'light').trim().toLowerCase();
  if (f === 'dark' || f === 'black') return '#2b2d33';
  if (/^#[0-9a-f]{6}$/.test(f)) return f;
  return '#fbfaf8';
}

function draw() {
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  // the fabric picked above the picture shows in every view ("as converted": the design's --fabric)
  ctx.fillStyle = $('fabric').value === 'auto' ? fabricColour() : realFabric(); ctx.fillRect(0, 0, cv.width, cv.height);
  if (!result) return;
  const { k, ox, oy } = transform();
  const real = view === 'real' && window.Realistic && !tapOn;
  if (real) Realistic.drawFabric(ctx, realFabric(), k, ox, oy, cv.width, cv.height);
  ctx.setTransform(k, 0, 0, k, ox, oy);
  const [cw, ch] = result.canvas_mm;
  const P = result.path, n = Number($('prog').value), kinds = P.kinds;
  const dpr = window.devicePixelRatio || 1;
  if ($('showHoop').checked && result.hoopings && result.hoopings.tiles) {
    // separate squares: their labels (the squares themselves show by their cut lines)
    ctx.fillStyle = '#c2185b'; ctx.font = `bold ${14 * dpr / k}px sans-serif`; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    for (const p of result.hoopings.parts) ctx.fillText(p.label, p.centre[0], p.centre[1]);
  } else if ($('showHoop').checked && result.hoopings) {
    const [W, H] = result.hoopings.field;
    const PC = ['#c2185b', '#1976d2', '#388e3c', '#f57c00', '#7b1fa2', '#00838f', '#5d4037', '#c62828', '#303f9f'];
    ctx.setLineDash([6 / k * dpr, 4 / k * dpr]); ctx.lineWidth = 1.2 * dpr / k;
    for (const p of result.hoopings.parts) {
      const col = PC[(p.number - 1) % PC.length], [x, y] = p.centre;
      ctx.strokeStyle = col; roundRect(x - W / 2, y - H / 2, W, H, 8);
      ctx.fillStyle = col; ctx.font = `bold ${14 * dpr / k}px sans-serif`; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillText(String(p.number), x, y);
    }
    ctx.setLineDash([]);
  } else if ($('showHoop').checked) {
    const [W, H] = hoopField();
    ctx.strokeStyle = '#9e9890'; ctx.lineWidth = 1.2 * dpr / k; ctx.setLineDash([6 / k * dpr, 4 / k * dpr]);
    roundRect(cw / 2 - W / 2, ch / 2 - H / 2, W, H, 8);
    ctx.setLineDash([]);
    ctx.strokeStyle = '#d6d0c8'; ctx.lineWidth = 0.6 * dpr / k;
    ctx.beginPath(); ctx.moveTo(cw / 2 - 4, ch / 2); ctx.lineTo(cw / 2 + 4, ch / 2);
    ctx.moveTo(cw / 2, ch / 2 - 4); ctx.lineTo(cw / 2, ch / 2 + 4); ctx.stroke();
  }
  const pf = result.stats && result.stats.patch;
  if (pf && pf.outline && pf.background && view !== 'route') {
    // a patch of fabric (appliqué): the fabric under the stitches
    ctx.beginPath();
    pf.outline.forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
    ctx.closePath(); ctx.fillStyle = pf.background; ctx.globalAlpha = real ? 0.85 : 1; ctx.fill(); ctx.globalAlpha = 1;
  }
  if (maskImg && !real && ($('showSrc').checked || view === 'route')) {
    ctx.globalAlpha = view === 'route' ? 0.13 : 0.35;
    ctx.imageSmoothingEnabled = true;
    ctx.drawImage(maskImg, 0, 0, cw, ch);
    ctx.globalAlpha = 1;
  }
  ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  const KJ = kinds.indexOf('jump'), KSTOP = kinds.indexOf('stop');
  if (tapOn && tapShapes) {
    drawThreads();
  } else if (real) {
    Realistic.drawStitches(ctx, P, n, k, { fabric: realFabric() });
  } else if (view !== 'route' && P.c) {
    ctx.lineWidth = 0.35;
    let cur = -1;
    for (let i = 1; i < n; i++) {
      if (P.c[i] !== cur) { if (cur >= 0) ctx.stroke(); cur = P.c[i]; ctx.strokeStyle = P.palette[cur]; ctx.beginPath(); ctx.moveTo(P.x[i - 1], P.y[i - 1]); }
      if (P.k[i] === KJ || kinds[P.k[i]] === 'start') { ctx.moveTo(P.x[i], P.y[i]); continue; }
      ctx.lineTo(P.x[i], P.y[i]);
    }
    if (cur >= 0) ctx.stroke();
  } else if (view !== 'route') {
    ctx.strokeStyle = P.ink || '#1e1e1e'; ctx.lineWidth = 0.4;
    ctx.beginPath();
    for (let i = 1; i < n; i++) {
      if (P.k[i] === KJ || P.k[i] === KSTOP) { ctx.moveTo(P.x[i], P.y[i]); continue; }
      if (i === 1 || P.k[i - 1] === KJ) ctx.moveTo(P.x[i - 1], P.y[i - 1]);
      ctx.lineTo(P.x[i], P.y[i]);
    }
    ctx.stroke();
    if (k > 14) {  // needle holes when zoomed in
      ctx.fillStyle = '#c2185b';
      for (let i = 0; i < n; i++) { ctx.beginPath(); ctx.arc(P.x[i], P.y[i], 0.12, 0, 7); ctx.fill(); }
    }
  } else {
    const thin = 1.2 * dpr / k, fat = 2.4 * dpr / k;   // constant on-screen width
    for (let i = 1; i < n; i++) {
      const kd = kinds[P.k[i]];
      if (kd === 'stop' || kd === 'trim') continue;
      ctx.beginPath(); ctx.moveTo(P.x[i - 1], P.y[i - 1]); ctx.lineTo(P.x[i], P.y[i]);
      if (kd === 'jump') { ctx.setLineDash([3 * dpr / k, 2 * dpr / k]); ctx.strokeStyle = COLORS.jump; ctx.lineWidth = thin; }
      else if (COLORS[kd]) { ctx.setLineDash([]); ctx.strokeStyle = COLORS[kd]; ctx.lineWidth = (kd === 'dup' || kd === 'bridge') ? fat : thin; }
      else { ctx.setLineDash([]); ctx.strokeStyle = turbo(i / P.x.length); ctx.lineWidth = thin; }
      ctx.stroke();
    }
    ctx.setLineDash([]);
    ctx.fillStyle = '#e53935';
    const KS = kinds.indexOf('start');
    for (let i = 0; i < n; i++) if (P.k[i] === KS) { ctx.beginPath(); ctx.arc(P.x[i], P.y[i], 3 * dpr / k, 0, 7); ctx.fill(); }
    const KT = kinds.indexOf('trim'), t = 3.5 * dpr / k;   // trims: a small dark cross
    if (KT >= 0) {
      ctx.strokeStyle = '#212121'; ctx.lineWidth = 1.6 * dpr / k; ctx.beginPath();
      for (let i = 0; i < n; i++) if (P.k[i] === KT) {
        ctx.moveTo(P.x[i] - t, P.y[i] - t); ctx.lineTo(P.x[i] + t, P.y[i] + t);
        ctx.moveTo(P.x[i] + t, P.y[i] - t); ctx.lineTo(P.x[i] - t, P.y[i] + t);
      }
      ctx.stroke();
    }
    ctx.fillStyle = '#6a1b9a';
    const m = 4.5 * dpr / k;
    for (let i = 0; i < n; i++) if (P.k[i] === KSTOP) ctx.fillRect(P.x[i] - m, P.y[i] - m, 2 * m, 2 * m);
  }
  // current needle position while playing
  if (n > 0 && n < P.x.length) {
    ctx.fillStyle = '#c2185b';
    ctx.beginPath(); ctx.arc(P.x[n - 1], P.y[n - 1], 4 * dpr / k, 0, 7); ctx.fill();
  }
  $('progNum').textContent = `${int(n)} / ${int(P.x.length)}`;
  legend();
}

function roundRect(x, y, w, h, r) {
  ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath(); ctx.stroke();
}

function legend() {
  if (view !== 'route' || !result) { $('legend').innerHTML = ''; return; }
  const P = result.path, has = new Set(P.k);
  const ks = P.kinds.filter((k, i) => LEGEND_TEXT[k] && (!result.viewed || has.has(i)));
  $('legend').innerHTML = ks.map(k => {
    if (k === 'trim') return `<span><b style="font-size:13px;line-height:1">✕</b>${LEGEND_TEXT[k]}</span>`;
    const bg = k === 'run' ? 'linear-gradient(90deg,hsl(250 85% 45%),hsl(125 85% 45%),hsl(0 85% 45%))' : COLORS[k];
    return `<span><i style="background:${bg}"></i>${LEGEND_TEXT[k]}</span>`;
  }).join('') + (result.path.kinds.includes('start') ? '<span><i style="background:#e53935;width:8px;height:8px;border-radius:50%"></i>start</span>' : '')
    + (result.path.kinds.includes('stop') ? '<span><i style="background:#6a1b9a;width:9px;height:9px;border-radius:1px"></i>machine stop</span>' : '');
}

function setView(v) {
  view = v;
  $('vThread').setAttribute('aria-pressed', v === 'thread'); $('vRoute').setAttribute('aria-pressed', v === 'route');
  $('vReal').setAttribute('aria-pressed', v === 'real');
  draw();
}
$('vThread').onclick = () => setView('thread');
$('vRoute').onclick = () => setView('route');
$('vReal').onclick = () => setView('real');
// realistic view: the fabric under the stitches; "as converted" follows the design's --fabric
function realFabric() {
  const v = $('fabric').value;
  if (v === 'custom') return $('fabricCol').value;
  if (v === 'auto') {
    const f = fabricColour();
    return f === '#fbfaf8' ? '#f3f0ea' : f === '#2b2d33' ? '#232220' : f;
  }
  return window.Realistic && Realistic.FABRICS[v] ? Realistic.FABRICS[v].col : '#f3f0ea';
}
if (load('fabric')) $('fabric').value = load('fabric');
if (load('fabricCol')) $('fabricCol').value = load('fabricCol');
$('fabricCol').hidden = $('fabric').value !== 'custom';
$('fabric').onchange = () => { store('fabric', $('fabric').value); $('fabricCol').hidden = $('fabric').value !== 'custom'; draw(); };
$('fabricCol').oninput = () => { store('fabricCol', $('fabricCol').value); draw(); };
$('showHoop').onchange = () => { resetView(); draw(); };
$('showSrc').onchange = draw;
$('fit').onclick = () => { resetView(); draw(); };
$('prog').oninput = draw;

let playing = null;
$('play').onclick = () => {
  if (playing) { cancelAnimationFrame(playing); playing = null; $('play').textContent = '▶'; return; }
  const max = Number($('prog').max);
  if (Number($('prog').value) >= max) $('prog').value = 0;
  const step = Math.max(1, Math.round(max / 600));   // ~10 s for the whole design
  $('play').textContent = '❚❚';
  const f = () => {
    const v = Math.min(max, Number($('prog').value) + step);
    $('prog').value = v; draw();
    if (v < max) playing = requestAnimationFrame(f); else { playing = null; $('play').textContent = '▶'; }
  };
  playing = requestAnimationFrame(f);
};

// zoom / pan
cv.addEventListener('wheel', e => {
  if (!result) return;
  e.preventDefault();
  const dpr = window.devicePixelRatio || 1;
  const r = cv.getBoundingClientRect();
  const mx = (e.clientX - r.left) * dpr - cv.width / 2, my = (e.clientY - r.top) * dpr - cv.height / 2;
  const f = Math.exp(-e.deltaY * 0.0015), nz = Math.min(60, Math.max(0.5, zoom * f)), g = nz / zoom;
  panX = mx - (mx - panX) * g; panY = my - (my - panY) * g; zoom = nz; draw();
}, { passive: false });
const ptrs = new Map(); let pinch = null;
let tapDown = null;
cv.addEventListener('pointerdown', e => {
  tapDown = tapOn && !ptrs.size && e.button === 0 ? { x: e.clientX, y: e.clientY, id: e.pointerId } : null;
  cv.setPointerCapture(e.pointerId); ptrs.set(e.pointerId, [e.clientX, e.clientY]); cv.classList.add('drag');
});
cv.addEventListener('pointermove', e => {
  if (!ptrs.has(e.pointerId)) return;
  const dpr = window.devicePixelRatio || 1;
  const [px, py] = ptrs.get(e.pointerId);
  ptrs.set(e.pointerId, [e.clientX, e.clientY]);
  if (ptrs.size === 2) {
    const [a, b] = [...ptrs.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
    if (pinch) { const nz = Math.min(60, Math.max(0.5, zoom * d / pinch)); panX *= nz / zoom; panY *= nz / zoom; zoom = nz; }
    pinch = d;
  } else { panX += (e.clientX - px) * dpr; panY += (e.clientY - py) * dpr; }
  draw();
});
const up = e => {
  if (tapDown && tapDown.id === e.pointerId && e.type === 'pointerup' && ptrs.size === 1
      && Math.hypot(e.clientX - tapDown.x, e.clientY - tapDown.y) < 6) tapAt(e);
  tapDown = null;
  ptrs.delete(e.pointerId); pinch = null; if (!ptrs.size) cv.classList.remove('drag'); };
cv.addEventListener('pointerup', up); cv.addEventListener('pointercancel', up);
cv.addEventListener('dblclick', () => { resetView(); draw(); });

// ------------------------------------------------------------------ stitch styles on the thread-colour drawing
// "✎ Stitch styles" shows, in place of the stitches, the drawing after its colours are merged into the
// design's threads (areas.thread_svg, sent with every conversion of an SVG): one flat block per area of
// one thread, the outlines on top. Tap blocks to select them, then a style; the style is written into
// that thread SVG (data-stitch on the block) and the thread SVG is converted instead of the original,
// so the blocks chosen are exactly the areas sewn. Taps are found in SVG units through the frame the
// conversion reports (svg = (mm - c) / scale + xc).
let tapOn = false, tapSel = new Set(), tapShapes = null, tapImg = null, tapText = null;
function tapUsable() { return !!(result && result.frame && result.thread_svg && !result.viewed && !result.hoopings && !chart && origFile && window.Editor); }
function tapShow() {
  if (!tapUsable() && tapOn) tapEnd();
  $('tapBtn').style.display = tapUsable() ? '' : 'none';
  $('tapBtn').setAttribute('aria-pressed', String(tapOn));
  cv.classList.toggle('tap', tapOn);
  if (tapOn) tapBar();
}
function tapLoad(text) {          // the thread SVG: hidden copy for taps + a picture to draw
  if (tapText === text && tapShapes) return;
  if (tapShapes) tapShapes.host.remove();
  tapText = text; tapShapes = Editor.svgShapes(text); tapImg = null;
  const { vb } = tapShapes, big = 2400 / Math.max(vb[2], vb[3]);
  const d = new DOMParser().parseFromString(text, 'image/svg+xml'), r = d.documentElement;
  r.setAttribute('viewBox', vb.join(' ')); r.setAttribute('width', vb[2] * big); r.setAttribute('height', vb[3] * big);
  r.setAttribute('preserveAspectRatio', 'none');
  for (const s of [...d.querySelectorAll('script,foreignObject,iframe,embed,object,image')]) s.remove();
  const img = new Image();
  img.onload = () => { tapImg = img; draw(); };
  img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(new XMLSerializer().serializeToString(d));
}
function tapStart() {
  tapLoad(result.thread_svg);
  tapOn = true; tapSel = new Set(); tapShow(); draw();
}
function tapEnd() {
  tapOn = false; tapSel = new Set();
  if ($('tapBar')) { $('tapBar').classList.remove('on'); $('tapBar').innerHTML = ''; }
  if ($('tapBtn')) { $('tapBtn').setAttribute('aria-pressed', 'false'); cv.classList.remove('tap'); }
}
const blockStyle = s => (s.getAttribute('data-stitch') || '').toLowerCase();
const threadOfShape = s => s.getAttribute('data-thread') || s.getAttribute('fill');
function tapBlocks() { return [...tapShapes.byId.values()].filter(s => /^thread-block-/.test(s.id || '')); }
function tapAt(e) {
  const f = result.frame, { vb } = tapShapes;
  const [mx, my] = toMmT(e), ux = (mx - f.cx) / f.scale + f.xc, uy = (my - f.cy) / f.scale + f.yc;
  const blocks = tapBlocks().reverse();             // topmost first
  for (const s of blocks) {
    const m = s.getCTM();
    if (!m) continue;
    const p = new DOMPoint(ux - vb[0], uy - vb[1]).matrixTransform(m.inverse());
    let hit = false;
    try { hit = s.isPointInFill(p) || s.isPointInStroke(p); } catch (err) { hit = false; }
    if (hit) { tapSel.has(s.id) ? tapSel.delete(s.id) : tapSel.add(s.id); tapBar(); draw(); return; }
  }
}
function toMmT(e) {
  const dpr = window.devicePixelRatio || 1, r = cv.getBoundingClientRect(), { k, ox, oy } = transform();
  return [((e.clientX - r.left) * dpr - ox) / k, ((e.clientY - r.top) * dpr - oy) / k];
}
function tapBar() {
  const B = $('tapBar'), n = tapSel.size, blocks = tapBlocks(), count = {};
  for (const s of blocks) { const k = blockStyle(s); if (Editor.STYLES[k]) count[k] = (count[k] || 0) + 1; }
  const styled = Object.values(count).reduce((a, b) => a + b, 0);
  const given = Object.entries(count).map(([k, c]) => `<b style="color:${Editor.STYLES[k][2]}">${Editor.STYLES[k][0]}</b> ${c}`).join(', ');
  B.innerHTML = `<span class="hint">${n ? `${n} block${n === 1 ? '' : 's'} selected (blue). Tap more, or add every block of the same thread, then choose the stitch.`
    : 'The drawing in the thread colours, as the design sews it. Tap a block to select it (tap again to unselect), or a colour below to take every block of that thread. Drag to move, two fingers or the mouse wheel to zoom.'}`
    + (given ? `<br>Styled (striped): ${given}.` : '') + '</span>';
  const mk = (label, title, fn, dis) => { const b = document.createElement('button'); b.type = 'button'; b.className = 'small'; b.textContent = label; b.title = title; b.disabled = !!dis; b.onclick = fn; B.appendChild(b); return b; };
  // the whole colour at once: one swatch per thread, tap it to select (or unselect) all its blocks
  const byThread = new Map();
  for (const s of blocks) { const th = threadOfShape(s); if (!byThread.has(th)) byThread.set(th, []); byThread.get(th).push(s.id); }
  const sw = document.createElement('span'); sw.className = 'swatches';
  sw.appendChild(Object.assign(document.createElement('span'), { className: 'lab', textContent: 'Whole colour:' }));
  for (const [th, ids] of byThread) {
    const all = ids.every(i => tapSel.has(i));
    const b = document.createElement('button'); b.type = 'button'; b.className = 'swatch' + (all ? ' on' : '');
    b.style.background = th; b.title = `${th}: ${ids.length} block${ids.length === 1 ? '' : 's'}. Tap to ${all ? 'unselect' : 'select'} all of them`;
    b.setAttribute('aria-pressed', String(all)); b.setAttribute('aria-label', `Thread ${th}`);
    b.onclick = () => { for (const i of ids) all ? tapSel.delete(i) : tapSel.add(i); tapBar(); draw(); };
    sw.appendChild(b);
  }
  B.appendChild(sw);
  mk('Same thread', 'Add every block sewn with the thread of the selected blocks', () => {
    const th = new Set(blocks.filter(s => tapSel.has(s.id)).map(threadOfShape));
    for (const s of blocks) if (th.has(threadOfShape(s))) tapSel.add(s.id);
    tapBar(); draw();
  }, !n);
  B.appendChild(Object.assign(document.createElement('span'), { className: 'sep' }));
  for (const [k, [label, hint, , g]] of Object.entries(Editor.STYLES)) if (g === 'machine') mk(label, hint, () => tapApply(k), !n);
  { const s = Editor.moreStyles(k => tapApply(k)); s.disabled = !n; B.appendChild(s); }
  mk('As the rest', 'Sew the selected blocks like the rest of the design', () => tapApply(null), !n || !blocks.some(s => tapSel.has(s.id) && blockStyle(s)));
  B.appendChild(Object.assign(document.createElement('span'), { className: 'sep' }));
  mk('Clear selection', 'Unselect everything', () => { tapSel = new Set(); tapBar(); draw(); }, !n);
  if (styled) mk('Remove all styles', 'Sew everything in the chosen mode again', () => { tapSel = new Set(blocks.filter(blockStyle).map(s => s.id)); tapApply(null); });
  mk('⬇ Thread SVG', 'Download this drawing in the thread colours (with the styles) as an SVG', () => {
    const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([tapText], { type: 'image/svg+xml' }));
    a.download = origFile.name.replace(/\.svg$/i, '') + '_threads.svg'; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  });
  mk('Done', 'Back to the embroidery', () => { tapEnd(); draw(); });
  B.classList.add('on');
}
function tapApply(style) {
  const d = new DOMParser().parseFromString(tapText, 'image/svg+xml');
  for (const id of tapSel) {
    const s = d.getElementById(id);
    if (!s) continue;
    if (style) { s.setAttribute('data-stitch', style); s.setAttribute('data-thread', s.getAttribute('data-thread') || s.getAttribute('fill')); }
    else s.removeAttribute('data-stitch');
  }
  const text = new XMLSerializer().serializeToString(d);
  const f = new File([text], origFile.name, { type: 'image/svg+xml' });
  f._chart = false;
  const cnt = {};
  for (const s of d.querySelectorAll('[data-stitch]')) { const k = s.getAttribute('data-stitch'); if (Editor.STYLES[k]) cnt[k] = (cnt[k] || 0) + 1; }
  f._styled = Object.entries(cnt).map(([k, c]) => `${c} block${c === 1 ? '' : 's'} in ${Editor.STYLES[k][0].toLowerCase()}`).join(', ');
  file = f; workChanged();                   // the preview stays until the new result comes
  tapLoad(text);
  editShown(true);
  showThumb(f);
  tapEnd(); draw();
  $('go').click();
}
let hatchCache = {};
function hatch(col) {
  if (!hatchCache[col]) {
    const c = document.createElement('canvas'); c.width = c.height = 10;
    const g = c.getContext('2d'); g.strokeStyle = col; g.lineWidth = 2.2;
    g.beginPath(); for (let o = -10; o <= 20; o += 10) { g.moveTo(o, 10); g.lineTo(o + 10, 0); } g.stroke();
    hatchCache[col] = c;
  }
  const p = ctx.createPattern(hatchCache[col], 'repeat');
  p.setTransform(ctx.getTransform().inverse().scale(window.devicePixelRatio || 1));
  return p;
}
function drawThreads() {                     // the thread SVG in place of the stitches
  const f = result.frame, { byId, vb } = tapShapes;
  ctx.save();
  ctx.transform(f.scale, 0, 0, f.scale, f.cx - f.xc * f.scale, f.cy - f.yc * f.scale);
  if (tapImg) { ctx.imageSmoothingEnabled = true; ctx.drawImage(tapImg, vb[0], vb[1], vb[2], vb[3]); }
  ctx.translate(vb[0], vb[1]);
  for (const s of tapBlocks()) {
    const k = blockStyle(s), sel = tapSel.has(s.id);
    if (!sel && !Editor.STYLES[k]) continue;
    const m = s.getCTM(), d = s.getAttribute('d');
    if (!m || !d) continue;
    ctx.save(); ctx.transform(m.a, m.b, m.c, m.d, m.e, m.f);
    const P = new Path2D(d);
    if (Editor.STYLES[k]) { ctx.fillStyle = hatch(Editor.STYLES[k][2]); ctx.fill(P, 'evenodd'); }
    if (sel) { ctx.fillStyle = 'rgba(10,132,255,.55)'; ctx.fill(P, 'evenodd'); }
    ctx.restore();
  }
  ctx.restore();
}
$('tapBtn').onclick = () => { if (tapOn) { tapEnd(); draw(); } else tapStart(); };

// ------------------------------------------------------------------ keep the work after a reload
// Phones reload a page that was in the background (or ran out of memory), and everything on it was
// gone. The file, its edits, the chosen settings, the result with its colour and order changes and
// the "every style" pictures are kept in this browser (IndexedDB): nothing leaves the device, no
// account. On the next visit they come back by themselves; "Forget my work" removes them.
const KEEP_DB = 'svg2pes', KEEP_STORE = 'work';
let keepDb = null, keepTimer = null, keepBusy = false, keepAgain = false, keepRestoring = false, keepPersist = false;
const keepBufs = new WeakMap();          // File -> its bytes (read once)
function keepOpen() {
  if (keepDb) return keepDb;
  keepDb = new Promise((resolve, reject) => {
    if (!window.indexedDB) return reject(new Error('no IndexedDB'));
    const rq = indexedDB.open(KEEP_DB, 1);
    rq.onupgradeneeded = () => rq.result.createObjectStore(KEEP_STORE);
    rq.onsuccess = () => resolve(rq.result);
    rq.onerror = () => reject(rq.error);
  });
  keepDb.catch(() => { keepDb = null; });
  return keepDb;
}
async function keepDo(how, key, value) {
  const db = await keepOpen();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(KEEP_STORE, how === 'get' ? 'readonly' : 'readwrite'), st = tx.objectStore(KEEP_STORE);
    const rq = how === 'get' ? st.get(key) : how === 'put' ? st.put(value, key) : how === 'clear' ? st.clear() : st.delete(key);
    tx.oncomplete = () => resolve(rq.result);
    tx.onerror = tx.onabort = () => reject(tx.error || rq.error);
  });
}
async function keepBytes(f) {
  if (!keepBufs.has(f)) keepBufs.set(f, await f.arrayBuffer());
  return keepBufs.get(f);
}
// something worth keeping changed: written a moment later (many changes, one write)
function workChanged(fresh) {
  if (keepRestoring) return;
  if (fresh) keepDo('delete', 'all').catch(() => {});   // a new file: the old "every style" pictures go
  keepNote();
  clearTimeout(keepTimer);
  keepTimer = setTimeout(workSave, fresh ? 50 : 700);
}
async function workSave() {
  clearTimeout(keepTimer); keepTimer = null;
  if (keepRestoring || !origFile) return;
  if (keepBusy) { keepAgain = true; return; }
  keepBusy = true;
  try {
    const opts = {};
    for (const o of schema) { try { opts[o.name] = getValue(o); } catch (e) { /* hidden field */ } }
    const fit = document.querySelector('input[name=chartFit]:checked');
    const w = {
      v: 1, t: Date.now(),
      orig: { name: origFile.name, type: origFile.type || '', buf: await keepBytes(origFile) },
      cur: file && file !== origFile ? { name: file.name, buf: await keepBytes(file), styled: file._styled || '' } : null,
      style: styleId, opts, sizeTouched,
      svgGone: svgGone || null, chartState: chartState || null, chartErase,
      frame: chart ? { fx: chart.fx, fy: chart.fy, c: chart.c } : null, chartFit: fit ? fit.value : null,
      colourSwaps, colourOrder, crossAs, pickedColours,
      result: result || null,
    };
    await keepDo('put', 'work', w);
    keepNote();
    if (!keepPersist && navigator.storage && navigator.storage.persist) {   // ask the browser not to clear it when space is low
      keepPersist = true; navigator.storage.persist().catch(() => {});
    }
  } catch (e) {
    keepNote('Could not keep this work on the device (' + (e && e.name === 'QuotaExceededError' ? 'no space left' : (e && e.message) || 'error') + '): it will be lost if the page reloads.');
  } finally {
    keepBusy = false;
    if (keepAgain) { keepAgain = false; workSave(); }
  }
}
// leaving the page (switching apps on a phone): write now, not in a moment
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden' && keepTimer) workSave(); });
window.addEventListener('pagehide', () => { if (keepTimer) workSave(); });

function allSave(list, cards) {
  const pics = {};
  for (const st of list) {
    const c = cards[st.id];
    if (allResults[st.id] && c) pics[st.id] = { img: c.querySelector('img').src, text: c.querySelector('small').textContent };
  }
  if (!Object.keys(pics).length) return;
  keepDo('put', 'all', { ids: list.map(s => s.id), pics, results: allResults }).catch(() => {});
}
function allRestore(a) {
  allResults = a.results || {};
  const grid = $('allGrid'); grid.innerHTML = '';
  for (const id of a.ids) {
    const st = styleOf(id); if (!st) continue;
    const card = allCard(st), p = a.pics[id];
    card.classList.remove('wait');
    if (p) { card.querySelector('img').src = p.img; card.querySelector('small').textContent = p.text; }
    else card.querySelector('small').textContent = 'not converted';
    if (id === styleId && result && allResults[id]) card.classList.add('on');
    grid.appendChild(card);
  }
  $('allPanel').hidden = false;
  $('allState').textContent = 'Tap a picture to choose that style: its embroidery opens above, ready to download.';
}

function keepNote(err) {
  const el = $('keepNote');
  if (!el) return;
  if (err) { el.hidden = false; $('keepText').textContent = err; $('keepText').style.color = 'var(--err)'; return; }
  el.hidden = !origFile; $('keepText').style.color = '';
  $('keepText').textContent = 'Your file, settings and result are kept in this browser, so a page reload does not lose them.';
}
$('keepForget').onclick = async () => {
  clearTimeout(keepTimer); keepTimer = null; keepRestoring = true;
  try { await keepDo('clear'); } catch (e) { /* nothing kept */ }
  try { sessionStorage.removeItem('svg2pes.restoring'); } catch (e) {}
  location.reload();
};
// "Clear results": the embroidery goes from the page and from what is kept; the file and settings stay
$('clearResult').onclick = () => {
  if (allRun) return;
  result = null; allResults = {}; maskImg = null; tapEnd();
  $('allPanel').hidden = true; $('allGrid').innerHTML = '';
  $('empty').style.display = '';
  $('prog').max = 0; $('prog').value = 0; $('prog').disabled = true; $('play').disabled = true;
  $('dlPes').disabled = true; $('dlPng').disabled = true; $('clearResult').disabled = true;
  $('stats').innerHTML = '<div class="hint">Nothing converted yet.</div>';
  showColours(); packButton(); draw();
  setMsgs([['ok', 'Results cleared. The file and settings are still here: press Convert to make a new one.']]);
  keepDo('delete', 'all').catch(() => {});
  if (origFile) workChanged();
};
$('keepRestore').onclick = () => { $('keepRestore').hidden = true; workRestore(true); };

async function workRestore(asked) {
  let w = null;
  try { w = await keepDo('get', 'work'); } catch (e) { return; }
  if (!w || !w.orig || file) return;
  // the page closed while bringing the work back last time (a phone out of memory?): ask first
  let crashed = false;
  try { crashed = !!sessionStorage.getItem('svg2pes.restoring'); sessionStorage.setItem('svg2pes.restoring', '1'); } catch (e) {}
  if (crashed && !asked) {
    try { sessionStorage.removeItem('svg2pes.restoring'); } catch (e) {}
    $('keepNote').hidden = false; $('keepRestore').hidden = false;
    $('keepText').textContent = `The page closed while bringing back your last work (“${w.orig.name}”).`;
    return;
  }
  keepRestoring = true;
  try {
    const of = new File([w.orig.buf], w.orig.name, { type: w.orig.type });
    keepBufs.set(of, w.orig.buf);
    await pick(of);
    if (file !== of) return;                                // not readable now, or another file was chosen
    if (w.cur) {
      const f = new File([w.cur.buf], w.cur.name, { type: 'image/svg+xml' });
      keepBufs.set(f, w.cur.buf);
      f._chart = false; if (w.cur.styled) f._styled = w.cur.styled;
      file = f; svgGone = w.svgGone || null;
      if (svgGone && svgGone.size) svgText = await of.text();
      await showThumb(f); editShown(true);
      await inspect();
    }
    if (w.style && styleOf(w.style) && !file._pes) applyStyle(w.style);
    for (const o of schema) if (w.opts && w.opts[o.name] !== undefined && o.name !== 'layer' && o.name !== 'fills_layer')
      try { setValue(o, w.opts[o.name]); } catch (e) { /* field gone in a newer version */ }
    for (const id of ['opt_layer', 'opt_fills_layer']) {    // the layer lists were filled by inspect
      const el = $(id), v = w.opts && w.opts[id.slice(4)];
      if (el && v && [...el.options].some(x => x.value === v)) el.value = v;
    }
    sizeTouched = !!w.sizeTouched;
    applyMode(); styleNote();
    if (chart) {
      if (w.chartState && chartData) chartEdited({ state: w.chartState, text: w.chartErase || '' });
      const img = $('chartImg');                            // showChart centres the frame once its picture loads
      await new Promise(r => { if (img.complete && img.naturalWidth) setTimeout(r, 60); else img.addEventListener('load', () => setTimeout(r, 0), { once: true }); });
      if (w.chartFit) { const r = document.querySelector(`input[name=chartFit][value=${w.chartFit}]`); if (r) r.checked = true; }
      if (w.frame) { Object.assign(chart, w.frame); clampCross(); clampFrame(); }
      chartLayout();
    }
    colourSwaps = w.colourSwaps || {}; colourOrder = w.colourOrder || null; crossAs = w.crossAs || {};
    pickedColours = Array.isArray(w.pickedColours) ? w.pickedColours : []; pickShown();
    if (w.result) showResult(w.result, true);
    try { const a = await keepDo('get', 'all'); if (a && origFile === of) allRestore(a); } catch (e) {}
    const when = new Date(w.t).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
    setMsgs([['ok', `Your last work was brought back (kept in this browser, ${when}).`
      + (w.result ? ' The result is ready to download.' : '')]]);
  } catch (e) {
    setMsgs([['warn', 'Could not bring back your last work: ' + esc(e.message)]]);
  } finally {
    keepRestoring = false;
    try { sessionStorage.removeItem('svg2pes.restoring'); } catch (e) {}
    keepNote();
  }
}

initOptions().then(() => workRestore(), e => setMsgs([['err', (BROWSER ? 'Could not load the program: ' : 'Server unavailable: ') + e.message]]));
