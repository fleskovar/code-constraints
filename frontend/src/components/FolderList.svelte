<script lang="ts">
  // The folders with the code of one codebase: add one, remove one. cdec reads
  // these folders and nothing else.
  import "./journey/journey.css";
  import { relativeTo } from "../lib/folders";
  import FolderBrowser from "./FolderBrowser.svelte";

  let {
    folders = $bindable(),
    root,
  }: {
    folders: string[];
    /** The folder that holds `.cdec/`. A folder in it shows as a relative path. */
    root: string;
  } = $props();

  let browsing = $state(false);

  function add(path: string) {
    browsing = false;
    const folder = relativeTo(path, root);
    if (!folders.includes(folder)) folders = [...folders, folder];
  }
</script>

<div class="jy list">
  {#if folders.length > 0}
    <ul>
      {#each folders as folder (folder)}
        <li class="row">
          <code class="grow">{folder === "." ? "the whole project folder" : folder}</code>
          <button
            aria-label="Remove the folder {folder}"
            onclick={() => (folders = folders.filter((f) => f !== folder))}>Remove</button
          >
        </li>
      {/each}
    </ul>
  {:else}
    <p class="muted">No folder yet.</p>
  {/if}
  <button onclick={() => (browsing = true)}>Add a folder…</button>
</div>

{#if browsing}
  <FolderBrowser start={root} onclose={() => (browsing = false)} onpick={add} />
{/if}

<style>
  ul {
    list-style: none;
    margin: 0 0 0.5rem;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 0.3rem;
  }
  .grow {
    flex: 1;
    min-width: 0;
    padding: 0.25rem 0.4rem;
    overflow-wrap: anywhere;
  }
</style>
