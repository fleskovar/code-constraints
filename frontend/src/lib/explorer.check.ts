// Self-check for lib/explorer.ts. Run: node src/lib/explorer.check.ts
import assert from "node:assert/strict";
import { classViewRows, CODE, isBranch, modelTree, sameLoc, UNSAVED, viewNodes, viewTitle } from "./explorer.ts";
import type { ModelChoice, ModelViews } from "./api.ts";

const views: ModelViews = {
  ref: "code", classes: 3, packages: true, activities: [], sequences: ["Loop"],
  spines: [{ target: "a.b.C.run", title: "Main loop" }], functions: true,
  components: true, architecture: true, note: "",
};
const nodes = viewNodes(views);
assert.deepEqual(
  nodes.map((n) => n.label),
  ["Class diagram", "Package diagram", "Components", "Architecture", "Spines", "Sequences"],
);
const spines = nodes.find((n) => n.kind === "spine")!;
assert.ok(isBranch(spines));
assert.deepEqual(spines.items.map((i) => i.target), ["a.b.C.run", ""]);
// A model with no class and no behaviour has no node, and not an empty branch.
assert.deepEqual(
  viewNodes({ ...views, classes: 0, packages: false, sequences: [], spines: [], functions: false, components: false, architecture: false }),
  [],
);

assert.equal(viewTitle("components", "all"), "Components");
assert.equal(viewTitle("spine", "a.b.C.run"), "Spine of C.run");
assert.equal(viewTitle("sequence", "Loop"), "Sequence: Loop");

const m = (ref: string, kind: ModelChoice["kind"]) => ({ ref, kind, label: ref }) as ModelChoice;
const models = [m("code", "code"), m("reference", "reference"), m("snapshot:1", "snapshot"), m("history:1", "history"), m("view:a", "view")];
const tree = modelTree(models, "code");
assert.deepEqual(tree.roots.map((r) => r.ref), ["code", "reference"]);
// The groups stay when they are empty, so the tree always shows what a project can have.
assert.deepEqual(tree.groups.map((g) => `${g.id} ${g.items.length}`), ["snapshots 1", "plans 0", "files 0"]);
// A step of the decision log is in the tree while it is open.
assert.deepEqual(modelTree(models, "history:1").groups.at(-1)?.items.map((x) => x.ref), ["history:1"]);

// The default view is always there, also with no saved view.
assert.deepEqual(classViewRows(null, []).map((r) => `${r.view}|${r.label}`), ["|Default view"]);
assert.deepEqual(
  classViewRows(2, [
    { filename: "billing.json", name: "Billing", classes: 3 },
    { filename: "loop.json", name: "Only a spine", classes: 0 },
  ]).map((r) => r.view),
  ["", UNSAVED, "billing.json"],
);
assert.ok(sameLoc(CODE, { ...CODE, view: "" }));
assert.ok(!sameLoc(CODE, { ...CODE, view: "billing.json" }));

console.log("explorer: ok");
