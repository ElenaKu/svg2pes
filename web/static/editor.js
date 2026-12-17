// Editor for the uploaded file: remove what should not be embroidered.
//  - SVG drawings: tap shapes (or drag a box around them) and delete them, or every shape of a colour.
//    The result is a new SVG without those shapes; the converter never sees them. Selected shapes can
//    also get a stitch style of their own (appliqué, satin, tatami, fluffy, Jacobean, lace, cross...): they carry data-stitch="..." in
//    the new SVG, and the converter sews them in that style under the rest (see areas.py).
//  - Cross-stitch charts (.xsd): erase cells with a brush or a box, or whole thread colours; each
//    can be limited to crosses, back stitches or french knots. The result is the converter's
//    chart_erase option (see crossstitch.parse_erase / chart_erase, mirrored here for the picture).
// Everything happens on the page; index.html opens it with Editor.svg(...) / Editor.chart(...).
'use strict';
(() => {
const KINDS = 'xlk';                         // crosses, back stitches (lines), knots
const KIND_NAMES = { x: 'Crosses', l: 'Back stitches', k: 'Knots' };
const SHAPE_SEL = 'path,rect,circle,ellipse,polygon,polyline,line,text,use,image';
const NOT_DRAWN = 'defs,clipPath,mask,pattern,symbol,marker,linearGradient,radialGradient,filter';
// stitch styles for chosen areas (areas.AREA_STYLES, areafill.FILLINGS): label, hint, colour of the
// marking on the picture, group. The first group are buttons; the others are in a "More stitches" list
const STYLE_GROUPS = { machine: 'Machine', hand: 'Hand-stitch look', jacobean: 'Jacobean fillings', lace: 'Lace', cross: 'Cross stitch' };
const STYLES = {
  applique: ['Appliqué', 'Sewn on a piece of fabric: placement line, stop to lay the fabric, tack-down, stop to trim it, satin border', '#7b1fa2', 'machine'],
  satin: ['Satin', 'Dense satin across the area (tatami where it is wider than 7 mm)', '#e65100', 'machine'],
  tatami: ['Tatami', 'Dense machine fill of short stitches', '#00796b', 'machine'],
  fluffy: ['Fluffy', 'Fluffy satin with ragged fur-like edges over a light base, along the length of each piece (like the Fluffy style)', '#ad1457', 'hand'],
  'hand-satin': ['Hand satin', 'Even rows of long satin along each piece, like satin stitch by hand', '#ad1457', 'hand'],
  'hand-longshort': ['Long-and-short rows', 'Straight rows of long and short stitches, like hand shading', '#ad1457', 'hand'],
  textured: ['Textured fill', 'Dense long stitches from end to end of each piece, feathered at the edge (like the Textured fill style)', '#ad1457', 'hand'],
  hatch: ['Hatching', 'Sparse light rows, like a pencil sketch', '#ad1457', 'hand'],
  'cross-hatch': ['Cross-hatching', 'Two layers of sparse rows that cross, like the Sketch styles', '#ad1457', 'hand'],
  'long-and-short': ['Long-and-short (follows the shape)', 'Crewel long-and-short that follows the form', '#6d4c41', 'jacobean'],
  'stem-rows': ['Stem-stitch rows', 'Rows of stem stitch that follow the form', '#6d4c41', 'jacobean'],
  knots: ['French knots', 'Close French knots', '#6d4c41', 'jacobean'],
  dots: ['Scattered knots', 'Knots scattered over the area', '#6d4c41', 'jacobean'],
  seeding: ['Seeding', 'Tiny straight stitches scattered at random', '#6d4c41', 'jacobean'],
  brick: ['Brick', 'Short stitches in staggered rows, like bricks', '#6d4c41', 'jacobean'],
  trellis: ['Trellis', 'A square trellis of laid threads tied at the crossings', '#6d4c41', 'jacobean'],
  lattice: ['Lattice with knots', 'A laid lattice with a knot in every square', '#6d4c41', 'jacobean'],
  triangles: ['Triangle net', 'Three families of lines that make a net of triangles', '#6d4c41', 'jacobean'],
  laid: ['Laid and couched', 'Close laid threads held by a sparse grid on top', '#6d4c41', 'jacobean'],
  fishbone: ['Fishbone', 'Open V stitches to a vein down the middle', '#6d4c41', 'jacobean'],
  chevron: ['Chevron', 'Rows of zigzag', '#6d4c41', 'jacobean'],
  waves: ['Waves', 'Rows of waves', '#6d4c41', 'jacobean'],
  contour: ['Contour rows', 'Rows that follow the edge, one inside the other', '#6d4c41', 'jacobean'],
  'lace-net': ['Lace net', 'The tied diamond net of the lace style with a cord round the edge', '#1565c0', 'lace'],
  'lace-beads': ['Lace net + beads', 'The lace net edged with a string of beads', '#1565c0', 'lace'],
  'lace-satin': ['Lace net + satin edge', 'The lace net edged with a narrow satin cord', '#1565c0', 'lace'],
  pearls: ['Pearls', 'Rows of big and small star-stitch pearls', '#1565c0', 'lace'],
  cross: ['Cross stitch', 'Machine cross stitch on a 2 mm grid (the same grid for every area, so the crosses line up)', '#2e7d32', 'cross'],
  'half-cross': ['Half crosses', 'Only one leg of every cross: a lighter cover', '#2e7d32', 'cross'],
};
// a <select> with every style but the machine ones, by group; onPick(key) when one is chosen
function moreStyles(onPick) {
  const s = document.createElement('select');
  s.className = 'small'; s.style.width = 'auto'; s.style.flex = '0 0 auto'; s.style.maxWidth = '100%'; s.title = 'More stitches for the selected areas: hand-stitch look, Jacobean fillings, lace, cross stitch';
  s.innerHTML = '<option value="">More stitches…</option>' + Object.entries(STYLE_GROUPS).filter(([g]) => g !== 'machine').map(([g, gl]) =>
    `<optgroup label="${gl}">` + Object.entries(STYLES).filter(([, v]) => v[3] === g)
      .map(([k, v]) => `<option value="${k}" title="${v[1].replace(/"/g, '&quot;')}">${v[0]}</option>`).join('') + '</optgroup>').join('');
  s.onchange = () => { const k = s.value; s.value = ''; if (k) onPick(k); };
  return s;
}

const css = `
#ed { position: fixed; inset: 0; z-index: 1000; background: rgba(0,0,0,.5); display: none; }
#ed.on { display: flex; align-items: center; justify-content: center; }
#ed .ebox { background: var(--panel, #fff); color: var(--ink, #222); width: min(1180px, 96vw); height: min(920px, 94vh);
  height: min(920px, 94dvh); display: flex; flex-direction: column; border-radius: 12px; overflow: hidden; box-shadow: 0 10px 40px rgba(0,0,0,.35); }
#ed .ehead { display: flex; gap: 8px; align-items: center; padding: 10px 14px; border-bottom: 1px solid var(--line, #ddd); flex-wrap: wrap; }
#ed .ehead h3 { margin: 0; font-size: 16px; flex: 1; min-width: 160px; }
#ed .etools { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; padding: 8px 14px; border-bottom: 1px solid var(--line, #ddd); font-size: 14px; }
#ed .etools .grp { display: flex; gap: 4px; align-items: center; flex-wrap: wrap; }
#ed .etools .sep { width: 1px; align-self: stretch; background: var(--line, #ddd); margin: 0 4px; }
#ed button[aria-pressed=true] { background: var(--ink, #222); color: var(--panel, #fff); border-color: var(--ink, #222); }
#ed button.done { background: var(--accent, #c2185b); border-color: var(--accent, #c2185b); color: var(--accent-ink, #fff); font-weight: 600; }
#ed .emain { flex: 1; display: flex; min-height: 0; }
#ed .estage { flex: 1; position: relative; background: #fff; overflow: hidden; touch-action: none; user-select: none; -webkit-user-select: none; min-height: 0; }
#ed .estage > div.svghost, #ed .estage > canvas { position: absolute; inset: 0; width: 100%; height: 100%; display: block; }
#ed .estage.pan { cursor: grab; }
#ed .ebandsel { position: absolute; border: 1.5px dashed #c2185b; background: rgba(194,24,91,.08); pointer-events: none; display: none; }
#ed .eside { width: 270px; border-left: 1px solid var(--line, #ddd); overflow: auto; padding: 10px 12px; font-size: 13.5px; }
#ed .eside h4 { margin: 4px 0 6px; font-size: 12px; text-transform: uppercase; letter-spacing: .05em; color: var(--muted, #777); }
#ed .eside label.col { display: flex; gap: 7px; align-items: center; padding: 3px 0; cursor: pointer; }
#ed .eside label.col i { flex: none; width: 18px; height: 18px; border-radius: 4px; border: 1px solid rgba(0,0,0,.25); }
#ed .eside label.col span { flex: 1; line-height: 1.2; }
#ed .eside label.col small { color: var(--muted, #777); display: block; }
#ed .eside label.col.off span { text-decoration: line-through; opacity: .6; }
#ed .efoot { display: flex; gap: 6px; align-items: center; padding: 8px 14px; border-top: 1px solid var(--line, #ddd); flex-wrap: wrap; font-size: 13px; }
#ed .efoot .status { flex: 1; color: var(--muted, #777); min-width: 180px; }
#ed .ehint { color: var(--muted, #777); font-size: 12.5px; padding: 0 14px 6px; }
@media (max-width: 760px) {
  #ed .ebox { width: 100vw; height: 100vh; height: 100dvh; border-radius: 0; }
  #ed .emain { flex-direction: column; }
  #ed .eside { width: auto; border-left: 0; border-top: 1px solid var(--line, #ddd); max-height: 30%; flex: none; }
  #ed .etools { padding: 6px 10px; } #ed .ehead { padding: 8px 10px; } #ed .efoot { padding: 6px 10px; }
}`;

let root = null;
function el(tag, attrs = {}, html = '') {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (html) e.innerHTML = html;
  return e;
}
function btn(label, title, cls = 'small') {
  const b = el('button', { type: 'button', class: cls, title: title || label });
  b.textContent = label;
  return b;
}
function esc(t) { return String(t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]); }
const plural = (n, one, many) => `${n.toLocaleString('en-US')} ${n === 1 ? one : many}`;

// The modal: head (title, Cancel, Done), tools, stage + side list, foot (status, undo, zoom)
function shell(title) {
  if (!root) {
    document.head.appendChild(el('style', {}, css));
    root = el('div', { id: 'ed', role: 'dialog', 'aria-modal': 'true' });
    document.body.appendChild(root);
  }
  root.innerHTML = `<div class="ebox">
    <div class="ehead"><h3></h3></div>
    <div class="etools"></div>
    <div class="ehint"></div>
    <div class="emain"><div class="estage"><div class="ebandsel"></div></div><div class="eside"></div></div>
    <div class="efoot"><span class="status" role="status"></span></div></div>`;
  const q = s => root.querySelector(s);
  q('h3').textContent = title;
  const ui = { head: q('.ehead'), tools: q('.etools'), hint: q('.ehint'), stage: q('.estage'), side: q('.eside'),
               foot: q('.efoot'), status: q('.status'), band: q('.ebandsel') };
  ui.cancel = btn('Cancel', 'Close without changes'); ui.done = btn('Done', 'Use the edited design', 'small done');
  ui.head.append(ui.cancel, ui.done);
  ui.undo = btn('↶ Undo', 'Undo (Ctrl+Z)'); ui.redo = btn('↷ Redo', 'Redo (Ctrl+Y)');
  ui.reset = btn('Restore all', 'Bring back everything that was removed');
  ui.zout = btn('−', 'Zoom out'); ui.zin = btn('+', 'Zoom in'); ui.fit = btn('Fit', 'Show the whole design');
  ui.pan = btn('✋ Move', 'Drag to move the picture (or drag with two fingers, the right mouse button, or Space held)');
  ui.pan.setAttribute('aria-pressed', 'false');
  ui.foot.append(ui.undo, ui.redo, ui.reset, ui.zout, ui.zin, ui.fit, ui.pan);
  root.classList.add('on');
  document.documentElement.style.overflow = 'hidden';
  // on a phone the hint takes room from the picture: it goes away at the first touch on it
  ui.stage.addEventListener('pointerdown', () => { if (window.matchMedia('(max-width: 760px)').matches) ui.hint.style.display = 'none'; }, { once: true });
  return ui;
}
function close() {
  if (root) { root.classList.remove('on'); root.innerHTML = ''; }
  document.documentElement.style.overflow = '';
  document.removeEventListener('keydown', keyHandler, true);
  document.removeEventListener('keyup', keyUp, true);
}
let keyHandler = null, keyUp = null;

// Pointer gestures on the stage: tap, drag (tool), pan (Move button / two fingers / right or
// middle button / Space), pinch and wheel zoom. h: {tap(x, y, e), dragStart(x, y), drag(x, y),
// dragEnd(x, y), dragCancel(), pan(dx, dy), zoom(factor, x, y)}; x, y relative to the stage.
function gestures(stage, ui, h) {
  const ptr = new Map();
  let start = null, mode = null, pinch = null, space = false;
  const pos = e => { const r = stage.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  stage.addEventListener('contextmenu', e => e.preventDefault());
  stage.addEventListener('pointerdown', e => {
    stage.setPointerCapture(e.pointerId);
    ptr.set(e.pointerId, pos(e));
    if (ptr.size === 2) {
      if (mode === 'drag') h.dragCancel();
      mode = 'pinch'; pinch = null; return;
    }
    if (ptr.size > 2) return;
    const [x, y] = pos(e);
    start = { x, y, panning: e.button === 1 || e.button === 2 || space || ui.pan.getAttribute('aria-pressed') === 'true' };
    mode = null;
  });
  stage.addEventListener('pointermove', e => {
    if (!ptr.has(e.pointerId)) return;
    const prev = ptr.get(e.pointerId), p = pos(e);
    ptr.set(e.pointerId, p);
    if (mode === 'pinch') {
      if (ptr.size < 2) return;
      const [a, b] = [...ptr.values()];
      const d = Math.hypot(a[0] - b[0], a[1] - b[1]), c = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
      if (pinch) { h.pan(c[0] - pinch.c[0], c[1] - pinch.c[1]); h.zoom(d / pinch.d, c[0], c[1]); }
      pinch = { d: Math.max(1, d), c };
      return;
    }
    if (!start) return;
    if (!mode) {
      if (Math.hypot(p[0] - start.x, p[1] - start.y) < 6) return;
      mode = start.panning ? 'pan' : 'drag';
      if (mode === 'drag') h.dragStart(start.x, start.y);
    }
    if (mode === 'pan') h.pan(p[0] - prev[0], p[1] - prev[1]);
    else h.drag(p[0], p[1]);
  });
  const up = e => {
    if (!ptr.has(e.pointerId)) return;
    const p = ptr.get(e.pointerId);
    ptr.delete(e.pointerId);
    if (mode === 'pinch') { if (!ptr.size) { mode = null; start = null; } return; }
    if (e.type === 'pointerup' && start && !mode && !start.panning) h.tap(start.x, start.y, e);
    if (mode === 'drag') e.type === 'pointerup' ? h.dragEnd(p[0], p[1]) : h.dragCancel();
    start = null; mode = null;
  };
  stage.addEventListener('pointerup', up); stage.addEventListener('pointercancel', up);
  stage.addEventListener('wheel', e => {
    e.preventDefault();
    const [x, y] = pos(e);
    h.zoom(Math.exp(-e.deltaY * 0.0015), x, y);
  }, { passive: false });
  const setSpace = on => { space = on; stage.classList.toggle('pan', on || ui.pan.getAttribute('aria-pressed') === 'true'); };
  ui.pan.onclick = () => {
    ui.pan.setAttribute('aria-pressed', ui.pan.getAttribute('aria-pressed') === 'true' ? 'false' : 'true'); setSpace(space);
  };
  const cx = () => [stage.clientWidth / 2, stage.clientHeight / 2];
  ui.zin.onclick = () => h.zoom(1.4, ...cx());
  ui.zout.onclick = () => h.zoom(1 / 1.4, ...cx());
  return { setSpace };
}

// Undo history of whole states (small: sets of numbers / a byte per chart cell)
function history(initial, clone, onChange) {
  const past = [], future = [];
  let cur = clone(initial);
  return {
    get: () => cur,
    push(next) { past.push(cur); if (past.length > 200) past.shift(); future.length = 0; cur = next; onChange(); },
    undo() { if (past.length) { future.push(cur); cur = past.pop(); onChange(); } },
    redo() { if (future.length) { past.push(cur); cur = future.pop(); onChange(); } },
    canUndo: () => past.length > 0, canRedo: () => future.length > 0,
  };
}

function keys(ui, h) {
  keyHandler = e => {
    if (!root || !root.classList.contains('on')) return;
    if (e.target && /INPUT|SELECT|TEXTAREA/.test(e.target.tagName) && e.key !== 'Escape') return;
    const mod = e.ctrlKey || e.metaKey;
    if (mod && e.key.toLowerCase() === 'z') { e.preventDefault(); e.shiftKey ? h.redo() : h.undo(); }
    else if (mod && e.key.toLowerCase() === 'y') { e.preventDefault(); h.redo(); }
    else if (e.key === 'Escape') { e.preventDefault(); h.escape(); }
    else if (e.key === 'Delete' || e.key === 'Backspace') { if (h.del) { e.preventDefault(); h.del(); } }
    else if (e.key === ' ' && h.space) { e.preventDefault(); if (!e.repeat) h.space(true); }
    else if (e.key === '+' || e.key === '=') { e.preventDefault(); ui.zin.click(); }
    else if (e.key === '-') { e.preventDefault(); ui.zout.click(); }
    else return;
    e.stopPropagation();
  };
  document.addEventListener('keydown', keyHandler, true);
  keyUp = e => { if (e.key === ' ' && h.space) h.space(false); };
  document.addEventListener('keyup', keyUp, true);
}

// ================================================================== SVG
// Shapes are numbered in document order (data-ed-i) in the original file; the editor shows a
// sanitised copy (no scripts or event handlers) in a shadow root, so ids of the drawing cannot
// clash with the page. Removing = leaving those numbers out of the original when it is written.
function svgDoc(text) {
  const doc = new DOMParser().parseFromString(text, 'image/svg+xml');
  if (doc.querySelector('parsererror') || doc.documentElement.localName !== 'svg') throw new Error('This SVG could not be read');
  let i = 0;
  for (const s of doc.documentElement.querySelectorAll(SHAPE_SEL))
    if (!s.closest(NOT_DRAWN)) s.setAttribute('data-ed-i', i++);
  return { doc, count: i };
}

function svgWrite(text, gone, style, threadOf) {
  const { doc } = svgDoc(text);
  for (const s of [...doc.querySelectorAll('[data-ed-i]')]) {
    const i = Number(s.getAttribute('data-ed-i'));
    if (gone.has(i)) { s.remove(); continue; }
    s.removeAttribute('data-ed-i');
    if (style && style.has(i)) {
      s.setAttribute('data-stitch', style.get(i));
      // sewn in the thread the design merged this colour into (areas.py reads data-thread)
      const th = threadOf && threadOf(i);
      if (th) s.setAttribute('data-thread', th); else s.removeAttribute('data-thread');
    } else { s.removeAttribute('data-stitch'); s.removeAttribute('data-thread'); }
  }
  return new XMLSerializer().serializeToString(doc);
}

function sanitize(svg) {
  for (const bad of [...svg.querySelectorAll('script,foreignObject,iframe,embed,object')]) bad.remove();
  for (const e of [svg, ...svg.querySelectorAll('*')]) {
    for (const a of [...e.attributes]) {
      const n = a.name.toLowerCase();
      if (n.startsWith('on') || (/href$/.test(n) && /^\s*javascript:/i.test(a.value))) e.removeAttribute(a.name);
    }
  }
}

// threads: {SVG fill colour #rrggbb: thread colour #rrggbb} from the last conversion (areas.thread_map):
// the drawing is shown in the thread colours, so "same colour" and the colour list work per thread
function openSvg({ text, name, gone: gone0, style: style0, threads, styles = true, done }) {
  const { doc, count } = svgDoc(text);
  const ui = shell('Edit the drawing');
  const INK = 'http://www.inkscape.org/namespaces/inkscape';
  ui.hint.textContent = 'Tap a shape to select it (tap again to unselect), or drag a box around shapes. '
    + 'Then press Delete, or pick a stitch style for them (the rest is sewn in the chosen mode). '
    + 'Pinch or use the mouse wheel to zoom; drag with two fingers or “Move” to look around.';
  // tools
  const tSel = btn('Select', 'Tap or box-select shapes, then delete them'), tDel = btn('Tap to delete', 'Every tapped shape (or box) is deleted at once');
  const bDel = btn('🗑 Delete selected', 'Delete the selected shapes (Delete key)'), bCol = btn('Select same colour', 'Add every shape of the selected colours');
  const bNone = btn('Clear selection', 'Unselect everything (Esc)'), bInv = btn('Keep only selected', 'Delete everything else that is shown');
  const bPart = btn('Select same part', 'Add every shape of the parts (petal, leaf...) of the selected shapes: the drawing was grouped into parts');
  let tool = 'select';
  const setTool = t => { tool = t; tSel.setAttribute('aria-pressed', t === 'select'); tDel.setAttribute('aria-pressed', t === 'delete'); };
  const g1 = el('div', { class: 'grp' }); g1.append(tSel, tDel);
  const g2 = el('div', { class: 'grp' }); g2.append(bDel, bCol, bInv, bNone);
  const hasParts = !!doc.querySelector('g[id^="part-"]');
  if (hasParts) g2.insertBefore(bPart, bCol);
  // stitch style for the selected shapes
  const g3 = el('div', { class: 'grp' });
  const sLab = el('span', {}, 'Stitch style:'); sLab.style.color = 'var(--muted, #777)';
  const bStyle = {};
  for (const [k, [label, hint, , g]] of Object.entries(STYLES)) if (g === 'machine') bStyle[k] = btn(label, hint + ' (for the selected shapes)');
  const sMore = moreStyles(k => setStyle(sel, k));
  const bPlain = btn('As the rest', 'The selected shapes are sewn like the rest of the design (in the chosen mode)');
  g3.append(sLab, ...Object.values(bStyle), sMore, bPlain);
  ui.tools.append(g1, el('span', { class: 'sep' }), g2);
  if (styles) ui.tools.append(el('span', { class: 'sep' }), g3);
  else ui.hint.textContent = ui.hint.textContent.replace(', or pick a stitch style for them (the rest is sewn in the chosen mode)', '');
  setTool('select');

  // drawing in a shadow root
  const host = el('div', { class: 'svghost' });
  ui.stage.insertBefore(host, ui.band);
  const sh = host.attachShadow({ mode: 'open' });
  sh.appendChild(el('style', {}, `:host { display: block; } svg { width: 100%; height: 100%; display: block; }
    [data-ed-gone] { display: none !important; }
    [data-ed-sel~=f] { fill: #0a84ff !important; fill-opacity: 1 !important; }
    [data-ed-sel~=s] { stroke: #0a84ff !important; stroke-opacity: 1 !important; }
    [data-ed-sel] { animation: edpulse 1s ease-in-out infinite alternate; }
    @keyframes edpulse { from { opacity: 1; } to { opacity: .55; } }
    .edhide { display: none !important; }
    ${Object.keys(STYLES).map(k => `[data-ed-style=${k}]:not([data-ed-sel]) { fill: url(#ed-st-${k}) !important; fill-opacity: 1 !important; }`).join('\n')}`));
  const svg = document.importNode(doc.documentElement, true);
  sanitize(svg);
  svg.removeAttribute('width'); svg.removeAttribute('height');
  svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
  sh.appendChild(svg);
  const shapes = [...svg.querySelectorAll('[data-ed-i]')];
  const byId = new Map(shapes.map(s => [Number(s.getAttribute('data-ed-i')), s]));
  // thread colours: every shape's own fill, and the thread it becomes
  const hex = c => { const m = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(c || ''); return m ? '#' + [m[1], m[2], m[3]].map(v => (+v).toString(16).padStart(2, '0')).join('') : null; };
  const threadOfShape = new Map();
  if (threads && Object.keys(threads).length) for (const [i, s] of byId) {
    const own = hex(getComputedStyle(s).fill), th = own && threads[own];
    if (th) threadOfShape.set(i, th);
  }
  let threadView = threadOfShape.size > 0;
  const showThreads = on => {
    threadView = on;
    for (const [i, s] of byId) { const th = threadOfShape.get(i); s.style.fill = on && th ? th : ''; }
  };
  showThreads(threadView);
  // view box: the file's, else its width/height, else the drawn extent
  let vb0 = null;
  const v = svg.viewBox && svg.viewBox.baseVal;
  if (v && v.width > 0 && v.height > 0) vb0 = [v.x, v.y, v.width, v.height];
  else {
    const W = parseFloat(doc.documentElement.getAttribute('width')), H = parseFloat(doc.documentElement.getAttribute('height'));
    if (W > 0 && H > 0) vb0 = [0, 0, W, H];
    else { try { const b = svg.getBBox(); vb0 = [b.x, b.y, b.width || 100, b.height || 100]; } catch (e) { vb0 = [0, 0, 100, 100]; } }
  }
  // hatch patterns that mark the shapes with a stitch style (sized to the drawing)
  {
    const NS = 'http://www.w3.org/2000/svg', u = Math.max(vb0[2], vb0[3]) / 90;
    const defs = document.createElementNS(NS, 'defs');
    const lines = { applique: `M0,${u} L${u},0`, satin: `M0,${u * 0.25} H${u} M0,${u * 0.75} H${u}`, tatami: `M0,${u / 2} H${u} M${u / 2},0 V${u}` };
    for (const [k, [, , c]] of Object.entries(STYLES)) {
      const p = document.createElementNS(NS, 'pattern');
      for (const [a, v] of Object.entries({ id: `ed-st-${k}`, patternUnits: 'userSpaceOnUse', width: u, height: u }))
        p.setAttribute(a, v);
      p.innerHTML = `<rect width="${u}" height="${u}" fill="#fff"/><path d="${lines[k] || `M0,${u} L${u},0`}" stroke="${c}" stroke-width="${u * 0.22}" fill="none"/>`;
      defs.appendChild(p);
    }
    svg.insertBefore(defs, svg.firstChild);
  }
  let vb = vb0.slice();
  const setVB = () => svg.setAttribute('viewBox', vb.join(' '));
  setVB();
  const unitsPerPx = () => Math.max(vb[2] / Math.max(1, host.clientWidth), vb[3] / Math.max(1, host.clientHeight));
  const toUser = (x, y) => {      // stage px -> user units (centre-aligned "meet")
    const u = unitsPerPx();
    return [vb[0] + vb[2] / 2 + (x - host.clientWidth / 2) * u, vb[1] + vb[3] / 2 + (y - host.clientHeight / 2) * u];
  };

  // layers: show one to work on it alone
  const layers = [...svg.querySelectorAll('g')].filter(g => g.getAttributeNS(INK, 'groupmode') === 'layer');
  let only = null;
  const showLayer = g => {
    only = g;
    for (const l of layers) l.classList.toggle('edhide', !!g && l !== g && !l.contains(g) && !g.contains(l));
    for (const b of ui.side.querySelectorAll('button[data-l]')) b.setAttribute('aria-pressed', String(b._layer === g));
    sel = new Set([...sel].filter(visible)); paint();
  };

  let sel = new Set();
  // a file that already has stitch styles (data-stitch, e.g. edited before and saved) starts with them
  if (!style0 || !style0.size) {
    style0 = new Map();
    for (const s of doc.querySelectorAll('[data-ed-i][data-stitch]')) {
      const k = s.getAttribute('data-stitch');
      if (STYLES[k]) style0.set(Number(s.getAttribute('data-ed-i')), k);
    }
  }
  // state: {gone: Set of removed shape numbers, style: Map shape number -> stitch style}
  const hist = history({ gone: new Set(gone0 || []), style: new Map(style0 || []) },
    s => ({ gone: new Set(s.gone), style: new Map(s.style) }),
    () => { sel = new Set([...sel].filter(i => !hist.get().gone.has(i))); paint(); });
  const visible = i => { const s = byId.get(i); return s && !hist.get().gone.has(i) && !(only && s.closest('.edhide')); };
  const colourOf = s => {
    const cs = getComputedStyle(s);
    return cs.fill && cs.fill !== 'none' ? cs.fill : (cs.stroke && cs.stroke !== 'none' ? cs.stroke : 'none');
  };
  function paint() {
    const { gone, style } = hist.get();
    for (const [i, s] of byId) {
      if (gone.has(i)) s.setAttribute('data-ed-gone', ''); else s.removeAttribute('data-ed-gone');
      if (style.has(i)) s.setAttribute('data-ed-style', style.get(i)); else s.removeAttribute('data-ed-style');
      if (sel.has(i)) {
        if (!s.hasAttribute('data-ed-sel')) {
          const cs = getComputedStyle(s);
          const f = cs.fill && cs.fill !== 'none', st = cs.stroke && cs.stroke !== 'none';
          s.setAttribute('data-ed-sel', (f ? 'f ' : '') + (st ? 's' : '') || 'f');
        }
      } else s.removeAttribute('data-ed-sel');
    }
    const left = [...byId.keys()].filter(i => !gone.has(i)).length;
    const styled = [...style.keys()].filter(i => !gone.has(i)).length;
    ui.status.textContent = `${plural(left, 'shape', 'shapes')} left · ${plural(gone.size, 'removed', 'removed')}`
      + (styled ? ` · ${plural(styled, 'shape', 'shapes')} with a stitch style` : '')
      + (sel.size ? ` · ${plural(sel.size, 'selected', 'selected')}` : '');
    bDel.disabled = bCol.disabled = bNone.disabled = bInv.disabled = bPart.disabled = !sel.size;
    for (const b of Object.values(bStyle)) b.disabled = !sel.size;
    sMore.disabled = !sel.size;
    bPlain.disabled = !sel.size || ![...sel].some(i => style.has(i));
    ui.undo.disabled = !hist.canUndo(); ui.redo.disabled = !hist.canRedo(); ui.reset.disabled = !gone.size && !style.size;
    legend();
  }
  const remove = ids => {
    ids = [...ids].filter(i => !hist.get().gone.has(i));
    if (!ids.length) return;
    const next = { gone: new Set(hist.get().gone), style: new Map(hist.get().style) };
    ids.forEach(i => { next.gone.add(i); next.style.delete(i); });
    sel = new Set(); hist.push(next);
  };
  const setStyle = (ids, st) => {          // st: a STYLES key, or null for "as the rest"
    ids = [...ids].filter(i => !hist.get().gone.has(i));
    if (!ids.length) return;
    const next = { gone: new Set(hist.get().gone), style: new Map(hist.get().style) };
    ids.forEach(i => (st ? next.style.set(i, st) : next.style.delete(i)));
    sel = new Set(); hist.push(next);
  };

  // hit test: the topmost visible shape at a point, with a little slack for thin lines
  function hit(x, y) {
    const r = host.getBoundingClientRect();
    const at = (px, py) => {
      const list = sh.elementsFromPoint ? sh.elementsFromPoint(r.left + px, r.top + py) : [];
      for (const e of list) {
        const s = e.closest && e.closest('[data-ed-i]');
        if (s && svg.contains(s)) { const i = Number(s.getAttribute('data-ed-i')); if (visible(i)) return i; }
      }
      return null;
    };
    let i = at(x, y);
    for (let rad = 3; i === null && rad <= 9; rad += 3)
      for (let a = 0; i === null && a < 8; a++) i = at(x + rad * Math.cos(a * Math.PI / 4), y + rad * Math.sin(a * Math.PI / 4));
    return i;
  }
  function inBox(x0, y0, x1, y1) {
    const r = host.getBoundingClientRect();
    const L = r.left + Math.min(x0, x1), R = r.left + Math.max(x0, x1), T = r.top + Math.min(y0, y1), B = r.top + Math.max(y0, y1);
    const out = [];
    for (const [i, s] of byId) {
      if (!visible(i)) continue;
      const b = s.getBoundingClientRect();
      if (!b.width && !b.height) continue;
      if (b.left >= L && b.right <= R && b.top >= T && b.bottom <= B) out.push(i);
    }
    return out;
  }
  let band = null;
  const showBand = (x, y) => Object.assign(ui.band.style, { display: 'block', left: Math.min(band[0], x) + 'px', top: Math.min(band[1], y) + 'px',
    width: Math.abs(x - band[0]) + 'px', height: Math.abs(y - band[1]) + 'px' });
  const g = gestures(ui.stage, ui, {
    tap(x, y) {
      const i = hit(x, y);
      if (i === null) { if (tool === 'select' && sel.size) { sel = new Set(); paint(); } return; }
      if (tool === 'delete') { remove([i]); return; }
      sel.has(i) ? sel.delete(i) : sel.add(i);
      paint();
    },
    dragStart(x, y) { band = [x, y]; showBand(x, y); },
    drag(x, y) { if (band) showBand(x, y); },
    dragEnd(x, y) {
      if (!band) return;
      const ids = inBox(band[0], band[1], x, y);
      band = null; ui.band.style.display = 'none';
      if (tool === 'delete') remove(ids);
      else { ids.forEach(i => sel.add(i)); paint(); }
    },
    dragCancel() { band = null; ui.band.style.display = 'none'; },
    pan(dx, dy) { const u = unitsPerPx(); vb[0] -= dx * u; vb[1] -= dy * u; setVB(); },
    zoom(f, x, y) {
      const nw = Math.min(vb0[2] * 4, Math.max(vb0[2] / 200, vb[2] / f)), k = nw / vb[2];
      const [ux, uy] = toUser(x, y);
      vb = [ux - (ux - vb[0]) * k, uy - (uy - vb[1]) * k, vb[2] * k, vb[3] * k]; setVB();
    },
  });

  tSel.onclick = () => setTool('select');
  tDel.onclick = () => setTool('delete');
  bDel.onclick = () => remove(sel);
  bNone.onclick = () => { sel = new Set(); paint(); };
  bInv.onclick = () => remove([...byId.keys()].filter(i => visible(i) && !sel.has(i)));
  for (const [k, b] of Object.entries(bStyle)) b.onclick = () => setStyle(sel, k);
  bPlain.onclick = () => setStyle(sel, null);
  bCol.onclick = () => {
    const cols = new Set([...sel].map(i => colourOf(byId.get(i))));
    for (const i of byId.keys()) if (visible(i) && cols.has(colourOf(byId.get(i)))) sel.add(i);
    paint();
  };
  bPart.onclick = () => {
    const groups = new Set([...sel].map(i => byId.get(i).closest('g[id^="part-"]')).filter(Boolean));
    for (const [i, s] of byId) if (visible(i) && groups.has(s.closest('g[id^="part-"]'))) sel.add(i);
    paint();
  };
  ui.undo.onclick = () => hist.undo(); ui.redo.onclick = () => hist.redo();
  ui.reset.onclick = () => { sel = new Set(); hist.push({ gone: new Set(), style: new Map() }); };
  ui.fit.onclick = () => { vb = vb0.slice(); setVB(); };
  ui.cancel.onclick = close;
  ui.done.onclick = () => {
    const { gone } = hist.get();
    const style = new Map([...hist.get().style].filter(([i]) => !gone.has(i)));
    close();
    done({ gone: new Set(gone), style, text: gone.size || style.size ? svgWrite(text, gone, style, i => threadOfShape.get(i)) : text });
  };
  keys(ui, { undo: () => hist.undo(), redo: () => hist.redo(), escape: () => { if (sel.size) { sel = new Set(); paint(); } else close(); },
             del: () => remove(sel), space: on => g.setSpace(on) });

  // side: colours and layers
  let sideHtml = '';
  if (layers.length > 1) sideHtml += '<h4>Show layer</h4><div class="grp lay" style="display:flex;flex-wrap:wrap;gap:4px;margin-bottom:12px"></div>';
  sideHtml += '<h4>Colours</h4><div class="hint thr" style="margin:0 0 6px"></div><div class="cols"></div>';
  sideHtml += '<div class="stl" style="margin-top:14px"></div>';
  ui.side.innerHTML = sideHtml;
  if (layers.length > 1) {
    const box = ui.side.querySelector('.lay');
    const add = (label, l) => { const b = btn(label); b.dataset.l = '1'; b._layer = l; b.onclick = () => showLayer(l); box.appendChild(b); };
    add('All', null);
    for (const l of layers) add(l.getAttributeNS(INK, 'label') || l.id || 'layer', l);
    showLayer(null);
  }
  const cbox = ui.side.querySelector('.cols');
  const thrHint = ui.side.querySelector('.thr');
  function colourList() {
    const cols = new Map();
    for (const [i, s] of byId) { const c = colourOf(s); if (c !== 'none') cols.set(c, (cols.get(c) || 0) + 1); }
    cbox.innerHTML = '';
    for (const [c, n] of [...cols].sort((a, b) => b[1] - a[1]).slice(0, 60)) {
      const b = el('label', { class: 'col' }, `<i style="background:${esc(c)}"></i><span>${esc(hex(c) || c)}<small>${plural(n, 'shape', 'shapes')}</small></span>`);
      b.onclick = () => { for (const i of byId.keys()) if (visible(i) && colourOf(byId.get(i)) === c) sel.add(i); paint(); };
      cbox.appendChild(b);
    }
    if (!threadOfShape.size) { thrHint.textContent = 'Tap a colour to select all its shapes. Convert first to see the colours merged into threads.'; return; }
    const nt = new Set(threadOfShape.values()).size;
    thrHint.innerHTML = (threadView
      ? `The drawing in its ${nt} thread colours, as the embroidery sews it. Tap a colour to select all its shapes. `
      : 'The drawing in its own colours. ')
      + `<a href="#" class="tog">${threadView ? 'Show the SVG colours' : 'Show the thread colours'}</a>`;
    thrHint.querySelector('.tog').onclick = e => { e.preventDefault(); showThreads(!threadView); sel = new Set(); colourList(); paint(); };
  }
  // which stitch styles are given, with their marking; tap one to select its shapes
  function legend() {
    const box = ui.side.querySelector('.stl');
    if (!box) return;
    const { gone, style } = hist.get(), n = {};
    for (const [i, k] of style) if (!gone.has(i)) n[k] = (n[k] || 0) + 1;
    box.innerHTML = '';
    if (!Object.keys(n).length) return;
    box.innerHTML = '<h4>Stitch styles</h4><div class="hint" style="margin:0 0 6px">Sewn first, in this style; '
      + 'the rest of the design goes on top. Only coloured areas take a style, not the outlines</div>';
    for (const [k, c] of Object.entries(n)) {
      const [label, hint, col] = STYLES[k];
      const b = el('label', { class: 'col', title: hint },
        `<i style="background:repeating-linear-gradient(45deg,${col} 0 3px,#fff 3px 6px)"></i><span>${esc(label)}<small>${plural(c, 'shape', 'shapes')}</small></span>`);
      b.onclick = () => { for (const [i, kk] of hist.get().style) if (kk === k && visible(i)) sel.add(i); paint(); };
      box.appendChild(b);
    }
  }
  colourList();
  paint();
}

// ================================================================== thread colours (eyedropper)
// The user picks the thread colours with an eyedropper: a tap on the drawing takes the colour of
// the shape under it. Every colour area of the drawing is then sewn in the nearest picked thread
// (the converter's pick_colors, handfill.reduce_palette); the picture can show that beforehand.
// picked: ['#rrggbb'] to start from; done(list) with the new list ([] = automatic colours again).
function rgbOf(c) {
  const m = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(c || '');
  if (m) return [+m[1], +m[2], +m[3]];
  const h = /^#([0-9a-f]{6})$/i.exec(c || '');
  return h ? [0, 2, 4].map(i => parseInt(h[1].slice(i, i + 2), 16)) : null;
}
const toHex = rgb => '#' + rgb.map(v => Math.round(v).toString(16).padStart(2, '0')).join('');
function lab([r, g, b]) {             // sRGB 0..255 -> CIE Lab (D65), as skimage's rgb2lab
  const lin = v => { v /= 255; return v > 0.04045 ? ((v + 0.055) / 1.055) ** 2.4 : v / 12.92; };
  const [R, G, B] = [lin(r), lin(g), lin(b)];
  const f = t => t > 216 / 24389 ? Math.cbrt(t) : (24389 / 27 * t + 16) / 116;
  const x = f((0.4124564 * R + 0.3575761 * G + 0.1804375 * B) / 0.95047);
  const y = f(0.2126729 * R + 0.7151522 * G + 0.0721750 * B);
  const z = f((0.0193339 * R + 0.1191920 * G + 0.9503041 * B) / 1.08883);
  return [116 * y - 16, 500 * (x - y), 200 * (y - z)];
}
function nearest(rgb, picked) {       // index of the nearest picked colour (CIELAB), as the converter
  const a = lab(rgb);
  let best = -1, bd = Infinity;
  picked.forEach((p, i) => { const b = lab(rgbOf(p)); const d = (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2; if (d < bd) { bd = d; best = i; } });
  return best;
}

function openPicker({ text, picked: picked0, done }) {
  const { doc } = svgDoc(text);
  const ui = shell('Pick thread colours');
  ui.hint.textContent = 'Eyedropper: tap the drawing to take the colour under your finger as a thread. '
    + 'Every part of the drawing is then sewn in the nearest of your threads, so pick one colour for each '
    + 'thread you want (a dark one for the outlines too). Pinch or use the mouse wheel to zoom.';
  ui.reset.textContent = 'Clear all'; ui.reset.title = 'Remove every picked colour';
  ui.done.textContent = 'Use these colours';
  const bMine = btn('Show in my threads', 'Show the drawing as it will be sewn: every part in the nearest picked thread');
  const bOwn = btn('Show the drawing’s colours', 'Show the drawing in its own colours');
  const gv = el('div', { class: 'grp' }); gv.append(bMine, bOwn);
  ui.tools.append(gv);

  const host = el('div', { class: 'svghost' });
  ui.stage.insertBefore(host, ui.band);
  ui.stage.style.cursor = 'crosshair';
  const sh = host.attachShadow({ mode: 'open' });
  sh.appendChild(el('style', {}, ':host { display: block; } svg { width: 100%; height: 100%; display: block; }'));
  const svg = document.importNode(doc.documentElement, true);
  sanitize(svg);
  svg.removeAttribute('width'); svg.removeAttribute('height');
  svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
  sh.appendChild(svg);
  // the background layer is never sewn: its shapes are not colours to pick
  const INK = 'http://www.inkscape.org/namespaces/inkscape';
  const isBg = s => { for (let g = s.parentElement; g && g !== svg; g = g.parentElement)
    if (g.localName === 'g' && /^background$/i.test(g.getAttributeNS(INK, 'label') || g.id || '')) return true; return false; };
  const shapes = [...svg.querySelectorAll('[data-ed-i]')].filter(s => !isBg(s));
  // a shape's colour: its fill (the middle stop of a gradient), else its stroke
  const gradColour = url => {
    const m = /url\(["']?#([^"')]+)/.exec(url || '');
    const g = m && svg.querySelector('#' + CSS.escape(m[1]));
    const stops = g ? [...g.querySelectorAll('stop')] : [];
    if (!stops.length) return null;
    const s = stops[Math.floor((stops.length - 1) / 2)];
    return rgbOf(getComputedStyle(s).stopColor || s.getAttribute('stop-color'));
  };
  const own = new Map(), part = new Map();      // shape -> [r, g, b]; 'fill' or 'stroke'
  for (const s of shapes) {
    const cs = getComputedStyle(s);
    let c = null, k = 'fill';
    if (cs.fill && cs.fill !== 'none') c = rgbOf(cs.fill) || gradColour(cs.fill);
    if (!c && cs.stroke && cs.stroke !== 'none') { c = rgbOf(cs.stroke) || gradColour(cs.stroke); k = 'stroke'; }
    if (c) { own.set(s, c); part.set(s, k); }
  }
  let vb0 = null;
  const v = svg.viewBox && svg.viewBox.baseVal;
  if (v && v.width > 0 && v.height > 0) vb0 = [v.x, v.y, v.width, v.height];
  else {
    const W = parseFloat(doc.documentElement.getAttribute('width')), H = parseFloat(doc.documentElement.getAttribute('height'));
    if (W > 0 && H > 0) vb0 = [0, 0, W, H];
    else { try { const b = svg.getBBox(); vb0 = [b.x, b.y, b.width || 100, b.height || 100]; } catch (e) { vb0 = [0, 0, 100, 100]; } }
  }
  svg.setAttribute('viewBox', vb0.join(' '));
  // start close on the drawing itself (not the empty page around it)
  try {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    const m0 = svg.getScreenCTM();
    for (const s of own.keys()) {
      const r = s.getBoundingClientRect();
      if (!r.width && !r.height) continue;
      x0 = Math.min(x0, r.left); y0 = Math.min(y0, r.top); x1 = Math.max(x1, r.right); y1 = Math.max(y1, r.bottom);
    }
    if (m0 && x1 > x0 && y1 > y0) {
      const inv = m0.inverse(), P = (x, y) => new DOMPoint(x, y).matrixTransform(inv);
      const a = P(x0, y0), b = P(x1, y1), pad = 0.04 * Math.max(b.x - a.x, b.y - a.y);
      const box = [a.x - pad, a.y - pad, b.x - a.x + 2 * pad, b.y - a.y + 2 * pad];
      if (box[2] > 0 && box[3] > 0 && box[2] * box[3] < 0.9 * vb0[2] * vb0[3]) vb0 = box;
    }
  } catch (e) { /* keep the file's view box */ }
  let vb = vb0.slice();
  const setVB = () => svg.setAttribute('viewBox', vb.join(' '));
  setVB();
  const unitsPerPx = () => Math.max(vb[2] / Math.max(1, host.clientWidth), vb[3] / Math.max(1, host.clientHeight));
  const toUser = (x, y) => {
    const u = unitsPerPx();
    return [vb[0] + vb[2] / 2 + (x - host.clientWidth / 2) * u, vb[1] + vb[3] / 2 + (y - host.clientHeight / 2) * u];
  };

  const norm = list => [...new Set((list || []).map(c => (c || '').toLowerCase()).filter(c => /^#[0-9a-f]{6}$/.test(c)))];
  const hist = history(norm(picked0), s => s.slice(), () => paint());
  let mine = hist.get().length > 0;
  function paint() {
    const P = hist.get();
    const on = mine && P.length > 0;
    for (const [s, c] of own) {
      const t = on ? P[nearest(c, P)] : '';
      if (part.get(s) === 'fill') s.style.fill = t; else s.style.stroke = t;
    }
    bMine.setAttribute('aria-pressed', String(on)); bOwn.setAttribute('aria-pressed', String(!on));
    bMine.disabled = !P.length;
    ui.status.textContent = P.length
      ? `${plural(P.length, 'thread colour', 'thread colours')} picked` + (on ? ' · the drawing is shown in them' : '')
      : 'No colours picked: the converter chooses them by itself';
    ui.undo.disabled = !hist.canUndo(); ui.redo.disabled = !hist.canRedo(); ui.reset.disabled = !P.length;
    side();
  }
  const add = c => { const P = hist.get(); if (!P.includes(c)) hist.push([...P, c]); };
  const drop = c => hist.push(hist.get().filter(x => x !== c));

  // the shape under a tap (topmost, a little slack for thin lines), its own colour
  function colourAt(x, y) {
    const r = host.getBoundingClientRect();
    const at = (px, py) => {
      for (const e of (sh.elementsFromPoint ? sh.elementsFromPoint(r.left + px, r.top + py) : [])) {
        const s = e.closest && e.closest('[data-ed-i]');
        if (s && own.has(s)) return own.get(s);
      }
      return null;
    };
    let c = at(x, y);
    for (let rad = 3; !c && rad <= 9; rad += 3)
      for (let a = 0; !c && a < 8; a++) c = at(x + rad * Math.cos(a * Math.PI / 4), y + rad * Math.sin(a * Math.PI / 4));
    return c && toHex(c);
  }
  let last = null;
  const move = (dx, dy) => { const u = unitsPerPx(); vb[0] -= dx * u; vb[1] -= dy * u; setVB(); };
  const g = gestures(ui.stage, ui, {
    tap(x, y) { const c = colourAt(x, y); if (c) add(c); },
    // a drag with one finger moves the picture (nothing to select here)
    dragStart(x, y) { last = [x, y]; },
    drag(x, y) { if (last) { move(x - last[0], y - last[1]); last = [x, y]; } },
    dragEnd() { last = null; }, dragCancel() { last = null; },
    pan: (dx, dy) => move(dx, dy),
    zoom(f, x, y) {
      const nw = Math.min(vb0[2] * 4, Math.max(vb0[2] / 200, vb[2] / f)), k = nw / vb[2];
      const [ux, uy] = toUser(x, y);
      vb = [ux - (ux - vb[0]) * k, uy - (uy - vb[1]) * k, vb[2] * k, vb[3] * k]; setVB();
    },
  });
  ui.pan.style.display = 'none';          // a drag already moves the picture
  bMine.onclick = () => { mine = true; paint(); };
  bOwn.onclick = () => { mine = false; paint(); };
  ui.undo.onclick = () => hist.undo(); ui.redo.onclick = () => hist.redo();
  ui.reset.onclick = () => hist.push([]);
  ui.fit.onclick = () => { vb = vb0.slice(); setVB(); };
  ui.cancel.onclick = close;
  ui.done.onclick = () => { const P = hist.get().slice(); close(); done(P); };
  keys(ui, { undo: () => hist.undo(), redo: () => hist.redo(), escape: close, space: on => g.setSpace(on) });

  // side: the picked threads (tap the swatch to change it, × to remove), the drawing's colours
  const counts = new Map();
  for (const c of own.values()) { const h = toHex(c); counts.set(h, (counts.get(h) || 0) + 1); }
  function side() {
    const P = hist.get();
    ui.side.innerHTML = `<h4>Your threads (${P.length})</h4><div class="mine"></div>`
      + '<h4 style="margin-top:14px">Colours in the drawing</h4><div class="hint" style="margin:0 0 6px">Tap one to add it as a thread (or tap the drawing)</div><div class="cols"></div>';
    const box = ui.side.querySelector('.mine');
    if (!P.length) box.innerHTML = '<div class="hint" style="margin:0">None yet: tap the drawing.</div>';
    const use = new Map();
    for (const c of own.values()) { if (!P.length) break; const i = nearest(c, P); use.set(i, (use.get(i) || 0) + 1); }
    P.forEach((c, i) => {
      const row = el('div', { class: 'col' });
      row.style.cssText = 'display:flex;gap:7px;align-items:center;padding:3px 0';
      const sw = el('input', { type: 'color', value: c, title: 'Change this thread colour' });
      sw.style.cssText = 'flex:none;width:28px;height:24px;padding:0;border:1px solid rgba(0,0,0,.25);border-radius:4px;background:none;cursor:pointer';
      sw.onchange = () => { const n = sw.value.toLowerCase(); const L = hist.get().slice(); if (!L.includes(n)) { L[i] = n; hist.push(L); } else paint(); };
      const t = el('span', {}, `${esc(c)}<small style="display:block;color:var(--muted,#777)">${use.get(i) ? plural(use.get(i), 'shape', 'shapes') : 'no shape is nearest to it'}</small>`);
      t.style.cssText = 'flex:1;line-height:1.2';
      const x = btn('×', 'Remove this thread colour'); x.onclick = () => drop(c);
      row.append(sw, t, x); box.appendChild(row);
    });
    const cbox = ui.side.querySelector('.cols');
    for (const [c, n] of [...counts].sort((a, b) => b[1] - a[1]).slice(0, 80)) {
      const on = P.includes(c);
      const b = el('label', { class: 'col', title: on ? 'Picked (tap to remove)' : 'Add as a thread colour' },
        `<i style="background:${c}"></i><span>${c}<small>${plural(n, 'shape', 'shapes')}${on ? ' · picked ✓' : ''}</small></span>`);
      b.onclick = () => (on ? drop(c) : add(c));
      cbox.appendChild(b);
    }
  }
  paint();
}

// ================================================================== charts
// data (from the server's inspect, chart_edit): {w, h, cells: base64 uint16 (palette index + 1,
// 0 = empty), palette: [{hex, name}], lines: [[x1, y1, x2, y2, p]], knots: [[x, y, p]]}
// state: {mask: Uint8Array(w*h), bits 1 = cross, 2 = back stitches, 4 = knots erased in that
// cell; colours: {index: 'xlk' kinds erased}}
const BIT = { x: 1, l: 2, k: 4 };
function chartCells(data) {
  if (data._cells) return data._cells;
  const bin = atob(data.cells), u = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
  const v = new DataView(u.buffer), out = new Int16Array(data.w * data.h);
  for (let i = 0; i < out.length; i++) out[i] = v.getUint16(2 * i, true) - 1;
  return (data._cells = out);
}
function emptyState(data) { return { mask: new Uint8Array(data.w * data.h), colours: {} }; }
function cloneState(s) { return { mask: s.mask.slice(), colours: Object.assign({}, s.colours) }; }
function stateEmpty(s) { return !s || (!Object.keys(s.colours).length && !s.mask.some(v => v)); }

// the converter's option text: rectangles of equal mask value (runs merged down rows), colours
function eraseText(data, s) {
  if (stateEmpty(s)) return '';
  const { w, h } = data, m = s.mask, out = [], open = new Map();   // key x,len,val -> rect
  for (let y = 0; y <= h; y++) {
    const runs = new Map();
    if (y < h) for (let x = 0; x < w;) {
      const val = m[y * w + x];
      if (!val) { x++; continue; }
      let e = x + 1;
      while (e < w && m[y * w + e] === val) e++;
      runs.set(`${x},${e - x},${val}`, [x, y, e - x, val]);
      x = e;
    }
    for (const [k, r] of open) {
      if (runs.has(k)) { r[3]++; runs.delete(k); } else { out.push(r); open.delete(k); }
    }
    for (const [k, [x, yy, len, val]] of runs) open.set(k, [x, yy, len, 1, val]);
  }
  const kinds = val => KINDS.split('').filter(k => val & BIT[k]).join('');
  const items = out.map(([x, y, rw, rh, val]) => `${x},${y},${rw},${rh}` + (val === 7 ? '' : '/' + kinds(val)));
  for (const [n, k] of Object.entries(s.colours)) if (k) items.push(`c${n}` + (k === KINDS ? '' : '/' + k));
  return items.join(';');
}

// what is left of the chart (same rules as crossstitch.chart_erase)
function applyErase(data, s) {
  const cells = chartCells(data).slice(), { w, h } = data;
  const col = n => (s && s.colours[n]) || '';
  const m = s ? s.mask : null;
  for (let i = 0; i < cells.length; i++)
    if (cells[i] >= 0 && ((m && m[i] & 1) || col(cells[i]).includes('x'))) cells[i] = -1;
  const erased = (px, py, bit) => {
    const cx = Math.floor(px), cy = Math.floor(py);
    return !!m && cx >= 0 && cx < w && cy >= 0 && cy < h && !!(m[cy * w + cx] & bit);
  };
  const lines = [];
  for (const [x1, y1, x2, y2, p] of data.lines) {
    if (col(p).includes('l')) continue;
    const ts = new Set([0, 1]);
    for (const [a, b] of [[x1, x2], [y1, y2]]) if (a !== b)
      for (let gg = Math.ceil(Math.min(a, b)); gg <= Math.floor(Math.max(a, b)); gg++) { const t = (gg - a) / (b - a); if (t > 0 && t < 1) ts.add(t); }
    const tl = [...ts].sort((a, b) => a - b);
    const L = Math.hypot(x2 - x1, y2 - y1) || 1, nx = -(y2 - y1) / L * 1e-4, ny = (x2 - x1) / L * 1e-4;
    let cur = null;
    for (let i = 0; i + 1 < tl.length; i++) {
      const t0 = tl[i], t1 = tl[i + 1], mx = x1 + (x2 - x1) * (t0 + t1) / 2, my = y1 + (y2 - y1) * (t0 + t1) / 2;
      if (erased(mx + nx, my + ny, 2) && erased(mx - nx, my - ny, 2)) cur = null;
      else if (cur && cur[1] === t0) cur[1] = t1;
      else { cur = [t0, t1]; lines.push([x1, y1, x2, y2, p, cur]); }
    }
  }
  const outLines = lines.map(([x1, y1, x2, y2, p, [a, b]]) => [x1 + (x2 - x1) * a, y1 + (y2 - y1) * a, x1 + (x2 - x1) * b, y1 + (y2 - y1) * b, p]);
  const knots = data.knots.filter(([x, y, p]) => !col(p).includes('k') && !erased(x, y, 4));
  return { cells, lines: outLines, knots, w, h };
}

// a picture of what is left, the stitched box (crosses, like the server's) and colours used
function chartSummary(data, s) {
  const a = applyErase(data, s), { w, h } = data;
  let x0 = w, y0 = h, x1 = -1, y1 = -1;
  const used = new Set();
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const c = a.cells[y * w + x];
    if (c < 0) continue;
    used.add(c);
    if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
  }
  a.lines.forEach(l => used.add(l[4])); a.knots.forEach(k => used.add(k[2]));
  if (x1 < 0) {                                 // no crosses left: box of the lines and knots
    const xs = [], ys = [];
    a.lines.forEach(([p, q, r, t]) => { xs.push(p, r); ys.push(q, t); });
    a.knots.forEach(([p, q]) => { xs.push(p); ys.push(q); });
    if (!xs.length) return null;
    x0 = Math.max(0, Math.floor(Math.min(...xs))); y0 = Math.max(0, Math.floor(Math.min(...ys)));
    x1 = Math.min(w - 1, Math.max(x0, Math.ceil(Math.max(...xs)) - 1)); y1 = Math.min(h - 1, Math.max(y0, Math.ceil(Math.max(...ys)) - 1));
  }
  const bw = x1 - x0 + 1, bh = y1 - y0 + 1, k = Math.max(1, Math.min(8, Math.floor(400 / Math.max(bw, bh))));
  const cv = document.createElement('canvas'); cv.width = bw * k; cv.height = bh * k;
  const g = cv.getContext('2d');
  g.fillStyle = '#fff'; g.fillRect(0, 0, cv.width, cv.height);
  for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) {
    const c = a.cells[y * w + x];
    if (c >= 0) { g.fillStyle = data.palette[c].hex; g.fillRect((x - x0) * k, (y - y0) * k, k, k); }
  }
  g.lineWidth = Math.max(1, k / 4); g.lineCap = 'round';
  for (const [p, q, r, t, c] of a.lines) {
    g.strokeStyle = data.palette[c].hex; g.beginPath(); g.moveTo((p - x0) * k, (q - y0) * k); g.lineTo((r - x0) * k, (t - y0) * k); g.stroke();
  }
  return { thumb: cv.toDataURL('image/png'), box: [x0, y0, bw, bh], colors: used.size,
           counts: { x: a.cells.reduce((n, c) => n + (c >= 0), 0), l: a.lines.length, k: a.knots.length } };
}

function openChart({ data, state, done }) {
  const ui = shell('Remove parts of the chart');
  const { w, h } = data, base = chartCells(data), pal = data.palette;
  const has = { x: base.some(c => c >= 0), l: data.lines.length > 0, k: data.knots.length > 0 };
  ui.hint.textContent = 'Paint over cells to erase them, drag a box, or tap a thread colour to erase all of it. '
    + 'Erased parts stay faint so you can see them; “Restore” paints them back.';
  // tools
  const tBrush = btn('Eraser', 'Paint over cells to erase them'), tBox = btn('Box', 'Drag a rectangle to erase'),
        tCol = btn('Whole colour', 'Tap a cross or a back stitch: its thread colour is erased everywhere');
  const sizeSel = el('select', { title: 'Eraser size, crosses', 'aria-label': 'Eraser size', style: 'width:auto;padding:4px 6px' });
  for (const n of [1, 2, 3, 5, 9]) sizeSel.add(new Option(`${n}×${n}`, n));
  const tRest = btn('Restore', 'Eraser and box bring erased cells back instead');
  tRest.setAttribute('aria-pressed', 'false');
  let tool = 'brush';
  const setTool = t => { tool = t; [[tBrush, 'brush'], [tBox, 'box'], [tCol, 'colour']].forEach(([b, n]) => b.setAttribute('aria-pressed', t === n)); sizeSel.style.display = t === 'brush' ? '' : 'none'; };
  const g1 = el('div', { class: 'grp' }); g1.append(tBrush, sizeSel, tBox, tCol, tRest);
  const kindBox = el('div', { class: 'grp' }, '<span style="color:var(--muted,#777)">Erase:</span>');
  const kindOn = {};
  for (const k of KINDS) {
    if (!has[k]) continue;
    const lab = el('label', { style: 'display:flex;gap:4px;align-items:center;cursor:pointer' }, `<input type="checkbox" checked> ${KIND_NAMES[k]}`);
    kindOn[k] = lab.querySelector('input');
    kindBox.appendChild(lab);
  }
  if (Object.keys(kindOn).length > 1) ui.tools.append(g1, el('span', { class: 'sep' }), kindBox);
  else ui.tools.append(g1);
  setTool('brush');
  const kinds = () => KINDS.split('').filter(k => kindOn[k] ? kindOn[k].checked : true).join('');
  tRest.onclick = () => tRest.setAttribute('aria-pressed', tRest.getAttribute('aria-pressed') === 'true' ? 'false' : 'true');
  const restoring = () => tRest.getAttribute('aria-pressed') === 'true';

  const cv = el('canvas');
  ui.stage.insertBefore(cv, ui.band);
  const g = cv.getContext('2d');
  let s = 10, ox = 0, oy = 0;          // px per cell, position of cell (0, 0) in stage px
  const fit = () => { const W = ui.stage.clientWidth, H = ui.stage.clientHeight; s = Math.max(0.5, Math.min(W / w, H / h) * 0.96); ox = (W - w * s) / 2; oy = (H - h * s) / 2; };
  let work = null;                      // state being changed by a drag, not yet in history
  const hist = history(state || emptyState(data), cloneState, () => { applied = null; draw(); side(); });
  const cur = () => work || hist.get();
  let applied = null, boxSel = null;
  function draw() {
    const dpr = window.devicePixelRatio || 1, W = ui.stage.clientWidth, H = ui.stage.clientHeight;
    if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); }
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.fillStyle = '#f3f1ec'; g.fillRect(0, 0, W, H);
    g.fillStyle = '#e6e2d9'; g.fillRect(ox, oy, w * s, h * s);   // white threads show on it
    const a = applied || (applied = applyErase(data, cur()));
    const xa = Math.max(0, Math.floor(-ox / s)), xb = Math.min(w, Math.ceil((W - ox) / s));
    const ya = Math.max(0, Math.floor(-oy / s)), yb = Math.min(h, Math.ceil((H - oy) / s));
    const gap = s >= 8 ? 1 : 0;
    for (let y = ya; y < yb; y++) for (let x = xa; x < xb; x++) {
      const c0 = base[y * w + x];
      if (c0 < 0) continue;
      const kept = a.cells[y * w + x] >= 0;
      g.globalAlpha = kept ? 1 : 0.13;
      g.fillStyle = pal[c0].hex;
      g.fillRect(ox + x * s, oy + y * s, s - gap, s - gap);
    }
    g.globalAlpha = 1;
    if (s >= 4) {                      // grid every 10 crosses, like a paper chart
      g.strokeStyle = 'rgba(0,0,0,.18)'; g.lineWidth = 1; g.beginPath();
      for (let x = Math.ceil(xa / 10) * 10; x <= xb; x += 10) { g.moveTo(ox + x * s + .5, oy + ya * s); g.lineTo(ox + x * s + .5, oy + yb * s); }
      for (let y = Math.ceil(ya / 10) * 10; y <= yb; y += 10) { g.moveTo(ox + xa * s, oy + y * s + .5); g.lineTo(ox + xb * s, oy + y * s + .5); }
      g.stroke();
    }
    g.lineCap = 'round';
    const lw = Math.max(1.5, s * 0.14);
    g.setLineDash([Math.max(2, s / 4), Math.max(2, s / 4)]); g.globalAlpha = 0.3; g.lineWidth = lw;
    for (const [x1, y1, x2, y2, p] of data.lines) { g.strokeStyle = pal[p].hex; g.beginPath(); g.moveTo(ox + x1 * s, oy + y1 * s); g.lineTo(ox + x2 * s, oy + y2 * s); g.stroke(); }
    g.setLineDash([]); g.globalAlpha = 1;
    for (const [x1, y1, x2, y2, p] of a.lines) { g.strokeStyle = pal[p].hex; g.beginPath(); g.moveTo(ox + x1 * s, oy + y1 * s); g.lineTo(ox + x2 * s, oy + y2 * s); g.stroke(); }
    const kr = Math.max(2, s * 0.28), keptK = new Set(a.knots);
    for (const kn of data.knots) {
      const [x, y, p] = kn;
      g.globalAlpha = keptK.has(kn) ? 1 : 0.2;
      g.fillStyle = pal[p].hex; g.strokeStyle = '#fff'; g.lineWidth = 1;
      g.beginPath(); g.arc(ox + x * s, oy + y * s, kr, 0, 7); g.fill(); g.stroke();
    }
    g.globalAlpha = 1;
    if (boxSel) {
      const [c0, r0, c1, r1] = boxCells(...boxSel);
      g.fillStyle = restoring() ? 'rgba(46,125,50,.15)' : 'rgba(194,24,91,.15)';
      g.strokeStyle = restoring() ? '#2e7d32' : '#c2185b'; g.lineWidth = 1.5; g.setLineDash([5, 4]);
      g.fillRect(ox + c0 * s, oy + r0 * s, (c1 - c0) * s, (r1 - r0) * s);
      g.strokeRect(ox + c0 * s, oy + r0 * s, (c1 - c0) * s, (r1 - r0) * s); g.setLineDash([]);
    }
    if (hover && tool === 'brush') {
      const n = Number(sizeSel.value), c = Math.floor(hover[0] - n / 2 + 0.5), r = Math.floor(hover[1] - n / 2 + 0.5);
      g.strokeStyle = restoring() ? '#2e7d32' : '#c2185b'; g.lineWidth = 1.5;
      g.strokeRect(ox + c * s, oy + r * s, n * s, n * s);
    }
    const st = cur(), gone = { x: 0, l: 0, k: 0 };
    gone.x = base.reduce((n, c, i) => n + (c >= 0 && a.cells[i] < 0), 0);
    ui.status.textContent = `Left: ${plural(a.cells.reduce((n, c) => n + (c >= 0), 0), 'cross', 'crosses')}`
      + (has.l ? `, ${plural(a.lines.length, 'back stitch', 'back stitches')}` : '')
      + (has.k ? `, ${plural(a.knots.length, 'knot', 'knots')}` : '')
      + (gone.x ? ` · ${plural(gone.x, 'cross', 'crosses')} erased` : '');
    ui.undo.disabled = !hist.canUndo(); ui.redo.disabled = !hist.canRedo(); ui.reset.disabled = stateEmpty(st);
  }
  let hover = null;
  const cellAt = (x, y) => [(x - ox) / s, (y - oy) / s];
  function boxCells(x0, y0, x1, y1) {
    const [a, b] = cellAt(x0, y0), [c, d] = cellAt(x1, y1);
    return [Math.max(0, Math.floor(Math.min(a, c))), Math.max(0, Math.floor(Math.min(b, d))),
            Math.min(w, Math.ceil(Math.max(a, c))), Math.min(h, Math.ceil(Math.max(b, d)))];
  }
  function markRect(st, c0, r0, c1, r1) {
    let bits = 0;
    for (const k of kinds()) bits |= BIT[k];
    if (!bits) return;
    for (let y = Math.max(0, r0); y < Math.min(h, r1); y++) for (let x = Math.max(0, c0); x < Math.min(w, c1); x++) {
      const i = y * w + x;
      st.mask[i] = restoring() ? st.mask[i] & ~bits : st.mask[i] | bits;
    }
  }
  function dab(st, fx, fy) {
    const n = Number(sizeSel.value), c = Math.floor(fx - n / 2 + 0.5), r = Math.floor(fy - n / 2 + 0.5);
    markRect(st, c, r, c + n, r + n);
  }
  let last = null;
  function stroke(x, y) {
    const [fx, fy] = cellAt(x, y);
    const steps = last ? Math.ceil(Math.hypot(fx - last[0], fy - last[1]) / 0.5) : 0;
    for (let i = 1; i <= steps; i++) dab(work, last[0] + (fx - last[0]) * i / steps, last[1] + (fy - last[1]) * i / steps);
    dab(work, fx, fy);
    last = [fx, fy]; applied = null; draw();
  }
  function pickColour(x, y) {
    const [fx, fy] = cellAt(x, y);
    const a = applied || applyErase(data, cur());
    let best = null, bd = 0.45;              // a back stitch close to the tap wins over the cell under it
    for (const [x1, y1, x2, y2, p] of a.lines) {
      const dx = x2 - x1, dy = y2 - y1, L2 = dx * dx + dy * dy || 1;
      const t = Math.max(0, Math.min(1, ((fx - x1) * dx + (fy - y1) * dy) / L2));
      const d = Math.hypot(fx - x1 - t * dx, fy - y1 - t * dy);
      if (d < bd) { bd = d; best = p; }
    }
    for (const [kx, ky, p] of a.knots) { const d = Math.hypot(fx - kx, fy - ky); if (d < bd) { bd = d; best = p; } }
    if (best !== null) return best;
    const cx = Math.floor(fx), cy = Math.floor(fy);
    if (cx >= 0 && cx < w && cy >= 0 && cy < h && a.cells[cy * w + cx] >= 0) return a.cells[cy * w + cx];
    return null;
  }
  function setColour(st, n, ks, on) {
    let cur0 = st.colours[n] || '';
    cur0 = on ? KINDS.split('').filter(k => cur0.includes(k) || ks.includes(k)).join('')
              : KINDS.split('').filter(k => cur0.includes(k) && !ks.includes(k)).join('');
    if (cur0) st.colours[n] = cur0; else delete st.colours[n];
  }
  const ges = gestures(ui.stage, ui, {
    tap(x, y) {
      if (tool === 'colour') {
        const n = pickColour(x, y);
        if (n === null) return;
        const st = cloneState(hist.get()); setColour(st, n, kinds(), !restoring()); hist.push(st);
      } else if (tool === 'brush') {
        const st = cloneState(hist.get()); const [fx, fy] = cellAt(x, y); dab(st, fx, fy); hist.push(st);
      } else {
        const st = cloneState(hist.get()); const [fx, fy] = cellAt(x, y); markRect(st, Math.floor(fx), Math.floor(fy), Math.floor(fx) + 1, Math.floor(fy) + 1); hist.push(st);
      }
    },
    dragStart(x, y) {
      if (tool === 'brush') { work = cloneState(hist.get()); last = null; stroke(x, y); }
      else if (tool === 'box') { boxSel = [x, y, x, y]; draw(); }
    },
    drag(x, y) {
      if (tool === 'brush' && work) stroke(x, y);
      else if (boxSel) { boxSel[2] = x; boxSel[3] = y; draw(); }
    },
    dragEnd(x, y) {
      if (tool === 'brush' && work) { const st = work; work = null; hist.push(st); }
      else if (boxSel) { const b = boxCells(...boxSel); boxSel = null; const st = cloneState(hist.get()); markRect(st, ...b); hist.push(st); }
    },
    dragCancel() { work = null; boxSel = null; applied = null; draw(); },
    pan(dx, dy) { ox += dx; oy += dy; draw(); },
    zoom(f, x, y) { const ns = Math.min(80, Math.max(0.3, s * f)), k = ns / s; ox = x - (x - ox) * k; oy = y - (y - oy) * k; s = ns; draw(); },
  });
  ui.stage.addEventListener('pointermove', e => {
    if (e.pointerType !== 'mouse') { if (hover) { hover = null; draw(); } return; }
    const r = ui.stage.getBoundingClientRect(); hover = cellAt(e.clientX - r.left, e.clientY - r.top);
    if (tool === 'brush' && !work) draw();
  });
  ui.stage.addEventListener('pointerleave', () => { hover = null; draw(); });
  tBrush.onclick = () => setTool('brush'); tBox.onclick = () => setTool('box'); tCol.onclick = () => setTool('colour');
  ui.undo.onclick = () => hist.undo(); ui.redo.onclick = () => hist.redo();
  ui.reset.onclick = () => hist.push(emptyState(data));
  ui.fit.onclick = () => { fit(); draw(); };
  ui.cancel.onclick = () => { ro.disconnect(); close(); };
  ui.done.onclick = () => {
    const st = hist.get();
    if (!chartSummary(data, st)) { ui.status.textContent = 'Everything is erased: leave something to sew.'; return; }
    ro.disconnect(); close();
    done({ state: stateEmpty(st) ? null : cloneState(st), text: eraseText(data, st) });
  };
  keys(ui, { undo: () => hist.undo(), redo: () => hist.redo(), escape: () => { ro.disconnect(); close(); }, space: on => ges.setSpace(on) });

  // side: thread colours with what is left of each; untick to erase the whole colour
  function side() {
    const a = applied || (applied = applyErase(data, cur()));
    const n0 = new Map(), n1 = new Map();
    const add = (m, p, k) => { const v = m.get(p) || { x: 0, l: 0, k: 0 }; v[k]++; m.set(p, v); };
    base.forEach(c => { if (c >= 0) add(n0, c, 'x'); }); a.cells.forEach(c => { if (c >= 0) add(n1, c, 'x'); });
    data.lines.forEach(l => add(n0, l[4], 'l')); a.lines.forEach(l => add(n1, l[4], 'l'));
    data.knots.forEach(k => add(n0, k[2], 'k')); a.knots.forEach(k => add(n1, k[2], 'k'));
    const st = hist.get();
    const list = [...n0.keys()].sort((p, q) => p - q);
    ui.side.innerHTML = `<h4>Thread colours</h4><div class="hint" style="margin:0 0 6px">Untick a colour to leave all of it out</div>`;
    for (const p of list) {
      const v0 = n0.get(p), v1 = n1.get(p) || { x: 0, l: 0, k: 0 };
      const off = !!st.colours[p] && KINDS.split('').every(k => !v0[k] || (st.colours[p] || '').includes(k));
      const parts = KINDS.split('').filter(k => v0[k]).map(k => `${KIND_NAMES[k].toLowerCase()} ${v1[k]}${v1[k] !== v0[k] ? '/' + v0[k] : ''}`).join(', ');
      const lab = el('label', { class: 'col' + (off ? ' off' : '') },
        `<input type="checkbox" ${off ? '' : 'checked'}><i style="background:${esc(pal[p].hex)}"></i><span>${esc(pal[p].name || pal[p].hex)}<small>${esc(parts)}</small></span>`);
      lab.querySelector('input').onchange = e => {
        const st2 = cloneState(hist.get());
        if (e.target.checked) delete st2.colours[p];
        else setColour(st2, p, KINDS, true);
        hist.push(st2);
      };
      ui.side.appendChild(lab);
    }
  }
  const ro = new ResizeObserver(() => draw());
  requestAnimationFrame(() => { fit(); draw(); ro.observe(ui.stage); });
  side();
}

// for the stitch styles chosen by tapping the embroidery preview (index.html): the drawing's shapes,
// numbered like the editor numbers them, in a hidden copy that can be hit-tested
function svgShapes(text) {
  const { doc } = svgDoc(text);
  const svg = document.importNode(doc.documentElement, true);
  sanitize(svg);
  let vb = null;
  const v = (svg.getAttribute('viewBox') || '').split(/[\s,]+/).map(Number);
  if (v.length === 4 && v[2] > 0 && v[3] > 0) vb = v;
  else {
    const W = parseFloat(svg.getAttribute('width')), H = parseFloat(svg.getAttribute('height'));
    vb = [0, 0, W > 0 ? W : 1000, H > 0 ? H : 1000];
  }
  // one SVG unit per pixel, so a shape's CTM maps its own units to (SVG units - viewBox corner)
  svg.setAttribute('viewBox', vb.join(' ')); svg.setAttribute('width', vb[2]); svg.setAttribute('height', vb[3]);
  svg.setAttribute('preserveAspectRatio', 'none');
  const host = document.createElement('div');
  host.style.cssText = 'position:fixed;left:-200000px;top:0;visibility:hidden;pointer-events:none';
  const sh = host.attachShadow({ mode: 'open' });
  sh.appendChild(svg);
  document.body.appendChild(host);
  const byId = new Map([...svg.querySelectorAll('[data-ed-i]')].map(s => [Number(s.getAttribute('data-ed-i')), s]));
  return { host, svg, byId, vb };
}
const svgWriteStyles = (text, gone, style, threadOf) => svgWrite(text, gone, style, threadOf);

window.Editor = { svg: openSvg, chart: openChart, picker: openPicker, chartSummary, eraseText, stateEmpty, applyErase, svgShapes, svgWrite: svgWriteStyles, STYLES, STYLE_GROUPS, moreStyles };
})();
