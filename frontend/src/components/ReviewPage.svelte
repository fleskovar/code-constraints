<script lang="ts">
  // The page of a review: what an agent shows, or a saved walkthrough. It shows
  // one step at a time, and only that: the text with the code between its
  // paragraphs, and the diagram next to it. A name in the text has the colour of
  // what it names. The canvas has no tools: it starts with the marked elements in
  // view. The reader can move the boxes.
  // A walkthrough is one explanation, so the reader answers it as a whole: the last
  // page of a live review has the comments, asks for the decision on the plan that the
  // steps show, sends both to the agent, and keeps the review as a document.
  import { untrack } from "svelte";
  import {
    api,
    type ActivityGraph,
    type BehaviourDrawing,
    type ClassGraph,
    type Decision,
    type Drawing,
    type PackageGraph,
    type ProjectInfo,
    type Review,
    type ReviewStep,
    type Seen,
    type SequenceGraph,
  } from "../lib/api";
  import { diffMarks, type CurrentDiagram } from "../lib/diffMarks";
  import { refreshAssets, waiting } from "../lib/state/assets.svelte";
  import { diagramState, selectedIds, setSelected } from "../lib/state/diagram.svelte";
  import { review, setReview } from "../lib/state/review.svelte";
  import { blocksOf, day, diagramKey, focused, frameOf, markCss, plansOf, textParts, tintOf, viewOf } from "../lib/walkthrough";
  import CodePane from "./CodePane.svelte";
  import SvgCanvas from "./behaviour/SvgCanvas.svelte";
  import ActivityDiagramFlow from "./diagram/ActivityDiagramFlow.svelte";
  import ClassDiagramFlow from "./diagram/ClassDiagramFlow.svelte";
  import PackageDiagramFlow from "./diagram/PackageDiagramFlow.svelte";
  import SequenceDiagramFlow from "./diagram/SequenceDiagramFlow.svelte";
  import { projectChanged } from "./journey/wizards.svelte";

  let {
    project,
    data,
    drawings: given = null,
    onsee,
    explore,
    onclose,
  }: {
    project: ProjectInfo;
    data: Review;
    /** The diagrams of a saved walkthrough. The page gets the ones of a live review. */
    drawings?: Drawing[] | null;
    /** Open an earlier decision. */
    onsee: (seen: Seen) => void;
    /** The link of a new tab that opens this diagram on the page with all the tools,
     *  and that links back to this step (`lib/links.ts`). */
    explore: (step: ReviewStep, show: string, against: string) => string;
    onclose: () => void;
  } = $props();

  const record = $derived(data.record);
  const total = $derived(data.steps.length);
  // A live review has one page more than its steps: the answer to the whole.
  const pages = $derived(record ? total : total + 1);
  const step = $derived(data.steps[review.step - 1] as ReviewStep | undefined);

  // ---------- the diagram ----------

  let live = $state.raw<{ seq: number; list: Drawing[] } | null>(null);
  let loadError = $state("");
  $effect(() => {
    if (given) return;
    const seq = data.seq; // one answer for each push
    let stale = false;
    loadError = "";
    api
      .reviewDrawings(project.id)
      .then((list) => !stale && (live = { seq, list }))
      .catch((e: Error) => !stale && (loadError = e.message));
    return () => (stale = true);
  });
  const drawings = $derived(given ?? (live?.seq === data.seq ? live.list : null));
  const drawing = $derived(step && drawings?.[step.drawing ?? -1]);
  // Steps in a row about one diagram keep the canvas, and only the marks move.
  const view = $derived(step ? `${viewOf(step)}|${record?.id ?? data.seq}|${!!drawing}` : "");
  const classes = $derived.by(() => {
    void view;
    return untrack(() => (step?.diagram === "class" && drawing ? focused(drawing as ClassGraph, step.focus) : null));
  });
  // The diagram of a story grows, and the last step of it gives the places.
  const frame = $derived(step?.diagram === "class" ? frameOf(data.steps, review.step - 1) : -1);
  const places = $derived.by(() => {
    const last = data.steps[frame] as ReviewStep | undefined;
    const graph = last && drawings?.[last.drawing ?? -1];
    return graph ? focused(graph as ClassGraph, last.focus) : null;
  });
  const behaviour = $derived(drawing && "svg" in drawing ? (drawing as BehaviourDrawing) : null);
  let before = $state(false);
  const older = $derived(before ? behaviour?.compare?.old : null);

  const KINDS: Record<string, string> = {
    class: "Classes", package: "Packages", activity: "Activity", sequence: "Sequence",
    spine: "What it does, in order", components: "Who calls whom", architecture: "Services",
  };
  function nameOf(ref: string): string {
    const kind = ref.split(":")[0];
    const name = ref.slice(kind.length + 1);
    if (record?.models[ref]) return record.models[ref];
    if (kind === "code") return "the code of today";
    if (kind === "reference") return "the target";
    if (kind === "proposal") return `the plan ${name.replace(/\.\w+$/, "")}`;
    if (kind === "git" || kind === "rev") return `the commit ${name.slice(0, 7)}`;
    return `${kind} ${name}`;
  }
  const caption = $derived.by(() => {
    if (!step) return "";
    const whole = step.diagram === "architecture" || (step.diagram === "components" && step.target === "all");
    const of = step.target && !whole ? `: ${step.target}` : "";
    const all = classes ? (drawing as ClassGraph).nodes.length : 0;
    const part = classes && classes.nodes.length < all ? ` (${classes.nodes.length} of ${all})` : "";
    const kind = step.lines === "structure" ? "How the parts fit together" : KINDS[step.diagram];
    return `${kind}${of}${part}, in ${nameOf(step.model)}`;
  });

  // The boxes that the reader moved, for each story: a class is in some of them.
  const moved = new Map<string, typeof diagramState.nodePositions>();
  const placesKey = $derived(frame < 0 ? view : `${frame}|${record?.id ?? data.seq}`);
  $effect.pre(() => {
    const at = placesKey;
    diagramState.nodePositions = moved.get(at) ?? new Map();
    return () => moved.set(at, diagramState.nodePositions);
  });

  // Mark the elements of the step.
  $effect(() => {
    const sheet = new CSSStyleSheet();
    sheet.replaceSync(markCss(step?.marks ?? [], step?.tints));
    document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
    return () => {
      document.adoptedStyleSheets = document.adoptedStyleSheets.filter((s) => s !== sheet);
    };
  });

  // ---------- the moves ----------

  let page = $state<HTMLElement>();
  let story = $state<HTMLElement>();
  // Each step starts at its first line.
  $effect(() => {
    void review.step;
    story?.scrollTo(0, 0);
  });
  async function goTo(n: number) {
    if (n < 1 || n > pages || n === review.step) return;
    // A text in the field is an answer to this step: do not lose it.
    if (text.trim() && !(await add())) return;
    review.step = n;
    clearPick();
    before = false;
    page?.focus({ preventScroll: true });
  }

  function onkeydown(e: KeyboardEvent) {
    if (e.ctrlKey || e.metaKey || e.altKey || (e.target as Element).closest?.("textarea, select")) return;
    if (e.key === "ArrowRight") void goTo(review.step + 1);
    else if (e.key === "ArrowLeft") void goTo(review.step - 1);
  }

  // ---------- the answers ----------

  let text = $state("");
  let error = $state("");
  let busy = $state(false);
  // In the order of the steps, and the ones about the whole at the end.
  const comments = $derived([...data.comments].sort((a, b) => (a.step || Infinity) - (b.step || Infinity) || a.id - b.id));

  // What the reader pointed at: elements of the diagram, and lines of the code.
  let pick = $state<{ name: string; selector: string } | null>(null);
  function onpick(d: Record<string, string>) {
    const key = (["step", "lane", "component", "container"] as const).find((k) => d[k]);
    const q = (v: string) => CSS.escape(v);
    if (key) pick = { name: d[key], selector: `[data-${key}="${q(d[key])}"]` };
    else if (d.from) pick = { name: `${d.from} -> ${d.to}`, selector: `[data-from="${q(d.from)}"][data-to="${q(d.to)}"]` };
    else pick = null;
  }
  const about = $derived.by(() => {
    const names = pick ? [pick.name] : [];
    const d = drawing as
      | { nodes?: { id: string; qualifiedName?: string; label?: string }[]; lifelines?: { id: string; name: string }[] }
      | undefined;
    const ids = new Set(selectedIds());
    for (const n of d?.nodes ?? []) if (ids.has(n.id)) names.push(n.qualifiedName || n.label || n.id);
    for (const n of d?.lifelines ?? []) if (ids.has(n.id)) names.push(n.name);
    if (review.lines) {
      const { file, at, from, to } = review.lines;
      names.push(`${file}:${from}${to > from ? `-${to}` : ""}${at === "code" ? "" : ` (${at.slice(0, 14)})`}`);
    }
    return names;
  });
  function clearPick() {
    pick = review.lines = null;
    setSelected(null);
  }
  // `pkg.Class` is `Class`, and `src/cart.py:12-14` is `cart.py:12-14`.
  const short = (name: string) =>
    name.includes(" -> ") ? name : (/:\d/.test(name) ? name.split("/") : name.split(".")).at(-1);

  async function change(action: () => Promise<Review>): Promise<boolean> {
    busy = true;
    error = "";
    try {
      setReview(await action());
      return true;
    } catch (e) {
      error = (e as Error).message;
      return false;
    } finally {
      busy = false;
    }
  }

  async function add(): Promise<boolean> {
    const at = step ? review.step : 0;
    const ok = await change(() => api.addComment(project.id, { step: at, about, text: text.trim() }));
    if (ok) {
      text = "";
      clearPick();
    }
    return ok;
  }

  // A viewer that an agent started ends after the answers. A new push comes from a new
  // viewer at the same address, and then the page works again.
  let closes = $state(false);
  let sentSeq = $state(-1);
  const closed = $derived(!record && closes && (data.sent || sentSeq === data.seq));
  $effect(() => {
    api.viewer().then((v) => (closes = !!v.closes_after_send)).catch(() => {});
  });

  // The plans that wait. Without a decision, a plan stays in "To review", so the page asks
  // for each one: "later" is an answer too.
  const plans = $derived(record ? [] : plansOf(data.steps, waiting()));
  let choice = $state<Record<string, Decision | "later">>({});
  const open = $derived(plans.filter((p) => !choice[p.ref]));
  const decided = $derived(
    Object.fromEntries(plans.flatMap((p) => (choice[p.ref] && choice[p.ref] !== "later" ? [[p.ref, choice[p.ref] as Decision]] : []))),
  );
  function decide(ref: string, to: Decision | "later") {
    choice[ref] = to;
    // The goal is one model.
    if (to === "accepted") for (const p of plans) if (p.ref !== ref && choice[p.ref] === "accepted") choice[p.ref] = "later";
  }
  const CHOICES: [Decision | "later", string, string][] = [
    ["accepted", "Approve", "It becomes the goal: cdec check compares the code with it. The agent can build it."],
    ["later", "Not yet", "The agent reads your comments first. The plan stays in To review."],
    ["dismissed", "Dismiss", "The file stays in the project. The goal does not change."],
  ];
  const sendLabel = $derived.by(() => {
    const all = Object.values(decided);
    return all.includes("accepted") ? "Approve and send to the agent" : all.length ? "Dismiss and send to the agent" : "Send to the agent";
  });
  const planName = (ref: string) => ref.replace(/^proposal:(reviewed\/)?/, "").replace(/\.\w+$/, "");

  async function send() {
    if (text.trim() && !(await add())) return;
    const seq = data.seq;
    const decisions = decided;
    if (!(await change(() => api.sendReview(project.id, decisions)))) {
      void refreshAssets(project.id).catch(() => {}); // the plan can have a decision from another page
      return;
    }
    sentSeq = seq;
    choice = {};
    if (Object.keys(decisions).length) projectChanged(); // the goal, and the plans that wait
  }

  // ---------- keep it as a document ----------

  let saving = $state(false);
  let saveError = $state("");
  let saved = $state<string[]>([]);
  let differs = $state<string[]>([]);
  async function save() {
    saving = true;
    saveError = "";
    try {
      const out = await api.saveReview(project.id);
      setReview(out.review);
      // A model has some files with one name.
      saved = [...new Set(out.files.map((f) => f.slice(Math.max(0, f.lastIndexOf(".cdec"))).replace(/(\.\w+)+$/, ".*")))];
      differs = out.differs;
      void refreshAssets(project.id).catch(() => {}); // the save can add a snapshot
    } catch (e) {
      saveError = (e as Error).message;
    } finally {
      saving = false;
    }
  }
