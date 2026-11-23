<script lang="ts">
  import {
    diagramState,
    focusOn,
    reveal,
    collapseReveal,
    canCollapse,
  } from "../lib/state/diagram.svelte";
  import { openEdgeFocus } from "../lib/state/edgeFocus.svelte";
  import ToolbarMenu from "./ToolbarMenu.svelte";

  // Canvas tools, grouped by task: how to walk the graph, and the keys. What
  // is visible and the layout are in panel/VisibilityPanel.svelte, and the
  // project actions are in the Architecture menu.
  // Only class/package diagrams have them; activity/sequence render nothing.
  let { kind }: { kind: "class" | "package" | "other" } = $props();

  // The shortcuts of the canvas, for the Keys menu. FitOnSelect.svelte and
  // DiagramViewer.svelte handle them.
  const KEYS: [string, string][] = [
    ["Click", "Select an element. The view does not move."],
    ["Shift + Click", "Add an element to the selection, or take it out."],
    ["Shift + Drag", "Select the elements in a box."],
    ["Ctrl + Drag", "Pan the view, also from a node or an area. The pointer stays in place, so the drag has no end."],
    ["Right click", "Open the menu of an element: hide, focus, show or open its file. In edit mode also Set layer… and New derived class…."],
    ["Right click on the canvas", "In edit mode: add a class of a kind at that point."],
    ["a", "Select every visible element."],
    ["Tab / Shift + Tab", "Select the next / previous element on the same level."],
    ["Tab + a", "Select every element on the same level."],
    ["Tab then Tab", "Double tap: switch “follow” (Inheritance, References, All)."],
    ["w", "Move upstream. Reveal the upstream elements that are hidden."],
    ["s", "Move downstream. Reveal the downstream elements that are hidden."],
    ["f", "Fit the view on the selection."],
    ["h", "Hide the selection."],
    ["l", "Run the automatic layout again."],
    ["Ctrl + c", "Copy the selection as text. Many elements: a Markdown list, nested by inheritance while “follow” is Inheritance."],
    ["Space", "Go to the search box."],
    ["Esc", "Clear the selection."],
  ];

  const hasSelection = $derived(diagramState.selectedClassId !== null);
  // A reveal grows from the selection, and `a` selects without a single
  // selected element.
  const canReveal = $derived(hasSelection || diagramState.highlightedNodeIds.size > 0);
  const hasEdgeSelection = $derived(diagramState.selectedEdgeId !== null);
</script>

{#if kind === "class" || kind === "package"}
  <div class="diagram-tools">
    <div class="group" role="group" aria-label="Explore">
      <span class="group-label" aria-hidden="true">Explore</span>
      <button
        onclick={() => focusOn(diagramState.selectedClassId!)}
        disabled={!hasSelection}
        title="Hide everything except the selected element, then reveal its neighbours step by step"
      >
        Isolate
      </button>
      {#if kind === "class"}
        <label class="via" title="Which relationships upstream / downstream follow">
          follow
          <select bind:value={diagramState.revealVia}>
            <option value="all">All</option>
            <option value="inheritance">Inheritance</option>
            <option value="association">References</option>
          </select>
        </label>
      {/if}
      <span class="split">
        <button
          onclick={() => reveal("up", diagramState.currentEdges)}
          disabled={!canReveal}
          title={kind === "class"
            ? "Reveal one more ring above the selected classes: their base classes, and the classes that reference them"
            : "Reveal one more ring of upstream neighbours (things that depend on the selected elements)"}
        >
          ↑ upstream
        </button>
        <button
          class="hide"
          onclick={() => collapseReveal("up")}
          disabled={!canCollapse("up")}
          aria-label="Hide upstream ring"
          title="Hide the most recently revealed upstream ring"
        >
          −
        </button>
      </span>
      <span class="split">
        <button
          onclick={() => reveal("down", diagramState.currentEdges)}
          disabled={!canReveal}
          title={kind === "class"
            ? "Reveal one more ring below the selected classes: the classes derived from them, and the classes they reference"
            : "Reveal one more ring of downstream neighbours (things the selected elements depend on)"}
        >
          ↓ downstream
        </button>
        <button
          class="hide"
          onclick={() => collapseReveal("down")}
          disabled={!canCollapse("down")}
          aria-label="Hide downstream ring"
          title="Hide the most recently revealed downstream ring"
        >
          −
        </button>
      </span>
      <button
        onclick={() => collapseReveal()}
        disabled={!canCollapse()}
        title="Undo the most recent reveal, in either direction"
      >
        Step back
      </button>
      {#if kind === "class"}
        <button
          onclick={() => openEdgeFocus(diagramState.selectedEdgeId!)}
          disabled={!hasEdgeSelection}
          title="Open the two classes joined by the selected line side by side, with the members that create it highlighted (shortcut: f)"
        >
          Inspect edge (f)
        </button>
      {/if}
    </div>
    <ToolbarMenu label="Keys" title="Keyboard shortcuts of the canvas" align="right">
      <dl class="keys">
        {#each KEYS as [keys, what] (keys)}
          <dt>
            {#each keys.split(" ") as k, i (i)}
              {#if k === "+" || k === "/" || k === "then"}<span class="join">{k}</span
                >{:else}<kbd>{k}</kbd>{/if}
            {/each}
          </dt>
          <dd>{what}</dd>
        {/each}
      </dl>
    </ToolbarMenu>
  </div>
{/if}

<style>
  .diagram-tools {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    flex-wrap: wrap;
  }
  .group {
    display: flex;
    gap: 0.25rem;
    align-items: center;
  }
  .diagram-tools button {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 0.2rem 0.55rem;
    font-size: 0.8rem;
    cursor: pointer;
    color: var(--fg);
    white-space: nowrap;
  }
  .diagram-tools button:hover:not(:disabled) {
    background: var(--hover);
  }
  .via {
    display: inline-flex;
    align-items: center;
    gap: 0.25rem;
    font-size: 0.75rem;
    color: var(--muted);
  }
  .via select {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 0.15rem 0.3rem;
    font-size: 0.8rem;
    color: var(--fg);
  }
  /* Reveal + hide pair drawn as one joined control. */
  .split {
    display: inline-flex;
  }
  .split button:first-child {
    border-top-right-radius: 0;
    border-bottom-right-radius: 0;
  }
  .diagram-tools .split button.hide {
    border-left: none;
    border-top-left-radius: 0;
    border-bottom-left-radius: 0;
    padding: 0.2rem 0.45rem;
  }
  .diagram-tools button:disabled {
    opacity: 0.45;
    cursor: not-allowed;
  }
  .keys {
    display: grid;
    grid-template-columns: auto auto;
    gap: 0.3rem 0.9rem;
    margin: 0;
    font-size: 0.78rem;
    white-space: nowrap;
  }
  .keys dt {
    display: flex;
    align-items: center;
    gap: 0.2rem;
  }
  .keys dd {
    margin: 0;
    color: var(--muted);
  }
  .keys kbd {
    font: inherit;
    border: 1px solid var(--border);
    border-radius: 3px;
    padding: 0 0.3rem;
    background: var(--surface);
    color: var(--fg);
  }
  .keys .join {
    color: var(--muted);
    font-size: 0.7rem;
  }
  .group-label {
    font-size: 0.65rem;
    letter-spacing: 0.05em;
    text-transform: uppercase;
    color: var(--muted);
    margin-right: 0.15rem;
  }
</style>
