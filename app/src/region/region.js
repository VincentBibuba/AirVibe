'use strict';
// Region picker: drag a rectangle, release to send it; Esc or a click without dragging cancels.
(() => {
    document.getElementById('hint').textContent = window.airvibeI18n.forWindow().t('region.hint');  // app/src/i18n
  const box = document.getElementById('box');
  let start = null;
  const rect = (a, b) => ({ x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), width: Math.abs(a.x - b.x), height: Math.abs(a.y - b.y) });
  const show = (r) => { box.hidden = false; Object.assign(box.style, { left: r.x + 'px', top: r.y + 'px', width: r.width + 'px', height: r.height + 'px' }); };
  window.addEventListener('mousedown', (e) => { if (e.button === 0) { start = { x: e.clientX, y: e.clientY }; show(rect(start, start)); } });
  window.addEventListener('mousemove', (e) => { if (start) show(rect(start, { x: e.clientX, y: e.clientY })); });
  window.addEventListener('mouseup', (e) => {
    if (!start) return;
    const r = rect(start, { x: e.clientX, y: e.clientY }); start = null;
    if (r.width < 8 || r.height < 8) { window.airvibe.regionDone(null); return; }
    window.airvibe.regionDone(r);
  });
  window.addEventListener('keydown', (e) => { if (e.key === 'Escape') window.airvibe.regionDone(null); });
})();
