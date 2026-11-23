<script lang="ts">
  // The decision on the proposal that the diagram shows.
  import "./journey/journey.css";
  import { api, type ModelChoice, type ProjectInfo } from "../lib/api";
  import Modal from "./editor/Modal.svelte";
  import Icon from "./journey/Icon.svelte";
  import { projectChanged } from "./journey/wizards.svelte";

  let {
    project,
    proposal,
    ondecided,
  }: {
    project: ProjectInfo;
    proposal: ModelChoice;
    ondecided: (decision: "accepted" | "dismissed") => void;
  } = $props();

  let form = $state<{ title: string; note: string } | null>(null);
  let busy = $state(false);
  let error = $state("");

  const name = $derived(proposal.ref.slice("proposal:".length));

  async function decide(decision: "accepted" | "dismissed", title = "", note = "") {
    busy = true;
    error = "";
    try {
      await api.reviewProposal(project.id, name, decision, title, note);
      form = null;
      projectChanged();
      ondecided(decision);
    } catch (e) {
      error = (e as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<div class="jy strip" class:waiting={proposal.pending}>
  <span class="icon"><Icon name="proposal" /></span>
  <div class="text">
    <strong>{proposal.label}</strong>
    {#if proposal.detail}<span class="muted">{proposal.detail}</span>{/if}
    {#if proposal.error}<span class="error">{proposal.error}</span>{/if}
    {#if error}<span class="error" role="alert">{error}</span>{/if}
  </div>
  {#if proposal.pending}
    <button
      class="primary"
      disabled={busy || !!proposal.error}
      title="Make this proposal the target that cdec check compares the code against"
      onclick={() => (form = { title: proposal.label, note: proposal.detail })}
      >Set as goal…</button
    >
    <button
      disabled={busy}
      title="Keep the file in .cdec/proposals/reviewed/. The goal does not change."
      onclick={() => decide("dismissed")}>Dismiss</button
    >
  {:else}
    <span class="badge">{proposal.decision || "reviewed"}</span>
  {/if}
</div>

<Modal open={form !== null} title="Set the proposal as the goal" onclose={() => (form = null)}>
  {#if form}
    <form
      class="jy goal"
      onsubmit={(e) => {
        e.preventDefault();
        void decide("accepted", form!.title, form!.note);
      }}
    >
      <p class="muted">
        The proposal becomes <code>.cdec/reference.xmi</code>. <code>cdec check</code> then compares
        the code with it, and the timeline records the goal.
      </p>
      <label>Name of the goal <input type="text" bind:value={form.title} /></label>
      <label>Why <textarea rows="3" bind:value={form.note}></textarea></label>
      <div class="row end">
        <button type="button" onclick={() => (form = null)}>Cancel</button>
        <button class="primary" type="submit" disabled={busy}>Set as goal</button>
      </div>
    </form>
  {/if}
</Modal>

<style>
  .strip {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    padding: 0.4rem 0.9rem;
    background: var(--hover);
    border-bottom: 1px solid var(--border);
  }
  .strip.waiting {
    background: #dbeafe;
  }
  .icon {
    display: inline-flex;
  }
  .text {
    flex: 1;
    min-width: 0;
    display: flex;
    gap: 0.6rem;
    align-items: baseline;
    flex-wrap: wrap;
  }
  .goal {
    display: flex;
    flex-direction: column;
    gap: 0.6rem;
  }
  .goal label {
    display: flex;
    flex-direction: column;
    gap: 0.2rem;
  }
  .end {
    justify-content: flex-end;
  }
</style>
