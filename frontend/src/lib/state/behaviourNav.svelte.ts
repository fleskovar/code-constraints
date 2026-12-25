// The way from the class diagram to the behaviour diagrams of the Diagrams page.
//
// A right click on a method or a class of the class diagram asks for a
// behaviour diagram: the spine of the method, the components around it or
// around the class, the container the class runs in. The menu calls
// `openBehaviour`; the app opens the diagram in the tree, and `BehaviourPage`
// reads the rest of the request.
//
// `pendingMember` carries the method under the pointer from the method row
// (ClassNode) to the node menu (NodeContextMenu): the row sees the right
// click first, then the event reaches the canvas, which opens the menu.

export type BehaviourTab = "spine" | "components" | "architecture";

export interface BehaviourRequest {
  tab: BehaviourTab;
  /** Spine: the function, when the qualified name is known. */
  fn?: string;
  /** Spine: a method of a class of the class diagram, resolved by the page. */
  member?: { owner: string; method: string; file?: string | null };
  /** Spine: filter the list of functions. */
  filter?: string;
  /** Components: the scope to draw. */
  scope?: string;
  /** Architecture: a source file; the page selects the container that holds it. */
  focusFile?: string;
  /** Open a shared view of `.cdec/views/` (its file name). */
  view?: string;
  /** Compare with this older version (a step of a review). "" compares with none. */
  against?: string;
  /** The version of the code: a snapshot, or "" for the code of today. The default is
   *  the model that the class diagram shows (`behaviourNav.at`). */
  at?: string;
  /** Changes on every request, so the same request twice still opens. */
  seq: number;
}

export const behaviourNav = $state<{
  request: BehaviourRequest | null;
  /** False when the project's language has no behaviour model: no menu items. */
  enabled: boolean;
  /** The snapshot on the canvas, or "" for every other model. */
  at: string;
}>({ request: null, enabled: false, at: "" });

let seq = 0;

export function openBehaviour(req: Omit<BehaviourRequest, "seq">): void {
  behaviourNav.request = { at: behaviourNav.at, ...req, seq: ++seq };
}

export const pendingMember: { method: string | null; at: number } = { method: null, at: 0 };

/** Called by a method row on a right click, before the node menu opens. */
export function markMember(method: string): void {
  pendingMember.method = method;
  pendingMember.at = Date.now();
}

/** The method under the right click that opened the node menu, if any. */
export function takeMember(): string | null {
  const m = Date.now() - pendingMember.at < 500 ? pendingMember.method : null;
  pendingMember.method = null;
  return m;
}
