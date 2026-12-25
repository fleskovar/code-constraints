<script lang="ts">
  // The diagrams that one model has, one click each. The Project page and the
  // Library use it; the tree of the Diagrams page shows the same nodes.
  import "./journey/journey.css";
  import { isBranch, viewNodes, type Loc, type ViewKind } from "../lib/explorer";
  import { loadViews, viewsOf } from "../lib/state/modelViews.svelte";
  import Icon, { type IconName } from "./journey/Icon.svelte";

  let { ref, onopen }: { ref: string; onopen: (loc: Loc) => void } = $props();

  const ICONS: Record<ViewKind, IconName> = {
    class: "boxes",
    package: "package",
    components: "components",
    architecture: "building",
    spine: "spine",
    sequence: "sequence",
    activity: "activity",
  };
  const entry = $derived(viewsOf(ref));
  $effect(() => {
    if (!entry) void loadViews(ref);
  });
  let open = $state<string | null>(null);
  const SHORT = 12;
  let all = $state(false);
</script>

<div class="jy diagrams">
  {#if entry?.error}
    <span class="error">{entry.error}</span>
  {:else if !entry?.views}
    <span class="muted">Reading its diagrams…</span>
  {:else}
    {@const nodes = viewNodes(entry.views)}
    <div class="row">
      {#each nodes as node (node.kind)}
        {#if isBranch(node)}
          <button class="chip" class:on={open === node.kind} aria-expanded={open === node.kind} onclick={() => ((open = open === node.kind ? null : node.kind), (all = false))}
            ><Icon name={ICONS[node.kind]} size={14} /> {node.label} <span class="muted">{node.items.filter((i) => i.target).length || ""} {open === node.kind ? "▾" : "▸"}</span></button
          >
        {:else}
          <button class="chip" onclick={() => onopen({ ref, kind: node.kind, target: node.target })}><Icon name={ICONS[node.kind]} size={14} /> {node.label}</button>
        {/if}
      {:else}
        <span class="muted">No diagram: this model has no class.</span>
      {/each}
    </div>
    {#each nodes as node (node.kind)}
      {#if isBranch(node) && open === node.kind}
        <ul>
          {#each all ? node.items : node.items.slice(0, SHORT) as l (l.target)}
            <li><button class="link" title={l.target} onclick={() => onopen({ ref, kind: l.kind, target: l.target })}>{l.label}</button></li>
          {/each}
          {#if !all && node.items.length > SHORT}
            <li><button class="link" onclick={() => (all = true)}>Show all {node.items.length}…</button></li>
          {/if}
        </ul>
      {/if}
    {/each}
    {#if entry.views.note && nodes.length > 0 && ref.startsWith("snapshot:")}<p class="muted note">{entry.views.note}</p>{/if}
  {/if}
</div>

<style>
  .row {
    gap: 0.35rem;
  }
  .jy .chip {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
  }
  .jy .chip.on {
    border-color: var(--accent);
  }
  ul {
    list-style: none;
    margin: 0.4rem 0 0;
    padding: 0 0 0 0.8rem;
    border-left: 2px solid var(--border);
    columns: 16rem;
  }
  li {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .note {
    font-size: 0.8rem;
  }
</style>
