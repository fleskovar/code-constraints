<script lang="ts">
  // The Components tab (spec 19): which classes, lanes and resources read,
  // write, call, create and hold which, grouped by execution context. The
  // drawing is the one `cdec components` writes. Click a component for its
  // edges, an edge for the functions and lines behind it. Against an older
  // version, the components and edges that changed are marked.
  import {
    api,
    type BehaviourIndex,
    type CompareView,
    type ComponentEdge,
    type ComponentsView,
    type ProjectInfo,
  } from "../../lib/api";
  import { diffMarks, type CurrentDiagram } from "../../lib/diffMarks";
  import SvgCanvas from "./SvgCanvas.svelte";
  import TraitChips from "../diagram/TraitChips.svelte";

  let {
    project,
    at = "",
    index,
    scope = $bindable("all"),
    onspine,
    onShowClasses,
    compare = null,
    showOld = false,
    oncurrent,
  }: {
    project: ProjectInfo;
    /** The version of the code: a snapshot, or "" for the code of today. */
    at?: string;
    index: BehaviourIndex;
    scope?: string;
    /** Open the spine of a function. */
    onspine: (qn: string) => void;
    onShowClasses?: (names: string[]) => void;
    compare?: CompareView | null;
    showOld?: boolean;
    oncurrent?: (c: CurrentDiagram | null) => void;
  } = $props();

  // The kinds of an edge, in the words of the drawing (`ROLES` in component_svg.py).
  const WORDS: Record<string, string> = {
    calls: "calls", new: "creates", R: "reads", W: "writes", M: "changes", E: "emits", holds: "holds", resumes: "resumes",
  };
  const WARNINGS: Record<string, string> = { unguarded_write: "unguarded write", held_read: "held read", retained_access: "kept reference" };
  const words = (kinds: string[]) => kinds.map((k) => WORDS[k] ?? k).join(", ");

  let draft = $state("all");
  let current = $state<ComponentsView | null>(null);
  let busy = $state(false);
  let error = $state("");
  let component = $state("");
  let edge = $state<{ from: string; to: string } | null>(null);

  const functions = $derived(new Set(index.functions.map((f) => f.qn)));
  const traitsOf = $derived(new Map(index.functions.map((f) => [f.qn, f.traits ?? []])));
  const classes = $derived(new Set(index.functions.map((f) => f.owner).filter(Boolean)));

  async function load(s: string, version: string) {
    busy = true;
    error = "";
    try {
      current = await api.components(project.id, s, version);
      component = "";
      edge = null;
    } catch (e) {
      error = (e as Error).message;
    } finally {
      busy = false;
    }
  }

  $effect(() => {
    draft = scope;
    void load(scope, at);
  });

  $effect(() => {
    oncurrent?.({ kind: "components", target: scope, title: "" });
  });

  // Against an older version: the drawing of now or of then, with its marks.
  const older = $derived(showOld && compare?.old ? compare.old : null);
  const view = $derived<ComponentsView | null>(
    older ? { doc: older.doc as ComponentsView["doc"], svg: older.svg } : current,
  );
  const marks = $derived(diffMarks("components", compare?.diff, !!older));
  const shownComponent = $derived(view?.doc.components.find((c) => c.id === component));

  function apply(e: Event) {
    e.preventDefault();
    scope = draft.trim() || "all";
  }

  function pick(data: Record<string, string>) {
    if (data.from && data.to) {
      edge = { from: data.from, to: data.to };
      component = "";
    } else if (data.component) {
      component = data.component;
      edge = null;
    } else {
      component = "";
      edge = null;
    }
  }

  const shownEdge = $derived<ComponentEdge | undefined>(
    edge ? view?.doc.edges.find((e) => e.from === edge!.from && e.to === edge!.to) : undefined,
  );
  const touching = $derived(
    component ? (view?.doc.edges ?? []).filter((e) => e.from === component || e.to === component) : [],
  );
  const overlays = $derived((view?.doc.edges ?? []).filter((e) => e.overlay));
  const selected = $derived([
    ...(component ? [`g[data-component="${CSS.escape(component)}"]`] : []),
    ...(edge ? [`.edge[data-from="${CSS.escape(edge.from)}"][data-to="${CSS.escape(edge.to)}"]`] : []),
  ]);
  const highlight = $derived(
    touching.map((e) => `.edge[data-from="${CSS.escape(e.from)}"][data-to="${CSS.escape(e.to)}"]`),
  );
</script>

