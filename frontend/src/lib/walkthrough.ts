// The steps of a review (`ShownStep` in web/review.py) on the page of the reader
// (ReviewPage): the colours that link the text to the diagram and to the code, the
// classes of a step, the folds of the code, and the view that a canvas starts with.
// Self-check: node src/lib/walkthrough.check.ts
import type { ClassGraph, ModelChoice, PastReview, ReviewStep } from "./api";

/** The diagram of a step, in `data-diagram`. The selectors start with it. The
 *  twin is `_mark` in web/review.py. */
export function diagramKey(diagram: string, target = ""): string {
  return `${diagram}:${diagram === "architecture" ? "" : target}`;
}

/** The day of a time, on the clock of the user. The files hold UTC. */
export const day = (iso: string): string => new Date(iso).toLocaleDateString("sv");

/** What a step shows. Steps in a row with the same view are paragraphs about
 *  one diagram: the canvas stays and only the marks move. */
export function viewOf(s: ReviewStep): string {
  return JSON.stringify([s.diagram, s.model, s.against ?? "", s.target, s.focus, s.lines ?? ""]);
}

/** The plans that the steps show and that still wait for a decision. */
export function plansOf(steps: ReviewStep[], waiting: ModelChoice[]): ModelChoice[] {
  return waiting.filter((m) => steps.some((s) => s.model === m.ref));
}

/** What a list says about one of the last reviews. */
export function outcomeOf(r: Pick<PastReview, "answered" | "decisions">): string {
  const all = Object.values(r.decisions);
  if (all.includes("accepted")) return "approved";
  if (all.length) return "dismissed";
  return r.answered ? "answered" : "no answer";
}

// The colours of one step, `MAX_TINTS` of them (web/review.py). Not green, yellow or
// red: those are the colours of a comparison.
const TINTS = ["#7c3aed", "#0e7490", "#be185d", "#c2410c", "#1d4ed8"];
export const tintOf = (n: number): string => TINTS[n % TINTS.length];

/** The style sheet that marks the elements: an outline on an HTML element, a
 *  colour on a line or a box of an SVG. `:not(#_)` only adds weight, so a mark
 *  is also visible on the colours of a comparison. */
export function markCss(marks: string[], tints: number[] = []): string {
  const groups = new Map<string, string[]>();
  marks.forEach((m, i) => {
    const tint = tintOf(tints[i] ?? 0);
    groups.set(tint, [...(groups.get(tint) ?? []), m]);
  });
  return [...groups]
    .map(([tint, list]) => {
      const marked = `:is(${list.join(", ")}):not(#_)`;
      return `
${marked}:not(svg *) { outline: 3px solid ${tint}; outline-offset: 2px; border-radius: 4px; }
${marked}:is(line, path), ${marked} :is(rect, .svelte-flow__edge-path) {
  stroke: ${tint} !important; stroke-width: 3.5px !important;
}`;
    })
    .join("");
}

/** A text in parts of [text, colour]. A name in backticks is code: with the colour of
 *  what it names on the page (`refs`), or -1. Plain text has no colour. */
