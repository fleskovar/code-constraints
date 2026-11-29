<script lang="ts">
  // The project page: what the project has, what waits for a review, and how
  // far the journey is. A project with no `.cdec/` chooses its journey here. A
  // greenfield project draws the target first; a brownfield project records the
  // code first.
  import "./journey.css";
  import {
    api,
    type GitInfo,
    type Journey,
    type JourneyStatus,
    type ModelChoice,
    type ProjectInfo,
    type SnapshotInfo,
    type TimelineInfo,
    type XmiInfo,
  } from "../../lib/api";
  import { pendingProposals } from "../../lib/assets";
  import { assets, refreshAssets } from "../../lib/state/assets.svelte";
  import AssetList from "../AssetList.svelte";
  import { layoutTimeline } from "../../lib/timeline";
  import FolderBrowser from "../FolderBrowser.svelte";
  import Modal from "../editor/Modal.svelte";
  import Icon, { type IconName } from "./Icon.svelte";
  import ScopeCard from "./ScopeCard.svelte";
  import BackendCard from "./BackendCard.svelte";
  import TimelineCanvas from "./TimelineCanvas.svelte";
  import { count } from "./text";
  import { openWizard, wizards } from "./wizards.svelte";

  export type GuideTarget = "diagram" | "edit" | "rules" | "checks" | "history";

  /** One milestone of the journey, in the Getting started dialog. */
  interface Milestone {
    title: string;
    text: string;
    icon: IconName;
    done: boolean | null; // null: a step with no state to read
    action?: { label: string; run: () => void };
    command?: string;
  }

  let {
    project,
    xmi,
    status = $bindable(),
    onGo,
    onOpen,
    onReparse,
    onTimeline,
    onEdit,
  }: {
    project: ProjectInfo;
    xmi: XmiInfo | null;
    status: JourneyStatus | null;
    onGo: (target: GuideTarget) => void;
    onOpen: (model: ModelChoice, against?: string) => void;
    onReparse: () => void | Promise<void>;
    /** Open the Timeline drawer of the Diagrams page on a step: `s:<snapshot>`, `p:<plan>`, or "" for none. */
    onTimeline: (step: string) => void;
    /** Edit a model on the Diagrams page. Save adds a plan that starts from the snapshot `plan.base`. */
    onEdit: (ref: string, plan: { name: string; base: string }) => void;
  } = $props();

  // A new plan starts from the newest snapshot, the code of today. With no
  // snapshot, it starts from the parse of the code.
  function newPlan() {
    const newest = layout.line.at(-1);
    onEdit(newest ? `snapshot:${newest.id}` : "code", { name: "", base: newest?.id ?? "" });
  }

  let error = $state("");
  let busy = $state(false);
  let classCount = $state<number | null>(null);
  let git = $state<GitInfo | null>(null);
  $effect(() => {
    api.gitInfo(project.id).then((g) => (git = g)).catch(() => (git = null));
  });
  // The choice of the user. Until then, the suggestion from the class count.
  let picked = $state<Journey | null>(null);
  const journey = $derived<Journey>(
    picked ?? (status?.journey || (classCount === 0 ? "greenfield" : "brownfield")),
  );
  // The source folder of a new project. Empty: the folder that is open.
  let setupSource = $state("");
  let choosingSource = $state(false);

  const waitingProposals = $derived(pendingProposals(assets.items));

  // The Timeline: the snapshots, the plans, the rules and the locks.
  let timeline = $state<TimelineInfo | null>(null);
  // The result of the last "Take a snapshot". `flash` counts the new
  // snapshots, so each one flashes the card once.
  let shot = $state<{ snapshot: SnapshotInfo; created: boolean; converged: string } | null>(null);
  let flash = $state(0);
  const due = $derived(!!timeline && (timeline.new_commit || timeline.new_rules));
  const layout = $derived(layoutTimeline(timeline?.snapshots ?? [], timeline?.plans ?? []));
  $effect(() => {
    void wizards.done; // a wizard took a snapshot or changed a rule
    api.timeline(project.id).then((t) => (timeline = t)).catch(() => (timeline = null));
  });

  async function takeSnapshot() {
    busy = true;
    error = "";
    try {
      shot = await api.takeSnapshot(project.id);
      timeline = await api.timeline(project.id);
      if (shot.created) flash++;
      refreshAssets(project.id).catch(() => {});
    } catch (e) {
      error = (e as Error).message;
    } finally {
      busy = false;
    }
  }

  $effect(() => {
    void wizards.done; // a wizard changed the project: read the status again
    api.journey(project.id).then((s) => (status = s)).catch((e: Error) => (error = e.message));
  });

  async function migrate() {
    try {
      status = await api.migrate(project.id);
    } catch (e) {
      error = (e as Error).message;
    }
  }

  // A change of the folders can change the code on the Diagrams page.
  function onScopes(next: JourneyStatus) {
    const moved = next.diagrams_folder !== status?.diagrams_folder;
    status = next;
    if (moved) void onReparse();
  }

  // Every task that a person brings to cdec. Each one opens a wizard or the
  // page that does it.
  const TASKS: { title: string; text: string; run: () => void }[] = [
    {
      title: "See why the check fails",
      text: "Run the check. Read each open issue, then fix it or accept it with a reason.",
      run: () => onGo("checks"),
    },
    {
      title: "Add a rule",
      text: "Choose a rule, fill in a form, and see what it reports before you turn it on.",
      run: () => openWizard({ kind: "rule" }),
    },
    {
      title: "Put a constraint on a class",
      text: "A tag in the code: sealed, immutable, a layer, a factory. The wizard gives the line to paste.",
      run: () => openWizard({ kind: "tag" }),
    },
    {
      title: "Plan a change",
      text: "Edit a copy of the diagram until it shows the target. Then set it as the goal.",
      run: () => onGo("edit"),
    },
    {
      title: "See how far the code is from the goal",
      text: "The timeline shows the snapshots, the plans that start from them, and the code of today.",
      run: () => onGo("history"),
    },
    {
      title: "Accept the code as the reference",
      text: "A change is complete and approved. The reference becomes the code of today.",
      run: () => openWizard({ kind: "accept-code" }),
    },
    {
      title: "Freeze an implementation",
      text: "Lock the body of a class or a function. The check fails when it changes.",
      run: () => openWizard({ kind: "tag", tag: "locked" }),
    },
    {
      title: "Check a plan or an older state",
      text: "Run the rules on the target model, or compare the code with a snapshot or a git revision.",
      run: () => onGo("checks"),
    },
    {
      title: "Review the accepted issues",
      text: "Withdraw an accepted issue, and remove the stale ones.",
      run: () => onGo("checks"),
    },
    {
      title: "Run the check automatically",
      text: "CI, a pre-commit hook, and the setup for a coding agent.",
      run: () => openWizard({ kind: "automate" }),
    },
    {
      title: "Choose the analysis backend",
      text: "Python or the compiled Odin port. The diagrams, the checks and the cdec command follow the choice.",
      run: () => document.getElementById("backend-card")?.scrollIntoView({ behavior: "smooth" }),
    },
    {
      title: "Compare two models",
      text: "The code, the target, a step of the timeline, a git revision or a file: show one, or compare two.",
      run: () => onGo("diagram"),
    },
  ];
  $effect(() => {
    if (!xmi) return;
    // A base class from a library is a node of the graph, not a class of the project.
    api
      .classGraph(xmi.id)
      .then((g) => (classCount = g.nodes.filter((n) => n.kind !== "external").length))
      .catch(() => {});
  });

  async function setUp() {
    busy = true;
    error = "";
    try {
      status = await api.journeyInit(project.id, journey, setupSource);
      if (setupSource) await onReparse();
    } catch (e) {
      error = (e as Error).message;
    } finally {
      busy = false;
    }
  }

  const steps = $derived.by<Milestone[]>(() => {
    const s = status;
    if (!s?.configured) return [];
    const record: Milestone = {
      icon: "bookmark",
      title: "Record progress",
      text:
        "After a piece of work, take a snapshot on the timeline. A plan that the snapshot reaches " +
        "ends there. Lock a plan, and the coding agent must build it before it ends a turn.",
      done: s.checkpoints > 0 || assets.items.some((m) => m.kind === "snapshot"),
      action: { label: "Open the timeline", run: () => onGo("history") },
      command: 'cdec history add "What changed" -m "Why"',
    };
    const gate: Milestone = {
      icon: "gate",
      title: "Run the check on every change",
      text:
        "Put this command in CI or in a pre-commit hook. It fails only for issues that nobody accepted.",
      done: null,
      action: { label: "Set up the automatic check", run: () => openWizard({ kind: "automate" }) },
      command: "cdec check",
    };
    const goal: Milestone = {
      icon: "flag",
      title: journey === "greenfield" ? "Draw the target model" : "Set a goal",
      text:
        (journey === "greenfield"
          ? "Add the classes and the relations that you plan to build. "
          : "Edit a copy of the diagram until it shows the architecture that you want. ") +
        "Then select Set as goal. The source code does not change.",
      done: s.goals > 0,
      action: { label: "Edit the diagram", run: () => onGo("edit") },
    };
    const rules: Milestone = {
      icon: "shield",
      title: journey === "greenfield" ? "Turn on the rules that keep the code in the plan" : "Turn on the first rule",
      text:
        journey === "greenfield"
          ? "Start with “No class outside the reference model” and with the layer rule. " +
            "Each rule shows what it reports before you turn it on."
          : "Each rule shows the issues of today before you turn it on. Accept them in the same step, " +
            "and the check fails only for new ones. Start with one dependency rule.",
      done: s.rules > 0,
      action: { label: "Add a rule", run: () => openWizard({ kind: "rule" }) },
    };
    const setup: Milestone = {
      icon: "folder",
      title: journey === "greenfield" ? "Create the project config" : "Record the code as it is",
      text: `${s.config_dir} holds rules.yaml, the reference model and the start of the timeline.`,
      done: true,
    };
    return journey === "greenfield" ? [setup, goal, rules, record, gate] : [setup, rules, goal, record, gate];
  });

  // "." is the project root: show its path.
  const codeFolder = $derived(
    status?.diagrams_folder && status.diagrams_folder !== "." ? status.diagrams_folder : project.path,
  );

  // The Getting started dialog: the milestones, and the next one.
  let guideOpen = $state(false);
  const next = $derived(steps.findIndex((s) => s.done === false));
  const tracked = $derived(steps.filter((s) => s.done !== null));
  const finished = $derived(tracked.filter((s) => s.done).length);
  const stateOf = (s: Milestone, i: number) =>
    s.done === true ? "Done" : i === next ? "Next step" : s.done === null ? "Ongoing" : "Later";

  // The parts of the project in the order of the journey: record the code,
  // plan the target, keep the code in the plan, freeze, accept.
  const flow = $derived<[string, string | number, GuideTarget, string, IconName][]>(
    status
      ? [
          ["Snapshots", assets.items.filter((m) => m.kind === "snapshot").length, "history", "The code of each moment", "camera"],
          ["Plans", timeline?.plans.length ?? 0, "history", "The target architecture", "proposal"],
          ["Rules", `${status.rules} on`, "rules", "Keep the code in the plan", "shield"],
          ["Locks", status.locks, "rules", "Bodies that must not change", "lock"],
          ["Accepted issues", status.exceptions, "checks", "Issues that the check lets pass", "check"],
        ]
      : [],
  );
