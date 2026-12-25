// Saved "views" of the class diagram. A view captures the visible-class set,
// node positions, and current selection. Views are exported to a local file
// the user can move wherever they like, then imported back later.

import {
  diagramState,
  requestRelayout,
  setSelected,
  showAll as svcShowAll,
  setVisibleSet,
} from "./state/diagram.svelte";
import type { ServerView, WorkspaceViewState } from "./api";
import { UNSAVED } from "./explorer";

export const VIEW_SCHEMA = "code-constraints/view@1";

export interface SavedView {
  schema: typeof VIEW_SCHEMA;
  name: string;
  xmiId?: string;
  /** `null` is the sentinel meaning "everything visible". */
  visibleClassIds: string[] | null;
  nodePositions: Record<string, { x: number; y: number }>;
  selectedClassId: string | null;
  savedAt: string;
}

export function snapshotView(name: string, xmiId?: string): SavedView {
  return {
    schema: VIEW_SCHEMA,
    name,
    xmiId,
    visibleClassIds:
      diagramState.visibleClassIds === null
        ? null
        : [...diagramState.visibleClassIds],
    nodePositions: Object.fromEntries(diagramState.nodePositions),
    selectedClassId: diagramState.selectedClassId,
    savedAt: new Date().toISOString(),
  };
}

