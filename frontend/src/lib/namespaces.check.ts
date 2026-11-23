// Self-check for lib/namespaces.ts. Run: node src/lib/namespaces.check.ts
import assert from "node:assert/strict";
import { abovePosition, areaBounds, groupOf, namespaceLinks } from "./namespaces.ts";
import { groupChain } from "./layers.ts";
import { layoutGroups } from "./layout/dagre.ts";

// The example of the feature: A, B, C in `ns`, B inherits from A.
const members = [
  { id: "A", package: "ns" },
  { id: "B", package: "ns" },
  { id: "C", package: "ns" },
  { id: "X", package: "other" },
  { id: "Ext", package: "" },
];
const inh = [
  { source: "B", target: "A" },
  { source: "X", target: "A" }, // a base in another namespace does not count
  { source: "Ext", target: "A" },
];
const ids = (links: { id: string }[]) => links.map((l) => l.id);

assert.deepEqual(ids(namespaceLinks(members, inh)), ["A", "C", "X"]);

// A hidden: B is on top of its namespace now.
const withoutA = members.filter((m) => m.id !== "A");
const visibleInh = inh.filter((e) => e.target !== "A" && e.source !== "A");
assert.deepEqual(ids(namespaceLinks(withoutA, visibleInh)), ["B", "C", "X"]);

// Every link names the namespace of its class.
assert.deepEqual(
  namespaceLinks(members, inh).map((l) => l.namespace),
  ["ns", "ns", "other"],
);

// One area per namespace, around its classes, with the header on top.
const boxes = areaBounds(
  [
    { id: "A", chain: ["ns"], x: 0, y: 0, width: 100, height: 50 },
    { id: "B", chain: ["ns"], x: 200, y: 100, width: 100, height: 50 },
    { id: "E", chain: [], x: 900, y: 900, width: 10, height: 10 },
  ],
  10,
  20,
);
assert.deepEqual([...boxes.keys()], ["ns"]);
assert.deepEqual(boxes.get("ns"), { x: -10, y: -30, width: 320, height: 190, parent: null, depth: 0 });

// A new namespace node is centred above the classes it links to.
assert.deepEqual(
  abovePosition(
    [
      { x: 0, y: 100, width: 100, height: 50 },
      { x: 200, y: 50, width: 100, height: 50 },
    ],
    40,
    30,
  ),
  { x: 130, y: 20 },
);

// Area mode layout: the classes of one namespace stay together, so the
// boxes of two namespaces do not overlap, even with lines across them.
const sized = ["a1", "a2", "a3", "b1", "b2", "b3"].map((id) => ({ id, width: 100, height: 50 }));
const groups = new Map(sized.map((n) => [n.id, [n.id[0]]]));
const at = layoutGroups(
  sized,
  [
    { source: "a1", target: "b1" },
    { source: "b2", target: "a2" },
    { source: "a3", target: "b3" },
    { source: "b3", target: "a1", weight: 10 },
  ],
  groups,
  { direction: "BT" },
);
assert.equal(at.size, sized.length);
const box = (g: string) =>
  areaBounds(
    sized.filter((n) => groups.get(n.id)![0] === g).map((n) => ({ ...n, chain: [g], ...at.get(n.id)! })),
    0,
    0,
  ).get(g)!;
const [ba, bb] = [box("a"), box("b")];
assert.ok(
  ba.x + ba.width <= bb.x || bb.x + bb.width <= ba.x || ba.y + ba.height <= bb.y || bb.y + bb.height <= ba.y,
  "the two namespaces overlap",
);

// Sub-layers: an area inside an area. `d` holds no class of its own, only
// the areas `d.a` and `d.b`, and it is sized around their frames.
assert.deepEqual(groupChain("d.a.x", "layer"), ["d", "d.a", "d.a.x"]);
assert.deepEqual(groupChain("app.views", "namespace"), ["app.views"]);
const nested = areaBounds(
  [
    { id: "P", chain: ["d", "d.a"], x: 0, y: 0, width: 100, height: 50 },
    { id: "Q", chain: ["d", "d.b"], x: 300, y: 0, width: 100, height: 50 },
  ],
  10,
  20,
);
assert.deepEqual([...nested.keys()], ["d", "d.a", "d.b"], "a parent comes before its children");
assert.deepEqual(nested.get("d.a"), { x: -10, y: -30, width: 120, height: 90, parent: "d", depth: 1 });
assert.deepEqual(nested.get("d"), { x: -20, y: -60, width: 440, height: 130, parent: null, depth: 0 });

// The nested layout: the frames of `d.a` and `d.b` do not overlap, and both
// are inside the frame of `d`, with the space of a frame around each.
const deep = ["a1", "a2", "b1", "b2", "c1"].map((id) => ({ id, width: 100, height: 50 }));
const chains = new Map([
  ["a1", ["d", "d.a"]],
  ["a2", ["d", "d.a"]],
  ["b1", ["d", "d.b"]],
  ["b2", ["d", "d.b"]],
  ["c1", ["c"]],
]);
const frame = { pad: 10, header: 20 };
const placed = layoutGroups(deep, [{ source: "a1", target: "b1" }, { source: "c1", target: "a2" }], chains, { direction: "BT" }, frame);
const areas = areaBounds(
  deep.map((n) => ({ ...n, chain: chains.get(n.id)!, ...placed.get(n.id)! })),
  frame.pad,
  frame.header,
);
const apart = (a: { x: number; y: number; width: number; height: number }, b: typeof a) =>
  a.x + a.width <= b.x || b.x + b.width <= a.x || a.y + a.height <= b.y || b.y + b.height <= a.y;
assert.ok(apart(areas.get("d.a")!, areas.get("d.b")!), "two sub-layers overlap");
assert.ok(apart(areas.get("d")!, areas.get("c")!), "two layers overlap");

console.log("namespaces.check: ok");

// The group of a class: its package, or its layer tag without the quotes.
const tagged = { package: "app.views", rules: [{ name: "layer", args: ['"ui"'] }] };
assert.equal(groupOf(tagged, "namespace"), "app.views");
assert.equal(groupOf(tagged, "layer"), "ui");
assert.equal(groupOf({ package: "app", rules: [] }, "layer"), "");
