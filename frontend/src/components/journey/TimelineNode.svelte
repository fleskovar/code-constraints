<script lang="ts" module>
  // One step of the Timeline canvas: a small circle and its name.
  // The handles are on the four sides of the circle: the main line goes
  // left to right, a plan hangs below its snapshot, and a reached plan joins
  // its snapshot from below.
  export type TimelineNodeData = {
    kind: "snapshot" | "plan" | "rules" | "locks";
    label: string;
    sub: string;
    /** A plan state from `lib/timeline.ts`. */
    state: string;
    active: boolean;
    epoch: boolean;
    title: string;
    /** A snapshot that was just taken: it pops in with a ripple. */
    fresh?: boolean;
  };
</script>

<script lang="ts">
  import { Handle, Position, type Node, type NodeProps } from "@xyflow/svelte";

  let { data }: NodeProps<Node<TimelineNodeData, "step">> = $props();
</script>

<div
  class="step {data.kind} {data.state}"
  class:active={data.active}
  class:epoch={data.epoch}
  class:fresh={data.fresh}
  title={data.title}
  aria-current={data.active ? "true" : undefined}
>
  <Handle type="target" position={Position.Left} id="l" />
  <Handle type="source" position={Position.Right} id="r" />
  <Handle type="target" position={Position.Top} id="t" />
  <Handle type="source" position={Position.Bottom} id="b" />
  <Handle type="target" position={Position.Bottom} id="bt" />
  <span class="label">{data.label}</span>
  {#if data.sub}<span class="sub">{data.sub}</span>{/if}
</div>

<style>
  .step {
    --c: var(--muted, #64748b);
    width: 14px;
    height: 14px;
    border-radius: 50%;
    box-sizing: border-box;
    background: var(--c);
    border: 2px solid var(--surface, #fff);
    box-shadow: 0 0 0 1.5px var(--c);
    position: relative;
    cursor: pointer;
  }
  .plan {
    --c: #2563eb;
    width: 12px;
    height: 12px;
  }
  .plan.merged {
    --c: #16a34a;
  }
  .plan.locked {
    --c: #c63a3a;
  }
  .plan.dismissed,
  .plan.revised {
    background: var(--surface, #fff);
  }
  .plan.dismissed {
    --c: var(--muted, #64748b);
  }
  /* A marker of a lane: a small square, with the change on its right. */
  .rules,
  .locks {
    width: 10px;
    height: 10px;
    border-radius: 2px;
    border-width: 1.5px;
  }
  .rules {
    --c: #7c3aed;
  }
  .locks {
    --c: #b45309;
  }
  .rules .label,
  .locks .label {
    left: 14px;
    top: -3px;
    transform: none;
    /* The line of the lane passes behind the label. */
    background: var(--surface, #fff);
    padding: 0 2px;
    font-size: 10px;
    color: var(--c);
  }
  .epoch {
    box-shadow: 0 0 0 1.5px var(--c), 0 0 0 4px color-mix(in srgb, var(--c) 30%, transparent);
  }
  .fresh {
    animation: tl-pop 0.5s cubic-bezier(0.3, 1.6, 0.6, 1);
  }
  .fresh::after {
    content: "";
    position: absolute;
    inset: -2px;
    border-radius: 50%;
    border: 2px solid var(--c);
    animation: tl-ripple 1.2s ease-out 2;
    pointer-events: none;
  }
  @keyframes tl-pop {
    0% {
      transform: scale(0);
    }
    100% {
      transform: scale(1);
    }
  }
  @keyframes tl-ripple {
    from {
      transform: scale(1);
      opacity: 0.8;
    }
    to {
      transform: scale(3.2);
      opacity: 0;
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .fresh,
    .fresh::after {
      animation: none;
    }
  }
  .active {
    --c: var(--accent, #2563eb);
    box-shadow: 0 0 0 1.5px var(--c), 0 0 0 5px color-mix(in srgb, var(--c) 25%, transparent);
  }
  .active.plan,
  .active.snapshot {
    background: var(--c);
  }
  .label,
  .sub {
    position: absolute;
    left: 50%;
    transform: translateX(-50%);
    max-width: 84px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    pointer-events: none;
    font-size: 11px;
    line-height: 1.2;
    color: var(--text, #0f172a);
  }
  /* A snapshot has its name above the line: the plans hang below it. */
  .label {
    top: -32px;
  }
  .sub {
    top: -18px;
    font-size: 10px;
    color: var(--muted, #64748b);
  }
  /* A plan has its name on the left: the revisions hang below it, and the
     line to its snapshot leaves on the right. A line behind it is masked. */
  .plan .label,
  .plan .sub {
    left: auto;
    right: 18px;
    transform: none;
    text-align: right;
    background: var(--surface, #fff);
    padding: 0 2px;
  }
  .plan .label {
    top: -8px;
  }
  .plan .sub {
    top: 6px;
  }
  .active .label {
    font-weight: 600;
  }
  .step :global(.svelte-flow__handle) {
    opacity: 0;
    pointer-events: none;
    min-width: 0;
    min-height: 0;
    width: 1px;
    height: 1px;
    border: 0;
  }
</style>