<div class="components">
  <form class="bar" onsubmit={apply}>
    <label for="cv-scope">Scope</label>
    <input id="cv-scope" bind:value={draft} list="cv-scopes" placeholder="all" />
    <datalist id="cv-scopes">
      <option value="all"></option>
      {#each [...classes].slice(0, 50) as c}
        <option value={`subsystem:${c.split(".").slice(0, -1).join(".") || c}`}></option>
      {/each}
    </datalist>
    <button type="submit">Show</button>
    <span class="muted">all · subsystem:&lt;ns&gt; · context:&lt;name&gt; · lane:&lt;glob&gt; ·
      neighbourhood:&lt;function&gt;[:depth] · component:&lt;A,B&gt;[:depth]</span>
    {#if busy}<span class="muted">Drawing…</span>{/if}
  </form>
  {#if error}
    <p class="error">{error}</p>
  {:else if view}
    <div class="body">
      <div class="drawing">
        {#if view.doc.edges.length === 0}
          <p class="muted">No interaction in this scope.</p>
        {:else}
          <SvgCanvas svg={view.svg} {selected} {highlight} diff={marks} onpick={pick} />
        {/if}
      </div>
      <aside class="details">
        {#if shownEdge}
          <h4><code>{shownEdge.from}</code> → <code>{shownEdge.to}</code></h4>
          <p>
            {words(shownEdge.kinds)}
            {#if shownEdge.crossContext}<span class="tag">across contexts</span>{/if}
            {#if shownEdge.overlay}<span class="tag bad">{WARNINGS[shownEdge.overlay ?? ""] ?? shownEdge.overlay}</span>{/if}
          </p>
          <h5>Behind it</h5>
          <ul>
            {#each shownEdge.evidence as ev}
              <li>
                <b>{words([ev.kind])}</b>
                {#if functions.has(ev.function)}
                  <button class="link" onclick={() => onspine(ev.function)}>{ev.function}</button>
                {:else}<code>{ev.function}</code>{/if}
                <TraitChips traits={traitsOf.get(ev.function)} />
                <span class="muted">{ev.file}:{ev.line}</span>
              </li>
            {/each}
          </ul>
        {:else if component}
          <h4><code>{component}</code></h4>
          {#if shownComponent?.traits?.length}<p><TraitChips traits={shownComponent.traits} /></p>{/if}
          {#if classes.has(component) && onShowClasses}
            <button class="link" onclick={() => onShowClasses?.([component])}>Show on the class diagram</button>
          {/if}
          <h5>Relations</h5>
          <ul>
            {#each touching as e}
              <li>
                <button class="link" onclick={() => (edge = { from: e.from, to: e.to })}>
                  {e.from === component ? `→ ${e.to}` : `← ${e.from}`}
                </button>
                {words(e.kinds)}
                {#if e.overlay}<span class="tag bad">{WARNINGS[e.overlay ?? ""] ?? e.overlay}</span>{/if}
              </li>
            {/each}
          </ul>
        {:else}
          <h4>Warnings</h4>
          {#if overlays.length === 0}
            <p class="muted">No line in this scope has a warning.</p>
          {/if}
          <ul>
            {#each overlays as e}
              <li>
                <button class="link" onclick={() => (edge = { from: e.from, to: e.to })}>
                  {e.from} → {e.to}
                </button>
                <span class="tag bad">{WARNINGS[e.overlay ?? ""] ?? e.overlay}</span>
              </li>
            {/each}
          </ul>
          <p class="muted hint">
            {view.doc.components.length} components, {view.doc.edges.length} relations. A component is
            right of the components that use it. Click a box or a line for its details.
          </p>
        {/if}
      </aside>
    </div>
  {/if}
</div>

<style>
  .components {
    display: flex;
    flex-direction: column;
    height: 100%;
    min-height: 0;
  }
  .bar {
    display: flex;
    gap: 0.5rem;
    align-items: center;
    flex-wrap: wrap;
    margin-bottom: 0.5rem;
    font-size: 0.85rem;
  }
  .bar input {
    min-width: 18rem;
    padding: 0.25rem 0.4rem;
    border: 1px solid var(--border);
    border-radius: 4px;
    font-family: ui-monospace, SFMono-Regular, monospace;
  }
  .body {
    display: grid;
    grid-template-columns: 1fr 320px;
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
  .tag {
    font-size: 0.72rem;
    background: var(--hover);
    border-radius: 3px;
    padding: 0 0.3rem;
    margin-left: 0.3rem;
  }
  .tag.bad {
    background: #fee2e2;
    color: #b91c1c;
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
