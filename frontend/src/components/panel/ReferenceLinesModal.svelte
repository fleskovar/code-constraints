<script lang="ts">
  // The reference lines dialog of the Visibility card. Each group holds some
  // classes and a direction: the references that leave them (their
  // dependencies), go into them (their users), or both. The lines of a group
  // get its colour, and "only" hides the other reference lines.
  import Modal from "../editor/Modal.svelte";
  import {
    diagramState,
    requestRelayout,
    selectedIds,
    setVisibleSet,
  } from "../../lib/state/diagram.svelte";
  import {
    REF_COLORS,
    inGroup,
    refGroupClasses,
    type RefDirection,
    type RefGroup,
  } from "../../lib/refGroups";

  let { open, onclose }: { open: boolean; onclose: () => void } = $props();

  type ClassRef = (typeof diagramState.currentClasses)[number];

  const byId = $derived(new Map(diagramState.currentClasses.map((c) => [c.id, c])));
  const refEdges = $derived(diagramState.currentEdges.filter((e) => e.kind !== "inheritance"));

  const DIRECTIONS: [RefDirection, string, string][] = [
    ["out", "Leaving", "The references from these classes to other classes: their dependencies"],
    ["in", "Entering", "The references from other classes to these classes: the classes that use them"],
    ["both", "Both", "The references that leave or enter these classes"],
  ];

  // The search text of each group, by position, and the highlighted match.
  let queries = $state<string[]>([]);
  let cursor = $state(0);

  const MAX_MATCHES = 30;

  // An exact name first, then names that start with the text, then names that
  // contain it, then qualified names that contain it.
  function matches(query: string, group: RefGroup): ClassRef[] {
    const q = query.trim().toLowerCase();
    if (!q) return [];
    const rank = (c: ClassRef) => {
      const name = c.name.toLowerCase();
      if (name === q) return 0;
      if (name.startsWith(q)) return 1;
      if (name.includes(q)) return 2;
      return c.qualifiedName.toLowerCase().includes(q) ? 3 : -1;
    };
    return diagramState.currentClasses
      .filter((c) => !group.classIds.includes(c.id))
      .map((c) => ({ c, r: rank(c) }))
      .filter((m) => m.r >= 0)
      .sort((a, b) => a.r - b.r || a.c.name.localeCompare(b.c.name))
      .slice(0, MAX_MATCHES)
      .map((m) => m.c);
  }

  /** A new group with the next free colour. */
  export function addGroup(classIds: string[] = []): void {
    const used = new Set(diagramState.refGroups.map((g) => g.color));
    const color = REF_COLORS.find((c) => !used.has(c)) ?? REF_COLORS[diagramState.refGroups.length % REF_COLORS.length];
    diagramState.refGroups.push({ classIds, direction: "out", color });
  }

  function removeGroup(i: number) {
    diagramState.refGroups.splice(i, 1);
    queries.splice(i, 1);
  }

  function addClasses(group: RefGroup, ids: string[]) {
    group.classIds = [...new Set([...group.classIds, ...ids.filter((id) => byId.has(id))])];
  }

  function pick(i: number, c: ClassRef) {
    addClasses(diagramState.refGroups[i], [c.id]);
    queries[i] = "";
    cursor = 0;
  }

  function onSearchKey(e: KeyboardEvent, i: number, found: ClassRef[]) {
    if (e.key === "ArrowDown") cursor = Math.min(cursor + 1, found.length - 1);
    else if (e.key === "ArrowUp") cursor = Math.max(cursor - 1, 0);
    else if (e.key === "Enter" && found[cursor]) pick(i, found[cursor]);
    else return;
    e.preventDefault();
  }

  const lineCount = (g: RefGroup) => refEdges.filter((e) => inGroup(e.source, e.target, g)).length;

  // The classes of the groups and the far ends of their lines, laid out again.
  function showTheirClasses() {
    setVisibleSet(refGroupClasses(refEdges, diagramState.refGroups));
    requestRelayout();
  }
</script>

