// Groups of reference lines on the class canvas (the "Reference lines" dialog
// of the Visibility card). A reference `source → target` leaves the class that
// holds the field (`source`) and goes into the type that it references
// (`target`), as the backend stores it. Inheritance lines are not references.

/** `out`: the references that leave the classes (their dependencies).
 *  `in`: the references that go into the classes (the classes that use them). */
export type RefDirection = "out" | "in" | "both";

export interface RefGroup {
  /** Stable node ids of the classes of the group. */
  classIds: string[];
  direction: RefDirection;
  /** A CSS colour for the lines of the group. */
  color: string;
}

/** The colours that new groups get, in order. */
export const REF_COLORS = ["#2563eb", "#dc2626", "#16a34a", "#d97706", "#9333ea", "#0891b2", "#db2777", "#65a30d"];

/** Whether the reference `source → target` is a line of `group`. */
export function inGroup(source: string, target: string, group: RefGroup): boolean {
  return (
    (group.direction !== "in" && group.classIds.includes(source)) ||
    (group.direction !== "out" && group.classIds.includes(target))
  );
}

/** How the canvas draws the reference `source → target`: in the colour of the
 *  first group that holds it, plain (`""`), or not at all (`null`). `only`
 *  hides the references of no group, but only while a group holds a class:
 *  empty groups must not empty the canvas. */
export function refStyle(source: string, target: string, groups: RefGroup[], only: boolean): string | null {
  const group = groups.find((g) => inGroup(source, target, g));
  if (group) return group.color;
  return only && groups.some((g) => g.classIds.length > 0) ? null : "";
}

/** The classes of the groups and the classes at the other end of their lines. */
export function refGroupClasses(
  edges: { source: string; target: string; kind?: string }[],
  groups: RefGroup[],
): Set<string> {
  const ids = new Set(groups.flatMap((g) => g.classIds));
  for (const e of edges)
    if (e.kind !== "inheritance" && groups.some((g) => inGroup(e.source, e.target, g))) {
      ids.add(e.source);
      ids.add(e.target);
    }
  return ids;
}
