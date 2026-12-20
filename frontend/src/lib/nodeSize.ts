// The size of a node box before it is on the screen. The layout runs before the
// browser draws the nodes, and a box is as wide as its longest line: a fixed width
// put a class with `CharacterStateTable<NpcState, NpcTickContext>` over the next one.
// The numbers are the ones in the styles of ClassNode and PackageNode.
// Self-check: node src/lib/nodeSize.check.ts

export type Measure = (text: string, font: string) => number;

const SANS = '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", sans-serif';
const MONO = "ui-monospace, SFMono-Regular, monospace";

let pen: CanvasRenderingContext2D | null = null;
export const textWidth: Measure = (text, font) => {
  pen ??= document.createElement("canvas").getContext("2d")!;
  if (pen.font !== font) pen.font = font;
  return pen.measureText(text).width;
};

export interface SizedClass {
  name: string;
  /** The line above the name, as «interface». */
  tagged: boolean;
  /** The badges under the name. */
  badges: string[];
  /** The lines of each list on the canvas, with the badges of a method. */
  lists: { text: string; badges: string[] }[][];
}

const LINE = 16.5;
const BORDER = 6;

export function classSize(c: SizedClass, measure: Measure = textWidth): { width: number; height: number } {
  const badges = (list: string[]) => list.reduce((w, b) => w + measure(b, `600 9px ${SANS}`) + 13, 0);
  const lists = c.lists.filter((l) => l.length);
  const widths = [
    measure(c.name, `600 11px ${SANS}`) + 20,
    badges(c.badges) + 20,
    // 16 is the sign of the visibility and the spaces, and 16 the padding.
    ...lists.flat().map((l) => measure(l.text, `11px ${SANS}`) + badges(l.badges) + 32),
  ];
  const header = 15 + LINE + (c.tagged ? 16 : 0) + (c.badges.length ? LINE : 0);
  return {
    width: Math.ceil(Math.max(180, ...widths.map((w) => w + BORDER))),
    height: Math.ceil(lists.reduce((h, l) => h + 9 + l.length * LINE, header)),
  };
}

export function packageSize(
  p: { name: string; parentQname?: string | null },
  measure: Measure = textWidth,
): { width: number; height: number } {
  const text = Math.max(measure(p.name, `600 11px ${SANS}`), measure(p.parentQname ?? "", `10px ${MONO}`));
  return { width: Math.ceil(Math.max(160, text + 24)), height: 80 };
}
