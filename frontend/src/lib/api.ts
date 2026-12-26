/** Every language the backend parses (`SUPPORTED_LANGUAGES` in core/model.py). */
export type Lang =
  | "python"
  | "csharp"
  | "typescript"
  | "svelte"
  | "odin"
  | "lua"
  | "julia";

export const LANG_LABELS: Record<Lang, string> = {
  python: "Python",
  csharp: "C#",
  typescript: "TypeScript",
  svelte: "Svelte 5",
  odin: "Odin",
  lua: "Lua",
  julia: "Julia",
};

export interface ProjectInfo {
  id: string;
  path: string;
  lang: Lang;
  /** The name of the codebase. Then `path` is the folder that holds `.cdec/`. */
  codebase: string;
}

export interface XmiInfo {
  id: string;
  project_id: string;
}

export interface ProposalInfo {
  /** xmi id of the annotated proposal diff. */
  id: string;
  project_id: string;
  /** Bumped on every push — the viewer polls and refreshes when it grows. */
  seq: number;
  /** Qualified class names the pusher asked the viewer to pre-filter to. */
  focus: string[];
}

/** A part of the source code (`ShownExtract` in web/extracts.py). */
export interface ReviewExtract {
  /** The function or the class, or "" for lines of a file. */
  symbol: string;
  /** Relative to the project folder. */
  file: string;
  /** "code", git:<ref> for an older text, or "plan" for code that does not exist yet. */
  at: string;
  /** The number of the first line. */
  start: number;
  /** Each line, as parts of [kind, text, mark]. The mark is -1 for plain text. */
  rows: [string, string, number][][];
  /** [mark, index of the extract that it points to] */
  links: [number, number][];
  /** The colour of each mark, and of the title (-1: none). */
  tints: number[];
  tint: number;
}

/** An earlier decision: a saved walkthrough, or an entry of the decision log. */
export interface Seen {
  /** The id of a walkthrough, or history:<id>. "" when the file is gone. */
  ref: string;
  step: number;
  title: string;
  created: string;
  note: string;
}

/** A saved walkthrough (`WalkthroughInfo` in web/saved.py). */
export interface SavedWalkthrough {
  id: string;
  title: string;
  created: string;
  author: string;
  commit: string;
  steps: number;
  file: string;
  replaced_by: Seen | null;
}

/** One part of the story and its diagram (`ShownStep` in web/review.py). */
export interface ReviewStep {
  diagram: "class" | "package" | "activity" | "sequence" | "spine" | "components" | "architecture" | "code";
  title: string;
  note: string;
  /** Model references, for the first four kinds. */
  model: string;
  against: string | null;
  target: string;
  /** components: who calls and writes whom, or who holds and uses whom. */
  lines?: "effects" | "structure" | null;
  focus: string[];
  /** The elements that the note is about, by name. */
  highlight: string[];
  /** The same elements as CSS selectors, and the colour of each one. */
  marks: string[];
  tints: number[];
  /** The colour of each name in backticks that the page marks. */
  refs: Record<string, number>;
  /** The same classes or packages, as node ids. */
  nodes: string[];
  /** The extracts of the source code. */
  code: ReviewExtract[];
  /** The order of the step: a text, or the index of an extract. */
  body: (string | number)[];
  /** The earlier decisions that the note builds on. */
  seen: Seen[];
  /** The full diagram, as an index of the drawings, or why it cannot show. */
  drawing: number | null;
  fault: string;
}

export type Decision = "accepted" | "dismissed";

/** One of the last reviews (`PastReview` in web/review.py). `api.walkthrough` opens it,
 *  with the id `review:<id>`. */
export interface PastReview {
  id: string;
  title: string;
  shown: string;
  /** "" when the user sent no answer. */
  answered: string;
  steps: number;
  comments: number;
  decisions: Record<string, Decision>;
}

export interface ReviewComment {
  id: number;
  /** 0: the whole walkthrough. */
  step: number;
  step_title: string;
  /** Qualified names of the classes that were selected, and lines of the code. */
  about: string[];
  text: string;
  created: string;
  /** The agent has it. */
  read: boolean;
}

export interface Review {
  title: string;
  steps: ReviewStep[];
  /** One more on each push. */
  seq: number;
  /** The step that the push shows, from 1. 0: the step the user is on. */
  step: number;
  comments: ReviewComment[];
  /** The user is done with this round. */
  sent: boolean;
  /** What the user decided on the plans of the steps: proposal:<name> -> the decision. */
  decisions: Record<string, Decision>;
  /** The time of the last answer. */
  answered: string;
  /** The walkthrough whose decision this one changes. */
  replaces: Seen | null;
  /** The id of the file that holds this review. `is_saved`: with no change since. */
  saved: string;
  is_saved: boolean;
  /** A saved walkthrough: the panel only reads then. `differs` names the files
   *  that have other code in the commit. One of the last reviews has no commit. */
  record: {
    id: string;
    created: string;
    author: string;
    commit: string;
    differs: string[];
    /** The models that the steps name, with a name for a person. */
    models: Record<string, string>;
    replaced_by: Seen | null;
  } | null;
}

/** A behaviour diagram of a step. */
export interface BehaviourDrawing {
  svg: string;
  compare: CompareView | null;
}
export type Drawing = ClassGraph | PackageGraph | ActivityGraph | SequenceGraph | BehaviourDrawing;

/** A saved walkthrough (`Document` in web/saved.py): the text and the code of
 *  that time, and the full diagrams of the models that its steps name. */
export interface WalkthroughDocument extends Review {
  record: NonNullable<Review["record"]>;
  drawings: Drawing[];
}

/** What a model is and where it comes from (`ModelInfo` in core/model.py). */
export interface ModelInfo {
  kind: "snapshot" | "design";
  id: string;
  title: string;
  created: string;
  author: string;
  commit: string;
  branch: string;
  dirty: boolean;
  /** The parsed folder, relative to the git repository. */
  source: string;
  /** Why the change is wanted (a design). */
  rationale: string;
  /** The model that a design starts from: a shallow copy. */
  based_on: ModelInfo | null;
  /** Why, per element: qualified name -> reason. */
  notes: Record<string, string>;
}

export interface DiagramListing {
  info: ModelInfo | null;
  /** One line: what the model is, from the server. */
  summary: string;
  /** One line: the model that a design starts from. Empty for a snapshot. */
  based_on: string;
  classes: boolean;
  packages: boolean;
  activities: string[];
  sequences: string[];
}

export interface GitInfo {
  is_git: boolean;
  branch: string | null;
  head_sha: string | null;
  head_short: string | null;
  head_subject: string | null;
  parent_sha: string | null;
  parent_short: string | null;
  parent_subject: string | null;
  is_dirty: boolean | null;
  /** Absolute path of the git working tree root, or null when is_git=false. */
  repo_root: string | null;
  /** Project path relative to repo_root. Empty string when the project IS the repo root. */
  subpath: string | null;
}

export type DiffStatus = "unchanged" | "added" | "removed" | "changed";
export type Visibility = "public" | "protected" | "private" | "package";
export type ClassKind =
  | "class"
  | "interface"
  | "abstract"
  | "enum"
  | "struct"
  | "record"
  | "static";

export interface ClassGraphAttribute {
  name: string;
  type: string;
  visibility: Visibility;
  isStatic: boolean;
  status: DiffStatus;
  signature: string;
  description: string | null;
}

export interface ClassGraphRule {
  name: string;
  args: string[];
  kwargs: Record<string, string>;
  /** Where the trait is declared: `code`, `rules.yaml#traits[i]` or
   *  `rule:<id>`. Absent in payloads from before traits had origins. */
  origins?: string[];
  source?: "code" | "yaml" | "both";
  /** Declared twice with different options: cdec will not choose. */
  conflict?: boolean;
}

/** Two or more declarations of one trait that disagree. */
export interface TraitConflict {
  /** The class or method (`<class>.<method>`) that declares it. */
  element: string;
  tag: string;
  declarations: { origin: string; text: string; file: string; line: number }[];
  choices: string[];
}

