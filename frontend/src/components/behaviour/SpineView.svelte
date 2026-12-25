<script lang="ts">
  // The Spine tab: every function of the behaviour model, and the execution
  // spine of the one picked. The watched spines (`@spine`) come first, with
  // the state of their lock. The list filters by name, by "writes" and by
  // "has a ?". With traces in `.cdec/traces/`, the spine can show what they
  // observed. Against an older version, the changes are marked.
  import {
    api,
    type BehaviourFunction,
    type BehaviourIndex,
    type CompareView,
    type EsdDoc,
    type EsdView,
    type ProjectInfo,
  } from "../../lib/api";
  import { diffMarks, type CurrentDiagram } from "../../lib/diffMarks";
  import EsdCanvas from "./EsdCanvas.svelte";
  import TraitChips from "../diagram/TraitChips.svelte";

  let {
    project,
    at = "",
    index,
    fn = $bindable(""),
    query = $bindable(""),
    onShowClasses,
    compare = null,
    showOld = false,
    oncurrent,
  }: {
    project: ProjectInfo;
    /** The version of the code: a snapshot, or "" for the code of today. */
    at?: string;
    index: BehaviourIndex;
    fn?: string;
    query?: string;
    onShowClasses?: (names: string[]) => void;
    compare?: CompareView | null;
    showOld?: boolean;
    oncurrent?: (c: CurrentDiagram | null) => void;
  } = $props();

  let writesOnly = $state(false);
  let unknownOnly = $state(false);
  let withTraces = $state(false);
  let view = $state<EsdView | null>(null);
  let busy = $state(false);
  let error = $state("");
  // Functions opened before, for Back.
  let trail = $state<string[]>([]);

  const shown = $derived.by(() => {
    const q = query.trim().toLowerCase();
    return index.functions.filter(
      (f) =>
        (!q || f.qn.toLowerCase().includes(q)) &&
        (!writesOnly || f.writes) &&
        (!unknownOnly || f.unknown),
    );
  });

  // The functions of the list, by class (or module).
  const groups = $derived.by(() => {
    const out = new Map<string, BehaviourFunction[]>();
    for (const f of shown) {
      const key = f.owner || f.qn.split(".").slice(0, -1).join(".") || "(module)";
      if (!out.has(key)) out.set(key, []);
      out.get(key)!.push(f);
    }
    return [...out.entries()];
  });

  let loadSeq = 0;
  async function load(name: string, traces: boolean, version: string) {
    const seq = ++loadSeq;
    busy = true;
    error = "";
    try {
      const v = await api.esd(project.id, name, traces, version);
      if (seq === loadSeq) view = v;
    } catch (e) {
      if (seq === loadSeq) {
        error = (e as Error).message;
        view = null;
      }
    } finally {
      if (seq === loadSeq) busy = false;
    }
  }

  $effect(() => {
    if (fn) void load(fn, withTraces, at);
    else view = null;
  });

  function open(name: string) {
    if (fn && fn !== name) trail = [...trail, fn];
    fn = name;
  }

  function back() {
    const prev = trail.at(-1);
    if (!prev) return;
    trail = trail.slice(0, -1);
    fn = prev;
  }

  const short = (qn: string, owner: string) => (owner ? qn.slice(owner.length + 1) : qn.split(".").at(-1));

  const watched = $derived(new Map(index.spines.map((s) => [s.qn, s])));
  const LOCK: Record<string, string> = {
    recorded: "locked: matches its recorded shape",
    changed: "locked: CHANGED since its recorded shape (cdec check fails)",
    unrecorded: "locked: no shape recorded yet (cdec check -A spines)",
    unchecked: "locked, but rules.yaml has no spine-lock rule: not checked",
  };

  $effect(() => {
    const tag = watched.get(fn);
    oncurrent?.(fn ? { kind: "spine", target: fn, title: tag?.name ?? "" } : null);
  });

  // Against an older version: the drawing of now or of then, with its marks.
  const older = $derived(showOld && compare?.old ? compare.old : null);
  const shownView = $derived<EsdView | null>(
    older ? { doc: older.doc as EsdDoc, svg: older.svg, text: "", observed: false } : view,
  );
  const marks = $derived(diffMarks("spine", compare?.diff, !!older));
  const command = $derived(
    `cdec esd ${fn}${withTraces ? " --traces .cdec/traces" : ""}`,
  );
</script>

