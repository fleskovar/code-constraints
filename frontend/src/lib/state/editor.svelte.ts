// Editor singleton: holds an in-memory ProjectDraft + the mutators used by
// the modal forms and the canvas. Persistence is download/upload only, like
// SavedViews — there's no server-side store.

import { layerChain, within } from "../layers";
import type {
  AssociationDraft,
  AttributeDraft,
  ClassDraft,
  ClassGraph,
  ClassKind,
  OperationDraft,
  PackageDraft,
  ProjectDraft,
  Visibility,
} from "../api";

export type EditorMode = "view" | "edit";

export interface EditorState {
  project: ProjectDraft;
  mode: EditorMode;
  /** True after any mutator runs; reset on load/save. */
  dirty: boolean;
  /** Track the last loaded file name so Save can suggest it. */
  fileName: string;
  /** Baseline model to diff the draft against (live edit + diff preview).
   *  `null` = no baseline loaded; `compare` toggles the diff rendering. */
  baseline: ProjectDraft | null;
  compare: boolean;
  /** Whether the JSON code panel is shown alongside the canvas. */
  codePanelOpen: boolean;
  /** The plan of the Timeline that the draft saves to. `name` "" is a new
   *  plan; `base` is the snapshot that a new plan starts from. */
  plan: { name: string; base: string } | null;
}

export const editorState: EditorState = $state({
  project: emptyProject(),
  mode: "view" as EditorMode,
  dirty: false,
  fileName: "diagram.xmi",
  baseline: null as ProjectDraft | null,
  compare: false,
  codePanelOpen: false,
  plan: null as { name: string; base: string } | null,
});

export function setBaseline(draft: ProjectDraft | null): void {
  editorState.baseline = draft;
  editorState.compare = draft !== null;
}

export function toggleCompare(): void {
  if (editorState.baseline === null) return;
  editorState.compare = !editorState.compare;
}

export function toggleCodePanel(): void {
  editorState.codePanelOpen = !editorState.codePanelOpen;
}

/** Replace the whole draft (used by the JSON code panel). Marks dirty. */
export function replaceProject(draft: ProjectDraft): void {
  editorState.project = draft;
  editorState.dirty = true;
}

// Modal state lifted to module scope. EditorCanvas instance state wasn't
// propagating mutations from click handlers reliably in production builds;
// a shared singleton avoids the issue and matches the editorState pattern.
import type { AssociationDraft as _A } from "../api";

// Resolved view of the editor canvas: node-id → qualified name, populated by
// EditorCanvas whenever the server returns a refreshed graph. EditorCanvas
// reads it when translating SvelteFlow click events back to model classes.
// Stored as plain Map (not $state) since we never reactively read from it.
export const flowGraphIndex = {
  qnameById: new Map<string, string>(),
};

// The graph of the draft, from the server after each edit. The class canvas,
// the class list and the inspector of the Diagrams page read it in edit mode,
// as they read the graph of a model in view mode.
export const editorGraph = $state<{ graph: ClassGraph | null; error: string }>({ graph: null, error: "" });

export interface ModalState {
  classOpen: boolean;
  classInitial: ClassDraft | null;
  classExisting: boolean;
  classOriginalQname: string | null;
  /** Where a new class goes on the canvas: the point of a right click. null: the layout decides. */
  classPlace: { x: number; y: number } | null;

  /** The classes that the layer dialog sets, by qualified name. Empty: closed. */
  layerTargets: string[];

  assocOpen: boolean;
  assocInitial: _A | null;
  assocIndex: number;
  assocExisting: boolean;

  edgePickerOpen: boolean;
  edgePickerSource: string;
  edgePickerTarget: string;
  edgePickerSourceLabel: string;
  edgePickerTargetLabel: string;
}

export const modalState: ModalState = $state({
  classOpen: false,
  classInitial: null,
  classExisting: false,
  classOriginalQname: null,
  classPlace: null,

  layerTargets: [],

  assocOpen: false,
  assocInitial: null,
  assocIndex: -1,
  assocExisting: false,

  edgePickerOpen: false,
  edgePickerSource: "",
  edgePickerTarget: "",
  edgePickerSourceLabel: "",
  edgePickerTargetLabel: "",
});

export function openClassModal(
  initial: ClassDraft,
  isExisting: boolean,
  originalQname: string | null = null,
  place: { x: number; y: number } | null = null,
): void {
  modalState.classInitial = initial;
  modalState.classExisting = isExisting;
  modalState.classOriginalQname = originalQname;
  modalState.classPlace = place;
  modalState.classOpen = true;
}

