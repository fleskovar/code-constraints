// Self-check for lib/timeline.ts. Run: node src/lib/timeline.check.ts
import assert from "node:assert/strict";
import { layoutTimeline } from "./timeline.ts";
import type { SnapshotInfo, TimelinePlan } from "./api.ts";

const snap = (id: string, created: string, epoch = false, extra: Partial<SnapshotInfo> = {}): SnapshotInfo => ({
  id,
  name: id,
  fingerprint: id,
  created,
  author: "",
  branch: "",
  commit: "",
  dirty: false,
  source: "",
  classes: 1,
  packages: 1,
  epoch,
  rules: null,
  locks: null,
  ...extra,
});

const plan = (name: string, created: string, extra: Partial<TimelinePlan> = {}): TimelinePlan => ({
  ref: `proposal:${name}`,
  label: name,
  kind: "proposal",
  role: "target",
  detail: "",
  created,
  classes: null,
  path: "",
  pending: true,
  against: "",
  focus: [],
  decision: "",
  error: "",
  name,
  base: "",
  merged: "",
  locked: false,
  parent: "",
  ...extra,
});

// The input is in any order; the line is oldest first.
const snaps = [snap("c", "2026-03"), snap("a", "2026-01"), snap("b", "2026-02")];
let t = layoutTimeline(snaps, []);
assert.deepEqual(t.line.map((s) => s.id), ["a", "b", "c"]);
assert.equal(t.hidden, 0);

// A plan with no base starts from the newest snapshot before it.
t = layoutTimeline(snaps, [plan("p", "2026-02-15")]);
assert.equal(t.branches[0].from, 1);
assert.equal(t.branches[0].baseId, "b");
assert.equal(t.branches[0].state, "open");

// A deleted base falls back to the default. An explicit base wins.
t = layoutTimeline(snaps, [plan("p", "2026-02-15", { base: "gone" }), plan("q", "2026-02-20", { base: "a" })]);
assert.deepEqual(t.branches.map((b) => b.from), [1, 0]);

// A merged plan ends in its snapshot.
t = layoutTimeline(snaps, [plan("p", "2026-01-15", { merged: "c", pending: false, decision: "accepted" })]);
assert.deepEqual([t.branches[0].from, t.branches[0].to, t.branches[0].state], [0, 2, "merged"]);

// A merge that is not after the start does not count.
t = layoutTimeline(snaps, [plan("p", "2026-02-15", { base: "c", merged: "a" })]);
assert.equal(t.branches[0].to, null);

// A plan is one slot to the right of its snapshot; the next snapshot comes after it.
t = layoutTimeline(snaps, [plan("p", "2026-01-10")]);
assert.deepEqual([t.branches[0].slot, t.branches[0].row, t.slots, t.width, t.rows], [1, 1, [0, 2, 3], 4, 1]);

// A revision is one row below its plan. Two revisions of one plan take two
// slots, and the next snapshot moves to the right of them.
t = layoutTimeline(snaps, [
  plan("p", "2026-01-10", { decision: "revised" }),
  plan("p2", "2026-01-11", { parent: "p" }),
  plan("p3", "2026-01-12", { parent: "p2" }),
  plan("q2", "2026-01-13", { parent: "p" }),
  plan("r", "2026-01-14"),
]);
assert.deepEqual(
  t.branches.map((b) => [b.plan.name, b.parent, b.slot, b.row]),
  [["p", "", 1, 1], ["p2", "p", 1, 2], ["p3", "p2", 1, 3], ["q2", "p", 2, 2], ["r", "", 3, 1]],
);
assert.equal(t.branches[0].state, "revised");
assert.deepEqual([t.slots, t.width, t.rows], [[0, 4, 5], 6, 3]);

// A revision with no start keeps the start of its plan; its own start wins.
t = layoutTimeline(snaps, [
  plan("p", "2026-01-10"),
  plan("p2", "2026-02-10", { parent: "p" }),
  plan("p3", "2026-02-11", { parent: "p", base: "b" }),
]);
assert.deepEqual(t.branches.map((b) => b.from), [0, 0, 1]);

// A parent that is gone, or a parent loop, makes a first plan.
t = layoutTimeline(snaps, [
  plan("x", "2026-02-10", { parent: "gone" }),
  plan("y", "2026-02-11", { parent: "z" }),
  plan("z", "2026-02-12", { parent: "y" }),
]);
assert.deepEqual(t.branches.map((b) => b.parent), ["", "", "y"]);
assert.deepEqual(t.branches.map((b) => b.row), [1, 1, 2]);

// A locked plan keeps its state.
t = layoutTimeline(snaps, [plan("p", "2026-01-10", { locked: true, merged: "c" })]);
assert.equal(t.branches[0].state, "locked");

// The epoch hides the older snapshots, and the plans that stay before it.
const withEpoch = [snap("a", "2026-01"), snap("b", "2026-02", true), snap("c", "2026-03")];
t = layoutTimeline(withEpoch, [
  plan("old", "2026-01-10"),
  plan("reached", "2026-01-10", { base: "a", merged: "c" }),
  plan("new", "2026-02-10"),
]);
assert.deepEqual(t.line.map((s) => s.id), ["b", "c"]);
assert.equal(t.hidden, 1);
assert.deepEqual(t.branches.map((b) => [b.plan.name, b.from, b.to]), [["reached", -1, 1], ["new", 0, null]]);

// No snapshot at all: a plan starts before the line.
t = layoutTimeline([], [plan("p", "2026-01-10")]);
assert.deepEqual([t.branches[0].from, t.branches[0].baseId], [-1, ""]);
assert.deepEqual([t.branches[0].slot, t.slots, t.width], [0, [], 1]);

// The lanes of the rules and the locks. A snapshot that did not record them
// is skipped. The first record on the line is a marker; after it, a change is.
const rule = (id: string, severity = "error") => ({ id, type: "t", severity });
t = layoutTimeline(
  [
    snap("a", "2026-01"),
    snap("b", "2026-02", false, { rules: [rule("x")], locks: {} }),
    snap("c", "2026-03", false, { rules: [rule("x")], locks: {} }),
    snap("d", "2026-04", false, { rules: [rule("x", "off"), rule("y")], locks: { "m.F": "1" } }),
    snap("e", "2026-05", false, { rules: [rule("y")], locks: { "m.F": "2" } }),
  ],
  [],
);
assert.deepEqual(
  t.marks.map((m) => [m.lane, m.column, m.total, m.first, m.change]),
  [
    ["rules", 1, 1, true, { added: ["x"], removed: [], changed: [] }],
    ["locks", 1, 0, true, { added: [], removed: [], changed: [] }],
    ["rules", 3, 1, false, { added: ["y"], removed: [], changed: ["x"] }],
    ["locks", 3, 1, false, { added: ["m.F"], removed: [], changed: [] }],
    ["rules", 4, 1, false, { added: [], removed: ["x"], changed: [] }],
    ["locks", 4, 1, false, { added: [], removed: [], changed: ["m.F"] }],
  ],
);
// Behind the epoch, the first marker compares with the hidden snapshot before it.
t = layoutTimeline(
  [snap("a", "2026-01", false, { rules: [rule("x")], locks: {} }), snap("b", "2026-02", true, { rules: [rule("x"), rule("y")], locks: {} })],
  [],
);
assert.deepEqual(t.marks.filter((m) => m.lane === "rules").map((m) => [m.column, m.first, m.change.added]), [[0, true, ["y"]]]);

console.log("timeline.check: ok");
