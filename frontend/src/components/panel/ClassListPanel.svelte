<script lang="ts">
  import {
    api,
    type ClassGraph,
    type ClassGraphNode,
    type XmiInfo,
  } from "../../lib/api";
  import {
    diagramState,
    requestRelayout,
    setSelected,
    setVisible,
    setVisibleSet,
    isVisible,
  } from "../../lib/state/diagram.svelte";
  import { layerName, rulePresentation } from "../../lib/rules";
  import { layerChain, layerTree, within, type LayerBranch } from "../../lib/layers";
  import { KIND_ORDER, KIND_PRESENTATION, kindPresentation } from "../../lib/kinds";
  import { buildClassTree, type PkgNode } from "../../lib/classTree";
  import { openLayers } from "../../lib/state/layers.svelte";
  import SavedViewsPanel from "./SavedViewsPanel.svelte";
  import CollapsibleSection from "./CollapsibleSection.svelte";
  import LayersHelp from "./LayersHelp.svelte";
  import { layerState } from "../../lib/state/editor.svelte";

  // View mode names a model (`xmi`). Edit mode gives the graph of the draft (`source`).
  // `inTree`: the page has the saved views in its tree, and a button that saves one.
  let {
    xmi = null,
    source = null,
    inTree = false,
  }: { xmi?: XmiInfo | null; source?: ClassGraph | null; inTree?: boolean } = $props();

  let graph = $state<ClassGraph | null>(null);
  let error = $state("");
  let query = $state("");

  $effect(() => {
    if (source) {
      graph = source;
      return;
    }
    if (!xmi) return;
    const xmiId = xmi.id;
    error = "";
    graph = null;
    api
      .classGraph(xmiId)
      .then((g) => (graph = g))
      .catch((e: Error) => (error = e.message));
  });

  const filtered = $derived.by(() => {
    if (!graph) return [];
    const q = query.trim().toLowerCase();
    if (!q) return graph.nodes;
    return graph.nodes.filter(
      (n) =>
        n.name.toLowerCase().includes(q) ||
        n.qualifiedName.toLowerCase().includes(q),
    );
  });

  const byName = (a: ClassGraphNode, b: ClassGraphNode) =>
    a.name.localeCompare(b.name);

  // Group node ids by architectural layer (from `@layer("name")` tags). Nodes
  // with no layer tag fall into a synthetic "(no layer)" bucket so they can be
  // toggled too. The whole section hides when no class carries a layer.
  const LAYER_OF = (n: ClassGraphNode): string | null => {
    const r = n.rules.find((x) => x.name === "layer");
    return r ? layerName(r) || "(unnamed)" : null;
  };
  const NO_LAYER = "(no layer)";
  const layers = $derived.by(() => {
    if (!graph)
      return [] as { name: string; ids: string[]; nodes: ClassGraphNode[] }[];
    const buckets = new Map<string, ClassGraphNode[]>();
    let anyLayered = false;
    for (const n of graph.nodes) {
      const l = LAYER_OF(n);
      if (l) anyLayered = true;
      const key = l ?? NO_LAYER;
      if (!buckets.has(key)) buckets.set(key, []);
      buckets.get(key)!.push(n);
    }
    if (!anyLayered) return [];
    return [...buckets.entries()]
      .map(([name, nodes]) => ({
        name,
        nodes: [...nodes].sort(byName),
        ids: nodes.map((n) => n.id),
      }))
      .sort((a, b) =>
        a.name === NO_LAYER ? 1 : b.name === NO_LAYER ? -1 : a.name.localeCompare(b.name),
      );
  });

  const layerColor = rulePresentation("layer").color;
  const swatchOf = (name: string) => (name === NO_LAYER ? "#cbd5e1" : layerColor);

  // The layers as a tree: a sub-layer (`domain.billing`) is under its layer,
  // and a layer with only sub-layers is a branch too. "(no layer)" stays flat.
  const branches = $derived(
    layerTree(layers.filter((l) => l.name !== NO_LAYER).map((l) => ({ name: l.name, items: l.nodes }))),
  );
  const noLayer = $derived(layers.find((l) => l.name === NO_LAYER));

  // The layers that the classes of each layer reference, from the lines of the
  // graph. A layer also uses what its sub-layers use outside it.
  const uses = $derived.by(() => {
    const out = new Map<string, Set<string>>();
    if (!graph || !layers.length) return out;
    const layerById = new Map(graph.nodes.map((n) => [n.id, LAYER_OF(n) ?? NO_LAYER]));
    for (const e of graph.edges) {
      const from = layerById.get(e.source);
      const to = layerById.get(e.target);
      if (!from || !to || from === to) continue;
      for (const up of from === NO_LAYER ? [from] : layerChain(from)) {
        if (within(to, up)) continue;
        if (!out.has(up)) out.set(up, new Set());
        out.get(up)!.add(to);
      }
    }
    return out;
  });
  // Show a layer with its sub-layers, and the layers that it uses.
  function showWithUses(name: string) {
    const targets = uses.get(name) ?? new Set();
    setVisibleSet(
      layers.filter((l) => within(l.name, name) || targets.has(l.name)).flatMap((l) => l.ids),
    );
  }

  // The Classes tree groups by package, or by layer first. It follows the
  // group of the canvas (Visibility, Groups), so the list and the canvas agree.
  const byLayer = $derived(layers.length > 0 && diagramState.groupBy === "layer");
  function groupTreeBy(by: "namespace" | "layer") {
    diagramState.groupBy = by;
    if (diagramState.namespaceMode !== "hide") requestRelayout();
  }

  const tree = $derived(buildClassTree(filtered, KIND_ORDER));
  // The search result, by layer: each layer has its sub-layers, then the
  // package tree of its own classes.
  const found = $derived(new Set(filtered.map((n) => n.id)));

  function bucketLabel(kind: string): string {
    if (kind === "external") return "External";
    const label = KIND_PRESENTATION[kind]?.label ?? kind;
    return label.endsWith("s") ? `${label}es` : `${label}s`;
  }

  // Which tree rows are expanded, keyed by row key. A search expands every row
  // so each match is on screen without extra clicks.
  let expanded = $state<Record<string, boolean>>({});
  const searching = $derived(query.trim() !== "");

  function isOpen(key: string): boolean {
    return searching || !!expanded[key];
  }

  function toggleExpand(key: string) {
    expanded[key] = !expanded[key];
  }

  function select(id: string) {
    setSelected(id);
  }

  function toggleVisible(id: string, on: boolean) {
    if (!graph) return;
    if (diagramState.visibleClassIds === null) {
      const all = new Set(graph.nodes.map((n) => n.id));
      if (!on) all.delete(id);
      setVisibleSet(all);
    } else {
      setVisible(id, on);
    }
  }

  function toggleIds(ids: string[], on: boolean) {
    if (!graph) return;
    const cur =
      diagramState.visibleClassIds === null
        ? new Set(graph.nodes.map((n) => n.id))
        : new Set(diagramState.visibleClassIds);
    for (const id of ids) {
      if (on) cur.add(id);
      else cur.delete(id);
    }
    setVisibleSet(cur);
  }