export interface ClassGraphOperation {
  name: string;
  signature: string;
  returnType: string;
  visibility: Visibility;
  isStatic: boolean;
  isAbstract: boolean;
  status: DiffStatus;
  description: string | null;
  rules: ClassGraphRule[];
}

export interface ClassGraphNode {
  id: string;
  qualifiedName: string;
  name: string;
  kind: ClassKind | "external";
  /** True for synthetic placeholder nodes representing an external/framework
   *  supertype (e.g. MonoBehaviour) that isn't defined in the project. */
  external?: boolean;
  /** The members that a step of a review does not show (`focused`). */
  hidden?: number;
  package: string;
  status: DiffStatus;
  description: string | null;
  /** The reason of a design for this class (`ModelInfo.notes`). */
  note?: string | null;
  attributes: ClassGraphAttribute[];
  operations: ClassGraphOperation[];
  rules: ClassGraphRule[];
  /** The trait conflicts of the class and its methods. */
  conflicts?: TraitConflict[];
  location: { file: string; startLine: number; endLine: number } | null;
}

/** A member of the source class that produces an edge — used to highlight where
 *  a reference originates (a field, a method, or the inheritance base). */
export interface ClassGraphEdgeMember {
  kind: "attribute" | "operation" | "inheritance";
  signature: string;
}

export interface ClassGraphEdge {
  id: string;
  source: string;
  target: string;
  kind: "inheritance" | "association";
  multiplicity: string;
  status: DiffStatus;
  /** An association: true when a field holds the target (solid line), false when only
   *  methods use it (a dependency, dashed line). Absent on older payloads. */
  holds?: boolean;
  /** Source-class members that contribute this edge. Absent on older payloads. */
  members?: ClassGraphEdgeMember[];
}

export interface LayerDependencies {
  allow: Record<string, string[]>;
  source: string | null;
}

export interface ClassGraph {
  nodes: ClassGraphNode[];
  edges: ClassGraphEdge[];
  meta: { count: number; sourceLanguage: string };
}

export interface ChangeMember {
  kind: "attribute" | "operation";
  signature: string;
  status: "added" | "removed";
}

export interface Change {
  classId: string;
  classQname: string;
  kind: "added" | "removed" | "changed";
  summary: string;
  members: ChangeMember[];
}

export interface PackageGraphNode {
  id: string;
  kind: "package";
  name: string;
  qualifiedName: string;
  /** Parent package qualified-name (empty for roots). */
  parentQname: string;
  status: DiffStatus;
  description: string | null;
  /** Recursive count of classes in this package + all sub-packages. */
  classCount: number;
}

export interface PackageGraphEdge {
  id: string;
  source: string;
  target: string;
  kind: "dependency";
  multiplicity: string;
  status: DiffStatus;
}

export interface PackageGraph {
  nodes: PackageGraphNode[];
  edges: PackageGraphEdge[];
  meta: { count: number; edgeCount: number };
}

export type ActivityNodeKind =
  | "initial"
  | "final"
  | "action"
  | "decision"
  | "merge"
  | "fork"
  | "join";

export interface ActivityGraphNode {
  id: string;
  kind: ActivityNodeKind;
  label: string;
  status: DiffStatus;
}

export interface ActivityGraphEdge {
  id: string;
  source: string;
  target: string;
  guard: string;
  status: DiffStatus;
}

export interface ActivityGraph {
  nodes: ActivityGraphNode[];
  edges: ActivityGraphEdge[];
  meta: { count: number; name: string; granularity: string };
}

export interface SequenceLifeline {
  id: string;
  name: string;
  represents: string;
  column: number;
  status: DiffStatus;
  /** The traits of the class the lifeline stands for. */
  traits?: ClassGraphRule[];
}

export interface SequenceMessage {
  id: string;
  sender: string;
  receiver: string;
  label: string;
  isReturn: boolean;
  /** Optional guard condition (e.g. "result == 'ok'") from the surrounding
   * if-branch; the frontend prefixes the message label with `[guard]`. */
  guard: string;
  row: number;
  status: DiffStatus;
}

export interface SequenceFragment {
  id: string;
  kind: "alt" | "opt" | "loop";
  label: string;
  startRow: number;
  endRow: number;
  status: DiffStatus;
}

export interface SequenceGraph {
  lifelines: SequenceLifeline[];
  messages: SequenceMessage[];
  fragments: SequenceFragment[];
  meta: {
    name: string;
    lifelineCount: number;
    messageCount: number;
    fragmentCount: number;
  };
}

export interface DiagramChangeMember {
  kind: "node" | "edge" | "lifeline" | "message";
  signature: string;
  status: "added" | "removed";
  nodeId?: string;
  messageRow?: number;
}

export interface DiagramChange {
  diagramKind: "activity" | "sequence";
  diagramName: string;
  diagramId: string;
  kind: "added" | "removed" | "changed";
  summary: string;
  members: DiagramChangeMember[];
}

// ---------- Editor draft model (mirrors the Python dataclasses) ----------
// snake_case on the wire so the backend converters are dumb asdict/from_dict
// calls; UI code converts via the helpers in lib/editor/model.ts.

export interface ParameterDraft {
  name: string;
  type: string;
  default: string | null;
}

export interface AttributeDraft {
  name: string;
  type: string;
  visibility: Visibility;
  is_static: boolean;
  is_readonly: boolean;
  default: string | null;
  description: string | null;
  status: DiffStatus;
}

export interface OperationDraft {
  name: string;
  parameters: ParameterDraft[];
  return_type: string;
  visibility: Visibility;
  is_static: boolean;
  is_abstract: boolean;
  description: string | null;
  status: DiffStatus;
}

export interface ClassDraft {
  name: string;
  qualified_name: string;
  kind: ClassKind;
  attributes: AttributeDraft[];
  operations: OperationDraft[];
  bases: string[];
  /** Raw type-name strings referenced in method bodies (parser-derived). */
  dependencies?: string[];
  /** Declaration modifiers as source text, e.g. `sealed` or `metaclass=ABCMeta` (parser-derived). */
  modifiers?: string[];
  location: { file: string; start_line: number; end_line: number } | null;
  layout: {
    x: number;
    y: number;
    width: number;
    height: number;
    collapsed: boolean;
  } | null;
  description: string | null;
  status: DiffStatus;
  /** The constraint tags of the class. `args` are source text: `'domain'` keeps its quotes. */
  rules?: { name: string; args: string[]; kwargs: Record<string, string> }[];
}

export interface PackageDraft {
  name: string;
  qualified_name: string;
  classes: ClassDraft[];
  sub_packages: PackageDraft[];
  layout: ClassDraft["layout"];
  description: string | null;
  status: DiffStatus;
}

export interface AssociationDraft {
  source: string;
  target: string;
  name: string | null;
  source_multiplicity: string | null;
  target_multiplicity: string | null;
  source_role: string | null;
  target_role: string | null;
  status: DiffStatus;
}

export interface ProjectDraft {
  source_language: "python" | "csharp" | "typescript" | "svelte";
  packages: PackageDraft[];
  /** Activities/sequences are preserved on round-trip but the editor doesn't
   *  expose UI for editing them; we just keep them as opaque blobs. */
  activities: unknown[];
  sequences: unknown[];
  associations: AssociationDraft[];
  root_path: string;
  info?: ModelInfo | null;
}

export interface ServerViewListing {
  name: string;
  filename: string;
  /** How many behaviour diagrams the view keeps. */
  diagrams?: number;
}

export interface ServerView {
  schema: "code-constraints/view@2";
  name: string;
  /** Qualified class names to show; everything not listed is hidden. */
  visible: string[];
  /** Optional canvas positions keyed by qualified class name. */
  positions?: Record<string, { x: number; y: number }>;
  /** Behaviour diagrams of the view, each with the snapshot that it names (kept as is). */
  diagrams?: unknown[];
}

// ---------- workspace: recent paths and auto-saved views (.cdec_cache) ----------

