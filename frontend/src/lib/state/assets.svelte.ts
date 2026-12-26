// The assets of the open project, for every page: the models, the saved views
// and the proposals that wait. App keeps it current; the pages read it.
import { api, type ModelChoice, type PastReview, type SavedWalkthrough, type SnapshotInfo, type TimelineInfo, type ViewSummary } from "../api";
import { pendingProposals } from "../assets";

export const assets = $state<{
  projectId: string;
  items: ModelChoice[];
  /** The snapshots (oldest first), the plans and what changed after the newest snapshot. */
  timeline: TimelineInfo | null;
  /** The saved walkthroughs, newest first. */
  walkthroughs: SavedWalkthrough[];
  /** The last reviews, newest first: to read them again. */
  reviews: PastReview[];
  /** The shared views, with the behaviour diagrams that they keep. */
  views: ViewSummary[];
  /** False until the first lists are here. */
  ready: boolean;
}>({ projectId: "", items: [], timeline: null, walkthroughs: [], reviews: [], views: [], ready: false });

/** Every snapshot, newest first: also the ones before the start of the Timeline. */
export const snapshots = (): SnapshotInfo[] => [...(assets.timeline?.snapshots ?? [])].reverse();
export const snapshotOf = (ref: string): SnapshotInfo | undefined =>
  ref.startsWith("snapshot:") ? assets.timeline?.snapshots.find((s) => s.id === ref.slice(9)) : undefined;
/** The snapshots of other folders or of another language than the codebase has now. */
export const outdated = (): SnapshotInfo[] => snapshots().filter((s) => s.outdated);
export const labelOf = (ref: string): string =>
  ref === "code" ? "Code of today" : (assets.items.find((m) => m.ref === ref)?.label ?? ref.replace(/^git:([0-9a-f]{7})[0-9a-f]{33}$/, "git: $1"));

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
    Object.assign(assets, { projectId, items: [], timeline: null, walkthroughs: [], reviews: [], views: [], ready: false });
    stamps = new Map();
  }
  const [models, views, pending, timeline, walkthroughs, reviews, versions] = await Promise.all([
    api.models(projectId),
    api.listViews(projectId).catch(() => []),
    api.pendingProposals(projectId),
    api.timeline(projectId).catch(() => null),
    api.walkthroughs(projectId).catch(() => []),
    api.pastReviews(projectId).catch(() => []),
    api.behaviourVersions(projectId).catch(() => null),
  ]);
  if (assets.projectId !== projectId) return; // the user opened another project
  Object.assign(assets, { timeline, walkthroughs, reviews, views: versions?.views ?? [], ready: true });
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