</script>

{#snippet groupRow(key: string, label: string, ids: string[], depth: number, swatch: string | null, usesOf: string | null = null, full: string = label)}
  {@const allVis = ids.every((id) => isVisible(id))}
  {@const someVis = ids.some((id) => isVisible(id))}
  <div class="group-row" style="padding-left:{0.5 + depth * 0.9}rem">
    <button
      type="button"
      class="caret"
      aria-expanded={isOpen(key)}
      title={isOpen(key) ? "Collapse" : "Expand"}
      onclick={() => toggleExpand(key)}>{isOpen(key) ? "▾" : "▸"}</button
    >
    <input
      type="checkbox"
      checked={allVis}
      indeterminate={someVis && !allVis}
      title="Show / hide everything in {full}"
      onchange={(e) => toggleIds(ids, (e.currentTarget as HTMLInputElement).checked)}
    />
    {#if swatch}<span class="swatch" style="background:{swatch}"></span>{/if}
    <button
      type="button"
      class="group-name"
      title={full}
      onclick={() => toggleExpand(key)}>{label}</button
    >
    <span class="count-pill">{ids.length}</span>
    <button
      type="button"
      class="only"
      title="Show only {full}"
      onclick={() => setVisibleSet(ids)}>only</button
    >
    {#if usesOf !== null && uses.get(usesOf)?.size}
      <button
        type="button"
        class="only"
        title="Show {full} and the layers that it uses: {[...uses.get(usesOf)!].join(', ')}"
        onclick={() => showWithUses(usesOf)}>+ uses</button
      >
    {/if}
  </div>
{/snippet}

{#snippet classRow(node: ClassGraphNode, depth: number)}
  <li>
    <label class="class-row" title={node.qualifiedName} style="padding-left:{0.7 + depth * 0.9}rem">
      <input
        type="checkbox"
        checked={isVisible(node.id)}
        onchange={(e) => toggleVisible(node.id, (e.currentTarget as HTMLInputElement).checked)}
      />
      <button
        type="button"
        class="class-name-btn"
        class:active={diagramState.selectedClassId === node.id}
        onclick={() => select(node.id)}>{node.name}</button
      >
    </label>
  </li>
{/snippet}

{#snippet pkgContents(p: PkgNode, depth: number)}
  {#each p.children as c (c.path)}
    <li>
      {@render groupRow("p:" + c.path, c.label, c.ids, depth, null)}
      {#if isOpen("p:" + c.path)}
        <ul>{@render pkgContents(c, depth + 1)}</ul>
      {/if}
    </li>
  {/each}
  {#each p.buckets as b (b.kind)}
    {@const key = "k:" + p.path + "|" + b.kind}
    <li>
      {@render groupRow(key, bucketLabel(b.kind), b.ids, depth, kindPresentation(b.kind).color)}
      {#if isOpen(key)}
        <ul>
          {#each b.nodes as node (node.id)}
            {@render classRow(node, depth + 1)}
          {/each}
        </ul>
      {/if}
    </li>
  {/each}
{/snippet}

<!-- One layer and its sub-layers. `classes`: the Layers list shows the own
     classes of a layer as rows; the Classes tree shows the search result as a
     package tree. -->
{#snippet layerBranch(b: LayerBranch<ClassGraphNode>, depth: number, classes: boolean)}
  {@const key = (classes ? "l:" : "cl:") + b.name}
  {@const ids = b.all.map((n) => n.id).filter((id) => classes || found.has(id))}
  {#if ids.length}
    <li>
      {@render groupRow(key, b.label, ids, depth, swatchOf(b.name), b.name, b.name)}
      {#if isOpen(key)}
        <ul>
          {#each b.children as c (c.name)}
            {@render layerBranch(c, depth + 1, classes)}
          {/each}
          {#if classes}
            {#each b.own as node (node.id)}
              {@render classRow(node, depth + 1)}
            {/each}
          {:else}
            {@render pkgContents(buildClassTree(b.own.filter((n) => found.has(n.id)), KIND_ORDER), depth + 1)}
          {/if}
        </ul>
      {/if}
    </li>
  {/if}
{/snippet}

<div class="panel">
  {#if error}
    <p class="error">{error}</p>
  {:else if !graph}
    <p class="muted">Loading…</p>
  {:else}
    <!-- In edit mode the section stays, also with no layer: Manage makes the first one. -->
    {#if layers.length || source}
      <div class="layers">
        <CollapsibleSection title="Layers" indent>
          {#snippet action()}
            <button
              type="button"
              class="deps-link"
              title="Show the allowed dependencies between layers (rules.yaml)"
              onclick={() => openLayers(null)}>rules ↗</button
            >
            {#if source}
              <button
                type="button"
                class="deps-link"
                title="Make, rename and delete the layers of the draft"
                onclick={() => (layerState.managerOpen = true)}>manage</button
              >
            {/if}
            <LayersHelp />
          {/snippet}
          {#if !layers.length}
            <p class="no-layer">No class has a layer yet. Select <strong>manage</strong>, or right-click classes and select <strong>Set layer…</strong>.</p>
          {/if}
          <ul class="tree">
            {#each branches as b (b.name)}
              {@render layerBranch(b, 0, true)}
            {/each}
            {#if noLayer}
              <li>
                {@render groupRow("l:" + NO_LAYER, NO_LAYER, noLayer.ids, 0, swatchOf(NO_LAYER), NO_LAYER)}
                {#if isOpen("l:" + NO_LAYER)}
                  <ul>
                    {#each noLayer.nodes as node (node.id)}
                      {@render classRow(node, 1)}
                    {/each}
                  </ul>
                {/if}
              </li>
            {/if}
          </ul>
        </CollapsibleSection>
      </div>
    {/if}

    {#if xmi}<SavedViewsPanel {graph} {xmi} filesOnly={inTree} />{/if}
    <div class="classes">
      <CollapsibleSection title="Classes" indent>
        <div class="search">
          <input
            type="search"
            placeholder="Search classes…"
            bind:value={query}
            autocomplete="off"
          />
          <span class="count">{filtered.length} / {graph.nodes.length}</span>
        </div>
        {#if layers.length}
          <div class="group-by" role="radiogroup" aria-label="Group the classes by">
            <span>Group by</span>
            <button
              type="button"
              role="radio"
              aria-checked={!byLayer}
              class:active={!byLayer}
              onclick={() => groupTreeBy("namespace")}>Package</button
            >
            <button
              type="button"
              role="radio"
              aria-checked={byLayer}
              class:active={byLayer}
              onclick={() => groupTreeBy("layer")}>Layer</button
            >
          </div>
        {/if}
        <ul class="tree class-tree">
          {#if byLayer}
            {#each branches as b (b.name)}
              {@render layerBranch(b, 0, false)}
            {/each}
            {#if noLayer}
              {@const rest = buildClassTree(noLayer.nodes.filter((n) => found.has(n.id)), KIND_ORDER)}
              {#if rest.ids.length}
                <li>
                  {@render groupRow("cl:" + NO_LAYER, NO_LAYER, rest.ids, 0, swatchOf(NO_LAYER), NO_LAYER)}
                  {#if isOpen("cl:" + NO_LAYER)}
                    <ul>{@render pkgContents(rest, 1)}</ul>
                  {/if}
                </li>
              {/if}
            {/if}
          {:else}
            {@render pkgContents(tree, 0)}
          {/if}
        </ul>
      </CollapsibleSection>
    </div>
  {/if}
</div>

<style>
  .panel {
    display: flex;
    flex-direction: column;
    flex: 1 1 auto;
  }
  .no-layer {
    margin: 0 0.75rem 0.4rem;
    font-size: 0.75rem;
    color: var(--muted);
  }
  .group-by {
    display: flex;
    align-items: center;
    gap: 0;
    padding: 0 0.75rem 0.4rem;
    font-size: 0.72rem;
    color: var(--muted);
  }
  .group-by span {
    margin-right: 0.4rem;
  }
  .group-by button {
    background: var(--surface);
    border: 1px solid var(--border);
    padding: 0.1rem 0.5rem;
    font-size: 0.72rem;
    cursor: pointer;
    color: var(--fg);
  }
  .group-by button + button {
    border-left: none;
  }
  .group-by button:first-of-type {
    border-radius: 4px 0 0 4px;
  }
  .group-by button:last-of-type {
    border-radius: 0 4px 4px 0;
  }
  .group-by button.active {
    background: var(--accent);
    border-color: var(--accent);
    color: #fff;
  }
  .search {
    padding: 0 0.75rem 0.4rem;
    display: flex;
    align-items: center;
    gap: 0.5rem;
  }
  .search input {
    flex: 1;
    padding: 0.4rem 0.6rem;
    border: 1px solid var(--border);
    border-radius: 4px;
    font-size: 0.85rem;
    background: var(--bg);
    color: var(--fg);
  }
  .count {
    font-size: 0.7rem;
    color: var(--muted);
  }
  .layers {
    border-bottom: 1px solid var(--border);
    padding: 0.4rem 0;
    flex: 0 0 auto;
  }
  /* The class tree fills the rest of the sidebar and scrolls on its own, so
     the layers and saved views above it stay in place. */
  .classes {
    flex: 1 1 auto;
    display: flex;
    flex-direction: column;
    padding-top: 0.4rem;
  }
  .classes > :global(.section) {
    flex: 1 1 auto;
    display: flex;
    flex-direction: column;
  }
  .class-tree {
    flex: 1 1 0;
    min-height: 10rem;
    overflow-y: auto;
    border-top: 1px solid var(--border);
  }
  .deps-link {
    background: transparent;
    border: none;
    color: var(--accent);
    cursor: pointer;
    font-size: 0.7rem;
    letter-spacing: 0;
    text-transform: none;
    padding: 0;
  }
  .deps-link:hover {
    text-decoration: underline;
  }
  .tree,
  .tree :global(ul) {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  .group-row {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    padding: 0.2rem 0.75rem 0.2rem 0.5rem;
    font-size: 0.85rem;
  }
  .group-row:hover {
    background: var(--hover);
  }
  .group-row input[type="checkbox"] {
    flex-shrink: 0;
  }
  .caret {
    flex-shrink: 0;
    width: 1rem;
    background: transparent;
    border: none;
    cursor: pointer;
    color: var(--muted);
    font-size: 0.7rem;
    padding: 0;
    line-height: 1;
  }
  .caret:hover {
    color: var(--fg);
  }
  .group-name {
    flex: 1;
    min-width: 0;
    background: transparent;
    border: none;
    text-align: left;
    cursor: pointer;
    color: var(--fg);
    font: inherit;
    padding: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .class-row {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    padding: 0.12rem 0.75rem;
    cursor: pointer;
    font-size: 0.82rem;
  }
  .class-row:hover {
    background: var(--hover);
  }
  .class-row input[type="checkbox"] {
    flex-shrink: 0;
  }
  .class-name-btn {
    flex: 1;
    min-width: 0;
    background: transparent;
    border: none;
    text-align: left;
    cursor: pointer;
    color: var(--fg);
    font: inherit;
    padding: 0.1rem 0.2rem;
    border-radius: 4px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .class-name-btn:hover {
    background: var(--surface);
  }
  .class-name-btn.active {
    background: var(--accent);
    color: white;
  }
  .swatch {
    width: 0.7rem;
    height: 0.7rem;
    border-radius: 2px;
    flex-shrink: 0;
  }
  .count-pill {
    font-size: 0.7rem;
    color: var(--muted);
    background: var(--hover);
    border-radius: 8px;
    padding: 0 0.4rem;
  }
  .only {
    background: transparent;
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 0 0.35rem;
    font-size: 0.7rem;
    cursor: pointer;
    color: var(--muted);
  }
  .only:hover {
    background: var(--surface);
    color: var(--fg);
  }
  .error {
    color: #c63a3a;
    padding: 0.75rem;
  }
  .muted {
    color: var(--muted);
    padding: 0.75rem;
  }
</style>
