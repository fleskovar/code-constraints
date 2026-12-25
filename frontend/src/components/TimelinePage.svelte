<script lang="ts">
  // The Timeline page: how the project came here, and where it goes. The canvas
  // (`TimelineCanvas`) shows the snapshots from left to right, and the plans below the
  // snapshot that each one starts from. Below it: the details and the actions of the
  // step that is selected.
  //
  // This page draws no diagram. "Open the diagrams" shows a step alone on the Diagrams
  // page, and "Compare…" goes to the Compare page.
  //
  // The main line starts at the epoch. The newest snapshot is the code of today. A
  // right click on a step has the same actions as the buttons.
  import "./journey/journey.css";
  import { api, type HistoryEntry, type ProjectInfo, type SnapshotInfo, type TimelineInfo, type TimelinePlan } from "../lib/api";
  import { askRemove, askRename, shot, snapshotTarget, takeSnapshot } from "../lib/state/assetActions.svelte";
  import { assets } from "../lib/state/assets.svelte";
  import { layoutTimeline, STATE_LABEL, type PlanBranch } from "../lib/timeline";
  import ContextMenu, { type MenuEntry } from "./journey/ContextMenu.svelte";
  import Icon from "./journey/Icon.svelte";
  import ModelDiagrams from "./ModelDiagrams.svelte";
  import type { Loc } from "../lib/explorer";
  import { count } from "./journey/text";
  import TimelineCanvas from "./journey/TimelineCanvas.svelte";
  import { openWizard, projectChanged, wizards } from "./journey/wizards.svelte";

  let {
    project,
    step = $bindable(""),
    onopen,
    oncompare,
    onEdit,
    onoptions,
    onlibrary,
  }: {
    project: ProjectInfo;
    /** The selected step: `s:<snapshot>` or `p:<plan>`. "" is the newest snapshot. */
    step?: string;
    onopen: (loc: Loc) => void;
    oncompare: (show: string, against: string) => void;
    /** Edit a model on the Diagrams page. "Save" writes the plan `plan.name`,
     *  or a new plan that starts from the snapshot `plan.base`. */
    onEdit: (ref: string, plan: { name: string; base: string }) => void;
    onoptions: (section: string) => void;
    onlibrary: (section: string) => void;
  } = $props();

  const info = $derived(assets.timeline);
  let log = $state<HistoryEntry[]>([]);
  let error = $state("");
  let notice = $state("");
  let busy = $state(false);
  let menu: ContextMenu | undefined = $state();
  // The plan that the lock card asks about.
  let lockAsk = $state("");
  let lockHook = $state(true);
  // The snapshot that the roll-back card asks about.
  let rollbackAsk = $state("");
  let rollbackReference = $state(false);
  // The restart card.
  let restartAsk = $state(false);
  let restartPlans = $state(true);
  let restartLog = $state(false);

  const layout = $derived(layoutTimeline(info?.snapshots ?? [], info?.plans ?? []));
  const newest = $derived(layout.line.at(-1));
  const branch = $derived(step.startsWith("p:") ? layout.branches.find((b) => `p:${b.plan.name}` === step) : undefined);
  const snapshot = $derived(branch ? undefined : (layout.line.find((s) => `s:${s.id}` === step) ?? newest));
  const active = $derived(branch ? `p:${branch.plan.name}` : snapshot ? `s:${snapshot.id}` : "");
  const lockedPlan = $derived(info?.plans.find((p) => p.locked));
  const due = $derived(!!info && (info.new_commit || info.new_rules));

  $effect(() => {
    const id = project.id;
    void wizards.done; // a wizard set a goal or took a snapshot
    api.history(id).then((l) => project.id === id && (log = l)).catch(() => {});
  });

  function select(id: string) {
    step = id;
    error = notice = lockAsk = rollbackAsk = "";
  }

  // One change: the new timeline shows at once, then the lists of every page follow.
  async function apply(task: () => Promise<TimelineInfo>, done = ""): Promise<boolean> {
    busy = true;
    error = notice = "";
    try {
      assets.timeline = await task();
      notice = done;
      projectChanged(); // App reads the lists again
      return true;
    } catch (e) {
      error = (e as Error).message;
      return false;
    } finally {
      busy = false;
    }
  }

  // ---------- move along the main line ----------

  // From a plan, back goes to the snapshot that it starts from.
  const position = $derived(snapshot ? layout.line.indexOf(snapshot) : (branch?.from ?? -1));
  const prev = $derived(branch ? branch.from : position - 1);
  const next = $derived(position + 1);
  function goTo(i: number) {
    if (i >= 0 && i < layout.line.length) select(`s:${layout.line[i].id}`);
  }
  function onGraphKey(e: KeyboardEvent) {
    const to = { ArrowLeft: prev, ArrowRight: next }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    goTo(to);
  }

  // ---------- the actions of a step ----------

  const short = (iso: string) => iso.replace("T", " ").slice(0, 16);
  const before = (s: SnapshotInfo) => layout.line[layout.line.indexOf(s) - 1];
  const planRef = (p: TimelinePlan) => ({ ref: p.ref, label: p.label });

  interface Comparison {
    label: string;
    show: string;
    against: string;
  }
  function comparisons(s: SnapshotInfo | undefined, b: PlanBranch | undefined): Comparison[] {
    if (b)
      return [
        ...(b.baseId ? [{ label: "What the plan changes", show: b.plan.ref, against: `snapshot:${b.baseId}` }] : []),
        { label: "What the code must still build", show: b.plan.ref, against: "code" },
      ];
    if (!s) return [];
    const old = before(s);
    return [
      ...(old ? [{ label: "The change since the snapshot before", show: `snapshot:${s.id}`, against: `snapshot:${old.id}` }] : []),
      { label: "The change in the code since then", show: "code", against: `snapshot:${s.id}` },
    ];
  }
  const compares = $derived(comparisons(snapshot, branch));

  function nodeMenu(e: MouseEvent, id: string) {
    e.preventDefault();
    select(id);
    const s = layout.line.find((x) => `s:${x.id}` === id);
    const b = layout.branches.find((x) => `p:${x.plan.name}` === id);
    const entries: MenuEntry[] = [
      { label: "Open the diagrams", action: () => onopen({ ref: s ? `snapshot:${s.id}` : b!.plan.ref, kind: "class", target: "" }) },
      ...comparisons(s, b).map((c) => ({ label: `Compare: ${c.label[0].toLowerCase()}${c.label.slice(1)}`, action: () => oncompare(c.show, c.against) })),
      null,
    ];
    if (s) {
      const first = layout.line[0]?.id === s.id;
      entries.push(
        { label: "New plan from here…", action: () => onEdit(`snapshot:${s.id}`, { name: "", base: s.id }) },
        s.epoch
          ? { label: "Show the snapshots before this one", action: () => setEpoch("") }
          : { label: "Start the timeline here", action: () => setEpoch(s.id), disabled: first, hint: first ? "This is the oldest snapshot already" : "The older snapshots stay in the Library" },
        { label: "Go back to here…", action: () => askRollback(s), disabled: s === newest, hint: s === newest ? "This is the newest snapshot" : "The later snapshots go" },
        null,
        { label: "Rename…", action: () => askRename(snapshotTarget(s)) },
        { label: "Delete…", action: () => askRemove([snapshotTarget(s)]) },
      );
      return void menu?.open(e, s.name, entries);
    }
    if (!b) return;
    const hint = lockHint();
    entries.push(
      b.plan.locked
        ? { label: "Unlock the plan", action: () => unlock(b.plan) }
        : { label: "Lock the plan…", action: () => askLock(b.plan), disabled: !!hint || !!b.plan.error, hint: hint || b.plan.error || "The coding agent must then build the plan" },
      { label: "Revise the plan…", action: () => editPlan(b.plan), disabled: !!b.plan.error, hint: b.plan.error || "A save adds a revision below the plan" },
      null,
      { label: "Rename…", action: () => askRename(planRef(b.plan)), disabled: !!b.plan.error },
      { label: "Delete…", action: () => askRemove([planRef(b.plan)]) },
    );
    void menu?.open(e, b.plan.label, entries);
  }

  function lockHint(): string {
    if (!info?.configured) return "A lock needs a .cdec/rules.yaml. Set the project up first.";
    if (!info.rules_editable) return "The rules are in .cdec/rules/: add the rule locked-plan by hand.";
    return "";
  }

  const setEpoch = (id: string) =>
    apply(() => api.setEpoch(project.id, id), id ? "The timeline starts at this snapshot. The older snapshots stay in the Library." : "");

  async function take() {
    const taken = await takeSnapshot(project.id);
    if (taken) select(`s:${taken.id}`);
  }

  function askLock(plan: TimelinePlan) {
    lockHook = true;
    lockAsk = plan.name;
  }
  async function lock(plan: TimelinePlan) {
    lockAsk = "";
    const done = `Locked: ${plan.label}. The check fails until the code matches the plan.`;
    if (!(await apply(() => api.lockPlan(project.id, plan.name, lockHook), done))) return;
    // A waiting plan moves to `reviewed/` and gets a new name.
    if (lockedPlan) step = `p:${lockedPlan.name}`;
  }
  const unlock = (plan: TimelinePlan) =>
    apply(
      () => api.unlockPlan(project.id, plan.name),
      `Unlocked: ${plan.label}. The plan is still the goal. The agent hook still runs every rule.`,
    );
  const changePlan = (plan: TimelinePlan, change: { base?: string; merged?: string }) =>
    apply(() => api.changePlan(project.id, plan.name, change));
  const editPlan = (plan: TimelinePlan) => onEdit(plan.ref, { name: plan.name, base: plan.base });

  function askRollback(s: SnapshotInfo) {
    rollbackReference = false;
    rollbackAsk = s.id;
  }
  // The snapshots after the one that the roll-back card asks about.
  const later = $derived(
    rollbackAsk ? layout.line.slice(layout.line.findIndex((s) => s.id === rollbackAsk) + 1) : [],
  );
  function rollback(s: SnapshotInfo) {
    rollbackAsk = "";
    void apply(
      () => api.rollback(project.id, s.id, rollbackReference),
      `The timeline goes back to “${s.name}”.${rollbackReference ? " It is the reference now." : ""}`,
    );
  }
  function restart() {
    restartAsk = false;
    step = "";
    void apply(
      () => api.restartTimeline(project.id, { plans: restartPlans, log: restartLog }),
      "The timeline starts again at the code of today.",
    );
  }