export function textParts(text: string, refs: Record<string, number>): [string, number | null][] {
  return text.split(/`([^`\n]+)`/).flatMap((part, i): [string, number | null][] =>
    part ? [[part, i % 2 ? (refs[part.split(/\s+/).join(" ").trim()] ?? -1) : null]] : [],
  );
}

/** The order of a step: a text, or some extracts in a row. */
export function blocksOf(body: (string | number)[]): (string | number[])[] {
  const out: (string | number[])[] = [];
  for (const one of body) {
    const last = out.at(-1);
    if (typeof one === "string") out.push(one);
    else if (Array.isArray(last)) last.push(one);
    else out.push([one]);
  }
  return out;
}

/** The step whose classes give the places for the class diagram of `steps[at]`. A
 *  story adds classes from step to step: the last one that only adds has them all,
 *  so a class keeps its place while the diagram grows. Other diagrams in between do
 *  not end the story. */
export function frameOf(steps: ReviewStep[], at: number): number {
  const has = (big: string[], name: string) => big.includes(name) || big.includes(memberOf(name)[0]);
  let last = at;
  for (let i = at + 1; i < steps.length; i++) {
    if (steps[i].diagram !== "class") continue;
    const { focus } = steps[i];
    const grows = focus.length === 0 || (steps[last].focus.length > 0 && steps[last].focus.every((f) => has(focus, f)));
    if (!grows) break;
    last = i;
  }
  return last;
}

/** The class of `pkg.Class.settle(amount)`, and its member. */
function memberOf(name: string): [string, string] {
  const bare = name.replace(/\(.*\)$/, "");
  const dot = bare.lastIndexOf(".");
  return [bare.slice(0, Math.max(0, dot)), bare.slice(dot + 1)];
}

/** The classes of `focus`, and the lines between them. `Class.member` shows the class
 *  with that member only, and `hidden` counts the other ones. The full model stays
 *  on the server: the page lays out only what the step is about. The twin is
 *  `_shown_members` in web/review.py. */
export function focused(graph: ClassGraph, focus: string[]): ClassGraph {
  const wanted = new Set(focus);
  const parts = new Map<string, Set<string>>();
  for (const [owner, member] of focus.map(memberOf)) parts.set(owner, (parts.get(owner) ?? new Set()).add(member));
  const nodes = graph.nodes.flatMap((n) => {
    if (wanted.has(n.qualifiedName) || wanted.has(n.name)) return [n];
    const some = new Set([...(parts.get(n.qualifiedName) ?? []), ...(parts.get(n.name) ?? [])]);
    if (some.size === 0) return [];
    const attributes = n.attributes.filter((m) => some.has(m.name));
    const operations = n.operations.filter((m) => some.has(m.name));
    const hidden = n.attributes.length + n.operations.length - attributes.length - operations.length;
    return [{ ...n, attributes, operations, hidden }];
  });
  if (nodes.length === 0) return graph;
  const ids = new Set(nodes.map((n) => n.id));
  return { ...graph, nodes, edges: graph.edges.filter((e) => ids.has(e.source) && ids.has(e.target)) };
}

/** The lines of an extract, in blocks. A long extract hides what is far from a
 *  mark, and keeps its first line: that one names the function. */
export function foldRows(marked: boolean[]): { from: number; to: number; hidden: boolean }[] {
  const n = marked.length;
  if (n <= 24 || !marked.includes(true)) return [{ from: 0, to: n, hidden: false }];
  const near = marked.map((_, i) => i === 0 || marked.slice(Math.max(0, i - 3), i + 4).includes(true));
  const out: { from: number; to: number; hidden: boolean }[] = [];
  for (let from = 0; from < n; ) {
    let to = from + 1;
    while (to < n && near[to] === near[from]) to += 1;
    // A fold costs a line too: it is not for some lines.
    const hidden = !near[from] && to - from > 3;
    const last = out.at(-1);
    if (last && !last.hidden && !hidden) last.to = to;
    else out.push({ from, to, hidden });
    from = to;
  }
  return out;
}

export interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface View {
  x: number;
  y: number;
  zoom: number;
}

const MARGIN = 28;
// Below SHAPE a diagram is a grey spot, and below READABLE its text is hard to read.
// Above AROUND, a mark in a large diagram loses what is around it. Above CLOSE, two
// boxes fill the page.
const SHAPE = 0.45;
export const READABLE = 0.7;
const AROUND = 0.9;
const CLOSE = 1.25;

/** The view of a canvas for a reader. All of the diagram, when its text is then
 *  large enough to read. Else the marked elements, with no empty space where the
 *  diagram has more. `all` and `marks` are in the units of the diagram. */
export function readingView(all: Box, marks: Box | null, pane: { width: number; height: number }): View {
  const wide = (b: Box) => (pane.width - 2 * MARGIN) / b.width;
  const high = (b: Box) => (pane.height - 2 * MARGIN) / b.height;
  const whole = Math.min(wide(all), high(all));
  let zoom = whole;
  let on = all;
  if (whole < READABLE && marks) {
    on = marks;
    zoom = Math.max(READABLE, Math.min(AROUND, wide(marks), high(marks)));
  } else if (whole < READABLE && wide(all) >= READABLE) zoom = Math.min(1, wide(all)); // a long one: read it from the top
  else if (whole < SHAPE) zoom = READABLE; // a large one: read it from the top left
  zoom = Math.max(0.1, Math.min(CLOSE, zoom));
  const place = (from: number, size: number, start: number, total: number, room: number) => {
    if (total * zoom + 2 * MARGIN <= room + 1) return (room - total * zoom) / 2 - start * zoom;
    const at = size * zoom + 2 * MARGIN <= room ? (room - size * zoom) / 2 - from * zoom : MARGIN - from * zoom;
    return Math.min(MARGIN - start * zoom, Math.max(room - MARGIN - (start + total) * zoom, at));
  };
  return {
    x: place(on.x, on.width, all.x, all.width, pane.width),
    y: place(on.y, on.height, all.y, all.height, pane.height),
    zoom,
  };
}

/** The box around some elements, in the units of the diagram. `now` is the view
 *  that they show in, and `pane` the canvas. */
export function boxOf(elements: Iterable<Element>, pane: DOMRect, now: View): Box | null {
  const rects = [...elements].map((e) => e.getBoundingClientRect());
  if (rects.length === 0) return null;
  const x = Math.min(...rects.map((r) => r.left)) - pane.left;
  const y = Math.min(...rects.map((r) => r.top)) - pane.top;
  const right = Math.max(...rects.map((r) => r.right)) - pane.left;
  const bottom = Math.max(...rects.map((r) => r.bottom)) - pane.top;
  return {
    x: (x - now.x) / now.zoom,
    y: (y - now.y) / now.zoom,
    width: Math.max(1, right - x) / now.zoom,
    height: Math.max(1, bottom - y) / now.zoom,
  };
}
