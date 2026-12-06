<script lang="ts">
  // What changed in the diagram on screen since an older version: a summary,
  // the list of changes, and a switch between the drawing of now (added and
  // changed marked) and the drawing of then (removed and changed marked).
  import type { CompareView } from "../../lib/api";

  let {
    compare,
    showOld = $bindable(false),
    busy = false,
    error = "",
    onclose,
  }: {
    compare: CompareView | null;
    showOld?: boolean;
    busy?: boolean;
    error?: string;
    onclose: () => void;
  } = $props();

  const d = $derived(compare?.diff);
  const mark = { added: "+", removed: "−", changed: "~", same: "" } as const;
</script>

<section class="diffpanel">
  <header>
    <b>Against {compare?.label ?? "…"}</b>
    {#if busy}<span class="muted">Comparing…</span>
    {:else if error}<span class="error">{error}</span>
    {:else if d}<span class:same={d.same} class="summary">{d.summary}</span>{/if}
    <span class="grow"></span>
    {#if compare?.old && d && !d.same}
      <label title="Draw the older version, with what was removed and changed marked"
        ><input type="checkbox" bind:checked={showOld} /> Show the older version</label
      >
    {/if}
    <span class="legend"
      ><i class="added"></i>added <i class="changed"></i>changed <i class="removed"></i>removed</span
    >
    <button class="x" onclick={onclose} title="Stop comparing">×</button>
  </header>
  {#if d && !d.same && d.existed.old && d.existed.new}
    <ul>
      {#if d.kind === "spine"}
        {#each (d.steps ?? []).filter((s) => s.status !== "same") as s, i (i)}
          {@const step = s.new ?? s.old}
          <li class={s.status}>
            <span class="m">{mark[s.status]}</span>
            <code>{step?.kind}: {step?.label}</code>
            {#if s.status === "changed"}
              {#each s.effectsAdded ?? [] as e}<span class="eff added">+{e}</span>{/each}
              {#each s.effectsRemoved ?? [] as e}<span class="eff removed">−{e}</span>{/each}
            {:else if step?.effects.length}
              <span class="muted">{step.effects.join(" · ")}</span>
            {/if}
          </li>
        {/each}
        {#each d.hazards?.added ?? [] as h}<li class="added"><span class="m">+</span>hazard <code>{h}</code></li>{/each}
        {#each d.hazards?.removed ?? [] as h}<li class="removed"><span class="m">−</span>hazard <code>{h}</code></li>{/each}
        {#each d.lanes?.added ?? [] as l}<li class="added"><span class="m">+</span>lane <code>{l}</code></li>{/each}
        {#each d.lanes?.removed ?? [] as l}<li class="removed"><span class="m">−</span>lane <code>{l}</code></li>{/each}
      {:else if d.kind === "components"}
        {#each d.components?.added ?? [] as c}<li class="added"><span class="m">+</span>component <code>{c}</code></li>{/each}
        {#each d.components?.removed ?? [] as c}<li class="removed"><span class="m">−</span>component <code>{c}</code></li>{/each}
        {#each (d.edges ?? []).filter((e) => e.status !== "same") as e, i (i)}
          <li class={e.status}>
            <span class="m">{mark[e.status]}</span><code>{e.from} → {e.to}</code> {e.kinds.join(",")}
            {#each e.kindsAdded ?? [] as k}<span class="eff added">+{k}</span>{/each}
            {#each e.kindsRemoved ?? [] as k}<span class="eff removed">−{k}</span>{/each}
          </li>
        {/each}
      {:else}
        {#each d.containers?.added ?? [] as c}<li class="added"><span class="m">+</span>container <code>{c}</code></li>{/each}
        {#each d.containers?.removed ?? [] as c}<li class="removed"><span class="m">−</span>container <code>{c}</code></li>{/each}
        {#each (d.relations ?? []).filter((r) => r.status !== "same") as r, i (i)}
          <li class={r.status}>
            <span class="m">{mark[r.status]}</span><code>{r.from} → {r.to}</code>{#if r.via}&nbsp;({r.via}){/if}
            {r.kinds.join(",")}
          </li>
        {/each}
      {/if}
    </ul>
  {/if}
</section>

<style>
  .diffpanel {
    border: 1px solid var(--border);
    border-left: 4px solid #d97706;
    border-radius: 4px;
    padding: 0.35rem 0.6rem;
    margin-bottom: 0.5rem;
    font-size: 0.82rem;
    max-height: 26vh;
    overflow: auto;
    background: #fffdf7;
  }
  header {
    display: flex;
    gap: 0.75rem;
    align-items: center;
    flex-wrap: wrap;
  }
  .grow {
    flex: 1;
  }
  .summary.same {
    color: #15803d;
  }
  ul {
    list-style: none;
    margin: 0.35rem 0 0;
    padding: 0;
  }
  li {
    padding: 0.1rem 0;
  }
  .m {
    display: inline-block;
    width: 1rem;
    font-weight: 700;
  }
  li.added .m,
  .eff.added {
    color: #15803d;
  }
  li.removed .m,
  .eff.removed {
    color: #b91c1c;
  }
  li.changed .m {
    color: #b45309;
  }
  .eff {
    margin-left: 0.4rem;
    font-family: ui-monospace, SFMono-Regular, monospace;
    font-size: 0.75rem;
  }
  .legend {
    color: var(--muted);
    font-size: 0.75rem;
  }
  .legend i {
    display: inline-block;
    width: 0.7rem;
    height: 0.7rem;
    border-radius: 2px;
    margin: 0 0.2rem 0 0.5rem;
    vertical-align: -1px;
  }
  .legend i.added {
    background: #16a34a;
  }
  .legend i.changed {
    background: #d97706;
  }
  .legend i.removed {
    background: #dc2626;
  }
  .x {
    border: none;
    background: none;
    font-size: 1.1rem;
    cursor: pointer;
    color: var(--muted);
  }
  .muted {
    color: var(--muted);
  }
  .error {
    color: #b91c1c;
  }
</style>
