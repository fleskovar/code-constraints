<script lang="ts">
  import { onDestroy, onMount, untrack } from "svelte";
  import {
    api,
    type Change,
    type DiagramChange,
    type DiagramListing,
    type ProjectDraft,
    type WorkspaceView,
    type WorkspaceViewState,
    type XmiInfo,
  } from "../lib/api";
  import { snapshotWorkspaceState } from "../lib/views";
  import { diagramState, setSelected } from "../lib/state/diagram.svelte";
  import {
    editorGraph,
    editorState,
    loadFromJson,
    setBaseline,
    setMode,
    toggleCompare,
  } from "../lib/state/editor.svelte";
  import { openLayers } from "../lib/state/layers.svelte";
  import ClassDiagramFlow from "./diagram/ClassDiagramFlow.svelte";
  import PackageDiagramFlow from "./diagram/PackageDiagramFlow.svelte";
  import ActivityDiagramFlow from "./diagram/ActivityDiagramFlow.svelte";
  import SequenceDiagramFlow from "./diagram/SequenceDiagramFlow.svelte";
  import ClassListPanel from "./panel/ClassListPanel.svelte";
  import ClassDetailsPanel from "./panel/ClassDetailsPanel.svelte";
  import VisibilityPanel from "./panel/VisibilityPanel.svelte";
  import PackageListPanel from "./panel/PackageListPanel.svelte";
  import ActivityListPanel from "./panel/ActivityListPanel.svelte";
  import SequenceListPanel from "./panel/SequenceListPanel.svelte";
  import DiffWalkthrough from "./diff/DiffWalkthrough.svelte";
  import ActivityDiffWalkthrough from "./diff/ActivityDiffWalkthrough.svelte";
  import SequenceDiffWalkthrough from "./diff/SequenceDiffWalkthrough.svelte";
  import EditorCanvas from "./editor/EditorCanvas.svelte";
  import LayerDependenciesModal from "./panel/LayerDependenciesModal.svelte";
  import LayerClassesModal from "./panel/LayerClassesModal.svelte";
  import EdgeFocusModal from "./diagram/EdgeFocusModal.svelte";
  import TraitConflictModal from "./diagram/TraitConflictModal.svelte";
  import DiagramToolbar from "./DiagramToolbar.svelte";
  import ToolbarMenu from "./ToolbarMenu.svelte";
  import Modal from "./editor/Modal.svelte";
  import { projectChanged } from "./journey/wizards.svelte";

  // `view` is the workspace view on the canvas. Its state is on the canvas
  // already (App applies it before this mounts); this component saves it, and
  // keeps `view.state` current so a remount (Browse → Diff → Browse) starts on
  // the diagram the user left.
  // `startInEdit`: the guide sends the user here to draw a goal, so the
  // diagram opens as an editable copy.
  // `inTree`: the tree of the Diagrams page chooses the diagram (`pick`) and names the
  // model, so the viewer has no tabs and no line about the model. `onselected` tells
  // the tree which diagram the viewer opened.
  let {
    xmi,
    view = $bindable(null),
    startInEdit = false,
    inTree = false,
    classView,
    onselected,
  }: {
    xmi: XmiInfo;
    view?: WorkspaceView | null;
    startInEdit?: boolean;
    inTree?: boolean;
    /** The view of the class diagram that shows, and where the classes of the default
     *  view are. The layout keeps both. */
    classView?: { view: string; home?: Map<string, { x: number; y: number }> };
    onselected?: (diagram: { diagram: string; name?: string }) => void;
  } = $props();

  let busy = $state(false);
  let status = $state<{ kind: "ok" | "error"; msg: string } | null>(null);

  function report(kind: "ok" | "error", msg: string) {
    status = { kind, msg };
    if (kind === "ok") setTimeout(() => (status = null), 5000);
  }

  // Run one bar action: show the busy marker, report a thrown error.
  async function run(action: () => Promise<void>) {
    status = null;
    busy = true;
    try {
      await action();
    } catch (e) {
      report("error", (e as Error).message);
    } finally {
      busy = false;
    }
  }

  const editCurrent = () =>
    run(async () => {
      const res = await fetch(`/api/xmi/${xmi.id}/source`);
      if (!res.ok) throw new Error(`fetch source: ${res.status}`);
      // An edited diagram is a plan: the draft is a design that starts from
      // the model on the canvas, and records that model as its starting point.
      draftBase = listing?.summary ?? "";
      // A plan of the Timeline stays the same design: it keeps its name.
      const draft = await api.editFromXmi(await res.blob(), `${xmi.id}.xmi`, !editorState.plan?.name);
      // The model before the first edit: the goal dialog counts the changes.
      original = structuredClone(draft);
      loadFromJson(draft, `${xmi.id}.xmi`);
      setMode("edit");
      // Keep `visibleClassIds`: the editor graph uses the same stable ids, so
      // the view the user built carries over. Positions are re-laid out.
      diagramState.nodePositions = new Map();
    });

  function download(blob: Blob, name: string) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  const saveXmi = () =>
    run(async () => {
      const name = editorState.fileName || "diagram.xmi";
      download(await api.editToXmi(editorState.project, name), name);
      editorState.dirty = false;
    });

  function saveJson() {
    const name = (editorState.fileName || "diagram.xmi").replace(/\.xmi$/i, ".json");
    const body = JSON.stringify($state.snapshot(editorState.project), null, 2);
    download(new Blob([body], { type: "application/json" }), name);
    editorState.dirty = false;
  }

  // Save the draft as a plan of the Timeline: the plan that the Timeline
  // opened, or a new plan. A new plan needs a name.
  const savePlan = () =>
    run(async () => {
      const target = editorState.plan ?? { name: "", base: "" };
      const info = editorState.project.info;
      let title = info?.title ?? "";
      if (!target.name && !title) {
        title = window.prompt("The name of the plan", "")?.trim() ?? "";
        if (!title) return;
        if (info) info.title = title;
      }
      const model = $state.snapshot(editorState.project) as ProjectDraft;
      const saved = await api.savePlan(xmi.project_id, { name: target.name, title, base: target.base, model });
      editorState.plan = { name: saved.name, base: target.base };
      editorState.dirty = false;
      projectChanged(); // the Timeline and the list of models show the plan
      report("ok", target.name ? "Saved a revision of the plan. It is below the plan on the Timeline." : "Saved the plan. It is on the Timeline.");
    });

  // The next "Edit" reloads the model from the parse, so unsaved edits are
  // lost once the user leaves. Ask first.
  function leaveEditor() {
    if (editorState.mode !== "edit") return;
    if (
      editorState.dirty &&
      !confirm("You have unsaved edits. Leave edit mode and discard them?")
    )
      return;
    setMode("view");
    setBaseline(null);
    status = null;
  }

  // Load .cdec/reference.xmi as the diff baseline once, then toggle it.
  const toggleReferenceCompare = () =>
    run(async () => {
      if (editorState.baseline) toggleCompare();
      else setBaseline(await api.referenceModel(xmi.project_id));
    });

  onMount(() => {
    if (startInEdit && editorState.mode !== "edit") void editCurrent();
  });

  // View mode saves the parsed diagram; edit mode saves the draft. Either way
  // it overwrites the file the `reference-architecture` rule gates against,
  // and the project history records the model: an edited diagram is a goal
  // (the code must reach it), a parsed diagram is a checkpoint (the code as it
  // is). The dialog asks for the name and the reason.
  let recordForm = $state<{ title: string; note: string } | null>(null);
  let original: ProjectDraft | null = null;
  // What the edited diagram changes, for the review in the goal dialog.
  let planned = $state<{ added: number; removed: number; changed: number } | null>(null);

  function openRecordForm() {
    const info = editorState.mode === "edit" ? editorState.project.info : null;
    recordForm = { title: info?.title ?? "", note: info?.rationale ?? "" };
    planned = null;
    if (editorState.mode !== "edit" || !original) return;
    api
      .editDiffGraph(original, $state.snapshot(editorState.project) as ProjectDraft)
      .then((graph) => {
        const of = (status: string) => graph.nodes.filter((n) => n.status === status).length;
        planned = { added: of("added"), removed: of("removed"), changed: of("changed") };
      })
      .catch(() => {});
  }
  const recordKind = $derived<"goal" | "checkpoint">(
    editorState.mode === "edit" ? "goal" : "checkpoint",
  );

  function setAsReference() {
    const record = { kind: recordKind, title: recordForm?.title.trim() ?? "", note: recordForm?.note.trim() ?? "" };
    recordForm = null;
    // The design keeps the name and the reason, for a later Save .json too.
    const kept = editorState.mode === "edit" ? editorState.project.info : null;
    if (kept) {
      kept.title = record.title || kept.title;
      kept.rationale = record.note || kept.rationale;
    }
    void run(async () => {
      let blob: Blob;
      if (editorState.mode === "edit") {
        blob = await api.editToXmi(editorState.project, editorState.fileName);
      } else {
        const res = await fetch(`/api/xmi/${xmi.id}/source`);
        if (!res.ok) throw new Error(`fetch source: ${res.status}`);
        blob = await res.blob();
      }
      const saved = await api.setReference(xmi.project_id, blob, record);
      // The draft is in the reference file now, so it is not an unsaved edit.
      editorState.dirty = false;
      projectChanged(); // the list of models and the timeline have a new entry
      report("ok", `Saved as reference: ${saved.path}`);
    });
  }

  let listing = $state<DiagramListing | null>(null);
  // What the model on the canvas is. In edit mode: the draft design, and the
  // line of the model that it starts from.
  let aboutOpen = $state(false);
  let draftBase = $state("");
  const draftInfo = $derived(editorState.mode === "edit" ? (editorState.project.info ?? null) : null);
  const shownInfo = $derived(editorState.mode === "edit" ? draftInfo : (listing?.info ?? null));
  const aboutLine = $derived.by(() => {
    if (editorState.mode !== "edit") return listing?.summary ?? "";
    if (!draftInfo) return "";
    const name = draftInfo.title ? `"${draftInfo.title}"` : "Untitled design";
    return draftBase ? `${name}. Starts from: ${draftBase}` : name;
  });
  const notes = $derived(Object.entries(shownInfo?.notes ?? {}));
  let changes = $state<Change[]>([]);
  let activityChanges = $state<DiagramChange[]>([]);
  let sequenceChanges = $state<DiagramChange[]>([]);
  let selected = $state<{ diagram: string; name?: string } | null>(null);
  let error = $state("");

  type Picked = { diagram: string; name?: string };

  function inListing(l: DiagramListing, d: Picked): boolean {
    if (d.diagram === "class") return l.classes;
    if (d.diagram === "package") return l.packages;
    const names = d.diagram === "activity" ? l.activities : l.sequences;
    return d.name !== undefined && names.includes(d.name);
  }

  $effect(() => {
    // Stay on the diagram the user was on (a re-parse, a pushed proposal), or
    // start on the diagram of the view. The canvas state holds ids of one
    // diagram, so a jump back to the class diagram would show nothing.
    const wanted = untrack(() => selected ?? view?.state?.diagram ?? null);
    error = "";
    listing = null;
    changes = [];
    activityChanges = [];
    sequenceChanges = [];
    selected = null;
    setSelected(null);
    api
      .diagrams(xmi.id)
      .then((l) => {
        listing = l;
        const asked = diagramState.pendingDiagram;
        // Also when this model does not have it: it must not open on the next one.
        diagramState.pendingDiagram = null;
        if (asked && inListing(l, asked)) selected = asked;
        else if (wanted && inListing(l, wanted)) selected = wanted;
        else if (l.classes) selected = { diagram: "class" };
        else if (l.packages) selected = { diagram: "package" };
        else if (l.activities[0]) selected = { diagram: "activity", name: l.activities[0] };
        else if (l.sequences[0]) selected = { diagram: "sequence", name: l.sequences[0] };
        if (selected) onselected?.(selected);
      })
      .catch((e: Error) => (error = e.message));
    api.changes(xmi.id).then((c) => (changes = c)).catch(() => {});
    api.activityChanges(xmi.id).then((c) => (activityChanges = c)).catch(() => {});
    api.sequenceChanges(xmi.id).then((c) => (sequenceChanges = c)).catch(() => {});
  });

  export function pick(diagram: string, name?: string) {
    if (selected?.diagram === diagram && (selected.name ?? "") === (name ?? "")) return;
    // Class, package, activity-node, and lifeline ids all flow through the
    // same `visibleClassIds` / `nodePositions` store. Clear on EVERY pick
    // (including activity/sequence name switches) so namespaces don't leak.
    selected = name ? { diagram, name } : { diagram };
    setSelected(null);
    diagramState.visibleClassIds = null;
    diagramState.nodePositions = new Map();
    diagramState.currentEdges = [];
    diagramState.revealStack = [];
  }

  // ---------- auto-save of the open view ----------

  // Save a moment after the last change, so a drag is one write.
  const SAVE_DELAY_MS = 800;
  let saveTimer: ReturnType<typeof setTimeout> | undefined;
  let unsaved: WorkspaceViewState | null = null;
  // The first run reads the state the view was opened with. Nothing to save.
  let opened = false;

  function saveNow(closing = false) {
    clearTimeout(saveTimer);
    if (!view || !unsaved) return;
    const state = unsaved;
    unsaved = null;
    api
      .saveWorkspaceView(xmi.project_id, view.id, { state }, closing)
      .catch((e: Error) => report("error", `The view is not saved: ${e.message}`));
  }

  $effect(() => {
    // Read the state first: the reads are what make this run on a change.
    const state = snapshotWorkspaceState(selected);
    if (classView && selected?.diagram === "class") {
      state.view = classView.view;
      state.moved = diagramState.moved;
      if (classView.view && classView.home?.size) state.home = Object.fromEntries(classView.home);
    }
    // The editor borrows the same canvas state for its own layout.
    if (!view || !selected || editorState.mode === "edit") return;
    if (!opened) {
      opened = true;
      return;
    }
    unsaved = state;
    view.state = state;
    clearTimeout(saveTimer);
    saveTimer = setTimeout(saveNow, SAVE_DELAY_MS);
  });

  // Do not lose the last change to "Home" or to a closed tab.
  onDestroy(() => saveNow());

  // Space jumps to the search box of the left panel, except in two cases. A
  // text field keeps the key to type a space. A control that the user reached
  // with Tab keeps it too, because Space is how the keyboard activates a button
  // or a checkbox. A control that only holds the focus after a mouse click does
  // not: the user is on the canvas, not on that control. `:focus-visible`
  // cannot tell the two apart, Chrome turns it on at the first key press.
  let tabbed = false;
  function onKey(e: KeyboardEvent) {
    // The canvas takes Tab while an element is selected (it cycles the
    // siblings). Only a Tab that the browser used to move the focus counts.
    if (e.key === "Tab")
      queueMicrotask(() => {
        if (!e.defaultPrevented) tabbed = true;
      });
    if (e.key !== " " || e.ctrlKey || e.metaKey || e.altKey) return;
    const t = e.target as Element | null;
    if (
      t?.closest?.(
        "input:not([type=checkbox]):not([type=radio]), textarea, [contenteditable]",
      )
    )
      return;
    if (tabbed && t?.closest?.("input, select, button, summary, a")) return;
    const box = document.querySelector<HTMLInputElement>('.search input[type="search"]');
    if (!box) return;
    e.preventDefault();
    box.focus();
    box.select();
  }

  const toolbarKind = $derived<"class" | "package" | "other">(
    selected?.diagram === "class"
      ? "class"
      : selected?.diagram === "package"
        ? "package"
        : "other",
  );
