<script lang="ts">
  // "Set layer…": put the selected classes in one layer. The list holds the
  // layers of the draft; a new layer joins the list and is selected. The
  // change is a `layer` tag on each class of the draft, as the code writes it.
  import {
    addLayer,
    closeLayerModal,
    draftLayers,
    findClass,
    layerNameError,
    layerOf,
    layerState,
    setLayer,
  } from "../../lib/state/editor.svelte";
  import LayersHelp from "../panel/LayersHelp.svelte";
  import Modal from "./Modal.svelte";

  let { targets }: { targets: string[] } = $props();

  const NONE = "\u0000none";
  // The layers of the draft, with the layers that the user made and that no class has yet.
  const layers = $derived(draftLayers());
  const names = $derived(layers.map((l) => l.name));
  // The layer that the targets share now. Else the first layer of the list.
  // svelte-ignore state_referenced_locally
  const now = new Set(targets.map((q) => layerOf(findClass(q)?.rules)));
  const shared = now.size === 1 ? [...now][0] : "";
  // svelte-ignore state_referenced_locally
  let choice = $state(shared || (layers.length ? layers[0].name : NONE));
  let fresh = $state("");
  let error = $state("");

  function add() {
    const name = fresh.trim();
    error = layerNameError(name);
    if (error) return;
    addLayer(name);
    choice = name;
    fresh = "";
  }

  function apply() {
    setLayer(targets, choice === NONE ? null : choice);
    closeLayerModal();
  }

  const countOf = (name: string) => layers.find((l) => l.name === name)?.count ?? 0;
</script>

<Modal
  open
  title={targets.length === 1 ? `Set the layer of ${targets[0].split(".").at(-1)}` : `Set the layer of ${targets.length} classes`}
  width="440px"
  onclose={closeLayerModal}
>
  <div class="body">
    <p class="muted">
      Choose a layer, or make a new one. Each class gets the <code>layer</code> tag in the draft.
      <LayersHelp />
    </p>
    <div class="list" role="radiogroup" aria-label="Layers">
      {#each names as name (name)}
        <label class:active={choice === name}>
          <input type="radio" name="layer" value={name} bind:group={choice} />
          <span class="name">{name}</span>
          <span class="muted">{countOf(name) ? `${countOf(name)} classes` : "new"}</span>
        </label>
      {/each}
      <label class:active={choice === NONE}>
        <input type="radio" name="layer" value={NONE} bind:group={choice} />
        <span class="name">No layer</span>
        <span class="muted">remove the tag</span>
      </label>
    </div>
    <form
      class="new"
      onsubmit={(e) => {
        e.preventDefault();
        add();
      }}
    >
      <!-- svelte-ignore a11y_autofocus -->
      <input
        placeholder="New layer, for example domain"
        aria-label="Name of a new layer"
        bind:value={fresh}
        autofocus={layers.length === 0}
      />
      <button type="submit" disabled={!fresh.trim()}>Add</button>
      <button type="button" onclick={() => (layerState.managerOpen = true)}>Manage…</button>
    </form>
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    {#if choice !== NONE && countOf(choice) === 0}
      <p class="muted">
        A new layer is not in the rule <code>layer-dependencies</code> yet. Add it on the Rules page, or
        the check can report its references.
      </p>
    {/if}
  </div>
  {#snippet footer()}
    <button onclick={closeLayerModal}>Cancel</button>
    <button class="primary" onclick={apply}>
      {choice === NONE ? "Remove the layer" : `Set layer “${choice}”`}
    </button>
  {/snippet}
</Modal>

<style>
  .body {
    font-size: 0.88rem;
  }
  .body > p {
    margin: 0 0 0.6rem;
  }
  .list {
    display: flex;
    flex-direction: column;
    gap: 0.15rem;
    max-height: 16rem;
    overflow: auto;
    border: 1px solid var(--border, #e5e7eb);
    border-radius: 6px;
    padding: 0.25rem;
  }
  label {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    padding: 0.3rem 0.4rem;
    border-radius: 4px;
    cursor: pointer;
  }
  label:hover {
    background: var(--hover, #f1f5f9);
  }
  label.active {
    background: #eff4ff;
  }
  .name {
    flex: 1;
    font-weight: 500;
  }
  .new {
    display: flex;
    gap: 0.4rem;
    margin-top: 0.6rem;
  }
  .new input {
    flex: 1;
    padding: 0.35rem 0.5rem;
    border: 1px solid var(--border, #cbd5e1);
    border-radius: 4px;
    font: inherit;
  }
  .muted {
    color: var(--muted, #64748b);
    font-size: 0.8rem;
  }
  .error {
    color: #b91c1c;
    font-size: 0.8rem;
    margin: 0.3rem 0 0;
  }
</style>
