// Run dagre over a SvelteFlow node/edge set and return positions.
//
// Pure function — no Svelte / React dependency. The class canvas calls this
// once on first load to seed positions; further drags are tracked by
// SvelteFlow's own state.

import Dagre from "@dagrejs/dagre";

export interface LayoutNode {
  id: string;
  width: number;
  height: number;
}

export interface LayoutEdge {
  source: string;
  target: string;
  // Higher-weight edges are kept shorter and straighter by dagre's ranker, so
  // weighting inheritance above association makes the generalization hierarchy
  // drive the vertical layout. Both default to 1 (dagre's own defaults).
  weight?: number;
  minlen?: number;
}

export interface LayoutOptions {
  direction?: "TB" | "BT" | "LR" | "RL";
  nodeSep?: number;
  rankSep?: number;
  /** "top" puts the top edges of one level on one line (the class canvas).
   *  The default centres each level, as dagre does. */
  align?: "top" | "center";
}

type Pos = { x: number; y: number };

// Above this many edges, dagre skips its crossing-reduction sweeps. On the
// 576-class project (2763 edges) they took 27 of 39 s.
// ponytail: a fixed threshold; the upgrade is a layout in a Web Worker.
const LARGE_EDGE_COUNT = 1000;

/** Lay out with dagre. Each connected piece of the graph is laid out alone,
 *  then the pieces are packed into rows. Without this, dagre puts every
 *  piece in one row: with only the inheritance lines of a large project, that
 *  row was 128 000 px wide. Edges to an unknown node are ignored. */
export function layoutNodes(
  nodes: LayoutNode[],
  edges: LayoutEdge[],
  opts: LayoutOptions = {},
): Map<string, Pos> {
  const known = new Set(nodes.map((n) => n.id));
  const real = edges.filter((e) => known.has(e.source) && known.has(e.target));
  const root = pieceOf(nodes, real);
  const pieces = new Map<string, { nodes: LayoutNode[]; edges: LayoutEdge[] }>();
  for (const n of nodes) {
    const r = root(n.id);
    if (!pieces.has(r)) pieces.set(r, { nodes: [], edges: [] });
    pieces.get(r)!.nodes.push(n);
  }
  if (pieces.size <= 1) return layoutPiece(nodes, real, opts);
  for (const e of real) pieces.get(root(e.source))!.edges.push(e);
  // The largest pieces first, so the main hierarchy is at the top left. The
  // sort is stable: single classes stay in the order of the model (package).
  const laid = [...pieces.values()]
    .sort((a, b) => b.nodes.length - a.nodes.length)
    .map((p) => normalise(p.nodes, layoutPiece(p.nodes, p.edges, opts)));
  return packRows(laid, opts.nodeSep ?? 60, opts.rankSep ?? 100);
}

// A node with this many leaves gets them as a grid. A leaf is a node with one
// edge, from the leaf to that node: a derived class with no derived classes.
// MonoBehaviour had 118 of them, one row of 33 000 px.
const GRID_MIN = 6;

/** dagre for one connected piece. The leaves of a node with many of them go
 *  to dagre as one block, the size of their grid, so the block keeps its
 *  space and the first row of the grid stays on the level. */
