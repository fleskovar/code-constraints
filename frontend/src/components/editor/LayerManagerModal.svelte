<script lang="ts">
  // "Manage layers": make, rename and delete the layers of the draft. A layer
  // is the `layer` tag of its classes, so a rename changes the tag of each of
  // its classes and a delete takes the tag away from them. A dotted name is a
  // sub-layer; the list is sorted by name, so it follows its layer.
  import {
    addLayer,
    deleteLayer,
    draftLayers,
    layerNameError,
    layerState,
    renameLayer,
  } from "../../lib/state/editor.svelte";
  import { within } from "../../lib/layers";
  import LayersHelp from "../panel/LayersHelp.svelte";
  import Modal from "./Modal.svelte";

  const layers = $derived(draftLayers());
  const depth = (name: string) => name.split(".").length - 1;
  let fresh = $state("");
  let freshInput: HTMLInputElement | undefined = $state();

  // Start the name of a new sub-layer of `name` in the add field.
  function addSub(name: string) {
    fresh = name + ".";
    error = "";
    freshInput?.focus();
  }
  // The layer in the rename field, and its new name.
  let renaming = $state("");
  let draft = $state("");
  let error = $state("");

  function add() {
    const name = fresh.trim();
    error = layerNameError(name);
    if (error) return;
    addLayer(name);
    fresh = "";
  }

  function startRename(name: string) {
    renaming = name;
    draft = name;
    error = "";
  }

  function rename() {
    const to = draft.trim();
    if (to === renaming) return (renaming = "");
    error = layerNameError(to, renaming);
    if (error) return;
    renameLayer(renaming, to);
    renaming = "";
  }

  // A layer with sub-layers goes with them, as in a rename.
  const subs = (name: string) => layers.filter((l) => l.name !== name && within(l.name, name));
  function remove(name: string) {
    const count = layers.filter((l) => within(l.name, name)).reduce((n, l) => n + l.count, 0);
    const n = subs(name).length;
    const what = n ? `the layer "${name}" and its ${n} sub-layer${n === 1 ? "" : "s"}` : `the layer "${name}"`;
    if (count && !confirm(`Delete ${what}? ${count === 1 ? "One class loses" : `${count} classes lose`} the layer tag.`))
      return;
    deleteLayer(name);
  }

  const close = () => (layerState.managerOpen = false);
</script>

<Modal open title="Layers of the draft" width="480px" onclose={close}>
  <div class="body">
    <p class="muted">
      A layer is a tag on its classes. A rename changes the tag of each class, and a delete takes it
      away. The code does not change until you put the tags in it. <LayersHelp />
    </p>
    {#if layers.length === 0}
      <p class="muted empty">No layer yet. Add the first one below.</p>
    {:else}
      <ul class="list">
        {#each layers as l (l.name)}
          <li>
            {#if renaming === l.name}
              <form
                class="rename"
                onsubmit={(e) => {
                  e.preventDefault();
                  rename();
                }}
              >
                <!-- svelte-ignore a11y_autofocus -->
                <input bind:value={draft} aria-label="New name of the layer {l.name}" autofocus />
                <button type="submit" class="primary">Save</button>
                <button type="button" onclick={() => ((renaming = ""), (error = ""))}>Cancel</button>
              </form>
            {:else}
              <span class="swatch" style:margin-left="{depth(l.name) * 1.1}rem"></span>
              <span class="name">{l.name}</span>
              <span class="muted count"
                >{l.count
                  ? `${l.count} ${l.count === 1 ? "class" : "classes"}`
                  : subs(l.name).length
                    ? "only sub-layers"
                    : "not on a class yet"}</span
              >
              <button onclick={() => addSub(l.name)} title="Add a sub-layer of {l.name}">+ Sub-layer</button>
              <button onclick={() => startRename(l.name)} title="A rename also renames the sub-layers">Rename</button>
              <button class="danger" onclick={() => remove(l.name)} title="A delete also deletes the sub-layers">Delete</button>
            {/if}
          </li>
        {/each}
      </ul>
    {/if}
    <form
      class="new"
      onsubmit={(e) => {
        e.preventDefault();
        add();
      }}
    >
      <input
        bind:this={freshInput}
        placeholder="New layer, for example domain or domain.billing"
        aria-label="Name of a new layer"
        bind:value={fresh}
      />
      <button type="submit" disabled={!fresh.trim()}>Add</button>
    </form>
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    <p class="muted small">
      A dot makes a sub-layer: <code>domain.billing</code> is in <code>domain</code>. A new layer is
      not in the rule <code>layer-dependencies</code> yet. A sub-layer with no row of its own follows the
      row of its layer. Add a row on the Rules page.
    </p>
  </div>
  {#snippet footer()}
    <button class="primary" onclick={close}>Done</button>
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
    list-style: none;
    margin: 0;
    padding: 0.25rem;
    border: 1px solid var(--border, #e5e7eb);
    border-radius: 6px;
    max-height: 18rem;
    overflow: auto;
  }
  li {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    padding: 0.3rem 0.4rem;
    border-radius: 4px;
  }
  li:hover {
    background: var(--hover, #f1f5f9);
  }
  .swatch {
    width: 0.7rem;
    height: 0.7rem;
    border-radius: 2px;
    background: #2563eb;
    flex: none;
  }
  .name {
    flex: 1;
    font-weight: 500;
  }
  .count {
    font-size: 0.78rem;
  }
  li button {
    padding: 0.1rem 0.5rem;
    font-size: 0.78rem;
  }
  .danger {
    color: #b91c1c;
  }
  .rename,
  .new {
    display: flex;
    gap: 0.4rem;
    flex: 1;
  }
  .new {
    margin-top: 0.6rem;
  }
  input {
    flex: 1;
    padding: 0.35rem 0.5rem;
    border: 1px solid var(--border, #cbd5e1);
    border-radius: 4px;
    font: inherit;
  }
  .empty {
    font-style: italic;
  }
  .small {
    font-size: 0.78rem;
    margin-top: 0.6rem !important;
  }
  .error {
    color: #b91c1c;
    font-size: 0.8rem;
    margin: 0.3rem 0 0;
  }
  .muted {
    color: var(--muted, #64748b);
  }
</style>
