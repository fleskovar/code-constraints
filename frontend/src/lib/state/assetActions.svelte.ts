// Rename and delete, for every page that lists an asset. A page asks here;
// `AssetDialogs` in App shows the question and does the work.
import { projectChanged } from "../../components/journey/wizards.svelte";
import { api, type ModelChoice, type SnapshotInfo } from "../api";
import { assets, refreshAssets } from "./assets.svelte";

export interface Target {
  /** `snapshot:<id>`, `proposal:<name>`, `view:<file>` or `walkthrough:<id>`. */
  ref: string;
  label: string;
}

export const assetActions = $state<{
  rename: Target | null;
  remove: Target[] | null;
}>({ rename: null, remove: null });

/** A walkthrough is a record of its time: it can go, but its title stays. */
export const canRemove = (ref: string) => canChange(ref) || ref.startsWith("walkthrough:");
export const canChange = (ref: string) => /^(snapshot|proposal|view):/.test(ref);

export function askRename(target: Target): void {
  assetActions.rename = { ...target };
}
export function askRemove(targets: Target[]): void {
  if (targets.length) assetActions.remove = targets.map((t) => ({ ...t }));
}

export const snapshotTarget = (s: SnapshotInfo): Target => ({ ref: `snapshot:${s.id}`, label: s.name });
export const modelTarget = (m: ModelChoice): Target => ({ ref: m.ref, label: m.label });

// ---- take a snapshot ----------------------------------------------------
// The tree, the Project page, the Library and the Timeline take one. App shows the
// result on the page that is open, with the way to the new snapshot.
export const shot = $state<{
  busy: boolean;
  /** The snapshot of the last run: a new one, or the newest when nothing changed. */
  taken: SnapshotInfo | null;
  created: boolean;
  message: string;
  error: string;
}>({ busy: false, taken: null, created: false, message: "", error: "" });

export async function takeSnapshot(projectId: string): Promise<SnapshotInfo | null> {
  Object.assign(shot, { busy: true, taken: null, message: "", error: "" });
  try {
    const { snapshot, created, converged } = await api.takeSnapshot(projectId);
    await refreshAssets(projectId).catch(() => {});
    const plan = assets.timeline?.plans.find((p) => p.name === converged);
    Object.assign(shot, {
      taken: snapshot,
      created,
      message: !created
        ? `The code did not change since the snapshot “${snapshot.name}”, so there is no new one.`
        : converged
          ? `The code reached the plan “${plan?.label ?? converged}”. The plan ends at the snapshot “${snapshot.name}”, and its lock is off.`
          : `Took the snapshot “${snapshot.name}”: ${snapshot.classes} ${snapshot.classes === 1 ? "class" : "classes"}.`,
    });
    if (converged) projectChanged(); // the lock of the plan went
    return snapshot;
  } catch (e) {
    shot.error = (e as Error).message;
    return null;
  } finally {
    shot.busy = false;
  }
}
