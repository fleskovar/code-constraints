// Self-check for lib/refGroups.ts. Run: node src/lib/refGroups.check.ts
import assert from "node:assert/strict";
import { inGroup, refGroupClasses, refStyle, type RefGroup } from "./refGroups.ts";

const group = (classIds: string[], direction: RefGroup["direction"], color = "red"): RefGroup => ({
  classIds,
  direction,
  color,
});

// `out` holds the references that leave the class, `in` the ones that go into it.
assert.equal(inGroup("Order", "Money", group(["Order"], "out")), true);
assert.equal(inGroup("Cart", "Order", group(["Order"], "out")), false);
assert.equal(inGroup("Cart", "Order", group(["Order"], "in")), true);
assert.equal(inGroup("Order", "Money", group(["Order"], "in")), false);
assert.equal(inGroup("Cart", "Order", group(["Order"], "both")), true);

// The first group that holds a line gives its colour.
const groups = [group(["Order"], "out", "blue"), group(["Money"], "in", "green")];
assert.equal(refStyle("Order", "Money", groups, false), "blue");
assert.equal(refStyle("Tax", "Money", groups, false), "green");
// A line of no group is plain, or hidden with `only`.
assert.equal(refStyle("Cart", "Tax", groups, false), "");
assert.equal(refStyle("Cart", "Tax", groups, true), null);
// Empty groups hide nothing.
assert.equal(refStyle("Cart", "Tax", [group([], "out")], true), "");

// The classes of a group and the far ends of its lines. Inheritance is not a reference.
const edges = [
  { source: "Order", target: "Money", kind: "association" },
  { source: "Order", target: "Entity", kind: "inheritance" },
  { source: "Cart", target: "Order", kind: "association" },
  { source: "Cart", target: "Tax", kind: "association" },
];
assert.deepEqual([...refGroupClasses(edges, [group(["Order"], "out")])].sort(), ["Money", "Order"]);
assert.deepEqual([...refGroupClasses(edges, [group(["Order"], "in")])].sort(), ["Cart", "Order"]);

console.log("refGroups.check: ok");
