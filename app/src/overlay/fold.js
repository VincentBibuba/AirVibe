// AirVibe overlay: folding the Vibe overlay into the pill and back (the 缩小 button, the auto-fold, the expand button).
// The window keeps its place and width while folded: the pill sits at the side of it nearest the screen edge the
// overlay is at, the rest of the window is transparent (clicks pass, as below the panel). So the window never moves
// when the overlay folds or unfolds; the panel inside it morphs (a clip and a shift, no relayout of its text) and
// only its height is fitted afterwards, from the top, which a transparent window does without a late frame.
// Loaded by the overlay before overlay.js (window.AirVibeFold) and by the engine's tests under node (module.exports),
// so only plain JS here.
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.AirVibeFold = api;
}(/** @type {any} */ (typeof self !== 'undefined' ? self : this), () => {
  'use strict';
  // folding eases out, unfolding eases in and out (cubic-bezier control points); the content swaps at SPLIT of
  // the time: what is going fades (and drifts toward the bar) before it, what comes fades in after it
  const TIMING = {
    collapse: { ms: 200, curve: [0.2, 0.8, 0.2, 1] },
    expand: { ms: 220, curve: [0.45, 0, 0.25, 1] },
  };
  const SPLIT = 0.35;
  const COME = 0.6;  // what comes is in after this share of the time left after the swap

  // How far the content is gone (0 shown .. 1 gone) at time k (0..1): what leaves goes evenly until the swap, what
  // comes is back quickly after it (ease-out), so only the swap's own frame is without text (the glass and the
  // bar's dot stay throughout)
  function goneAt(k) {
    if (k < SPLIT) return Math.max(0, k / SPLIT);
    const x = Math.min(1, (k - SPLIT) / ((1 - SPLIT) * COME));
    return Math.pow(1 - x, 3);
  }

  // CSS's cubic-bezier(x1, y1, x2, y2) as a function of time 0..1 -> progress (Newton steps, then bisection)
  function ease(curve) {
    const [x1, y1, x2, y2] = curve;
    const at = (a, b, t) => ((1 - 3 * b + 3 * a) * t + (3 * b - 6 * a)) * t * t + 3 * a * t;  // one axis
    const slope = (a, b, t) => 3 * (1 - 3 * b + 3 * a) * t * t + 2 * (3 * b - 6 * a) * t + 3 * a;
    return (x) => {
      if (x <= 0) return 0;
      if (x >= 1) return 1;
      let t = x;
      for (let i = 0; i < 6; i++) {
        const d = slope(x1, x2, t);
        if (Math.abs(d) < 1e-6) break;
        t -= (at(x1, x2, t) - x) / d;
      }
      if (!(t >= 0 && t <= 1) || Math.abs(at(x1, x2, t) - x) > 1e-5) {
        let lo = 0; let hi = 1; t = x;
        for (let i = 0; i < 40; i++) { if (at(x1, x2, t) < x) lo = t; else hi = t; t = (lo + hi) / 2; }
      }
      return at(y1, y2, t);
    };
  }

  // Which side of the window the pill keeps: the window's middle in the left third of the work area -> 'left', in
  // the right third -> 'right', else 'center' (the overlay starts at the top centre). win, area: { x, width }.
  function anchorOf(win, area) {
    if (!win || !area || !(area.width > 0) || !(win.width > 0)) return 'center';
    const mid = (win.x + win.width / 2 - area.x) / area.width;
    return mid < 1 / 3 ? 'left' : mid > 2 / 3 ? 'right' : 'center';
  }

  // The pill's left edge inside a window `outer` wide (what the overlay's CSS does with its margins).
  function pillX(anchor, outer, inner) {
    const room = Math.max(0, outer - inner);
    return anchor === 'left' ? 0 : anchor === 'right' ? room : room / 2;
  }

  // The frame (the panel's visible glass) at progress p, from rectangle a to b ({ left, top, width, height }).
  // The top never moves: the bar is the overlay's fixed point and its height follows the content downwards.
  function frameAt(a, b, p) {
    const mix = (u, v) => u + (v - u) * p;
    return { left: mix(a.left, b.left), top: a.top, width: mix(a.width, b.width), height: mix(a.height, b.height) };
  }

  // How the panel, laid out at `box`, shows the frame: shifted by dx so its content keeps to the frame's left edge,
  // and clipped to the frame's width and height (CSS inset: top right bottom left).
  function clipFor(box, frame) {
    return { dx: frame.left - box.left,
             inset: [0, Math.max(0, box.width - frame.width), Math.max(0, box.height - frame.height), 0] };
  }

  // The pill's size: the user drags its corner grip; [overlay] mini_width / mini_height keep it (the settings' bounds).
  const MINI = { minW: 280, maxW: 1600, minH: 100, maxH: 1200 };
  const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));

  // The size while the pill's corner grip (bottom right, as on the unfolded overlay) is dragged dx, dy px from where
  // it was taken (`start`: the pill's { w, h } then). Dragging right or down makes it bigger: a centred pill grows on
  // both sides, so twice the move keeps the grip under the pointer; one kept at a side of the window grows away from
  // that side. The width never goes past the window (`room`, its inner width); the height is the most it takes.
  function miniResize(start, dx, dy, anchor, room) {
    const k = anchor === 'center' ? 2 : 1;
    const maxW = clamp(Number(room) > 0 ? room : MINI.maxW, MINI.minW, MINI.maxW);
    return { w: Math.round(clamp(start.w + k * dx, MINI.minW, maxW)), h: Math.round(clamp(start.h + dy, MINI.minH, MINI.maxH)) };
  }

  return { TIMING, SPLIT, ease, goneAt, anchorOf, pillX, frameAt, clipFor, MINI, miniResize };
}));
