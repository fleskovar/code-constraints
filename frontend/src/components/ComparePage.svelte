<script lang="ts">
  // The Compare page: the change from one model to another. It is the only page that
  // colours a class diagram, so a diagram elsewhere always shows one model.
  import { api, type ProjectInfo, type XmiInfo } from "../lib/api";
  import type { Side } from "../lib/assets";
  import { setPendingFocus } from "../lib/state/diagram.svelte";
  import { applyWorkspaceState } from "../lib/views";
  import DiagramViewer from "./DiagramViewer.svelte";
  import ModelBar from "./ModelBar.svelte";

  let {
    project,
    show,
    against,
    stamp = 0,
    focus = $bindable(null),
    onselect,
    onopen,
    ondecided,
  }: {
    project: ProjectInfo;
    /** The new model and the original model, as model references. */
    show: string;
    against: string;
    /** A new value reads the models again: the code or a plan changed. */
    stamp?: string | number;
    /** The classes to show, by qualified name: those of a proposal. */
    focus?: string[] | null;
    /** Compare two other models. `exact` keeps the order that the user chose. */
    onselect: (show: string, against: string, exact?: boolean) => void;
    /** Show one model alone, on the Diagrams page. */
    onopen: (ref: string) => void;
    ondecided: (decision: "accepted" | "dismissed") => void;
  } = $props();

  let side = $state<Side>("changes");
  let frame = $state<XmiInfo | null>(null);
  let pair = ""; // the pair that `frame` shows
  let busy = $state(false);
  let error = $state("");
  // The diagrams of this pair, so a switch of the side is immediate.
  const frames = new Map<string, XmiInfo>();
  let loadId = 0;

  $effect(() => {
    const now = `${show}|${against}|${stamp}`;
    if (!show || !against) {
      frame = null;
      return;
    }
    if (now !== pair) {
      // Another pair: the canvas of the old one must not stay under the new names.
      if (!pair.startsWith(`${show}|${against}|`)) {
        frame = null;
        side = "changes";
      }
      pair = now;
      frames.clear();
    }
    void load(side === "before" ? against : show, side === "changes" ? against : "");
  });

  async function load(ref: string, vs: string) {
    const id = ++loadId;
    const key = `${ref}|${vs}`;
    error = "";
    busy = true;
    try {
      const next = frames.get(key) ?? (await api.showModel(project.id, ref, vs));
      if (id !== loadId) return;
      frames.set(key, next);
      if (!frame) applyWorkspaceState(null);
      if (focus) setPendingFocus(focus);
      focus = null;
      frame = next;
    } catch (e) {
      if (id === loadId) {
        error = (e as Error).message;
        frame = null;
      }
    } finally {
      if (id === loadId) busy = false;
    }
  }
</script>

<div class="compare">
  <ModelBar
    {project}
    {show}
    {against}
    {busy}
    {error}
    {side}
    diff={side === "changes" ? frame : null}
    {onselect}
    onside={(s) => (side = s)}
    onswap={() => onselect(against, show, true)}
    {onopen}
    {ondecided}
  />
  <div class="canvas">
    {#if frame}
      <DiagramViewer xmi={frame} />
    {:else if !busy && !error}
      <p class="hint">Choose two models to compare: for example a snapshot and the code of today.</p>
    {/if}
  </div>
</div>

<style>
  .compare {
    display: flex;
    flex-direction: column;
    height: 100%;
  }
  .canvas {
    flex: 1;
    min-height: 0;
  }
  .hint {
    color: var(--muted);
    padding: 1.5rem;
    text-align: center;
  }
</style>
