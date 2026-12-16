// The overlay's fold helper (app/src/overlay/fold.js) under node: the pill keeps the side of the window nearest the
// screen edge, the frame's top never moves and it ends exactly on the pill, the panel keeps to the frame's left edge,
// the easing curves run from 0 to 1 without going back, and the content is gone only around the swap; the pill's
// corner grip: right and down make it bigger, a centred pill by twice the move, within the bounds and the window.
// Run by tests/test_overlay_board.py (skipped when node is missing); alone: node tests/js/overlay_fold.test.cjs
'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');
const { TIMING, SPLIT, ease, goneAt, anchorOf, pillX, frameAt, clipFor, MINI, miniResize } = require(path.join(__dirname, '..', '..', '..', 'app', 'src', 'overlay', 'fold.js'));

// a 1920-wide work area (a second monitor to the right starts at 1920); the overlay is 920 wide
const area = { x: 0, width: 1920 };
assert.equal(anchorOf({ x: 500, width: 920 }, area), 'center');  // where it starts: the top centre
assert.equal(anchorOf({ x: 0, width: 920 }, area), 'left');
assert.equal(anchorOf({ x: -300, width: 920 }, area), 'left');  // partly off the screen
assert.equal(anchorOf({ x: 1000, width: 920 }, area), 'right');
assert.equal(anchorOf({ x: 1920 + 1000, width: 920 }, { x: 1920, width: 1920 }), 'right');  // the second monitor
assert.equal(anchorOf({ x: 1920, width: 920 }, { x: 1920, width: 1920 }), 'left');
assert.equal(anchorOf({ x: 0, width: 0 }, area), 'center');  // nothing known: as before, centred
assert.equal(anchorOf(null, area), 'center');

// the pill inside the 920 window: flush left, centred, flush right
assert.equal(pillX('left', 920, 360), 0);
assert.equal(pillX('center', 920, 360), 280);
assert.equal(pillX('right', 920, 360), 560);
assert.equal(pillX('right', 300, 360), 0);  // never outside the window

// folding at each side: the frame starts on the panel, ends on the pill, its top stays, and the far edge that
// belongs to the side (left edge for 'left', right edge for 'right', the middle for 'center') never moves
const full = { left: 0, top: 0, width: 920, height: 600 };
for (const side of ['left', 'center', 'right']) {
  const pill = { left: pillX(side, 920, 360), top: 0, width: 360, height: 58 };
  assert.deepEqual(frameAt(full, pill, 0), full);
  assert.deepEqual(frameAt(full, pill, 1), pill);
  for (let p = 0; p <= 1; p += 0.125) {
    const f = frameAt(full, pill, p);
    assert.equal(f.top, 0, `${side}: the bar stays where it is`);
    const kept = side === 'left' ? f.left : side === 'right' ? f.left + f.width : f.left + f.width / 2;
    const want = side === 'left' ? 0 : side === 'right' ? 920 : 460;
    assert.ok(Math.abs(kept - want) < 1e-9, `${side} at ${p}: ${kept}`);
    // before the swap the panel is the full one, after it the pill: either way it shows exactly the frame
    for (const box of [full, pill]) {
      const c = clipFor(box, f);
      assert.equal(box.left + c.dx, f.left);
      assert.equal(c.inset[0], 0); assert.equal(c.inset[3], 0);
      assert.equal(c.inset[1], Math.max(0, box.width - f.width));
    }
  }
}
assert.deepEqual(clipFor(full, full), { dx: 0, inset: [0, 0, 0, 0] });  // at rest: nothing shifted, nothing clipped

// the curves: 0 -> 0, 1 -> 1, never back; folding eases out (ahead of the clock), unfolding in and out
for (const kind of ['collapse', 'expand']) {
  const f = ease(TIMING[kind].curve);
  assert.equal(f(0), 0); assert.equal(f(1), 1); assert.equal(f(-1), 0); assert.equal(f(2), 1);
  let last = 0;
  for (let x = 0.01; x < 1; x += 0.01) { const y = f(x); assert.ok(y >= last - 1e-9, `${kind} at ${x}`); last = y; }
  assert.ok(TIMING[kind].ms >= 180 && TIMING[kind].ms <= 220);
}
assert.ok(ease(TIMING.collapse.curve)(0.3) > 0.5);  // ease-out: most of the way early
const io = ease(TIMING.expand.curve);
assert.ok(io(0.15) < 0.1 && io(0.85) > 0.9);  // ease-in-out: slow at both ends
assert.ok(Math.abs(ease([0.42, 0, 0.58, 1])(0.5) - 0.5) < 1e-6);  // CSS ease-in-out is symmetric
assert.ok(Math.abs(ease([0.25, 0.1, 0.25, 1])(0.5) - 0.8024) < 1e-3);  // CSS ease, as browsers compute it
assert.ok(SPLIT > 0 && SPLIT < 1);
// the content: shown at the start and the end, gone only around the swap, back well before the end
assert.equal(goneAt(0), 0); assert.equal(goneAt(1), 0); assert.equal(goneAt(SPLIT), 1);
assert.ok(goneAt(SPLIT / 2) <= 0.5 + 1e-9);
assert.ok(goneAt(SPLIT + 0.1) < 0.5 && goneAt(0.85) === 0);
let gone = 0;  // frames at 60 Hz over the shortest morph: at most one without text
for (let ms = 0; ms <= TIMING.collapse.ms; ms += 1000 / 60) if (goneAt(ms / TIMING.collapse.ms) > 0.9) gone += 1;
assert.ok(gone <= 2, `frames without text: ${gone}`);

// the pill's corner grip: right and down make it bigger; a centred pill grows on both sides, so twice the move
const pill = { w: 560, h: 150 };
assert.deepEqual(miniResize(pill, 40, 30, 'left', 920), { w: 600, h: 180 });
assert.deepEqual(miniResize(pill, 40, 0, 'right', 920), { w: 600, h: 150 });  // kept at the right: grows to the left
assert.deepEqual(miniResize(pill, 40, -30, 'center', 1280), { w: 640, h: 120 });
assert.deepEqual(miniResize(pill, -40, 0, 'center', 1280), { w: 480, h: 150 });
// the bounds: the settings' range, and never wider than the window
assert.equal(miniResize(pill, -1000, 0, 'left', 920).w, MINI.minW);
assert.equal(miniResize(pill, 1000, 0, 'left', 920).w, 920);
assert.equal(miniResize(pill, 5000, 0, 'left', 4000).w, MINI.maxW);
assert.equal(miniResize(pill, 1000, 0, 'left', 200).w, MINI.minW);  // a window narrower than the least
assert.equal(miniResize(pill, 1000, 0, 'left', 0).w, 1560);  // the window's width not known
assert.equal(miniResize(pill, 0, -1000, 'left', 920).h, MINI.minH);
assert.equal(miniResize(pill, 0, 5000, 'left', 920).h, MINI.maxH);
assert.deepEqual(miniResize(pill, 10.4, 0.4, 'left', 920), { w: 570, h: 150 });  // whole pixels
console.log('overlay fold helper: ok');
