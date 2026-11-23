// The assets of the open project, for every page: the models, the saved views
// and the proposals that wait. App keeps it current; the pages read it.
import { api, type ModelChoice } from "../api";
import { pendingProposals } from "../assets";

export const assets = $state<{ projectId: string; items: ModelChoice[] }>({
  projectId: "",
  items: [],
});

// ref -> version of the waiting proposals, from the last read.
let stamps = new Map<string, string>();

const viewAsset = (v: { name: string; filename: string }): ModelChoice => ({
  ref: `view:${v.filename}`,
  label: v.name,
  kind: "view",
  role: "",
  detail: "",
  created: "",
  classes: null,
  path: `.cdec/views/${v.filename}`,
  pending: false,
  against: "",
  focus: [],
  decision: "",
  error: "",
});

export const waiting = (): ModelChoice[] => pendingProposals(assets.items);

export async function refreshAssets(projectId: string): Promise<void> {
  if (assets.projectId !== projectId) {
    assets.projectId = projectId;
    assets.items = [];
    stamps = new Map();
  }
  const [models, views, pending] = await Promise.all([
    api.models(projectId),
    api.listViews(projectId).catch(() => []),
    api.pendingProposals(projectId),
  ]);
  if (assets.projectId !== projectId) return; // the user opened another project
  assets.items = [...models, ...views.map(viewAsset)];
  stamps = new Map(pending.map((p) => [p.ref, p.modified]));
}

/** Look for new and changed proposals. Returns the refs that changed. A listing
 *  of the folder is cheap, so the full lists load only after a change. */
export async function pollProposals(projectId: string): Promise<string[]> {
  const pending = await api.pendingProposals(projectId);
  const changed = pending.filter((p) => stamps.get(p.ref) !== p.modified).map((p) => p.ref);
  if (changed.length > 0 || pending.length !== stamps.size) await refreshAssets(projectId);
  return changed;
}
