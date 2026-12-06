<script lang="ts">
  // The execution spine diagram of one function (spec 7, 15): the drawing of
  // `cdec esd`, with its details beside it. Click a step for its effects,
  // messages and callee; a lane for its kind and type; a hazard to mark the
  // steps it spans. A callee the model knows opens its own spine; a class
  // opens on the class diagram.
  import type { EsdDoc, EsdHazard, EsdStep, EsdView } from "../../lib/api";
  import SvgCanvas from "./SvgCanvas.svelte";
  import type { DiffMarks } from "../../lib/diffMarks";

  let {
    view,
    onopen,
    onShowClasses,
    diff = {},
  }: {
    view: EsdView;
    /** Open the spine of another function. */
    onopen: (qn: string) => void;
    onShowClasses?: (names: string[]) => void;
    /** What changed against an older version, to mark on the drawing. */
    diff?: DiffMarks;
  } = $props();

  const doc = $derived<EsdDoc>(view.doc);
  let step = $state<string>("");
  let lane = $state<string>("");
  let hazard = $state<string>("");

  // A new function clears the selection.
  let lastFocal = "";
  $effect(() => {
    if (doc.focal.name !== lastFocal) {
      lastFocal = doc.focal.name;
      step = lane = hazard = "";
    }
  });

  const shownStep = $derived<EsdStep | undefined>(doc.steps.find((s) => s.id === step));
  const shownLane = $derived(doc.lanes.find((l) => l.id === lane));
  const shownHazard = $derived<EsdHazard | undefined>(doc.hazards.find((h) => h.id === hazard));
  const order = $derived(new Map(doc.steps.map((s, i) => [s.id, i])));

  // The steps a hazard spans, from `from` to `to`.
  function spanned(h: EsdHazard): string[] {
    const a = order.get(h.from ?? "");
    const b = order.get(h.to ?? h.from ?? "");
    if (a === undefined) return [];
    const end = b === undefined ? a : b;
    return doc.steps.slice(Math.min(a, end), Math.max(a, end) + 1).map((s) => s.id);
  }

  const highlight = $derived(
    shownHazard ? spanned(shownHazard).map((id) => `g[data-step="${id}"]`) : [],
  );
  const selected = $derived([
    ...(step ? [`g[data-step="${step}"]`] : []),
    ...(lane ? [`g[data-lane="${CSS.escape(lane)}"]`] : []),
  ]);

  function pick(data: Record<string, string>) {
    if (data.step) {
      step = data.step;
      lane = "";
    } else if (data.lane) {
      lane = data.lane;
      step = "";
    } else {
      step = lane = "";
    }
  }

  function pickHazard(h: EsdHazard) {
    // Only the highlight: the hazard list stays in the panel.
    hazard = hazard === h.id ? "" : h.id;
  }

  const owner = $derived(doc.focal.owner?.symbol ?? "");
  const kindName: Record<string, string> = {
    R: "reads",
    W: "writes",
    M: "mutates",
    E: "emits on",
    N: "nondeterministic",
    "?": "unknown",
  };
</script>