</script>

<div class="jy guide">
  <div class="main">
  {#if error}<p class="error" role="alert">{error}</p>{/if}


  {#if waitingProposals.length > 0}
    <section class="card review">
      <h2><Icon name="bell" /> {count(waitingProposals.length, "proposal")} to review</h2>
      <AssetList items={waitingProposals} onopen={onOpen} />
    </section>
  {/if}

  {#if status && !status.error && timeline}
    <section class="card timeline-card">
      {#key flash}
        {#if flash}<div class="flash" aria-hidden="true"></div>{/if}
      {/key}
      <div class="tl-layout">
      <div class="tl-main">
      <div class="row">
        <h2>Timeline</h2>
        <span class="muted">
          {count(layout.line.length, "snapshot")} · {count(layout.branches.length, "plan")}
        </span>
      </div>
      {#if timeline.new_commit || timeline.new_rules}
        <p class="warn">
          {timeline.new_commit ? "git has a new commit" : "The rules or the locks changed"} after the newest snapshot.
          Take a snapshot to put it on the timeline.
        </p>
      {/if}
      {#if shot?.created}
        {@const s = shot.snapshot}
        <div class="shot" role="status">
          <span class="ok-icon"><Icon name="check" size={16} /></span>
          <div class="shot-text">
            <strong>Snapshot “{s.name}” is on the timeline</strong>
            <span class="muted">
              {count(s.classes, "class", "classes")} · {count(s.rules?.filter((r) => r.severity !== "off").length ?? 0, "rule")} on
              · {count(Object.keys(s.locks ?? {}).length, "lock")}{s.commit ? ` · ${s.branch ? `${s.branch} @ ` : ""}${s.commit.slice(0, 7)}${s.dirty ? "+" : ""}` : ""}
            </span>
            {#if shot.converged}
              <span class="reached">The code reached the plan “{shot.converged}”. Its lock is off.</span>
            {/if}
          </div>
          <button class="inline" onclick={() => onTimeline(`s:${s.id}`)}>Open</button>
          <button class="close" aria-label="Close" onclick={() => (shot = null)}>×</button>
        </div>
      {:else if shot}
        <p class="muted same" role="status">
          <Icon name="camera" size={14} /> Nothing changed since “{shot.snapshot.name}”. The timeline already has this state.
        </p>
      {/if}
      {#if layout.line.length + layout.branches.length > 0}
        <div class="graph">
          <TimelineCanvas
            {layout}
            newCommit={timeline.new_commit}
            fresh={shot?.created ? shot.snapshot.id : ""}
            onselect={onTimeline}
          />
        </div>
      {:else}
        <p class="muted">
          No snapshot yet. A snapshot keeps the model of the code, the rules and the locks of one moment.
          Take one to start the timeline.
        </p>
      {/if}
      </div>
      <div class="tl-actions">
        <button
          class="snap"
          class:due
          class:taking={busy}
          onclick={takeSnapshot}
          disabled={busy}
          title={due
            ? "The code or the rules changed after the newest snapshot. Keep this state on the timeline."
            : "Keep the model of the code, the rules and the locks of this moment on the timeline."}
          ><span class="lens"><Icon name="camera" size={17} /></span>{busy ? "Taking…" : "Take a snapshot"}</button
        >
        <button
          class="primary"
          onclick={newPlan}
          title="Edit a copy of the architecture of the newest snapshot. Save as plan adds it to the timeline as a proposal. The code does not change."
          >New plan…</button
        >
        <button onclick={() => onTimeline("")}>Open the timeline</button>
      </div>
      </div>
    </section>
  {/if}

  {#if !status}
    <p class="muted">Loading…</p>
  {:else if status.error}
    <p class="error">{status.error}</p>
  {:else if !status.configured}
    <h2>Set up this project</h2>
    <p class="muted">
      This path has no <code>.cdec/</code> folder. Choose how you start. You can look at the
      diagram first: select <strong>Diagrams</strong> at the top.
    </p>
    <div class="choices" role="radiogroup" aria-label="Journey">
      <button
        class="card choice"
        class:active={journey === "greenfield"}
        role="radio"
        aria-checked={journey === "greenfield"}
        onclick={() => (picked = "greenfield")}
      >
        <h3>Start a new design</h3>
        <p>
          The folder has little or no code. You draw the target model first. The rules then keep
          the code inside the plan while it grows.
        </p>
      </button>
      <button
        class="card choice"
        class:active={journey === "brownfield"}
        role="radio"
        aria-checked={journey === "brownfield"}
        onclick={() => (picked = "brownfield")}
      >
        <h3>Adopt an existing codebase</h3>
        <p>
          The code exists. You record it as it is, then turn rules on one at a time. Each rule
          accepts the issues of today, so the check fails only for new ones.
        </p>
      </button>
    </div>
    <div class="row source">
      <span class="muted">Code folder</span>
      <code title={setupSource || project.path}>{setupSource || project.path}</code>
      <button onclick={() => (choosingSource = true)}>Change…</button>
    </div>
    <p class="muted">
      {#if classCount !== null}
        This path has {count(classCount, "class", "classes")}.
      {/if}
      cdec analyzes only the code folder, so choose the folder that holds your code. The next
      step writes <code>.cdec/rules.yaml</code> in <code>{status.root}</code>, with no
      rule, a snapshot of the model in <code>.cdec/reference.xmi</code>, and the first entry of the
      history. No rule is on after this step, so <code>cdec check</code> passes.
    </p>
    <button class="primary" onclick={setUp} disabled={busy}>
      {busy ? "Working…" : "Create the project config"}
    </button>
    {#if choosingSource}
      <FolderBrowser
        start={setupSource || project.path}
        onclose={() => (choosingSource = false)}
        onpick={(path) => {
          setupSource = path;
          choosingSource = false;
        }}
      />
    {/if}
  {:else}
    {#if status.legacy.length > 0}
      <p class="card">
        This project has files of an older cdec: <code>{status.legacy.join(", ")}</code>. They
        still work. Fold them into <code>rules.yaml</code>, so one file holds everything.
        <button onclick={migrate}>Fold them in</button>
      </p>
    {/if}

    <section class="card journey" aria-label="The parts of the project, in the order of the journey">
      <div class="row head">
        <h2>The journey</h2>
        <span class="muted">{finished} of {tracked.length} milestones reached</span>
        <button
          class="start"
          class:primary={next >= 0}
          onclick={() => (guideOpen = true)}
          title={next >= 0 ? `Next: ${steps[next].title}` : "Every milestone is reached"}
          >Getting started</button
        >
      </div>
      <ol class="flow">
        {#each flow as [label, value, target, hint, icon], i (label)}
          {#if i > 0}<li class="arrow" aria-hidden="true">→</li>{/if}
          <li>
            <button class="stat" title={hint} onclick={() => onGo(target)}>
              <span class="stat-head"><Icon name={icon} size={15} /> {label}</span>
              <strong>{value}</strong>
              <span class="muted">{hint}</span>
            </button>
          </li>
        {/each}
      </ol>
    </section>
    <ScopeCard {project} {status} onchange={onScopes} />
    <BackendCard {project} {status} onchange={(next) => (status = next)} />

    <section>
      <h2 class="section">What do you want to do?</h2>
      <div class="tasks">
        {#each TASKS as task (task.title)}
          <button class="task" title={task.text} onclick={task.run}>{task.title}</button>
        {/each}
      </div>
    </section>
  {/if}
  </div>

  <aside class="card codebase" aria-label="The codebase">
    <h2>The codebase</h2>
    <code class="path" title={project.path}>{codeFolder}</code>
    <div class="badges">
      <span class="badge">{project.lang}</span>
      {#if classCount !== null}
        <span class="badge">{count(classCount, "class", "classes")}</span>
      {/if}
      {#if status?.goal}
        <span class="badge goal" title={status.goal.note}>Goal: {status.goal.title}</span>
      {/if}
    </div>
    {#if git?.is_git}
      <p class="muted">
        git: <strong>{git.branch ?? "(detached)"}</strong>
        {#if git.head_short}
          <code>{git.head_short}</code>
          {git.head_subject}{git.is_dirty ? " · with changes that are not committed" : ""}
        {:else}
          no commit yet
        {/if}
      </p>
    {:else if git}
      <p class="muted">
        This folder is not in a git repository. cdec works without git: the snapshot collection
        and the timeline keep the models.
      </p>
    {/if}
  </aside>

  <Modal
    open={guideOpen}
    title={journey === "greenfield" ? "Getting started: a new design" : "Getting started: adopt an existing codebase"}
    width="640px"
    onclose={() => (guideOpen = false)}
  >
    <p class="muted">{finished} of {tracked.length} milestones reached.</p>
    <ol class="milestones">
      {#each steps as step, i (step.title)}
        <li class:done={step.done === true} class:next={i === next}>
          <span class="stone"><Icon name={step.done === true ? "check" : step.icon} size={16} /></span>
          <div class="ms">
            <div class="row">
              <strong>{step.title}</strong>
              <span class="badge" class:good={step.done === true} class:goal={i === next}>{stateOf(step, i)}</span>
            </div>
            <p>{step.text}</p>
            {#if step.command}<code>{step.command}</code>{/if}
            {#if step.action}
              {@const run = step.action.run}
              <button
                class:primary={i === next}
                onclick={() => {
                  guideOpen = false;
                  run();
                }}>{step.action.label}</button
              >
            {/if}
          </div>
        </li>
      {/each}
    </ol>
  </Modal>
</div>

<style>
  /* The work on the left, the codebase as a small panel on the right. */
  .guide {
    max-width: 78rem;
    margin: 0 auto;
    padding: 1.25rem;
    display: grid;
    grid-template-columns: minmax(0, 1fr) 15rem;
    gap: 0.85rem;
    align-items: start;
  }
  .main {
    display: flex;
    flex-direction: column;
    gap: 0.85rem;
    min-width: 0;
  }
  .codebase {
    position: sticky;
    top: 0.5rem;
    display: flex;
    flex-direction: column;
    gap: 0.45rem;
    font-size: 0.82rem;
  }
  .codebase h2 {
    margin: 0;
    font-size: 0.95rem;
  }
  .codebase .path {
    overflow-wrap: anywhere;
  }
  .codebase p {
    margin: 0;
  }
  .badges {
    display: flex;
    flex-wrap: wrap;
    gap: 0.3rem;
  }
  @media (max-width: 60rem) {
    .guide {
      grid-template-columns: minmax(0, 1fr);
    }
    .codebase {
      position: static;
    }
  }
  .review {
    border-color: var(--accent);
  }
  .review h2 {
    display: flex;
    align-items: center;
    gap: 0.4rem;
  }
  .graph {
    overflow: auto;
    max-height: 22rem;
    margin-top: 0.5rem;
  }
  .warn {
    color: #b45309;
  }
  /* Take a snapshot: a camera button. It pulses while the code or the rules
     changed after the newest snapshot, and shakes while it works. */
  .timeline-card {
    position: relative;
    overflow: hidden;
  }
  .tl-layout {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 1rem;
    align-items: start;
  }
  /* The actions: one column on the right, the snapshot first. */
  .tl-actions {
    display: flex;
    flex-direction: column;
    gap: 0.5rem;
    min-width: 11.5rem;
  }
  .tl-actions button {
    justify-content: center;
  }
  @media (max-width: 52rem) {
    .tl-layout {
      grid-template-columns: minmax(0, 1fr);
    }
    .tl-actions {
      flex-direction: row;
      flex-wrap: wrap;
    }
  }
  .jy .snap {
    display: inline-flex;
    align-items: center;
    gap: 0.5rem;
    padding: 0.45rem 0.9rem 0.45rem 0.45rem;
    border: none;
    border-radius: 999px;
    background: linear-gradient(135deg, #a855f7, #7c3aed 55%, #db2777);
    color: #fff;
    font-weight: 600;
    box-shadow: 0 3px 10px rgba(124, 58, 237, 0.35);
    transition: transform 0.15s ease, box-shadow 0.15s ease, filter 0.15s ease;
  }
  .jy .snap:hover:not(:disabled) {
    transform: translateY(-1px);
    filter: brightness(1.08);
    box-shadow: 0 6px 16px rgba(124, 58, 237, 0.45);
  }
  .jy .snap:disabled {
    opacity: 0.85;
  }
  .jy .snap:active:not(:disabled) {
    transform: scale(0.97);
  }
  .lens {
    display: inline-grid;
    place-items: center;
    width: 1.6rem;
    height: 1.6rem;
    border-radius: 50%;
    background: rgba(255, 255, 255, 0.22);
    color: #fff;
  }
  .snap.due {
    animation: due 2s ease-in-out infinite;
  }
  .snap.taking .lens {
    animation: shake 0.5s ease-in-out infinite;
  }
  .flash {
    position: absolute;
    inset: 0;
    background: #fff;
    pointer-events: none;
    z-index: 10;
    animation: flash 0.6s ease-out forwards;
  }
  .shot {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    margin-top: 0.6rem;
    padding: 0.55rem 0.7rem;
    border: 1px solid #bbf7d0;
    border-radius: 8px;
    background: linear-gradient(90deg, #f0fdf4, #fff);
    animation: slide-in 0.35s ease-out;
  }
  .ok-icon {
    display: inline-grid;
    place-items: center;
    flex: none;
    width: 1.8rem;
    height: 1.8rem;
    border-radius: 50%;
    background: #16a34a;
    color: #fff;
    animation: pop 0.4s cubic-bezier(0.3, 1.6, 0.6, 1) 0.1s both;
  }
  .shot-text {
    display: flex;
    flex-direction: column;
    flex: 1;
    min-width: 0;
    gap: 0.1rem;
  }
  .shot-text .muted {
    font-size: 0.8rem;
  }
  .reached {
    color: #15803d;
    font-size: 0.82rem;
  }
  .jy .shot .close {
    border: none;
    background: transparent;
    font-size: 1.1rem;
    color: var(--muted);
    padding: 0 0.3rem;
  }
  .same {
    display: flex;
    align-items: center;
    gap: 0.35rem;
    margin: 0.5rem 0 0;
  }
  @keyframes due {
    0%,
    100% {
      box-shadow: 0 3px 10px rgba(124, 58, 237, 0.35), 0 0 0 0 rgba(168, 85, 247, 0.55);
    }
    50% {
      box-shadow: 0 3px 10px rgba(124, 58, 237, 0.35), 0 0 0 8px rgba(168, 85, 247, 0);
    }
  }
  @keyframes shake {
    0%,
    100% {
      transform: rotate(0);
    }
    25% {
      transform: rotate(-12deg);
    }
    75% {
      transform: rotate(12deg);
    }
  }
  @keyframes flash {
    from {
      opacity: 0.85;
    }
    to {
      opacity: 0;
    }
  }
  @keyframes slide-in {
    from {
      opacity: 0;
      transform: translateY(-6px);
    }
  }
  @keyframes pop {
    from {
      transform: scale(0);
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .snap.due,
    .snap.taking .lens,
    .flash,
    .shot,
    .ok-icon {
      animation: none;
    }
    .flash {
      display: none;
    }
  }
  .journey .head h2 {
    margin: 0;
  }
  .journey .head .start {
    margin-left: auto;
  }
  /* The parts in the order of the journey, joined by arrows. */
  .flow {
    list-style: none;
    margin: 0.6rem 0 0;
    padding: 0;
    display: flex;
    align-items: stretch;
    gap: 0.3rem;
  }
  .flow li:not(.arrow) {
    flex: 1 1 0;
    min-width: 0;
    display: flex;
  }
  .arrow {
    align-self: center;
    color: var(--accent);
    font-size: 1.2rem;
    font-weight: 600;
  }
  .jy .stat {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 0.1rem;
    padding: 0.55rem 0.65rem;
    text-align: left;
    border: 1px solid var(--border);
    border-radius: 6px;
  }
  .jy .stat:hover {
    border-color: var(--accent);
  }
  .stat-head {
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
    font-size: 0.8rem;
    font-weight: 600;
  }
  .stat strong {
    font-size: 1.15rem;
  }
  .stat .muted {
    font-size: 0.72rem;
  }
  @media (max-width: 44rem) {
    .flow {
      flex-direction: column;
    }
    .arrow {
      transform: rotate(90deg);
    }
  }
  .milestones {
    list-style: none;
    margin: 0.5rem 0 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 0.75rem;
  }
  .milestones li {
    display: flex;
    gap: 0.65rem;
    align-items: flex-start;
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
  .milestones li.done .stone {
    background: #16a34a;
    border-color: #16a34a;
    color: #fff;
  }
  .milestones li.next .stone {
    border-color: var(--accent);
    color: var(--accent);
  }
  .ms {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: 0.3rem;
    min-width: 0;
  }
  .ms p {
    margin: 0;
    font-size: 0.88rem;
  }
  .choices {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 0.75rem;
  }
  .choice {
    text-align: left;
    font-size: 0.9rem;
  }
  .choice.active {
    border-color: var(--accent);
    box-shadow: 0 0 0 1px var(--accent);
  }
  .section {
    margin-bottom: 0.4rem;
  }
  .tasks {
    display: flex;
    flex-wrap: wrap;
    gap: 0.4rem;
  }
  .jy .task {
    border-radius: 999px;
  }
</style>
