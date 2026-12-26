<script lang="ts">
  // The Library: every asset of the project in one place. On the left, the kinds of
  // assets; on the right, the list of one kind, or all of them. Each row opens,
  // renames and deletes its asset.
  import "./journey/journey.css";
  import { api, type HistoryEntry, type ModelChoice, type ProjectInfo, type SavedWalkthrough, type SnapshotInfo, type ViewDiagram } from "../lib/api";
  import { diagramLabel } from "../lib/diffMarks";
  import type { Loc } from "../lib/explorer";
  import { askRemove, shot, snapshotTarget, takeSnapshot } from "../lib/state/assetActions.svelte";
  import { assets, refreshAssets, snapshots } from "../lib/state/assets.svelte";
  import { day, outcomeOf } from "../lib/walkthrough";
  import AssetRow from "./AssetRow.svelte";
  import ModelDiagrams from "./ModelDiagrams.svelte";
  import Icon, { type IconName } from "./journey/Icon.svelte";
  import { count } from "./journey/text";
  import { wizards } from "./journey/wizards.svelte";

  let {
    project,
    section,
    onsection,
    onopen,
    oncompare,
    onreview,
    onview,
    onwalkthrough,
    onplan,
    ontimeline,
  }: {
    project: ProjectInfo;
    /** `all`, or the id of one section. */
    section: string;
    onsection: (id: string) => void;
    onopen: (loc: Loc) => void;
    oncompare: (show: string, against: string) => void;
    /** Open a proposal with the comparison that it asks for. */
    onreview: (model: ModelChoice) => void;
    onview: (filename: string, diagram?: ViewDiagram) => void;
    onwalkthrough: (id: string) => void;
    onplan: (ref: string) => void;
    ontimeline: (step: string) => void;
  } = $props();

  let query = $state("");
  const words = $derived(query.toLowerCase().split(/\s+/).filter(Boolean));
  const matches = (...texts: string[]) => {
    const text = texts.join(" ").toLowerCase();
    return words.every((w) => text.includes(w));
  };

  const hit = (m: ModelChoice) => matches(m.label, m.detail, m.path);
  const of = (kind: ModelChoice["kind"]) => assets.items.filter((m) => m.kind === kind && hit(m));
  const waiting = $derived(of("proposal").filter((m) => m.pending));
  const plans = $derived(of("proposal").filter((m) => !m.pending));
  const files = $derived(of("file"));
  const views = $derived(assets.views.filter((v) => matches(v.name, v.filename, ...v.diagrams.map((d) => d.title))));
  const shots = $derived(snapshots().filter((s) => matches(s.name, s.branch, s.commit, s.author)));
  const planOf = (m: ModelChoice) => assets.timeline?.plans.find((p) => p.ref === m.ref);

  // The server reads the text of the walkthroughs, so the filter finds a class or a file.
  let found = $state<SavedWalkthrough[] | null>(null);
  $effect(() => {
    const text = query.trim();
    void assets.walkthroughs;
    if (!text) return void (found = null);
    let stale = false;
    const timer = setTimeout(
      () => api.walkthroughs(project.id, text).then((w) => !stale && (found = w)).catch(() => {}),
      200,
    );
    return () => ((stale = true), clearTimeout(timer));
  });
  const talks = $derived(found ?? assets.walkthroughs);
  const past = $derived(assets.reviews.filter((r) => matches(r.title, outcomeOf(r))));

  let log = $state<HistoryEntry[]>([]);
  $effect(() => {
    void wizards.done;
    api.history(project.id).then((l) => (log = l.reverse())).catch(() => (log = []));
  });
  const decisions = $derived(log.filter((e) => matches(e.title, e.note, e.kind)));

  const SECTIONS = $derived<{ id: string; title: string; icon: IconName; n: number; text: string }[]>([
    ...(waiting.length || section === "review"
      ? [{ id: "review", title: "To review", icon: "bell" as const, n: waiting.length, text: "Proposals of an agent or a person that wait for your decision." }]
      : []),
    { id: "snapshots", title: "Snapshots", icon: "camera", n: shots.length, text: "The code of a moment, with its diagrams, rules and locks." },
    { id: "plans", title: "Plans and proposals", icon: "proposal", n: plans.length, text: "Target models: how the code should become. An agent or a person writes them." },
    { id: "walkthroughs", title: "Walkthroughs", icon: "book", n: talks.length, text: "Explanations that an agent showed and that somebody saved. Each one keeps the code and the diagrams of its time." },
    { id: "reviews", title: "Recent reviews", icon: "check", n: past.length, text: "What an agent showed on this computer, with your answers. The oldest ones go away: save a walkthrough to keep it." },
    { id: "views", title: "Saved views", icon: "eye", n: views.length, text: "A choice of classes and diagrams that the team shares, in .cdec/views/." },
    { id: "files", title: "Model files", icon: "file", n: files.length, text: "Other .xmi and .json models in .cdec/." },
    { id: "decisions", title: "Decision log", icon: "clock", n: decisions.length, text: "The goals, checkpoints and rule changes that were recorded, newest first." },
  ]);
  const total = $derived(SECTIONS.reduce((n, s) => n + s.n, 0));
  const all = $derived(section === "all" || !SECTIONS.some((s) => s.id === section));
  const shown = $derived(all ? SECTIONS.filter((s) => s.n > 0 || !query) : SECTIONS.filter((s) => s.id === section));

  // ---- the selection of snapshots, to delete several ----
  let picked = $state<string[]>([]);
  const chosen = $derived(shots.filter((s) => picked.includes(s.id)));
  const old = $derived(shots.filter((s) => s.outdated));
  const toggle = (id: string) => (picked = picked.includes(id) ? picked.filter((x) => x !== id) : [...picked, id]);

  let open = $state<Record<string, boolean>>({});

  const when = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  const about = (s: SnapshotInfo) =>
    [when(s.created), s.commit ? `${s.branch ? `${s.branch} @ ` : ""}${s.commit.slice(0, 7)}${s.dirty ? "+" : ""}` : "", count(s.classes, "class", "classes")]
      .filter(Boolean)
      .join(" · ");

  let error = $state("");
  let recording = $state("");
  async function record(filename: string) {
    recording = filename;
    error = "";
    try {
      await api.recordView(project.id, filename);
      await refreshAssets(project.id);
    } catch (e) {
      error = (e as Error).message;
    } finally {
      recording = "";
    }
  }
