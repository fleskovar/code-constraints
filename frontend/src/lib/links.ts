// The links between a walkthrough and the pages with the tools.
//
//   ?path=…&lang=…&codebase=…&review=1&step=3              a step of the live review
//   ?path=…&lang=…&codebase=…&walkthrough=<id>&step=3      a step of a saved walkthrough
//   ?path=…&…&explore=class&show=…&focus=…&from=review&from_step=3
//                                                          one diagram of that step, with
//                                                          all the tools, in a new tab
//
// `from` and `from_step` name the explanation that the explore tab came from, so the
// tab shows a link back to it, also after a reload. Self-check: `node src/lib/links.check.ts`.

export interface Where {
  path: string;
  lang: string;
  codebase: string;
}

/** `review`, or `walkthrough:<id>` for a saved walkthrough. */
export interface From {
  from: string;
  step: number;
}

/** What "Explore this diagram" opens: a model diagram, or a behaviour diagram. */
export interface Explore {
  diagram: string;
  target: string;
  show: string;
  against: string;
  focus: string[];
}

function base(where: Where): URLSearchParams {
  return new URLSearchParams({ path: where.path, lang: where.lang, codebase: where.codebase });
}

/** The query of a step of a walkthrough. */
export function readingLink(where: Where, from: From): string {
  const q = base(where);
  if (from.from.startsWith("walkthrough:")) q.set("walkthrough", from.from.slice("walkthrough:".length));
  else q.set("review", "1");
  q.set("step", String(from.step));
  return `?${q}`;
}

/** The query of the tab that explores one diagram of a step. */
export function exploreLink(where: Where, ask: Explore, from: From): string {
  const q = base(where);
  q.set("explore", ask.diagram);
  if (ask.target) q.set("target", ask.target);
  q.set("show", ask.show || "code");
  if (ask.against) q.set("against", ask.against);
  if (ask.focus.length) q.set("focus", ask.focus.join(","));
  return `?${q}&${fromQuery(from)}`;
}

/** `from=…&from_step=…`: the part of every URL of an explore tab. */
export function fromQuery(from: From): string {
  return new URLSearchParams({ from: from.from, from_step: String(from.step) }).toString();
}

export function parseExplore(q: URLSearchParams): Explore | null {
  const diagram = q.get("explore");
  if (!diagram) return null;
  return {
    diagram,
    target: q.get("target") ?? "",
    show: q.get("show") || "code",
    against: q.get("against") ?? "",
    focus: (q.get("focus") ?? "").split(",").map((s) => s.trim()).filter(Boolean),
  };
}

export function parseFrom(q: URLSearchParams): From | null {
  const from = q.get("from") ?? "";
  if (from !== "review" && !/^walkthrough:./.test(from)) return null;
  return { from, step: Math.max(1, Number(q.get("from_step")) || 1) };
}