</script>

<svelte:window
  onkeydown={onKey}
  onpointerdown={() => (tabbed = false)}
  onpagehide={() => saveNow(true)}
/>

<div class="viewer">
<LayerDependenciesModal projectId={xmi.project_id} />
<LayerClassesModal {xmi} />
<EdgeFocusModal />
<TraitConflictModal />
<Modal
  open={recordForm !== null}
  title={recordKind === "goal" ? "Set the edited diagram as the goal" : "Set this diagram as the reference"}
  onclose={() => (recordForm = null)}
>
  {#if recordForm}
    <form
      class="record-form"
      onsubmit={(e) => {
        e.preventDefault();
        setAsReference();
      }}
    >
      <p>
        {recordKind === "goal"
          ? "This overwrites .cdec/reference.xmi with the edited diagram. The reference is then a target: cdec check compares the code against it, and the history shows the distance to it."
          : "This overwrites .cdec/reference.xmi with the code as it is now. An open goal closes."}
      </p>
      {#if recordKind === "goal" && planned}
        <p class="planned">
          {#if planned.added + planned.removed + planned.changed === 0}
            The diagram has no change. The goal is then the code as it is.
          {:else}
            This goal has {planned.added} new {planned.added === 1 ? "class" : "classes"},
            removes {planned.removed}, and changes {planned.changed}.
          {/if}
        </p>
      {/if}
      <label>
        {recordKind === "goal" ? "Name of the goal" : "Name of this checkpoint"}
        <!-- svelte-ignore a11y_autofocus -->
        <input
          type="text"
          autofocus
          bind:value={recordForm.title}
          placeholder={recordKind === "goal" ? "Split billing from orders" : "After the billing split"}
        />
      </label>
      <label>
        Why
        <textarea rows="3" bind:value={recordForm.note} placeholder="The history records the reason."
        ></textarea>
      </label>
      <div class="record-actions">
        <button type="button" onclick={() => (recordForm = null)}>Cancel</button>
        <button type="submit" class="primary">
          {recordKind === "goal" ? "Set as goal" : "Set as reference"}
        </button>
      </div>
    </form>
  {/if}
</Modal>
<Modal
  open={aboutOpen}
  title={editorState.mode === "edit" ? "The design" : "About this model"}
  onclose={() => (aboutOpen = false)}
>
  <div class="about-form">
    {#if editorState.mode === "edit" && draftInfo}
      <p>
        The edited diagram is a design. It records the model that it starts from. The
        reason travels with the file: Save .json, Set as goal and cdec info keep it.
      </p>
      <label>
        Name of the design
        <input
          type="text"
          bind:value={draftInfo.title}
          oninput={() => (editorState.dirty = true)}
          placeholder="Split billing from orders"
        />
      </label>
      <label>
        Why the change is wanted
        <textarea
          rows="3"
          bind:value={draftInfo.rationale}
          oninput={() => (editorState.dirty = true)}
          placeholder="The problem that the design solves"
        ></textarea>
      </label>
      {#if draftBase}<p><strong>Starts from:</strong> {draftBase}</p>{/if}
      <p class="muted">For the reason of one class, double-click the class. Then fill in "Why this change".</p>
    {:else if listing}
      <p><strong>{listing.summary}</strong></p>
      {#if shownInfo}
        <dl>
          {#if shownInfo.title}<dt>Name</dt><dd>{shownInfo.title}</dd>{/if}
          {#if shownInfo.created}
            <dt>Created</dt>
            <dd>{shownInfo.created.replace("T", " ")}{shownInfo.author ? ` by ${shownInfo.author}` : ""}</dd>
          {/if}
          {#if shownInfo.commit}
            <dt>Commit</dt>
            <dd>
              <code>{shownInfo.commit.slice(0, 12)}</code>{shownInfo.branch ? ` on ${shownInfo.branch}` : ""}{shownInfo.dirty ? ", with uncommitted changes" : ""}
            </dd>
          {/if}
          {#if shownInfo.source}<dt>Folder</dt><dd><code>{shownInfo.source}</code></dd>{/if}
          {#if listing.based_on}<dt>Starts from</dt><dd>{listing.based_on}</dd>{/if}
          {#if shownInfo.rationale}<dt>Why</dt><dd class="why">{shownInfo.rationale}</dd>{/if}
          <dt>Id</dt><dd><code>{shownInfo.id}</code></dd>
        </dl>
      {/if}
    {/if}
    {#if notes.length}
      <h4>The reasons per element</h4>
      <ul class="notes">
        {#each notes as [element, text], i (i + "|" + element)}
          <li><code>{element}</code>: {text}</li>
        {/each}
      </ul>
    {/if}
  </div>
</Modal>
<header class="editor-bar">
  <div class="mode" role="group" aria-label="Mode">
    <button
      class:active={editorState.mode === "view"}
      aria-pressed={editorState.mode === "view"}
      onclick={leaveEditor}
      title="Explore the parsed diagram"
    >View</button>
    <button
      class:active={editorState.mode === "edit"}
      aria-pressed={editorState.mode === "edit"}
      disabled={busy}
      onclick={() => editorState.mode !== "edit" && editCurrent()}
      title="Edit a copy of this diagram. The source code does not change."
    >Edit</button>
  </div>
  <!-- The editor edits the class diagram, so it has the tools of the class canvas. -->
  <DiagramToolbar kind={editorState.mode === "edit" ? "class" : toolbarKind} />
  <div class="editor-actions">
    {#if busy}<span class="muted">…</span>{/if}
    {#if status}<span class="status {status.kind}">{status.msg}</span>{/if}
    {#if editorState.mode === "edit"}
      <button
        class:primary={editorState.plan !== null}
        onclick={savePlan}
        disabled={busy}
        title="Save the edited diagram as a plan on the Timeline (.cdec/proposals/)"
      >
        {editorState.plan?.name ? "Save the plan" : "Save as plan"}{editorState.plan?.name && editorState.dirty ? " *" : ""}
      </button>
      <button
        class:primary={editorState.plan === null}
        onclick={openRecordForm}
        disabled={busy}
        title="Make the edited diagram the target that cdec check compares the code against"
      >
        Set as goal…
      </button>
      <button
        onclick={saveXmi}
        disabled={busy}
        title="Download the edited diagram as XMI"
      >
        Save .xmi{editorState.dirty ? " *" : ""}
      </button>
      <button
        onclick={saveJson}
        disabled={busy}
        title="Download the edited diagram as model JSON, the format that cdec propose reads"
      >
        Save .json
      </button>
    {/if}
    <ToolbarMenu
      label="Model"
      align="right"
      title="What to do with this model: its details, the layer rules, the reference, a download"
    >
      <button onclick={() => (aboutOpen = true)}>
        {editorState.mode === "edit" ? "Name and reason…" : "About this model…"}
      </button>
      {#if editorState.mode !== "edit"}
        <a class="menu-link" href={`/api/xmi/${xmi.id}/source`} download={`${xmi.id}.xmi`}>Download as XMI</a>
      {/if}
      <hr />
      <button onclick={() => openLayers(null)}>Layers &amp; rules…</button>
      <span class="menu-note">The layers and their allowed dependencies (rules.yaml).</span>
      <hr />
      {#if editorState.mode === "edit"}
        <button onclick={toggleReferenceCompare} disabled={busy}>
          {editorState.baseline && editorState.compare
            ? "Stop comparing with reference"
            : "Compare with reference"}
        </button>
        <span class="menu-note">Show live diff colours against .cdec/reference.xmi while you edit.</span>
      {/if}
      <button onclick={openRecordForm} disabled={busy}>
        {editorState.mode === "edit" ? "Set as goal…" : "Set as reference…"}
      </button>
      <span class="menu-note">
        {editorState.mode === "edit"
          ? "Make the edited diagram the reference: the target that cdec check compares the code against."
          : "Overwrite .cdec/reference.xmi with the code as it is. cdec check compares the code against it."}
      </span>
    </ToolbarMenu>
  </div>
</header>
{#if aboutLine && (!inTree || editorState.mode === "edit")}
  <div class="about" class:design={shownInfo?.kind === "design"}>
    <span class="about-kind">
      {editorState.mode === "edit"
        ? "Design draft"
        : shownInfo?.kind === "design"
          ? "Design"
          : shownInfo
            ? "Snapshot"
            : "Model"}
    </span>
    <span class="about-line" title={aboutLine}>{aboutLine}</span>
    <button type="button" onclick={() => (aboutOpen = true)}>
      {editorState.mode === "edit" ? "Name and reason…" : "Details…"}
    </button>
  </div>
{/if}

<div
  class="layout"
  class:has-changes={editorState.mode !== "edit" &&
    ((selected?.diagram === "class" && changes.length > 0) ||
      (selected?.diagram === "activity" && activityChanges.length > 0) ||
      (selected?.diagram === "sequence" && sequenceChanges.length > 0))}
>
  {#if editorState.mode === "edit"}
    <!-- The same panels as the class diagram of view mode, over the graph of the draft. -->
    <aside class="sidebar classes">
      {#if editorGraph.graph}
        <ClassListPanel source={editorGraph.graph} />
      {:else}
        <p class="muted">Loading…</p>
      {/if}
    </aside>
    <main class="canvas flow">
      <EditorCanvas />
      <div class="overlay-stack">
        <VisibilityPanel kind="class" />
        {#if editorGraph.graph}<ClassDetailsPanel source={editorGraph.graph} />{/if}
      </div>
    </main>
  {:else}
    <aside class="sidebar classes">
      {#if !inTree}<nav class="diagram-tabs">
        {#if listing}
          {#if listing.classes}
            <button
              class:active={selected?.diagram === "class"}
              onclick={() => pick("class")}>Class</button
            >
          {/if}
          {#if listing.packages}
            <button
              class:active={selected?.diagram === "package"}
              onclick={() => pick("package")}>Package</button
            >
          {/if}
          {#each listing.activities as a}
            <button
              class:active={selected?.diagram === "activity" && selected.name === a}
              onclick={() => pick("activity", a)}
              title="Activity: {a}">{a}</button
            >
          {/each}
          {#each listing.sequences as s}
            <button
              class:active={selected?.diagram === "sequence" && selected.name === s}
              onclick={() => pick("sequence", s)}
              title="Sequence: {s}">{s}</button
            >
          {/each}
        {/if}
      </nav>{/if}

      {#if error}
        <p class="muted error">{error}</p>
      {:else if !listing}
        <p class="muted">Loading…</p>
      {:else if selected?.diagram === "class"}
        <ClassListPanel {xmi} {inTree} />
      {:else if selected?.diagram === "package"}
        <PackageListPanel {xmi} {inTree} />
      {:else if selected?.diagram === "activity" && selected.name}
        <ActivityListPanel {xmi} name={selected.name} />
      {:else if selected?.diagram === "sequence" && selected.name}
        <SequenceListPanel {xmi} name={selected.name} />
      {/if}
    </aside>

    {#if selected?.diagram === "class"}
      <main class="canvas flow">
        <ClassDiagramFlow {xmi} />
        <div class="overlay-stack">
          <VisibilityPanel kind="class" />
          <ClassDetailsPanel {xmi} />
        </div>
      </main>
      {#if changes.length > 0}
        <aside class="sidebar changes">
          <DiffWalkthrough {changes} />
        </aside>
      {/if}
    {:else if selected?.diagram === "package"}
      <main class="canvas flow">
        <PackageDiagramFlow {xmi} />
        <div class="overlay-stack">
          <VisibilityPanel kind="package" />
        </div>
      </main>
    {:else if selected?.diagram === "activity" && selected.name}
      <main class="canvas flow">
        <ActivityDiagramFlow {xmi} name={selected.name} />
      </main>
      {#if activityChanges.length > 0}
        <aside class="sidebar changes">
          <ActivityDiffWalkthrough
            changes={activityChanges}
            activityName={selected.name}
            onpick={(n) => pick("activity", n)}
          />
        </aside>
      {/if}
    {:else if selected?.diagram === "sequence" && selected.name}
      <main class="canvas flow">
        <SequenceDiagramFlow {xmi} name={selected.name} />
      </main>
      {#if sequenceChanges.length > 0}
        <aside class="sidebar changes">
          <SequenceDiffWalkthrough
            changes={sequenceChanges}
            sequenceName={selected.name}
            onpick={(n) => pick("sequence", n)}
          />
        </aside>
      {/if}
    {:else}
      <main class="canvas flow">
        {#if listing}<p class="none">Nothing to draw: there is no class here.</p>{/if}
      </main>
    {/if}
  {/if}
</div>
</div>

<style>
  .none {
    padding: 1.5rem;
    color: var(--muted);
  }
  .viewer {
    display: flex;
    flex-direction: column;
    height: 100%;
    min-height: 0;
  }
  .editor-bar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
    padding: 0.4rem 0.75rem;
    background: var(--surface);
    border-bottom: 1px solid var(--border);
    flex: 0 0 auto;
  }
  .editor-bar .mode,
  .editor-bar .editor-actions {
    display: flex;
    gap: 0.4rem;
    align-items: center;
  }
  /* Scoped to the bar's own buttons so menu items keep the menu style. */
  .mode button,
  .editor-actions > button {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 0.25rem 0.6rem;
    font-size: 0.85rem;
    cursor: pointer;
    color: var(--fg);
    white-space: nowrap;
  }
  .mode button:hover:not(:disabled):not(.active),
  .editor-actions > button:hover:not(:disabled) {
    background: var(--hover);
  }
  /* View | Edit reads as one two-state switch. */
  .editor-bar .mode {
    gap: 0;
  }
  .mode button:first-child {
    border-radius: 4px 0 0 4px;
  }
  .mode button:last-child {
    border-radius: 0 4px 4px 0;
    border-left: none;
  }
  .mode button.active,
  .editor-actions > button.primary {
    background: var(--accent);
    color: white;
    border-color: var(--accent);
  }
  .mode button:disabled,
  .editor-actions > button:disabled {
    opacity: 0.55;
    cursor: not-allowed;
  }
  .status {
    font-size: 0.75rem;
    max-width: 28rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .status.ok {
    color: #166534;
  }
  .status.error {
    color: #c63a3a;
  }
  .editor-fullwidth {
    grid-column: 1 / -1;
  }
  .menu-link {
    padding: 0.3rem 0.4rem;
    border-radius: 4px;
    color: var(--fg);
    text-decoration: none;
  }
  .menu-link:hover {
    background: var(--hover);
  }
  .record-form {
    display: flex;
    flex-direction: column;
    gap: 0.6rem;
    font-size: 0.875rem;
  }
  .record-form p {
    margin: 0;
    color: var(--muted);
  }
  .record-form p.planned {
    color: var(--fg);
    font-weight: 600;
  }
  .record-form label {
    display: flex;
    flex-direction: column;
    gap: 0.2rem;
  }
  .record-form input,
  .record-form textarea {
    font: inherit;
    padding: 0.35rem 0.5rem;
    border: 1px solid var(--border);
    border-radius: 4px;
  }
  .record-actions {
    display: flex;
    justify-content: flex-end;
    gap: 0.5rem;
  }
  .record-actions button {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 0.3rem 0.75rem;
    cursor: pointer;
  }
  .record-actions button.primary {
    background: var(--accent);
    border-color: var(--accent);
    color: white;
  }
  .about {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    padding: 0.2rem 0.75rem;
    font-size: 0.78rem;
    background: var(--bg);
    border-bottom: 1px solid var(--border);
    flex: 0 0 auto;
    min-width: 0;
  }
  .about-kind {
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    font-size: 0.7rem;
    color: var(--muted);
    white-space: nowrap;
  }
  .about.design .about-kind {
    color: var(--accent);
  }
  .about-line {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .about button {
    background: transparent;
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 0.1rem 0.5rem;
    font-size: 0.75rem;
    cursor: pointer;
    color: var(--fg);
    white-space: nowrap;
  }
  .about button:hover {
    background: var(--hover);
  }
  .about-form {
    display: flex;
    flex-direction: column;
    gap: 0.6rem;
    font-size: 0.875rem;
  }
  .about-form p,
  .about-form h4 {
    margin: 0;
  }
  .about-form label {
    display: flex;
    flex-direction: column;
    gap: 0.2rem;
  }
  .about-form input,
  .about-form textarea {
    font: inherit;
    padding: 0.35rem 0.5rem;
    border: 1px solid var(--border);
    border-radius: 4px;
  }
  .about-form dl {
    display: grid;
    grid-template-columns: max-content 1fr;
    gap: 0.25rem 0.75rem;
    margin: 0;
  }
  .about-form dt {
    color: var(--muted);
  }
  .about-form dd {
    margin: 0;
    overflow-wrap: anywhere;
  }
  .about-form .why {
    white-space: pre-wrap;
  }
  .about-form .notes {
    margin: 0;
    padding-left: 1.1rem;
  }
  .layout {
    flex: 1;
    min-height: 0;
    display: grid;
    grid-template-columns: 260px 1fr;
    grid-template-areas: "classes canvas";
  }
  .layout.has-changes {
    grid-template-columns: 260px 1fr 280px;
    grid-template-areas: "classes canvas changes";
  }
  .sidebar.classes {
    grid-area: classes;
    border-right: 1px solid var(--border);
    background: var(--surface);
    min-height: 0;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
  }
  .sidebar.changes {
    grid-area: changes;
    border-left: 1px solid var(--border);
    background: var(--surface);
    min-height: 0;
    overflow: hidden;
  }
  .canvas {
    grid-area: canvas;
  }
  .sidebar {
    border-right: 1px solid var(--border);
    background: var(--surface);
    overflow-y: auto;
  }
  .diagram-tabs {
    flex: 0 0 auto;
    display: flex;
    flex-wrap: wrap;
    gap: 0.25rem;
    padding: 0.4rem 0.5rem;
    border-bottom: 1px solid var(--border);
    background: var(--surface);
    position: sticky;
    top: 0;
    z-index: 1;
  }
  .diagram-tabs button {
    background: transparent;
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 0.25rem 0.6rem;
    font-size: 0.8rem;
    cursor: pointer;
    color: var(--fg);
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .diagram-tabs button:hover:not(.active) {
    background: var(--hover);
  }
  .diagram-tabs button.active {
    background: var(--accent);
    color: white;
    border-color: var(--accent);
  }
  .canvas {
    position: relative;
    overflow: hidden;
    background: var(--bg);
    min-width: 0;
    min-height: 0;
  }
  /* The floating cards of the canvas: Visibility on top, the inspector below.
     The inspector shrinks and scrolls when the two do not fit. */
  .overlay-stack {
    position: absolute;
    top: 12px;
    right: 12px;
    bottom: 12px;
    z-index: 5;
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 8px;
    pointer-events: none;
  }
  .overlay-stack > :global(*) {
    pointer-events: auto;
  }
  .error {
    color: #c63a3a;
  }
  .muted {
    color: var(--muted);
  }
</style>
