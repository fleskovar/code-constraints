<script lang="ts">
  // The Diagrams page: a tree of the models and their diagrams on the left, and one
  // diagram of one model on the right. It never compares: the Compare page does, and
  // a button here goes to it.
  import "./journey/journey.css";
  import { api, type ProjectInfo, type ServerView, type ViewDiagram, type WorkspaceView, type XmiInfo } from "../lib/api";
  import { isBehaviour, isSavedView, UNSAVED, viewTitle, type BehaviourKind, type Loc, type UmlKind } from "../lib/explorer";
  import { askRemove, askRename, canChange } from "../lib/state/assetActions.svelte";
  import { assets, labelOf, refreshAssets, snapshotOf } from "../lib/state/assets.svelte";
  import { behaviourNav, openBehaviour } from "../lib/state/behaviourNav.svelte";
  import { diagramState, notify, setPendingFocus, setSelected } from "../lib/state/diagram.svelte";
  import { editorState } from "../lib/state/editor.svelte";
  import { loadViews, viewsOf } from "../lib/state/modelViews.svelte";
  import { classViews, dropDraft, viewKey } from "../lib/state/classViews.svelte";
  import { applyWorkspaceState, snapshotServerView, viewOfLayout } from "../lib/views";
  import { untrack } from "svelte";
  import BehaviourPage from "./behaviour/BehaviourPage.svelte";
  import DiagramViewer from "./DiagramViewer.svelte";
  import ExplorerTree from "./ExplorerTree.svelte";
  import Icon from "./journey/Icon.svelte";
  import LanguageNotice from "./LanguageNotice.svelte";
  import { projectChanged } from "./journey/wizards.svelte";
  import ProposalReview from "./ProposalReview.svelte";
  import SaveViewDialog from "./SaveViewDialog.svelte";

  let {
    project,
    xmi,
    loc,
    view = $bindable(null),
    framed = false,
    focus = $bindable(null),
    folders = [],
    startInEdit = false,
    editSeq = 0,
    stamp = 0,
    busy = false,
    synthetic = false,
    onopen,
    onarrive,
    onview,
    oncompare,
    onplan,
    onsnapshot,
    onlibrary,
    onoptions,
    onlanguage,
    ondecided,
    onShowClasses,
  }: {
    project: ProjectInfo;
    /** The parse of the code of today. */
    xmi: XmiInfo | null;
    loc: Loc;
    /** The layout of the code on the canvas, which the viewer saves while the user works. */
    view?: WorkspaceView | null;
    /** The code shows as a model to look at: the saved layout stays as it is. */
    framed?: boolean;
    /** The classes to show, by qualified name: a saved view, a proposal, an issue. */
    focus?: string[] | null;
    /** The folders that the diagrams of the code read, for the page of an empty model. */
    folders?: string[];
    startInEdit?: boolean;
    /** A new value mounts the viewer again, in edit mode. */
    editSeq?: number;
    /** A new value reads a changed plan again. */
    stamp?: number;
    busy?: boolean;
    /** A model from another command (`cdec reference show`): no project, no tree. */
    synthetic?: boolean;
    onopen: (loc: Loc) => void;
    /** The page opened another diagram than `loc` asks for: the model does not have that one. */
    onarrive: (loc: Loc) => void;
    /** Open a saved view on a model, or one of its behaviour diagrams. */
    onview: (filename: string, diagram?: ViewDiagram, ref?: string) => void;
    oncompare: (show: string, against: string) => void;
    onplan: (ref: string) => void;
    onsnapshot: () => void;
    onlibrary: (section: string) => void;
    onoptions: () => void;
    onlanguage: (next: ProjectInfo) => void;
    ondecided: (decision: "accepted" | "dismissed") => void;
    onShowClasses: (names: string[]) => void;
  } = $props();

  // The model on the canvas. `key` is what it was read for.
  let frame = $state<{ key: string; ref: string; xmi: XmiInfo; own: boolean } | null>(null);
  let error = $state("");
  let viewer: DiagramViewer | undefined = $state();
  let loadId = 0;

  const behaviour = $derived(isBehaviour(loc.kind));
  const snapshot = $derived(snapshotOf(loc.ref));
  const model = $derived(assets.items.find((m) => m.ref === loc.ref));
  const name = $derived(synthetic ? "The model that was opened" : labelOf(loc.ref));
  const at = $derived(loc.ref.startsWith("snapshot:") ? loc.ref : "");
  const entry = $derived(viewsOf(loc.ref));
  const empty = $derived(
    entry?.views?.classes === 0 && loc.kind === "class" && !startInEdit && editorState.mode !== "edit",
  );
  const mine = $derived((loc.ref === "code" && !framed) || synthetic);

  $effect(() => {
    behaviourNav.at = at;
    return () => (behaviourNav.at = "");
  });
  $effect(() => {
    if (!synthetic && !entry) void loadViews(loc.ref);
  });

  // Load the model of `loc`, or move the viewer to another diagram of the same model.
  $effect(() => {
    const { ref, kind, target } = loc;
    const v = loc.view ?? "";
    const own = mine;
    const code = xmi;
    void focus;
    const key = own ? `own|${code?.id}` : `${ref}|${stamp}`;
    untrack(() => void show(ref, kind, target, v, own, code, key));
  });

  async function show(ref: string, kind: Loc["kind"], target: string, v: string, own: boolean, code: XmiInfo | null, key: string) {
    // The page follows the canvas (`become`): there is nothing to load.
    if (frame?.key === key && kind === "class" && applied === keyOf(ref, v) && !focus) return viewer?.pick(kind);
    const id = ++loadId;
    error = "";
    if (isBehaviour(kind)) {
      frame = null;
      applied = "";
      return;
    }
    // The file is here before the canvas changes, so no other view shows for a moment.
    let file: ServerView | null = null;
    if (kind === "class" && isSavedView(v)) {
      try {
        file = await api.getView(project.id, v);
      } catch (e) {
        if (id === loadId) error = (e as Error).message;
        return;
      }
      if (id !== loadId) return;
    }
    if (frame?.key === key) {
      viewer?.pick(kind, target || undefined);
      if (kind === "class") applyView(ref, v, file);
      else applied = "";
      return;
    }
    // A plan that changed stays on the canvas while the new version loads.
    const same = frame?.ref === ref && frame.own === own;
    if (!same) frame = null;
    try {
      const next = own ? code : await api.showModel(project.id, ref);
      if (id !== loadId || !next) return;
      if (!same) {
        // The filter of the canvas belongs to one diagram. The code continues in its saved layout.
        const layout = own ? view?.state : null;
        const fits =
          layout?.diagram?.diagram === kind &&
          (layout.diagram.name ?? "") === target &&
          (kind !== "class" || (viewOfLayout(layout) === v && !focus));
        applyWorkspaceState(layout && fits ? layout : null);
        applied = fits && kind === "class" ? keyOf(ref, v) : "";
        saved = file;
        diagramState.pendingDiagram = { diagram: kind, ...(target ? { name: target } : {}) };
      }
      // Only now: the viewer of another model must not take the classes.
      if (kind === "class") applyView(ref, v, file);
      frame = { key, ref, xmi: next, own };
    } catch (e) {
      if (id === loadId) error = (e as Error).message;
    }
  }

  function arrived(d: { diagram: string; name?: string }) {
    const next: Loc = { ref: loc.ref, kind: d.diagram as UmlKind, target: d.name ?? "" };
    if (!isBehaviour(loc.kind) && (next.kind !== loc.kind || next.target !== loc.target)) onarrive(next);
  }

  // ---- the view of the class diagram ---------------------------------------
  // `applied` is the view on the canvas. It is behind `loc.view` while a view loads.
  let applied = $state("");
  let saved = $state<ServerView | null>(null); // the file of the view that is open
  let saveOpen = $state(false);
  let saveError = $state("");
  // "Explore" of a walkthrough shows the code in a frame of its own.
  const scope = (ref: string) => (ref === "code" && framed ? "frame:code" : ref);
  const keyOf = (ref: string, v: string) => viewKey(project.id, scope(ref), v);

  const classes = $derived(diagramState.currentClasses);
  const shown = $derived(diagramState.visibleClassIds ? classes.filter((c) => diagramState.visibleClassIds!.has(c.id)).length : classes.length);
  const onClasses = $derived(
    loc.kind === "class" && !!frame && editorState.mode !== "edit" && diagramState.currentModel === frame.xmi.id && classes.length > 0,
  );
  const settled = $derived(
    onClasses && applied === keyOf(loc.ref, loc.view ?? "") && !diagramState.pendingView && !diagramState.pendingFocusQnames,
  );
  const fileLabel = $derived(assets.items.find((m) => m.ref === `view:${loc.view}`)?.label ?? saved?.name ?? "");
  const viewName = $derived(!loc.view ? "Default view" : loc.view === UNSAVED ? "Unsaved view" : fileLabel);
  // The open view is not as its file has it.
  const changed = $derived.by(() => {
    if (!settled || !saved || !isSavedView(loc.view)) return false;
    const names = new Set(saved.visible);
    const has = (id: string) => !diagramState.visibleClassIds || diagramState.visibleClassIds.has(id);
    return diagramState.moved || classes.some((c) => names.has(c.qualifiedName) !== has(c.id));
  });

  function applyView(ref: string, v: string, file: ServerView | null) {
    const key = keyOf(ref, v);
    if (applied === key && !focus) return;
    saved = file;
    applied = key;
    const draft = v ? classViews.drafts[key] : undefined;
    diagramState.pendingView = null;
    if (focus) {
      setPendingFocus(focus);
      focus = null;
      return;
    }
    if (file && !draft) {
      diagramState.pendingView = file;
      return;
    }
    diagramState.visibleClassIds = draft?.visible ?? null;
    diagramState.nodePositions = draft?.positions ?? classViews.homes[keyOf(ref, "")] ?? new Map();
    diagramState.moved = draft?.moved ?? false;
    diagramState.revealStack = [];
    setSelected(null);
    diagramState.viewToken++;
  }

  // The tree follows the canvas: a filter on the default view makes the unsaved view, and
  // "Show all" goes back. What is not saved stays as a draft.
  $effect(() => {
    const { visibleClassIds: visible, nodePositions: positions, moved } = diagramState;
    const differs = changed;
    if (!settled) return;
    const all = shown === classes.length;
    untrack(() => {
      const become = (v: string) => {
        applied = keyOf(loc.ref, v);
        onarrive({ ...loc, view: v });
      };
      const key = keyOf(loc.ref, loc.view ?? "");
      if (!loc.view && all) classViews.homes[key] = positions;
      else if (!loc.view) {
        classViews.drafts[keyOf(loc.ref, UNSAVED)] = { visible, positions, moved };
        become(UNSAVED);
      } else if (loc.view === UNSAVED && all) {
        dropDraft(key);
        diagramState.nodePositions = classViews.homes[keyOf(loc.ref, "")] ?? new Map();
        diagramState.viewToken++;
        become("");
      } else if (loc.view === UNSAVED || differs) classViews.drafts[key] = { visible, positions, moved };
      else dropDraft(key);
    });
  });

  // The file of the open view is gone (deleted here, or by a teammate): its classes stay.
  $effect(() => {
    if (!isSavedView(loc.view) || !assets.ready || assets.projectId !== project.id) return;
    if (assets.items.some((m) => m.ref === `view:${loc.view}`)) return;
    untrack(() => {
      const key = keyOf(loc.ref, loc.view!);
      const here = applied === key;
      const left = here ? { visible: diagramState.visibleClassIds, positions: diagramState.nodePositions, moved: false } : classViews.drafts[key];
      dropDraft(key);
      saved = null;
      if (left?.visible) classViews.drafts[keyOf(loc.ref, UNSAVED)] = left;
      if (here && left.visible) applied = keyOf(loc.ref, UNSAVED);
      error = "";
      onarrive({ ...loc, view: left?.visible ? UNSAVED : "" });
    });
  });

  async function saveView(title: string, filename: string) {
    const body = snapshotServerView(title, { nodes: classes });
    await api.saveView(project.id, filename, body);
    await refreshAssets(project.id).catch(() => {}); // the tree must list it before the page goes there
    dropDraft(applied);
    diagramState.moved = false;
    saved = body;
    applied = keyOf(loc.ref, filename);
    if (loc.view !== filename) onview(filename, undefined, loc.ref);
    projectChanged();
    notify(`Saved the view “${title}”.`);
  }
  async function saveChanges() {
    saveError = "";
    try {
      await saveView(fileLabel, loc.view!);
    } catch (e) {
      saveError = (e as Error).message;
    }
  }
  function discard() {
    dropDraft(applied);
    applied = "";
    applyView(loc.ref, loc.view!, $state.snapshot(saved) as ServerView);
  }

  // ---- the tree -----------------------------------------------------------
  let treeOpen = $state(read());
  function read(): boolean {
    try {
      return localStorage.getItem("cdec.tree-open") !== "0";
    } catch {
      return true;
    }
  }
  function toggleTree() {
    treeOpen = !treeOpen;
    try {
      localStorage.setItem("cdec.tree-open", treeOpen ? "1" : "0");
    } catch {
      // A private window: the tree forgets its state.
    }
  }

  // The two models of "Compare": a plan is new, everything else is older than the code.
  function compareWithCode() {
    if (behaviour)
      openBehaviour({
        tab: loc.kind as BehaviourKind,
        [{ spine: "fn", components: "scope", architecture: "focusFile" }[loc.kind as BehaviourKind]]: loc.target,
        at: "",
        against: loc.ref,
      });
    else if (model?.role === "target") oncompare(loc.ref, "code");
    else oncompare("code", loc.ref);
  }
  const older = $derived.by(() => {
    const line = assets.timeline?.snapshots ?? [];
    const i = snapshot ? line.findIndex((s) => s.id === snapshot.id) : line.length;
    return line[i - 1];
  });
  const when = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
