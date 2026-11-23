// The layout of the Timeline: the snapshots on the main line, left to right,
// and the plans below the snapshot that they start from. A revision of a plan
// is one row below its plan. Self-check: node src/lib/timeline.check.ts
//
// A column is a snapshot of the main line: snapshot i is column i. The newest
// snapshot is the code of today. Column -1 is "before the first snapshot",
// for a plan that starts before the line.
//
// A slot is a place on the x axis. A snapshot and the plans below it share a
// slot; a snapshot with two plan trees (or a plan with two revisions) takes
// one slot for each, so no two nodes are on top of each other.
import type { SnapshotInfo, TimelinePlan } from "./api.ts";

export type PlanState = "locked" | "merged" | "open" | "dismissed" | "revised";
export const STATE_LABEL: Record<PlanState, string> = {
  locked: "Locked",
  merged: "Reached",
  open: "Open",
  dismissed: "Dismissed",
  revised: "Revised",
};

export interface PlanBranch {
  plan: TimelinePlan;
  state: PlanState;
  /** The column that the plan starts from. */
  from: number;
  /** The snapshot that the plan starts from, after the default. "" for none. */
  baseId: string;
  /** The column where the code reached the plan, or null. */
  to: number | null;
  /** The plan that this plan revises, when it is on the Timeline. "" for a first plan. */
  parent: string;
  slot: number;
  /** 1 is the first row below the main line. */
  row: number;
}

/** What changed in a set of rules or locks, by id (a rule) or target (a lock). */
export interface SetChange {
  added: string[];
  removed: string[];
  /** A rule with another type or severity, a lock with another digest. */
  changed: string[];
}

/** One marker on the lane of the rules or of the locks, above a snapshot. */
export interface LaneMark {
  lane: "rules" | "locks";
  column: number;
  /** The rules on (severity is not "off"), or the locks, at this snapshot. */
  total: number;
  /** The first marker of the lane: `change` lists everything as added when no snapshot before it recorded the set. */
  first: boolean;
  change: SetChange;
}

export interface TimelineLayout {
  /** The snapshots on the line, oldest first. The index is the column. */
  line: SnapshotInfo[];
  /** The snapshots before the epoch. They do not show. */
  hidden: number;
  /** In the order of the plans, oldest first. */
  branches: PlanBranch[];
  /** The slot of each column. */
  slots: number[];
  /** The number of slots. */
  width: number;
  /** The number of plan rows. */
  rows: number;
  /** The rules and the locks: a marker where the set changed, and at its first snapshot on the line. */
  marks: LaneMark[];
}

function diffSets(before: Map<string, string> | null, after: Map<string, string>): SetChange {
  const old = before ?? new Map<string, string>();
  return {
    added: [...after.keys()].filter((k) => !old.has(k)),
    removed: [...old.keys()].filter((k) => !after.has(k)),
    changed: [...after.keys()].filter((k) => old.has(k) && old.get(k) !== after.get(k)),
  };
}

// The markers of the two lanes. The set of a snapshot is compared with the
// newest snapshot before it that recorded one, also before the epoch.
function laneMarks(sorted: SnapshotInfo[], col: Map<string, number>): LaneMark[] {
  const out: LaneMark[] = [];
  const sets = {
    rules: (s: SnapshotInfo) => s.rules && new Map(s.rules.map((r) => [r.id, `${r.type} ${r.severity}`])),
    locks: (s: SnapshotInfo) => s.locks && new Map(Object.entries(s.locks)),
  };
  for (const lane of ["rules", "locks"] as const) {
    let before: Map<string, string> | null = null;
    let shown = false;
    for (const s of sorted) {
      const now = sets[lane](s);
      if (!now) continue;
      const change = diffSets(before, now);
      const column = col.get(s.id);
      const moved = change.added.length + change.removed.length + change.changed.length > 0;
      if (column !== undefined && (moved || !shown)) {
        const total = lane === "rules" ? s.rules!.filter((r) => r.severity !== "off").length : now.size;
        out.push({ lane, column, total, first: !shown, change });
        shown = true;
      }
      before = now;
    }
  }
  return out.sort((a, b) => a.column - b.column);
}

