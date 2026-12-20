<script lang="ts">
  // The saved walkthroughs: the decisions of the project, newest first. The card is not there before
  // the first one: the Save button is in the panel of a review.
  import "./journey/journey.css";
  import { api, type SavedWalkthrough } from "../lib/api";
  import { review } from "../lib/state/review.svelte";
  import { day } from "../lib/walkthrough";
  import { count } from "./journey/text";

  let { projectId, onopen }: { projectId: string; onopen: (id: string) => void } = $props();

  const SHORT = 5;
  let query = $state("");
  let all = $state(false);
  let items = $state<SavedWalkthrough[]>([]);
  // The card stays while a filter finds nothing.
  let some = $state(false);

  $effect(() => {
    void review.data?.is_saved; // a save adds one
    const text = query;
    let stale = false;
    api
      .walkthroughs(projectId, text)
      .then((found) => {
        if (stale) return;
        items = found;
        some ||= found.length > 0;
      })
      .catch(() => {});
    return () => (stale = true);
  });
  const shown = $derived(all || query ? items : items.slice(0, SHORT));
</script>

{#if some}
  <section class="jy card">
    <div class="row">
      <h2>Walkthroughs</h2>
      <span class="muted">Why the project is the way it is. Each one shows the code and the diagrams of its time.</span>
    </div>
    <input
      type="text"
      bind:value={query}
      aria-label="Filter the walkthroughs"
      placeholder="Filter by class, file or text"
    />
    <ul>
      {#each shown as w (w.id)}
        <li class:old={w.replaced_by}>
          <button class="open" onclick={() => onopen(w.id)} title={w.file}>
            <strong>{w.title}</strong>
            <span class="muted">
              {day(w.created)}{w.author ? ` · ${w.author}` : ""} · {w.commit.slice(0, 7)} · {count(w.steps, "step")}
            </span>
            {#if w.replaced_by}<span class="muted">Replaced by “{w.replaced_by.title}”</span>{/if}
          </button>
        </li>
      {:else}
        <li class="muted">No walkthrough has this text.</li>
      {/each}
    </ul>
    {#if shown.length < items.length}
      <button onclick={() => (all = true)}>Show all {items.length}</button>
    {/if}
  </section>
{/if}

<style>
  ul {
    list-style: none;
    margin: 0.5rem 0 0;
    padding: 0;
  }
  li {
    border-top: 1px solid var(--border);
  }
  .open {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: 0 0.75rem;
    width: 100%;
    padding: 0.45rem 0.3rem;
    border: none;
    background: none;
    text-align: left;
  }
  .old strong {
    font-weight: 400;
  }
</style>
