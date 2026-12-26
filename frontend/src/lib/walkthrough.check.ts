// Self-check: node src/lib/walkthrough.check.ts
import assert from "node:assert/strict";
import {
  blocksOf, diagramKey, focused, foldRows, frameOf, markCss, outcomeOf, plansOf, readingView, textParts, tintOf, viewOf,
  type Box, type View,
} from "./walkthrough.ts";
import type { ClassGraph, ModelChoice, ReviewStep } from "./api";

const step = (s: Partial<ReviewStep>) =>
  ({ diagram: "class", model: "code", against: null, target: "", focus: [], ...s }) as ReviewStep;

assert.equal(diagramKey("class"), "class:");
assert.equal(diagramKey("spine", "a.B.run"), "spine:a.B.run");
// The architecture has one drawing: its target only selects a container.
assert.equal(diagramKey("architecture", "src/app.py"), "architecture:");

// A paragraph about the same diagram keeps the canvas, another filter does not.
assert.equal(viewOf(step({ note: "a" })), viewOf(step({ note: "b", against: "", marks: ["x"] })));
assert.notEqual(viewOf(step({})), viewOf(step({ focus: ["a.B"] })));
assert.notEqual(viewOf(step({ lines: "effects" })), viewOf(step({ lines: "structure" })));

// The last page asks about the plans that the steps show, and about no other one.
const waits = ["proposal:a.json", "proposal:b.json"].map((ref) => ({ ref }) as ModelChoice);
assert.deepEqual(plansOf([step({}), step({ model: "proposal:b.json" })], waits), [waits[1]]);

assert.equal(outcomeOf({ answered: "", decisions: {} }), "no answer");
assert.equal(outcomeOf({ answered: "x", decisions: {} }), "answered");
assert.equal(outcomeOf({ answered: "x", decisions: { a: "dismissed", b: "accepted" } }), "approved");

assert.equal(markCss([]), "");
assert.ok(markCss(["a", "b"]).includes(":is(a, b)"));

// One rule for each colour.
const css = markCss(["a", "b", "c"], [0, 1, 0]);
assert.ok(css.includes(":is(a, c)") && css.includes(":is(b)") && css.includes(tintOf(1)));

// A name in backticks is code, with the colour of what it names.
assert.deepEqual(textParts("The `Cart.total` of a `Cart`.", { "Cart.total": 2 }), [
  ["The ", null], ["Cart.total", 2], [" of a ", null], ["Cart", -1], [".", null],
]);
assert.deepEqual(textParts("`a`", {}), [["a", -1]]);

// Extracts in a row are one block.
assert.deepEqual(blocksOf(["one", 0, 1, "two", 2]), ["one", [0, 1], "two", [2]]);

// The diagram grows: each step takes the places of the last one that only adds.
const story = [["A"], ["A", "B.run"], null, ["A", "B", "C"], ["A", "D"], ["A", "D", "E"]].map((focus) =>
  step(focus ? { focus } : { diagram: "sequence" }),
);
assert.deepEqual(story.map((_, i) => frameOf(story, i)), [3, 3, 2, 3, 5, 5]);
assert.equal(frameOf([step({}), step({ focus: ["A"] })], 0), 0);

// Only the classes of the step, and the lines between them.
const graph = {
  nodes: ["a", "b", "c"].map((id) => ({
    id, name: id.toUpperCase(), qualifiedName: `m.${id.toUpperCase()}`,
    attributes: [{ name: "x" }, { name: "y" }], operations: [{ name: "run" }],
  })),
  edges: [{ source: "a", target: "b" }, { source: "b", target: "c" }],
} as unknown as ClassGraph;
assert.deepEqual(focused(graph, ["m.A", "B"]).nodes.map((n) => n.id), ["a", "b"]);
assert.equal(focused(graph, ["m.A", "B"]).edges.length, 1);
assert.equal(focused(graph, []).nodes.length, 3);
// Only some members of a class.
const [part, whole] = focused(graph, ["m.A.x", "A.run(now)", "B", "B.x"]).nodes as (ClassGraph["nodes"][number] & { hidden?: number })[];
assert.deepEqual([part.attributes.length, part.operations.length, part.hidden], [1, 1, 1]);
assert.deepEqual([whole.attributes.length, whole.hidden], [2, undefined]);

const pane = { width: 1000, height: 600 };
const box = (x: number, y: number, width: number, height: number): Box => ({ x, y, width, height });
const seen = (b: Box, v: View) =>
  b.x * v.zoom + v.x >= -1 && b.y * v.zoom + v.y >= -1 &&
  (b.x + b.width) * v.zoom + v.x <= pane.width + 1 && (b.y + b.height) * v.zoom + v.y <= pane.height + 1;

// A diagram that fits shows in full, in the middle, with no marks or with some.
const small = box(-50, 20, 900, 500);
for (const marks of [null, box(0, 30, 10, 10)]) {
  const v = readingView(small, marks, pane);
  assert.ok(seen(small, v));
  assert.ok(Math.abs((small.x + small.width / 2) * v.zoom + v.x - 500) < 1e-6);
}
// Two boxes do not fill the page.
assert.equal(readingView(box(0, 0, 100, 50), null, pane).zoom, 1.25);
// A large diagram moves to its marks, at a zoom that a person can read.
const large = box(0, 0, 9000, 5000);
for (const marks of [box(4000, 2000, 300, 200), box(0, 0, 200, 90), box(8700, 4800, 300, 200)]) {
  const v = readingView(large, marks, pane);
  assert.ok(seen(marks, v) && v.zoom >= 0.7);
  // No empty space on one side while the diagram goes on at the other.
  assert.ok(v.x <= 28 && v.y <= 28 && 9000 * v.zoom + v.x >= 972 - 1e-6);
}
assert.ok(readingView(large, box(4000, 2000, 30, 20), pane).zoom < 1); // with what is around the mark
// A long one with no marks starts at its top, and a large one at its top left.
const long = readingView(box(0, 0, 700, 4000), null, pane);
assert.ok(long.zoom >= 0.7 && long.y === 28);
assert.deepEqual(readingView(large, null, pane), { x: 28, y: 28, zoom: 0.7 });
assert.ok(seen(box(0, 0, 1600, 900), readingView(box(0, 0, 1600, 900), null, pane)));

// A long extract shows its first line and the lines around each mark.
const rows = (n: number, ...marks: number[]) => Array.from({ length: n }, (_, i) => marks.includes(i));
const folds = (on: boolean[]) => foldRows(on).map((b) => `${b.hidden ? "-" : ""}${b.from}:${b.to}`);
assert.deepEqual(folds(rows(20, 10)), ["0:20"]);
assert.deepEqual(folds(rows(60)), ["0:60"]);
assert.deepEqual(folds(rows(60, 30)), ["0:1", "-1:27", "27:34", "-34:60"]);
assert.deepEqual(folds(rows(30, 6, 14)), ["0:18", "-18:30"]); // a gap of one or two lines stays open

console.log("walkthrough: ok");
