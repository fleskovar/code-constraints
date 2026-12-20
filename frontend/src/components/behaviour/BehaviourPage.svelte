<script lang="ts">
  // The Behaviour page: what the code does, in three views.
  //   Spine         one function's execution spine (`cdec esd`)
  //   Components    who reads, writes, calls and holds whom (`cdec components`)
  //   Architecture  services, stores, topics, external systems (`cdec architecture`)
  // The views link to each other: a function in a component edge or in a
  // relation's evidence opens its spine; a class opens on the class diagram.
  // A right click on a method or a class of the class diagram opens here.
  //
  // Above every diagram, the bar keeps it (a shared view of `.cdec/views/`)
  // and compares it with an older version: the snapshot of a view, a
  // snapshot, a commit. The changes are marked on the drawing and listed.
  import { api, type BehaviourIndex, type CompareView, type ProjectInfo, type ViewDiagram } from "../../lib/api";
  import type { CurrentDiagram } from "../../lib/diffMarks";
  import { behaviourNav, type BehaviourRequest } from "../../lib/state/behaviourNav.svelte";
  import ArchitectureView from "./ArchitectureView.svelte";
  import ComponentView from "./ComponentView.svelte";
  import DiagramBar from "./DiagramBar.svelte";
  import DiffPanel from "./DiffPanel.svelte";
  import SpineView from "./SpineView.svelte";

  type Tab = "spine" | "components" | "architecture";

  let {
    project,
    onShowClasses,
  }: {
    project: ProjectInfo;
    onShowClasses?: (names: string[]) => void;
  } = $props();

  let tab = $state<Tab>("spine");
  let index = $state<BehaviourIndex | null>(null);
  let indexError = $state("");
  let loading = $state(false);
  let fn = $state("");
  let filter = $state("");
  let scope = $state("all");
  let focusFile = $state("");
  let notice = $state("");

  // Comparison with an older version of the diagram on screen.
  let current = $state<CurrentDiagram | null>(null);
  let against = $state("");
  let activeView = $state("");
  let compare = $state<CompareView | null>(null);
  let compareBusy = $state(false);
  let compareError = $state("");
  let showOld = $state(false);

  async function loadIndex() {
    loading = true;
    indexError = "";
    try {
      index = await api.behaviour(project.id);
    } catch (e) {
      index = null;
      indexError = (e as Error).message;
    } finally {
      loading = false;
    }
    if (pending) apply(pending);
  }

  let lastProject = "";
  $effect(() => {
    if (project.id !== lastProject) {
      lastProject = project.id;
      fn = "";
      against = "";
      activeView = "";
      void loadIndex();
    }
  });

  // ---- requests from the class diagram ----------------------------------

  let pending: BehaviourRequest | null = null;
  let lastSeq = 0;
  $effect(() => {
    const req = behaviourNav.request;
    if (!req || req.seq === lastSeq) return;
    lastSeq = req.seq;
    pending = req;
    if (index || req.tab === "architecture") apply(req);
  });

  /** The function of a method of the class diagram: same owner and name, or
   *  the same class name and method (qualified names differ by language). */
  function resolve(m: NonNullable<BehaviourRequest["member"]>): string {
    const fns = index?.functions ?? [];
    const short = m.owner.split(".").at(-1) ?? m.owner;
    const exact = fns.find((f) => f.owner === m.owner && f.name === m.method);
    if (exact) return exact.qn;
    const named = fns.filter((f) => f.name === m.method && (f.owner.split(".").at(-1) ?? "") === short);
    const sameFile = m.file ? named.find((f) => m.file!.replace(/\\/g, "/").endsWith(f.file)) : undefined;
    return (sameFile ?? named[0])?.qn ?? "";
  }

  function apply(req: BehaviourRequest) {
    pending = null;
    notice = "";
    tab = req.tab;
    showOld = false;
    if (req.against !== undefined) against = req.against;
    if (req.view) {
      activeView = req.view;
      // A view alone: open its first diagram, against the snapshot it names.
      if (!req.fn && !req.member && !req.scope && !req.focusFile) void openFirst(req.view);
      return;
    }
    let qn = req.fn ?? "";
    if (req.member) {
      qn = resolve(req.member);
      if (!qn) notice = `No function ${req.member.owner}.${req.member.method}() in the behaviour model.`;
    }
    if (req.tab === "spine") {
      if (qn) fn = qn;
      filter = req.filter ?? "";
    } else if (req.tab === "components") {
      scope = req.scope ?? (qn ? `neighbourhood:${qn}` : scope);
    } else {
      focusFile = req.focusFile ?? "";
    }
  }

  async function openFirst(view: string) {
    try {
      const v = await api.getView(project.id, view);
      const first = (v.diagrams ?? [])[0] as ViewDiagram | undefined;
      if (first) openFromView(first, view);
      else notice = `The view “${v.name}” keeps no behaviour diagram yet.`;
    } catch (e) {
      notice = (e as Error).message;
    }
  }

  function spine(qn: string) {
    fn = qn;
    tab = "spine";
  }

  // ---- views and comparison -------------------------------------------------

  function openFromView(d: ViewDiagram, view: string) {
    showOld = false;
    tab = d.kind;
    if (d.kind === "spine") fn = d.target;
    else if (d.kind === "components") scope = d.target || "all";
    // A diagram of a view opens against the snapshot that the view names.
    against = `view:${view}`;
  }

  // The diagram on screen changes: no comparison of the old one lingers.
  let lastKey = "";
  $effect(() => {
    const key = current ? `${current.kind}|${current.target}` : "";
    if (key !== lastKey) {
      lastKey = key;
      showOld = false;
    }
  });

  let compareSeq = 0;
  $effect(() => {
    const cur = current;
    const spec = against;
    if (!cur || !spec) {
      compare = null;
      compareError = "";
      return;
    }
    const seq = ++compareSeq;
    compareBusy = true;
    compareError = "";
    api
      .compareDiagram(project.id, cur.kind, cur.target, spec)
      .then((c) => {
        if (seq === compareSeq) compare = c;
      })
      .catch((e: Error) => {
        if (seq === compareSeq) {
          compare = null;
          compareError = e.message;
        }
      })
      .finally(() => {
        if (seq === compareSeq) compareBusy = false;
      });
  });

  const comparing = $derived(compare && current && compare.diff.kind === current.kind ? compare : null);
