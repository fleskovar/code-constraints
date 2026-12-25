<script lang="ts">
  // "Save view…": a name for what the class diagram shows now.
  import "./journey/journey.css";
  import { nameToFilename } from "../lib/views";
  import { assets } from "../lib/state/assets.svelte";
  import Modal from "./editor/Modal.svelte";

  let {
    open = $bindable(false),
    shown,
    total,
    onsave,
  }: {
    open?: boolean;
    /** How many classes the view shows, and how many the model has. */
    shown: number;
    total: number;
    onsave: (name: string, filename: string) => Promise<void>;
  } = $props();

  let name = $state("");
  let busy = $state(false);
  let error = $state("");
  $effect(() => {
    if (open) [name, error] = ["", ""];
  });

  const filename = $derived(nameToFilename(name.trim()));
  // Two names can give one file. The user must know that a view goes.
  const taken = $derived(name.trim() ? assets.items.find((m) => m.ref === `view:${filename}`) : undefined);

  async function save(e: Event) {
    e.preventDefault();
    if (!name.trim() || busy) return;
    busy = true;
    error = "";
    try {
      await onsave(name.trim(), filename);
      open = false;
    } catch (x) {
      error = (x as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<Modal {open} title="Save this view" width="440px" onclose={() => (open = false)}>
  <form class="jy form" onsubmit={save}>
    <p class="muted">
      {shown === total ? `All ${total} classes` : `${shown} of ${total} classes`}, and where they are. The view goes below
      “Class diagram” in the tree.
    </p>
    <!-- svelte-ignore a11y_autofocus -->
    <input type="text" aria-label="The name of the view" placeholder="Billing and its ports" autofocus maxlength="80" bind:value={name} />
    {#if taken}<p class="error" role="alert">The view “{taken.label}” has this name. Save replaces its classes.</p>{/if}
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    <div class="row end">
      <button type="button" onclick={() => (open = false)}>Cancel</button>
      <button class="primary" type="submit" disabled={busy || !name.trim()}>{taken ? "Replace the view" : "Save view"}</button>
    </div>
  </form>
</Modal>

<style>
  .form {
    display: flex;
    flex-direction: column;
    gap: 0.6rem;
  }
  .form p {
    margin: 0;
  }
  .end {
    justify-content: flex-end;
  }
</style>