</script>

<div class="jy page" class:no-tree={!treeOpen || synthetic}>
  {#if treeOpen && !synthetic}
    <aside class="side">
      <ExplorerTree
        projectId={project.id}
        lang={project.lang}
        {loc}
        {busy}
        {onopen}
        {onview}
        oncompare={(ref) => {
          const m = assets.items.find((x) => x.ref === ref);
          if (m?.role === "target") oncompare(ref, "code");
          else oncompare("code", ref);
        }}
        {onplan}
        {onsnapshot}
        {onlibrary}
      />
    </aside>
  {/if}
  <section class="main">
    {#if !synthetic}
      <div class="crumbs">
        <button class="icon" onclick={toggleTree} aria-expanded={treeOpen} title={treeOpen ? "Hide the tree" : "Show the tree"} aria-label="The tree of the models"
          >{treeOpen ? "⇤" : "⇥"}</button
        >
        <span class="path">
          <strong title={name}>{name}</strong>
          <span class="muted">›</span>
          {#if loc.kind === "class" && !empty}
            <button class="icon crumb" title="The default view: every class" onclick={() => onopen({ ref: loc.ref, kind: "class", target: "" })}>Class diagram</button>
            <span class="muted">›</span>
            <span class="view-name" title={viewName}>{viewName}</span>
            {#if onClasses}<span class="muted count">{shown === classes.length ? `${shown} classes` : `${shown} of ${classes.length} classes`}{changed ? ", changed" : ""}</span>{/if}
          {:else}
            <span>{viewTitle(loc.kind, loc.target)}</span>
          {/if}
        </span>
        {#if snapshot}
          <span class="badge">Snapshot</span>
          <span class="muted meta"
            >{when(snapshot.created)}{snapshot.commit ? ` · ${snapshot.commit.slice(0, 7)}${snapshot.dirty ? " + changes" : ""}` : ""} · {snapshot.classes}
            {snapshot.classes === 1 ? "class" : "classes"}</span
          >
        {:else if model?.kind === "proposal"}
          <span class="badge goal">Plan</span>
        {:else if loc.ref === "reference"}
          <span class="badge goal">{model?.role === "target" ? "Goal" : "Reference"}</span>
        {/if}
        <span class="grow"></span>
        {#if onClasses}
          {#if saveError}<span class="error" role="alert">{saveError}</span>{/if}
          {#if changed}
            <button onclick={discard} title="Go back to the view as it was saved">Discard changes</button>
            <button class="primary" onclick={saveChanges} title="Replace the saved view “{fileLabel}” with what the canvas shows">Save changes</button>
          {/if}
          <button
            class="save"
            class:primary={loc.view === UNSAVED}
            onclick={() => (saveOpen = true)}
            title="Keep the classes that show, and where they are, under a name"
            ><Icon name="eye" size={14} /> {isSavedView(loc.view) ? "Save as a new view…" : "Save view…"}</button
          >
        {/if}
        {#if canChange(loc.ref)}
          <button class="icon" title="Rename" aria-label="Rename {name}" onclick={() => askRename({ ref: loc.ref, label: name })}><Icon name="pencil" size={15} /></button>
          <button class="icon" title="Delete" aria-label="Delete {name}" onclick={() => askRemove([{ ref: loc.ref, label: name }])}><Icon name="trash" size={15} /></button>
        {/if}
        {#if !behaviour || at}
          {#if loc.ref !== "code"}
            <button onclick={compareWithCode} title="What changed between this model and the code of today">Compare with the code</button>
          {:else if older}
            <button onclick={() => oncompare("code", `snapshot:${older.id}`)} title="Go to the Compare page, with the snapshot “{older.name}”">Compare…</button>
          {/if}
        {/if}
      </div>
    {/if}
    {#if snapshot?.outdated}
      <div class="notice strip">
        <span class="grow">{snapshot.outdated}</span>
        <button onclick={() => askRemove([{ ref: loc.ref, label: name }])}>Delete this snapshot…</button>
      </div>
    {/if}
    {#if model?.kind === "proposal"}
      {#key model.ref}<ProposalReview {project} proposal={model} {ondecided} />{/key}
    {/if}
    <div class="canvas">
      {#if error}
        <p class="error pad" role="alert">{error}</p>
      {:else if behaviour}
        <div class="behaviour-box">
          <BehaviourPage
            {project}
            {at}
            kind={loc.kind as BehaviourKind}
            target={loc.target}
            stamp={xmi?.id}
            onnavigate={(kind, target) => onopen({ ref: loc.ref.startsWith("snapshot:") ? loc.ref : "code", kind, target })}
            {onShowClasses}
          />
        </div>
      {:else if empty && loc.ref === "code"}
        <div class="pad"><LanguageNotice {project} folders={folders.length ? folders : [project.path]} {onlanguage} {onoptions} /></div>
      {:else if empty}
        <p class="muted pad">This model has no class. {snapshot ? "The code had none when the snapshot was taken." : ""}</p>
      {:else if frame && frame.ref === loc.ref && frame.own === mine}
        {#key `${editSeq}|${frame.ref}|${frame.own}`}
          {#if frame.own && !synthetic}
            <DiagramViewer bind:this={viewer} xmi={frame.xmi} bind:view inTree {startInEdit} onselected={arrived}
              classView={{ view: loc.view ?? "", home: classViews.homes[keyOf("code", "")] }} />
          {:else}
            <DiagramViewer bind:this={viewer} xmi={frame.xmi} inTree={!synthetic} {startInEdit} onselected={arrived} />
          {/if}
        {/key}
      {:else}
        <p class="muted pad">Loading…</p>
      {/if}
    </div>
  </section>
</div>

<SaveViewDialog bind:open={saveOpen} {shown} total={classes.length} onsave={saveView} />

<style>
  .page {
    height: 100%;
    display: grid;
    grid-template-columns: 17rem minmax(0, 1fr);
  }
  .page.no-tree {
    grid-template-columns: minmax(0, 1fr);
  }
  .side {
    display: flex;
    flex-direction: column;
    min-height: 0;
    background: var(--surface);
    border-right: 1px solid var(--border);
  }
  .main {
    display: flex;
    flex-direction: column;
    min-width: 0;
    min-height: 0;
  }
  .crumbs {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    padding: 0.35rem 0.75rem;
    background: var(--surface);
    border-bottom: 1px solid var(--border);
    min-height: 1.9rem;
  }
  .path {
    display: flex;
    gap: 0.4rem;
    min-width: 0;
    white-space: nowrap;
  }
  .path strong {
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .jy .crumb {
    padding: 0;
    font: inherit;
    color: inherit;
  }
  .jy .crumb:hover {
    text-decoration: underline;
  }
  .view-name {
    font-weight: 600;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .count {
    font-size: 0.78rem;
  }
  .crumbs button {
    white-space: nowrap;
  }
  .jy .save {
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
  }
  .meta {
    font-size: 0.78rem;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .grow {
    flex: 1;
  }
  .strip {
    border-width: 0 0 1px;
    border-radius: 0;
    padding: 0.35rem 0.75rem;
  }
  .canvas {
    flex: 1;
    min-height: 0;
  }
  .behaviour-box {
    height: 100%;
  }
  .pad {
    padding: 1rem;
  }
</style>