</script>

<div class="behaviour">
  <nav class="tabs">
    <button class:active={tab === "spine"} onclick={() => (tab = "spine")}
      title="One function: its steps, the lanes it touches, where it waits, its hazards">Spine</button>
    <button class:active={tab === "components"} onclick={() => (tab = "components")}
      title="Which components read, write, call, create and hold which">Components</button>
    <button class:active={tab === "architecture"} onclick={() => (tab = "architecture")}
      title="Services, data stores, topics and external systems, and their relations">Architecture</button>
    <span class="grow"></span>
    {#if index}
      <span class="muted" title={index.source}>
        {index.functions.length} functions · {index.language}
        {#if index.spines.length}· {index.spines.length} watched{/if}
        {#if index.unresolved}· {index.unresolved} unresolved call sites{/if}
      </span>
    {/if}
    <button class="ghost" onclick={loadIndex} disabled={loading} title="Read the source again">
      {loading ? "Analysing…" : "Refresh"}
    </button>
  </nav>
  <DiagramBar {project} {current} bind:against bind:activeView onopen={openFromView} />
  {#if against && current}
    <DiffPanel
      compare={comparing}
      bind:showOld
      busy={compareBusy}
      error={compareError}
      onclose={() => {
        against = "";
        showOld = false;
      }}
    />
  {/if}
  {#if notice}<p class="notice-line">{notice}</p>{/if}
  <div class="view">
    {#if tab === "architecture"}
      <ArchitectureView {project} {index} onspine={spine} {focusFile} compare={comparing} {showOld}
        oncurrent={(c) => (current = c)} />
    {:else if indexError}
      <div class="notice">
        <p>{indexError}</p>
        <p class="muted">The Architecture tab works for any repository.</p>
      </div>
    {:else if !index}
      <p class="muted">Analysing what the code does…</p>
    {:else if tab === "spine"}
      <SpineView {project} {index} bind:fn bind:query={filter} {onShowClasses} compare={comparing} {showOld}
        oncurrent={(c) => (current = c)} />
    {:else}
      <ComponentView {project} {index} bind:scope onspine={spine} {onShowClasses} compare={comparing} {showOld}
        oncurrent={(c) => (current = c)} />
    {/if}
  </div>
</div>

<style>
  .behaviour {
    display: flex;
    flex-direction: column;
    height: 100%;
    min-height: 0;
    padding: 0.75rem 1rem;
    box-sizing: border-box;
    font-size: 0.9rem;
  }
  .tabs {
    display: flex;
    gap: 0.25rem;
    align-items: center;
    border-bottom: 1px solid var(--border);
    margin-bottom: 0.5rem;
  }
  .tabs > button:not(.ghost) {
    border: none;
    background: none;
    padding: 0.45rem 0.8rem;
    cursor: pointer;
    font: inherit;
    border-bottom: 2px solid transparent;
    color: var(--muted);
  }
  .tabs > button.active {
    color: var(--fg);
    border-bottom-color: var(--accent);
    font-weight: 600;
  }
  .ghost {
    margin-left: 0.5rem;
    margin-bottom: 0.25rem;
  }
  .grow {
    flex: 1;
  }
  .view {
    flex: 1;
    min-height: 0;
  }
  .muted {
    color: var(--muted);
  }
  .notice {
    padding: 1rem;
  }
  .notice-line {
    margin: 0 0 0.4rem;
    color: #b45309;
    font-size: 0.85rem;
  }
</style>
