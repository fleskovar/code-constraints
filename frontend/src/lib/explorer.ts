// The tree of the Diagrams page: a model of the project (the code, the target, a
// snapshot, a plan, a file), and below it the diagrams that this model has.
//
// A place in the tree is a `Loc`: one model and one diagram of it. The page shows
// one place at a time and never a comparison: the Compare page does that.
// Self-check: `node src/lib/explorer.check.ts`.
import type { ModelChoice, ModelViews } from "./api.ts";

export type UmlKind = "class" | "package" | "activity" | "sequence";
export type BehaviourKind = "spine" | "components" | "architecture";
export type ViewKind = UmlKind | BehaviourKind;

export interface Loc {
  /** A model reference, as `ModelChoice.ref`. */
  ref: string;
  kind: ViewKind;
  /** The activity, the sequence, the function of a spine, the scope of the
   *  components. Empty for a diagram that a model has once. */
  target: string;
  /** The view of the class diagram: empty for the default view (every class),
   *  `UNSAVED`, or the file of a saved view. */
  view?: string;
}

/** The view of a class diagram that the user filtered and did not save. */
export const UNSAVED = "*";
export const isSavedView = (view: string | undefined) => !!view && view !== UNSAVED;

export const CODE: Loc = { ref: "code", kind: "class", target: "" };

const BEHAVIOUR: readonly string[] = ["spine", "components", "architecture"];
export const isBehaviour = (kind: string): kind is BehaviourKind => BEHAVIOUR.includes(kind);
export const isKind = (kind: string): kind is ViewKind =>
  isBehaviour(kind) || ["class", "package", "activity", "sequence"].includes(kind);

export const sameLoc = (a: Loc, b: Loc) => a.ref === b.ref && a.kind === b.kind && a.target === b.target && (a.view ?? "") === (b.view ?? "");

const TITLES: Record<ViewKind, string> = {
  class: "Class diagram",
  package: "Package diagram",
  components: "Components",
  architecture: "Architecture",
  spine: "Spine",
  sequence: "Sequence",
  activity: "Activity",
};

/** The last two parts of a qualified name. */
export const shortName = (qn: string) => qn.split(".").slice(-2).join(".");

/** The name of a diagram, for the path above the canvas. */
export function viewTitle(kind: ViewKind, target: string): string {
  if (kind === "components") return !target || target === "all" ? TITLES.components : `${TITLES.components}: ${target}`;
  if (kind === "spine") return target ? `Spine of ${shortName(target)}` : "Spines";
  return target ? `${TITLES[kind]}: ${target}` : TITLES[kind];
}

export interface ViewLeaf {
  kind: ViewKind;
  target: string;
  label: string;
}
/** A branch with the diagrams of one kind. */
export interface ViewBranch {
  kind: ViewKind;
  label: string;
  items: ViewLeaf[];
}
export type ViewNode = ViewLeaf | ViewBranch;
export const isBranch = (n: ViewNode): n is ViewBranch => "items" in n;

/** The nodes below a model: the diagrams that it has once, then one branch for each
 *  kind that it can have many times. */
export function viewNodes(v: ModelViews): ViewNode[] {
  const out: ViewNode[] = [];
  const one = (kind: ViewKind, target = "") => out.push({ kind, target, label: TITLES[kind] });
  const many = (kind: ViewKind, label: string, items: ViewLeaf[]) => {
    if (items.length) out.push({ kind, label, items });
  };
  if (v.classes > 0) one("class");
  if (v.packages) one("package");
  if (v.components && (v.functions || v.classes > 0)) one("components", "all");
  if (v.architecture) one("architecture");
  many("spine", "Spines", [
    ...v.spines.map((s) => ({ kind: "spine" as const, target: s.target, label: s.title })),
    ...(v.functions ? [{ kind: "spine" as const, target: "", label: "Choose a function…" }] : []),
  ]);
  many("sequence", "Sequences", v.sequences.map((s) => ({ kind: "sequence" as const, target: s, label: s })));
  many("activity", "Activities", v.activities.map((a) => ({ kind: "activity" as const, target: a, label: a })));
  return out;
}

export interface ClassView {
  view: string;
  label: string;
  /** How many classes it shows. `null`: all of them. */
  classes: number | null;
}

/** The views below a class diagram. The default view is always the first one. */
export function classViewRows(
  unsaved: number | null,
  saved: { filename: string; name: string; classes: number }[],
): ClassView[] {
  return [
    { view: "", label: "Default view", classes: null },
    ...(unsaved === null ? [] : [{ view: UNSAVED, label: "Unsaved view", classes: unsaved }]),
    // A view can hold only behaviour diagrams: those are in a branch of their own.
    ...saved.filter((v) => v.classes > 0).map((v) => ({ view: v.filename, label: v.name, classes: v.classes })),
  ];
}

export interface ModelGroup {
  id: string;
  title: string;
  items: ModelChoice[];
}

const GROUPS: [string, string, (m: ModelChoice) => boolean][] = [
  ["snapshots", "Snapshots", (m) => m.kind === "snapshot"],
  ["plans", "Plans", (m) => m.kind === "proposal"],
  ["files", "Model files", (m) => m.kind === "file"],
];

/** The branches of the tree: the code and the target stand alone (`roots`), the
 *  other models are in groups. A model that no group lists (a git revision, a step
 *  of the decision log) shows only while it is open: `current`. */
export function modelTree(models: ModelChoice[], current: string): { roots: ModelChoice[]; groups: ModelGroup[] } {
  const roots = models.filter((m) => m.kind === "code" || m.kind === "reference");
  const groups = GROUPS.map(([id, title, belongs]) => ({ id, title, items: models.filter(belongs) }));
  const listed = [...roots, ...groups.flatMap((g) => g.items)];
  const other = models.find((m) => m.ref === current && m.kind !== "view");
  if (other && !listed.includes(other)) groups.push({ id: "other", title: "Open now", items: [other] });
  return { roots, groups };
}
