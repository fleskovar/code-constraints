// What a diagram diff marks on a drawing. The drawings carry `data-*`
// attributes (`data-step`, `data-lane`, `data-component`, `data-container`,
// `data-from`/`data-to`), so a change becomes a CSS selector.
//
// On the drawing of now, the added and changed elements are marked. On the
// drawing of the older version, the removed and changed ones are: what went
// away can only be seen where it still was.

import type { DiagramDiff, DiagramKind } from "./api";

/** The diagram on screen of the Behaviour page. */
export interface CurrentDiagram {
  kind: DiagramKind;
  target: string;
  title: string;
}

export type DiffMarks = Partial<Record<"added" | "changed" | "removed", string[]>>;

const q = (v: string) => CSS.escape(v);

export function diffMarks(kind: DiagramKind, diff: DiagramDiff | null | undefined, older: boolean): DiffMarks {
  if (!diff) return {};
  const added: string[] = [];
  const changed: string[] = [];
  const removed: string[] = [];
  if (kind === "spine") {
    for (const s of diff.steps ?? []) {
      const side = older ? s.old : s.new;
      if (!side?.id) continue;
      const sel = `g[data-step="${q(side.id)}"]`;
      if (s.status === "changed") changed.push(sel);
      else if (s.status === "added" && !older) added.push(sel);
      else if (s.status === "removed" && older) removed.push(sel);
    }
    for (const lane of older ? (diff.lanes?.removed ?? []) : (diff.lanes?.added ?? []))
      (older ? removed : added).push(`g[data-lane="${q(lane)}"]`);
  } else if (kind === "components") {
    for (const e of diff.edges ?? []) {
      const sel = `.edge[data-from="${q(e.from)}"][data-to="${q(e.to)}"]`;
      if (e.status === "changed") changed.push(sel);
      else if (e.status === "added" && !older) added.push(sel);
      else if (e.status === "removed" && older) removed.push(sel);
    }
    for (const c of older ? (diff.components?.removed ?? []) : (diff.components?.added ?? []))
      (older ? removed : added).push(`g[data-component="${q(c)}"]`);
  } else {
    for (const r of diff.relations ?? []) {
      const sel = `line[data-from="${q(r.from)}"][data-to="${q(r.to)}"]`;
      if (r.status === "changed") changed.push(sel);
      else if (r.status === "added" && !older) added.push(sel);
      else if (r.status === "removed" && older) removed.push(sel);
    }
    for (const c of older ? (diff.containers?.removed ?? []) : (diff.containers?.added ?? []))
      (older ? removed : added).push(`g[data-container="${q(c)}"]`);
  }
  return { added, changed, removed };
}

/** The label of a diagram for lists: its title, or what it shows. */
export function diagramLabel(d: { kind: DiagramKind; target: string; title?: string }): string {
  if (d.title) return d.title;
  if (d.kind === "spine") return `Spine of ${d.target.split(".").slice(-2).join(".")}`;
  if (d.kind === "components") return `Components (${d.target || "all"})`;
  return "Solution architecture";
}
