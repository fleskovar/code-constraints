<script lang="ts">
  // The Timeline, as a drawer at the bottom of the Diagrams page. The bar is
  // always there: it steps along the snapshots (◀ ▶) while the diagram keeps
  // the page. Open, the drawer shows the whole timeline on a SvelteFlow
  // canvas (`TimelineCanvas`) and the details and actions of the step.
  //
  // The drawer has no canvas of the model: a step shows on the diagram of the
  // page (`onShow` sets the two models of the page). The selection of the
  // drawer is the model that the page shows, so the model bar and the drawer
  // always agree.
  //
  // The main line is the snapshot collection, oldest first, from the epoch.
  // The newest snapshot is the code of today. A plan hangs below the snapshot
  // that it starts from, each revision one row below it. A right click on a
  // step opens its actions: epoch, plan, roll-back, rename, delete, lock.
  import "./journey.css";
  import {
    api,
    type HistoryEntry,
    type ProjectInfo,
    type SnapshotInfo,
    type TimelineInfo,
    type TimelinePlan,
  } from "../../lib/api";
  import { assets, refreshAssets } from "../../lib/state/assets.svelte";
  import { layoutTimeline, STATE_LABEL, type PlanBranch } from "../../lib/timeline";
  import AgentHookSwitch from "./AgentHookSwitch.svelte";
  import ContextMenu, { type MenuEntry } from "./ContextMenu.svelte";
  import Icon from "./Icon.svelte";
  import { count } from "./text";
  import TimelineCanvas from "./TimelineCanvas.svelte";
  import { openWizard, wizards } from "./wizards.svelte";

  let {
    project,
    shown,
    against,
    open = $bindable(false),
    start = "",
    onstarted,
    onSetUp,
    onShow,
    onEdit,
  }: {
    project: ProjectInfo;
    /** The two models of the page, as model references. */
    shown: string;
    against: string;
    /** The drawer shows the timeline. Closed, only the bar shows. */
    open?: boolean;
    /** A step to select once: `s:<snapshot>` or `p:<plan>`. "" selects nothing. */
    start?: string;
    onstarted?: () => void;
    onSetUp: () => void;
    /** Show two models on the page: `show` is the new side. */
    onShow: (show: string, against: string) => void;
    /** Edit a model on the page. "Save" writes the plan `plan.name`,
     *  or a new plan that starts from the snapshot `plan.base`. */
    onEdit: (ref: string, plan: { name: string; base: string }) => void;
  } = $props();

  type Selection = { kind: "snapshot"; id: string } | { kind: "plan"; name: string };
  // What the colours of the diagram compare the step with.
  type Compare = "change" | "code" | "goal" | "none";

  let info = $state<TimelineInfo | null>(null);
  // The decision log: `.cdec/history/`, newest first. Read only.
  let log = $state<HistoryEntry[]>([]);
  // The comparison that the user chose last: the next step uses it too.
  let lastCompare = $state<Compare>("change");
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

  // The step of the page models: the shown model, or the model that the code
  // is compared with. The plain code is the newest snapshot: the code of today.
  const fromRef = (ref: string): Selection | null =>
    ref.startsWith("snapshot:")
      ? { kind: "snapshot", id: ref.slice(9) }
      : ref.startsWith("proposal:")
        ? { kind: "plan", name: ref.slice(9) }
        : null;
  const selection = $derived(fromRef(shown) ?? fromRef(against));
  const branch = $derived(
    selection?.kind === "plan" ? layout.branches.find((b) => b.plan.name === (selection as { name: string }).name) : undefined,
  );
  const snapshot = $derived(
    branch
      ? undefined
      : ((selection?.kind === "snapshot" ? layout.line.find((s) => s.id === (selection as { id: string }).id) : undefined) ??
          newest),
  );
  const lockedPlan = $derived(info?.plans.find((p) => p.locked));
  // The reference is ahead of the code (a goal) or behind it (a snapshot).
  const goalOpen = $derived(assets.items.find((m) => m.ref === "reference")?.role === "target");
  const hasReference = $derived(assets.items.some((m) => m.ref === "reference"));

  async function load() {
    try {
      info = await api.timeline(project.id);
      log = (await api.history(project.id)).reverse();
      error = "";
    } catch (e) {
      error = (e as Error).message;
    }
  }
  $effect(() => {
    void project.id;
    void wizards.done; // a wizard set a goal or took a snapshot
    void load();
  });

  // A change in the drawer: show the new timeline, and refresh the lists of models.
  async function apply(task: () => Promise<TimelineInfo | void>, done = "") {
    busy = true;
    error = "";
    notice = "";
    try {
      const next = await task();
      if (next) info = next;
      // Also the decision log: a lock, a roll-back and a restart record in it.
      await load();
      notice = done;
      refreshAssets(project.id).catch(() => {});
    } catch (e) {
      error = (e as Error).message;
    } finally {
      busy = false;
    }
  }

  // ---------- the models of a step ----------

  // The comparisons that a step has, with their labels.
  function compareLabels(s: SnapshotInfo | undefined, b: PlanBranch | undefined): Partial<Record<Compare, string>> {
    if (b)
      return {
        change: "what the plan changes from its start",
        code: "what the code must still build",
        none: "nothing: the plan only",
      };
    return {
      change: "the change since the snapshot before",
      code: "the change in the code since this snapshot",
      // The newest snapshot is the code of today: it also compares with the reference.
      ...(s && s === newest && hasReference
        ? { goal: goalOpen ? "what is left to reach the goal" : "the change since the reference" }
        : {}),
      none: "nothing: the model only",
    };
  }

  // [show, against] of a step for one comparison. Green is in `show` only.
  function pairFor(s: SnapshotInfo | undefined, b: PlanBranch | undefined, c: Compare): [string, string] {
    if (b) {
      if (c === "code") return [b.plan.ref, "code"];
      if (c === "none") return [b.plan.ref, ""];
      return [b.plan.ref, b.baseId ? `snapshot:${b.baseId}` : ""];
    }
    if (!s) return ["code", ""];
    const ref = `snapshot:${s.id}`;
    const before = layout.line[layout.line.indexOf(s) - 1];
    if (c === "code") return ["code", ref];
    if (c === "goal") return goalOpen ? ["reference", "code"] : ["code", "reference"];
    if (c === "none") return [ref, ""];
    return [ref, before ? `snapshot:${before.id}` : ""];
  }

  const labels = $derived(compareLabels(snapshot, branch));
  // The comparison that the page shows now, if it is one of the step. "" when
  // the model bar chose another pair.
  const compareNow = $derived(
    (Object.keys(labels) as Compare[]).find((c) => {
      const [s, a] = pairFor(snapshot, branch, c);
      return s === shown && a === against;
    }) ?? "",
  );

  // Show a step on the page, with the comparison that the user chose last.
  function select(id: string, compare: Compare = lastCompare) {
    const s = id.startsWith("s:") ? layout.line.find((x) => x.id === id.slice(2)) : undefined;
    const b = id.startsWith("p:") ? layout.branches.find((x) => x.plan.name === id.slice(2)) : undefined;
    if (!s && !b) return;
    const c = compare in compareLabels(s, b) ? compare : "change";
    onShow(...pairFor(s, b, c));
  }

  function setCompare(c: Compare) {
    lastCompare = c;
    onShow(...pairFor(snapshot, branch, c));
  }

  // A step to select from another page (the Project page).
  $effect(() => {
    if (!start || !info) return;
    select(start);
    onstarted?.();
  });

  // ---------- move along the main line ----------

  // The steps are the snapshots of the line. From a plan, ◀ goes to the
  // snapshot that it starts from and ▶ to the snapshot after that one.
  const position = $derived(snapshot ? layout.line.indexOf(snapshot) : (branch?.from ?? -1));
  const prev = $derived(branch ? branch.from : position - 1);
  const next = $derived(position + 1);
  function goTo(step: number) {
    if (step >= 0 && step < layout.line.length) select(`s:${layout.line[step].id}`);
  }

  function onGraphKey(e: KeyboardEvent) {
    const to = { ArrowLeft: prev, ArrowRight: next }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    goTo(to);
  }
  // The id of the selected step on the canvas.
  const active = $derived(branch ? `p:${branch.plan.name}` : snapshot ? `s:${snapshot.id}` : "");
  const stepName = $derived(branch ? branch.plan.label : (snapshot?.name ?? ""));

  function nodeMenu(e: MouseEvent, id: string) {
    e.preventDefault();
    const s = id.startsWith("s:") ? layout.line.find((x) => x.id === id.slice(2)) : undefined;
    if (s) return snapshotMenu(e, s);
    const b = layout.branches.find((x) => x.plan.name === id.slice(2));
    if (b) planMenu(e, b);
  }

  // ---------- the menus ----------

  const short = (iso: string) => iso.replace("T", " ").slice(0, 16);

  function snapshotMenu(e: MouseEvent, s: SnapshotInfo) {
    select(`s:${s.id}`);
    const first = layout.line[0]?.id === s.id;
    const entries: MenuEntry[] = [
      s.epoch
        ? { label: "Show the snapshots before this one", action: () => setEpoch(""), disabled: layout.hidden === 0 && !s.epoch }
        : {
            label: "Start the timeline here",
            action: () => setEpoch(s.id),
            disabled: first && layout.hidden === 0,
            hint: first && layout.hidden === 0 ? "This is the oldest snapshot already" : "The older snapshots stay in the collection",
          },
      {
        label: "Go back to this snapshot…",
        action: () => askRollback(s),
        disabled: layout.line.at(-1)?.id === s.id,
        hint: layout.line.at(-1)?.id === s.id ? "This is the newest snapshot" : "The later snapshots go",
      },
      null,
      { label: "New plan from this snapshot", action: () => onEdit(`snapshot:${s.id}`, { name: "", base: s.id }) },
      { label: "Compare with the code of today", action: () => select(`s:${s.id}`, "code") },
      null,
      { label: "Rename…", action: () => rename(s) },
      { label: "Delete the snapshot…", action: () => remove(s) },
    ];
    void menu?.open(e, s.name, entries);
  }

  function lockHint(): string {
    if (!info?.configured) return "A lock needs a .cdec/rules.yaml. Set the project up first.";
    if (!info.rules_editable) return "The rules are in .cdec/rules/: add the rule locked-plan by hand.";
    return "";
  }

  function planMenu(e: MouseEvent, b: PlanBranch) {
    select(`p:${b.plan.name}`);
    const hint = lockHint();
    const entries: MenuEntry[] = [
      b.plan.locked
        ? { label: "Unlock the plan", action: () => unlock(b.plan) }
        : {
            label: "Lock the plan…",
            action: () => askLock(b.plan),
            disabled: !!hint || !!b.plan.error,
            hint: hint || b.plan.error || "The coding agent must then build the plan",
          },
      null,
      { label: "Revise the plan", action: () => editPlan(b.plan), disabled: !!b.plan.error, hint: b.plan.error || "A save adds a revision below the plan" },
      { label: "Compare with the code of today", action: () => select(`p:${b.plan.name}`, "code") },
      null,
      { label: "Rename…", action: () => renamePlan(b.plan), disabled: !!b.plan.error },
      { label: "Delete the plan…", action: () => removePlan(b.plan) },
    ];
    void menu?.open(e, b.plan.label, entries);
  }

  // ---------- the actions ----------

  const setEpoch = (id: string) =>
    apply(
      () => api.setEpoch(project.id, id),
      id ? "The timeline starts at this snapshot. The older snapshots stay in the collection." : "",
    );

  function rename(s: SnapshotInfo) {
    const name = window.prompt("The new name of the snapshot", s.name)?.trim();
    if (name && name !== s.name) void apply(async () => void (await api.renameSnapshot(project.id, s.id, name)));
  }

  function remove(s: SnapshotInfo) {
    if (!window.confirm(`Delete the snapshot "${s.name}"? Its model goes too.`)) return;
    if (selection?.kind === "snapshot" && selection.id === s.id) onShow("code", "");
    void apply(async () => void (await api.deleteSnapshot(project.id, s.id)), `Deleted: ${s.name}`);
  }

  async function takeSnapshot() {
    let message = "";
    let taken = "";
    await apply(async () => {
      const result = await api.takeSnapshot(project.id);
      const next = await api.timeline(project.id);
      taken = result.snapshot.id;
      const plan = next.plans.find((p) => p.name === result.converged);
      message = !result.created
        ? `The code did not change since the snapshot "${result.snapshot.name}".`
        : result.converged
          ? `The code reached the plan "${plan?.label ?? result.converged}". The plan ends at this snapshot, and its lock is off.`
          : `Took the snapshot "${result.snapshot.name}".`;
      return next;
    });
    if (taken) select(`s:${taken}`);
    if (message) notice = message;
  }

  function askLock(plan: TimelinePlan) {
    lockHook = true;
    lockAsk = plan.name;
    open = true;
  }

  function lock(plan: TimelinePlan) {
    lockAsk = "";
    let moved = "";
    void apply(async () => {
      const next = await api.lockPlan(project.id, plan.name, lockHook);
      // A waiting plan moves to `reviewed/` and gets a new name.
      moved = next.plans.find((p) => p.locked)?.ref ?? "";
      return next;
    }, `Locked: ${plan.label}. The check fails until the code matches the plan.`).then(
      () => moved && onShow(moved, against),
    );
  }

  const unlock = (plan: TimelinePlan) =>
    apply(
      () => api.unlockPlan(project.id, plan.name),
      `Unlocked: ${plan.label}. The plan is still the goal. The agent hook still runs every rule.`,
    );

  const changePlan = (plan: TimelinePlan, change: { base?: string; merged?: string }) =>
    apply(() => api.changePlan(project.id, plan.name, change));

  const editPlan = (plan: TimelinePlan) => onEdit(plan.ref, { name: plan.name, base: plan.base });

  function renamePlan(plan: TimelinePlan) {
    const title = window.prompt("The new name of the plan", plan.label)?.trim();
    if (title && title !== plan.label) void apply(() => api.changePlan(project.id, plan.name, { title }));
  }

  function removePlan(plan: TimelinePlan) {
    const lockNote = plan.locked ? " Its lock goes too. The goal stays." : "";
    if (!window.confirm(`Delete the plan "${plan.label}"? Its model goes too.${lockNote}`)) return;
    if (branch?.plan.name === plan.name) onShow("code", "");
    void apply(() => api.deletePlan(project.id, plan.name), `Deleted: ${plan.label}`);
  }

  function askRollback(s: SnapshotInfo) {
    rollbackReference = false;
    rollbackAsk = s.id;
    open = true;
  }
  // The snapshots after the one that the roll-back card asks about.
  const later = $derived(
    rollbackAsk ? layout.line.slice(layout.line.findIndex((s) => s.id === rollbackAsk) + 1) : [],
  );

  function rollback(s: SnapshotInfo) {
    rollbackAsk = "";
    void apply(
      () => api.rollback(project.id, s.id, rollbackReference),
      `The timeline goes back to "${s.name}".${rollbackReference ? " It is the reference now." : ""}`,
    );
  }

  function restart() {
    restartAsk = false;
    onShow("code", "");
    void apply(
      () => api.restartTimeline(project.id, { plans: restartPlans, log: restartLog }),
      "The timeline starts again at the code of today.",
    );
  }

  const due = $derived(!!info && (info.new_commit || info.new_rules));
