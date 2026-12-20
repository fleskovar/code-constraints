<script lang="ts">
  import { Handle, Position, type NodeProps, type Node } from "@xyflow/svelte";
  import type { LifelineNodeData } from "./sequenceTypes";
  import TraitChips from "./TraitChips.svelte";

  let { data }: NodeProps<Node<LifelineNodeData, "lifeline">> = $props();

  function rowY(i: number): number {
    return data.headerH + data.rowMiddles[i];
  }
</script>

<div class="lifeline status-{data.status}">
  <div class="header" title={data.represents}>
    <div class="name">{data.name}</div>
    {#if data.represents}
      <div class="represents">: {data.represents}</div>
    {/if}
    {#if data.traits?.length}
      <div class="traits"><TraitChips traits={data.traits} /></div>
    {/if}
  </div>
  <div
    class="line"
    style="top: {data.headerH}px; height: {data.lineH}px;"
  ></div>
  <!-- On the dashed line, so that a message goes from one lifeline to the other. -->
  {#each data.rowMiddles as _, r (r)}
    <Handle
      type="source"
      position={Position.Left}
      id={"row-" + r + "-left"}
      style={"left: 50%; top: " + rowY(r) + "px; opacity: 0; pointer-events: none;"}
    />
    <Handle
      type="target"
      position={Position.Left}
      id={"row-" + r + "-left-t"}
      style={"left: 50%; top: " + rowY(r) + "px; opacity: 0; pointer-events: none;"}
    />
    <Handle
      type="source"
      position={Position.Right}
      id={"row-" + r + "-right"}
      style={"right: 50%; top: " + rowY(r) + "px; opacity: 0; pointer-events: none;"}
    />
    <Handle
      type="target"
      position={Position.Right}
      id={"row-" + r + "-right-t"}
      style={"right: 50%; top: " + rowY(r) + "px; opacity: 0; pointer-events: none;"}
    />
  {/each}
</div>

<style>
  .lifeline {
    position: relative;
    width: 140px;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  }
  .header {
    position: relative;
    background: #eef2ff;
    border: 1px solid #94a3b8;
    border-radius: 4px;
    padding: 8px 10px;
    text-align: center;
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.04);
  }
  .name {
    font-weight: 600;
    font-size: 12px;
  }
  /* Above the header: the header's height is fixed (the line starts under it). */
  .traits {
    position: absolute;
    bottom: calc(100% + 2px);
    left: 0;
    right: 0;
    text-align: center;
  }
  .represents {
    font-size: 10px;
    color: var(--muted);
    font-family: ui-monospace, SFMono-Regular, monospace;
  }
  .line {
    position: absolute;
    left: 50%;
    width: 0;
    border-left: 2px dashed #94a3b8;
    pointer-events: none;
  }
  .status-added .header {
    background: #daf7dc;
    border-color: #16a34a;
  }
  .status-removed .header {
    background: #fbd7d7;
    border-color: #dc2626;
    text-decoration: line-through;
  }
  .status-changed .header {
    background: #fff6cc;
    border-color: #ca8a04;
  }
</style>
