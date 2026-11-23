// Namespaces on the class canvas. A namespace is the `package` of a class node:
// the namespace in C#, the folder package in Python (where the class is
// defined, not what an `__init__.py` re-exports), the package in Odin / Julia.
// A class with no package (external bases, Python root modules) has none.
// Pure, so `namespaces.check.ts` can run it under plain Node.

export type NamespaceMode = "hide" | "node" | "area";

/** What groups the classes: the namespace (`package`), or the `@layer("name")`
 *  tag, which groups classes across packages. */
export type GroupBy = "namespace" | "layer";

/** The group of a class. A class with no layer tag has none. The tag
 *  argument is raw source text, so the quotes are stripped. */
export function groupOf(
  c: { package: string; rules?: { name: string; args: string[] }[] },
  by: GroupBy,
): string {
  if (by === "namespace") return c.package;
  const tag = c.rules?.find((r) => r.name === "layer");
  return (tag?.args[0] ?? "").replace(/^['"]|['"]$/g, "");
}

/** The prefix of every namespace node id. No class id has it. */
export const NAMESPACE_PREFIX = "namespace::";

export const namespaceId = (pkg: string): string => NAMESPACE_PREFIX + pkg;

export interface Member {
  id: string;
  package: string;
}

/** A link from a namespace node to one class of that namespace. */
export interface NamespaceLink {
  namespace: string;
  id: string;
}

/** The classes on top of the hierarchy of their namespace: a class with no
 *  base among `members` in the same namespace. `inheritance` is in model
 *  orientation (child → base). Give only the visible classes and lines, so a
 *  class whose base is hidden links to the namespace itself. */
export function namespaceLinks(
  members: Member[],
  inheritance: { source: string; target: string }[],
): NamespaceLink[] {
  const pkgOf = new Map(members.map((m) => [m.id, m.package]));
  const hasBase = new Set(
    inheritance
      .filter((e) => {
        const pkg = pkgOf.get(e.source);
        return pkg && pkg === pkgOf.get(e.target);
      })
      .map((e) => e.source),
  );
  return members
    .filter((m) => m.package && !hasBase.has(m.id))
    .map((m) => ({ namespace: m.package, id: m.id }));
}

export interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

/** An area of Area mode, with the area that holds it. `depth` 0 is an
 *  outermost area. */
export interface Area extends Box {
  parent: string | null;
  depth: number;
}

/** One area per group: the bounding box of its classes and of the areas
 *  inside it, with `pad` on every side and `header` more on top for the label.
 *  `chain` is `groupChain` (lib/layers.ts) of a class. Positions are absolute. The map lists
 *  an area before the areas inside it, as SvelteFlow needs a parent first. */
export function areaBounds(
  members: (Box & { chain: string[] })[],
  pad: number,
  header: number,
): Map<string, Area> {
  const own = new Map<string, Box[]>();
  const up = new Map<string, { parent: string | null; depth: number }>();
  const inside = new Map<string, string[]>();
  for (const m of members) {
    if (!m.chain.length) continue;
    m.chain.forEach((g, i) => {
      if (up.has(g)) return;
      const parent = i ? m.chain[i - 1] : null;
      up.set(g, { parent, depth: i });
      if (parent) inside.set(parent, [...(inside.get(parent) ?? []), g]);
    });
    const g = m.chain[m.chain.length - 1];
    own.set(g, [...(own.get(g) ?? []), m]);
  }
  // The deepest areas first: an area is sized around the areas inside it.
  const order = [...up.keys()].sort((a, b) => up.get(b)!.depth - up.get(a)!.depth);
  const out = new Map<string, Area>();
  for (const g of order) {
    const boxes = [...(own.get(g) ?? []), ...(inside.get(g) ?? []).map((k) => out.get(k)!)];
    const x0 = Math.min(...boxes.map((b) => b.x));
    const y0 = Math.min(...boxes.map((b) => b.y));
    const x1 = Math.max(...boxes.map((b) => b.x + b.width));
    const y1 = Math.max(...boxes.map((b) => b.y + b.height));
    out.set(g, {
      x: x0 - pad,
      y: y0 - pad - header,
      width: x1 - x0 + 2 * pad,
      height: y1 - y0 + 2 * pad + header,
      ...up.get(g)!,
    });
  }
  return new Map([...out].sort(([, a], [, b]) => a.depth - b.depth));
}

/** A place for a namespace node that has no position yet: centred above the
 *  classes it links to. */
export function abovePosition(
  linked: Box[],
  width: number,
  gap: number,
): { x: number; y: number } {
  if (linked.length === 0) return { x: 0, y: 0 };
  const cx = linked.reduce((s, b) => s + b.x + b.width / 2, 0) / linked.length;
  const top = Math.min(...linked.map((b) => b.y));
  return { x: cx - width / 2, y: top - gap };
}

/** The data of a namespace node of the class canvas (`NamespaceNode.svelte`). */
export type NamespaceData = { name: string; mode: "node" | "area"; kind: GroupBy; depth?: number };