</script>

<section class="jy drawer" class:open aria-label="Timeline">
  <!-- The bar: always on the page. It steps along the line with the drawer closed. -->
  <div class="bar">
    <button
      class="handle"
      aria-expanded={open}
      title={open ? "Close the timeline" : "Open the timeline"}
      onclick={() => (open = !open)}
    >
      <span class="caret">{open ? "▾" : "▴"}</span>
      <strong>Timeline</strong>
      <span class="muted">{count(layout.line.length, "snapshot")} · {count(layout.branches.length, "plan")}</span>
    </button>
    {#if layout.line.length > 0}
      <span class="steps">
        <button onclick={() => goTo(prev)} disabled={prev < 0} aria-label="Previous snapshot" title="Previous snapshot (←)">◀</button>
        <span class="step-name" title={stepName}>
          {#if branch}<span class="kind">Plan</span>{/if}{stepName}
          <span class="muted">{branch ? "" : `${position + 1} / ${layout.line.length}`}</span>
        </span>
        <button onclick={() => goTo(next)} disabled={next >= layout.line.length} aria-label="Next snapshot" title="Next snapshot (→)">▶</button>
      </span>
    {/if}
    {#if due}
      <span class="due" title="The code or the rules changed after the newest snapshot">
        {info?.new_commit ? "new commit" : "rules changed"}
      </span>
    {/if}
    <span class="spacer"></span>
    {#if open}
      <button
        onclick={() => ((restartPlans = true), (restartLog = false), (restartAsk = !restartAsk))}
        disabled={busy || !info}
        title="Clear the timeline and start it again at the code of today"
      >Restart…</button>
    {/if}
    <button class="snap" class:due onclick={takeSnapshot} disabled={busy} title="Keep the model of the code, the rules and the locks of this moment">
      <Icon name="camera" size={15} />{busy ? "Taking…" : "Take a snapshot"}
    </button>
  </div>

  {#if open}
    <div class="body">
      <div class="left">
        {#if (info?.new_commit || info?.new_rules) && newest}
          <p class="warn">
            {info.new_commit ? `git has a new commit (${info.head.slice(0, 7)})` : "The rules or the locks changed"}
            after the snapshot "{newest.name}". Until you take a snapshot, "{newest.name}" stays the code of today.
            <button class="inline" onclick={() => newest && select(`s:${newest.id}`, "code")}>Show the change</button>
          </p>
        {/if}
        {#if layout.hidden > 0}
          <p class="muted">
            {count(layout.hidden, "older snapshot")} before the start of the timeline.
            <button class="inline" onclick={() => setEpoch("")}>Show them</button>
          </p>
        {/if}
        {#if info && layout.line.length === 0 && layout.branches.length === 0}
          <p class="muted">
            No snapshot and no plan yet. A snapshot is the model of the code at one moment. Take one to
            start the timeline.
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
            <TimelineCanvas {layout} {active} newCommit={info.new_commit} onselect={(id) => select(id)} onmenu={nodeMenu} />
          </div>
        {/if}
      </div>

      <div class="details">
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

        {#if branch}
          {@const plan = branch.plan}
          <div class="row">
            <h3>{plan.label}</h3>
            <span class="badge" class:bad={branch.state === "locked"} class:good={branch.state === "merged"}>
              {STATE_LABEL[branch.state]}
            </span>
          </div>
          <p class="muted meta">
            Plan · proposed {short(plan.created)} UTC{plan.pending ? " · waits for a review" : ""}{plan.decision
              ? ` · ${plan.decision}`
              : ""}
          </p>
          <div class="row actions">
            {#if plan.locked}
              <button onclick={() => unlock(plan)} disabled={busy}>Unlock the plan</button>
            {:else}
              <button
                class="primary"
                onclick={() => askLock(plan)}
                disabled={busy || !!lockHint() || !!plan.error}
                title={lockHint() || plan.error || "The coding agent must then build the plan"}>Lock the plan…</button
              >
            {/if}
            <button onclick={() => editPlan(plan)} disabled={!!plan.error} title="A save adds a revision below the plan">Revise the plan</button>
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
            <h3>{snapshot.name}</h3>
            {#if snapshot.epoch}<span class="badge">The start</span>{/if}
            {#if snapshot === newest && !info?.new_commit}<span class="badge good">The code of today</span>{/if}
          </div>
          <p class="muted meta">
            {short(snapshot.created)} UTC{snapshot.author ? ` · ${snapshot.author}` : ""}{snapshot.branch
              ? ` · ${snapshot.branch}`
              : ""}{snapshot.commit ? ` @ ${snapshot.commit.slice(0, 7)}${snapshot.dirty ? "+" : ""}` : ""} ·
            {count(snapshot.classes, "class", "classes")}
          </p>
          <div class="row actions">
            <button onclick={() => onEdit(`snapshot:${snapshot.id}`, { name: "", base: snapshot.id })}>New plan from here</button>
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

        {#if snapshot || branch}
          <label class="field">
            <span class="muted">The diagram shows</span>
            <select value={compareNow} onchange={(e) => setCompare(e.currentTarget.value as Compare)}>
              {#if !compareNow}<option value="" disabled>another comparison (the bar above)</option>{/if}
              {#each Object.entries(labels) as [value, label] (value)}
                <option {value}>{label}</option>
              {/each}
            </select>
          </label>
        {/if}

        <div class="foot">
          <AgentHookSwitch
            {project}
            hook={info?.hook ?? null}
            file={info?.hook_file}
            configured={info?.configured ?? true}
            onChange={(next) => (info = next)}
          />
          {#if !info?.configured && info}
            <button class="inline" onclick={onSetUp}>Set the project up</button>
          {/if}
          {#if log.length > 0}
            <details class="log">
              <summary class="muted">Decision log ({log.length})</summary>
              <ol>
                {#each log as entry (entry.id)}
                  <li>
                    <span class="muted">{short(entry.created)}</span>
                    <span class="badge">{entry.kind}</span>
                    <strong>{entry.title}</strong>
                    {#if entry.note}<span class="muted">— {entry.note}</span>{/if}
                  </li>
                {/each}
              </ol>
            </details>
          {/if}
        </div>
      </div>
    </div>
  {/if}
</section>

<ContextMenu bind:this={menu} />

<style>
  .drawer {
    flex: none;
    display: flex;
    flex-direction: column;
    background: var(--surface);
    border-top: 1px solid var(--border);
    box-shadow: 0 -4px 14px rgba(15, 23, 42, 0.08);
    z-index: 6;
  }
  .bar {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    padding: 0.3rem 0.75rem;
    min-height: 2.4rem;
    box-sizing: border-box;
  }
  .open .bar {
    border-bottom: 1px solid var(--border);
  }
  .jy .handle {
    display: inline-flex;
    align-items: center;
    gap: 0.45rem;
    border: none;
    background: transparent;
    padding: 0.2rem 0.4rem;
    font-size: 0.88rem;
  }
  .jy .handle:hover {
    background: var(--hover);
  }
  .caret {
    color: var(--muted);
    font-size: 0.8rem;
  }
  .steps {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    min-width: 0;
  }
  .jy .steps button {
    padding: 0.1rem 0.45rem;
  }
  .step-name {
    max-width: 22rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-size: 0.85rem;
  }
  .kind {
    font-size: 0.7rem;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: #2563eb;
    margin-right: 0.35rem;
  }
  .due {
    font-size: 0.72rem;
    padding: 0.05rem 0.45rem;
    border-radius: 999px;
    background: #fef3c7;
    color: #92400e;
  }
  .spacer {
    flex: 1;
  }
  .jy .snap {
    display: inline-flex;
    align-items: center;
    gap: 0.4rem;
    border: none;
    border-radius: 999px;
    padding: 0.3rem 0.8rem;
    background: linear-gradient(135deg, #a855f7, #7c3aed 55%, #db2777);
    color: #fff;
    font-weight: 600;
    box-shadow: 0 2px 8px rgba(124, 58, 237, 0.3);
  }
  .jy .snap:hover:not(:disabled) {
    filter: brightness(1.08);
  }
  .snap.due {
    animation: due 2s ease-in-out infinite;
  }
  @keyframes due {
    50% {
      box-shadow: 0 2px 8px rgba(124, 58, 237, 0.3), 0 0 0 6px rgba(168, 85, 247, 0);
    }
    0%,
    100% {
      box-shadow: 0 2px 8px rgba(124, 58, 237, 0.3), 0 0 0 0 rgba(168, 85, 247, 0.5);
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .snap.due {
      animation: none;
    }
  }
  .body {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 22rem;
    height: 38vh;
    min-height: 14rem;
  }
  .left {
    min-width: 0;
    overflow: auto;
    padding: 0.5rem 0.75rem;
  }
  .details {
    border-left: 1px solid var(--border);
    overflow: auto;
    padding: 0.5rem 0.75rem;
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
    font-size: 0.85rem;
  }
  .details h3 {
    margin: 0;
    font-size: 0.95rem;
  }
  .details p {
    margin: 0;
  }
  .meta {
    font-size: 0.78rem;
  }
  .actions {
    gap: 0.4rem;
    flex-wrap: wrap;
  }
  .field {
    display: flex;
    flex-direction: column;
    gap: 0.15rem;
  }
  .field span {
    font-size: 0.75rem;
  }
  .foot {
    margin-top: auto;
    padding-top: 0.5rem;
    border-top: 1px solid var(--border);
    display: flex;
    flex-direction: column;
    gap: 0.35rem;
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
  .log ol {
    margin: 0.3rem 0;
    padding-left: 1.2rem;
    max-height: 10rem;
    overflow: auto;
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
    margin: 0 0 0.4rem;
  }
  @media (max-width: 60rem) {
    .body {
      grid-template-columns: minmax(0, 1fr);
      height: 50vh;
    }
    .details {
      border-left: none;
      border-top: 1px solid var(--border);
    }
  }
</style>