export function closeClassModal(): void {
  modalState.classOpen = false;
  modalState.classInitial = null;
  modalState.classPlace = null;
}

// The canvas position of a class that the user added at a point, by
// qualified name. The canvas takes it (and deletes it) when the class first
// shows. Plain Map: nothing reads it reactively.
export const placements = new Map<string, { x: number; y: number }>();

export function openAssocModal(
  initial: _A,
  index: number,
  isExisting: boolean,
): void {
  modalState.assocInitial = initial;
  modalState.assocIndex = index;
  modalState.assocExisting = isExisting;
  modalState.assocOpen = true;
}

export function closeAssocModal(): void {
  modalState.assocOpen = false;
  modalState.assocInitial = null;
}

export function openEdgePicker(
  source: string,
  target: string,
  sourceLabel: string,
  targetLabel: string,
): void {
  modalState.edgePickerSource = source;
  modalState.edgePickerTarget = target;
  modalState.edgePickerSourceLabel = sourceLabel;
  modalState.edgePickerTargetLabel = targetLabel;
  modalState.edgePickerOpen = true;
}

export function closeEdgePicker(): void {
  modalState.edgePickerOpen = false;
}

export function emptyProject(): ProjectDraft {
  return {
    source_language: "python",
    packages: [],
    activities: [],
    sequences: [],
    associations: [],
    root_path: "",
  };
}

export function newBlank(
  language: "python" | "csharp" | "typescript" | "svelte" = "python",
): void {
  editorState.project = emptyProject();
  editorState.project.source_language = language;
  editorState.dirty = false;
  editorState.fileName = "diagram.xmi";
}

export function loadFromJson(draft: ProjectDraft, fileName?: string): void {
  editorState.project = draft;
  editorState.dirty = false;
  if (fileName) editorState.fileName = fileName;
}

/** The reason that the draft design gives for one element (`info.notes`). */
export function noteOf(qname: string): string {
  return editorState.project.info?.notes?.[qname] ?? "";
}

/** Set the reason for an element. A rename moves the reason with the class.
 *  A draft with no info is not a design and has no reasons. */
export function setNote(oldQname: string, qname: string, text: string): void {
  const info = editorState.project.info;
  if (!info) return;
  const notes = { ...(info.notes ?? {}) };
  delete notes[oldQname];
  if (text.trim()) notes[qname] = text.trim();
  info.notes = notes;
}

export function setMode(mode: EditorMode): void {
  editorState.mode = mode;
  // The plan target belongs to one edit session.
  if (mode === "view") editorState.plan = null;
}

// ---------- class lookups / iteration ----------

export function* iterClasses(p: ProjectDraft): Generator<ClassDraft> {
  yield* iterClassesIn(p.packages);
}

function* iterClassesIn(pkgs: PackageDraft[]): Generator<ClassDraft> {
  for (const pkg of pkgs) {
    yield* pkg.classes;
    yield* iterClassesIn(pkg.sub_packages);
  }
}

export function findClass(qname: string): ClassDraft | null {
  for (const c of iterClasses(editorState.project)) {
    if (c.qualified_name === qname) return c;
  }
  return null;
}

export function allClassQnames(): string[] {
  return Array.from(iterClasses(editorState.project)).map((c) => c.qualified_name);
}

// ---------- package helpers ----------

function ensurePackage(qname: string): PackageDraft {
  if (!qname) qname = "__root__";
  // walk pkgs first (flat lookup) — we keep packages flat in the editor for
  // simplicity; sub_packages from imported XMIs are preserved on save by
  // round-tripping through editToXmi but the editor itself doesn't nest.
  let pkg = editorState.project.packages.find((p) => p.qualified_name === qname);
  if (pkg) return pkg;
  const name = qname === "__root__" ? "__root__" : qname.split(".").pop() ?? qname;
  pkg = {
    name,
    qualified_name: qname,
    classes: [],
    sub_packages: [],
    layout: null,
    description: null,
    status: "unchanged",
  };
  editorState.project.packages.push(pkg);
  bump();
  return pkg;
}

function removeClassFromPackages(qname: string): ClassDraft | null {
  for (const pkg of editorState.project.packages) {
    const idx = pkg.classes.findIndex((c) => c.qualified_name === qname);
    if (idx >= 0) {
      const [cls] = pkg.classes.splice(idx, 1);
      return cls;
    }
  }
  return null;
}

