<script lang="ts">
  // The two models of the Compare page: the original and the new one. A model is
  // the code, the target, a proposal, an entry of the timeline, a git revision or a
  // file. The page that owns the bar loads the diagram.
  import "./journey/journey.css";
  import { api, type ModelChoice, type ProjectInfo, type XmiInfo } from "../lib/api";
  import { movedClasses, type Side } from "../lib/assets";
  import { assets, refreshAssets } from "../lib/state/assets.svelte";
  import ProposalReview from "./ProposalReview.svelte";

  let {
    project,
    show,
    against,
    busy = false,
    error = "",
    side,
    diff,
    onselect,
    onside,
    onswap,
    onopen,
    ondecided,
  }: {
    project: ProjectInfo;
    /** The new model: a model reference. */
    show: string;
    /** The original model. */
    against: string;
    /** What the canvas shows of the two models. */
    side: Side;
    /** The diagram of the changes, while the canvas shows it. */
    diff: XmiInfo | null;
    busy?: boolean;
    error?: string;
    onselect: (show: string, against: string) => void;
    onside: (side: Side) => void;
    /** Exchange the original model and the new model. */
    onswap: () => void;
    /** Show one of the two models alone. */
    onopen: (ref: string) => void;
    ondecided: (decision: "accepted" | "dismissed") => void;
  } = $props();

  const GROUPS: [ModelChoice["kind"], string][] = [
    ["code", "The code"],
    ["reference", "The target"],
    ["proposal", "Proposals"],
    ["file", "Files"],
    ["snapshot", "Snapshots"],
    ["history", "The timeline"],
    ["git", "Git revisions"],
  ];

  let uploadError = $state("");
  const models = $derived(assets.items.filter((m) => m.kind !== "view"));
  const proposal = $derived(models.find((m) => m.kind === "proposal" && m.ref === show));
  const SIDES: [Side, string, string][] = [
    ["before", "Original", "Only the original model"],
    ["changes", "Changes", "The new model with the differences in colour"],
    ["after", "New", "Only the new model: the end result"],
  ];

  // A class that moved to another package shows as a removal and an addition.
  let moved = $state<{ from: string; to: string }[]>([]);
  $effect(() => {
    moved = [];
    if (!diff) return;
    let stale = false;
    api
      .changes(diff.id)
      .then((list) => !stale && (moved = movedClasses(list)))
      .catch(() => {});
    return () => (stale = true);
  });

  async function addFile(e: Event) {
    const input = e.currentTarget as HTMLInputElement;
    const file = input.files?.[0];
    input.value = "";
    if (!file) return;
    uploadError = "";
    try {
      const added = await api.uploadModel(project.id, file);
      await refreshAssets(project.id);
      onselect(show, added.ref);
    } catch (err) {
      uploadError = (err as Error).message;
    }
  }
</script>

