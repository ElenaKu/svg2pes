// The page's look: "Candy" (the default), "Classic" or "Easy steps" (look.css). Only the look
// changes: the same controls, ids and app.js. Loaded in <head> so the chosen look is on before
// the first paint. ?look=candy, ?look=steps or ?look=classic in the address chooses it too (and is remembered).
(() => {
  const KEY = 'svg2pes.look', root = document.documentElement;
  const get = () => { try { return localStorage.getItem(KEY); } catch (e) { return null; } };
  const put = (v) => { try { localStorage.setItem(KEY, v); } catch (e) { /* private mode: this visit only */ } };
  const LOOKS = ['candy', 'classic', 'steps'], DEFAULT = 'candy';
  const asked = new URLSearchParams(location.search).get('look');
  if (LOOKS.includes(asked)) put(asked);
  const chosen = () => { const v = get(); return LOOKS.includes(v) ? v : DEFAULT; };
  const stepped = () => root.dataset.look === 'steps' || root.dataset.look === 'candy';   // looks with the step bar
  const set = (look) => {
    if (look === 'classic') delete root.dataset.look; else root.dataset.look = look;
    for (const b of document.querySelectorAll('.lookSwitch button')) b.setAttribute('aria-pressed', String(b.dataset.look === look));
    if (stepped()) update();
  };
  const $ = (id) => document.getElementById(id);
  const on = (id) => { const e = $(id); return !!e && e.classList.contains('on'); };
  // the step bar follows the page: a file is loaded -> step 2, a result to download -> step 3
  function update() {
    const bar = $('stepper');
    if (!bar || !stepped()) return;
    const file = on('thumbWrap') || on('chartPick') || on('fileCap');
    const result = !!$('dlPes') && !$('dlPes').disabled;
    const style = document.querySelector('#styles [aria-checked=true]');
    const name = ($('capName') && $('capName').textContent.trim()) || '';
    const steps = bar.querySelectorAll('li');
    const state = [file ? 'done' : 'now', result ? 'done' : (file ? 'now' : ''), result ? 'now' : ''];
    steps.forEach((li, i) => { li.className = state[i]; const a = li.querySelector('a');
      if (state[i] === 'now') a.setAttribute('aria-current', 'step'); else a.removeAttribute('aria-current'); });
    steps[0].querySelector('small').textContent = file && name ? name : 'A drawing, chart or PES file';
    steps[1].querySelector('small').textContent = style ? style.textContent.trim() : 'Pick a stitch style';
    steps[2].querySelector('small').textContent = result ? 'Ready to download' : 'PES, DST, JEF and more';
  }
  set(chosen());
  let queued = false;
  const later = () => { if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; update(); }); } };

  document.addEventListener('DOMContentLoaded', () => {
    for (const b of document.querySelectorAll('.lookSwitch button'))
      b.addEventListener('click', () => { put(b.dataset.look); set(b.dataset.look); });
    set(chosen());
    // Candy's hero: a sewn sample picks its style, then the page goes to the file panel
    for (const h of document.querySelectorAll('#hero .hoopcard'))
      h.addEventListener('click', () => {
        const b = document.querySelector('#styles button[data-style="' + h.dataset.style + '"]');
        if (b) b.click();
        $('pFile').scrollIntoView({ behavior: 'smooth', block: 'start' });
      });
    new MutationObserver(later).observe(document.querySelector('main'), {
      subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['class', 'disabled', 'aria-checked'] });
  });
})();