function layoutPiece(nodes: LayoutNode[], edges: LayoutEdge[], opts: LayoutOptions): Map<string, Pos> {
  const degree = new Map<string, number>();
  for (const e of edges)
    for (const id of [e.source, e.target]) degree.set(id, (degree.get(id) ?? 0) + 1);
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const leaves = new Map<string, { list: LayoutNode[]; edge: LayoutEdge }>();
  for (const e of edges) {
    if (degree.get(e.source) !== 1 || degree.get(e.target)! < 2) continue;
    const entry = leaves.get(e.target) ?? { list: [], edge: e };
    entry.list.push(byId.get(e.source)!);
    leaves.set(e.target, entry);
  }
  const grids = [...leaves].filter(([, l]) => l.list.length >= GRID_MIN);
  if (grids.length === 0) return runDagre(nodes, edges, opts);

  const gap = opts.nodeSep ?? 60;
  const inGrid = new Set<string>();
  const blocks: LayoutNode[] = [];
  const blockEdges: LayoutEdge[] = [];
  const cells = new Map<string, Map<string, Pos>>();
  for (const [parent, { list, edge }] of grids) {
    // About twice as wide as high, in the order of the model.
    const cols = Math.ceil(Math.sqrt(list.length * 2));
    const local = new Map<string, Pos>();
    let y = 0, width = 0;
    for (let r = 0; r * cols < list.length; r++) {
      const row = list.slice(r * cols, (r + 1) * cols);
      let x = 0;
      for (const n of row) {
        local.set(n.id, { x, y });
        x += n.width + gap;
      }
      width = Math.max(width, x - gap);
      y += Math.max(...row.map((n) => n.height)) + gap;
    }
    const id = `\u0000grid:${parent}`;
    blocks.push({ id, width, height: y - gap });
    blockEdges.push({ ...edge, source: id });
    cells.set(id, local);
    for (const n of list) inGrid.add(n.id);
  }
  const pos = runDagre(
    [...nodes.filter((n) => !inGrid.has(n.id)), ...blocks],
    [...edges.filter((e) => !inGrid.has(e.source)), ...blockEdges],
    opts,
  );
  for (const [id, local] of cells) {
    const o = pos.get(id)!;
    pos.delete(id);
    for (const [leaf, p] of local) pos.set(leaf, { x: o.x + p.x, y: o.y + p.y });
  }
  return pos;
}

function runDagre(nodes: LayoutNode[], edges: LayoutEdge[], opts: LayoutOptions): Map<string, Pos> {
  const direction = opts.direction ?? "BT";
  const g = new Dagre.graphlib.Graph();
  g.setDefaultEdgeLabel(() => ({}));
  g.setGraph({
    rankdir: direction,
    nodesep: opts.nodeSep ?? 60,
    ranksep: opts.rankSep ?? 100,
    // dagre aligns before it flips the axis, so for BT its "bottom" is the
    // top edge on the screen.
    rankalign:
      opts.align !== "top" ? undefined : direction === "BT" ? "bottom" : "top",
  });
  for (const n of nodes) g.setNode(n.id, { width: n.width, height: n.height });
  for (const e of edges) {
    g.setEdge(e.source, e.target, { weight: e.weight ?? 1, minlen: e.minlen ?? 1 });
  }
  Dagre.layout(g, { disableOptimalOrderHeuristic: edges.length > LARGE_EDGE_COUNT });
  const positions = new Map<string, Pos>();
  for (const n of nodes) {
    const laid = g.node(n.id);
    // dagre returns the centre — SvelteFlow expects the top-left.
    if (laid) positions.set(n.id, { x: laid.x - n.width / 2, y: laid.y - n.height / 2 });
  }
  return positions;
}

/** Union-find over the edges: `root(id)` names the piece of a node. */
function pieceOf(nodes: LayoutNode[], edges: LayoutEdge[]): (id: string) => string {
  const parent = new Map(nodes.map((n) => [n.id, n.id]));
  const root = (id: string): string => {
    const p = parent.get(id)!;
    if (p === id) return id;
    const r = root(p);
    parent.set(id, r);
    return r;
  };
  for (const e of edges) parent.set(root(e.source), root(e.target));
  return root;
}

interface Laid {
  pos: Map<string, Pos>;
  width: number;
  height: number;
}

/** Move a laid-out piece to (0, 0) and measure it. */
function normalise(nodes: LayoutNode[], pos: Map<string, Pos>): Laid {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const n of nodes) {
    const p = pos.get(n.id)!;
    x0 = Math.min(x0, p.x);
    y0 = Math.min(y0, p.y);
    x1 = Math.max(x1, p.x + n.width);
    y1 = Math.max(y1, p.y + n.height);
  }
  for (const [id, p] of pos) pos.set(id, { x: p.x - x0, y: p.y - y0 });
  return { pos, width: x1 - x0, height: y1 - y0 };
}

/** Put the pieces left to right in rows, about 1.6 times wider than high.
 *  ponytail: shelf packing leaves the space under a tall piece empty; the
 *  upgrade is skyline packing. */