const byTime = <T extends { created: string }>(a: T, b: T, ka = "", kb = "") =>
  a.created < b.created ? -1 : a.created > b.created ? 1 : ka < kb ? -1 : ka > kb ? 1 : 0;

export function layoutTimeline(snapshots: SnapshotInfo[], plans: TimelinePlan[]): TimelineLayout {
  const sorted = [...snapshots].sort((a, b) => byTime(a, b, a.id, b.id));
  const epoch = sorted.findIndex((s) => s.epoch);
  const line = epoch > 0 ? sorted.slice(epoch) : sorted;
  const col = new Map(line.map((s, i) => [s.id, i]));

  const branches: PlanBranch[] = [];
  for (const plan of [...plans].sort((a, b) => byTime(a, b, a.name, b.name))) {
    let from: number;
    if (col.has(plan.base)) {
      from = col.get(plan.base)!;
    } else if (plan.base && sorted.some((s) => s.id === plan.base)) {
      from = -1; // The base is before the epoch.
    } else {
      // No base, or a deleted one: the newest snapshot before the plan.
      from = line.reduce((last, s, i) => (s.created <= plan.created ? i : last), -1);
    }
    const merged = col.get(plan.merged);
    const to = merged !== undefined && merged > from ? merged : null;
    const state: PlanState = plan.locked
      ? "locked"
      : to !== null
        ? "merged"
        : plan.decision === "revised"
          ? "revised"
          : plan.decision === "dismissed"
            ? "dismissed"
            : "open";
    // A plan from before the epoch that did not reach the line is history.
    if (epoch > 0 && from === -1 && to === null && state !== "locked") continue;
    branches.push({ plan, state, from, baseId: from >= 0 ? line[from].id : "", to, parent: "", slot: 0, row: 1 });
  }

  // The tree of the revisions. A parent that is not on the Timeline makes a
  // first plan, and so does a parent loop (a sidecar edited by hand).
  const byName = new Map(branches.map((b) => [b.plan.name, b]));
  for (const b of branches) if (byName.has(b.plan.parent)) b.parent = b.plan.parent;
  for (const b of branches) {
    const seen = new Set([b.plan.name]);
    for (let p = b.parent; p; p = byName.get(p)!.parent) {
      if (seen.has(p)) {
        b.parent = "";
        break;
      }
      seen.add(p);
    }
  }
  // A revision with no start of its own starts where its plan starts, also
  // when a snapshot came between the two. Oldest first: the plan is done first.
  for (const b of branches)
    if (b.parent && !col.has(b.plan.base)) {
      const p = byName.get(b.parent)!;
      [b.from, b.baseId] = [p.from, p.baseId];
    }
  const children = new Map<string, PlanBranch[]>();
  for (const b of branches) if (b.parent) children.set(b.parent, [...(children.get(b.parent) ?? []), b]);
  const leaves = (b: PlanBranch): number =>
    (children.get(b.plan.name) ?? []).reduce((n, c) => n + leaves(c), 0) || 1;
  let rows = 0;
  const place = (b: PlanBranch, slot: number, row: number) => {
    b.slot = slot;
    b.row = row;
    rows = Math.max(rows, row);
    for (const c of children.get(b.plan.name) ?? []) {
      place(c, slot, row + 1);
      slot += leaves(c);
    }
  };

  // Left to right: the plans before the line, then each snapshot and the
  // plans that start from it. A plan is one slot to the right of its
  // snapshot, so the line of a reached plan does not cross it.
  const slots: number[] = [];
  let cursor = 0;
  for (let c = -1; c < line.length; c++) {
    if (c >= 0) slots[c] = cursor++;
    for (const root of branches.filter((b) => !b.parent && b.from === c)) {
      place(root, cursor, 1);
      cursor += leaves(root);
    }
  }
  return { line, hidden: sorted.length - line.length, branches, slots, width: cursor, rows, marks: laneMarks(sorted, col) };
}
