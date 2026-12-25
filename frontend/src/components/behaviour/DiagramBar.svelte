<script lang="ts">
  // The bar above every behaviour diagram: keep it, and see how it changed.
  //
  //   Compare with   an older version of the diagram on screen: the copy a
  //                  view recorded, a snapshot, a commit, any git revision.
  //   Save to view   add the diagram to a saved view of `.cdec/views/` (a new
  //                  one, or one that exists). The view names a snapshot of the code of now.
  // The comparison is off until the user asks for it. A diagram that the user opened
  // from a saved view shows the other diagrams of that view below the bar.
  import {
    api,
    type BehaviourVersions,
    type ProjectInfo,
    type ViewDiagram,
    type ViewSummary,
  } from "../../lib/api";
  import { diagramLabel, type CurrentDiagram as Current } from "../../lib/diffMarks";

  let {
    project,
    current,
    against = $bindable(""),
    activeView = $bindable(""),
    onopen,
  }: {
    project: ProjectInfo;
    current: Current | null;
    against?: string;
    /** The view whose diagrams are listed (its file name). */
    activeView?: string;
    /** Open one diagram of a view. */
    onopen: (d: ViewDiagram, view: string) => void;
  } = $props();

  let versions = $state<BehaviourVersions | null>(null);
  let message = $state("");
  let saving = $state(false);
  let saveOpen = $state(false);
  let newName = $state("");
  let customRev = $state("");
  // The choice of the older version shows after "Compare with…".
  let choosing = $state(false);
  const comparing = $derived(choosing || !!against);

  async function reload() {
    try {
      versions = await api.behaviourVersions(project.id);
    } catch (e) {
      message = (e as Error).message;
    }
  }

  let lastProject = "";
  $effect(() => {
    if (project.id !== lastProject) {
      lastProject = project.id;
      void reload();
    }
  });

  // A view made elsewhere (another tab, the CLI): read the list again.
  let lastAsked = "";
  $effect(() => {
    const v = activeView;
    if (v && versions && v !== lastAsked && !versions.views.some((x) => x.filename === v)) {
      lastAsked = v;
      void reload();
    }
  });

  const same = (d: ViewDiagram) => !!current && d.kind === current.kind && d.target === current.target;
  // The views that hold the diagram on screen: those can compare with their snapshot.
  const holding = $derived((versions?.views ?? []).filter((v) => v.diagrams.some(same)));
  const shown = $derived<ViewSummary | undefined>((versions?.views ?? []).find((v) => v.filename === activeView));
  const snapshots = $derived((versions?.snapshots ?? []).filter((s) => s.diagrams));

  function recordedOf(v: ViewSummary): string {
    const d = v.diagrams.find(same);
    const at = d?.recorded.at?.slice(0, 10) ?? "";
    const commit = d?.recorded.commit ? ` @ ${d.recorded.commit.slice(0, 7)}` : "";
    return at ? ` (recorded ${at}${commit})` : "";
  }

  function fileOf(name: string): string {
    let stem = name.trim().toLowerCase().replace(/[^a-z0-9_-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 57) || "view";
    if (!/^[a-z0-9]/.test(stem)) stem = "v" + stem;
    return `${stem}.json`;
  }

  async function saveTo(filename: string, name = "") {
    if (!current) return;
    saving = true;
    message = "";
    try {
      const v = await api.addDiagramToView(project.id, filename, {
        kind: current.kind,
        target: current.target,
        title: current.title,
        name,
      });
      message = `Saved to the view “${v.name}”, recorded as it is now.`;
      saveOpen = false;
      newName = "";
      activeView = v.filename;
      await reload();
    } catch (e) {
      message = (e as Error).message;
    } finally {
      saving = false;
    }
  }

  async function recordAll() {
    if (!shown) return;
    try {
      await api.recordView(project.id, shown.filename);
      message = `Every diagram of “${shown.name}” is recorded again, as the code is now.`;
      await reload();
    } catch (e) {
      message = (e as Error).message;
    }
  }

  async function removeFromView(d: ViewDiagram) {
    if (!shown) return;
    try {
      await api.removeDiagramFromView(project.id, shown.filename, d.kind, d.target);
      await reload();
    } catch (e) {
      message = (e as Error).message;
    }
  }

  function compareRev(e: Event) {
    e.preventDefault();
    const ref = customRev.trim();
    if (ref) against = `rev:${ref}`;
  }
</script>

<div class="diagrambar">
  <div class="row">
    {#if !comparing}
      <button disabled={!current} onclick={() => (choosing = true)} title="Mark what changed since a snapshot, a commit or a saved view"
        >Compare with…</button
      >
    {:else}
    <label class="cmp" title="Compare the diagram on screen with an older version of it">
      Compare with
      <select bind:value={against} disabled={!current}>
        <option value="">— nothing —</option>
        {#if holding.length}
          <optgroup label="The snapshot of a view">
            {#each holding as v (v.filename)}
              <option value={`view:${v.filename}`}>{v.name}{recordedOf(v)}</option>
            {/each}
          </optgroup>
        {/if}
        {#if snapshots.length}
          <optgroup label="Snapshots">
            {#each snapshots as s (s.id)}
              <option value={`snapshot:${s.id}`}>{s.name}</option>
            {/each}
          </optgroup>
        {/if}
        {#if versions?.commits.length}
          <optgroup label="Commits">
            {#each versions.commits as c (c.ref)}
              <option value={`rev:${c.ref}`}>{c.ref.slice(0, 7)} {c.date} · {c.summary}</option>
            {/each}
          </optgroup>
        {/if}
        {#if against && !against.startsWith("view:") && !against.startsWith("snapshot:") && !versions?.commits.some((c) => `rev:${c.ref}` === against)}
          <option value={against}>{against.replace(/^rev:([0-9a-f]{7})[0-9a-f]{33,}$/, "commit $1")}</option>
        {/if}
      </select>
    </label>
    <form onsubmit={compareRev} class="rev">
      <input placeholder="any git revision (main, HEAD~3, v1.2)" bind:value={customRev} disabled={!current} />
      <button type="submit" disabled={!current || !customRev.trim()}>Compare</button>
    </form>
    <button
      onclick={() => {
        choosing = false;
        against = "";
      }}>Stop comparing</button
    >
    {/if}
    <span class="grow"></span>
    <div class="save">
      <button disabled={!current || saving} onclick={() => (saveOpen = !saveOpen)}
        title="Keep this diagram in a saved view of .cdec/views/. The view names a snapshot of the code of now">
        Save to view ▾
      </button>
      {#if saveOpen}
        <div class="pop">
          {#each versions?.views ?? [] as v (v.filename)}
            <button class="item" onclick={() => saveTo(v.filename)}>
              {v.name} <span class="muted">{v.diagrams.length} diagram(s), {v.classes} class(es)</span>
            </button>
          {/each}
          <form
            onsubmit={(e) => {
              e.preventDefault();
              if (newName.trim()) void saveTo(fileOf(newName), newName.trim());
            }}
          >
            <input placeholder="New view, e.g. Game loop" bind:value={newName} />
            <button type="submit" disabled={!newName.trim()}>Create</button>
          </form>
        </div>
      {/if}
    </div>
  </div>
  {#if shown}
    <div class="row chips">
      <span class="muted">{shown.name}:</span>
      {#each shown.diagrams as d, i (i)}
        <span class="chip" class:on={same(d)}>
          <button class="open" onclick={() => onopen(d, shown.filename)}
            title={`${d.kind} ${d.target} — recorded ${d.recorded.at?.slice(0, 16).replace("T", " ") ?? "?"}${d.recorded.commit ? " at " + d.recorded.commit.slice(0, 7) : ""}`}
            >{diagramLabel(d)}</button
          ><button class="rm" onclick={() => removeFromView(d)} title="Remove from the view">×</button>
        </span>
      {/each}
      <button class="ghost" onclick={recordAll}
        title="Record every diagram of the view again, as the code is now: the new baseline to compare with">
        Record all again
      </button>
    </div>
  {/if}
  {#if message}<p class="msg">{message}</p>{/if}
</div>

<style>
  .diagrambar {
    font-size: 0.82rem;
    margin-bottom: 0.45rem;
  }
  .row {
    display: flex;
    gap: 0.6rem;
    align-items: center;
    flex-wrap: wrap;
  }
  .grow {
    flex: 1;
  }
  select {
    max-width: 22rem;
    font: inherit;
  }
  .rev input {
    width: 14rem;
    font: inherit;
    padding: 0.1rem 0.3rem;
  }
  .save {
    position: relative;
  }
  .pop {
    position: absolute;
    right: 0;
    top: 1.8rem;
    z-index: 20;
    background: #fff;
    border: 1px solid var(--border);
    border-radius: 6px;
    box-shadow: 0 6px 20px rgba(0, 0, 0, 0.15);
    padding: 0.35rem;
    min-width: 18rem;
    display: flex;
    flex-direction: column;
    gap: 0.2rem;
  }
  .pop .item {
    text-align: left;
    border: none;
    background: none;
    padding: 0.25rem 0.4rem;
    cursor: pointer;
    font: inherit;
    border-radius: 4px;
  }
  .pop .item:hover {
    background: var(--hover);
  }
  .pop form {
    display: flex;
    gap: 0.3rem;
    border-top: 1px solid var(--border);
    padding-top: 0.35rem;
  }
  .pop input {
    flex: 1;
    font: inherit;
  }
  .chips {
    margin-top: 0.35rem;
  }
  .chip {
    display: inline-flex;
    border: 1px solid var(--border);
    border-radius: 999px;
    overflow: hidden;
  }
  .chip.on {
    border-color: var(--accent);
    background: #eff6ff;
  }
  .chip button {
    border: none;
    background: none;
    cursor: pointer;
    font: inherit;
    padding: 0.1rem 0.5rem;
  }
  .chip .rm {
    color: var(--muted);
    padding: 0.1rem 0.4rem 0.1rem 0.1rem;
  }
  .muted {
    color: var(--muted);
  }
  .msg {
    margin: 0.3rem 0 0;
    color: var(--muted);
  }
</style>
