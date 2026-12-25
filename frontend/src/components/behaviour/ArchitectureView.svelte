<script lang="ts">
  // The Architecture tab (spec 21): containers, data stores, topics and
  // external systems, derived from the repository, against the declared
  // layer (`.cdec/architecture.yaml`) and the pinned baseline. The drawing
  // is the one `cdec architecture` writes: undeclared relations red, stale
  // ones dotted. Click a container or a relation for its details, a finding
  // to mark what it is about. A class of the class diagram opens here with
  // the container that holds its file selected. Against an older version,
  // the containers and relations that changed are marked.
  import {
    api,
    type ArchRelation,
    type ArchitectureView,
    type BehaviourIndex,
    type CompareView,
    type ProjectInfo,
  } from "../../lib/api";
  import { diffMarks, type CurrentDiagram } from "../../lib/diffMarks";
  import SvgCanvas from "./SvgCanvas.svelte";
  import TraitChips from "../diagram/TraitChips.svelte";

  let {
    project,
    at = "",
    index,
    onspine,
    focusFile = "",
    compare = null,
    showOld = false,
    oncurrent,
  }: {
    project: ProjectInfo;
    /** The version of the code: a snapshot, or "" for the code of today. */
    at?: string;
    index: BehaviourIndex | null;
    onspine: (qn: string) => void;
    /** A source file: its container is selected. */
    focusFile?: string;
    compare?: CompareView | null;
    showOld?: boolean;
    oncurrent?: (c: CurrentDiagram | null) => void;
  } = $props();

  let withTraces = $state(false);
  let current = $state<ArchitectureView | null>(null);
  let busy = $state(false);
  let error = $state("");
  let container = $state("");
  let relation = $state<{ from: string; to: string } | null>(null);
  let finding = $state("");

  const functions = $derived(new Set((index?.functions ?? []).map((f) => f.qn)));

  async function load(traces: boolean, focus: string, version: string) {
    busy = true;
    error = "";
    try {
      current = await api.architecture(project.id, traces, focus, version);
      if (current.focus) {
        container = current.focus;
        relation = null;
      }
    } catch (e) {
      error = (e as Error).message;
    } finally {
      busy = false;
    }
  }

  $effect(() => {
    void load(withTraces, focusFile, at);
  });

  $effect(() => {
    oncurrent?.({ kind: "architecture", target: "", title: "" });
  });

  // Against an older version: the drawing of now or of then, with its marks.
  const older = $derived(showOld && compare?.old ? compare.old : null);
  const view = $derived<ArchitectureView | null>(
    older && current
      ? { ...current, doc: older.doc as ArchitectureView["doc"], svg: older.svg, findings: [], focus: "" }
      : current,
  );
  const marks = $derived(diffMarks("architecture", compare?.diff, !!older));

  function pick(data: Record<string, string>) {
    finding = "";
    if (data.from && data.to) {
      relation = { from: data.from, to: data.to };
      container = "";
    } else if (data.container) {
      container = data.container;
      relation = null;
    } else {
      container = "";
      relation = null;
    }
  }

  function status(r: ArchRelation): string {
    if ((r.derived || r.observed) && !r.declared) return "undeclared";
    if (r.declared && !r.derived && !r.observed) return "stale";
    return "";
  }

  const relations = $derived(
    relation ? (view?.doc.relations ?? []).filter((r) => r.from === relation!.from && r.to === relation!.to) : [],
  );
  const shownContainer = $derived(view?.doc.containers.find((c) => c.id === container));
  const containerRelations = $derived(
    container ? (view?.doc.relations ?? []).filter((r) => r.from === container || r.to === container) : [],
  );
  // A finding's detail names its relation: `category:from->to[:via]`.
  function endpoints(detail: string): { from: string; to: string } | null {
    const m = /^[a-z-]+:(?:[a-z_]+:)?([^:>]+)->([^:]+)/.exec(detail);
    return m ? { from: m[1], to: m[2] } : null;
  }
  const highlight = $derived.by(() => {
    if (!finding) return [];
    const ends = endpoints(finding);
    if (ends) return [`line[data-from="${CSS.escape(ends.from)}"][data-to="${CSS.escape(ends.to)}"]`];
    const f = view?.findings.find((x) => x.detail === finding);
    return f ? [`g[data-container="${CSS.escape(f.element)}"]`] : [];
  });
  const selected = $derived([
    ...(container ? [`g[data-container="${CSS.escape(container)}"]`] : []),
    ...(relation
      ? [`line[data-from="${CSS.escape(relation.from)}"][data-to="${CSS.escape(relation.to)}"]`]
      : []),
  ]);
  const yesno = (v: boolean | undefined) => (v === undefined ? "–" : v ? "yes" : "no");