/** The canvas state a workspace view holds. The server stores it as it is. */
export interface WorkspaceViewState {
  /** The diagram the view shows. Its ids below belong to that diagram. */
  diagram: { diagram: string; name?: string } | null;
  /** `null` means "everything visible". */
  visibleClassIds: string[] | null;
  nodePositions: Record<string, { x: number; y: number }>;
  /** The view of the class diagram: `Loc.view`. Absent in an older layout. */
  view?: string;
  /** The classes of a saved view were moved, and the view does not have it. */
  moved?: boolean;
  /** Where the classes are in the default view, while another view is open. */
  home?: Record<string, { x: number; y: number }>;
  display: {
    lodEnabled: boolean;
    showAttributes: boolean;
    showOperations: boolean;
    showInheritanceEdges: boolean;
    showReferenceEdges: boolean;
    revealVia: "all" | "inheritance" | "association";
    /** Absent in a view saved before namespaces. */
    namespaceMode?: "hide" | "node" | "area";
    /** Absent in a view saved before the layer grouping. */
    groupBy?: "namespace" | "layer";
    /** Absent in a view saved before the reference line groups. */
    refGroups?: { classIds: string[]; direction: "out" | "in" | "both"; color: string }[];
    refGroupsOnly?: boolean;
  };
}

/** A view without its state. Times are seconds since the epoch. */
export interface WorkspaceViewMeta {
  id: string;
  name: string;
  created: number;
  last_used: number;
}

export interface WorkspaceView extends WorkspaceViewMeta {
  /** `null` for a view that was created and never saved. */
  state: WorkspaceViewState | null;
}

/** A recently opened path with its views, most recently used first. */
export interface RecentPath {
  id: string;
  path: string;
  lang: Lang;
  codebase: string;
  last_used: number;
  /** False when the folder is gone from the disk. */
  exists: boolean;
  views: WorkspaceViewMeta[];
}

/** An Error for a failed response. FastAPI puts the reason in a JSON
 *  `detail` field; show that text rather than the raw JSON body. */
// ---------- behaviour views (the Diagrams page) ----------

/** One function of the behaviour model, for the function list. */
export interface BehaviourFunction {
  qn: string;
  name: string;
  /** The class it belongs to, or "" for a module function. */
  owner: string;
  file: string;
  line: number;
  flavor: string;
  /** The effect signature as one line, e.g. `db: RW (wallets) · bus: E`. */
  effects: string;
  writes: boolean;
  unknown: boolean;
  /** Its traits (code tags and rules.yaml), as the class diagram draws them. */
  traits?: ClassGraphRule[];
}

export interface BehaviourIndex {
  language: string;
  source: string;
  functions: BehaviourFunction[];
  unresolved: number;
  /** `.cdec/traces/` holds trace files. */
  traces: boolean;
  /** `.cdec/architecture.yaml` exists. */
  architecture: boolean;
  /** The functions tagged `@spine`: watched, listed first. */
  spines: BehaviourSpine[];
}

/** A function tagged `@spine` (C# `[Spine]`). `lock`: the state of its shape
 *  when it is locked; "unchecked" when rules.yaml has no `spine-lock` rule. */
export interface BehaviourSpine {
  qn: string;
  name: string;
  owner: string;
  file: string;
  line: number;
  allow: string[];
  forbid: string[];
  locked: boolean;
  lock: "" | "recorded" | "changed" | "unrecorded" | "unchecked";
}

export type DiagramKind = "spine" | "components" | "architecture";

export type DiagramDiffStatus = "same" | "added" | "removed" | "changed";

export interface DiffStep {
  status: DiagramDiffStatus;
  old?: { id: string; kind: string; label: string; effects: string[] };
  new?: { id: string; kind: string; label: string; effects: string[] };
  effectsAdded?: string[];
  effectsRemoved?: string[];
}

export interface DiffSets {
  added: string[];
  removed: string[];
}

/** What changed from an older version of a diagram to now. */
export interface DiagramDiff {
  kind: DiagramKind;
  summary: string;
  same: boolean;
  existed: { old: boolean; new: boolean };
  // spine
  steps?: DiffStep[];
  lanes?: DiffSets;
  hazards?: DiffSets;
  signature?: DiffSets;
  // components
  components?: DiffSets;
  edges?: { status: DiagramDiffStatus; from: string; to: string; kinds: string[]; kindsAdded?: string[]; kindsRemoved?: string[] }[];
  // architecture
  containers?: DiffSets;
  relations?: {
    status: DiagramDiffStatus;
    from: string;
    to: string;
    via: string;
    kinds: string[];
    kindsAdded?: string[];
    kindsRemoved?: string[];
  }[];
}

export interface CompareView {
  against: string;
  label: string;
  diff: DiagramDiff;
  /** The older document and its drawing; null when the diagram did not exist then. */
  old: { doc: unknown; svg: string } | null;
}

export interface ViewDiagram {
  kind: DiagramKind;
  target: string;
  title: string;
  /** From the snapshot that the view names (`snapshot`); `missing` when it is gone. */
  recorded: { snapshot?: string; missing?: boolean; at?: string; commit?: string; branch?: string; dirty?: boolean };
}

export interface ViewSummary {
  filename: string;
  name: string;
  classes: number;
  diagrams: ViewDiagram[];
}

export interface BehaviourVersions {
  snapshots: { id: string; name: string; created: string; commit: string; diagrams: boolean }[];
  views: ViewSummary[];
  commits: { ref: string; summary: string; date: string }[];
}

export type Provenance = "static" | "observed" | "annotated" | "overlay";

export interface EsdEffect {
  kind: string;
  lane: string;
  target?: string;
  provenance: Provenance;
  predicted?: boolean;
}

export interface EsdMessage {
  kind: string;
  lane: string;
  label: string;
  provenance: Provenance;
  via?: string;
}

export interface EsdStep {
  id: string;
  kind: string;
  label: string;
  loc: { file: string; line: number };
  effects: EsdEffect[];
  messages: EsdMessage[];
  callee?: { symbol: string; provenance?: Provenance; known?: boolean };
  resumeCondition?: string;
  observed?: { count: number };
}

export interface EsdHazard {
  id: string;
  kind: string;
  severity: string;
  message: string;
  evidence: Provenance;
  from?: string;
  to?: string;
  lane?: string;
  fix?: string;
}

export interface EsdLane {
  id: string;
  label: string;
  kind: string;
  provenance: Provenance;
  type?: { display: string; symbol?: string };
}

export interface EsdDoc {
  focal: {
    name: string;
    signature: string;
    multiplicity: string;
    loc: { file: string; line: number };
    owner?: { display: string; symbol?: string };
  };
  lanes: EsdLane[];
  steps: EsdStep[];
  hazards: EsdHazard[];
  effectSignature: Record<string, EsdEffect[]>;
  observed?: { invocations: number; spans: number };
  disagreements?: { category: string; severity: string; detail: string; message: string }[];
}

export interface EsdView {
  doc: EsdDoc;
  svg: string;
  text: string;
  /** The traces matched this function. */
  observed: boolean;
}

export interface ComponentEdge {
  from: string;
  to: string;
  kinds: string[];
  crossContext: boolean;
  overlay?: string;
  evidence: { function: string; file: string; line: number; kind: string; text: string }[];
}

export interface ComponentsView {
  doc: {
    scope: string;
    components: { id: string; kind: string; context?: string; label?: string; traits?: ClassGraphRule[] }[];
    edges: ComponentEdge[];
  };
  svg: string;
}

export interface ArchRelation {
  from: string;
  to: string;
  via?: string;
  style: string;
  kinds: string[];
  declared: boolean;
  derived: boolean;
  observed?: boolean;
  hazards?: string[];
  evidence: {
    container: string;
    esd: string;
    file: string;
    line: number;
    provenance: string;
    /** The traits of the function the evidence comes from. */
    traits?: ClassGraphRule[];
  }[];
}

export interface ArchitectureView {
  doc: {
    containers: {
      id: string;
      label: string;
      kind: string;
      technology?: string;
      multiplicity?: string;
      path?: string;
      language?: string;
    }[];
    relations: ArchRelation[];
    unresolved: {
      container: string;
      esd: string;
      kind: string;
      lane: string;
      file: string;
      line: number;
      reason: string;
    }[];
    skipped: Record<string, string>;
  };
  svg: string;
  declared: boolean;
  traces: boolean;
  findings: { category: string; element: string; detail: string; message: string }[];
  /** With `focus`: the container whose folder holds the file. */
  focus: string;
}