<Modal {open} title="Reference lines" width="560px" {onclose}>
  <p class="intro">
    Put classes in a group to color their reference lines. Select <b>Leaving</b> to see what the classes
    depend on, or <b>Entering</b> to see which classes use them. A line of two groups gets the color of
    the first group.
  </p>
  {#if !diagramState.showReferenceEdges}
    <p class="warn">
      The reference lines are off.
      <button onclick={() => (diagramState.showReferenceEdges = true)}>Show them</button>
    </p>
  {/if}
  <label class="only">
    <input type="checkbox" bind:checked={diagramState.refGroupsOnly} />
    Show only the reference lines of the groups
  </label>

  {#each diagramState.refGroups as group, i (i)}
    {@const found = matches(queries[i] ?? "", group)}
    <section class="group" style:border-left-color={group.color}>
      <div class="row">
        <input type="color" bind:value={group.color} title="The color of the lines of this group" />
        <span class="name">Group {i + 1}</span>
        <span class="segmented" role="radiogroup" aria-label="The lines of group {i + 1}">
          {#each DIRECTIONS as [dir, label, title] (dir)}
            <button
              role="radio"
              aria-checked={group.direction === dir}
              class:active={group.direction === dir}
              onclick={() => (group.direction = dir)}
              {title}>{label}</button
            >
          {/each}
        </span>
        <span class="count">{lineCount(group)} lines</span>
        <button class="remove" onclick={() => removeGroup(i)} title="Remove this group">×</button>
      </div>

      <div class="chips">
        {#each group.classIds as id (id)}
          {@const c = byId.get(id)}
          <span class="chip" title={c?.qualifiedName ?? id}>
            {c?.name ?? id}
            <button
              aria-label="Remove {c?.name ?? id}"
              onclick={() => (group.classIds = group.classIds.filter((x) => x !== id))}>×</button
            >
          </span>
        {:else}
          <span class="muted">No classes yet.</span>
        {/each}
        <button
          class="small"
          disabled={selectedIds().length === 0}
          onclick={() => addClasses(group, selectedIds())}
          title="Add the classes that are selected on the canvas">+ Selection</button
        >
      </div>

      <div class="search">
        <input
          type="search"
          placeholder="Find a class to add…"
          aria-label="Find a class to add to group {i + 1}"
          value={queries[i] ?? ""}
          oninput={(e) => {
            queries[i] = e.currentTarget.value;
            cursor = 0;
          }}
          onkeydown={(e) => onSearchKey(e, i, found)}
        />
        {#if found.length > 0}
          <ul class="matches" role="listbox">
            {#each found as c, k (c.id)}
              <li role="option" aria-selected={k === cursor}>
                <button class:active={k === cursor} onclick={() => pick(i, c)} onmouseenter={() => (cursor = k)}>
                  <span class="cls">{c.name}</span>
                  <span class="qn">{c.qualifiedName}</span>
                </button>
              </li>
            {/each}
          </ul>
        {:else if (queries[i] ?? "").trim()}
          <p class="muted">No class matches.</p>
        {/if}
      </div>
    </section>
  {/each}

  <button onclick={() => addGroup()}>+ Add group</button>

  {#snippet footer()}
    <button
      disabled={diagramState.refGroups.every((g) => g.classIds.length === 0)}
      onclick={showTheirClasses}
      title="Hide every class that is not in a group or at the other end of a line of a group"
      >Show only these classes</button
    >
    <button
      disabled={diagramState.refGroups.length === 0}
      onclick={() => {
        diagramState.refGroups = [];
        queries = [];
      }}>Clear groups</button
    >
    <button onclick={onclose}>Close</button>
  {/snippet}
</Modal>

<style>
  .intro {
    margin: 0 0 0.6rem;
    font-size: 0.82rem;
    color: var(--muted);
  }
  .warn {
    margin: 0 0 0.6rem;
    font-size: 0.82rem;
    color: #b45309;
  }
  .only {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    margin-bottom: 0.75rem;
    font-size: 0.85rem;
    cursor: pointer;
  }
  .group {
    border: 1px solid var(--border, #e5e7eb);
    border-left-width: 4px;
    border-radius: 6px;
    padding: 0.5rem 0.6rem;
    margin-bottom: 0.6rem;
    display: flex;
    flex-direction: column;
    gap: 0.45rem;
  }
  .row {
    display: flex;
    align-items: center;
    gap: 0.5rem;
  }
  .row input[type="color"] {
    width: 1.8rem;
    height: 1.4rem;
    padding: 0;
    border: none;
    background: none;
    cursor: pointer;
  }
  .name {
    font-weight: 600;
    font-size: 0.85rem;
  }
  .count {
    margin-left: auto;
    font-size: 0.75rem;
    color: var(--muted);
  }
  button {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 0.2rem 0.55rem;
    font-size: 0.8rem;
    cursor: pointer;
    color: var(--fg);
  }
  button:hover:not(:disabled) {
    background: var(--hover);
  }
  button:disabled {
    opacity: 0.5;
    cursor: default;
  }
  .remove {
    border: none;
    background: none;
    font-size: 1.1rem;
    line-height: 1;
    color: var(--muted);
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
  .segmented button.active {
    background: var(--accent);
    border-color: var(--accent);
    color: #fff;
  }
  .chips {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.3rem;
  }
  .chip {
    display: inline-flex;
    align-items: center;
    gap: 0.2rem;
    padding: 0.1rem 0.15rem 0.1rem 0.45rem;
    border-radius: 10px;
    background: var(--hover, #f1f5f9);
    font-size: 0.8rem;
  }
  .chip button {
    border: none;
    background: none;
    padding: 0 0.25rem;
    color: var(--muted);
  }
  .small {
    font-size: 0.75rem;
    padding: 0.1rem 0.45rem;
  }
  .muted {
    margin: 0;
    font-size: 0.8rem;
    color: var(--muted);
  }
  .search input {
    width: 100%;
    box-sizing: border-box;
    padding: 0.3rem 0.5rem;
    border: 1px solid var(--border);
    border-radius: 4px;
    font: inherit;
    font-size: 0.85rem;
  }
  .matches {
    list-style: none;
    margin: 0.25rem 0 0;
    padding: 0;
    max-height: 12rem;
    overflow-y: auto;
    border: 1px solid var(--border);
    border-radius: 4px;
  }
  .matches button {
    display: flex;
    align-items: baseline;
    gap: 0.5rem;
    width: 100%;
    border: none;
    border-radius: 0;
    text-align: left;
  }
  .matches button.active {
    background: var(--hover, #f1f5f9);
  }
  .cls {
    font-weight: 500;
  }
  .qn {
    font-size: 0.7rem;
    color: var(--muted);
    font-family: ui-monospace, SFMono-Regular, monospace;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
</style>
