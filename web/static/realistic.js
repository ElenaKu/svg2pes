// Realistic preview: draws the stitches as shiny thread lying on woven fabric.
// Each stitch is a small cylinder of thread: a soft shadow on the fabric, a darker
// rim, the thread colour and a highlight whose strength depends on the stitch
// direction (thread catches the light most when it lies across the light), so
// satin and fill areas shimmer like real embroidery. Ends are left dark where
// the thread goes down into the fabric.
// Used by app.js (view "Realistic"); works on the same path data as the other views.
(function () {
  'use strict';

  const FABRICS = {
    white: { col: '#f3f0ea', label: 'White cotton' },
    linen: { col: '#d8ccb3', label: 'Natural linen' },
    black: { col: '#232220', label: 'Black' },
    denim: { col: '#3e5878', label: 'Denim' },
    red: { col: '#8e1f27', label: 'Red' },
    green: { col: '#4d6b4a', label: 'Sage green' },
  };

  const THREAD_MM = 0.42;          // visible width of a 40 wt embroidery thread lying flat
  const LIGHT = norm(-0.62, -0.78); // light from the upper left (screen y goes down)

  function norm(x, y) { const l = Math.hypot(x, y) || 1; return [x / l, y / l]; }
  function rgb(hex) {
    hex = String(hex || '#000').replace('#', '');
    if (hex.length === 3) hex = hex.split('').map(c => c + c).join('');
    const v = parseInt(hex.slice(0, 6), 16) || 0;
    return [(v >> 16) & 255, (v >> 8) & 255, v & 255];
  }
  function css(c) { return `rgb(${c[0] | 0},${c[1] | 0},${c[2] | 0})`; }
  function mix(a, b, t) { return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t]; }
  function lum(c) { return (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) / 255; }

  // ---------------------------------------------------------------- fabric
  // a plain-weave tile: 16 x 16 threads, 6 px per thread
  const tiles = {};
  function fabricTile(hex) {
    if (tiles[hex]) return tiles[hex];
    const N = 16, S = 6, c = document.createElement('canvas');
    c.width = c.height = N * S;
    const g = c.getContext('2d'), base = rgb(hex), dark = lum(base) < 0.3;
    let seed = 7;
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    const rowV = Array.from({ length: N }, () => (rnd() - 0.5) * 0.08);   // slubs: threads a bit lighter / darker
    const colV = Array.from({ length: N }, () => (rnd() - 0.5) * 0.08);
    g.fillStyle = css(mix(base, [0, 0, 0], 0.14)); g.fillRect(0, 0, c.width, c.height);   // gaps between threads
    for (let i = 0; i < N; i++) for (let j = 0; j < N; j++) {
      const over = (i + j) % 2 === 0;          // which thread is on top at this crossing
      const v = (over ? rowV[i] : colV[j]) + (rnd() - 0.5) * 0.05;
      const x = j * S, y = i * S;
      const gr = over ? g.createLinearGradient(0, y, 0, y + S) : g.createLinearGradient(x, 0, x + S, 0);
      const mid = v >= 0 ? mix(base, [255, 255, 255], v * (dark ? 1.6 : 1)) : mix(base, [0, 0, 0], -v);
      gr.addColorStop(0, css(mix(mid, [0, 0, 0], 0.09)));
      gr.addColorStop(0.45, css(mix(mid, [255, 255, 255], dark ? 0.08 : 0.05)));
      gr.addColorStop(1, css(mix(mid, [0, 0, 0], 0.12)));
      g.fillStyle = gr;
      if (over) g.fillRect(x, y + 0.6, S, S - 1.2); else g.fillRect(x + 0.6, y, S - 1.2, S);
    }
    return (tiles[hex] = c);
  }

  function drawFabric(ctx, hex, k, ox, oy, w, h) {
    const tile = fabricTile(hex), pat = ctx.createPattern(tile, 'repeat');
    // weave pitch about 0.32 mm, but never finer than 1.6 px (it would only flicker)
    const s = Math.max(1.6, 0.32 * k) / 6;
    pat.setTransform(new DOMMatrix([s, 0, 0, s, ox, oy]));
    ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = pat; ctx.fillRect(0, 0, w, h);
    // soft light falloff from the upper left, as on a photo
    const gr = ctx.createRadialGradient(w * 0.3, h * 0.25, 0, w * 0.5, h * 0.5, Math.hypot(w, h) * 0.75);
    gr.addColorStop(0, 'rgba(255,255,255,0.06)'); gr.addColorStop(1, 'rgba(0,0,0,0.10)');
    ctx.fillStyle = gr; ctx.fillRect(0, 0, w, h);
    ctx.restore();
  }

  // ---------------------------------------------------------------- thread
  const LEVELS = 12;
  function threadStyles(hex) {
    const c = rgb(hex), L = lum(c);
    // very dark threads still show a grey sheen; very light ones a slightly darker rim
    const rim = mix(c, [0, 0, 0], L > 0.8 ? 0.3 : 0.42);
    const sheen = L < 0.15 ? [200, 200, 205] : [255, 255, 255];
    const mid = [], hi = [];
    for (let i = 0; i < LEVELS; i++) {
      const t = i / (LEVELS - 1);
      mid.push(css(mix(c, sheen, 0.04 + 0.14 * t)));
      hi.push(css(mix(c, sheen, (L < 0.15 ? 0.14 : 0.1) + t * (L < 0.15 ? 0.32 : 0.48))));
    }
    return { rim: css(rim), body: css(mix(c, [0, 0, 0], 0.08)), mid, hi, fibre: css(mix(c, [0, 0, 0], 0.3)) };
  }

  /**
   * Draw the stitches 1..n-1 of path P on ctx (already transformed to mm).
   * P: {x, y, k, kinds, c?, palette?, ink?}; k: pixels per mm (for detail level).
   */
  function drawStitches(ctx, P, n, k, opts) {
    opts = opts || {};
    const kinds = P.kinds, KJ = kinds.indexOf('jump'), KS = kinds.indexOf('start'), KT = kinds.indexOf('trim');
    const KSTOP = kinds.indexOf('stop');
    const W = THREAD_MM * (opts.thick || 1);
    const pal = P.c ? P.palette : [P.ink || '#1e1e1e'];
    const styles = pal.map(threadStyles);
    const dark = opts.fabric ? lum(rgb(opts.fabric)) < 0.3 : false;
    const shadowA = dark ? 'rgba(0,0,0,0.28)' : 'rgba(40,28,15,0.12)';
    const shadowB = dark ? 'rgba(0,0,0,0.4)' : 'rgba(40,28,15,0.2)';
    const sdx = 0.06, sdy = 0.09;                  // shadow offset, mm (light from upper left)
    const fibres = W * k > 9;                      // zoomed in: show the twist of the thread
    const X = P.x, Y = P.y, PK = P.k, PC = P.c;
    ctx.lineJoin = 'round';
    for (let i = 1; i < n; i++) {
      const kk = PK[i];
      if (kk === KJ || kk === KS || kk === KSTOP || kk === KT || PK[i - 1] === KT) continue;
      if (PC && PC[i] !== PC[i - 1]) continue;
      const x0 = X[i - 1], y0 = Y[i - 1], x1 = X[i], y1 = Y[i];
      const dx = x1 - x0, dy = y1 - y0, len = Math.hypot(dx, dy);
      if (len < 0.05) continue;
      const st = styles[PC ? PC[i] : 0];
      const tx = dx / len, ty = dy / len;
      // 1. soft shadow on the fabric (and on the stitches below): a wide faint and a narrow darker stroke
      ctx.lineCap = 'round';
      ctx.strokeStyle = shadowA; ctx.lineWidth = W * 1.6;
      ctx.beginPath(); ctx.moveTo(x0 + sdx * 1.4, y0 + sdy * 1.4); ctx.lineTo(x1 + sdx * 1.4, y1 + sdy * 1.4); ctx.stroke();
      ctx.strokeStyle = shadowB; ctx.lineWidth = W * 1.12;
      ctx.beginPath(); ctx.moveTo(x0 + sdx, y0 + sdy); ctx.lineTo(x1 + sdx, y1 + sdy); ctx.stroke();
      // 2. rim: the whole thread, darker (also the ends where it dives into the fabric)
      ctx.strokeStyle = st.rim; ctx.lineWidth = W;
      ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
      // the lit part is shortened so the ends stay dark
      const cut = Math.min(W * 0.3, len * 0.28);
      const ax = x0 + tx * cut, ay = y0 + ty * cut, bx = x1 - tx * cut, by = y1 - ty * cut;
      let nx = -ty, ny = tx;                        // normal pointing to the light
      if (nx * LIGHT[0] + ny * LIGHT[1] < 0) { nx = -nx; ny = -ny; }
      // sheen (Kajiya-Kay like): strongest when the thread lies across the light;
      // a little random per stitch, as real thread is never quite even
      const a = (tx * LIGHT[0] + ty * LIGHT[1]) * 0.85;
      const jit = ((i * 2654435761) >>> 0) / 4294967296 - 0.5;
      const spec = Math.max(0, Math.min(1, Math.pow(1 - a * a, 4) + jit * 0.16));
      const lv = Math.round(spec * (LEVELS - 1));
      const line = (o, w, col) => {
        ctx.strokeStyle = col; ctx.lineWidth = w;
        ctx.beginPath(); ctx.moveTo(ax + nx * o, ay + ny * o); ctx.lineTo(bx + nx * o, by + ny * o); ctx.stroke();
      };
      ctx.lineCap = 'round';
      line(W * 0.03, W * 0.8, st.body);             // 3. body
      line(W * 0.08, W * 0.5, st.mid[lv]);          // 4. lit half of the cylinder
      line(W * 0.14, W * (0.14 + 0.1 * spec), st.hi[lv]);   // 5. highlight
      // 6. twist: faint slanted fibre lines across the thread, only when zoomed in
      if (fibres && len > W * 0.8) {
        ctx.globalAlpha = 0.5; ctx.strokeStyle = st.fibre; ctx.lineWidth = W * 0.05; ctx.lineCap = 'butt';
        ctx.beginPath();
        const step = W * 0.42, h = W * 0.38;
        for (let d = cut + step * 0.5; d < len - cut; d += step) {
          const cx = x0 + tx * d, cy = y0 + ty * d;
          ctx.moveTo(cx - nx * h - tx * h * 0.7, cy - ny * h - ty * h * 0.7);
          ctx.lineTo(cx + nx * h + tx * h * 0.7, cy + ny * h + ty * h * 0.7);
        }
        ctx.stroke(); ctx.globalAlpha = 1;
      }
    }
    ctx.lineCap = 'round';
  }

  window.Realistic = { FABRICS, drawFabric, drawStitches, THREAD_MM };
})();
