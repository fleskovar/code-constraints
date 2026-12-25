// The order of two models in a comparison, and the proposals that wait for a review.
// The groups of the tree are in `explorer.ts`. Self-check: node src/lib/assets.check.ts
import type { ModelChoice } from "./api";

/** What a comparison shows: the original model, the changes, or the new model. */
export type Side = "before" | "changes" | "after";

// How far along a model is: a proposal, a goal, the code, then what is past.
// The reference tells it for most models, also before the list of the models is here.
// `null`: only the list knows it, and it does not have this model.
function stage(ref: string, m: ModelChoice | undefined): number | null {
  if (ref.startsWith("proposal:")) return 3;
  if (ref === "code") return 1;
  if (/^(snapshot|git):/.test(ref)) return 0;
  if (!m) return null;
  return m.role === "target" ? 2 : 0;
}

/** Put two models in the order of time, as `[new, original]`. The colours of a
 *  comparison mean "added in new", so the wrong order inverts every colour. When
 *  nothing tells the time of a model, the order of the caller stays. */
export function orderPair(
  after: string,
  before: string,
  models: ModelChoice[],
): [string, string] {
  const a = models.find((m) => m.ref === after);
  const b = models.find((m) => m.ref === before);
  const [x, y] = [stage(after, a), stage(before, b)];
  if (x === null || y === null) return [after, before];
  const newerFirst = x !== y ? x > y : !a?.created || !b?.created || a.created >= b.created;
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
