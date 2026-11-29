<script lang="ts">
  import {
    diagramState,
    showAll,
    hideAll,
    requestRelayout,
    selectedIds,
  } from "../../lib/state/diagram.svelte";
  import type { GroupBy, NamespaceMode } from "../../lib/namespaces";
  import LayersHelp from "./LayersHelp.svelte";
  import ReferenceLinesModal from "./ReferenceLinesModal.svelte";

  // What the canvas shows, always at hand: a card above the inspector, so the
  // toolbar keeps only the tools that act on the selection.
  let { kind }: { kind: "class" | "package" } = $props();

  // Collapsed to its title bar so it never has to cover the canvas.
  let open = $state(true);

  // The reference lines dialog. The first open starts a group with the selection.
  let refsOpen = $state(false);
  let refsModal = $state<ReturnType<typeof ReferenceLinesModal>>();
  function openRefs() {
    if (diagramState.refGroups.length === 0) refsModal?.addGroup(selectedIds());
    refsOpen = true;
  }
  const refGroupCount = $derived(diagramState.refGroups.filter((g) => g.classIds.length > 0).length);

  function showEverything() {
    showAll();
    diagramState.showInheritanceEdges = true;
    diagramState.showReferenceEdges = true;
    diagramState.refGroupsOnly = false;
  }

  // The layout of the other modes does not know the namespaces, so a change
  // to Node or Area runs it again with them.
  function setNamespaceMode(mode: NamespaceMode) {
    diagramState.namespaceMode = mode;
    if (mode !== "hide") requestRelayout();
  }

  // A change of the group moves classes between areas, so the layout runs again.
  // A group that is hidden shows nothing, so a choice of group draws it as areas.
  function setGroupBy(by: GroupBy) {
    diagramState.groupBy = by;
    if (diagramState.namespaceMode === "hide") diagramState.namespaceMode = "area";
    requestRelayout();
  }

  const GROUPS: [GroupBy, string, string][] = [
    ["namespace", "Namespaces", "Group the classes by their namespace or package"],
    ["layer", "Layers", "Group the classes by their layer tag. Select ? to read about layers."],
  ];

  const MODES: [NamespaceMode, string, string][] = [
    ["hide", "Hide", "Do not show the groups"],
    ["node", "Node", "One box for each group, with a line to the top classes of its hierarchy"],
    ["area", "Area", "A frame around the classes of each group"],
  ];
</script>

<ReferenceLinesModal bind:this={refsModal} open={refsOpen} onclose={() => (refsOpen = false)} />