export function exportViewToFile(name: string, xmiId?: string): void {
  const view = snapshotView(name, xmiId);
  const blob = new Blob([JSON.stringify(view, null, 2)], {
    type: "application/json",
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${sanitizeFilename(name)}.cdecview.json`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  // Revoke after the browser has had a chance to start the download.
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function importViewFromFile(file: File): Promise<SavedView> {
  const text = await file.text();
  const parsed = JSON.parse(text) as Partial<SavedView>;
  if (parsed.schema !== VIEW_SCHEMA) {
    throw new Error(
      `Unrecognised view schema: ${parsed.schema ?? "(missing)"}. Expected ${VIEW_SCHEMA}.`,
    );
  }
  return parsed as SavedView;
}

/**
 * Apply a SavedView to the live diagramState. Optionally constrain to the set
 * of class ids known to the current diagram — unknown ids in the saved view
 * are silently dropped so positional drift doesn't ghost-render missing nodes.
 */
export function applyView(view: SavedView, knownIds?: Set<string>): void {
  if (view.visibleClassIds === null) {
    svcShowAll();
  } else {
    const ids = knownIds
      ? view.visibleClassIds.filter((id) => knownIds.has(id))
      : view.visibleClassIds;
    setVisibleSet(ids);
  }

  const positions = new Map<string, { x: number; y: number }>();
  for (const [id, p] of Object.entries(view.nodePositions ?? {})) {
    if (knownIds && !knownIds.has(id)) continue;
    if (typeof p?.x === "number" && typeof p?.y === "number") {
      positions.set(id, { x: p.x, y: p.y });
    }
  }
  diagramState.nodePositions = positions;

  if (
    view.selectedClassId &&
    (!knownIds || knownIds.has(view.selectedClassId))
  ) {
    setSelected(view.selectedClassId);
  } else {
    setSelected(null);
  }
}

function sanitizeFilename(name: string): string {
  const trimmed = name.trim() || "view";
  return trimmed.replace(/[^a-zA-Z0-9_.-]+/g, "_").slice(0, 60);
}

// ---------- server-side views (code-constraints/view@2, qualified names) ----------

/** Convert a human view name to a safe lowercase filename stem (without extension).
 *  Must produce output that satisfies the backend's _SAFE_VIEW_RE pattern. */
export function nameToFilename(name: string): string {
  const stem = (name.trim() || "view")
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 58);
  return (stem || "view") + ".json";
}

/** The classes of a model: a `ClassGraph`, or the classes on the canvas. */
interface Classes {
  nodes: { id: string; qualifiedName: string; at?: { x: number; y: number } }[];
}

/** Snapshot the current diagram state as a server view, translating internal
 *  SHA1 IDs to qualified class names using the provided graph. */
export function snapshotServerView(name: string, graph: Classes): ServerView {
  const idToQname = new Map(graph.nodes.map((n) => [n.id, n.qualifiedName]));

  let visible: string[];
  if (diagramState.visibleClassIds === null) {
    // "show all" — store all qualified names explicitly (v2 has no null sentinel)
    visible = graph.nodes.map((n) => n.qualifiedName);
  } else {
    visible = [];
    for (const id of diagramState.visibleClassIds) {
      const qn = idToQname.get(id);
      if (qn !== undefined) visible.push(qn);
    }
  }

  const positions: Record<string, { x: number; y: number }> = {};
  // The place of every class that shows, also when the layout chose it. The layout of
  // the next model is another one, and the view must look the same.
  const shown = new Set(visible);
  for (const n of graph.nodes) {
    const at = diagramState.nodePositions.get(n.id) ?? n.at;
    if (at && shown.has(n.qualifiedName)) positions[n.qualifiedName] = { x: Math.round(at.x), y: Math.round(at.y) };
  }

  return {
    schema: "code-constraints/view@2",
    name,
    visible,
    ...(Object.keys(positions).length > 0 ? { positions } : {}),
  };
}

/** Apply a server view to the live diagram state. Qualified names that no longer
 *  exist in the current graph are dropped and returned in `dropped`. */
export function applyServerView(
  view: ServerView,
  graph: Classes,
): { dropped: string[] } {
  const qnameToId = new Map(graph.nodes.map((n) => [n.qualifiedName, n.id]));

  const dropped: string[] = [];
  const ids: string[] = [];
  for (const qn of view.visible) {
    const id = qnameToId.get(qn);
    if (id !== undefined) {
      ids.push(id);
    } else {
      dropped.push(qn);
    }
  }

  setVisibleSet(ids);

  const positions = new Map<string, { x: number; y: number }>();
  for (const [qn, pos] of Object.entries(view.positions ?? {})) {
    const id = qnameToId.get(qn);
    if (id !== undefined && typeof pos?.x === "number" && typeof pos?.y === "number") {
      positions.set(id, { x: pos.x, y: pos.y });
    }
  }
  diagramState.nodePositions = positions;
  diagramState.revealStack = [];
  setSelected(null);
  // A view from `cdec` or an agent names classes only: put them next to each other.
  if (!ids.some((id) => positions.has(id))) requestRelayout();
  else diagramState.viewToken += 1;
  diagramState.moved = false;

  return { dropped };
}

// ---------- workspace views (auto-saved to .cdec_cache, keyed by stable id) ----------

/** The canvas state the open workspace view saves. Node ids are stable across
 *  parses (`sha1(kind|qualified_name)`), so a view survives a re-parse while the
 *  qualified names stay. Call it inside an `$effect` to save on every change. */
export function snapshotWorkspaceState(
  diagram: WorkspaceViewState["diagram"],
): WorkspaceViewState {
  const positions: WorkspaceViewState["nodePositions"] = {};
  for (const [id, p] of diagramState.nodePositions)
    positions[id] = { x: Math.round(p.x), y: Math.round(p.y) };
  return {
    diagram,
    visibleClassIds:
      diagramState.visibleClassIds === null ? null : [...diagramState.visibleClassIds],
    nodePositions: positions,
    display: {
      lodEnabled: diagramState.lodEnabled,
      showAttributes: diagramState.showAttributes,
      showOperations: diagramState.showOperations,
      showInheritanceEdges: diagramState.showInheritanceEdges,
      showReferenceEdges: diagramState.showReferenceEdges,
      revealVia: diagramState.revealVia,
      namespaceMode: diagramState.namespaceMode,
      groupBy: diagramState.groupBy,
      refGroups: diagramState.refGroups.map((g) => ({ ...g, classIds: [...g.classIds] })),
      refGroupsOnly: diagramState.refGroupsOnly,
    },
  };
}

/** The view of the class diagram that a layout was saved in: `Loc.view`. */
export function viewOfLayout(state: WorkspaceViewState | null | undefined): string {
  if (state?.diagram?.diagram !== "class") return "";
  if (state.view && state.view !== UNSAVED) return state.view;
  return state.visibleClassIds ? UNSAVED : "";
}

/** Put a workspace view on the canvas. `null` is a new view: every element
 *  visible, automatic layout. The display options stay as the user set them. */
export function applyWorkspaceState(state: WorkspaceViewState | null): void {
  diagramState.visibleClassIds = state?.visibleClassIds ? new Set(state.visibleClassIds) : null;
  diagramState.nodePositions = new Map(Object.entries(state?.nodePositions ?? {}));
  diagramState.revealStack = [];
  diagramState.moved = state?.moved ?? false;
  setSelected(null);
  // The groups name node ids, so they belong to the view: a view without them starts with none.
  diagramState.refGroups = [];
  diagramState.refGroupsOnly = false;
  if (state?.display) Object.assign(diagramState, state.display);
}