</script>

{#snippet chevron(id: string, label: string)}
  <button class="icon chev" aria-expanded={!!open[id]} aria-label="The diagrams of {label}" title="Show its diagrams" onclick={() => (open[id] = !open[id])}
    >{open[id] ? "▾" : "▸"}</button
  >
{/snippet}

{#snippet planRow(m: ModelChoice)}
  {@const plan = planOf(m)}
  <AssetRow
    icon="proposal"
    assetRef={m.ref}
    label={m.label}
    hint={m.detail}
    meta={[m.created ? day(m.created) : "", m.classes === null ? "" : count(m.classes, "class", "classes")].filter(Boolean).join(" · ")}
    badge={m.error ? "cannot read" : m.pending ? "to review" : plan?.locked ? "locked" : m.decision}
    tone={m.error || plan?.locked ? "bad" : m.pending ? "goal" : ""}
    onopen={() => onopen({ ref: m.ref, kind: "class", target: "" })}
  >
    {#snippet lead()}{@render chevron(m.ref, m.label)}{/snippet}
    {#snippet actions()}
      {#if m.pending}<button class="primary" onclick={() => onreview(m)}>Review</button>{:else}<button onclick={() => oncompare(m.ref, "code")}>Compare</button>{/if}
      {#if plan}<button onclick={() => ontimeline(`p:${plan.name}`)} title="Lock it, revise it, or say where it starts and ends">Timeline</button>{/if}
    {/snippet}
    {#if open[m.ref]}
      {#if m.detail}<p class="muted">{m.detail}</p>{/if}
      <ModelDiagrams ref={m.ref} {onopen} />
    {/if}
  </AssetRow>
{/snippet}

<div class="jy library">
  <nav class="side" aria-label="The kinds of assets">
    <button class="nav" class:active={all} aria-current={all ? "page" : undefined} onclick={() => onsection("all")}
      ><Icon name="folder" size={15} /><span class="grow">All assets</span><span class="n">{total}</span></button
    >
    {#each SECTIONS as s (s.id)}
      <button class="nav sub" class:active={section === s.id} aria-current={section === s.id ? "page" : undefined} onclick={() => onsection(s.id)}
        ><Icon name={s.icon} size={15} /><span class="grow">{s.title}</span><span class="n">{s.n}</span></button
      >
    {/each}
  </nav>

  <div class="main">
    <div class="row head">
      <h2>Library</h2>
      <input type="text" bind:value={query} aria-label="Filter the assets" placeholder="Filter by name, commit, class or text" />
    </div>
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    {#if !assets.ready}<p class="muted">Loading…</p>{/if}

    {#each shown as s (s.id)}
      <section class="card">
        <div class="row">
          <h3><Icon name={s.icon} size={15} /> {s.title} <span class="muted">{s.n}</span></h3>
          <span class="grow"></span>
          {#if s.id === "snapshots"}
            {#if chosen.length}
              <button class="danger" onclick={() => askRemove(chosen.map(snapshotTarget))}>Delete {count(chosen.length, "snapshot")}…</button>
              <button onclick={() => (picked = [])}>Clear the selection</button>
            {:else if shots.length > 1}
              <button onclick={() => (picked = shots.map((x) => x.id))}>Select all</button>
            {/if}
            {#if old.length && !chosen.length}
              <button onclick={() => (picked = old.map((x) => x.id))} title="Snapshots of other code folders or of another language than the project has now"
                >Select the {old.length} outdated</button
              >
            {/if}
            <button class="primary" disabled={shot.busy} onclick={() => takeSnapshot(project.id)}>{shot.busy ? "Taking…" : "Take a snapshot"}</button>
          {:else if s.id === "plans"}
            <button onclick={() => onplan("code")}>New plan…</button>
          {/if}
        </div>
        <p class="muted text">{s.text}</p>
        <ul>
          {#if s.id === "review"}
            {#each waiting as m (m.ref)}{@render planRow(m)}{/each}
          {:else if s.id === "snapshots"}
            {#each shots as x (x.id)}
              {@const ref = `snapshot:${x.id}`}
              <AssetRow
                icon="camera"
                assetRef={ref}
                label={x.name}
                hint="Open this snapshot alone"
                meta={about(x)}
                warn={x.outdated}
                onopen={() => onopen({ ref, kind: "class", target: "" })}
              >
                {#snippet lead()}
                  <input type="checkbox" checked={picked.includes(x.id)} aria-label="Select {x.name}" onchange={() => toggle(x.id)} />
                  {@render chevron(ref, x.name)}
                {/snippet}
                {#snippet actions()}
                  <button onclick={() => oncompare("code", ref)} title="What changed in the code since this snapshot">Compare</button>
                {/snippet}
                {#if open[ref]}<ModelDiagrams {ref} {onopen} />{/if}
              </AssetRow>
            {/each}
          {:else if s.id === "plans"}
            {#each plans as m (m.ref)}{@render planRow(m)}{/each}
          {:else if s.id === "walkthroughs"}
            {#each talks as w (w.id)}
              <AssetRow
                icon="book"
                assetRef="walkthrough:{w.id}"
                label={w.title}
                hint={w.file}
                meta={[day(w.created), w.author, w.commit.slice(0, 7), count(w.steps, "step")].filter(Boolean).join(" · ")}
                badge={w.replaced_by ? "replaced" : ""}
                onopen={() => onwalkthrough(w.id)}
              />
            {/each}
          {:else if s.id === "reviews"}
            {#each past as r (r.id)}
              {@const outcome = outcomeOf(r)}
              <AssetRow
                icon="book"
                label={r.title}
                hint="Read this review again"
                meta={[when(r.answered || r.shown), count(r.steps, "step"), r.comments ? count(r.comments, "comment") : ""].filter(Boolean).join(" · ")}
                badge={outcome}
                tone={outcome === "approved" ? "good" : ""}
                onopen={() => onwalkthrough(`review:${r.id}`)}
              />
            {/each}
          {:else if s.id === "views"}
            {#each views as v (v.filename)}
              <AssetRow
                icon="eye"
                assetRef="view:{v.filename}"
                label={v.name}
                meta={[count(v.classes, "class", "classes"), v.diagrams.length ? count(v.diagrams.length, "diagram") : ""].filter(Boolean).join(" · ")}
                onopen={() => onview(v.filename)}
              >
                {#snippet actions()}
                  {#if v.diagrams.length}
                    <button disabled={recording !== ""} onclick={() => record(v.filename)} title="Compare its diagrams with the code of today from now on"
                      >{recording === v.filename ? "Recording…" : "Record again"}</button
                    >
                  {/if}
                {/snippet}
                {#if v.diagrams.length}
                  <div class="row chips">
                    {#each v.diagrams as d, i (i)}<button onclick={() => onview(v.filename, d)}>{diagramLabel(d)}</button>{/each}
                  </div>
                {/if}
              </AssetRow>
            {/each}
          {:else if s.id === "files"}
            {#each files as m (m.ref)}
              <AssetRow
                icon="file"
                label={m.label}
                hint={m.path}
                meta={m.classes === null ? m.path : `${m.path} · ${count(m.classes, "class", "classes")}`}
                badge={m.error ? "cannot read" : ""}
                tone="bad"
                onopen={() => onopen({ ref: m.ref, kind: "class", target: "" })}
              >
                {#snippet actions()}<button onclick={() => oncompare("code", m.ref)}>Compare</button>{/snippet}
              </AssetRow>
            {/each}
          {:else}
            {#each decisions as e (e.id)}
              {@const model = assets.items.find((m) => m.ref === `history:${e.id}`)}
              <li class="decision">
                <span class="badge">{e.kind}</span>
                <strong>{e.title}</strong>
                <span class="muted">{when(e.created)}{e.author ? ` · ${e.author}` : ""}</span>
                {#if model && !model.error}<button class="link" onclick={() => onopen({ ref: model.ref, kind: "class", target: "" })}>Open its model</button>{/if}
                {#if e.note}<p class="muted">{e.note}</p>{/if}
              </li>
            {/each}
          {/if}
        </ul>
        {#if s.n === 0}
          <p class="muted">
            {#if query}Nothing here has this text.
            {:else if s.id === "snapshots"}No snapshot yet. Take one to keep the code of today.
            {:else if s.id === "walkthroughs"}No walkthrough yet. Ask your agent to explain a change with <code>cdec show</code>, then select Save in the review.
            {:else if s.id === "reviews"}No review yet. Ask your agent to show you a change with <code>cdec show</code>.
            {:else if s.id === "plans"}No plan yet. Ask your agent for a proposal (<code>cdec propose</code>), or draw one: New plan.
            {:else if s.id === "views"}No saved view yet. On a class diagram, give a name under “Saved views” in the left panel, then select Save.
            {:else}Nothing here yet.{/if}
          </p>
        {/if}
      </section>
    {/each}
  </div>
</div>

<style>
  .library {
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
  .jy .nav {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    border: 0;
    background: none;
    text-align: left;
    padding: 0.35rem 0.5rem;
  }
  .jy .nav.sub {
    margin-left: 0.8rem;
  }
  .jy .nav.active {
    background: #dbeafe;
    color: #1e40af;
    font-weight: 600;
  }
  .n {
    color: var(--muted);
    font-size: 0.78rem;
  }
  .grow {
    flex: 1;
  }
  .main {
    overflow-y: auto;
    padding: 1rem 1.25rem;
    display: flex;
    flex-direction: column;
    gap: 0.85rem;
  }
  .main > :global(*) {
    max-width: 68rem;
    flex: none;
  }
  .head input {
    flex: 1;
    max-width: 24rem;
  }
  h3 {
    display: flex;
    align-items: center;
    gap: 0.4rem;
  }
  .text {
    font-size: 0.82rem;
  }
  ul {
    margin: 0;
    padding: 0;
    list-style: none;
  }
  .decision {
    border-top: 1px solid var(--border);
    padding: 0.4rem 0.2rem;
  }
  .chips {
    gap: 0.3rem;
  }
  .jy .chips button {
    font-size: 0.78rem;
    padding: 0.1rem 0.5rem;
  }
  .chev {
    width: 1.4rem;
  }
</style>
