// The views of the class diagram, in this tab. A change that the user did not save
// stays here while another view is open, so a click in the tree loses no work.

/** What the canvas shows of one class diagram. The set and the map are replaced and
 *  never changed in place, so a draft keeps them as they are. */
export interface ViewDraft {
  visible: Set<string> | null;
  positions: Map<string, { x: number; y: number }>;
  moved: boolean;
}

export const classViews = $state<{
  /** `viewKey` -> the changes that are not saved. */
  drafts: Record<string, ViewDraft>;
  /** `viewKey` of a default view -> where its classes are. */
  homes: Record<string, ViewDraft["positions"]>;
}>({ drafts: {}, homes: {} });

/** One view of one model of one project. */
export const viewKey = (projectId: string, ref: string, view = "") => `${projectId}|${ref}|${view}`;

export function dropDraft(key: string): void {
  delete classViews.drafts[key];
}
