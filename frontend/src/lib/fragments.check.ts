// Self-check for lib/fragments.ts. Run: node src/lib/fragments.check.ts
import assert from "node:assert/strict";
import { layoutFrames } from "./fragments.ts";

const rows = (startRow: number, endRow: number) => ({ startRow, endRow });
const layout = (frames: { startRow: number; endRow: number }[], count: number) =>
  layoutFrames(frames, count, 40, 20, 5);

// No frame: the rows are evenly spaced.
assert.deepEqual(layout([], 3), { rowMiddles: [20, 60, 100], height: 120, boxes: [] });

// A frame gets a title line above its first row.
assert.deepEqual(layout([rows(1, 1)], 3).rowMiddles, [20, 80, 125]);
assert.deepEqual(layout([rows(1, 1)], 3).boxes, [{ top: 40, bottom: 100, depth: 0 }]);

// An `opt` on the first row of a `loop`: two titles, one below the other.
const [opt, loop] = layout([rows(0, 0), rows(0, 2)], 3).boxes;
assert.deepEqual([loop.top, opt.top], [0, 20]);
assert.deepEqual([loop.depth, opt.depth], [0, 1]);
assert.ok(opt.bottom < loop.bottom);

// The same rows: the parser lists the inner frame first. The outer box holds it.
const [inner, outer] = layout([rows(0, 1), rows(0, 1)], 2).boxes;
assert.ok(outer.top < inner.top && outer.bottom > inner.bottom);

// Siblings do not overlap.
const [a, b] = layout([rows(0, 0), rows(1, 1)], 2).boxes;
assert.ok(a.bottom <= b.top && a.depth === 0 && b.depth === 0);

console.log("fragments: ok");
