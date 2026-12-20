// Self-check for lib/layout/dagre.ts. Run: node src/lib/layout/dagre.check.ts
import assert from "node:assert/strict";
import { layoutNodes, upward } from "./dagre.ts";

const box = (id: string, height = 50) => ({ id, width: 200, height });
// Inheritance as the class canvas feeds it: child → base, with BT the base is on top.
const inh = (child: string, base: string) => ({ source: child, target: base, weight: 10 });
const opts = { direction: "BT", align: "top" } as const;

// One level of the hierarchy is one row: the derived classes of a base share
// the top edge, whatever their height, and sit below the base.
const tree = [box("Base"), box("A", 50), box("B", 300), box("C", 120)];
const p = layoutNodes(tree, [inh("A", "Base"), inh("B", "Base"), inh("C", "Base")], opts);
const top = (id: string) => p.get(id)!.y;
assert.equal(top("A"), top("B"));
assert.equal(top("B"), top("C"));
assert.ok(top("Base") + 50 <= top("A"), "the base is above its derived classes");

// Many unrelated classes are packed into rows, not put in one long row.
const lone = Array.from({ length: 100 }, (_, i) => box(`L${i}`));
const q = layoutNodes(lone, [], opts);
const width = Math.max(...[...q.values()].map((v) => v.x)) + 200;
const height = Math.max(...[...q.values()].map((v) => v.y)) + 50;
assert.ok(width < 4000, `one long row: ${width} px wide`);
assert.ok(width > height, "the rows are wider than high");
// No two classes overlap.
const all = [...q.values()];
for (let i = 0; i < all.length; i++)
  for (let j = i + 1; j < all.length; j++)
    assert.ok(
      Math.abs(all[i].x - all[j].x) >= 200 || Math.abs(all[i].y - all[j].y) >= 50,
      "two classes overlap",
    );

// A hierarchy and the single classes beside it: the hierarchy keeps its shape.
const mixed = layoutNodes([...tree, box("X"), box("Y")], [inh("A", "Base"), inh("B", "Base"), inh("C", "Base")], opts);
assert.equal(mixed.get("A")!.y, mixed.get("B")!.y);
assert.equal(mixed.size, 6);

// Many leaves under one base go into a grid below it, not into one long row.
// A derived class that has its own derived classes stays in the tree.
const leaves = Array.from({ length: 30 }, (_, i) => box(`D${i}`));
const fan = layoutNodes(
  [box("Root"), box("Mid"), box("Low"), ...leaves],
  [inh("Mid", "Root"), inh("Low", "Mid"), ...leaves.map((l) => inh(l.id, "Root"))],
  opts,
);
const lx = leaves.map((l) => fan.get(l.id)!.x);
const ly = leaves.map((l) => fan.get(l.id)!.y);
assert.ok(Math.max(...lx) - Math.min(...lx) < 30 * 260 / 2, "the leaves are one long row");
assert.ok(new Set(ly).size > 1, "the leaves are in more than one row");
assert.ok(Math.min(...ly) >= fan.get("Root")!.y + 50, "a leaf is above its base");
assert.equal(Math.min(...ly), fan.get("Mid")!.y, "the first grid row is on the level of Mid");
const placed = [...fan.values()];
for (let i = 0; i < placed.length; i++)
  for (let j = i + 1; j < placed.length; j++)
    assert.ok(
      Math.abs(placed[i].x - placed[j].x) >= 200 || Math.abs(placed[i].y - placed[j].y) >= 50,
      "two classes overlap",
    );

// An edge to a class that is not on the canvas is ignored.
assert.equal(layoutNodes([box("A")], [inh("A", "Hidden")], opts).size, 1);

// A line that goes up leaves at the top of its source.
const at = (id: string, y: number) => ({ id, position: { x: 0, y } });
assert.deepEqual(
  upward([{ source: "a", target: "b" }, { source: "b", target: "a" }], [at("a", 0), at("b", 90)]),
  [{ source: "a", target: "b" }, { source: "b", target: "a", sourceHandle: "up", targetHandle: "up-t" }],
);

console.log("dagre.check: ok");
