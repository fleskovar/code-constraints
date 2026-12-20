import type { Node } from "@xyflow/svelte";
import type { ClassGraphNode } from "../../lib/api";
import { classSize } from "../../lib/nodeSize";
import { originMark, ruleBadgeLabel, rulePresentation } from "../../lib/rules";

// Optional per-node highlight hints set only by the edge-focus popup: which
// rows of this node participate in the focused edge. Absent on the main canvas.
export interface EdgeHighlight {
  /** Attribute signatures to emphasise. */
  highlightAttributes?: string[];
  /** Operation signatures to emphasise. */
  highlightOperations?: string[];
  /** Emphasise the header (the edge comes from an inheritance base). */
  highlightHeader?: boolean;
}

// SvelteFlow requires node data to extend Record<string, unknown>.
// ClassGraphNode has a known shape but at runtime its plain-object values
// satisfy that constraint — we intersect for the typing seam.
export type ClassNodeData = ClassGraphNode & EdgeHighlight & Record<string, unknown>;
export type ClassFlowNode = Node<ClassNodeData, "class">;

/** The size of the box of a class (ClassNode), for the layout. */
export function sizeOfClass(c: ClassGraphNode, attributes = true, operations = true) {
  return classSize({
    name: c.name,
    tagged: c.kind !== "class",
    badges: (c.rules ?? []).map((r) => ruleBadgeLabel(r) + originMark(r)),
    lists: [
      attributes ? c.attributes.map((a) => ({ text: `${a.name} : ${a.type}`, badges: [] })) : [],
      operations
        ? c.operations.map((o) => ({
            text: `${o.name}() : ${o.returnType}`,
            badges: (o.rules ?? []).map((r) => rulePresentation(r.name).label + originMark(r)),
          }))
        : [],
      c.hidden ? [{ text: `… ${c.hidden} more`, badges: [] }] : [],
    ],
  });
}