</script>

<svelte:window {onkeydown} />

{#snippet decision(s: Seen)}
  {#if s.ref}
    <button class="link" title={s.note} onclick={() => onsee(s)}>{s.title}</button>{s.created ? ` (${day(s.created)})` : ""}
  {:else}{s.title}{/if}
{/snippet}

{#snippet comment(c: Review["comments"][number])}
  <p class="comment">
    {#if c.about.length}<span class="about">{c.about.map(short).join(", ")}:</span>{/if}
    {c.text}
    {#if !record && !c.read && !closed}
      <button class="link" disabled={busy} onclick={() => change(() => api.deleteComment(project.id, c.id))}>Delete</button>
    {/if}
  </p>
{/snippet}

{#snippet decisions()}
  {#each Object.entries(data.decisions ?? {}) as [ref, decision] (ref)}
    <p role="status">
      <b>{decision === "accepted" ? "Approved" : "Dismissed"}:</b> the plan {planName(ref)}.{decision === "accepted" && !record
        ? " It is the goal now."
        : ""}
    </p>
  {/each}
{/snippet}

<div class="reader">
  <header>
    <strong>{data.title}</strong>
    {#if record}
      <span class="muted">
        {#if record.commit}
          Saved on {day(record.created)}{record.author ? ` by ${record.author}` : ""}, commit
          <span title={record.commit}>{record.commit.slice(0, 7)}</span>
        {:else}
          {data.answered ? "You answered this review on" : "The agent showed this on"} {day(record.created)}
        {/if}
      </span>
    {/if}
    <select aria-label="Step" value={review.step} onchange={(e) => goTo(Number(e.currentTarget.value))}>
      {#each data.steps as s, i (i)}
        <option value={i + 1}>{i + 1} of {total}: {s.title}</option>
      {/each}
      {#if !record}<option value={pages}>Your answer</option>{/if}
    </select>
    <button onclick={onclose}>Close</button>
  </header>
  <div class="progress" style:width="{(100 * Math.min(review.step, total)) / total}%"></div>

  <main bind:this={page} tabindex="-1">
    {#if step}
      <div class="story" class:alone={step.diagram === "code"} bind:this={story} aria-live="polite">
        <h1>{step.title}</h1>
        {#each blocksOf(step.body) as block, i (i)}
          {#if typeof block === "string"}
            <p class="note">
              {#each textParts(block, step.refs) as [part, tint], p (p)}{#if tint === null}{part}{:else}<code
                    class:tinted={tint >= 0}
                    style:--tint={tint >= 0 ? tintOf(tint) : undefined}>{part}</code
                  >{/if}{/each}
            </p>
          {:else}
            <CodePane projectId={project.id} extracts={step.code} show={block} saved={!!record} />
          {/if}
        {/each}
        {#if step.seen.length}
          <p class="muted">
            Builds on {#each step.seen as s, i (i)}{i ? ", " : ""}{@render decision(s)}{/each}
          </p>
        {/if}
        {#if review.step === 1 && data.replaces}<p class="muted">Replaces {@render decision(data.replaces)}</p>{/if}
        {#if record?.replaced_by}
          <p class="warning">A later decision replaces this one: {@render decision(record.replaced_by)}</p>
        {/if}
        {#each comments.filter((c) => c.step === review.step) as c (c.id)}{@render comment(c)}{/each}
        <!-- A document has no page for the answer: it goes after the last step. -->
        {#if record && review.step === total && comments.some((c) => !c.step)}
          <h2>About the whole walkthrough</h2>
          {#each comments.filter((c) => !c.step) as c (c.id)}{@render comment(c)}{/each}
        {/if}
        {#if record && review.step === total}{@render decisions()}{/if}
      </div>

      {#if step.diagram !== "code"}
        <figure>
          <figcaption>
            <span>{caption}</span>
            {#if step.against}
              <span>
                Against {nameOf(step.against)}: <i class="added">new</i><i class="changed">changed</i><i class="removed"
                  >removed</i
                >
              </span>
            {/if}
            {#if behaviour?.compare?.old}
              <span class="sides">
                <button aria-pressed={before} onclick={() => (before = true)}>Before</button>
                <button aria-pressed={!before} onclick={() => (before = false)}>After</button>
              </span>
            {/if}
            <!-- The page with the tools has no map of the structure. -->
            {#if drawing && !(record && behaviour) && step.lines !== "structure"}
              <span class="end">
                <!-- A new tab: the explanation stays open here, and the new tab links back to this step. -->
                <a
                  class="link"
                  target="_blank"
                  href={explore(step, step.model, step.against ?? "")}
                  title="Open this diagram in a new tab, with all the tools. This page stays open."
                  >{record ? "Open the full model" : "Explore this diagram"} ↗</a
                >
                {#if record?.commit}
                  <a class="link" target="_blank" href={explore(step, "code", step.model)}
                    title="Open the comparison in a new tab. This page stays open.">Compare with the code of today ↗</a>
                {/if}
              </span>
            {/if}
          </figcaption>
          <!-- The marks of a step read this name. -->
          <div class="canvas" data-diagram={diagramKey(step.diagram, step.target)}>
            {#if !drawings && !loadError}
              <p class="muted">Loading…</p>
            {:else if !drawing}
              <p class="muted">This diagram cannot show. {step.fault || loadError || "Ask the agent to show it again."}</p>
            {:else}
              {#key view}
                {#if behaviour}
                  <SvgCanvas
                    reading
                    svg={older?.svg ?? behaviour.svg}
                    diff={diffMarks(step.diagram as CurrentDiagram["kind"], behaviour.compare?.diff, !!older)}
                    selected={pick ? [pick.selector] : []}
                    onpick={record ? undefined : onpick}
                  />
                {:else if classes}
                  <ClassDiagramFlow given={classes} frame={places} />
                {:else if step.diagram === "package"}
                  <PackageDiagramFlow given={drawing as PackageGraph} />
                {:else if step.diagram === "sequence"}
                  <SequenceDiagramFlow given={drawing as SequenceGraph} />
                {:else}
                  <ActivityDiagramFlow given={drawing as ActivityGraph} />
                {/if}
              {/key}
            {/if}
          </div>
        </figure>
      {/if}
    {:else}
      <div class="answers">
        <h1>What do you think of it?</h1>
        <p class="note">
          Write below what you ask or want to change. {comments.length ? "These are your comments:" : ""}
        </p>
        {#each comments as c (c.id)}
          <div class="answer">
            {#if c.step >= 1 && c.step <= total}
              <button class="link" onclick={() => goTo(c.step)}>{c.step}: {c.step_title || data.steps[c.step - 1].title}</button>
            {:else}<span class="muted">{c.step_title || "The whole walkthrough"}</span>{/if}
            {@render comment(c)}
          </div>
        {/each}
        {@render decisions()}
        {#if closed}
          <p role="status">
            <b>Sent.</b> The viewer stops now, and you can close this tab. If the agent does not continue, tell it in
            the chat to read your comments. A new version from the agent opens here or in a new tab.
          </p>
        {:else if data.sent && !plans.length}
          <p role="status"><b>Sent.</b> If the agent does not continue, tell it in the chat to read your comments.</p>
        {:else if data.comments.length && data.comments.every((c) => c.read) && !plans.length}
          <p role="status"><b>The agent has your answers.</b> You can still write a comment.</p>
        {:else}
          {#each plans as p (p.ref)}
            <fieldset disabled={busy}>
              <legend>Your decision on the plan <b>{p.label}</b></legend>
              {#each CHOICES as [value, name, hint] (value)}
                <label>
                  <input
                    type="radio"
                    name="decision {p.ref}"
                    checked={choice[p.ref] === value}
                    disabled={value === "accepted" && !!p.error}
                    onchange={() => decide(p.ref, value)}
                  />
                  <span><b>{name}</b> <span class="muted">{hint}</span></span>
                </label>
              {/each}
            </fieldset>
          {/each}
          {#if data.sent}<p class="muted">You sent your comments. You can still decide.</p>{/if}
          <button class="primary" disabled={busy || open.length > 0} onclick={send}>{sendLabel}</button>
          {#if open.length}<span class="muted">Select your decision first.</span>{/if}
          {#if closes}
            <p class="muted">This also stops the viewer. To keep the walkthrough as a document, save it first.</p>
          {/if}
        {/if}
        <section>
          <h2>Keep it for later</h2>
          {#if data.is_saved}
            <p role="status">Saved in <code>.cdec/walkthroughs/</code>.{saved.length ? " Commit these files:" : ""}</p>
            {#each saved as file (file)}<p><code>{file}</code></p>{/each}
            {#if saved.length && differs.length}
              <p>
                The last commit has another version of {differs.join(", ")}. Commit the code, then
                <button class="link" disabled={saving} onclick={save}>save again</button>.
              </p>
            {/if}
          {:else if closed}
            <p class="muted">The viewer stopped. To keep the walkthrough, tell the agent to save it.</p>
          {:else}
            <p class="muted">The text, the code and your answers become a document of the project.</p>
            <button disabled={saving} onclick={save}
              >{saving ? "Saving…" : data.saved ? "Save again" : "Save as a document"}</button
            >
          {/if}
          {#if saveError}<p class="error" role="alert">{saveError}</p>{/if}
        </section>
      </div>
    {/if}
  </main>

  <footer>
    <button disabled={review.step <= 1} onclick={() => goTo(review.step - 1)}>Back</button>
    {#if !record && !closed}
      <form
        onsubmit={(e) => {
          e.preventDefault();
          if (text.trim()) void add();
        }}
      >
        {#if about.length}
          <span class="picked">
            {about.map(short).join(", ")}
            <button type="button" class="link" aria-label="Do not point at this" onclick={clearPick}>✕</button>
          </span>
        {/if}
        <textarea
          rows="1"
          aria-label={step ? "Comment on this step" : "Comment on the whole walkthrough"}
          placeholder={!step
            ? "Comment on the whole walkthrough"
            : about.length
              ? "Your comment on it"
              : "Comment on this step. Click an element or a line number to point at it."}
          bind:value={text}
          onkeydown={(e) => {
            if (e.key !== "Enter" || e.shiftKey || e.isComposing) return;
            e.preventDefault();
            e.currentTarget.form?.requestSubmit();
          }}></textarea>
        {#if text.trim()}<button disabled={busy}>Add comment</button>{/if}
      </form>
    {:else}
      <span class="grow"></span>
    {/if}
    {#if review.step < pages}
      <button class="primary" disabled={busy} onclick={() => goTo(review.step + 1)}
        >{review.step === total ? "Finish" : "Next"}</button
      >
    {/if}
    {#if error}<p class="error" role="alert">{error}</p>{/if}
  </footer>
</div>

<style>
  .reader {
    display: flex;
    flex-direction: column;
    height: 100%;
    min-height: 0;
    background: var(--bg);
  }
  header,
  footer {
    display: flex;
    align-items: center;
    gap: 0.9rem;
    padding: 0.5rem 1.5rem;
    background: var(--surface);
  }
  header {
    font-size: 0.9rem;
  }
  header strong {
    overflow-wrap: anywhere;
  }
  header select {
    margin-left: auto;
    max-width: 24rem;
  }
  footer {
    flex-wrap: wrap;
    border-top: 1px solid var(--border);
  }
  .progress {
    flex-shrink: 0;
    height: 3px;
    background: var(--accent);
    transition: width 0.2s;
  }
  main {
    flex: 1;
    min-height: 0;
    display: flex;
    gap: 1.2rem;
    padding: 1.1rem 1.5rem 1rem;
    outline: none;
  }
  /* The text with its code scrolls, and the diagram next to it stays. */
  .story {
    flex: 46 1 0;
    min-width: 0;
    overflow-y: auto;
    padding-right: 0.5rem;
  }
  /* With no diagram, two extracts in a row have room for each other. */
  .alone {
    flex: 0 1 78rem;
    margin: 0 auto;
  }
  .story > :global(section) {
    margin: 0.8rem 0 1rem;
  }
  .story > p,
  .answers > * {
    max-width: 52rem;
  }
  h1 {
    margin: 0 0 0.35rem;
    font-size: 1.35rem;
    line-height: 1.3;
  }
  h2 {
    margin: 0 0 0.3rem;
    font-size: 1rem;
  }
  p {
    margin: 0.3rem 0;
  }
  .note {
    margin: 0 0 0.6rem;
    font-size: 1.05rem;
    line-height: 1.55;
    white-space: pre-line;
    overflow-wrap: anywhere;
  }
  /* A name of the code. With a colour, the diagram or the code marks it in that colour. */
  .note code {
    padding: 0.05em 0.3em;
    border-radius: 4px;
    background: var(--hover);
    font-family: ui-monospace, "Cascadia Code", Consolas, monospace;
    font-size: 0.88em;
  }
  .note .tinted {
    background: color-mix(in srgb, var(--tint) 14%, transparent);
    color: var(--tint);
    font-weight: 600;
  }
  .muted {
    color: var(--muted);
    font-size: 0.88rem;
  }
  .warning {
    padding: 0.35rem 0.6rem;
    border-radius: 6px;
    background: #fef3c7;
    font-size: 0.9rem;
  }
  .comment {
    padding-left: 0.6rem;
    border-left: 3px solid var(--accent);
    font-size: 0.92rem;
    overflow-wrap: anywhere;
  }
  .about {
    color: var(--muted);
  }
  figure {
    flex: 54 1 0;
    min-width: 0;
    min-height: 0;
    margin: 0;
    display: flex;
    flex-direction: column;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--surface);
    overflow: hidden;
  }
  figcaption {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: 0.2rem 1.2rem;
    padding: 0.4rem 0.75rem;
    border-bottom: 1px solid var(--border);
    color: var(--muted);
    font-size: 0.82rem;
  }
  figcaption i {
    margin-left: 0.3rem;
    padding: 0 0.35rem;
    border-radius: 4px;
    font-style: normal;
    color: var(--fg);
  }
  .added {
    background: #bbf7d0;
  }
  .changed {
    background: #fde68a;
  }
  .removed {
    background: #fecaca;
  }
  .end {
    margin-left: auto;
    display: flex;
    gap: 1rem;
  }
  .sides {
    display: flex;
  }
  .sides button {
    padding: 0 0.5rem;
    font-size: inherit;
    border-radius: 0;
  }
  .sides button[aria-pressed="true"] {
    background: var(--fg);
    color: white;
  }
  .canvas {
    position: relative;
    flex: 1;
    min-height: 0;
  }
  .canvas > .muted {
    padding: 1rem;
  }
  .canvas :global(.svgcanvas) {
    border: 0;
    min-height: 0;
  }
  .answers {
    flex: 1;
    overflow-y: auto;
  }
  .answer {
    margin: 0.9rem 0;
  }
  fieldset {
    margin: 0.9rem 0;
    padding: 0.4rem 0.9rem 0.7rem;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--surface);
  }
  fieldset label {
    display: flex;
    align-items: baseline;
    gap: 0.5rem;
    padding: 0.25rem 0;
    cursor: pointer;
  }
  .answers section {
    margin-top: 2rem;
    padding-top: 1rem;
    border-top: 1px solid var(--border);
  }
  button,
  select,
  textarea {
    font: inherit;
    font-size: 0.9rem;
    padding: 0.4rem 0.9rem;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--surface);
    color: var(--fg);
  }
  button {
    cursor: pointer;
  }
  button:hover:not(:disabled) {
    background: var(--hover);
  }
  button:disabled {
    opacity: 0.5;
    cursor: default;
  }
  .primary {
    background: var(--accent);
    border-color: var(--accent);
    color: white;
    font-weight: 600;
  }
  .primary:hover:not(:disabled) {
    background: #1d4ed8;
  }
  .link {
    padding: 0;
    border: 0;
    background: none;
    color: var(--accent);
    font-size: inherit;
    text-align: left;
  }
  a.link {
    text-decoration: none;
  }
  .link:hover:not(:disabled) {
    background: none;
    text-decoration: underline;
  }
  .grow,
  form {
    flex: 1;
    min-width: 0;
  }
  form {
    display: flex;
    align-items: center;
    gap: 0.5rem;
  }
  textarea {
    flex: 1;
    min-width: 0;
    max-height: 8rem;
    resize: none;
    field-sizing: content;
  }
  .picked {
    padding: 0.2rem 0.6rem;
    border-radius: 999px;
    background: #dbeafe;
    font-size: 0.85rem;
    white-space: nowrap;
  }
  .error {
    flex-basis: 100%;
    color: #c63a3a;
  }
  @media (max-width: 1000px) {
    main {
      flex-direction: column;
    }
    .story {
      flex: 0 1 auto;
      max-height: 55%;
    }
    .alone {
      max-height: none;
      width: 100%;
    }
    figure {
      flex: 1 1 0;
    }
  }
</style>
