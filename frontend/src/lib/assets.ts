// The lists of assets on the Project and Diagrams pages: every model of the
// project and the saved views, in the groups that a person looks for.
import type { ModelChoice } from "./api";

/** What a comparison shows: the original model, the changes, or the new model. */
export type Side = "before" | "changes" | "after";

export interface AssetGroup {
  id: string;
  title: string;
  items: ModelChoice[];
}

const GROUPS: [string, string, (m: ModelChoice) => boolean][] = [
  ["review", "To review", (m) => m.kind === "proposal" && m.pending],
  ["current", "The code and the target", (m) => m.kind === "code" || m.kind === "reference"],
  ["views", "Saved views", (m) => m.kind === "view"],
  ["files", "Files in .cdec", (m) => m.kind === "file"],
  ["reviewed", "Reviewed proposals", (m) => m.kind === "proposal" && !m.pending],
  ["snapshots", "Snapshots", (m) => m.kind === "snapshot"],
  ["timeline", "Steps of the timeline", (m) => m.kind === "history"],
];

/** The groups that have an item for `query`. Every word must match. A git
 *  revision is no file of the project: the model dropdowns offer those. */
export function groupAssets(models: ModelChoice[], query = ""): AssetGroup[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const matches = (m: ModelChoice) => {
    const text = `${m.label} ${m.detail ?? ""} ${m.path ?? ""}`.toLowerCase();
    return words.every((w) => text.includes(w));
  };
  return GROUPS.map(([id, title, belongs]) => ({
    id,
    title,
    items: models.filter((m) => belongs(m) && matches(m)),
  })).filter((g) => g.items.length > 0);
}

// How far along a model is: a proposal, a goal, the code, then what is past.
function stage(m: ModelChoice): number {
  if (m.kind === "proposal") return 3;
  if (m.role === "target") return 2;
  return m.kind === "code" ? 1 : 0;
}

/** Put two models in the order of time, as `[new, original]`. The colours of a
 *  comparison mean "added in new", so the wrong order inverts every colour. A
 *  model that the list does not know keeps the order of the caller. */
export function orderPair(
  after: string,
  before: string,
  models: ModelChoice[],
): [string, string] {
  const a = models.find((m) => m.ref === after);
  const b = models.find((m) => m.ref === before);
  if (!a || !b) return [after, before];
  const newerFirst =
    stage(a) !== stage(b)
      ? stage(a) > stage(b)
      : !a.created || !b.created || a.created >= b.created;
  return newerFirst ? [after, before] : [before, after];
}

/** The classes that a comparison shows as one removal and one addition,
 *  because only the package of the name differs. */
export function movedClasses(
  changes: { classQname: string; kind: string }[],
): { from: string; to: string }[] {
  const short = (qname: string) => qname.slice(qname.lastIndexOf(".") + 1);
  const removed = new Map<string, string[]>();
  for (const c of changes.filter((x) => x.kind === "removed"))
    removed.set(short(c.classQname), [...(removed.get(short(c.classQname)) ?? []), c.classQname]);
  return changes.flatMap((c) => {
    const from = c.kind === "added" ? removed.get(short(c.classQname)) : undefined;
    return from?.length === 1 ? [{ from: from[0], to: c.classQname }] : [];
  });
}

/** The waiting proposals, newest first (the order of the server). */
export function pendingProposals(models: ModelChoice[]): ModelChoice[] {
  return models.filter((m) => m.kind === "proposal" && m.pending);
}

/** What the review notice says. */
export function reviewNotice(pending: ModelChoice[]): string {
  if (pending.length === 0) return "";
  if (pending.length === 1) return `A new proposal waits for your review: ${pending[0].label}`;
  return `${pending.length} proposals wait for your review`;
}
