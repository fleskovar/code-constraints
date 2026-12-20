// The three lines of the class diagram, in UML notation. The canvas
// (`ClassDiagramFlow`), the legend and the key of a walkthrough
// (`LineKey.svelte`) draw them from here, so the three always agree.
//
//   inherits   solid, dark, hollow triangle at the base       (generalization)
//   holds      solid, grey, open arrow: a field has the type  (association)
//   uses       dashed, grey, open arrow: only methods use it  (dependency)

export type LineKind = "inherits" | "holds" | "uses";

export const LINE_KINDS: readonly LineKind[] = ["inherits", "holds", "uses"];

export const LINE_COLOR: Record<LineKind, string> = {
  inherits: "#334155",
  holds: "#94a3b8",
  uses: "#94a3b8",
};

export const LINE_WIDTH: Record<LineKind, number> = { inherits: 1.8, holds: 1.2, uses: 1.2 };

export const USES_DASH = "6 4";

export const LINE_LABEL: Record<LineKind, string> = {
  inherits: "inherits from",
  holds: "has a field of",
  uses: "uses",
};

export const LINE_HINT: Record<LineKind, string> = {
  inherits: "The triangle is at the base class (or the interface) of the class at the other end.",
  holds: "A field of the class at the start has the type at the arrow.",
  uses: "Only methods use the type at the arrow: a parameter, a return value or the body.",
};

/** The kind of a line of the class graph. A payload with no `holds` is a solid line, as before. */
export function lineKind(kind: string | undefined, holds: boolean | undefined): LineKind {
  return kind === "inheritance" ? "inherits" : holds === false ? "uses" : "holds";
}

/** The SVG style of a line. `color` and `width` replace the defaults (a highlight, a group). */
export function lineStyle(kind: LineKind, color?: string, width?: number): string {
  const dash = kind === "uses" ? `;stroke-dasharray:${USES_DASH}` : "";
  return `stroke:${color ?? LINE_COLOR[kind]};stroke-width:${width ?? LINE_WIDTH[kind]}${dash}`;
}