</script>

<div class="arch">
  <div class="bar">
    {#if view?.traces}
      <label title="Lay the traces of .cdec/traces/ over the view: relations that ran are observed"
        ><input type="checkbox" bind:checked={withTraces} /> Traces</label
      >
    {/if}
    {#if !at}<code class="cmd">cdec architecture{withTraces ? " --traces .cdec/traces" : ""}</code>{/if}
    {#if !at && view && !view.declared}
      <span class="muted">No <code>.cdec/architecture.yaml</code> yet: every relation is derived only.
        <code>cdec architecture --derive</code> writes a first one.</span>
    {/if}
    {#if busy}<span class="muted">Deriving…</span>{/if}
  </div>
  {#if error}
    <p class="error">{error}</p>
  {:else if view}
    <div class="body">
      <div class="drawing">
        {#if view.doc.containers.length === 0}
          <p class="muted">No container found: no service entry point, compose, Kubernetes, Helm or
            Terraform file in the repository.</p>
        {:else}
          <SvgCanvas svg={view.svg} {selected} {highlight} diff={marks} onpick={pick} />
        {/if}
      </div>
      <aside class="details">
        {#if relations.length}
          {#each relations as r}
            <section class="rel">
              <h4>
                <code>{r.from}</code> → <code>{r.to}</code>{#if r.via}&nbsp;({r.via}){/if}
                {#if status(r)}<span class="tag {status(r)}">{status(r)}</span>{/if}
              </h4>
              <p>{r.style} · {r.kinds.join(", ")}</p>
              <p class="muted">declared {yesno(r.declared)} · derived {yesno(r.derived)} · observed {yesno(r.observed)}</p>
              {#if r.hazards?.length}
                <p>Hazards: {#each r.hazards as h, i}{i ? ", " : ""}<b>{h.split("@")[0]}</b> in <code>{h.split("@")[1]}</code>{/each}</p>
              {/if}
              <h5>Evidence</h5>
              <ul>
                {#each r.evidence as ev}
                  <li>
                    {#if functions.has(ev.esd)}
                      <button class="link" onclick={() => onspine(ev.esd)}>{ev.esd}</button>
                    {:else}<code>{ev.esd}</code>{/if}
                    <TraitChips traits={ev.traits} />
                    <span class="muted">{ev.file}:{ev.line}</span>
                    {#if ev.provenance === "observed"}<span class="obs">observed</span>{/if}
                  </li>
                {:else}
                  <li class="muted">Declared only.</li>
                {/each}
              </ul>
            </section>
          {/each}
        {:else if shownContainer}
          <h4>{shownContainer.label} <span class="muted">({shownContainer.kind})</span></h4>
          {#if shownContainer.technology}<p>{shownContainer.technology}</p>{/if}
          {#if shownContainer.multiplicity}<p>Runs ×{shownContainer.multiplicity}</p>{/if}
          {#if shownContainer.path}<p class="muted">{shownContainer.path}/ ({shownContainer.language})</p>{/if}
          {#if view.doc.skipped[shownContainer.id]}
            <p class="muted">Not analysed: {view.doc.skipped[shownContainer.id]}</p>
          {/if}
          <h5>Relations</h5>
          <ul>
            {#each containerRelations as r}
              <li>
                <button class="link" onclick={() => { relation = { from: r.from, to: r.to }; container = ""; }}>
                  {r.from === container ? `→ ${r.to}` : `← ${r.from}`}{r.via ? ` (${r.via})` : ""}
                </button>
                {#if status(r)}<span class="tag {status(r)}">{status(r)}</span>{/if}
              </li>
            {/each}
          </ul>
        {:else}
          <h4>Findings</h4>
          {#if view.findings.length === 0}
            <p class="muted">The derived view matches the declared layer and the baseline.</p>
          {/if}
          {#each view.findings as f}
            <button
              class="finding"
              class:active={finding === f.detail}
              onclick={() => (finding = finding === f.detail ? "" : f.detail)}
            >
              <b>{f.category}</b> <span class="muted">{f.element}</span>
              <span class="msg">{f.message}</span>
            </button>
          {/each}
          {#if view.doc.unresolved.length}
            <h4>Unresolved</h4>
            <p class="muted">Static analysis could not place these; traces can.</p>
            <ul>
              {#each view.doc.unresolved as u}
                <li><code>{u.container}</code>: {u.esd} <span class="muted">{u.file}:{u.line}</span> — {u.reason}</li>
              {/each}
            </ul>
          {/if}
          <p class="muted hint">Click a container or a relation for its details.</p>
        {/if}
      </aside>
    </div>
  {/if}
</div>

<style>
  .arch {
    display: flex;
    flex-direction: column;
    height: 100%;
    min-height: 0;
  }
  .bar {
    display: flex;
    gap: 0.75rem;
    align-items: center;
    flex-wrap: wrap;
    margin-bottom: 0.5rem;
    font-size: 0.85rem;
  }
  .cmd {
    background: var(--hover);
    padding: 0.1rem 0.4rem;
    border-radius: 3px;
    font-size: 0.78rem;
  }
  .body {
    display: grid;
    grid-template-columns: 1fr 340px;
    gap: 0.75rem;
    flex: 1;
    min-height: 0;
  }
  .drawing {
    min-height: 0;
  }
  .details {
    overflow: auto;
    font-size: 0.85rem;
  }
  h4 {
    margin: 0 0 0.4rem;
    font-size: 0.95rem;
  }
  h5 {
    margin: 0.6rem 0 0.2rem;
  }
  ul {
    margin: 0;
    padding-left: 1.1rem;
  }
  .rel + .rel {
    margin-top: 0.75rem;
    padding-top: 0.75rem;
    border-top: 1px solid var(--border);
  }
  .tag {
    font-size: 0.72rem;
    border-radius: 3px;
    padding: 0 0.3rem;
    margin-left: 0.3rem;
    background: var(--hover);
  }
  .tag.undeclared {
    background: #fee2e2;
    color: #b91c1c;
  }
  .tag.stale {
    background: #f3f4f6;
    color: #6b7280;
  }
  .obs {
    color: #2e7d32;
    font-weight: 600;
    margin-left: 0.3rem;
  }
  .finding {
    display: flex;
    flex-direction: column;
    gap: 0.1rem;
    width: 100%;
    text-align: left;
    margin-bottom: 0.4rem;
    padding: 0.4rem 0.5rem;
    border: 1px solid var(--border);
    border-left: 4px solid #dc2626;
    border-radius: 4px;
    background: #fff;
    cursor: pointer;
    font: inherit;
  }
  .finding.active {
    border-color: #7c3aed;
    background: #f5f3ff;
  }
  .link {
    border: none;
    background: none;
    color: var(--accent);
    cursor: pointer;
    padding: 0;
    font: inherit;
    text-decoration: underline;
  }
  .muted {
    color: var(--muted);
  }
  .error {
    color: #b91c1c;
  }
  .hint {
    margin-top: 0.75rem;
  }
</style>
