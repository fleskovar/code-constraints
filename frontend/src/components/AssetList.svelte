<script lang="ts">
  // Every model file and saved view of the project, with a filter. The Project
  // page shows it in full. The Diagrams page shows it in a menu (`compact`).
  import "./journey/journey.css";
  import type { ModelChoice } from "../lib/api";
  import { groupAssets } from "../lib/assets";
  import Icon, { type IconName } from "./journey/Icon.svelte";

  let {
    items,
    current = "",
    compact = false,
    onopen,
  }: {
    items: ModelChoice[];
    /** The model on the canvas. */
    current?: string;
    compact?: boolean;
    /** Open a model. `against` replaces the comparison that the model asks for. */
    onopen: (model: ModelChoice, against?: string) => void;
  } = $props();

  // The long groups start short, so the page shows every group at once.
  const SHORT = 5;
  const ICONS: Record<ModelChoice["kind"], IconName> = {
    code: "code",
    reference: "flag",
    proposal: "proposal",
    history: "clock",
    snapshot: "camera",
    file: "file",
    view: "eye",
    git: "code",
  };

  let query = $state("");
  let expanded = $state<Record<string, boolean>>({});
  const groups = $derived(groupAssets(items, query));

  const day = (iso: string) => iso.slice(0, 10);
  const shown = (id: string, list: ModelChoice[]) =>
    compact || query || expanded[id] ? list : list.slice(0, SHORT);
  // A comparison with the code means something for a saved model only.
  const comparable = (m: ModelChoice) => !["code", "view"].includes(m.kind) && !m.error;
</script>

<div class="jy assets" class:compact>
  <input
    type="text"
    bind:value={query}
    aria-label="Filter the diagrams and the files"
    placeholder="Filter by name or path"
  />
  {#each groups as group (group.id)}
    <section>
      <h3>{group.title} <span class="muted">{group.items.length}</span></h3>
      <ul>
        {#each shown(group.id, group.items) as m (m.ref)}
          <li class:current={m.ref === current}>
            <button class="open" onclick={() => onopen(m)} title={m.detail || m.path || m.label}>
              <span class="icon"><Icon name={ICONS[m.kind]} /></span>
              <span class="name">{m.label}</span>
              {#if m.error}
                <span class="badge bad" title={m.error}>cannot read</span>
              {:else if m.pending}
                <span class="badge goal">to review</span>
              {:else if m.decision}
                <span class="badge">{m.decision}</span>
              {/if}
              {#if !compact && m.classes !== null && m.classes !== undefined}
                <span class="meta">{m.classes} classes</span>
              {/if}
              {#if m.created}<span class="meta">{day(m.created)}</span>{/if}
            </button>
            {#if comparable(m)}
              <button
                class="compare"
                title="Compare this model with the code of today"
                onclick={() => onopen(m, "code")}>vs code</button
              >
            {/if}
          </li>
        {/each}
      </ul>
      {#if !compact && !query && group.items.length > SHORT}
        <button class="more" onclick={() => (expanded[group.id] = !expanded[group.id])}>
          {expanded[group.id] ? "Show fewer" : `Show all ${group.items.length}`}
        </button>
      {/if}
    </section>
  {:else}
    <p class="muted">No diagram or file matches this filter.</p>
  {/each}
</div>

<style>
  .assets {
    display: flex;
    flex-direction: column;
    gap: 0.7rem;
  }
  .assets.compact {
    width: min(30rem, 80vw);
    max-height: 65vh;
    overflow-y: auto;
  }
  input {
    width: 100%;
    box-sizing: border-box;
  }
  h3 {
    font-size: 0.75rem;
    letter-spacing: 0.02em;
    text-transform: uppercase;
    color: var(--muted);
    margin-bottom: 0.2rem;
  }
  ul {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  li {
    display: flex;
    align-items: center;
    gap: 0.25rem;
    border-radius: 4px;
  }
  li:hover {
    background: var(--hover);
  }
  li.current {
    box-shadow: inset 2px 0 0 var(--accent);
    background: var(--hover);
  }
  .assets button.open {
    flex: 1;
    width: auto;
    min-width: 0;
    display: flex;
    align-items: center;
    gap: 0.45rem;
    border: 0;
    background: none;
    padding: 0.28rem 0.35rem;
    text-align: left;
  }
  .icon {
    display: inline-flex;
    color: var(--muted);
    flex: none;
  }
  .name {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .meta {
    color: var(--muted);
    font-size: 0.75rem;
    white-space: nowrap;
  }
  .assets button.compare {
    flex: none;
    width: auto;
    padding: 0.05rem 0.4rem;
    font-size: 0.72rem;
    color: var(--muted);
    opacity: 0;
  }
  li:hover .compare,
  .compare:focus-visible {
    opacity: 1;
  }
  .assets button.more {
    border: 0;
    background: none;
    color: var(--accent);
    padding: 0.15rem 0.35rem;
    font-size: 0.8rem;
  }
</style>
