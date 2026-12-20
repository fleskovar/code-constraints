<script lang="ts">
  // A server-drawn diagram (the deterministic SVG of `cdec esd`, `cdec
  // components`, `cdec architecture`), made interactive. The SVG carries
  // `data-*` attributes on its steps, lanes, components, containers and
  // relations. A click reports the attributes of the element under the
  // pointer. `highlight` and `selected` are CSS selectors whose elements are
  // marked. `diff` marks what changed against an older version: selectors by
  // status (added, changed, removed). Drag to pan, wheel to zoom.
  import { tick } from "svelte";
  import { openStep } from "../../lib/state/review.svelte";
  import { boxOf, readingView } from "../../lib/walkthrough";

  let {
    svg,
    highlight = [],
    selected = [],
    diff = {},
    reading = false,
    onpick,
  }: {
    svg: string;
    highlight?: string[];
    selected?: string[];
    diff?: Partial<Record<"added" | "changed" | "removed", string[]>>;
    /** A step of a review: the view starts on its marks, with no controls. */
    reading?: boolean;
    onpick?: (data: Record<string, string>) => void;
  } = $props();

  let host = $state<HTMLDivElement | null>(null);
  let inner = $state<HTMLDivElement | null>(null);
  let scale = $state(1);
  let tx = $state(0);
  let ty = $state(0);
  let drag: { x: number; y: number; tx: number; ty: number; moved: boolean } | null = null;

  const PICK = "[data-step],[data-lane],[data-component],[data-container],[data-from]";

  function mark(selectors: string[], cls: string) {
    if (!inner) return;
    for (const el of inner.querySelectorAll(`.${cls}`)) el.classList.remove(cls);
    for (const sel of selectors) {
      try {
        for (const el of inner.querySelectorAll(sel)) el.classList.add(cls);
      } catch {
        // A selector built from an odd id: nothing to mark.
      }
    }
  }

  $effect(() => {
    void svg;
    const h = highlight;
    const s = selected;
    const d = diff;
    void tick().then(() => {
      mark(h, "hl");
      mark(s, "sel");
      mark(d.added ?? [], "diff-added");
      mark(d.changed ?? [], "diff-changed");
      mark(d.removed ?? [], "diff-removed");
    });
  });

  // A new diagram starts fitted to the canvas.
  let lastSvg = "";
  $effect(() => {
    if (svg !== lastSvg) {
      lastSvg = svg;
      void tick().then(fit);
    }
  });

  // In a review: on each step, and when the canvas gets another size.
  let moved = $state(false);
  $effect(() => {
    if (!reading || !host) return;
    void openStep();
    const size = new ResizeObserver(() => requestAnimationFrame(fit));
    size.observe(host);
    return () => size.disconnect();
  });

  export function fit() {
    const el = inner?.querySelector("svg");
    if (!host || !el) return;
    const w = Number(el.getAttribute("width")) || el.clientWidth;
    const h = Number(el.getAttribute("height")) || el.clientHeight;
    const box = host.getBoundingClientRect();
    if (!w || !h || !box.width) return;
    moved = false;
    if (reading) {
      const marks = openStep()?.marks ?? [];
      const on = marks.length ? boxOf(el.querySelectorAll(marks.join(",")), box, { x: tx, y: ty, zoom: scale }) : null;
      ({ x: tx, y: ty, zoom: scale } = readingView({ x: 0, y: 0, width: w, height: h }, on, box));
      return;
    }
    scale = Math.min(1.5, Math.max(0.2, Math.min((box.width - 24) / w, (box.height - 24) / h)));
    tx = Math.max(12, (box.width - w * scale) / 2);
    ty = 12;
  }

  function zoom(factor: number, cx?: number, cy?: number) {
    if (!host) return;
    const box = host.getBoundingClientRect();
    const px = cx ?? box.width / 2;
    const py = cy ?? box.height / 2;
    const next = Math.min(4, Math.max(0.15, scale * factor));
    tx = px - ((px - tx) * next) / scale;
    ty = py - ((py - ty) * next) / scale;
    scale = next;
    moved = true;
  }

  function onwheel(e: WheelEvent) {
    e.preventDefault();
    const box = host!.getBoundingClientRect();
    zoom(e.deltaY < 0 ? 1.12 : 1 / 1.12, e.clientX - box.left, e.clientY - box.top);
  }

  function onpointerdown(e: PointerEvent) {
    if (e.button !== 0) return;
    drag = { x: e.clientX, y: e.clientY, tx, ty, moved: false };
  }

  function onpointermove(e: PointerEvent) {
    if (!drag) return;
    const dx = e.clientX - drag.x;
    const dy = e.clientY - drag.y;
    if (!drag.moved && Math.abs(dx) + Math.abs(dy) < 4) return;
    if (!drag.moved) host?.setPointerCapture(e.pointerId);
    drag.moved = moved = true;
    tx = drag.tx + dx;
    ty = drag.ty + dy;
  }

  function onpointerup(e: PointerEvent) {
    const wasDrag = drag?.moved;
    drag = null;
    if (wasDrag) return;
    const target = (e.target as Element | null)?.closest(PICK) as SVGElement | HTMLElement | null;
    onpick?.(target ? { ...target.dataset } as Record<string, string> : {});
  }
