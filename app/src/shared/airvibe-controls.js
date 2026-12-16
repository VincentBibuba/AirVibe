// AirVibe sliders: the accent fill of every input[type=range] stops at its thumb. The script sets --fill (0-100%)
// on the input from its value, on load, on every input / change, and on sliders added later. A page that sets
// a slider's value in code calls window.airvibeSyncRange(el) afterwards (setting .value fires no event).
// Styling is in airvibe-controls.css.
(() => {
  const percent = (el) => {
    const min = el.min === '' ? 0 : Number(el.min);
    const max = el.max === '' ? 100 : Number(el.max);
    const span = max - min;
    if (!(span > 0)) return 0;
    return Math.min(100, Math.max(0, ((Number(el.value) - min) / span) * 100));
  };
  const sync = (el) => {
    if (el instanceof HTMLInputElement && el.type === 'range') el.style.setProperty('--fill', `${percent(el).toFixed(2)}%`);
  };
  const syncTree = (root) => {
    if (root.nodeType !== 1) return;
    if (root.matches && root.matches('input[type=range]')) sync(root);
    if (root.querySelectorAll) root.querySelectorAll('input[type=range]').forEach(sync);
  };
  window.airvibeSyncRange = sync;
  document.addEventListener('input', (e) => sync(e.target), true);
  document.addEventListener('change', (e) => sync(e.target), true);
  new MutationObserver((records) => {
    for (const r of records) for (const n of r.addedNodes) syncTree(n);
  }).observe(document, { childList: true, subtree: true });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => syncTree(document));
  else syncTree(document);
})();