{#snippet options(skip: string, current: string)}
  <!-- A step of a review can name a commit that no list has. -->
  {#if current && !models.some((m) => m.ref === current)}
    <option value={current}>{current.replace(/^git:([0-9a-f]{7})[0-9a-f]{33,}$/, "git: $1")}</option>
  {/if}
  {#each GROUPS as [kind, title] (kind)}
    {@const group = models.filter((m) => m.kind === kind && m.ref !== skip)}
    {#if group.length > 0}
      <optgroup label={title}>
        {#each group as m (m.ref)}<option value={m.ref}>{m.label}</option>{/each}
      </optgroup>
    {/if}
  {/each}
{/snippet}

<div class="jy bar">
  <label class="row" title="The earlier state. The changes are measured from this model.">
    <span class="muted">Original</span>
    <select
      aria-label="The original model: the earlier state"
      value={against}
      disabled={busy}
      onchange={(e) => onselect(show, e.currentTarget.value)}
    >
      {#if !against}<option value="">Choose a model…</option>{/if}
      {@render options(show, against)}
    </select>
  </label>
  <button
    class="swap"
    disabled={busy || !against}
    title="Exchange the original model and the new model"
    aria-label="Exchange the original model and the new model"
    onclick={onswap}>⇄</button
  >
  <label class="row" title="The later state: a proposal, a goal, or the code of today.">
    <span class="muted">New</span>
    <select
      aria-label="The model that the diagram shows: the new state"
      value={show}
      disabled={busy}
      onchange={(e) => onselect(e.currentTarget.value, against)}
    >
      {@render options(against, show)}
    </select>
  </label>
  {#if against}
    <div class="sides" role="group" aria-label="What the diagram shows">
      {#each SIDES as [value, label, hint] (value)}
        <button
          class:active={side === value}
          aria-pressed={side === value}
          title={hint}
          disabled={busy}
          onclick={() => onside(value)}>{label}</button
        >
      {/each}
    </div>
  {/if}
  {#if against && side !== "changes"}
    <button onclick={() => onopen(side === "before" ? against : show)} title="Show this model alone, with all its diagrams"
      >Open on the Diagrams page</button
    >
  {/if}
  <label class="filebtn" title="A .xmi or .json model file: a snapshot, or a target model">
    Add a model file…
    <input type="file" accept=".xmi,.json" onchange={addFile} />
  </label>
  {#if busy}
    <span class="muted">Loading…</span>
  {:else if against && side === "changes"}
    <span class="muted">
      <span class="dot added"></span> added in New
      <span class="dot removed"></span> removed from Original
      <span class="dot changed"></span> changed
    </span>
  {/if}
  {#if error || uploadError}<span class="error" role="alert">{error || uploadError}</span>{/if}
</div>
{#if moved.length > 0}
  <p class="jy moved" title={moved.map((m) => `${m.from} → ${m.to}`).join("\n")}>
    {moved.length === 1 ? "1 class has" : `${moved.length} classes have`} the same name in another
    package, for example <code>{moved[0].from}</code> and <code>{moved[0].to}</code>. Each one
    shows as a removal and an addition.
  </p>
{/if}
{#if proposal}
  {#key proposal.ref}<ProposalReview {project} {proposal} {ondecided} />{/key}
{/if}

<style>
  .bar {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 0.4rem 1rem;
    padding: 0.4rem 0.9rem;
    background: var(--surface);
    border-bottom: 1px solid var(--border);
  }
  select {
    max-width: 20rem;
  }
  .jy .swap {
    padding: 0.15rem 0.45rem;
  }
  .sides {
    display: inline-flex;
  }
  .jy .sides button {
    border-radius: 0;
    margin-left: -1px;
  }
  .jy .sides button:first-child {
    border-radius: 4px 0 0 4px;
    margin-left: 0;
  }
  .jy .sides button:last-child {
    border-radius: 0 4px 4px 0;
  }
  .jy .sides button.active,
  .jy .sides button.active:hover:not(:disabled) {
    background: var(--accent);
    border-color: var(--accent);
    color: white;
  }
  .moved {
    margin: 0;
    padding: 0.3rem 0.9rem;
    background: #fef3c7;
    color: #92400e;
    border-bottom: 1px solid var(--border);
  }
  .filebtn {
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 0.3rem 0.7rem;
    font-size: 0.85rem;
    cursor: pointer;
  }
  .filebtn:hover,
  .filebtn:focus-within {
    background: var(--hover);
  }
  /* The input stays in the tab order: the label is its visible face. */
  .filebtn input {
    position: absolute;
    width: 1px;
    height: 1px;
    opacity: 0;
  }
  .dot {
    display: inline-block;
    width: 0.6rem;
    height: 0.6rem;
    border-radius: 50%;
    margin-left: 0.5rem;
  }
  .added {
    background: #22c55e;
  }
  .removed {
    background: #ef4444;
  }
  .changed {
    background: #eab308;
  }
</style>
