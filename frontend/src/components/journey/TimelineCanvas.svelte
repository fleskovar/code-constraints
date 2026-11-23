<script lang="ts">
  // The Timeline on a SvelteFlow canvas that the user cannot edit by drag, pan
  // or zoom: the page scrolls. The main line is the snapshots, oldest first,
  // left to right. A plan hangs below the snapshot that it starts from (a
  // dotted line), and each revision is one row below its plan. A plan that the
  // code reached joins its snapshot with a solid line. Above the main line, the
  // lanes of the rules and of the locks have a marker where the set changed.
  // The layout is `lib/timeline.ts`. The Timeline drawer and the Project page use it.
  import { SvelteFlow, type Edge, type Node } from "@xyflow/svelte";
  import "@xyflow/svelte/dist/style.css";
  import { STATE_LABEL, type LaneMark, type TimelineLayout } from "../../lib/timeline";
  import { count } from "./text";
  import TimelineNode, { type TimelineNodeData } from "./TimelineNode.svelte";

  let {
    layout,
    active = "",
    newCommit = false,
    fresh = "",
    onselect,
    onmenu,
  }: {
    layout: TimelineLayout;
    /** The id of the selected step: `s:<snapshot>` or `p:<plan>`. */
    active?: string;
    /** git has a commit that the newest snapshot does not have. */
    newCommit?: boolean;
    /** A snapshot that was just taken: its circle pops in. */
    fresh?: string;
    /** A marker of a lane selects its snapshot: the id is `s:<snapshot>`. */
    onselect: (id: string) => void;
    onmenu?: (e: MouseEvent, id: string) => void;
  } = $props();

  // The geometry of the canvas, in px: the centres of the circles.
  const COL = 96;
  const ROW = 48;
  const LANE_Y = { rules: 14, locks: 38 };
  // The line of each kind: straight on a line, steps down to a plan, a curve up to a snapshot.
  const EDGE_TYPE: Record<string, string> = {
    main: "straight",
    rules: "straight",
    locks: "straight",
    base: "smoothstep",
    revision: "smoothstep",
    reached: "default",
  };

  const lanes = $derived((["rules", "locks"] as const).filter((l) => layout.marks.some((m) => m.lane === l)));
  // The snapshot names are above the line, so the lanes need room above them.
  const mainY = $derived(lanes.length > 0 ? 92 : 40);
  // A plan before the line (slot 0) has its name on the left of the canvas.
  const pad = $derived(layout.branches.some((b) => b.slot === 0) ? 100 : 56);
  const width = $derived(pad + 56 + Math.max(0, layout.width - 1) * COL);
  const height = $derived(mainY + layout.rows * ROW + 24);

  const short = (iso: string) => iso.replace("T", " ").slice(0, 10);
  const localTime = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  const newest = $derived(layout.line.at(-1));

  const snapNode = (column: number) => `s:${layout.line[column].id}`;
  const planNode = (name: string) => `p:${name}`;
  const markNode = (m: LaneMark) => `${m.lane === "rules" ? "r" : "k"}:${layout.line[m.column].id}`;
  const step = (id: string, x: number, y: number, data: TimelineNodeData): Node<TimelineNodeData> => {
    const r = data.kind === "snapshot" ? 7 : data.kind === "plan" ? 6 : 5;
    return { id, type: "step", position: { x: x - r, y: y - r }, width: 2 * r, height: 2 * r, data };
  };
  const xOf = (slot: number) => pad + slot * COL;

  function markLabel(m: LaneMark): string {
    const { added, removed, changed } = m.change;
    if (m.first && removed.length + changed.length === 0)
      return m.lane === "rules" ? count(m.total, "rule") + " on" : count(m.total, "lock");
    return [added.length && `+${added.length}`, removed.length && `−${removed.length}`, changed.length && `~${changed.length}`]
      .filter(Boolean)
      .join(" ");
  }
  function markTitle(m: LaneMark): string {
    const s = layout.line[m.column];
    const what = m.lane === "rules" ? "Rules" : "Locks";
    const parts = [
      m.change.added.length && `added ${m.change.added.join(", ")}`,
      m.change.removed.length && `removed ${m.change.removed.join(", ")}`,
      m.change.changed.length && `${m.lane === "rules" ? "changed" : "re-approved"} ${m.change.changed.join(", ")}`,
    ].filter(Boolean);
    const total = m.lane === "rules" ? `${count(m.total, "rule")} on` : count(m.total, "lock");
    return `${what} at "${s.name}": ${parts.join("; ") || "the first record"}. ${total}.`;
  }

  const flowNodes = $derived.by(() => {
    const out: Node<TimelineNodeData>[] = layout.line.map((s, i) =>
      step(snapNode(i), xOf(layout.slots[i]), mainY, {
        kind: "snapshot",
        label: s.name,
        sub: short(s.created),
        state: "",
        active: active === snapNode(i),
        epoch: s.epoch,
        fresh: s.id === fresh,
        title: `${s.name} · ${localTime(s.created)}${s.commit ? ` · ${s.commit.slice(0, 7)}` : ""} · ${count(s.classes, "class", "classes")}${s.epoch ? " · the start of the timeline" : ""}${s === newest ? (newCommit ? " · git has a newer commit" : " · the code of today") : ""}`,
      }),
    );
    for (const m of layout.marks)
      out.push(
        step(markNode(m), xOf(layout.slots[m.column]), LANE_Y[m.lane], {
          kind: m.lane,
          label: markLabel(m),
          sub: "",
          state: "",
          active: active === snapNode(m.column),
          epoch: false,
          title: markTitle(m),
        }),
      );
    for (const b of layout.branches)
      out.push(
        step(planNode(b.plan.name), xOf(b.slot), mainY + b.row * ROW, {
          kind: "plan",
          label: b.plan.label,
          sub: STATE_LABEL[b.state],
          state: b.state,
          active: active === planNode(b.plan.name),
          epoch: false,
          title: `${b.plan.label} · ${STATE_LABEL[b.state]}${b.plan.error ? ` · ${b.plan.error}` : ""}`,
        }),
      );
    return out;
  });

  const flowEdges = $derived.by(() => {
    const out: Edge[] = [];
    const line = (id: string, source: string, sourceHandle: string, target: string, targetHandle: string, kind: string) =>
      out.push({ id, source, sourceHandle, target, targetHandle, type: EDGE_TYPE[kind], class: `tl-${kind}`, selectable: false, focusable: false });
    for (let i = 0; i + 1 < layout.line.length; i++) line(`m:${i}`, snapNode(i), "r", snapNode(i + 1), "l", "main");
    for (const lane of lanes) {
      const marks = layout.marks.filter((m) => m.lane === lane);
      for (let i = 0; i + 1 < marks.length; i++) line(`${lane}:${i}`, markNode(marks[i]), "r", markNode(marks[i + 1]), "l", lane);
    }
    const byName = new Map(layout.branches.map((b) => [b.plan.name, b]));
    for (const b of layout.branches) {
      const id = planNode(b.plan.name);
      if (b.parent) line(`v:${b.plan.name}`, planNode(b.parent), "b", id, "t", "revision");
      // The snapshot that the plan starts from. A revision with the start of
      // its plan has its plan line only.
      if (b.from >= 0 && (!b.parent || byName.get(b.parent)!.from !== b.from))
        line(`f:${b.plan.name}`, snapNode(b.from), "b", id, "t", "base");
      if (b.to !== null) line(`t:${b.plan.name}`, id, "r", snapNode(b.to), "bt", "reached");
    }
    return out;
  });

  // SvelteFlow writes to its nodes (the measured size), so it gets copies.
  let nodes = $state.raw<Node<TimelineNodeData>[]>([]);
  let edges = $state.raw<Edge[]>([]);
  $effect(() => {
    nodes = flowNodes;
    edges = flowEdges;
  });

  // A marker of a lane stands for its snapshot.
  const target = (id: string) => (/^[rk]:/.test(id) ? `s:${id.slice(2)}` : id);

  let box = $state<HTMLElement>();
  $effect(() => {
    void active;
    void nodes;
    // After SvelteFlow draws the nodes. A snapshot that was just taken comes
    // first, so its pop is on the screen.
    requestAnimationFrame(() => {
      const fresh = box?.querySelector(".step.fresh");
      (fresh ?? box?.querySelector('[aria-current="true"]'))?.scrollIntoView({
        inline: fresh ? "center" : "nearest",
        block: "nearest",
      });
    });
  });
