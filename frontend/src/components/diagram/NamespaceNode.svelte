<script lang="ts">
  import { Handle, Position, type Node, type NodeProps } from "@xyflow/svelte";

  // A namespace (or a layer, `data.kind`) on the class canvas. `node` mode: a box with a line to the top
  // classes of its hierarchy. `area` mode: a frame, the parent node of its
  // classes (a SvelteFlow subflow); the canvas sets its width and height.
  import type { NamespaceData } from "../../lib/namespaces";
  let { data }: NodeProps<Node<NamespaceData, "namespace">> = $props();
  // A sub-layer area is inside the area of its layer, so its label shows the
  // path above it muted and its own name bold.
  const dot = $derived(data.kind === "layer" ? data.name.lastIndexOf(".") : -1);
</script>

{#if data.mode === "area"}
  <div class="area" class:sub={!!data.depth} title={data.name}>
    <span class="label"
      >{#if dot >= 0}<span class="path">{data.name.slice(0, dot + 1)}</span>{/if}{data.name.slice(dot + 1)}</span
    >
  </div>
{:else}
  <div class="box" title={data.name}>
    <span class="kind">{data.kind}</span>
    <span class="name">{data.name}</span>
    <Handle type="source" position={Position.Bottom} />
  </div>
{/if}

<style>
  .area {
    width: 100%;
    height: 100%;
    box-sizing: border-box;
    border: 1.5px dashed #7c8db5;
    border-radius: 8px;
    /* Translucent, so a line under the frame still shows. */
    background: rgba(124, 141, 181, 0.07);
  }
  /* A sub-layer: a lighter frame, so the outer layer reads first. */
  .area.sub {
    border-width: 1px;
    border-color: #9aa7c7;
  }
  .path {
    font-weight: 400;
    color: #7c8db5;
  }
  .label {
    display: inline-block;
    margin: 6px 10px;
    font: 600 12px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    color: #44517a;
    white-space: nowrap;
  }
  .box {
    display: flex;
    flex-direction: column;
    align-items: center;
    padding: 6px 14px;
    border: 1.5px solid #7c8db5;
    border-radius: 14px;
    background: #eef1f8;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  }
  .kind {
    font-size: 9px;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: #6b7699;
  }
  .name {
    font-size: 12px;
    font-weight: 600;
    color: #2f3a5c;
    white-space: nowrap;
  }
</style>