function packRows(laid: Laid[], gapX: number, gapY: number): Map<string, Pos> {
  const area = laid.reduce((s, l) => s + (l.width + gapX) * (l.height + gapY), 0);
  const rowWidth = Math.max(Math.sqrt(area * 1.6), ...laid.map((l) => l.width));
  const out = new Map<string, Pos>();
  let x = 0, y = 0, rowHeight = 0;
  for (const l of laid) {
    if (x > 0 && x + l.width > rowWidth) {
      x = 0;
      y += rowHeight + gapY;
      rowHeight = 0;
    }
    for (const [id, p] of l.pos) out.set(id, { x: p.x + x, y: p.y + y });
    x += l.width + gapX;
    rowHeight = Math.max(rowHeight, l.height);
  }
  return out;
}

/** Keep the nodes of one group together: lay out each group alone, then the
 *  groups as boxes, with one edge for each pair of groups. `groups` maps a
 *  node id to its chain of groups, outermost first (`groupChain`); a node with
 *  no group is a box of its own. A group inside a group is laid out the same
 *  way, one level down, so the depth has no limit. `frame` is the space of the
 *  area around a group: `pad` on each side and `header` more on top.
 *  dagre has a compound mode for this, but on a 576-class project it threw
 *  ("Not possible to find intersection inside of the rectangle") after 50 s. */
export function layoutGroups(
  nodes: LayoutNode[],
  edges: LayoutEdge[],
  groups: Map<string, string[]>,
  opts: LayoutOptions = {},
  frame: { pad: number; header: number } = { pad: 0, header: 0 },
): Map<string, { x: number; y: number }> {
  return layoutLevel(nodes, edges, groups, 0, opts, frame).pos;
}

// A group key cannot be a node id.
const GROUP = "\u0000group:";

function layoutLevel(
  nodes: LayoutNode[],
  edges: LayoutEdge[],
  groups: Map<string, string[]>,
  depth: number,
  opts: LayoutOptions,
  frame: { pad: number; header: number },
): Laid {
  const keyOf = (id: string) => {
    const g = groups.get(id)?.[depth];
    return g === undefined ? id : GROUP + g;
  };
  const members = new Map<string, LayoutNode[]>();
  for (const n of nodes) {
    const k = keyOf(n.id);
    members.set(k, [...(members.get(k) ?? []), n]);
  }
  const local = new Map<string, { pos: Map<string, Pos>; dx: number; dy: number }>();
  const boxes: LayoutNode[] = [];
  for (const [k, list] of members) {
    if (!k.startsWith(GROUP)) {
      boxes.push(list[0]);
      local.set(k, { pos: new Map([[k, { x: 0, y: 0 }]]), dx: 0, dy: 0 });
      continue;
    }
    const ids = new Set(list.map((n) => n.id));
    const inner = edges.filter((e) => ids.has(e.source) && ids.has(e.target));
    const l = layoutLevel(list, inner, groups, depth + 1, opts, frame);
    boxes.push({ id: k, width: l.width + 2 * frame.pad, height: l.height + 2 * frame.pad + frame.header });
    local.set(k, { pos: l.pos, dx: frame.pad, dy: frame.pad + frame.header });
  }
  const between = new Map<string, LayoutEdge>();
  for (const e of edges) {
    const source = keyOf(e.source);
    const target = keyOf(e.target);
    if (source === target) continue;
    const key = `${source}\u0000${target}`;
    const w = (between.get(key)?.weight ?? 0) + (e.weight ?? 1);
    between.set(key, { source, target, weight: w });
  }
  const top = layoutNodes(boxes, [...between.values()], opts);
  // Measure the boxes, not the nodes: the frame of a group is outside its nodes.
  const { width, height } = normalise(boxes, top);
  const pos = new Map<string, Pos>();
  for (const [k, l] of local) {
    const o = top.get(k)!;
    for (const [id, p] of l.pos) pos.set(id, { x: p.x + o.x + l.dx, y: p.y + o.y + l.dy });
  }
  return { pos, width, height };
}

/** Each line whose target is above its source leaves at the top of the source, for
 *  the handles `up` and `up-t` of a node. From the default handles it goes around
 *  both boxes, and it looks like a loop. */
export function upward<E extends LayoutEdge>(edges: E[], nodes: { id: string; position: Pos }[]): E[] {
  const y = new Map(nodes.map((n) => [n.id, n.position.y]));
  return edges.map((e) =>
    (y.get(e.target) ?? 0) < (y.get(e.source) ?? 0) ? { ...e, sourceHandle: "up", targetHandle: "up-t" } : e,
  );
}