</script>

<div class="jy timeline">
  <div class="row head">
    <h2>Timeline</h2>
    <span class="muted">{count(layout.line.length, "snapshot")} · {count(layout.branches.length, "plan")}</span>
    <span class="grow"></span>
    {#if layout.line.length > 1}
      <button onclick={() => goTo(prev)} disabled={prev < 0} title="The snapshot before (←)">◀ Previous</button>
      <button onclick={() => goTo(next)} disabled={next >= layout.line.length} title="The snapshot after (→)">Next ▶</button>
    {/if}
    <button class="primary" onclick={take} disabled={shot.busy} title="Keep the model of the code, the rules and the locks of this moment"
      >{shot.busy ? "Taking…" : "Take a snapshot"}</button
    >
  </div>

  {#if due && newest && info}
    <div class="notice">
      <span class="grow">
        {info.new_commit ? `git has a new commit (${info.head.slice(0, 7)})` : "The rules or the locks changed"} after the newest snapshot, “{newest.name}”.
      </span>
      <button onclick={() => newest && oncompare("code", `snapshot:${newest.id}`)}>Show the change</button>
    </div>
  {/if}
  {#if layout.hidden > 0}
    <p class="muted">
      {count(layout.hidden, "older snapshot")} before the start of the timeline.
      <button class="link" onclick={() => setEpoch("")}>Show them here</button> or
      <button class="link" onclick={() => onlibrary("snapshots")}>see them in the Library</button>.
    </p>
  {/if}

  <section class="card">
    {#if info && layout.line.length === 0 && layout.branches.length === 0}
      <p class="muted">
        No snapshot and no plan yet. A snapshot is the model of the code at one moment. Take one to start the timeline.
      </p>
    {:else if info}
      <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
      <div
        class="graph"
        role="group"
        aria-label="The snapshots of the project, oldest first, and the plans below them. The arrow keys move along the line. Right-click a step for its actions."
        tabindex="-1"
        onkeydown={onGraphKey}
      >
        <TimelineCanvas {layout} {active} newCommit={info.new_commit} fresh={shot.created ? (shot.taken?.id ?? "") : ""} onselect={select} onmenu={nodeMenu} />
      </div>
    {:else}
      <p class="muted">{assets.ready ? "The timeline cannot load." : "Loading…"}</p>
    {/if}
  </section>

  {#if error}<p class="error" role="alert">{error}</p>{/if}
  {#if notice}<p class="ok" role="status">{notice}</p>{/if}
  {#if restartAsk && info}
    <div class="card ask-card" role="dialog" aria-label="Restart the timeline">
      <h3>Restart the timeline</h3>
      <ol>
        <li>
          This deletes every snapshot in <code>.cdec/snapshots/</code> ({count(info.snapshots.length, "snapshot")}),
          also the snapshots before the start.
        </li>
        <li>A snapshot of the code of today starts the new timeline.</li>
        <li>
          <label class="row">
            <input type="checkbox" bind:checked={restartPlans} />
            <span>
              Also delete every plan in <code>.cdec/proposals/</code> ({count(info.plans.length, "plan")}){lockedPlan
                ? ". The lock of the locked plan goes too"
                : ""}.
            </span>
          </label>
        </li>
        <li>
          <label class="row">
            <input type="checkbox" bind:checked={restartLog} />
            <span>Also clear the decision log (<code>.cdec/history/</code>, {count(log.length, "entry", "entries")}).</span>
          </label>
        </li>
      </ol>
      <p class="muted">The reference, the rules and the accepted issues stay. Git keeps the files of each commit.</p>
      <div class="row">
        <button class="primary" onclick={restart} disabled={busy}>Restart the timeline</button>
        <button onclick={() => (restartAsk = false)}>Cancel</button>
      </div>
    </div>
  {/if}
  {#if branch || snapshot}
  <section class="card details">
    {#if branch}
      {@const plan = branch.plan}
      <div class="row">
        <Icon name="proposal" />
        <h2>{plan.label}</h2>
        <span class="badge" class:bad={branch.state === "locked"} class:good={branch.state === "merged"}>{STATE_LABEL[branch.state]}</span>
        <span class="grow"></span>
        <button onclick={() => askRename(planRef(plan))} disabled={!!plan.error}><Icon name="pencil" size={14} /> Rename</button>
        <button onclick={() => askRemove([planRef(plan)])}><Icon name="trash" size={14} /> Delete</button>
      </div>
      <p class="muted">
        Plan · proposed {short(plan.created)} UTC{plan.pending ? " · waits for a review" : ""}{plan.decision ? ` · ${plan.decision}` : ""}
      </p>
      {@render views(plan.ref)}
      <h3>Plan</h3>
      <div class="row">
        {#if plan.locked}
          <button onclick={() => unlock(plan)} disabled={busy}>Unlock the plan</button>
        {:else}
          <button
            onclick={() => askLock(plan)}
            disabled={busy || !!lockHint() || !!plan.error}
            title={lockHint() || plan.error || "The coding agent must then build the plan"}>Lock the plan…</button
          >
        {/if}
        <button onclick={() => editPlan(plan)} disabled={!!plan.error} title="A save adds a revision below the plan">Revise the plan…</button>
      </div>
      {#if plan.detail}<p class="note">{plan.detail}</p>{/if}
      {#if plan.error}<p class="error">{plan.error}</p>{/if}
      <label class="field">
        <span class="muted">Starts from</span>
        <select value={plan.base} disabled={busy} onchange={(e) => changePlan(plan, { base: e.currentTarget.value })}>
          <option value="">the newest snapshot before the plan</option>
          {#each layout.line as s (s.id)}<option value={s.id}>{s.name} ({short(s.created).slice(0, 10)})</option>{/each}
        </select>
      </label>
      <label class="field">
        <span class="muted">Reached in</span>
        <select
          value={branch.to !== null ? plan.merged : ""}
          disabled={busy}
          onchange={(e) => changePlan(plan, { merged: e.currentTarget.value })}
        >
          <option value="">not yet</option>
          {#each layout.line.slice(branch.from + 1) as s (s.id)}<option value={s.id}
              >{s.name} ({short(s.created).slice(0, 10)})</option
            >{/each}
        </select>
      </label>

      {#if lockAsk === plan.name}
        <div class="card ask-card" role="dialog" aria-label="Lock the plan">
          <h3>Lock the plan "{plan.label}"</h3>
          <ol>
            <li>The plan becomes the goal (<code>.cdec/reference.xmi</code>).{plan.pending ? " Its review ends: it is accepted." : ""}</li>
            <li>
              The rule <code>locked-plan</code> goes into <code>.cdec/rules.yaml</code>.
              <code>cdec check</code> then fails until the code has every class and member of the
              plan, and no class that the plan does not have.
            </li>
            <li>
              <label class="row">
                <input type="checkbox" bind:checked={lockHook} />
                <span>
                  Put the agent hook in <code>{info?.hook_file}</code>{info?.hook ? " (it is on already)" : ""}. The coding
                  agent then runs <code>cdec check</code> before it ends a turn, and continues while it fails.
                </span>
              </label>
            </li>
          </ol>
          {#if lockedPlan && lockedPlan.name !== plan.name}
            <p class="warn">This unlocks the plan "{lockedPlan.label}". One plan is locked at a time.</p>
          {/if}
          <p class="muted">When a new snapshot matches the plan, the plan ends there and its lock goes.</p>
          <div class="row">
            <button class="primary" onclick={() => lock(plan)} disabled={busy}>Lock the plan</button>
            <button onclick={() => (lockAsk = "")}>Cancel</button>
          </div>
        </div>
      {/if}
    {:else if snapshot}
      <div class="row">
        <Icon name="camera" />
        <h2>{snapshot.name}</h2>
        {#if snapshot.epoch}<span class="badge">The start</span>{/if}
        {#if snapshot === newest && !info?.new_commit}<span class="badge good">The newest</span>{/if}
        <span class="grow"></span>
        <button onclick={() => askRename(snapshotTarget(snapshot))}><Icon name="pencil" size={14} /> Rename</button>
        <button onclick={() => askRemove([snapshotTarget(snapshot)])}><Icon name="trash" size={14} /> Delete</button>
      </div>
      <p class="muted">
        Snapshot · {short(snapshot.created)} UTC{snapshot.author ? ` · ${snapshot.author}` : ""}{snapshot.branch ? ` · ${snapshot.branch}` : ""}{snapshot.commit
          ? ` @ ${snapshot.commit.slice(0, 7)}${snapshot.dirty ? "+" : ""}`
          : ""} · {count(snapshot.classes, "class", "classes")}
      </p>
      {#if snapshot.outdated}<p class="warn">{snapshot.outdated}</p>{/if}
      {@render views(`snapshot:${snapshot.id}`)}
      <h3>Next steps</h3>
      <div class="row">
        <button onclick={() => onEdit(`snapshot:${snapshot.id}`, { name: "", base: snapshot.id })}>New plan from here…</button>
        {#if snapshot !== newest}
          <button onclick={() => askRollback(snapshot)} disabled={busy}>Go back to here…</button>
        {:else if info?.configured}
          <button onclick={() => openWizard({ kind: "accept-code" })}>Accept the code as the reference…</button>
        {/if}
      </div>
      {#if snapshot.rules}
        {@const column = layout.line.indexOf(snapshot)}
        <ul class="governance">
          {#each ["rules", "locks"] as const as lane (lane)}
            {@const mark = layout.marks.find((m) => m.lane === lane && m.column === column)}
            <li>
              <strong>{lane === "rules" ? "Rules" : "Locks"}</strong>
              {lane === "rules"
                ? `${snapshot.rules.filter((r) => r.severity !== "off").length} on`
                : count(Object.keys(snapshot.locks ?? {}).length, "lock")}.
              {#if !mark || (mark.first && mark.change.added.length + mark.change.removed.length + mark.change.changed.length === 0)}
                <span class="muted">{mark ? "" : "No change since the snapshot before."}</span>
              {:else}
                {#if mark.change.added.length}<span class="good">Added: {mark.change.added.join(", ")}.</span>{/if}
                {#if mark.change.removed.length}<span class="bad">Removed: {mark.change.removed.join(", ")}.</span>{/if}
                {#if mark.change.changed.length}
                  <span>{lane === "rules" ? "Changed" : "Approved again"}: {mark.change.changed.join(", ")}.</span>
                {/if}
              {/if}
            </li>
          {/each}
        </ul>
      {/if}
      {#if snapshot === newest && lockedPlan}
        <p>
          <span class="badge bad">Locked plan</span> <strong>{lockedPlan.label}</strong>:
          <code>cdec check</code> fails until the code matches it. When a new snapshot matches it,
          the plan ends there.
        </p>
      {/if}
      {#if rollbackAsk === snapshot.id}
        {@const target = snapshot}
        <div class="card ask-card" role="dialog" aria-label="Go back to the snapshot">
          <h3>Go back to "{target.name}"</h3>
          <ol>
            <li>
              This deletes {count(later.length, "later snapshot")}:
              {later.map((s) => s.name).join(", ")}.
            </li>
            <li>A plan that starts or ends in one of them goes back to the line as it is then.</li>
            <li>
              <label class="row">
                <input type="checkbox" bind:checked={rollbackReference} />
                <span>Also make this snapshot the reference. <code>cdec check</code> then compares the code with it.</span>
              </label>
            </li>
          </ol>
          <p class="muted">
            cdec does not change the code. Roll the code back with git. A snapshot of an older state is also a
            new step: "Take a snapshot" after the roll-back shows the return on the line.
          </p>
          <div class="row">
            <button class="primary" onclick={() => rollback(target)} disabled={busy}>Go back</button>
            <button onclick={() => (rollbackAsk = "")}>Cancel</button>
          </div>
        </div>
      {/if}
    {/if}
  </section>
  {/if}

  <div class="row foot">
    {#if log.length > 0}<button class="link" onclick={() => onlibrary("decisions")}>Decision log ({log.length})</button>{/if}
    <button class="link" onclick={() => onoptions("automation")}>Agent hook: {info?.hook ? "on" : "off"}</button>
    <span class="grow"></span>
    <button
      onclick={() => ((restartPlans = true), (restartLog = false), (restartAsk = !restartAsk))}
      disabled={busy || !info}
      title="Clear the timeline and start it again at the code of today">Restart the timeline…</button
    >
  </div>
</div>

{#snippet views(ref: string)}
  <h3>Its diagrams</h3>
  <ModelDiagrams {ref} {onopen} />
  <h3>Compare</h3>
  <div class="row">
    {#each compares as c (c.label)}<button onclick={() => oncompare(c.show, c.against)}>{c.label}</button>{/each}
  </div>
{/snippet}

<ContextMenu bind:this={menu} />

<style>
  .timeline {
    max-width: 72rem;
    margin: 0 auto;
    padding: 1.25rem;
    display: flex;
    flex-direction: column;
    gap: 0.75rem;
  }
  .grow {
    flex: 1;
  }
  .graph {
    overflow: auto;
    max-height: 45vh;
  }
  .details {
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
  }
  .details h2 {
    margin: 0;
  }
  .details h3 {
    margin-top: 0.4rem;
    font-size: 0.8rem;
    color: var(--muted);
  }
  .field {
    display: flex;
    align-items: center;
    gap: 0.5rem;
  }
  .field span {
    min-width: 6rem;
  }
  .governance {
    margin: 0;
    padding: 0;
    list-style: none;
  }
  .governance .good {
    color: #15803d;
  }
  .governance .bad {
    color: #b91c1c;
  }
  .note {
    white-space: pre-line;
  }
  .ask-card {
    border-color: var(--accent);
  }
  .ask-card ol {
    margin: 0.4rem 0;
    padding-left: 1.2rem;
  }
  .ask-card label {
    align-items: flex-start;
    flex-wrap: nowrap;
  }
  .warn {
    color: #b45309;
  }
</style>