async function httpError(res: Response): Promise<Error> {
  const body = await res.text();
  let detail: unknown = body;
  try {
    detail = (JSON.parse(body) as { detail?: unknown }).detail ?? body;
  } catch {
    // Not JSON: keep the body as it is.
  }
  const text = typeof detail === "string" ? detail : JSON.stringify(detail);
  return new Error(text || `${res.status} ${res.statusText}`);
}

async function jsonFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    throw await httpError(res);
  }
  return res.json() as Promise<T>;
}

async function voidFetch(url: string, init?: RequestInit): Promise<void> {
  const res = await fetch(url, init);
  if (!res.ok) {
    throw await httpError(res);
  }
}

// ---------- the journey: set up, rules, history ----------

/** The options of one `cdec check` run. `subject` and `baseline` are model
 *  references; the code against the reference is the run of the CLI. */
export interface CheckOptions {
  subject: string;
  baseline: string;
  fail_on: "error" | "warning" | "none";
  rules_files: string[];
  bypass_locks: boolean;
  bypass_reason: string;
}

/** One violation, as `cdec check --format json` prints it. */
export interface CheckViolation {
  key: string;
  rule_id: string;
  engine: string;
  severity: "error" | "warning";
  qualified_name: string;
  message: string;
  waivable: boolean;
  rule?: string;
  signature?: string;
  location?: { file: string; start_line: number; end_line: number };
}

/** The JSON report of `cdec check`. */
export interface CheckReport {
  violations: CheckViolation[];
  suppressed: CheckViolation[];
  bypassed: CheckViolation[];
  skipped: { rule_id: string; reason: string }[];
  summary: {
    errors: number;
    warnings: number;
    suppressed: number;
    skipped: number;
    bypassed: boolean;
    bypass_reason: string;
  };
}

export interface CheckResult {
  passed: boolean;
  exit_code: 0 | 1;
  fail_on: CheckOptions["fail_on"];
  report: CheckReport;
  /** The text that `cdec check` prints. */
  human: string;
  /** The command line of the run. Empty when the CLI has no such run. */
  command: string;
  cwd: string;
  /** True when an issue of this run can be accepted. */
  acceptable: boolean;
  rules: { id: string; type: string; severity: string }[];
  rule_files: string[];
  duration_ms: number;
  finished: string;
}

/** One codebase of a project, and how to open it. */
export interface CodebaseInfo {
  /** Empty for a project with no `project.yaml`: it has one codebase. */
  name: string;
  path: string;
  /** Empty when its rules.yaml has a fault (`error`). */
  lang: Lang | "";
  folders: string[];
  error: string;
}

/** The project that holds a folder. With no folder asked for: the one that
 *  `cdec ui` ran in. */
export interface StartInfo {
  cwd: string;
  /** The folder that holds `.cdec/`, or the folder that was asked for. */
  root: string;
  /** The language that the files show, when there is no project. */
  lang: Lang | null;
  /** True when the folder is in a cdec project. */
  configured: boolean;
  codebases: CodebaseInfo[];
  /** A fault in `.cdec/project.yaml`. */
  error: string;
}

/** `cdec init` and `cdec codebase add`. */
export interface NewCodebase {
  root: string;
  name: string;
  lang: Lang;
  sources: string[];
  /** Empty: the server decides from the code. */
  journey: Journey | "";
  /** The name for the codebase of a project that has no `project.yaml`. */
  first: string;
}

export interface FolderListing {
  path: string;
  parent: string | null;
  /** The drives, and the home folder. */
  roots: string[];
  folders: { name: string; path: string; project: boolean }[];
}

/** A model that a page can show, check or compare. `ref` names it: `code`,
 *  `reference`, `history:<id>`, `snapshot:<id>`, `proposal:<name>`, `file:<path in .cdec>`,
 *  `git:<ref>` or `upload:<token>`. The client adds `view:<file>` for a saved
 *  view, so the lists of assets show it with the models. */
export interface ModelChoice {
  ref: string;
  label: string;
  kind: "code" | "reference" | "proposal" | "history" | "snapshot" | "file" | "git" | "view";
  /** `target`: where the code goes. `snapshot`: where the code came from. */
  role: "target" | "snapshot" | "";
  /** The reason of a design, or the note of a timeline step. */
  detail: string;
  /** ISO time. Empty when it is not known. */
  created: string;
  classes: number | null;
  path: string;
  /** A proposal that waits for a review. */
  pending: boolean;
  /** The model that a proposal is compared with, as a model reference. */
  against: string;
  /** The classes that a proposal shows first. */
  focus: string[];
  /** `accepted` or `dismissed`, after the review. */
  decision: string;
  /** Why the file cannot be read. */
  error: string;
}

/** A proposal that waits. `modified` changes when the file changes. */
export interface PendingProposal {
  ref: string;
  modified: string;
}

/** The folder of one step. `source` is the default of every step. */
export interface ScopeRow {
  step: "source" | "diagrams" | "snapshots" | "proposals" | "check";
  folders: string[];
  /** False: the step reads the default folders. */
  own: boolean;
}

/** One model of the code in the snapshot collection (`.cdec/snapshots/`).
 *  Two snapshots with the same `fingerprint` have the same model. */
export interface SnapshotInfo {
  id: string;
  name: string;
  fingerprint: string;
  /** ISO time, UTC. */
  created: string;
  author: string;
  /** Empty outside git, or on a detached HEAD. */
  branch: string;
  commit: string;
  /** The parsed folder had uncommitted changes. */
  dirty: boolean;
  source: string;
  classes: number;
  packages: number;
  /** The start of the Timeline. One snapshot at most has it. */
  epoch: boolean;
  /** The rules in force then. null: the snapshot did not record them. */
  rules: { id: string; type: string; severity: string }[] | null;
  /** The approved lock digests then, by target. null: not recorded. */
  locks: Record<string, string> | null;
  language: Lang | "";
  /** Why the snapshot is not about the code that the codebase reads now: another
   *  language, or other folders. Empty when it is. */
  outdated: string;
}

/** The diagrams that one model has (`ModelViews` in web/app.py). */
export interface ModelViews {
  ref: string;
  classes: number;
  packages: boolean;
  activities: string[];
  sequences: string[];
  spines: { target: string; title: string }[];
  /** The spine of every other function can be drawn too. */
  functions: boolean;
  components: boolean;
  architecture: boolean;
  /** Why a diagram is not there. */
  note: string;
}

/** A plan on the Timeline: a proposal that starts from one snapshot and can
 *  end in a later one. `name` is the proposal file, `ref` its model reference. */
export interface TimelinePlan extends ModelChoice {
  name: string;
  /** The snapshot that the plan starts from. Empty: the newest one before it. */
  base: string;
  /** The snapshot where the code reached the plan. Empty: not reached. */
  merged: string;
  /** The rule `locked-plan` holds the code to this plan. */
  locked: boolean;
  /** The plan that this plan revises. Empty for a first plan. */
  parent: string;
}

/** The snapshots (oldest first) and the plans of a project. */
export interface TimelineInfo {
  snapshots: SnapshotInfo[];
  plans: TimelinePlan[];
  /** The project has a rules.yaml. A lock needs one. */
  configured: boolean;
  rules_editable: boolean;
  /** The Stop hook of the coding agent runs `cdec check`. */
  hook: boolean;
  hook_file: string;
  /** The git commit of the project now. "" outside git. */
  head: string;
  /** The newest snapshot does not have `head`. Until then it is the code of today. */
  new_commit: boolean;
  /** The rules or the locks changed after the newest snapshot. */
  new_rules: boolean;
}

/** One recorded decision in `.cdec/history/`. `start` is where the journey
 *  began, `goal` is a target model, `checkpoint` is the code at one moment,
 *  `rules` is a rule that the web app changed. */
