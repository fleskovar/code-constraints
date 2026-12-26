<script lang="ts">
  // The first page of a codebase: what it has. The diagrams, the snapshots, the plans,
  // the walkthroughs, the saved views and the rules, each in a card that opens them.
  // Above them, only what needs the user. The settings are on the Options page.
  import "./journey/journey.css";
  import { api, LANG_LABELS, type GitInfo, type JourneyStatus, type ModelChoice, type ProjectInfo, type ViewDiagram } from "../lib/api";
  import type { Loc } from "../lib/explorer";
  import { askRemove, shot, snapshotTarget, takeSnapshot } from "../lib/state/assetActions.svelte";
  import { assets, outdated, snapshots, waiting } from "../lib/state/assets.svelte";
  import { loadViews, viewsOf } from "../lib/state/modelViews.svelte";
  import { day, outcomeOf } from "../lib/walkthrough";
  import AssetRow from "./AssetRow.svelte";
  import Modal from "./editor/Modal.svelte";
  import Icon, { type IconName } from "./journey/Icon.svelte";
  import { count } from "./journey/text";
  import { openWizard, projectChanged } from "./journey/wizards.svelte";
  import LanguageNotice from "./LanguageNotice.svelte";
  import ModelDiagrams from "./ModelDiagrams.svelte";

  let {
    project,
    status,
    name,
    several = false,
    error = "",
    onopen,
    oncompare,
    onreview,
    onview,
    onwalkthrough,
    onplan,
    ontimeline,
    onlibrary,
    onoptions,
    ongo,
    onsetup,
    onlanguage,
  }: {
    project: ProjectInfo;
    status: JourneyStatus | null;
    /** The name of the project: its folder. */
    name: string;
    /** The project has more than one codebase. */
    several?: boolean;
    error?: string;
    onopen: (loc: Loc) => void;
    oncompare: (show: string, against: string) => void;
    onreview: (model: ModelChoice) => void;
    onview: (filename: string, diagram?: ViewDiagram) => void;
    onwalkthrough: (id: string) => void;
    /** Edit a copy of a model as a new plan. `goal`: edit the open goal. */
    onplan: (ref: string) => void;
    ontimeline: (step: string) => void;
    onlibrary: (section: string) => void;
    onoptions: (section: string) => void;
    ongo: (page: "rules" | "checks") => void;
    onsetup: (root: string, sources: string[]) => void;
    onlanguage: (next: ProjectInfo) => void;
  } = $props();

  const SHORT = 5;

  // Take a plan off the list of what waits, with no change of the goal.
  let dismissError = $state("");
  async function dismiss(m: ModelChoice) {
    dismissError = "";
    try {
      await api.reviewProposal(project.id, m.ref.slice("proposal:".length), "dismissed");
      projectChanged();
    } catch (e) {
      dismissError = (e as Error).message;
    }
  }

  let git = $state<GitInfo | null>(null);
  $effect(() => {
    const id = project.id;
    api.gitInfo(id).then((g) => project.id === id && (git = g)).catch(() => (git = null));
  });

  const code = $derived(viewsOf("code"));
  $effect(() => {
    if (!code) void loadViews("code");
  });
  const classes = $derived(code?.views?.classes ?? null);
  const folders = $derived((status?.diagrams_folders ?? []).map((f) => (f === "." ? project.path : f)));

  const list = $derived(snapshots());
  const old = $derived(outdated());
  const review = $derived(waiting());
  const plans = $derived(assets.items.filter((m) => m.kind === "proposal" && !m.pending));
  const lockedPlan = $derived(assets.timeline?.plans.find((p) => p.locked));
  const due = $derived(!!assets.timeline && list.length > 0 && (assets.timeline.new_commit || assets.timeline.new_rules));
  const greenfield = $derived(status?.journey === "greenfield" || (!status?.journey && classes === 0));

  const when = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

  // ---- getting started ----
  interface Milestone {
    title: string;
    text: string;
    icon: IconName;
    done: boolean;
    label: string;
    run: () => void;
  }
  let helpOpen = $state(false);
  const steps = $derived.by<Milestone[]>(() => {
    if (!status?.configured) return [];
    const goal: Milestone = {
      icon: "flag",
      title: greenfield ? "Draw the target model" : "Set a goal",
      text: `${greenfield ? "Add the classes and the relations that you plan to build." : "Edit a copy of the diagram until it shows the architecture that you want."} Then select Set as goal. The source code does not change.`,
      done: status.goals > 0,
      label: "Edit the diagram",
      run: () => onplan(status?.goal ? "reference" : "code"),
    };
    const rules: Milestone = {
      icon: "shield",
      title: "Turn on the first rule",
      text: "Each rule shows the issues of today before you turn it on. Accept them in the same step, and the check fails only for new ones.",
      done: status.rules > 0,
      label: "Add a rule",
      run: () => openWizard({ kind: "rule" }),
    };
    const keep: Milestone = {
      icon: "camera",
      title: "Take a snapshot",
      text: "After a piece of work, keep the model of the code. Compare any two snapshots later.",
      done: list.length > 0,
      label: "Take a snapshot",
      run: () => void takeSnapshot(project.id),
    };
    const auto: Milestone = {
      icon: "gate",
      title: "Run the check on every change",
      text: "In CI, before a commit, or before your coding agent ends a turn.",
      done: assets.timeline?.hook ?? false,
      label: "Set up the automatic check",
      run: () => onoptions("automation"),
    };
    return greenfield ? [goal, rules, keep, auto] : [keep, rules, goal, auto];
  });
  const finished = $derived(steps.filter((s) => s.done).length);