<section class="card" class:open aria-label="Visibility">
  <button
    type="button"
    class="head"
    aria-expanded={open}
    title={open ? "Collapse the visibility options" : "Expand the visibility options"}
    onclick={() => (open = !open)}
  >
    <span>Visibility</span>
    <span class="caret">{open ? "▾" : "▸"}</span>
  </button>
  {#if open}
    <div class="body">
      <div class="row">
        <span class="label">{kind === "class" ? "Classes" : "Packages"}</span>
        <button
          onclick={kind === "class" ? showEverything : showAll}
          title={kind === "class" ? "Show every class and every line" : "Show every package"}
        >Show all</button>
        <button onclick={hideAll} title="Hide every element">Hide all</button>
      </div>
      <div class="row">
        <span class="label">Layout</span>
        <button onclick={requestRelayout} title="Run the automatic layout again over the visible elements (shortcut: l)"
          >Re-layout</button
        >
      </div>
      {#if kind === "class"}
        <div class="row">
          <span class="label">Lines</span>
          <label><input type="checkbox" bind:checked={diagramState.showInheritanceEdges} /> Inheritance</label>
          <label><input type="checkbox" bind:checked={diagramState.showReferenceEdges} /> References</label>
        </div>
        <div class="row">
          <span class="label" title="Color the reference lines of some classes, or show only those lines.">References</span>
          <button onclick={openRefs} title="Color and filter the reference lines that leave or enter some classes"
            >Color &amp; filter…</button
          >
          {#if refGroupCount > 0}
            <span class="hint">{refGroupCount} {refGroupCount === 1 ? "group" : "groups"}{diagramState.refGroupsOnly ? ", only" : ""}</span>
          {/if}
        </div>
        <div class="row">
          <span class="label">Members</span>
          <label><input type="checkbox" bind:checked={diagramState.showAttributes} /> Attributes</label>
          <label><input type="checkbox" bind:checked={diagramState.showOperations} /> Methods</label>
        </div>
        <div class="row">
          <span class="label">Zoom</span>
          <label
            title="Level of detail: as you zoom out, simplify nodes to headers, then hide lines, then hide derived classes. Turn off to always show full detail."
          >
            <input type="checkbox" bind:checked={diagramState.lodEnabled} /> Level of detail
          </label>
        </div>
        <div class="row">
          <span class="label" title="The groups of classes on the canvas: the namespaces of the code, or the layers of the design.">Groups</span>
          <span class="segmented" role="radiogroup" aria-label="Group the classes by">
            {#each GROUPS as [by, label, title] (by)}
              <button
                role="radio"
                aria-checked={diagramState.groupBy === by}
                class:active={diagramState.groupBy === by && diagramState.namespaceMode !== "hide"}
                onclick={() => setGroupBy(by)}
                {title}
              >{label}</button>
            {/each}
          </span>
          <LayersHelp />
        </div>
        <div class="row">
          <span class="label" title="A change to Node or Area runs the automatic layout again.">Draw as</span>
          <span class="segmented" role="radiogroup" aria-label="Draw the groups as">
            {#each MODES as [mode, label, title] (mode)}
              <button
                role="radio"
                aria-checked={diagramState.namespaceMode === mode}
                class:active={diagramState.namespaceMode === mode}
                onclick={() => setNamespaceMode(mode)}
                {title}
              >{label}</button>
            {/each}
          </span>
        </div>
      {/if}
    </div>
  {/if}
</section>

<style>
  .card {
    flex: 0 0 auto;
    width: 300px;
    background: rgba(255, 255, 255, 0.97);
    border: 1px solid var(--border, #e5e7eb);
    border-radius: 6px;
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.15);
  }
  .card:not(.open) {
    width: auto;
  }
  .head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
    width: 100%;
    padding: 0.35rem 0.6rem;
    background: transparent;
    border: none;
    cursor: pointer;
    font: inherit;
    font-size: 0.8rem;
    font-weight: 600;
    color: var(--fg);
    text-align: left;
  }
  .open .head {
    border-bottom: 1px solid var(--border, #e5e7eb);
  }
  .caret {
    color: var(--muted);
    font-size: 0.7rem;
  }
  .body {
    display: flex;
    flex-direction: column;
    gap: 0.35rem;
    padding: 0.5rem 0.75rem;
    font-size: 0.8rem;
  }
  .row {
    display: flex;
    align-items: center;
    gap: 0.5rem;
  }
  .label {
    flex: 0 0 5.2rem;
    font-size: 0.65rem;
    letter-spacing: 0.05em;
    text-transform: uppercase;
    color: var(--muted);
  }
  .hint {
    font-size: 0.72rem;
    color: var(--muted);
  }
  label {
    display: inline-flex;
    align-items: center;
    gap: 0.25rem;
    color: var(--fg);
    cursor: pointer;
    white-space: nowrap;
  }
  .body button {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 0.15rem 0.5rem;
    font-size: 0.78rem;
    cursor: pointer;
    color: var(--fg);
  }
  .body button:hover {
    background: var(--hover);
  }
  .segmented {
    display: inline-flex;
  }
  .segmented button {
    border-radius: 0;
  }
  .segmented button + button {
    border-left: none;
  }
  .segmented button:first-child {
    border-radius: 4px 0 0 4px;
  }
  .segmented button:last-child {
    border-radius: 0 4px 4px 0;
  }
  .body .segmented button.active {
    background: var(--accent);
    border-color: var(--accent);
    color: #fff;
  }
</style>
