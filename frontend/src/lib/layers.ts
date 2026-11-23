// Sub-layers. A dotted layer name is a sub-layer: `domain.billing.tax` is in
// `domain.billing`, which is in `domain`. The depth has no limit. A class is in
// its own layer and in each layer above it.
// `within` and `governingLayer` are the twins of the functions in
// `src/code_constraints/lint/rules/layer_dependencies.py`. Change both.
// Pure, so `layers.check.ts` can run it under plain Node.

import type { GroupBy } from "./namespaces";

/** True when `layer` is `scope` or a sub-layer of it. */
export function within(layer: string, scope: string): boolean {
  return layer === scope || layer.startsWith(scope + ".");
}

/** The most specific key of the `allow` matrix that holds `layer`: the key
 *  whose rule governs the classes of the layer. null when no key holds it. */
export function governingLayer(layer: string, keys: Iterable<string>): string | null {
  let best: string | null = null;
  for (const k of keys) if (within(layer, k) && (best === null || k.length > best.length)) best = k;
  return best;
}

/** The layer and each layer above it, outermost first:
 *  `a.b.c` → [`a`, `a.b`, `a.b.c`]. */
export function layerChain(layer: string): string[] {
  if (!layer) return [];
  const parts = layer.split(".");
  return parts.map((_, i) => parts.slice(0, i + 1).join("."));
}

/** The areas that hold a class of `group` on the canvas, outermost first. A
 *  sub-layer is an area inside the area of its layer, so the chain is each
 *  layer above it. A namespace is one area. */
export function groupChain(group: string, by: GroupBy): string[] {
  if (!group) return [];
  return by === "layer" ? layerChain(group) : [group];
}

/** The last part of a layer name: `billing` for `domain.billing`. */
export const layerLeaf = (layer: string): string => layer.slice(layer.lastIndexOf(".") + 1);

/** One layer of the tree. `own` holds the items of this layer, `all` also
 *  the items of its sub-layers. A layer that only holds sub-layers has no
 *  own item. */
export interface LayerBranch<T> {
  name: string;
  label: string;
  own: T[];
  all: T[];
  children: LayerBranch<T>[];
}

/** The layers as a tree, sorted by name on each level. A layer above a
 *  sub-layer is in the tree also when no item has it. */
export function layerTree<T>(layers: { name: string; items: T[] }[]): LayerBranch<T>[] {
  const branches = new Map<string, LayerBranch<T>>();
  const roots: LayerBranch<T>[] = [];
  const branch = (name: string): LayerBranch<T> => {
    let b = branches.get(name);
    if (b) return b;
    b = { name, label: layerLeaf(name), own: [], all: [], children: [] };
    branches.set(name, b);
    const dot = name.lastIndexOf(".");
    (dot < 0 ? roots : branch(name.slice(0, dot)).children).push(b);
    return b;
  };
  for (const { name, items } of layers) {
    branch(name).own.push(...items);
    for (const up of layerChain(name)) branch(up).all.push(...items);
  }
  const sort = (list: LayerBranch<T>[]) => {
    list.sort((a, b) => a.name.localeCompare(b.name));
    for (const b of list) sort(b.children);
  };
  sort(roots);
  return roots;
}