export interface HistoryEntry {
  id: string;
  kind: "start" | "goal" | "checkpoint" | "rules";
  title: string;
  note: string;
  /** ISO time, UTC. */
  created: string;
  author: string;
  commit: string;
  /** True when this model became `.cdec/reference.xmi`. */
  reference: boolean;
  /** classes, packages, exceptions, locks. */
  stats: Record<string, number>;
  rules: { id: string; type: string; severity: string }[];
  /** A checkpoint that was recorded while a goal was open: the id of the goal. */
  goal: string;
  /** to_build, to_change, unplanned: class-level differences from the goal. */
  distance: Record<string, number>;
}

export type Journey = "greenfield" | "brownfield";

/** What the guide reads to find the next step. */
export type Backend = "python" | "odin";

export interface JourneyStatus {
  configured: boolean;
  config_dir: string;
  /** The folder that holds `.cdec/`, or the folder that gets it. */
  root: string;
  language: string | null;
  source: string | null;
  scopes: ScopeRow[];
  /** The folders that the Diagrams page reads now. */
  diagrams_folders: string[];
  journey: Journey | "";
  reference: boolean;
  /** Rules that are on. */
  rules: number;
  /** False when the rules are in `.cdec/rules/`: the tool does not write there. */
  rules_editable: boolean;
  exceptions: number;
  locks: number;
  history: number;
  goals: number;
  checkpoints: number;
  /** The goal that is open now. */
  goal: HistoryEntry | null;
  /** The types of the rules that are on, for example `tag-conformance`. */
  rule_types: string[];
  /** The shim file of the language ("" when the language has no tags). */
  shim: string;
  shim_present: boolean;
  /** Old per-concern files that the migration folds into rules.yaml. */
  legacy: string[];
  /** The analysis backend: `backend:` in rules.yaml (`cdec set --backend`). */
  backend: Backend;
  /** The backends that can run on this machine. */
  backends: Backend[];
  /** True when $CDEC_BACKEND overrides the file. */
  backend_from_env: boolean;
  error: string;
}

/** A rule entry of rules.yaml: `id`, `type`, `severity`, and the options. */
export type RuleEntry = Record<string, unknown>;

/** A rule on its way to the server: the mapping of the form, or YAML text. */
export type RuleDraft = { entry: RuleEntry } | { yaml: string };

/** An accepted issue in the `exceptions:` list. */
export interface AcceptedIssue {
  key: string;
  rule: string;
  qualified_name: string;
  detail: string;
  reason: string;
  added: string;
  added_by: string;
  /** The rule ran and did not report the issue: the exception covers nothing. */
  stale: boolean;
}

export interface LockRow {
  target: string;
  kind: string;
  file: string;
  line: number;
  reason: string;
  /** `ok`, `new` (a tag with no digest yet), or what is wrong: `changed`,
   *  `missing`, `removed`, `unlocked`, `algo-mismatch`. */
  state: string;
  message: string;
  locked_at: string;
  locked_by: string;
}

export interface LocksOverview {
  /** The id of the `implementation-locks` rule, or "" when none is on. */
  rule: string;
  supported: boolean;
  reason?: string;
  targets: LockRow[];
}

export interface TagSpec {
  id: string;
  summary: string;
  targets: string[];
  params: string[];
  /** The rule type that makes the tag binding. */
  enforced_by: string;
}

export interface RuleStarter {
  type: string;
  group: string;
  title: string;
  summary: string;
  /** The rule compares the code with `.cdec/reference.xmi`. */
  needs_reference: boolean;
  yaml: string;
  entry: RuleEntry;
}

export interface RuleGallery {
  groups: { id: string; title: string; summary: string }[];
  starters: RuleStarter[];
}

/** One issue of `cdec check`. `key` is the key that the CLI prints. */
export interface Issue {
  key: string;
  rule_id: string;
  qualified_name: string;
  message: string;
  severity: string;
  file: string;
  line: number;
  /** False for a lock violation: it cannot become an exception. */
  waivable: boolean;
  /** True when an exception covers the issue. */
  waived: boolean;
  waiver_reason: string;
}

export interface RuleRow {
  id: string;
  type: string;
  severity: "error" | "warning" | "off";
  open: number;
  accepted: number;
  /** Why the rule did not run, or "". */
  skipped: string;
  yaml: string;
  entry: RuleEntry;
}

export interface RulesOverview {
  rules_file: string;
  editable: boolean;
  /** True for the code against the reference: the run that `cdec check` does,
   *  and the one whose issues can be accepted. */
  default_inputs: boolean;
  rules: RuleRow[];
  issues: Issue[];
  exceptions: AcceptedIssue[];
}

export interface RulePreview {
  open: number;
  accepted: number;
  skipped: string;
  issues: Issue[];
}