<div class="spine">
  <aside class="list">
    <input type="search" placeholder="Filter functions" bind:value={query} />
    <label><input type="checkbox" bind:checked={writesOnly} /> writes, mutates or emits</label>
    <label><input type="checkbox" bind:checked={unknownOnly} /> calls something unresolved (?)</label>
    <p class="muted count">{shown.length} of {index.functions.length} functions</p>
    <div class="groups">
      {#if index.spines.length && !query && !writesOnly && !unknownOnly}
        <div class="group watched">
          <div class="gname" title="Functions tagged @spine: watched, recorded in every snapshot">Watched spines</div>
          {#each index.spines as s (s.qn)}
            <button class="fn" class:active={s.qn === fn} onclick={() => open(s.qn)}
              title={`${s.qn}${s.allow.length ? "\nallow: " + s.allow.join(", ") : ""}${s.forbid.length ? "\nforbid: " + s.forbid.join(", ") : ""}${s.lock ? "\n" + LOCK[s.lock] : ""}`}>
              <span class="name">{s.name || short(s.qn, s.owner)}
                {#if s.lock}<span class="lock {s.lock}">{s.lock === "changed" ? "⚠ locked" : "locked"}</span>{/if}
                <TraitChips traits={index.functions.find((f) => f.qn === s.qn)?.traits} /></span>
              <span class="eff">{s.name ? s.qn : s.owner}</span>
            </button>
          {/each}
        </div>
      {/if}
      {#each groups as [group, fns] (group)}
        <div class="group">
          <div class="gname" title={group}>{group}</div>
          {#each fns as f (f.qn)}
            <button
              class="fn"
              class:active={f.qn === fn}
              onclick={() => open(f.qn)}
              title={`${f.qn}\n${f.effects}`}
            >
              <span class="name">{short(f.qn, f.owner)} <TraitChips traits={f.traits} /></span>
              <span class="eff" class:unknown={f.unknown}>{f.effects}</span>
            </button>
          {/each}
        </div>
      {/each}
    </div>
  </aside>
  <section class="main">
    {#if !fn}
      <div class="empty">
        <p>Pick a function to draw its execution spine: its steps in program order, the lanes it
          touches, where it waits, and the hazards that shows.</p>
        <p class="muted">The drawing is the one <code>cdec esd</code> writes. It comes from the same
          effect summaries the behaviour rules check.</p>
      </div>
    {:else}
      <div class="bar">
        {#if trail.length}<button onclick={back} title="The spine opened before this one">← Back</button>{/if}
        {#if index.traces}
          <label title="Lay the traces of .cdec/traces/ over the spine"
            ><input type="checkbox" bind:checked={withTraces} /> Traces</label
          >
        {/if}
        {#if !at}<code class="cmd" title="The same diagram in a terminal">{command}</code>{/if}
        {#if busy}<span class="muted">Drawing…</span>{/if}
      </div>
      {#if error}
        <p class="error">{error}</p>
      {:else if shownView}
        <div class="canvas">
          <EsdCanvas view={shownView} onopen={open} {onShowClasses} diff={marks} />
        </div>
      {/if}
    {/if}
  </section>
</div>

<style>
  .spine {
    display: grid;
    grid-template-columns: 280px 1fr;
    gap: 0.75rem;
    height: 100%;
    min-height: 0;
  }
  .list {
    display: flex;
    flex-direction: column;
    gap: 0.3rem;
    min-height: 0;
    font-size: 0.85rem;
  }
  .list input[type="search"] {
    padding: 0.3rem 0.45rem;
    border: 1px solid var(--border);
    border-radius: 4px;
  }
  .count {
    margin: 0.2rem 0;
  }
  .groups {
    overflow: auto;
    flex: 1;
    min-height: 0;
  }
  .gname {
    font-weight: 600;
    font-size: 0.78rem;
    color: var(--muted);
    margin-top: 0.5rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .fn {
    display: flex;
    flex-direction: column;
    width: 100%;
    text-align: left;
    border: none;
    background: none;
    padding: 0.2rem 0.4rem;
    border-radius: 4px;
    cursor: pointer;
    font: inherit;
  }
  .fn:hover {
    background: var(--hover);
  }
  .fn.active {
    background: #dbeafe;
  }
  .name {
    font-family: ui-monospace, SFMono-Regular, monospace;
  }
  .eff {
    font-size: 0.72rem;
    color: var(--muted);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .eff.unknown {
    color: #6a1b9a;
  }
  .watched .gname {
    color: #6d28d9;
  }
  .lock {
    font-size: 0.68rem;
    margin-left: 0.3rem;
    padding: 0 0.3rem;
    border-radius: 3px;
    background: #ede9fe;
    color: #5b21b6;
    font-family: inherit;
  }
  .lock.changed {
    background: #fee2e2;
    color: #b91c1c;
  }
  .lock.unrecorded,
  .lock.unchecked {
    background: #fef3c7;
    color: #92400e;
  }
  .main {
    display: flex;
    flex-direction: column;
    min-height: 0;
  }
  .bar {
    display: flex;
    gap: 0.75rem;
    align-items: center;
    margin-bottom: 0.5rem;
    font-size: 0.85rem;
  }
  .cmd {
    background: var(--hover);
    padding: 0.1rem 0.4rem;
    border-radius: 3px;
    font-size: 0.78rem;
    user-select: all;
  }
  .canvas {
    flex: 1;
    min-height: 0;
  }
  .empty {
    max-width: 40rem;
    padding: 2rem 1rem;
  }
  .muted {
    color: var(--muted);
  }
  .error {
    color: #b91c1c;
  }
</style>
