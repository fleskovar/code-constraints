// Shared UI state for the trait-conflict modal. Opened by clicking a red trait
// badge on a class node; the modal lists the declarations that disagree and the
// choices. cdec does not fix a conflict, so the modal changes nothing.

import type { TraitConflict } from "../api";

export const traitConflictPanel = $state<{ open: boolean; conflicts: TraitConflict[] }>({
  open: false,
  conflicts: [],
});

export function openTraitConflict(conflicts: TraitConflict[]): void {
  if (!conflicts.length) return;
  traitConflictPanel.conflicts = conflicts;
  traitConflictPanel.open = true;
}

export function closeTraitConflict(): void {
  traitConflictPanel.open = false;
  traitConflictPanel.conflicts = [];
}

/** The conflicts behind one badge: its tag, on the class or on one method. */
export function conflictsFor(
  conflicts: TraitConflict[] | undefined,
  element: string,
  tag: string,
): TraitConflict[] {
  return (conflicts ?? []).filter((c) => c.element === element && c.tag === tag);
}
