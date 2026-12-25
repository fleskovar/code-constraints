// The diagrams of each model, read when a branch of the tree opens. The tree and
// the Diagrams page share them, so a model is read once.
import { api, type ModelViews } from "../api";

interface Entry {
  views: ModelViews | null; // null: loading, or `error`
  error: string;
}

const state = $state<{ projectId: string; code: string; entries: Record<string, Entry> }>({
  projectId: "",
  code: "",
  entries: {},
});

/** Forget what is old: another project, or a new parse of the code (`code` is its id).
 *  A snapshot never changes, but its commit can have other diagrams after a change of
 *  the settings, and that is a new parse too. */
export function syncViews(projectId: string, code: string): void {
  if (state.projectId === projectId && state.code === code) return;
  Object.assign(state, { projectId, code, entries: {} });
}

/** Read again: a plan that changed. */
export function forgetViews(refs: string[]): void {
  for (const ref of refs) delete state.entries[ref];
}

export const viewsOf = (ref: string): Entry | undefined => state.entries[ref];

export async function loadViews(ref: string): Promise<void> {
  const { projectId, code } = state;
  if (!projectId || state.entries[ref]) return;
  state.entries[ref] = { views: null, error: "" };
  const next: Entry = { views: null, error: "" };
  try {
    next.views = await api.modelViews(projectId, ref);
  } catch (e) {
    next.error = (e as Error).message;
  }
  if (state.projectId === projectId && state.code === code) state.entries[ref] = next;
}
