<script lang="ts" module>
  // The props of a canvas that a person only reads (a step of a review): nothing on
  // it connects or goes away. A drag moves a box, and a click selects it, also when
  // the hand moves a little.
  export const READING = {
    nodeDragThreshold: 4,
    nodeClickDistance: 4,
    nodesConnectable: false,
    selectionKey: null,
    deleteKey: null,
    disableKeyboardA11y: true,
    onlyRenderVisibleElements: false, // the view needs the size of each node
  } as const;
</script>

<script lang="ts">
  // Puts the diagram of a step in view: after SvelteFlow measured the nodes, on
  // each step, and when the canvas gets another size. Goes inside SvelteFlowProvider.
  import { tick } from "svelte";
  import { useNodesInitialized, useSvelteFlow, useViewport } from "@xyflow/svelte";
  import { diagramState } from "../../lib/state/diagram.svelte";
  import { openStep, review } from "../../lib/state/review.svelte";
  import { boxOf, READABLE, readingView, type View } from "../../lib/walkthrough";

  const ready = useNodesInitialized();
  const viewport = useViewport();
  const { setViewport } = useSvelteFlow();

  let root = $state<HTMLElement>();
  let set = $state.raw<View | null>(null);
  // The reader moved the canvas or a box: one button brings all of it back.
  const moved = $derived.by(() => {
    if (diagramState.nodePositions.size) return true;
    const now = viewport.current;
    return !!set && Math.abs(now.x - set.x) + Math.abs(now.y - set.y) + Math.abs(now.zoom - set.zoom) * 100 > 1;
  });

  function fit() {
    const pane = root?.closest(".flow-wrap")?.querySelector(".svelte-flow");
    const layer = pane?.querySelector(".svelte-flow__viewport");
    const here = pane?.getBoundingClientRect();
    if (!pane || !layer || !here?.width || !here.height) return;
    // The view on the screen, and not the one in the store: that one can be newer.
    const { a, e, f } = new DOMMatrix(getComputedStyle(layer).transform);
    const now = { x: e, y: f, zoom: a };
    // A lifeline, a turned diamond and a line go outside of the boxes of the nodes.
    const drawn = ".svelte-flow__node, .svelte-flow__node *, .svelte-flow__edge-path, .svelte-flow__edge-label";
    const all = boxOf(pane.querySelectorAll(drawn), here, now);
    const wanted = openStep()?.marks ?? [];
    if (!all) return;
    // A member goes with its class, so its name shows too. Not in a class that is
    // higher than the page: the member is then out of view.
    const marks = [...(wanted.length ? pane.querySelectorAll(wanted.join(",")) : [])].map((m) => {
      const box = m.closest(".svelte-flow__node");
      return box && (box.getBoundingClientRect().height / now.zoom) * READABLE < here.height ? box : m;
    });
    set = readingView(all, boxOf(marks, here, now), here);
    void setViewport(set);
  }

  async function reset() {
    diagramState.nodePositions = new Map();
    await tick();
    fit();
  }

  // The step and the size of the last fit. A box that moves is measured again, and
  // the view must stay then.
  let fitted = "";
  $effect(() => {
    const step = review.step;
    // Watch the canvas that `fit` measures: a strip under it (the key of the
    // lines) makes the canvas smaller while the frame keeps its size.
    const wrap = root?.closest(".flow-wrap");
    const pane = wrap?.querySelector(".svelte-flow") ?? wrap;
    if (!ready.current || !pane) return;
    // The first call comes at once.
    const size = new ResizeObserver(([{ contentRect: r }]) => {
      const now = `${step} ${r.width} ${r.height}`;
      if (now !== fitted) requestAnimationFrame(fit);
      fitted = now;
    });
    size.observe(pane);
    return () => size.disconnect();
  });
</script>

<div bind:this={root}>
  {#if moved}<button onclick={reset}>Reset the view</button>{/if}
</div>

<style>
  div {
    position: absolute;
    right: 0.75rem;
    bottom: 0.75rem;
    z-index: 5;
  }
  button {
    font: inherit;
    font-size: 0.82rem;
    padding: 0.25rem 0.7rem;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--surface);
    cursor: pointer;
  }
  :global(.reading .svelte-flow__handle) {
    opacity: 0;
    pointer-events: none;
  }
  :global(.reading .svelte-flow__edge) {
    pointer-events: none;
  }
</style>
