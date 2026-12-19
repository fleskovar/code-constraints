<script lang="ts">
  // Set up a codebase: its folders, its language, its name. The first codebase
  // makes the project (`cdec init`); the next ones are `cdec codebase add`.
  import "./journey/journey.css";
  import { api, LANG_LABELS, type Journey, type Lang, type ProjectInfo, type StartInfo } from "../lib/api";
  import { suggestName } from "../lib/folders";
  import Modal from "./editor/Modal.svelte";
  import FolderList from "./FolderList.svelte";

  let {
    site,
    sources = [],
    onclose,
    ondone,
  }: {
    /** The folder that holds `.cdec/`, or gets it, and the codebases in it. */
    site: StartInfo;
    sources?: string[];
    onclose: () => void;
    ondone: (project: ProjectInfo) => void;
  } = $props();

  // svelte-ignore state_referenced_locally
  let folders = $state([...sources]);
  // svelte-ignore state_referenced_locally
  let lang = $state<Lang>(site.lang ?? "python");
  let detected = $state<Lang | null>(null);
  let typedName = $state<string | null>(null);
  let first = $state("main");
  let journey = $state<Journey | "">("");
  let busy = $state(false);
  let error = $state("");

  const isNew = $derived(!site.configured);
  // The layout with one codebase and no name: its files move.
  const flat = $derived(site.codebases.some((c) => c.name === ""));
  const taken = $derived(flat ? [first] : site.codebases.map((c) => c.name));
  const name = $derived(typedName ?? (isNew ? "main" : suggestName(folders, taken)));

  // Suggest the language of the first folder. A choice of the user stays until
  // that folder changes.
  $effect(() => {
    const folder = folders[0];
    detected = null;
    if (!folder) return;
    const path = /^([a-z]:|[\\/])/i.test(folder) ? folder : `${site.root}/${folder}`;
    let stale = false;
    api
      .detectLanguage(path)
      .then((found) => {
        if (stale || !found.lang) return;
        detected = found.lang;
        lang = found.lang;
      })
      .catch(() => {});
    return () => (stale = true);
  });

  async function submit() {
    busy = true;
    error = "";
    try {
      ondone(
        await api.addCodebase({
          root: site.root,
          name: name.trim(),
          lang,
          sources: folders,
          journey,
          first: flat ? first.trim() : "",
        }),
      );
    } catch (e) {
      error = (e as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<Modal open title={isNew ? "Set up a cdec project" : "Add a codebase"} width="640px" {onclose}>
  <!-- Not a <form>: the buttons of the folder browser in it would submit it. -->
  <div class="jy form">
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    <p class="muted">
      {#if isNew}
        cdec writes the folder <code>.cdec/</code> in <code>{site.root}</code>: the settings, the
        rules and a snapshot of the architecture. It does not change your code.
      {:else}
        A codebase has its own language, rules, reference and timeline. Use one for each part of
        the project, for example the backend and the frontend.
      {/if}
    </p>

    <fieldset>
      <legend>Folders with the code</legend>
      <p class="muted">
        cdec reads only these folders. Package names start at each folder, so choose the folder
        that your imports start from.
      </p>
      <FolderList bind:folders root={site.root} />
    </fieldset>

    <div class="row">
      <label>
        <span>Language</span>
        <select bind:value={lang}>
          {#each Object.entries(LANG_LABELS) as [value, label] (value)}
            <option {value}>{label}</option>
          {/each}
        </select>
      </label>
      {#if detected === lang}<span class="muted">detected</span>{/if}
    </div>

    <label>
      <span>Name</span>
      <input
        type="text"
        value={name}
        oninput={(e) => (typedName = e.currentTarget.value)}
        placeholder="backend"
        autocomplete="off"
      />
      <span class="muted">Its files go to <code>.cdec/{name.trim() || "…"}/</code>.</span>
    </label>

    {#if flat}
      <label class="card">
        <span>Name of the codebase that the project has now</span>
        <input type="text" bind:value={first} autocomplete="off" />
        <span class="muted">
          Its files move from <code>.cdec/</code> to <code>.cdec/{first.trim() || "…"}/</code>.
          The rules, the accepted issues, the locks and the history stay the same.
        </span>
      </label>
    {/if}

    <label>
      <span>Start</span>
      <select bind:value={journey}>
        <option value="">Choose from the code</option>
        <option value="brownfield">Adopt the code that exists</option>
        <option value="greenfield">Start a new design</option>
      </select>
      <span class="muted">The Project page gives the steps in the order of this choice.</span>
    </label>
  </div>
  {#snippet footer()}
    <div class="jy row">
      <button onclick={onclose}>Cancel</button>
      <button
        class="primary"
        onclick={submit}
        disabled={busy || folders.length === 0 || !name.trim() || (flat && !first.trim())}
      >
        {busy ? "Working…" : isNew ? "Set up the project" : "Add the codebase"}
      </button>
    </div>
  {/snippet}
</Modal>

<style>
  .form {
    display: flex;
    flex-direction: column;
    gap: 0.9rem;
  }
  fieldset {
    margin: 0;
    padding: 0.5rem 0.85rem 0.85rem;
    border: 1px solid var(--border);
    border-radius: 6px;
  }
  legend,
  label > span:first-child {
    font-weight: 600;
  }
  label {
    display: flex;
    flex-direction: column;
    gap: 0.25rem;
  }
  input,
  select {
    max-width: 18rem;
  }
</style>