</script>

<div
  class="svgcanvas"
  bind:this={host}
  {onwheel}
  {onpointerdown}
  {onpointermove}
  {onpointerup}
  role="application"
  aria-label="Diagram: drag to pan, wheel to zoom, click an element for its details"
>
  <div class="inner" bind:this={inner} style={`transform: translate(${tx}px, ${ty}px) scale(${scale})`}>
    <!-- Server-rendered SVG: every label is escaped by the renderer. -->
    {@html svg}
  </div>
  {#if !reading}
    <div class="zoom">
      <button onclick={() => zoom(1.25)} title="Zoom in">+</button>
      <button onclick={() => zoom(0.8)} title="Zoom out">−</button>
      <button onclick={fit} title="Fit to the canvas">Fit</button>
    </div>
  {:else if moved}
    <div class="zoom"><button onclick={fit}>Reset the view</button></div>
  {/if}
</div>

<style>
  .svgcanvas {
    position: relative;
    overflow: hidden;
    height: 100%;
    min-height: 300px;
    background: #fff;
    border: 1px solid var(--border);
    border-radius: 6px;
    cursor: grab;
    touch-action: none;
  }
  .svgcanvas:active {
    cursor: grabbing;
  }
  .inner {
    position: absolute;
    left: 0;
    top: 0;
    transform-origin: 0 0;
  }
  .inner :global(svg) {
    display: block;
  }
  .inner :global([data-step]),
  .inner :global([data-component]),
  .inner :global([data-container]),
  .inner :global([data-from]),
  .inner :global([data-lane]) {
    cursor: pointer;
  }
  .inner :global(.hl rect) {
    stroke: #7c3aed !important;
    stroke-width: 3 !important;
  }
  .inner :global(line.hl),
  .inner :global(path.edge.hl) {
    stroke: #7c3aed !important;
    stroke-width: 3.5 !important;
  }
  .inner :global(.diff-added rect) {
    stroke: #16a34a !important;
    stroke-width: 3 !important;
    fill: #f0fdf4 !important;
  }
  .inner :global(.diff-changed rect) {
    stroke: #d97706 !important;
    stroke-width: 3 !important;
    fill: #fffbeb !important;
  }
  .inner :global(.diff-removed rect) {
    stroke: #dc2626 !important;
    stroke-width: 3 !important;
    stroke-dasharray: 5 3;
    fill: #fef2f2 !important;
  }
  .inner :global(line.diff-added),
  .inner :global(path.edge.diff-added) {
    stroke: #16a34a !important;
    stroke-width: 3 !important;
  }
  .inner :global(line.diff-changed),
  .inner :global(path.edge.diff-changed) {
    stroke: #d97706 !important;
    stroke-width: 3 !important;
  }
  .inner :global(line.diff-removed),
  .inner :global(path.edge.diff-removed) {
    stroke: #dc2626 !important;
    stroke-width: 3 !important;
    stroke-dasharray: 5 3;
  }
  .inner :global(.sel rect) {
    stroke: var(--accent) !important;
    stroke-width: 3 !important;
    filter: drop-shadow(0 0 3px rgba(37, 99, 235, 0.5));
  }
  .inner :global(line.sel),
  .inner :global(path.edge.sel) {
    stroke: var(--accent) !important;
    stroke-width: 4 !important;
  }
  .zoom {
    position: absolute;
    right: 8px;
    top: 8px;
    display: flex;
    gap: 4px;
  }
  .zoom button {
    min-width: 2rem;
    padding: 0.15rem 0.4rem;
    border: 1px solid var(--border);
    border-radius: 4px;
    background: #fff;
    cursor: pointer;
  }
</style>