function bump(): void {
  editorState.dirty = true;
}

// ---------- layers ----------
//
// A layer is the `layer` tag of its classes: the model has no layer that no
// class has. `layerState.added` keeps a layer that the user made in the editor
// until a class gets it. A dotted name is a sub-layer (`domain.billing`), see
// lib/layers.ts.

type DraftRule = NonNullable<ClassDraft["rules"]>[number];

export const layerState = $state({ added: [] as string[], managerOpen: false });

const unquote = (arg: string) => arg.replace(/^['"]|['"]$/g, "");

/** The layers of the draft: each name with the source text of its tag
 *  argument and its number of classes. A layer that the user made and that no
 *  class has yet has the count 0, and so has a layer that holds only
 *  sub-layers (`domain` above `domain.billing`). */
export function draftLayers(): { name: string; arg: string; count: number }[] {
  const out = new Map<string, { name: string; arg: string; count: number }>();
  for (const c of iterClasses(editorState.project)) {
    const tag = c.rules?.find((r) => r.name === "layer");
    if (!tag?.args[0]) continue;
    const name = unquote(tag.args[0]);
    const row = out.get(name) ?? { name, arg: tag.args[0], count: 0 };
    row.count++;
    out.set(name, row);
  }
  for (const name of [...out.keys(), ...layerState.added])
    for (const up of layerChain(name))
      if (!out.has(up)) out.set(up, { name: up, arg: JSON.stringify(up), count: 0 });
  return [...out.values()].sort((a, b) => a.name.localeCompare(b.name));
}

/** The layer of a class: the argument of its tag, without quotes. "" for none. */
export function layerOf(rules: DraftRule[] | undefined): string {
  const tag = rules?.find((r) => r.name === "layer");
  return tag?.args[0] ? unquote(tag.args[0]) : "";
}

/** The tags of a class with `layer` in place of its layer, or with no layer
 *  (`layer` null or ""). An existing layer keeps the text of its tag, so the
 *  diff does not show a change of quotes. */
export function withLayer(rules: DraftRule[] | undefined, layer: string | null): DraftRule[] {
  const others = (rules ?? []).filter((r) => r.name !== "layer");
  if (!layer) return others;
  const arg = draftLayers().find((l) => l.name === layer)?.arg ?? JSON.stringify(layer);
  return [...others, { name: "layer", args: [arg], kwargs: {} }];
}

/** Put classes in a layer, or take them out of every layer (`layer` null). */
export function setLayer(qnames: string[], layer: string | null): void {
  for (const qn of qnames) {
    const cls = findClass(qn);
    if (cls) cls.rules = withLayer(cls.rules, layer);
  }
  bump();
}

/** Why a layer name is refused, or "" when it is good. */
export function layerNameError(name: string, except = ""): string {
  if (!name) return "Give the layer a name.";
  if (!/^[\w-]+(\.[\w-]+)*$/.test(name))
    return "Use letters, digits, '_' and '-'. A '.' separates a sub-layer: domain.billing.";
  if (name !== except && draftLayers().some((l) => l.name === name)) return `The layer "${name}" exists already.`;
  return "";
}

/** Make a layer that no class has yet. */
export function addLayer(name: string): void {
  if (!draftLayers().some((l) => l.name === name)) layerState.added.push(name);
}

/** Give a layer another name: the tag of each of its classes changes, with
 *  the quotes that the tag has. Its sub-layers move with it:
 *  `domain` → `core` makes `domain.billing` → `core.billing`. */
export function renameLayer(from: string, to: string): void {
  const moved = (name: string) =>
    name === from ? to : name.startsWith(from + ".") ? to + name.slice(from.length) : name;
  for (const c of iterClasses(editorState.project)) {
    const name = layerOf(c.rules);
    if (!name || moved(name) === name) continue;
    const arg = c.rules!.find((r) => r.name === "layer")!.args[0];
    const q = /^['"]/.test(arg) ? arg[0] : '"';
    c.rules = [...c.rules!.filter((r) => r.name !== "layer"), { name: "layer", args: [`${q}${moved(name)}${q}`], kwargs: {} }];
  }
  layerState.added = layerState.added.map(moved);
  bump();
}

/** Delete a layer and its sub-layers: their classes lose the tag. */
export function deleteLayer(name: string): void {
  for (const c of iterClasses(editorState.project))
    if (within(layerOf(c.rules), name)) c.rules = withLayer(c.rules, null);
  layerState.added = layerState.added.filter((n) => !within(n, name));
  bump();
}

export function openLayerModal(qnames: string[]): void {
  modalState.layerTargets = qnames.filter((q) => findClass(q));
}

export function closeLayerModal(): void {
  modalState.layerTargets = [];
}

// ---------- class mutators ----------

export interface NewClassInit {
  name: string;
  package?: string;
  kind?: ClassKind;
  bases?: string[];
}

export function defaultClass(init: NewClassInit): ClassDraft {
  const pkg = (init.package ?? "").trim();
  const qname = pkg ? `${pkg}.${init.name}` : init.name;
  return {
    name: init.name,
    qualified_name: qname,
    kind: init.kind ?? "class",
    attributes: [],
    operations: [],
    bases: init.bases ?? [],
    location: null,
    layout: null,
    description: null,
    status: "unchanged",
  };
}

export function addClass(cls: ClassDraft): ClassDraft {
  if (modalState.classPlace) placements.set(cls.qualified_name, modalState.classPlace);
  const pkgQname = packageOfQname(cls.qualified_name);
  const pkg = ensurePackage(pkgQname);
  pkg.classes.push(cls);
  bump();
  return cls;
}

export function updateClass(oldQname: string, next: ClassDraft): void {
  const cls = removeClassFromPackages(oldQname);
  if (!cls) return;
  // If the qualified name changed, also rewrite references in bases and assocs
  if (oldQname !== next.qualified_name) {
    for (const other of iterClasses(editorState.project)) {
      other.bases = other.bases.map((b) => (b === oldQname ? next.qualified_name : b));
    }
    for (const a of editorState.project.associations) {
      if (a.source === oldQname) a.source = next.qualified_name;
      if (a.target === oldQname) a.target = next.qualified_name;
    }
  }
  // Preserve attributes/operations/bases from `next` (caller supplies the merged result).
  const pkg = ensurePackage(packageOfQname(next.qualified_name));
  pkg.classes.push(next);
  bump();
}

export function removeClass(qname: string): void {
  removeClassFromPackages(qname);
  // Drop inheritance refs + associations that involve this class.
  for (const other of iterClasses(editorState.project)) {
    other.bases = other.bases.filter((b) => b !== qname);
  }
  editorState.project.associations = editorState.project.associations.filter(
    (a) => a.source !== qname && a.target !== qname,
  );
  bump();
}

function packageOfQname(qname: string): string {
  const i = qname.lastIndexOf(".");
  return i >= 0 ? qname.slice(0, i) : "";
}

// ---------- attribute / operation / base mutators ----------

export function defaultAttribute(): AttributeDraft {
  return {
    name: "field",
    type: "",
    visibility: "public" as Visibility,
    is_static: false,
    is_readonly: false,
    default: null,
    description: null,
    status: "unchanged",
  };
}

export function defaultOperation(): OperationDraft {
  return {
    name: "method",
    parameters: [],
    return_type: "",
    visibility: "public" as Visibility,
    is_static: false,
    is_abstract: false,
    description: null,
    status: "unchanged",
  };
}

export function setAttributes(qname: string, attrs: AttributeDraft[]): void {
  const cls = findClass(qname);
  if (!cls) return;
  cls.attributes = attrs;
  bump();
}

export function setOperations(qname: string, ops: OperationDraft[]): void {
  const cls = findClass(qname);
  if (!cls) return;
  cls.operations = ops;
  bump();
}

export function setBases(qname: string, bases: string[]): void {
  const cls = findClass(qname);
  if (!cls) return;
  cls.bases = bases;
  bump();
}

// ---------- association mutators ----------

export function defaultAssociation(source: string, target: string): AssociationDraft {
  return {
    source,
    target,
    name: null,
    source_multiplicity: null,
    target_multiplicity: null,
    source_role: null,
    target_role: null,
    status: "unchanged",
  };
}

export function addAssociation(a: AssociationDraft): void {
  editorState.project.associations.push(a);
  bump();
}

export function updateAssociation(index: number, next: AssociationDraft): void {
  if (index < 0 || index >= editorState.project.associations.length) return;
  editorState.project.associations[index] = next;
  bump();
}

export function removeAssociation(index: number): void {
  editorState.project.associations.splice(index, 1);
  bump();
}
