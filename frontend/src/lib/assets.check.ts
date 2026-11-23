// Self-check for lib/assets.ts. Run: node src/lib/assets.check.ts
import assert from "node:assert/strict";
import { groupAssets, movedClasses, orderPair, pendingProposals, reviewNotice } from "./assets.ts";
import type { ModelChoice } from "./api.ts";

const model = (ref: string, kind: ModelChoice["kind"], label: string, extra = {}): ModelChoice => ({
  ref,
  kind,
  label,
  role: "",
  detail: "",
  created: "",
  classes: null,
  path: "",
  pending: false,
  against: "",
  focus: [],
  decision: "",
  error: "",
  ...extra,
});

const models = [
  model("code", "code", "The code of today"),
  model("reference", "reference", "The reference model"),
  model("proposal:a.json", "proposal", "Split billing", { pending: true, detail: "Too coupled" }),
  model("proposal:reviewed/b.json", "proposal", "Old idea", { decision: "dismissed" }),
  model("history:1", "history", "2026-11-01 start: Start"),
  model("snapshot:20261119-101500-ab", "snapshot", "main @ e933a76"),
  model("file:target.xmi", "file", "target.xmi", { path: ".cdec/target.xmi" }),
  model("view:core.json", "view", "Core classes"),
  model("git:main", "git", "git: main"),
];

// A waiting proposal comes first. A git revision is not an asset.
const groups = groupAssets(models);
assert.deepEqual(
  groups.map((g) => g.id),
  ["review", "current", "views", "files", "reviewed", "snapshots", "timeline"],
);
assert.ok(!groups.some((g) => g.items.some((m) => m.kind === "git")));

// The filter reads the name, the reason and the path, and needs every word.
assert.deepEqual(groupAssets(models, "COUPLED").map((g) => g.id), ["review"]);
assert.deepEqual(groupAssets(models, ".cdec target").map((g) => g.id), ["files"]);
assert.deepEqual(groupAssets(models, "billing nothing"), []);

// The notice names one proposal, and counts several.
const pending = pendingProposals(models);
assert.equal(reviewNotice(pending), "A new proposal waits for your review: Split billing");
assert.equal(reviewNotice([...pending, ...pending]), "2 proposals wait for your review");
assert.equal(reviewNotice([]), "");

// A comparison always ends on the later state, whichever way the caller asks.
const pair = [
  model("code", "code", "Code"),
  model("reference", "reference", "Snapshot", { role: "snapshot", created: "2026-01-02" }),
  model("goal", "history", "Goal", { role: "target", created: "2026-01-03" }),
  model("old", "history", "Old", { role: "snapshot", created: "2026-01-01" }),
  model("proposal:p", "proposal", "P", { role: "target", created: "2026-01-01" }),
];
assert.deepEqual(orderPair("reference", "code", pair), ["code", "reference"]);
assert.deepEqual(orderPair("code", "reference", pair), ["code", "reference"]);
assert.deepEqual(orderPair("code", "goal", pair), ["goal", "code"]);
assert.deepEqual(orderPair("code", "proposal:p", pair), ["proposal:p", "code"]);
assert.deepEqual(orderPair("goal", "proposal:p", pair), ["proposal:p", "goal"]);
assert.deepEqual(orderPair("old", "reference", pair), ["reference", "old"]);
assert.deepEqual(orderPair("unknown", "code", pair), ["unknown", "code"]);

// A class that only changed package is one removal and one addition.
assert.deepEqual(
  movedClasses([
    { classQname: "circus.Command", kind: "removed" },
    { classQname: "circus.commands.Command", kind: "added" },
    { classQname: "circus.New", kind: "added" },
  ]),
  [{ from: "circus.Command", to: "circus.commands.Command" }],
);

console.log("assets: ok");