</script>

{#snippet head(icon: IconName, title: string, n: number | null, section: string, text: string)}
  <div class="row">
    <h3><Icon name={icon} size={16} /> {title} {#if n !== null}<span class="muted">{n}</span>{/if}</h3>
    <span class="grow"></span>
    {#if section && n}<button class="link" onclick={() => onlibrary(section)}>See all →</button>{/if}
  </div>
  <p class="muted text">{text}</p>
{/snippet}

<div class="jy project">
  <header class="top">
    <div class="grow">
      <h2>{name}{#if several}<span class="muted"> / {project.codebase}</span>{/if}</h2>
      <p class="row muted">
        <button class="badge pill" title="Change the language" onclick={() => onoptions("codebase/language")}>{LANG_LABELS[project.lang]}</button>
        {#each folders as f (f)}<button class="badge pill" title="Change the code folders" onclick={() => onoptions("codebase/folders")}><code>{f}</code></button>{/each}
        {#if classes !== null}<span class="badge">{count(classes, "class", "classes")}</span>{/if}
        {#if git?.is_git}
          <span title={git.head_subject ?? ""}
            >git {git.branch ?? "(detached)"}{git.head_short ? ` @ ${git.head_short}` : ""}{git.is_dirty ? ", with changes that are not committed" : ""}</span
          >
        {/if}
      </p>
    </div>
    {#if status?.configured}
      {#if finished < steps.length}
        <button onclick={() => (helpOpen = true)}>Getting started {finished}/{steps.length}</button>
      {/if}
      <button onclick={() => onplan("code")} title="Edit a copy of the diagram. Save adds a plan. The code does not change.">New plan…</button>
      <button class="primary" disabled={shot.busy} onclick={() => takeSnapshot(project.id)}>{shot.busy ? "Taking…" : "Take a snapshot"}</button>
    {/if}
  </header>

  {#if error}<p class="error" role="alert">{error}</p>{/if}
  {#if status?.error}<p class="error" role="alert">{status.error}</p>{/if}

  {#if status && !status.configured && !status.error}
    <div class="notice info">
      <span class="grow">
        <strong>This project has no cdec setup yet.</strong> You can look at its diagrams. To keep snapshots, plans and rules, set it up. That writes a
        folder <code>.cdec/</code>.
      </span>
      <button class="primary" onclick={() => onsetup(status!.root, [project.path])}>Set up this project…</button>
    </div>
  {/if}
  {#if classes === 0 && !greenfield}<LanguageNotice {project} {folders} {onlanguage} onoptions={() => onoptions("codebase/language")} />{/if}
  {#if old.length}
    <div class="notice">
      <Icon name="camera" />
      <span class="grow"
        ><strong>{count(old.length, "snapshot")} {old.length === 1 ? "is" : "are"} outdated:</strong> of other code folders or of another language than the project has now.</span
      >
      <button onclick={() => askRemove(old.map(snapshotTarget))}>Delete {old.length === 1 ? "it" : "them"}…</button>
      <button onclick={() => onlibrary("snapshots")}>See {old.length === 1 ? "it" : "them"}</button>
    </div>
  {/if}
  {#if due && assets.timeline}
    <div class="notice info">
      <span class="grow">{assets.timeline.new_commit ? "git has a new commit" : "The rules or the locks changed"} after the newest snapshot, “{list[0].name}”.</span>
      <button onclick={() => oncompare("code", `snapshot:${list[0].id}`)}>Show the change</button>
    </div>
  {/if}

  {#if review.length}
    <section class="card wide waiting">
      {@render head("bell", "To review", review.length, "review", "Proposals that wait for your decision.")}
      <ul>
        {#each review as m (m.ref)}
          <AssetRow icon="proposal" assetRef={m.ref} label={m.label} hint={m.detail} meta={m.created ? day(m.created) : ""} onopen={() => onreview(m)}>
            {#snippet actions()}
              <button class="primary" onclick={() => onreview(m)}>Review</button>
              <button onclick={() => dismiss(m)} title="Take it off this list. The file stays in .cdec/proposals/reviewed/, and the goal does not change."
                >Dismiss</button
              >
            {/snippet}
          </AssetRow>
        {/each}
      </ul>
      {#if dismissError}<p class="error" role="alert">{dismissError}</p>{/if}
    </section>
  {/if}

  <section class="card wide">
    {@render head("boxes", "Diagrams of the code", null, "", "The code of today. Each snapshot and each plan has its own diagrams too.")}
    <ModelDiagrams ref="code" {onopen} />
  </section>

  {#if assets.reviews.length}
    <section class="card wide">
      {@render head("check", "Recent reviews", assets.reviews.length, "reviews", "What an agent showed you, with your answers. Select one to read it again.")}
      <ul>
        {#each assets.reviews.slice(0, SHORT) as r (r.id)}
          {@const outcome = outcomeOf(r)}
          <AssetRow
            icon="book"
            label={r.title}
            hint="Read this review again"
            meta="{when(r.answered || r.shown)} · {count(r.steps, 'step')}{r.comments ? ` · ${count(r.comments, 'comment')}` : ''}"
            badge={outcome}
            tone={outcome === "approved" ? "good" : ""}
            onopen={() => onwalkthrough(`review:${r.id}`)}
          />
        {/each}
      </ul>
    </section>
  {/if}

  {#if status?.configured}
    <div class="grid">
      <section class="card">
        {@render head("camera", "Snapshots", list.length, "snapshots", "The code of a moment. Select one to see it alone.")}
        <ul>
          {#each list.slice(0, SHORT) as s (s.id)}
            <AssetRow
              icon="camera"
              assetRef="snapshot:{s.id}"
              label={s.name}
              hint="{s.name}: open its diagrams"
              meta="{when(s.created)} · {count(s.classes, 'class', 'classes')}"
              badge={s.outdated ? "outdated" : ""}
              tone="warn"
              onopen={() => onopen({ ref: `snapshot:${s.id}`, kind: "class", target: "" })}
            />
          {:else}
            <li class="muted">No snapshot yet. Take one to keep the code of today.</li>
          {/each}
        </ul>
        {#if list.length}<button class="link" onclick={() => ontimeline("")}>Show them on the timeline →</button>{/if}
      </section>

      <section class="card">
        {@render head("proposal", "Plans and proposals", plans.length, "plans", "How the code should become.")}
        <ul>
          {#each plans.slice(0, SHORT) as m (m.ref)}
            {@const locked = lockedPlan?.ref === m.ref}
            <AssetRow
              icon="proposal"
              assetRef={m.ref}
              label={m.label}
              hint={m.detail}
              meta={m.created ? day(m.created) : ""}
              badge={m.error ? "cannot read" : locked ? "locked" : m.decision}
              tone={m.error || locked ? "bad" : ""}
              onopen={() => onopen({ ref: m.ref, kind: "class", target: "" })}
            />
          {:else}
            <li class="muted">No plan yet. Draw one with New plan, or ask your agent for a proposal.</li>
          {/each}
        </ul>
      </section>

      <section class="card">
        {@render head("book", "Walkthroughs", assets.walkthroughs.length, "walkthroughs", "Explanations of an agent that somebody saved.")}
        <ul>
          {#each assets.walkthroughs.slice(0, SHORT) as w (w.id)}
            <AssetRow
              icon="book"
              assetRef="walkthrough:{w.id}"
              label={w.title}
              hint={w.file}
              meta="{day(w.created)} · {count(w.steps, 'step')}"
              badge={w.replaced_by ? "replaced" : ""}
              onopen={() => onwalkthrough(w.id)}
            />
          {:else}
            <li class="muted">No walkthrough yet. Ask your agent to show you a change, then select Save in the review.</li>
          {/each}
        </ul>
      </section>

      <section class="card">
        {@render head("eye", "Saved views", assets.views.length, "views", "A choice of classes and diagrams that the team shares.")}
        <ul>
          {#each assets.views.slice(0, SHORT) as v (v.filename)}
            <AssetRow
              icon="eye"
              assetRef="view:{v.filename}"
              label={v.name}
              meta={count(v.classes, "class", "classes")}
              onopen={() => onview(v.filename)}
            />
          {:else}
            <li class="muted">No saved view yet.</li>
          {/each}
        </ul>
      </section>

      <section class="card">
        {@render head("shield", "Rules", null, "", "What the code must obey.")}
        <ul class="facts">
          <li><button class="link" onclick={() => ongo("rules")}>{count(status.rules, "rule")} on</button></li>
          <li><button class="link" onclick={() => ongo("rules")}>{count(status.locks, "lock")}</button> <span class="muted">on code that must not change</span></li>
          <li><button class="link" onclick={() => ongo("checks")}>{count(status.exceptions, "accepted issue")}</button> <span class="muted">that the check lets pass</span></li>
        </ul>
        <div class="row">
          <button onclick={() => ongo("checks")}>Run the check</button>
          <button onclick={() => openWizard({ kind: "rule" })}>Add a rule…</button>
          <button onclick={() => openWizard({ kind: "tag" })}>Put a constraint on a class…</button>
        </div>
      </section>

      <section class="card">
        {@render head("flag", "Reference", null, "", "The model that the check compares the code with.")}
        <p>
          {#if status.goal}The goal <strong>{status.goal.title}</strong>.
          {:else if status.reference}The code of an earlier time.
          {:else}No reference yet.{/if}
        </p>
        <div class="row">
          {#if status.reference}
            <button onclick={() => onopen({ ref: "reference", kind: "class", target: "" })}>Open it</button>
            <button onclick={() => (status?.goal ? oncompare("reference", "code") : oncompare("code", "reference"))}>Compare it with the code</button>
          {/if}
          <button onclick={() => openWizard({ kind: "accept-code" })}>Accept the code as the reference…</button>
        </div>
      </section>
    </div>
  {:else if !status}
    <p class="muted">Loading…</p>
  {/if}
</div>

<Modal open={helpOpen} title="Getting started" width="600px" onclose={() => (helpOpen = false)}>
  <ol class="jy milestones">
    {#each steps as s (s.title)}
      <li>
        <span class="stone" class:done={s.done}><Icon name={s.done ? "check" : s.icon} size={16} /></span>
        <div>
          <strong>{s.title}</strong>
          <p class="muted">{s.text}</p>
          <button
            onclick={() => {
              helpOpen = false;
              s.run();
            }}>{s.label}</button
          >
        </div>
      </li>
    {/each}
  </ol>
</Modal>

<style>
  .project {
    max-width: 76rem;
    margin: 0 auto;
    padding: 1.25rem;
    display: flex;
    flex-direction: column;
    gap: 0.85rem;
  }
  .top {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    flex-wrap: wrap;
  }
  .top h2 {
    font-size: 1.4rem;
  }
  .grow {
    flex: 1;
    min-width: 0;
  }
  .jy .pill {
    border: 0;
    border-radius: 999px;
    padding: 0 0.5rem;
    font-size: 0.75rem;
    background: var(--hover);
  }
  .jy .pill:hover {
    outline: 1px solid var(--accent);
  }
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(27rem, 1fr));
    gap: 0.85rem;
    align-items: start;
  }
  h3 {
    display: flex;
    align-items: center;
    gap: 0.4rem;
  }
  .text {
    font-size: 0.82rem;
  }
  .waiting {
    border-color: var(--accent);
  }
  ul {
    list-style: none;
    margin: 0.3rem 0;
    padding: 0;
  }
  .facts li {
    padding: 0.15rem 0;
  }
  .milestones {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 0.85rem;
  }
  .milestones li {
    display: flex;
    gap: 0.65rem;
  }
  .stone {
    flex: none;
    display: inline-grid;
    place-items: center;
    width: 2rem;
    height: 2rem;
    border-radius: 50%;
    border: 2px solid var(--border);
    color: var(--muted);
  }
  .stone.done {
    background: #16a34a;
    border-color: #16a34a;
    color: #fff;
  }
</style>
