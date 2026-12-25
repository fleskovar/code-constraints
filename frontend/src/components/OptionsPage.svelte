<script lang="ts">
  // The options of the project, as a hierarchy: a codebase, and below it its
  // language, its code folders, its engine and its reference. Then what runs by
  // itself, and the data. The other pages show work; only this one is settings.
  import "./journey/journey.css";
  import { tick } from "svelte";
  import { api, LANG_LABELS, type CodebaseInfo, type JourneyStatus, type Lang, type ProjectInfo, type StartInfo, type XmiInfo } from "../lib/api";
  import { askRemove, snapshotTarget } from "../lib/state/assetActions.svelte";
  import { outdated } from "../lib/state/assets.svelte";
  import AgentHookSwitch from "./journey/AgentHookSwitch.svelte";
  import BackendCard from "./journey/BackendCard.svelte";
  import Icon, { type IconName } from "./journey/Icon.svelte";
  import ScopeCard from "./journey/ScopeCard.svelte";
  import { count } from "./journey/text";
  import { openWizard } from "./journey/wizards.svelte";

  let {
    project,
    site,
    status,
    xmi,
    section,
    onsection,
    onstatus,
    onlanguage,
    onfolders,
    oncodebase,
    onsetup,
    onreparse,
    onreference,
    onlibrary,
  }: {
    project: ProjectInfo;
    /** The project with all its codebases. */
    site: StartInfo | null;
    status: JourneyStatus | null;
    xmi: XmiInfo | null;
    /** The part to show: a page, or a page and an anchor (`codebase/folders`). */
    section: string;
    onsection: (id: string) => void;
    onstatus: (next: JourneyStatus) => void;
    /** The language changed: open this project in place of the old one. */
    onlanguage: (next: ProjectInfo) => Promise<void> | void;
    /** The folders changed: read the code again. */
    onfolders: (root: string) => Promise<void> | void;
    oncodebase: (codebase: CodebaseInfo) => void;
    /** Set up a project in `root`, or add a codebase to the one that is there. */
    onsetup: (root: string, sources: string[]) => void;
    onreparse: () => Promise<void> | void;
    /** Show the reference on the Diagrams page. */
    onreference: () => void;
    onlibrary: (section: string) => void;
  } = $props();

  const PARTS: { id: string; label: string; icon: IconName }[] = [
    { id: "language", label: "Language", icon: "code" },
    { id: "folders", label: "Code folders", icon: "folder" },
    { id: "engine", label: "Analysis engine", icon: "gear" },
    { id: "reference", label: "Reference", icon: "flag" },
  ];
  const page = $derived(["automation", "data"].includes(section.split("/")[0]) ? section.split("/")[0] : "codebase");
  const anchor = $derived(section.split("/")[1] ?? "");
  const codebaseName = $derived(project.codebase || "main");
  const others = $derived((site?.codebases ?? []).filter((c) => c.name !== project.codebase));

  $effect(() => {
    if (!anchor || !status) return;
    void tick().then(() => document.getElementById(`opt-${anchor}`)?.scrollIntoView({ behavior: "smooth", block: "start" }));
  });

  // ---- the language ----
  let detected = $state<Lang | null>(null);
  let busy = $state(false);
  let error = $state("");
  $effect(() => {
    const id = project.id;
    void status?.diagrams_folders;
    detected = null;
    api.language(id).then((l) => project.id === id && (detected = l.detected)).catch(() => {});
  });
  async function setLanguage(lang: Lang) {
    if (lang === project.lang) return;
    busy = true;
    error = "";
    try {
      await onlanguage(await api.setLanguage(project.id, lang));
    } catch (e) {
      error = (e as Error).message;
    } finally {
      busy = false;
    }
  }

  // The names of the classes come from the folders and the language, so a change of
  // one of them leaves snapshots that do not fit the code any more.
  const old = $derived(outdated());

  function onScopes(next: JourneyStatus) {
    const moved = next.diagrams_folders.join() !== status?.diagrams_folders.join();
    onstatus(next);
    if (moved) void onfolders(next.root);
  }

  let reading = $state(false);
  async function reparse() {
    reading = true;
    try {
      await onreparse();
    } finally {
      reading = false;
    }
  }
  async function migrate() {
    try {
      onstatus(await api.migrate(project.id));
    } catch (e) {
      error = (e as Error).message;
    }
  }
