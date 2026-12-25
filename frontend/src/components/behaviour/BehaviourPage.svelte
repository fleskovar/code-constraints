<script lang="ts">
  // The behaviour diagrams on the Diagrams page: what the code does.
  //   Spine         one function's execution spine (`cdec esd`)
  //   Components    who reads, writes, calls and holds whom (`cdec components`)
  //   Architecture  services, stores, topics, external systems (`cdec architecture`)
  // The tree of the page chooses the diagram (`kind`, `target`) and the version of the
  // code (`at`: a snapshot, or "" for the code of today). The diagrams link to each
  // other: a function in a component edge opens its spine, a class opens on the class
  // diagram. `onnavigate` asks the page for the other diagram.
  //
  // A diagram shows alone. For the code of today, "Compare with…" in the bar marks what
  // changed since an older version, and "Save to view" keeps the diagram.
  import { untrack } from "svelte";
  import { api, type BehaviourIndex, type CompareView, type ProjectInfo, type ViewDiagram } from "../../lib/api";
  import type { CurrentDiagram } from "../../lib/diffMarks";
  import type { BehaviourKind } from "../../lib/explorer";
  import { behaviourNav, type BehaviourRequest } from "../../lib/state/behaviourNav.svelte";
  import ArchitectureView from "./ArchitectureView.svelte";
  import ComponentView from "./ComponentView.svelte";
  import DiagramBar from "./DiagramBar.svelte";
  import DiffPanel from "./DiffPanel.svelte";
  import SpineView from "./SpineView.svelte";

  let {
    project,
    at = "",
    kind,
    target,
    stamp = "",
    onnavigate,
    onShowClasses,
  }: {
    project: ProjectInfo;
    /** `snapshot:<id>`, or "" for the code of today. */
    at?: string;
    kind: BehaviourKind;
    target: string;
    /** Changes when the code was read again: the functions load again. */
    stamp?: string;
    onnavigate: (kind: BehaviourKind, target: string) => void;
    onShowClasses?: (names: string[]) => void;
  } = $props();

  let index = $state<BehaviourIndex | null>(null);
  let indexError = $state("");
  let filter = $state("");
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

  let loadSeq = 0;
  async function loadIndex(version: string) {
    const seq = ++loadSeq;
    index = null;
    indexError = "";
    try {
      const found = await api.behaviour(project.id, version);
      if (seq !== loadSeq) return;
      index = found;
    } catch (e) {
      if (seq === loadSeq) indexError = (e as Error).message;
    }
    if (seq === loadSeq && pending) apply(pending);
  }

  $effect(() => {
    void project.id;
    void stamp;
    const version = at;
    against = "";
    activeView = "";
    notice = "";
    void loadIndex(version);
  });

  // ---- requests from the class diagram ----------------------------------

  let pending: BehaviourRequest | null = null;
  let lastSeq = 0;
  $effect(() => {
    const req = behaviourNav.request;
    // A request for another version of the code waits until the page shows that one.
    if (!req || req.seq === lastSeq || (req.at ?? "") !== at) return;
    lastSeq = req.seq;
    // Consumed: the next visit of the page must not open it again.
    behaviourNav.request = null;
    pending = req;
    if (untrack(() => index) || req.tab === "architecture") untrack(() => apply(req));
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
    showOld = false;
    if (req.against !== undefined) against = req.against;
    if (req.view) {
      activeView = req.view;
      // A view alone: open its first diagram.
      if (req.fn === undefined && req.scope === undefined && req.tab !== "architecture") void openFirst(req.view);
      return;
    }
    let qn = req.fn ?? "";
    if (req.member) {
      qn = resolve(req.member);
      if (!qn) notice = `No function ${req.member.owner}.${req.member.method}() in the behaviour model.`;
    }
    if (req.tab === "spine") {
      if (qn) onnavigate("spine", qn);
      filter = req.filter ?? "";
    } else if (req.tab === "components") {
      onnavigate("components", req.scope ?? (qn ? `neighbourhood:${qn}` : target || "all"));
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

  const spine = (qn: string) => onnavigate("spine", qn);

  // ---- views and comparison -------------------------------------------------

  function openFromView(d: ViewDiagram, view: string) {
    showOld = false;
    against = "";
    activeView = view;
    onnavigate(d.kind, d.target);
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
  {#if !at}
    <DiagramBar {project} {current} bind:against bind:activeView onopen={openFromView} />
  {/if}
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
    {#if kind === "architecture"}
      <ArchitectureView {project} {at} {index} onspine={spine} {focusFile} compare={comparing} {showOld}
        oncurrent={(c) => (current = c)} />
    {:else if indexError}
      <div class="notice">
        <p>{indexError}</p>
        <p class="muted">The Architecture diagram works for any repository.</p>
      </div>
    {:else if !index}
      <p class="muted">Analysing what the code does…</p>
    {:else if kind === "spine"}
      <SpineView {project} {at} {index} bind:fn={() => target, spine} bind:query={filter} {onShowClasses} compare={comparing} {showOld}
        oncurrent={(c) => (current = c)} />
    {:else}
      <ComponentView {project} {at} {index} bind:scope={() => target || "all", (s) => onnavigate("components", s)} onspine={spine} {onShowClasses} compare={comparing} {showOld}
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
