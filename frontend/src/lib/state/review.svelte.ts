// The review that an agent shows (`cdec show`, `cdec_show`) and the saved
// walkthrough that is open. ReviewPage draws them; App opens the page. This
// module holds the step on the page and asks the server for a new push.
import { api, type Review, type ReviewStep, type WalkthroughDocument } from "../api";

const POLL_MS = 2000;
// Names this tab, so the server knows that it needs no second one.
const TAB = Math.random().toString(36).slice(2);

export const review = $state<{
  data: Review | null;
  /** The saved walkthrough on the page. The review of the agent waits in `data`. */
  doc: WalkthroughDocument | null;
  /** The step on the page, from 1. In a live review, one more is the page with the answers. */
  step: number;
  /** The lines of the code that the user selected, for a comment. */
  lines: { file: string; at: string; from: number; to: number } | null;
  /** A push came while the user was busy: a banner offers it. */
  missed: boolean;
}>({ data: null, doc: null, step: 1, lines: null, missed: false });

/** Keep the reference when nothing changed, so a poll does not render again. */
export function setReview(next: Review | null): void {
  if (JSON.stringify(next) !== JSON.stringify($state.snapshot(review.data))) review.data = next;
}

/** The step that the page shows. */
export function openStep(): ReviewStep | undefined {
  return (review.doc ?? review.data)?.steps[review.step - 1];
}

// Where the user was in the review of the agent when the document opened.
let waiting = 1;

/** Show a step of a saved walkthrough. */
export function enterDocument(doc: WalkthroughDocument, step: number): void {
  if (!review.doc) waiting = review.step;
  Object.assign(review, { doc, step: Math.max(1, Math.min(step, doc.steps.length)), lines: null });
}

/** Give the page back to the review of the agent. */
export function leaveDocument(): void {
  if (review.doc) Object.assign(review, { doc: null, lines: null, step: waiting });
}

/** The step that a push shows: the one it names, or the one the user is on. A new
 *  version of a walkthrough that the user finished starts again. */
export function stepOf(r: Review): number {
  if (r.step) return r.step;
  return review.step <= r.steps.length ? review.step : 1;
}

/** Poll the review of a project. `onPush` runs for each push after the first
 *  answer: an old review must not take the user to a page by itself. Returns
 *  the function that stops the poll. */
export function followReview(projectId: string, onPush: () => void): () => void {
  Object.assign(review, { data: null, doc: null, step: 1, lines: null, missed: false });
  let stopped = false;
  let seen: number | null = null;
  const ask = async () => {
    const next = await api.review(projectId, TAB).catch(() => undefined);
    if (stopped || next === undefined) return; // the server is away for a moment
    setReview(next);
    const pushed = seen !== null && (next?.seq ?? 0) > seen;
    seen = next?.seq ?? 0;
    if (pushed) onPush();
  };
  void ask();
  const timer = setInterval(ask, POLL_MS);
  const leave = () => api.leaveReview(projectId, TAB);
  window.addEventListener("pagehide", leave);
  return () => {
    stopped = true;
    clearInterval(timer);
    window.removeEventListener("pagehide", leave);
    leave();
    review.data = review.doc = null;
  };
}