<div class="esd-canvas">
  <header class="focal">
    <div class="sig">
      <code>{doc.focal.signature}</code>
      <span class="mult" title="How many instances run at once">×{doc.focal.multiplicity}</span>
      {#if doc.observed}
        <span class="obs" title="Invocations and spans the traces matched to this function">
          ◉ {doc.observed.invocations} traced run(s)
        </span>
      {/if}
    </div>
    <div class="where muted">
      {doc.focal.loc.file}:{doc.focal.loc.line}
      {#if owner && onShowClasses}
        · <button class="link" onclick={() => onShowClasses?.([owner])}>Show {doc.focal.owner?.display} on the class diagram</button>
      {/if}
    </div>
  </header>
  <div class="body">
    <div class="drawing">
      <SvgCanvas svg={view.svg} {highlight} {selected} {diff} onpick={pick} />
    </div>
    <aside class="details">
      {#if shownStep}
        <section>
          <h4>{shownStep.id} · {shownStep.kind}</h4>
          <p><code>{shownStep.label}</code></p>
          <p class="muted">{shownStep.loc.file}:{shownStep.loc.line}</p>
          {#if shownStep.observed}
            <p class="obs">◉ observed in {shownStep.observed.count} traced run(s)</p>
          {/if}
          {#if shownStep.callee}
            <p>
              Calls <code>{shownStep.callee.symbol}</code>
              {#if shownStep.callee.provenance === "observed"}<span class="obs">(observed)</span>{/if}
              {#if shownStep.callee.known}
                <button class="link" onclick={() => onopen(shownStep!.callee!.symbol)}>Open its spine</button>
              {/if}
            </p>
          {/if}
          {#if shownStep.resumeCondition}
            <p class="muted">Resumes when {shownStep.resumeCondition}</p>
          {/if}
          {#if shownStep.effects.length}
            <h5>Effects</h5>
            <ul>
              {#each shownStep.effects as e}
                <li class:unknown={e.kind === "?"}>
                  <b>{e.kind}</b>
                  {kindName[e.kind] ?? e.kind}
                  <code>{e.lane}</code>{#if e.target}&nbsp;({e.target}){/if}
                  <span class="prov {e.provenance}">{e.provenance}</span>
                  {#if e.predicted === false}<span class="bad">not predicted</span>{/if}
                </li>
              {/each}
            </ul>
          {:else}
            <p class="muted">No effects.</p>
          {/if}
          {#if shownStep.messages.length}
            <h5>Messages</h5>
            <ul>
              {#each shownStep.messages as m}
                <li>{m.kind} <code>{m.lane}</code>{#if m.label}&nbsp;({m.label}){/if}
                  {#if m.provenance === "observed"}<span class="prov observed">observed</span>{/if}</li>
              {/each}
            </ul>
          {/if}
          <button class="link" onclick={() => (step = "")}>Back to the hazards</button>
        </section>
      {:else if shownLane}
        <section>
          <h4>Lane <code>{shownLane.label}</code></h4>
          <p>Kind: {shownLane.kind}{#if shownLane.provenance === "observed"} <span class="obs">(observed)</span>{/if}</p>
          {#if shownLane.type}
            <p>
              Type <code>{shownLane.type.display}</code>
              {#if shownLane.type.symbol && onShowClasses}
                <button class="link" onclick={() => onShowClasses?.([shownLane!.type!.symbol!])}>Show the class</button>
              {/if}
            </p>
          {/if}
          {#if doc.effectSignature[shownLane.id]}
            <p>
              Effects:
              {#each doc.effectSignature[shownLane.id] as e, i}{i ? ", " : ""}<b>{e.kind}</b>{e.target ? ` (${e.target})` : ""}{/each}
            </p>
          {/if}
          <button class="link" onclick={() => (lane = "")}>Back to the hazards</button>
        </section>
      {:else}
        <section>
          <h4>Hazards</h4>
          {#if doc.hazards.length === 0}
            <p class="muted">The spine shows no hazard.</p>
          {/if}
          {#each doc.hazards as h}
            <button
              class="hazard {h.severity}"
              class:active={hazard === h.id}
              onclick={() => pickHazard(h)}
              title="Mark the steps it spans"
            >
              <span class="head">
                <b>{h.kind}</b>
                <span class="sev">{h.severity}</span>
                {#if h.evidence === "observed"}<span class="obs">◉ observed</span>{/if}
                {#if h.from}<span class="muted">{h.from}{h.to ? ` → ${h.to}` : ""}</span>{/if}
              </span>
              <span class="msg">{h.message}</span>
              {#if h.fix && hazard === h.id}<span class="fix">Fix: {h.fix}</span>{/if}
            </button>
          {/each}
          {#if doc.disagreements?.length}
            <h4>Traces disagree</h4>
            <ul>
              {#each doc.disagreements as d}
                <li class={d.severity}><b>{d.category}</b>: {d.message}</li>
              {/each}
            </ul>
          {/if}
          <p class="muted hint">Click a step or a lane for its details.</p>
        </section>
      {/if}
    </aside>
  </div>
</div>

<style>
  .esd-canvas {
    display: flex;
    flex-direction: column;
    height: 100%;
    min-height: 0;
  }
  .focal {
    padding: 0 0 0.5rem;
  }
  .sig {
    display: flex;
    gap: 0.6rem;
    align-items: baseline;
    flex-wrap: wrap;
  }
  .sig code {
    font-size: 0.95rem;
  }
  .mult {
    font-weight: 600;
  }
  .muted {
    color: var(--muted);
  }
  .obs {
    color: #2e7d32;
    font-weight: 600;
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
    font-size: 0.85rem;
  }
  ul {
    margin: 0;
    padding-left: 1.1rem;
  }
  li.unknown {
    color: #6a1b9a;
  }
  li.error {
    color: #b91c1c;
  }
  .prov {
    font-size: 0.7rem;
    border-radius: 3px;
    padding: 0 0.25rem;
    background: var(--hover);
    color: var(--muted);
  }
  .prov.observed {
    background: #e8f5e9;
    color: #2e7d32;
  }
  .bad {
    color: #b91c1c;
    font-size: 0.75rem;
    margin-left: 0.25rem;
  }
  .hazard {
    display: flex;
    flex-direction: column;
    gap: 0.15rem;
    width: 100%;
    text-align: left;
    margin-bottom: 0.4rem;
    padding: 0.4rem 0.5rem;
    border: 1px solid var(--border);
    border-left: 4px solid #f59e0b;
    border-radius: 4px;
    background: #fff;
    cursor: pointer;
    font: inherit;
  }
  .hazard.error {
    border-left-color: #dc2626;
  }
  .hazard.active {
    border-color: #7c3aed;
    background: #f5f3ff;
  }
  .head {
    display: flex;
    gap: 0.4rem;
    align-items: baseline;
    flex-wrap: wrap;
  }
  .sev {
    font-size: 0.75rem;
    color: var(--muted);
  }
  .fix {
    color: #166534;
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
  .hint {
    margin-top: 0.75rem;
  }
</style>