function postJson<T>(url: string, body: unknown, method = "POST"): Promise<T> {
  return jsonFetch(url, {
    method,
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
}

export const api = {
  journey(projectId: string): Promise<JourneyStatus> {
    return jsonFetch(`/api/projects/${projectId}/journey`);
  },
  addCodebase(body: NewCodebase): Promise<ProjectInfo> {
    return postJson("/api/codebases", body);
  },
  /** Set the folders of one step. No folder: the step reads the default. */
  setScope(projectId: string, step: string, folders: string[]): Promise<JourneyStatus> {
    return postJson(`/api/projects/${projectId}/scope`, { step, folders }, "PUT");
  },
  /** `cdec set --backend`: the engine that parses and analyzes the code. */
  /** The language of the codebase, and the one that its files show. */
  language(projectId: string): Promise<{ lang: Lang; detected: Lang | null }> {
    return jsonFetch(`/api/projects/${projectId}/language`);
  },
  /** Write `language:`. The answer is the project to open now: it has another id. */
  setLanguage(projectId: string, lang: Lang): Promise<ProjectInfo> {
    return postJson(`/api/projects/${projectId}/language`, { lang }, "PUT");
  },
  setBackend(projectId: string, backend: Backend): Promise<JourneyStatus> {
    return postJson(`/api/projects/${projectId}/backend`, { backend }, "PUT");
  },
  /** The proposals that wait for a review. Reads the folder only. */
  pendingProposals(projectId: string): Promise<PendingProposal[]> {
    return jsonFetch(`/api/projects/${projectId}/proposals`);
  },
  /** `accepted` makes the proposal the goal. Both decisions end the wait. */
  reviewProposal(
    projectId: string,
    name: string,
    decision: "accepted" | "dismissed",
    title = "",
    note = "",
  ): Promise<void> {
    return voidFetch(`/api/projects/${projectId}/proposals/${encodeURIComponent(name)}/review`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ decision, title, note }),
    });
  },
  ruleGallery(): Promise<RuleGallery> {
    return jsonFetch("/api/rule-starters");
  },
  /** Run the check and group the issues by rule. `subject` is the model
   *  that the rules read, `baseline` the model that the diff rules compare
   *  with. Both are model references. */
  rules(projectId: string, subject = "code", baseline = "reference"): Promise<RulesOverview> {
    const q = new URLSearchParams({ subject, baseline });
    return jsonFetch(`/api/projects/${projectId}/rules?${q}`);
  },
  start(path = ""): Promise<StartInfo> {
    return jsonFetch(`/api/start?path=${encodeURIComponent(path)}`);
  },
  folders(path = ""): Promise<FolderListing> {
    return jsonFetch(`/api/fs?path=${encodeURIComponent(path)}`);
  },
  models(projectId: string): Promise<ModelChoice[]> {
    return jsonFetch(`/api/projects/${projectId}/models`);
  },
  /** One model as a diagram, with the diff colours of the change from
   *  `against` when that is given. */
  showModel(projectId: string, show: string, against = ""): Promise<XmiInfo> {
    return postJson(`/api/projects/${projectId}/models/show`, { show, against });
  },
  /** Add a model file (.xmi or .json) to the models of the project. */
  modelViews(projectId: string, ref: string): Promise<ModelViews> {
    return jsonFetch(`/api/projects/${projectId}/models/views?${new URLSearchParams({ ref })}`);
  },
  uploadModel(projectId: string, file: File): Promise<ModelChoice> {
    const fd = new FormData();
    fd.append("model", file);
    return jsonFetch(`/api/projects/${projectId}/models/upload`, { method: "POST", body: fd });
  },
  /** Open one model file with no project behind it. */
  openModelFile(file: File): Promise<XmiInfo> {
    const fd = new FormData();
    fd.append("model", file);
    return jsonFetch("/api/models/open", { method: "POST", body: fd });
  },
  /** Run one draft rule against the code of today. Writes nothing. */
  previewRule(projectId: string, draft: RuleDraft, replaces = ""): Promise<RulePreview> {
    return postJson(`/api/projects/${projectId}/rules/preview`, { ...draft, replaces });
  },
  addRule(
    projectId: string,
    draft: RuleDraft,
    acceptExisting: boolean,
  ): Promise<{ id: string; accepted: number }> {
    return postJson(`/api/projects/${projectId}/rules`, {
      ...draft,
      accept_existing: acceptExisting,
    });
  },
  /** A rule entry in both forms: the mapping and the YAML text. */
  ruleEntry(draft: RuleDraft): Promise<{ entry: RuleEntry; yaml: string }> {
    return postJson("/api/rule-entry", draft);
  },
  replaceRule(projectId: string, ruleId: string, draft: RuleDraft): Promise<void> {
    return voidFetch(`/api/projects/${projectId}/rules/${encodeURIComponent(ruleId)}/entry`, {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(draft),
    });
  },
  removeRule(projectId: string, ruleId: string): Promise<void> {
    return voidFetch(`/api/projects/${projectId}/rules/${encodeURIComponent(ruleId)}`, {
      method: "DELETE",
    });
  },
  /** Withdraw exceptions: the issues fail the check again. */
  removeExceptions(projectId: string, keys: string[]): Promise<{ removed: number }> {
    return postJson(`/api/projects/${projectId}/exceptions`, { keys }, "DELETE");
  },
  /** Drop the exceptions whose issue does not occur any more. */
  pruneExceptions(projectId: string): Promise<{ removed: number }> {
    return postJson(`/api/projects/${projectId}/exceptions/prune`, {});
  },
  /** The code of today against the reference. Green: the code must still
   *  build it. Red: it is in the code and not in the reference. */
  referenceCompare(projectId: string): Promise<XmiInfo> {
    return postJson(`/api/projects/${projectId}/reference/compare`, {});
  },
  /** The code as it is becomes the reference. An open goal closes. */
  referenceSnapshot(
    projectId: string,
    title: string,
    note: string,
  ): Promise<{ path: string; classes: number; history: string }> {
    return postJson(`/api/projects/${projectId}/reference/snapshot`, { title, note });
  },
  /** `at` is a snapshot (`snapshot:<id>`), here and below. Empty: the code of today. */
  behaviour(projectId: string, at = ""): Promise<BehaviourIndex> {
    return jsonFetch(`/api/projects/${projectId}/behaviour?${new URLSearchParams({ at })}`);
  },
  esd(projectId: string, fn: string, traces = false, at = ""): Promise<EsdView> {
    const q = new URLSearchParams({ fn, traces: String(traces), at });
    return jsonFetch(`/api/projects/${projectId}/behaviour/esd?${q}`);
  },
  components(projectId: string, scope: string, at = ""): Promise<ComponentsView> {
    const q = new URLSearchParams({ scope, at });
    return jsonFetch(`/api/projects/${projectId}/behaviour/components?${q}`);
  },
  architecture(projectId: string, traces = false, focus = "", at = ""): Promise<ArchitectureView> {
    const q = new URLSearchParams({ traces: String(traces), focus, at });
    return jsonFetch(`/api/projects/${projectId}/architecture?${q}`);
  },
  /** A diagram now against an older version: `rev:<ref>`, `snapshot:<id>`, `view:<file>`. */
  compareDiagram(projectId: string, kind: DiagramKind, target: string, against: string): Promise<CompareView> {
    const q = new URLSearchParams({ kind, target, against });
    return jsonFetch(`/api/projects/${projectId}/behaviour/compare?${q}`);
  },
  behaviourVersions(projectId: string): Promise<BehaviourVersions> {
    return jsonFetch(`/api/projects/${projectId}/behaviour/versions`);
  },
  /** Add a diagram to a shared view (created with `name` when missing), recorded as it is now. */
  addDiagramToView(
    projectId: string,
    filename: string,
    body: { kind: DiagramKind; target: string; title?: string; name?: string },
  ): Promise<ViewSummary> {
    return jsonFetch(`/api/projects/${projectId}/views/${encodeURIComponent(filename)}/diagrams`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  },
  removeDiagramFromView(projectId: string, filename: string, kind: DiagramKind, target: string): Promise<ViewSummary> {
    const q = new URLSearchParams({ kind, target });
    return jsonFetch(`/api/projects/${projectId}/views/${encodeURIComponent(filename)}/diagrams?${q}`, {
      method: "DELETE",
    });
  },
  /** Record every diagram of a view again, as the code is now. */
  recordView(projectId: string, filename: string): Promise<ViewSummary> {
    return jsonFetch(`/api/projects/${projectId}/views/${encodeURIComponent(filename)}/record`, { method: "POST" });
  },
  locks(projectId: string): Promise<LocksOverview> {
    return jsonFetch(`/api/projects/${projectId}/locks`);
  },
  /** Without `force`: record the digests of new locks. With `force`: accept
   *  the change of the named elements. */
  updateLocks(projectId: string, force: boolean, targets: string[]): Promise<{ lines: string[] }> {
    return postJson(`/api/projects/${projectId}/locks`, { force, targets });
  },
  tags(lang: string): Promise<{ supported: boolean; tags: TagSpec[] }> {
    return jsonFetch(`/api/tags?lang=${encodeURIComponent(lang)}`);
  },
  /** How to write one tag in one language, with the import that it needs. */
  tagSnippet(
    lang: string,
    tag: string,
    values: Record<string, string>,
  ): Promise<{ tag: string; import: string }> {
    return postJson("/api/tags/snippet", { lang, tag, values });
  },
  copyShims(projectId: string): Promise<{ written: string[] }> {
    return postJson(`/api/projects/${projectId}/shims`, {});
  },
  writeCiScripts(projectId: string): Promise<{ written: string[] }> {
    return postJson(`/api/projects/${projectId}/ci-scripts`, {});
  },
  /** Fold the old config.yaml / baseline.yaml / locks.yaml into rules.yaml. */
  migrate(projectId: string): Promise<JourneyStatus> {
    return postJson(`/api/projects/${projectId}/journey/migrate`, {});
  },
  setRuleSeverity(projectId: string, ruleId: string, severity: string): Promise<void> {
    return voidFetch(`/api/projects/${projectId}/rules/${encodeURIComponent(ruleId)}`, {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ severity }),
    });
  },
  acceptIssues(
    projectId: string,
    keys: string[],
    reason: string,
  ): Promise<{ allowed: number; refused: { key: string; reason: string }[]; unknown: string[] }> {
    return postJson(`/api/projects/${projectId}/exceptions`, { keys, reason });
  },
  snapshots(projectId: string): Promise<SnapshotInfo[]> {
    return jsonFetch(`/api/projects/${projectId}/snapshots`);
  },
  /** Parse the code and keep the model. `created` is false when a snapshot
   *  with the same fingerprint is in the collection already. */
  takeSnapshot(
    projectId: string,
    name = "",
  ): Promise<{ snapshot: SnapshotInfo; created: boolean; converged: string }> {
    return postJson(`/api/projects/${projectId}/snapshots`, { name });
  },
  renameSnapshot(projectId: string, id: string, name: string): Promise<SnapshotInfo> {
    return postJson(`/api/projects/${projectId}/snapshots/${encodeURIComponent(id)}`, { name }, "PATCH");
  },
  deleteSnapshot(projectId: string, id: string): Promise<void> {
    return voidFetch(`/api/projects/${projectId}/snapshots/${encodeURIComponent(id)}`, {
      method: "DELETE",
    });
  },
  /** `.cdec/history/`, oldest first. */
  history(projectId: string): Promise<HistoryEntry[]> {
    return jsonFetch(`/api/projects/${projectId}/history`);
  },
  timeline(projectId: string): Promise<TimelineInfo> {
    return jsonFetch(`/api/projects/${projectId}/timeline`);
  },
  /** Start the Timeline at one snapshot. "" starts it at the oldest. */
  setEpoch(projectId: string, snapshot: string): Promise<TimelineInfo> {
    return postJson(`/api/projects/${projectId}/timeline/epoch`, { snapshot }, "PUT");
  },
  /** Move the start or the end of a plan, or rename it. "" removes an end;
   *  undefined keeps it. */
  changePlan(
    projectId: string,
    name: string,
    change: { base?: string; merged?: string; title?: string },
  ): Promise<TimelineInfo> {
    return postJson(`/api/projects/${projectId}/plan`, { name, ...change }, "PATCH");
  },
  /** Save the model of a plan. No `name` adds a new plan. Returns its name. */
  savePlan(
    projectId: string,
    plan: { name?: string; title?: string; base?: string; model: ProjectDraft },
  ): Promise<{ name: string }> {
    return postJson(`/api/projects/${projectId}/plans`, plan);
  },
  deletePlan(projectId: string, name: string): Promise<TimelineInfo> {
    return jsonFetch(`/api/projects/${projectId}/plan?name=${encodeURIComponent(name)}`, { method: "DELETE" });
  },
  /** Go back to a snapshot: the snapshots after it go. */
  rollback(projectId: string, snapshot: string, reference: boolean): Promise<TimelineInfo> {
    return postJson(`/api/projects/${projectId}/timeline/rollback`, { snapshot, reference });
  },
  /** Delete every snapshot (and on request every plan and the decision log),
   *  then take a snapshot of the code. */
  restartTimeline(projectId: string, options: { plans: boolean; log: boolean }): Promise<TimelineInfo> {
    return postJson(`/api/projects/${projectId}/timeline/restart`, options);
  },
  /** Make the plan the goal, add the rule `locked-plan`, and (with `hook`)
   *  put the Stop hook of the coding agent in place. */
  lockPlan(projectId: string, name: string, hook: boolean): Promise<TimelineInfo> {
    return postJson(`/api/projects/${projectId}/plan/lock`, { name, hook });
  },
  unlockPlan(projectId: string, name: string): Promise<TimelineInfo> {
    return postJson(`/api/projects/${projectId}/plan/unlock`, { name });
  },
  setAgentHook(projectId: string, on: boolean): Promise<TimelineInfo> {
    return postJson(`/api/projects/${projectId}/agent-hook`, { on }, "PUT");
  },
  registerProject(path: string, lang: Lang, codebase = ""): Promise<ProjectInfo> {
    return jsonFetch("/api/projects", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ path, lang, codebase }),
    });
  },
  listProjects(): Promise<ProjectInfo[]> {
    return jsonFetch("/api/projects");
  },
  parse(projectId: string): Promise<XmiInfo> {
    return jsonFetch(`/api/projects/${projectId}/parse`, { method: "POST" });
  },
  /** The process behind the page. `closes_after_send`: an agent started it, and it ends
   *  when the user sends the answers of a review. */
  viewer(): Promise<{ pid: number; outdated: boolean; closes_after_send?: boolean }> {
    return jsonFetch("/api/viewer");
  },
  /** What an agent shows, or null. `tab` tells the server that a tab is open. */
  review(projectId: string, tab: string): Promise<Review | null> {
    return jsonFetch(`/api/projects/${projectId}/review?tab=${tab}`);
  },
  /** The diagrams of the last push, by `ReviewStep.drawing`. */
  reviewDrawings(projectId: string): Promise<Drawing[]> {
    return jsonFetch(`/api/projects/${projectId}/review/drawings`);
  },
  /** The tab closes: `keepalive` lets the request finish. */
  leaveReview(projectId: string, tab: string): void {
    void fetch(`/api/projects/${projectId}/review/leave?tab=${tab}`, {
      method: "POST",
      keepalive: true,
    }).catch(() => {});
  },
  addComment(
    projectId: string,
    comment: { step: number; about: string[]; text: string },
  ): Promise<Review> {
    return postJson(`/api/projects/${projectId}/review/comments`, comment);
  },
  deleteComment(projectId: string, id: number): Promise<Review> {
    return jsonFetch(`/api/projects/${projectId}/review/comments/${id}`, { method: "DELETE" });
  },
  openExtract(projectId: string, step: number, extract: number, line: number): Promise<void> {
    return voidFetch(
      `/api/projects/${projectId}/review/open?step=${step}&extract=${extract}&line=${line}`,
      { method: "POST" },
    );
  },
  /** The answers, with the decision on each plan that the review shows. */
  sendReview(projectId: string, decisions: Record<string, Decision> = {}): Promise<Review> {
    return postJson(`/api/projects/${projectId}/review/send`, { decisions });
  },
  /** The last reviews, newest first. */
  pastReviews(projectId: string): Promise<PastReview[]> {
    return jsonFetch(`/api/projects/${projectId}/reviews`);
  },
  /** Keep the review in `.cdec/walkthroughs/`. */
  saveReview(projectId: string): Promise<{ id: string; files: string[]; commit: string; differs: string[]; review: Review }> {
    return jsonFetch(`/api/projects/${projectId}/review/save`, { method: "POST" });
  },
  walkthroughs(projectId: string, text = ""): Promise<SavedWalkthrough[]> {
    return jsonFetch(`/api/projects/${projectId}/walkthroughs?text=${encodeURIComponent(text)}`);
  },
  deleteWalkthrough(projectId: string, id: string): Promise<void> {
    return voidFetch(`/api/projects/${projectId}/walkthroughs/${encodeURIComponent(id)}`, { method: "DELETE" });
  },
  walkthrough(projectId: string, id: string): Promise<WalkthroughDocument> {
    return jsonFetch(`/api/projects/${projectId}/walkthroughs/${encodeURIComponent(id)}`);
  },
  latestProposal(projectId: string): Promise<ProposalInfo> {
    return jsonFetch(`/api/projects/${projectId}/proposal`);
  },
  referenceModel(projectId: string): Promise<ProjectDraft> {
    return jsonFetch(`/api/projects/${projectId}/reference-model`);
  },
  refs(projectId: string): Promise<string[]> {
    return jsonFetch(`/api/projects/${projectId}/refs`);
  },
  gitInfo(projectId: string): Promise<GitInfo> {
    return jsonFetch(`/api/projects/${projectId}/git-info`);
  },
  async quickDiff(projectId: string, subpath?: string): Promise<XmiInfo> {
    // Convenience: diff HEAD vs HEAD~1, scoped to the project's location
    // inside the repo. If the project sits in a sub-directory of a larger
    // repo (e.g. examples/python_demo inside code_constraints), passing the
    // sub-directory as `subpath` keeps the diff narrow rather than
    // including every other file in the repo.
    let effectiveSubpath = subpath;
    if (effectiveSubpath === undefined) {
      try {
        const info = await api.gitInfo(projectId);
        effectiveSubpath = info.subpath ?? "";
      } catch {
        effectiveSubpath = "";
      }
    }
    return jsonFetch(`/api/projects/${projectId}/diff`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        old_ref: "HEAD~1",
        new_ref: "HEAD",
        subpath: effectiveSubpath,
      }),
    });
  },
  diff(projectId: string, oldRef: string, newRef: string, subpath = ""): Promise<XmiInfo> {
    return jsonFetch(`/api/projects/${projectId}/diff`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ old_ref: oldRef, new_ref: newRef, subpath }),
    });
  },
  diagrams(xmiId: string): Promise<DiagramListing> {
    return jsonFetch(`/api/xmi/${xmiId}/diagrams`);
  },
  classGraph(xmiId: string): Promise<ClassGraph> {
    return jsonFetch(`/api/xmi/${xmiId}/model?diagram=class`);
  },
  layerDependencies(projectId: string): Promise<LayerDependencies> {
    return jsonFetch(`/api/projects/${projectId}/layers`);
  },
  changes(xmiId: string): Promise<Change[]> {
    return jsonFetch(`/api/xmi/${xmiId}/changes`);
  },
  packageGraph(xmiId: string): Promise<PackageGraph> {
    return jsonFetch(`/api/xmi/${xmiId}/model?diagram=package`);
  },
  activityGraph(xmiId: string, name: string): Promise<ActivityGraph> {
    const q = new URLSearchParams({ diagram: "activity", name });
    return jsonFetch(`/api/xmi/${xmiId}/model?${q.toString()}`);
  },
  sequenceGraph(xmiId: string, name: string): Promise<SequenceGraph> {
    const q = new URLSearchParams({ diagram: "sequence", name });
    return jsonFetch(`/api/xmi/${xmiId}/model?${q.toString()}`);
  },
  activityChanges(xmiId: string): Promise<DiagramChange[]> {
    return jsonFetch(`/api/xmi/${xmiId}/changes?kind=activity`);
  },
  sequenceChanges(xmiId: string): Promise<DiagramChange[]> {
    return jsonFetch(`/api/xmi/${xmiId}/changes?kind=sequence`);
  },
  async diffXmiFiles(oldXmi: File, newXmi: File): Promise<XmiInfo> {
    const fd = new FormData();
    fd.append("old_xmi", oldXmi);
    fd.append("new_xmi", newXmi);
    const res = await fetch("/api/xmi/diff", { method: "POST", body: fd });
    if (!res.ok) {
      throw await httpError(res);
    }
    return res.json() as Promise<XmiInfo>;
  },
  async diffSourceVsXmi(
    path: string,
    lang: Lang,
    referenceXmi: File,
  ): Promise<XmiInfo> {
    const fd = new FormData();
    fd.append("reference_xmi", referenceXmi);
    fd.append("path", path);
    fd.append("lang", lang);
    const res = await fetch("/api/projects/diff-vs-xmi", {
      method: "POST",
      body: fd,
    });
    if (!res.ok) {
      throw await httpError(res);
    }
    return res.json() as Promise<XmiInfo>;
  },
  // Hydrate ProjectInfo for a synthetic project_id (e.g. an upload diff)
  // so the existing viewer chrome has something to display.
  async projectInfo(projectId: string): Promise<ProjectInfo | null> {
    const all = await api.listProjects();
    return all.find((p) => p.id === projectId) ?? null;
  },
  /** `design`: the draft is a new design that starts from the uploaded model. */
  async editFromXmi(
    file: File | Blob,
    filename = "diagram.xmi",
    design = false,
  ): Promise<ProjectDraft> {
    const fd = new FormData();
    fd.append("file", file, filename);
    const url = design ? "/api/edit/from-xmi?design=true" : "/api/edit/from-xmi";
    const res = await fetch(url, { method: "POST", body: fd });
    if (!res.ok) {
      throw await httpError(res);
    }
    return res.json() as Promise<ProjectDraft>;
  },
  async editClassGraph(project: ProjectDraft): Promise<ClassGraph> {
    const res = await fetch("/api/edit/model?diagram=class", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(project),
    });
    if (!res.ok) {
      throw await httpError(res);
    }
    return res.json() as Promise<ClassGraph>;
  },
  /** Class graph of `draft` diffed against `baseline` (statuses annotated). */
  async editDiffGraph(
    baseline: ProjectDraft,
    draft: ProjectDraft,
  ): Promise<ClassGraph> {
    const res = await fetch("/api/edit/diff-model?diagram=class", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ old: baseline, new: draft }),
    });
    if (!res.ok) {
      throw await httpError(res);
    }
    return res.json() as Promise<ClassGraph>;
  },
  /** Overwrite `.cdec/reference.xmi`. The project history records the model
   *  as a goal (a target) or as a checkpoint (the code as it is). */
  async setReference(
    projectId: string,
    xmi: Blob,
    record: { kind: "goal" | "checkpoint"; title: string; note: string },
  ): Promise<{ path: string }> {
    const query = new URLSearchParams(record).toString();
    const res = await fetch(`/api/projects/${projectId}/reference?${query}`, {
      method: "PUT",
      headers: { "content-type": "application/xml" },
      body: xmi,
    });
    if (!res.ok) {
      throw await httpError(res);
    }
    return res.json() as Promise<{ path: string }>;
  },
  /** Show the source file of a class in the file manager of the desktop, or
   *  open it in an editor. The server does this on the machine it runs on. */
  nodeDesktopAction(
    xmiId: string,
    nodeId: string,
    action: "reveal" | "open",
    line = 0,
  ): Promise<void> {
    const at = line > 0 ? `?line=${line}` : "";
    return voidFetch(`/api/xmi/${xmiId}/nodes/${encodeURIComponent(nodeId)}/${action}${at}`, {
      method: "POST",
    });
  },
  /** `cdec check`: the same report and exit code as the CLI. Writes nothing. */
  runCheck(projectId: string, options: CheckOptions): Promise<CheckResult> {
    return postJson(`/api/projects/${projectId}/check`, options);
  },
  /** Suggest the language of a source tree. `lang` is null when the path is
   *  not a directory or holds no known language. */
  detectLanguage(path: string): Promise<{ lang: Lang | null; is_dir: boolean }> {
    return jsonFetch(`/api/detect-language?path=${encodeURIComponent(path)}`);
  },
  workspace(): Promise<RecentPath[]> {
    return jsonFetch("/api/workspace");
  },
  touchRecent(projectId: string): Promise<void> {
    return voidFetch(`/api/workspace/recent/${projectId}`, { method: "POST" });
  },
  forgetRecent(projectId: string): Promise<void> {
    return voidFetch(`/api/workspace/recent/${projectId}`, { method: "DELETE" });
  },
  workspaceViews(projectId: string): Promise<WorkspaceViewMeta[]> {
    return jsonFetch(`/api/projects/${projectId}/workspace/views`);
  },
  /** Create a view. Without a name the server calls it the next `Untitled N`. */
  createWorkspaceView(projectId: string, name?: string): Promise<WorkspaceView> {
    return jsonFetch(`/api/projects/${projectId}/workspace/views`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(name ? { name } : {}),
    });
  },
  /** Read a view with its state and mark it as used now. */
  openWorkspaceView(projectId: string, viewId: string): Promise<WorkspaceView> {
    return jsonFetch(`/api/projects/${projectId}/workspace/views/${viewId}/open`, {
      method: "POST",
    });
  },
  /** Rename a view and/or replace its state. `keepalive` lets the request
   *  finish while the page closes. */
  saveWorkspaceView(
    projectId: string,
    viewId: string,
    body: { name?: string; state?: WorkspaceViewState },
    keepalive = false,
  ): Promise<WorkspaceViewMeta> {
    return jsonFetch(`/api/projects/${projectId}/workspace/views/${viewId}`, {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
      keepalive,
    });
  },
  deleteWorkspaceView(projectId: string, viewId: string): Promise<void> {
    return voidFetch(`/api/projects/${projectId}/workspace/views/${viewId}`, {
      method: "DELETE",
    });
  },
  listViews(projectId: string): Promise<ServerViewListing[]> {
    return jsonFetch(`/api/projects/${projectId}/views`);
  },
  getView(projectId: string, filename: string): Promise<ServerView> {
    return jsonFetch(`/api/projects/${projectId}/views/${encodeURIComponent(filename)}`);
  },
  saveView(projectId: string, filename: string, view: ServerView): Promise<void> {
    return voidFetch(
      `/api/projects/${projectId}/views/${encodeURIComponent(filename)}`,
      {
        method: "PUT",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(view),
      },
    );
  },
  deleteView(projectId: string, filename: string): Promise<void> {
    return voidFetch(
      `/api/projects/${projectId}/views/${encodeURIComponent(filename)}`,
      { method: "DELETE" },
    );
  },
  async editToXmi(project: ProjectDraft, downloadName?: string): Promise<Blob> {
    const payload = downloadName
      ? { ...project, download_name: downloadName }
      : project;
    const res = await fetch("/api/edit/to-xmi", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      throw await httpError(res);
    }
    return res.blob();
  },
};