</script>

<div class="canvas" bind:this={box} style="width:{width}px;height:{height}px">
  {#each lanes as lane (lane)}
    <span class="lane" style="top:{LANE_Y[lane] - 7}px">{lane === "rules" ? "Rules" : "Locks"}</span>
  {/each}
  <SvelteFlow
    bind:nodes
    bind:edges
    nodeTypes={{ step: TimelineNode }}
    initialViewport={{ x: 0, y: 0, zoom: 1 }}
    minZoom={1}
    maxZoom={1}
    nodesDraggable={false}
    nodesConnectable={false}
    elementsSelectable={false}
    panOnDrag={false}
    panOnScroll={false}
    zoomOnScroll={false}
    zoomOnPinch={false}
    zoomOnDoubleClick={false}
    preventScrolling={false}
    proOptions={{ hideAttribution: true }}
    onnodeclick={({ node }) => onselect(target(node.id))}
    onnodecontextmenu={({ node, event }) => {
      event.preventDefault();
      onmenu?.(event as MouseEvent, target(node.id));
    }}
  />
</div>
<p class="legend muted">
  <span class="key"><i class="dotted"></i>starts from</span>
  <span class="key"><i class="solid"></i>revision</span>
  <span class="key"><i class="reached"></i>in the code</span>
  <span class="key"><b class="locked"></b>locked, to build</span>
  {#if lanes.length > 0}
    <span class="key"><b class="sq rules"></b>the rules changed</span>
    <span class="key"><b class="sq locks"></b>the locks changed</span>
  {/if}
</p>

<style>
  .canvas {
    position: relative;
  }
  .lane {
    position: absolute;
    left: 4px;
    font-size: 11px;
    color: var(--muted);
    pointer-events: none;
    z-index: 5;
  }
  .canvas :global(.svelte-flow) {
    --xy-background-color: transparent;
    background: transparent;
  }
  .canvas :global(.svelte-flow__node) {
    cursor: pointer;
  }
  .canvas :global(.svelte-flow__edge-path) {
    stroke: var(--muted);
    stroke-width: 1.5;
  }
  .canvas :global(.tl-main .svelte-flow__edge-path) {
    stroke-width: 2;
  }
  .canvas :global(.tl-rules .svelte-flow__edge-path) {
    stroke: #7c3aed;
    opacity: 0.45;
  }
  .canvas :global(.tl-locks .svelte-flow__edge-path) {
    stroke: #b45309;
    opacity: 0.45;
  }
  .canvas :global(.tl-base .svelte-flow__edge-path) {
    stroke-dasharray: 1.5 4;
    stroke-linecap: round;
  }
  .canvas :global(.tl-revision .svelte-flow__edge-path) {
    stroke: #2563eb;
  }
  .canvas :global(.tl-reached .svelte-flow__edge-path) {
    stroke: #16a34a;
    stroke-width: 2;
  }
  .legend {
    display: flex;
    flex-wrap: wrap;
    gap: 0.9rem;
    margin: 0;
    font-size: 0.75rem;
  }
  .key {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
  }
  .key i {
    display: inline-block;
    width: 22px;
    border-top: 2px solid var(--muted);
  }
  .key i.dotted {
    border-top-style: dotted;
  }
  .key i.solid {
    border-top-color: #2563eb;
  }
  .key i.reached {
    border-top-color: #16a34a;
  }
  .key b {
    display: inline-block;
    width: 10px;
    height: 10px;
    border-radius: 50%;
  }
  .key b.locked {
    background: #c63a3a;
  }
  .key b.sq {
    border-radius: 2px;
  }
  .key b.rules {
    background: #7c3aed;
  }
  .key b.locks {
    background: #b45309;
  }
</style>
