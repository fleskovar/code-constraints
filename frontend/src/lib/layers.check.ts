// Self-check for lib/layers.ts. Run: node src/lib/layers.check.ts
import assert from "node:assert/strict";
import { governingLayer, layerChain, layerLeaf, layerTree, within } from "./layers.ts";

// A sub-layer is inside its layer. A name that only starts the same is not.
assert.ok(within("domain.billing", "domain"));
assert.ok(within("domain", "domain"));
assert.ok(!within("domainx", "domain"));
assert.ok(!within("domain", "domain.billing"));

// The most specific key governs. The same matrix as the case folder
// tests/cases/check/layer-dependencies/python-sub-layers.
const keys = ["application", "domain", "domain.billing", "domain.shared", "infrastructure"];
assert.equal(governingLayer("domain.billing", keys), "domain.billing");
assert.equal(governingLayer("domain.billing.tax", keys), "domain.billing");
assert.equal(governingLayer("domain.shipping", keys), "domain");
assert.equal(governingLayer("infrastructure.db", keys), "infrastructure");
assert.equal(governingLayer("support", keys), null);

assert.deepEqual(layerChain("a.b.c"), ["a", "a.b", "a.b.c"]);
assert.deepEqual(layerChain(""), []);
assert.equal(layerLeaf("domain.billing"), "billing");
assert.equal(layerLeaf("domain"), "domain");

// The tree: `domain` has no class of its own and is still a branch; `all`
// counts the classes of the sub-layers.
const tree = layerTree([
  { name: "domain.billing.tax", items: ["TaxRule"] },
  { name: "domain.billing", items: ["Invoice"] },
  { name: "ui", items: ["View"] },
  { name: "domain.shared", items: ["Money"] },
]);
assert.deepEqual(tree.map((b) => b.name), ["domain", "ui"]);
const domain = tree[0];
assert.deepEqual(domain.own, []);
assert.deepEqual([...domain.all].sort(), ["Invoice", "Money", "TaxRule"]);
assert.deepEqual(domain.children.map((b) => b.label), ["billing", "shared"]);
assert.deepEqual(domain.children[0].all, ["TaxRule", "Invoice"]);
assert.deepEqual(domain.children[0].children.map((b) => b.name), ["domain.billing.tax"]);

console.log("layers.check: ok");