</script>

<div class="jy options">
  <nav class="side" aria-label="The options">
    <h3>Codebases</h3>
    <button class="nav" class:active={page === "codebase" && !anchor} onclick={() => onsection("codebase")}
      ><Icon name="boxes" size={15} /> <strong>{codebaseName}</strong></button
    >
    <div class="kids">
      {#each PARTS as p (p.id)}
        <button class="nav" class:active={page === "codebase" && anchor === p.id} onclick={() => onsection(`codebase/${p.id}`)}
          ><Icon name={p.icon} size={14} /> {p.label}</button
        >
      {/each}
    </div>
    {#each others as c (c.name)}
      <button class="nav" onclick={() => oncodebase(c)} title="Open the options of this codebase"><Icon name="boxes" size={15} /> {c.name}</button>
    {/each}
    {#if status?.configured}
      <button
        class="nav add"
        onclick={() => onsetup(status!.root, [])}
        title="Another part of the project with its own language, folders, rules and reference: a frontend, a second service">+ Add a codebase…</button
      >
    {/if}
    <h3>Project</h3>
    <button class="nav" class:active={page === "automation"} onclick={() => onsection("automation")}><Icon name="gate" size={15} /> Automatic checks</button>
    <button class="nav" class:active={page === "data"} onclick={() => onsection("data")}><Icon name="refresh" size={15} /> Data and files</button>
  </nav>

  <div class="main">
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    {#if status?.error}<p class="error" role="alert">{status.error}</p>{/if}

    {#if page === "codebase"}
      <h2>Codebase {codebaseName}</h2>
      <p class="muted">
        What cdec reads, and how. {#if status?.configured}The settings are in <code>{status.config_dir}/rules.yaml</code>.{/if}
      </p>
      {#if status && !status.configured}
        <div class="notice info">
          <span class="grow">This folder has no <code>.cdec/</code> yet. The setup asks for the folders, the language and how you start.</span>
          <button class="primary" onclick={() => onsetup(status!.root, [project.path])}>Set up this project…</button>
        </div>
      {/if}
      {#if old.length}
        <div class="notice">
          <span class="grow">
            <strong>{count(old.length, "snapshot")} {old.length === 1 ? "does" : "do"} not fit these options:</strong>
            other folders or another language. A comparison with one of them shows every class as changed.
          </span>
          <button onclick={() => askRemove(old.map(snapshotTarget))}>Delete {old.length === 1 ? "it" : "them"}…</button>
          <button onclick={() => onlibrary("snapshots")}>See the snapshots</button>
        </div>
      {/if}

      <ul class="tree">
        <li id="opt-language">
          <h3><Icon name="code" size={15} /> Language</h3>
          <div class="row">
            <select aria-label="The language of the code" value={project.lang} disabled={busy} onchange={(e) => setLanguage(e.currentTarget.value as Lang)}>
              {#each Object.entries(LANG_LABELS) as [id, label] (id)}<option value={id}>{label}</option>{/each}
            </select>
            {#if busy}
              <span class="muted">Reading the code again…</span>
            {:else if detected && detected !== project.lang}
              <span class="badge warn">The files look like {LANG_LABELS[detected]}</span>
              <button class="primary" onclick={() => setLanguage(detected!)}>Change to {LANG_LABELS[detected]}</button>
            {:else if detected}
              <span class="badge good">The files are {LANG_LABELS[detected]}</span>
            {/if}
          </div>
          <p class="muted">A codebase has one language. cdec reads the code again after a change. For a second language, add a codebase.</p>
        </li>
        {#if status?.configured}
          <li id="opt-folders">
            <h3><Icon name="folder" size={15} /> Code folders</h3>
            <ScopeCard {project} {status} onchange={onScopes} />
          </li>
          <li id="opt-engine">
            <h3><Icon name="gear" size={15} /> Analysis engine</h3>
            <BackendCard {project} {status} onchange={onstatus} />
          </li>
          <li id="opt-reference">
            <h3><Icon name="flag" size={15} /> Reference</h3>
            <p>
              {#if status.goal}The reference is a goal: <strong>{status.goal.title}</strong>.
              {:else if status.reference}The reference is the code of an earlier time.
              {:else}There is no reference model yet.{/if}
            </p>
            <div class="row">
              {#if status.reference}<button onclick={onreference}>Open the reference</button>{/if}
              <button onclick={() => openWizard({ kind: "accept-code" })}>Accept the code as the reference…</button>
            </div>
            <p class="muted"><code>cdec check</code> compares the code with <code>.cdec/reference.xmi</code>.</p>
          </li>
        {:else if !status}
          <li class="muted">Loading…</li>
        {/if}
      </ul>
    {:else if page === "automation"}
      <h2>Automatic checks</h2>
      <p class="muted">Where <code>cdec check</code> runs with nobody at the keyboard.</p>
      <ul class="tree">
        <li>
          <h3>Coding agent</h3>
          <AgentHookSwitch {project} />
        </li>
        <li>
          <h3>CI and pre-commit</h3>
          <p>A check on each commit or pull request. It fails only for issues that nobody accepted.</p>
          <button onclick={() => openWizard({ kind: "automate" })}>Set up the automatic check…</button>
        </li>
      </ul>
    {:else}
      <h2>Data and files</h2>
      <ul class="tree">
        <li>
          <h3>The code</h3>
          <p>The viewer read the code when the project opened. Read it again after a change in your editor.</p>
          <button disabled={reading} onclick={reparse}>{reading ? "Reading…" : "Read the code again"}</button>
        </li>
        <li>
          <h3>Export</h3>
          <p>The model of the code as an XMI file, the same as <code>cdec parse --out</code>.</p>
          {#if xmi}<a href={`/api/xmi/${xmi.id}/source`} download={`${project.codebase || "model"}.xmi`}>Download the XMI</a>{/if}
        </li>
        {#if status?.legacy.length}
          <li>
            <h3>Files of an older cdec</h3>
            <p><code>{status.legacy.join(", ")}</code> still work. Fold them into <code>rules.yaml</code>, so one file holds everything.</p>
            <button onclick={migrate}>Fold them in</button>
          </li>
        {/if}
      </ul>
    {/if}
  </div>
</div>

<style>
  .options {
    display: grid;
    grid-template-columns: 14rem minmax(0, 1fr);
    height: 100%;
  }
  .side {
    display: flex;
    flex-direction: column;
    gap: 0.1rem;
    padding: 0.75rem 0.5rem;
    background: var(--surface);
    border-right: 1px solid var(--border);
    overflow-y: auto;
  }
  .side h3 {
    margin: 0.6rem 0.5rem 0.2rem;
    font-size: 0.75rem;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    color: var(--muted);
  }
  .jy .nav {
    display: flex;
    align-items: center;
    gap: 0.45rem;
    border: 0;
    background: none;
    text-align: left;
    padding: 0.35rem 0.5rem;
  }
  .jy .nav.active {
    background: #dbeafe;
    color: #1e40af;
  }
  .jy .nav.add {
    color: var(--accent);
  }
  .kids {
    display: flex;
    flex-direction: column;
    margin-left: 0.95rem;
    padding-left: 0.35rem;
    border-left: 1px solid var(--border);
  }
  .main {
    overflow-y: auto;
    padding: 1rem 1.5rem 3rem;
  }
  .main > :global(*) {
    max-width: 56rem;
  }
  /* Each option hangs on the line of its codebase. */
  .tree {
    list-style: none;
    margin: 1rem 0 0 0.4rem;
    padding: 0;
    border-left: 2px solid var(--border);
  }
  .tree > li {
    position: relative;
    padding: 0 0 1.5rem 1.4rem;
  }
  .tree > li::before {
    content: "";
    position: absolute;
    left: 0;
    top: 0.7rem;
    width: 0.95rem;
    border-top: 2px solid var(--border);
  }
  .tree h3 {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    margin-bottom: 0.35rem;
  }
</style>
