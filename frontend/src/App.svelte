<script lang="ts">
  import { onMount, tick, untrack } from "svelte";
  import {
    api,
    type JourneyStatus,
    type ModelChoice,
    type CodebaseInfo,
    type ProjectInfo,
    type ReviewStep,
    type Seen,
    type StartInfo,
    type WalkthroughDocument,
    type WorkspaceView,
    type XmiInfo,
  } from "./lib/api";
  import { orderPair, reviewNotice, type Side } from "./lib/assets";
  import { assets, pollProposals, refreshAssets, waiting } from "./lib/state/assets.svelte";
  import Icon from "./components/journey/Icon.svelte";
  import GuidePage, { type GuideTarget } from "./components/journey/GuidePage.svelte";
  import RulesPage from "./components/journey/RulesPage.svelte";
  import TimelineDrawer from "./components/journey/TimelineDrawer.svelte";
  import WizardHost from "./components/journey/WizardHost.svelte";
  import { closeWizard, wizards } from "./components/journey/wizards.svelte";
  import CodebaseForm from "./components/CodebaseForm.svelte";
  import HomePage, { type HomeIntent } from "./components/HomePage.svelte";
  import OverviewPage from "./components/OverviewPage.svelte";
  import DiagramViewer from "./components/DiagramViewer.svelte";
  import BehaviourPage from "./components/behaviour/BehaviourPage.svelte";
  import { behaviourNav, openBehaviour } from "./lib/state/behaviourNav.svelte";
  import ModelBar from "./components/ModelBar.svelte";
  import ReviewPage from "./components/ReviewPage.svelte";
  import EditorPage from "./components/editor/EditorPage.svelte";
  import EditorModals from "./components/editor/EditorModals.svelte";
  import { editorState, newBlank, setBaseline, setMode } from "./lib/state/editor.svelte";
  import { diagramState, setPendingFocus } from "./lib/state/diagram.svelte";
  import {
    enterDocument,
    followReview,
    leaveDocument,
    review,
    setReview,
    stepOf,
  } from "./lib/state/review.svelte";
  import { applyWorkspaceState } from "./lib/views";
  import {
    exploreLink,
    fromQuery,
    parseExplore,
    parseFrom,
    readingLink,
    type Explore,
    type From,
  } from "./lib/links";

  // One page for each part of a project: the codebase (`guide`, shown as
  // "Project"), the diagrams (`browse`), the constraints and rules (`rules`),
  // the check reports (`checks`), and what the code does (`behaviour`: spines,
  // components, the solution architecture). The timeline is a drawer of the diagrams.
  // `review` shows what an agent shows, and `document` a saved walkthrough
  // (`review.doc`). Both fill the window: the other pages are one click away.
  type Mode = "guide" | "browse" | "behaviour" | "rules" | "checks" | "editor" | "review" | "document";

  let project = $state<ProjectInfo | null>(null);
  // The folder that `cdec ui` ran in, for the home page.
  let here = $state<StartInfo | null>(null);
  // The project that holds the open codebase, with the others in it.
  let site = $state<StartInfo | null>(null);
  // The page of a project with several codebases. No codebase is open then.
  let overview = $state(false);
  // The dialog that sets up a project or adds a codebase.
  let setup = $state<{ site: StartInfo; sources: string[] } | null>(null);
  // The model of the code: the parse. The project page and the wizards read it.
  let xmi = $state<XmiInfo | null>(null);
  // False when `xmi` came from another command (a proposal, a comparison).
  let codeParsed = $state(false);
  // The diagram page compares `against` (the original) with `shown` (the new
  // model). Both are model references. `side` chooses what the canvas shows of
  // the two. `shownXmi` is that diagram, when it is not the plain parse of the
  // code.
  let shown = $state("code");
  let against = $state("");
  let side = $state<Side>("changes");
  // The diagrams of this comparison, so a switch of the side is immediate.
  const frames = new Map<string, XmiInfo>();
  let loadId = 0;
  // "Explore" of a review shows the code as a model to look at, not as the
  // workspace view: the classes of a step must not change the view of the user.
  let framed = false;
  let shownXmi = $state<XmiInfo | null>(null);
  let modelBusy = $state(false);
  let modelError = $state("");
  let mode = $state<Mode>("browse");
  const reading = $derived(mode === "review" || mode === "document");
  // The page that the review covers: "Close" goes back to it.
  let behind: Mode = "guide";
  let editorOnly = $state(false);
  let error = $state("");
  // `cdec ui parse` deep-links here with ?path=&lang=; auto-run the parse.
  let autoloading = $state(false);
  let autoloadPath = $state("");
  // The workspace view that is open, if the canvas shows a parsed path. The
  // viewer saves it while the user works. A diff or a proposal has none.
  let view = $state<WorkspaceView | null>(null);
  // The text in the rename field of the header. `null`: the name is not being
  // edited, the header shows the name and the pencil.
  let editingName = $state<string | null>(null);
  let renameError = $state("");
  // What the guide knows about the project. The guide keeps it current.
  let journey = $state<JourneyStatus | null>(null);
  // True for the next mount of the diagram: it opens in edit mode.
  let openInEdit = $state(false);
  // The step that the timeline drawer selects when it opens. "" selects nothing.
  let timelineStart = $state("");
  // The timeline drawer of the Diagrams page is open. The choice stays for the next visit.
  let timelineOpen = $state(readFlag("cdec.timeline-open"));
  $effect(() => writeFlag("cdec.timeline-open", timelineOpen));
  // A new value mounts the diagram again: an edit that starts on the Diagrams page.
  let editSeq = $state(0);

  function readFlag(key: string): boolean {
    try {
      return localStorage.getItem(key) === "1";
    } catch {
      return false;
    }
  }
  function writeFlag(key: string, on: boolean) {
    try {
      localStorage.setItem(key, on ? "1" : "0");
    } catch {
      // A private window: the drawer forgets its state.
    }
  }

  // Leave edit mode, after a question when the draft has edits. False: the user keeps them.
  function leaveEdit(): boolean {
    if (editorState.mode !== "edit") return true;
    if (editorState.dirty && !confirm("You have unsaved edits. Leave edit mode and discard them?")) return false;
    setMode("view");
    setBaseline(null);
    return true;
  }

  // Change the page. The canvas state is one module-level object, so the view
  // of the diagram page must not filter the history or the diff, and a filter
  // from there must not end in the saved view.
  function go(next: Mode, edit = false) {
    if (next !== "document") leaveDocument();
    if (next === mode) return;
    // The edit mode is module-level state too. A page that shows a diagram
    // would open on the draft of the editor and not on its own model.
    if (!leaveEdit()) return;
    const reads = next === "review" || next === "document";
    if (next === "browse" || mode === "browse" || reads || reading)
      applyWorkspaceState(next === "browse" ? (view?.state ?? null) : null);
    if (reads && !reading) behind = mode;
    openInEdit = edit;
    mode = next;
  }

  // The class diagram asks for a behaviour diagram (a right click on a method
  // or a class): the Behaviour page reads the request and opens it.
  $effect(() => {
    behaviourNav.enabled = !!project && !isSynthetic && ["python", "csharp", "typescript"].includes(project.lang);
  });
  let lastRequest = 0;
  $effect(() => {
    const req = behaviourNav.request;
    if (req && req.seq !== lastRequest) {
      lastRequest = req.seq;
      go("behaviour");
    }
  });

  // Edit a model on the Diagrams page as a plan. Save writes the plan
  // `plan.name` (a revision), or a new plan that starts from the snapshot `plan.base`.
  async function editPlan(ref: string, plan: { name: string; base: string }) {
    if (mode === "browse" && !leaveEdit()) return;
    await selectModels(ref, "");
    // On the Diagrams page already: the diagram mounts again, in edit mode.
    if (mode === "browse") {
      openInEdit = true;
      editSeq++;
    }
    go("browse", true);
    // After `go`: leaving edit mode clears the plan target. The diagram
    // mounts later and reads it when it starts the edit.
    editorState.plan = plan;
  }

  // Open the timeline drawer of the Diagrams page, on a step or on none.
  function openTimeline(step: string) {
    go("browse");
    timelineOpen = true;
    timelineStart = step;
  }

  // A step of the timeline shows on the diagram. The drawer gives the exact pair.
  async function showFromTimeline(show: string, vs: string) {
    if (!leaveEdit()) return;
    await selectModels(show, vs, true);
  }

  // ---- the browser history ----------------------------------------------
  // Each page, and each pair of models on the Diagrams page, is one entry of
  // the browser history, so Back and Forward move between them. The entry
  // holds the project, so Back also goes from the home page to a project.
  type NavState = {
    page: Mode | "home" | "overview";
    project?: ProjectInfo;
    root?: string; // of the overview
    shown?: string;
    against?: string;
    doc?: string; // the id of a saved walkthrough, and its step
    step?: number;
  };
  const savedState = history.state as NavState | null;
  // A tab that "Explore this diagram" opened names its walkthrough and step in its
  // URL (`from`, `from_step`). It keeps them for its life, and shows a link back.
  // The query that opened the tab. Read once: the address changes with the page.
  const startQuery = new URLSearchParams(window.location.search);
  const backTo: From | null = parseFrom(startQuery);
  const explored: Explore | null = backTo && parseExplore(startQuery);
  let exploredKey = ""; // the entry that the explore link opened
  // True while the app goes to an entry of the history: it must not push one.
  // A reload starts in it: the entry names a project that is not open yet.
  let restoring = $state(!!(savedState?.project || savedState?.root));
  // A new tab with no deep link: the app looks for the project of this folder.
  let landing = $state(!savedState && !window.location.search);
  const navKey = (s: NavState | null) =>
    s?.root ? `overview|${s.root}` : !s?.project ? "home" : `${s.project.id}|${s.page}${s.page === "browse" ? `|${s.shown}|${s.against}` : s.page === "document" ? `|${s.doc}` : ""}`;
  const navState = (): NavState =>
    project
      ? {
          page: mode, project: $state.snapshot(project), shown, against,
          ...(reading ? { step: review.step } : {}),
          ...(review.doc ? { doc: review.doc.record.id } : {}),
        }
      : overview && site
        ? { page: "overview", root: site.root }
        : { page: "home" };

  // The address of an entry. A walkthrough names itself and its step, so the
  // address can be shared, reloaded or opened again. An explore tab keeps `from`.
  const where = (p: ProjectInfo) => ({ path: p.path, lang: p.lang, codebase: p.codebase });
  const readingFrom = (): From => ({
    from: review.doc ? `walkthrough:${review.doc.record.id}` : "review",
    step: review.step,
  });
  // An explore tab keeps its explore link while it shows that diagram; on
  // another page it keeps the project and the way back.
  const addressOf = (now: NavState): string => {
    const base = window.location.pathname;
    if (!project || isSynthetic) return base;
    if (reading) return base + readingLink(where(project), readingFrom());
    if (!backTo) return base;
    if (explored && navKey(now) === exploredKey) return `${base}?${startQuery}`;
    return `${base}?${new URLSearchParams(where(project))}&${fromQuery(backTo)}`;
  };

  $effect(() => {
    const now = navState();
    // While the drawer selects a step from another page, the page is in between: no entry.
    if (restoring || landing || timelineStart || editorOnly || autoloading) return;
    const address = addressOf(now);
    if (navKey(history.state) !== navKey(now)) history.pushState(now, "", address);
    // A reload and Back go to the step that the user read.
    // Before a project is open, the address is still the deep link that opens it.
    else if ((now.step && now.step !== history.state.step) || (now.project && address !== window.location.pathname + window.location.search))
      history.replaceState(now, "", address);
  });

  async function onPopState(e: PopStateEvent) {
    const to = e.state as NavState | null;
    restoring = true;
    try {
      if (to?.root) {
        showOverview(await api.start(to.root));
        return;
      }
      if (!to?.project) {
        if (project || overview || editorOnly) reset();
        return;
      }
      if (project?.id !== to.project.id && !(await openPath(to.project, "project"))) return;
      if (to.page === "document") return void (await openWalkthrough(to.doc ?? "", to.step));
      if (to.page === "review") return void (await openReview(to.step));
      if (to.page === "browse" && (to.shown !== shown || to.against !== against))
        await selectModels(to.shown ?? "code", to.against ?? "", true);
      // An entry of the old Timeline page opens the Diagrams page with the drawer.
      if ((to.page as string) === "history") openTimeline("");
      else go(to.page as Mode);
    } catch (e) {
      error = (e as Error).message;
    } finally {
      restoring = false;
    }
  }

  // ---- the codebases of a project ----------------------------------------
  // A project with one codebase opens on it. With several, the overview is the
  // first page, and the header switches between them.
  async function openSite(next: StartInfo, replace = false) {
    if (next.codebases.length === 1 && !next.error) {
      await openPath(next.codebases[0], "project", replace);
      return;
    }
    showOverview(next);
    if (replace) history.replaceState(navState(), "");
  }

  function showOverview(next: StartInfo) {
    if (!leaveEdit()) return;
    reset();
    site = next;
    overview = true;
  }

  // Open another codebase on the page that is open now.
  async function openCodebase(codebase: CodebaseInfo, page: Mode = mode) {
    if (!leaveEdit()) return;
    restoring = true; // One entry of the history, for the page and not for the way to it.
    try {
      if (await openPath(codebase, "project")) go(page);
    } finally {
      restoring = false;
    }
  }

  // The codebases next to the open one. A model file has none.
  async function loadSite(p: ProjectInfo) {
    const found = await api.start(p.path).catch(() => null);
    if (project?.id === p.id) site = found;
  }

  function onSwitch(e: Event & { currentTarget: HTMLSelectElement }) {
    const name = e.currentTarget.value;
    // The value follows `project`: a switch that does not happen shows the old name.
    e.currentTarget.value = project?.codebase ?? "";
    const codebase = site?.codebases.find((c) => c.name === name);
    if (codebase) void openCodebase(codebase);
    else if (site) void api.start(site.root).then(showOverview).catch((x: Error) => (error = x.message));
  }

  // The folders of the open codebase changed. Its path in the app can be one
  // of them, so the app opens it again when that path changed.
  async function onFolders(root: string) {
    const found = await api.start(root).catch(() => null);
    const row = found?.codebases.find((c) => c.name === (project?.codebase ?? ""));
    if (row && project && row.path !== project.path) await openPath(row, "project", true);
    else await reparse();
  }

  async function setUpIn(root: string, sources: string[]) {
    try {
      setup = { site: await api.start(root), sources };
    } catch (e) {
      error = (e as Error).message;
    }
  }

  async function onSetUpDone(p: ProjectInfo) {
    setup = null;
    here = await api.start().catch(() => here);
    await openPath(p, "project");
  }

  // Register a folder, parse it and open it, in the workspace view that it
  // had last. False when the folder cannot open: the error says why.
  // `replace` makes the project the current entry of the history and not a new
  // one: a deep link is the first entry, so Back leaves the app.
  async function openPath(
    target: { path: string; lang: string; name?: string; codebase?: string },
    landing: "project" | "diagram",
    replace = false,
  ): Promise<boolean> {
    const { path, lang } = target;
    if (path.startsWith("uploaded:")) return false; // An uploaded model has no folder to parse again.
    autoloading = true;
    const codebase = target.codebase ?? target.name ?? "";
    autoloadPath = codebase ? `${path} (${codebase})` : path;
    error = "";
    try {
      // No language: its rules.yaml has a fault, and the Project page names it.
      const proj = await api.registerProject(path, (lang || "python") as ProjectInfo["lang"], codebase);
      const x = await api.parse(proj.id);
      // Continue the view this path was last seen in. A path that is new to
      // this folder gets its first untitled view.
      const [latest] = await api.workspaceViews(proj.id);
      const v = latest
        ? await api.openWorkspaceView(proj.id, latest.id)
        : await api.createWorkspaceView(proj.id);
      launch({ kind: "parse", project: proj, xmi: x, view: v, landing });
      // Before the effect runs, or it pushes a second entry. This also clears
      // the query, so a refresh or Home does not open the folder again.
      if (replace) history.replaceState(navState(), "", window.location.pathname);
      return true;
    } catch (e) {
      error = (e as Error).message;
      return false;
    } finally {
      autoloading = false;
    }
  }

  // Load what the canvas shows of the two models. With two models the canvas
  // stays on one diagram component, so positions survive a switch of the side.
  async function loadSide() {
    if (!project) return;
    const id = ++loadId;
    const show = side === "before" ? against : shown;
    const vs = side === "changes" ? against : "";
    modelError = "";
    modelBusy = true;
    try {
      if (show === "code" && !against && !framed) {
        if (!codeParsed) {
          xmi = await api.parse(project.id);
          codeParsed = true;
        }
        if (id === loadId) shownXmi = null;
      } else {
        const key = `${show}|${vs}`;
        const frame = frames.get(key) ?? (await api.showModel(project.id, show, vs));
        frames.set(key, frame);
        if (id === loadId) shownXmi = frame;
      }
    } catch (e) {
      if (id === loadId) modelError = (e as Error).message;
    } finally {
      if (id === loadId) modelBusy = false;
    }
  }

  // Choose the models of the diagram page. The later state is always the new
  // model, or the colours say the opposite of what happened. `exact` keeps the
  // order: the swap button, and a goal that the assets do not list yet.
  async function selectModels(show: string, vs: string, exact = false, asFrame = false) {
    framed = asFrame;
    [shown, against] = vs && !exact ? orderPair(show, vs, assets.items) : [show, vs];
    side = "changes";
    frames.clear();
    await loadSide();
  }

  function selectSide(next: Side) {
    side = next;
    void loadSide();
  }

  async function fromGuide(target: GuideTarget) {
    if (target === "edit") {
      // A plan grows from the plan: with an open goal, edit the goal. With no
      // goal, edit a copy of the code.
      await selectModels(journey?.goal ? "reference" : "code", "");
      go("browse", true);
    } else if (target === "history") openTimeline("");
    else go(target === "diagram" ? "browse" : target);
  }

  // Open an asset of a list on the diagram page. A proposal asks for its own
  // comparison and its own classes. `against` replaces the comparison.
  async function openAsset(model: ModelChoice, vs = model.against) {
    if (!project) return;
    if (model.kind === "view") {
      try {
        const saved = await api.getView(project.id, model.ref.slice("view:".length));
        setPendingFocus(saved.visible);
      } catch (e) {
        modelError = (e as Error).message;
        return;
      }
      await selectModels("code", "");
    } else {
      setPendingFocus(model.focus);
      await selectModels(model.ref, vs);
    }
    go("browse");
    // A filter of the workspace view must not hide the classes of another model.
    if (shown !== "code" || against) applyWorkspaceState(null);
  }

  // The user decided on the proposal on the canvas. Show what comes next: the
  // goal against the code, or the code.
  async function onProposalDecided(decision: "accepted" | "dismissed") {
    applyWorkspaceState(decision === "accepted" ? null : (view?.state ?? null));
    await selectModels(
      decision === "accepted" ? "reference" : "code",
      decision === "accepted" ? "code" : "",
      true,
    );
  }

  // ---- the review of an agent --------------------------------------------

  // Open the review, on a step (from 1) or on the one that it asks for.
  async function openReview(step = 0) {
    if (!project || !leaveEdit()) return;
    await tick(); // The effect of a new project clears the review of the last one.
    if (!review.data) setReview(await api.review(project.id, "").catch(() => null));
    if (!review.data) return go("guide");
    leaveDocument();
    Object.assign(review, { step: Math.min(step || stepOf(review.data), review.data.steps.length + 1), missed: false, lines: null });
    go("review");
  }

  // The agent pushed. A draft and an open wizard are work of the user, and a
  // document is something to read to the end: a banner offers the review then.
  function onReviewPush() {
    if (!review.data) return;
    // An explore tab stays on its diagram: the walkthrough has its own tab.
    if (editorState.mode === "edit" || wizards.active || review.doc || (backTo && !reading)) review.missed = true;
    else void openReview();
  }

  // Open a saved walkthrough. It is a page of the project of today: the server
  // reads the document, and the code of that time is in it.
  async function openWalkthrough(id: string, step = 1) {
    if (!project || !leaveEdit()) return;
    walkthroughError = "";
    try {
      enterDocument(await api.walkthrough(project.id, id), step);
      go("document");
    } catch (e) {
      walkthroughError = (e as Error).message;
    }
  }
  let walkthroughError = $state("");

  // "Explore this diagram": a new tab with the page that has all the tools, and a
  // link back to this step. The walkthrough stays open in its own tab.
  function exploreHref(step: ReviewStep, show: string, vs: string): string {
    const ask: Explore = {
      diagram: step.diagram ?? "class",
      target: step.target ?? "",
      show,
      against: vs,
      focus: step.diagram === "class" ? step.focus : [],
    };
    return project ? window.location.pathname + exploreLink(where(project), ask, readingFrom()) : "#";
  }

  // The same classes, in the full model, on the page with all the tools.
  async function exploreNow(ask: Explore) {
    const { diagram, target, show, against: vs } = ask;
    if (diagram === "spine" || diagram === "components" || diagram === "architecture") {
      const key = { spine: "fn", components: "scope", architecture: "focusFile" }[diagram];
      return openBehaviour({ tab: diagram, [key]: target, against: vs });
    }
    setPendingFocus(diagram === "class" ? ask.focus : null);
    diagramState.pendingDiagram = { diagram, ...(target ? { name: target } : {}) };
    await selectModels(show, vs, true, true);
    if (modelError) {
      // Nothing takes these requests now. They must not act on the next model.
      setPendingFocus(null);
      diagramState.pendingDiagram = null;
    }
    go("browse");
    applyWorkspaceState(null);
  }

  // The link of an explore tab back to its step. In this tab: no new load.
  function backToWalkthrough(e: MouseEvent) {
    if (!backTo || e.ctrlKey || e.metaKey || e.shiftKey || e.button !== 0) return; // a new tab: the browser
    e.preventDefault();
    if (backTo.from === "review") void openReview(backTo.step);
    else void openWalkthrough(backTo.from.slice("walkthrough:".length), backTo.step);
  }

  function openDecision(d: Seen) {
    if (!d.ref.startsWith("history:")) return openWalkthrough(d.ref, d.step);
    void selectModels(d.ref, "", true);
    go("browse");
  }

  $effect(() => {
    const id = project && !isSynthetic ? project.id : null;
    if (id) return untrack(() => followReview(id, onReviewPush));
  });

  // The Checks page asks for the classes of its issues on the class diagram.
  async function onShowClasses(qualifiedNames: string[]) {
    if (qualifiedNames.length === 0) return;
    setPendingFocus(qualifiedNames);
    await selectModels("code", "");
    go("browse");
  }

  // A wizard asks for the code against the reference on the diagram page.
  async function showOnDiagram() {
    await selectModels("reference", "code");
    go("browse");
  }

  // A project with no `.cdec/` opens on the guide, once. After that the path
  // opens on its diagram, and the guide is one click away.
  async function landOnGuideOnce(p: ProjectInfo) {
    const seenKey = `cdec.guide-seen.${p.id}`;
    try {
      journey = await api.journey(p.id);
      if (journey.configured || localStorage.getItem(seenKey)) return;
      localStorage.setItem(seenKey, "1");
      if (project?.id === p.id && mode === "browse") go("guide");
    } catch {
      // The guide is a help. The diagram works without it.
    }
  }

  function launch(intent: HomeIntent) {
    leaveDocument();
    view = intent.kind === "parse" ? (intent.view ?? null) : null;
    cancelRename();
    // Every launch starts from the state of its view, or from a clean canvas.
    // The canvas state is one module-level object, so without this the filter
    // of the last project stays on the next one.
    applyWorkspaceState(view?.state ?? null);
    journey = null;
    openInEdit = false;
    shownXmi = null;
    against = "";
    side = "changes";
    frames.clear();
    modelError = "";
    shown = intent.kind === "parse" ? "code" : "given";
    codeParsed = intent.kind === "parse";
    if (intent.kind === "editor") {
      newBlank();
      setMode("edit");
      editorOnly = true;
      project = null;
      xmi = null;
      error = "";
      mode = "editor";
      return;
    }
    project = intent.project;
    overview = false;
    editorOnly = false;
    error = "";
    xmi = intent.xmi;
    // A folder opens on its project page. A named view opens on its diagram.
    mode = intent.kind === "parse" && intent.landing === "project" ? "guide" : "browse";
    if (intent.kind === "parse" && mode === "browse") void landOnGuideOnce(intent.project);
    site = null;
    if (intent.kind === "parse") void loadSite(intent.project);
  }

  // Synthetic projects (uploaded-XMI diffs) have ids starting with `u` and a
  // placeholder path. They can't be re-parsed or diffed against git refs.
  const isSynthetic = $derived(
    !!project && (project.path.startsWith("uploaded:") || project.id.startsWith("u")),
  );

  async function reparse() {
    if (!project) return;
    try {
      xmi = await api.parse(project.id);
      codeParsed = true;
      shownXmi = null;
      shown = "code";
      against = "";
      side = "changes";
      frames.clear();
      modelError = "";
    } catch (e) {
      error = (e as Error).message;
    }
  }

  function cancelRename() {
    editingName = null;
    renameError = "";
  }

  // Rename the open view in place (Enter or the OK button). A name the server
  // refuses stays in the field with the reason, so the user can correct it.
  async function renameView() {
    if (!project || !view || editingName === null) return;
    const name = editingName.trim();
    if (name === view.name) return cancelRename();
    try {
      const saved = await api.saveWorkspaceView(project.id, view.id, { name });
      view.name = saved.name;
      cancelRename();
    } catch (e) {
      renameError = (e as Error).message;
    }
  }

  function reset() {
    closeWizard();
    leaveDocument();
    project = null;
    site = null;
    overview = false;
    xmi = null;
    view = null;
    cancelRename();
    editorOnly = false;
    setMode("view");
    error = "";
    stopProposalPolling();
  }

  // ---- proposals that wait for a review ----------------------------------
  // The files are in `.cdec/proposals/`, so a proposal from a time when no
  // viewer ran shows when the project opens, and a new one shows within seconds.
  const PROPOSAL_POLL_MS = 4000;
  let hiddenNotice = $state("");
  const pending = $derived(project && assets.projectId === project.id ? waiting() : []);
  const notice = $derived(reviewNotice(pending));
  const noticeKey = $derived(pending.map((m) => m.ref).join("|"));
  // The Project page lists them, the diagram of a proposal has its own bar, and
  // in a review the agent leads to it.
  const showNotice = $derived(
    pending.length > 0 &&
      noticeKey !== hiddenNotice &&
      mode !== "guide" &&
      !reading &&
      !(mode === "browse" && pending.some((m) => m.ref === shown)),
  );

  $effect(() => {
    const id = project && !isSynthetic ? project.id : null;
    void wizards.done; // a page changed the models of the project
    if (!id) return;
    refreshAssets(id).catch(() => {});
    const timer = setInterval(async () => {
      try {
        const changed = await pollProposals(id);
        // A new push of the proposal on the canvas refreshes the diagram.
        if (changed.includes(shown) || changed.includes(against)) {
          frames.clear();
          await loadSide();
        }
      } catch {
        // The server is away for a moment. The next round tries again.
      }
    }, PROPOSAL_POLL_MS);
    return () => clearInterval(timer);
  });

  $effect(() => {
    document.title = pending.length > 0 ? `(${pending.length}) code-constraints` : "code-constraints";
  });

  function reviewNow() {
    if (pending.length === 1) void openAsset(pending[0]);
    else go("guide");
  }

  // ---- proposal live-refresh -------------------------------------------
  // When entered via a `cdec propose` deep link (?proposal=1), poll the
  // project's latest-proposal endpoint and hot-swap the XMI whenever the
  // agent pushes a new iteration. Drag positions and visibility filters are
  // keyed by stable ids in diagramState, so they survive the swap.
  let proposalTimer: ReturnType<typeof setInterval> | null = null;
  let proposalSeq = 0;

  function startProposalPolling(projectId: string, initialSeq: number) {
    stopProposalPolling();
    proposalSeq = initialSeq;
    proposalTimer = setInterval(async () => {
      try {
        const p = await api.latestProposal(projectId);
        if (p.seq > proposalSeq) {
          proposalSeq = p.seq;
          if (p.focus.length > 0) setPendingFocus(p.focus);
          xmi = { id: p.id, project_id: p.project_id };
        }
      } catch {
        // Server briefly unreachable or proposal gone — keep polling quietly.
      }
    }, 2500);
  }

  function stopProposalPolling() {
    if (proposalTimer !== null) clearInterval(proposalTimer);
    proposalTimer = null;
  }

  // Deep-link entry: `cdec ui parse` opens /?path=<dir>&lang=<lang>. Run the
  // same register+parse flow HomePage uses, then land on the class diagram.
  onMount(async () => {
    const q = startQuery;
    const path = q.get("path");
    const lang = q.get("lang");
    // The home page shows the folder that `cdec ui` ran in. A remote client
    // does not get it.
    const starting = api.start().then((s) => (here = s)).catch(() => null);

    // `cdec reference show` deep-links here with a pre-registered, already-diffed
    // XMI: ?xmi=<id>&project=<id>. Both ProjectInfo and XmiInfo are plain shapes,
    // so we can reconstruct them straight from the URL — no backend lookup. The
    // diff walkthrough activates on its own once /api/xmi/{id}/changes is non-empty.
    const xmiId = q.get("xmi");
    const projectId = q.get("project");
    // `cdec propose` adds &focus=A,B (pre-filter the class canvas to these
    // qualified names) and &proposal=1 (poll for newer pushes and hot-swap).
    const focus = (q.get("focus") ?? "")
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    if (focus.length > 0) setPendingFocus(focus);
    const isProposal = q.get("proposal") === "1";
    if (xmiId && projectId) {
      restoring = false; // A deep link opens its own model.
      const proj: ProjectInfo = {
        id: projectId,
        path: path ?? "",
        lang: (lang ?? "python") as ProjectInfo["lang"],
        codebase: "",
      };
      const x: XmiInfo = { id: xmiId, project_id: projectId };
      launch({ kind: "xmi_diff", project: proj, xmi: x });
      if (isProposal) {
        // Seed the sequence from the server so a stale tab still catches up.
        try {
          const p = await api.latestProposal(projectId);
          startProposalPolling(projectId, p.id === xmiId ? p.seq : 0);
        } catch {
          startProposalPolling(projectId, 0);
        }
      }
      // The deep link is the first entry of the history: Back leaves the app.
      history.replaceState(navState(), "", window.location.pathname);
      return;
    }

    if (path && lang) {
      // `cdec show` opens a tab with &review=1: the project, then its review.
      const isReview = q.get("review") === "1";
      const saved = q.get("walkthrough"); // `cdec walkthrough open`
      const ask = parseExplore(q); // "Explore this diagram" of a walkthrough
      const step = Number(q.get("step")) || 0;
      const target = { path, lang, codebase: q.get("codebase") ?? "" };
      if (ask) restoring = true; // The diagram is the first entry of the new tab, not the Project page.
      // An explore link keeps its address while the project loads: a reload then opens it again.
      if ((await openPath(target, isReview || saved || ask ? "project" : "diagram", !ask)) && saved) {
        restoring = true; // The document is the first entry, so Back leaves the app.
        await openWalkthrough(saved, step || 1);
        history.replaceState(navState(), "");
      } else if (isReview && project) {
        await openReview(step);
      } else if (ask && project) {
        await exploreNow(ask);
        history.replaceState(navState(), "");
        exploredKey = navKey(navState());
      }
    }
    // A new tab in a cdec project opens the project. The Home button writes an
    // entry of its own, so a reload of the home page stays there.
    else if (landing) {
      const s = await starting;
      if (s?.configured) await openSite(s, true);
    }
    // A reload, or Forward into the app from another site: the entry names the
    // project and the page, so they open again.
    else if (restoring) await onPopState({ state: history.state } as PopStateEvent);
    restoring = false;
    landing = false;
  });

  onMount(() => {
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  });
</script>

<div class="app">
  {#if !reading}
  <header>
    <h1>code-constraints</h1>
    {#if overview && site}
      <span class="path" title={site.root}>{site.root}</span>
      <button class="reset end" onclick={reset}>Home</button>
    {/if}
    {#if project}
      <span class="path" title={project.path}>{project.path}
        <span class="lang">{project.lang}</span>
      </span>
      {#if site && site.codebases.length > 1 && !isSynthetic}
        <select
          class="codebase"
          aria-label="Codebase"
          title="The codebase of the project that the pages show"
          value={project.codebase}
          onchange={onSwitch}
        >
          {#each site.codebases as c (c.name)}<option value={c.name}>{c.name}</option>{/each}
          <option value="/all">All codebases…</option>
        </select>
      {/if}
      {#if view && mode === "browse" && !shownXmi && editingName === null}
        <span class="view-title">
          <span
            class="view-name"
            title="{view.name} — the viewer saves this view while you work">{view.name}</span
          >
          <button
            class="rename-btn"
            title="Rename this view"
            aria-label="Rename this view"
            onclick={() => (editingName = view!.name)}>✎</button
          >
        </span>
      {:else if view && mode === "browse" && !shownXmi}
        <!-- A form: Enter in the field and the OK button both submit it. -->
        <form
          class="view-title"
          onsubmit={(e) => {
            e.preventDefault();
            void renameView();
          }}
        >
          <!-- svelte-ignore a11y_autofocus -->
          <input
            class="view-name-input"
            aria-label="View name"
            maxlength="80"
            autofocus
            bind:value={editingName}
            onfocus={(e) => e.currentTarget.select()}
            onkeydown={(e) => e.key === "Escape" && cancelRename()}
          />
          <button type="submit" class="rename-ok" title="Rename the view (Enter)">OK</button>
          {#if renameError}<span class="rename-error" role="alert">{renameError}</span>{/if}
        </form>
      {/if}
      <nav>
        {#if !isSynthetic}
          <button
            class:active={mode === "guide"}
            onclick={() => go("guide")}
            title="The diagrams and files of the project, the progress, and every task"
            >Project{#if pending.length > 0}<span
                class="count"
                aria-label="{pending.length} to review">{pending.length}</span
              >{/if}</button
          >
        {/if}
        <button
          class:active={mode === "browse"}
          onclick={() => go("browse")}
          title="The model of the code, the target, a snapshot. Show one, or compare two."
          >Diagrams</button
        >
        {#if !isSynthetic}
          <button
            class:active={mode === "behaviour"}
            onclick={() => go("behaviour")}
            title="What the code does: execution spines, the component view, the services and their relations"
            >Behaviour</button
          >
          <button
            class:active={mode === "rules"}
            onclick={() => go("rules")}
            title="The rules of rules.yaml, the constraint tags in the code, the locks"
            >Rules</button
          >
          <button
            class:active={mode === "checks"}
            onclick={() => go("checks")}
            title="The report of the check: the rules on a model, against a baseline"
            >Checks</button
          >
          {#if review.data}
            <button onclick={() => openReview(review.step)} title="What the agent shows you, and your comments">Review</button>
          {/if}
        {/if}
      </nav>
      {#if !isSynthetic}
        <button class="ghost" onclick={reparse} title="Read the source code again"
          >Re-parse</button
        >
      {/if}
      {#if xmi}
        <a
          class="export"
          href={`/api/xmi/${xmi.id}/source`}
          download={`${xmi.id}.xmi`}
          title="Download the XMI for the current view (equivalent to cdec parse --out)"
        >
          Download XMI
        </a>
      {/if}
      <button class="reset" onclick={reset}>Home</button>
    {/if}
  </header>
  {/if}
  {#if walkthroughError}
    <div class="review-notice" role="alert">
      <span class="grow">{walkthroughError}</span>
      <button onclick={() => (walkthroughError = "")}>Close</button>
    </div>
  {/if}
  {#if showNotice}
    <div class="review-notice" role="status">
      <Icon name="bell" />
      <span class="grow">{notice}</span>
      <button class="primary" onclick={reviewNow}>Review</button>
      <button onclick={() => (hiddenNotice = noticeKey)}>Later</button>
    </div>
  {/if}
  {#if backTo && project && !reading}
    <div class="review-notice back-to" role="navigation">
      <a
        href={window.location.pathname + readingLink(where(project), backTo)}
        onclick={backToWalkthrough}
        >← Back to the walkthrough{review.data && backTo.from === "review" ? `: ${review.data.title}` : ""}, step {backTo.step}</a
      >
      <span class="grow muted">This tab opened from the walkthrough. The walkthrough is still open in its own tab.</span>
    </div>
  {/if}
  {#if review.missed && review.data}
    <div class="review-notice" role="status">
      <Icon name="bell" />
      <span class="grow">The agent shows “{review.data.title}”.</span>
      <button class="primary" onclick={() => openReview()}>Show</button>
      <button onclick={() => (review.missed = false)}>Later</button>
    </div>
  {/if}
  <div class="content">
    {#if editorOnly}
      <EditorPage onexit={reset} />
    {:else if autoloading}
      <p class="autoload">Parsing <code>{autoloadPath}</code> …</p>
    {:else if overview && site}
      {#if error}<p class="error">{error}</p>{/if}
      <OverviewPage {site} onOpen={openCodebase} onAdd={() => setUpIn(site!.root, [])} />
    {:else if !project && (landing || restoring)}
      <p class="autoload">Opening…</p>
    {:else if !project}
      {#if error}<p class="error">{error}</p>{/if}
      <HomePage
        start={here}
        onLaunch={launch}
        onSite={openSite}
        onSetUp={(s) => (setup = { site: s, sources: [] })}
      />
    {:else if error}
      <p class="error">{error}</p>
    {:else if mode === "guide"}
      <GuidePage
        {project}
        {xmi}
        bind:status={journey}
        onGo={fromGuide}
        onOpen={openAsset}
        {onFolders}
        onSetUp={setUpIn}
        onTimeline={openTimeline}
        onEdit={editPlan}
        onWalkthrough={openWalkthrough}
      />
    {:else if mode === "behaviour"}
      <BehaviourPage {project} {onShowClasses} />
    {:else if mode === "rules"}
      <RulesPage {project} {xmi} section="rules" onSetUp={() => go("guide")} onGo={go} {onShowClasses} />
    {:else if mode === "checks"}
      <RulesPage {project} {xmi} section="checks" onSetUp={() => go("guide")} onGo={go} {onShowClasses} />
    {:else if reading && (review.doc ?? review.data)}
      <ReviewPage
        {project}
        data={(review.doc ?? review.data)!}
        drawings={review.doc?.drawings}
        onsee={openDecision}
        explore={exploreHref}
        onclose={() => go(behind)}
      />
    {:else if mode === "browse"}
      <div class="diagrams">
        {#if !isSynthetic}
          <ModelBar
            {project}
            show={shown}
            {against}
            busy={modelBusy}
            error={modelError}
            {side}
            diff={side === "changes" && against ? shownXmi : null}
            onselect={selectModels}
            onside={selectSide}
            onswap={() => selectModels(against, shown, true)}
            onopen={openAsset}
            ondecided={onProposalDecided}
          />
        {/if}
        <div class="canvas">
          <!-- The workspace view belongs to the parse of the code. Another
               model is a diagram to look at: the viewer does not save it. -->
          {#key editSeq}
            {#if shownXmi}
              <DiagramViewer xmi={shownXmi} startInEdit={openInEdit} />
            {:else if xmi}
              <DiagramViewer {xmi} bind:view startInEdit={openInEdit} />
            {/if}
          {/key}
        </div>
        {#if !isSynthetic}
          <TimelineDrawer
            {project}
            {shown}
            {against}
            bind:open={timelineOpen}
            start={timelineStart}
            onstarted={() => (timelineStart = "")}
            onSetUp={() => go("guide")}
            onShow={showFromTimeline}
            onEdit={editPlan}
          />
        {/if}
      </div>
    {/if}
  </div>
</div>

{#if project && !isSynthetic && !editorOnly}
  <WizardHost
    {project}
    {xmi}
    onParsed={(x) => {
      xmi = x;
      codeParsed = true;
    }}
    onShow={showOnDiagram}
  />
{/if}

<EditorModals />

{#if setup}
  <CodebaseForm
    site={setup.site}
    sources={setup.sources}
    onclose={() => (setup = null)}
    ondone={onSetUpDone}
  />
{/if}

<style>
  :global(:root) {
    --bg: #fafafa;
    --surface: #ffffff;
    --fg: #1a1a1a;
    --muted: #6b7280;
    --border: #e5e7eb;
    --accent: #2563eb;
    --hover: #f1f5f9;
  }
  :global(body) {
    margin: 0;
    background: var(--bg);
    color: var(--fg);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", sans-serif;
  }
  :global(html, body, #app) {
    height: 100%;
  }
  .app {
    display: flex;
    flex-direction: column;
    height: 100vh;
  }
  header {
    display: flex;
    align-items: center;
    gap: 1rem;
    padding: 0.75rem 1.25rem;
    background: var(--surface);
    border-bottom: 1px solid var(--border);
  }
  h1 { margin: 0; font-size: 1.1rem; white-space: nowrap; }
  /* The path gives way first: the page names and the actions stay on one line. */
  header button,
  header .export {
    white-space: nowrap;
    flex-shrink: 0;
  }
  nav { flex-shrink: 0; }
  .path {
    color: var(--muted);
    font-size: 0.875rem;
    font-family: ui-monospace, SFMono-Regular, monospace;
    max-width: 40rem;
    min-width: 4rem;
    flex-shrink: 1;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .codebase {
    font: inherit;
    font-size: 0.85rem;
    font-weight: 600;
    padding: 0.25rem 0.4rem;
    border: 1px solid var(--border);
    border-radius: 4px;
    background: var(--surface);
    color: var(--fg);
    flex-shrink: 0;
  }
  .view-title {
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
    margin: 0;
    flex-shrink: 0;
  }
  .view-name {
    font-size: 0.875rem;
    font-weight: 600;
    max-width: 16rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .rename-btn {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 0 0.3rem;
    cursor: pointer;
    color: var(--muted);
    font-size: 0.85rem;
    line-height: 1.4;
  }
  .rename-btn:hover {
    background: var(--hover);
    color: var(--fg);
  }
  .view-name-input {
    font: inherit;
    font-size: 0.875rem;
    font-weight: 600;
    width: 14rem;
    padding: 0.15rem 0.4rem;
    border: 1px solid var(--accent);
    border-radius: 4px;
    background: var(--surface);
    color: var(--fg);
  }
  .rename-ok {
    background: var(--accent);
    color: white;
    border: 1px solid var(--accent);
    border-radius: 4px;
    padding: 0.15rem 0.55rem;
    cursor: pointer;
    font-size: 0.8rem;
    line-height: 1.4;
  }
  .rename-ok:hover {
    background: #1d4ed8;
  }
  .rename-error {
    color: #c63a3a;
    font-size: 0.78rem;
    white-space: nowrap;
  }
  .lang {
    background: var(--hover);
    border-radius: 4px;
    padding: 0.05rem 0.4rem;
    margin-left: 0.4rem;
    font-size: 0.75rem;
    color: var(--fg);
  }
  nav { margin-left: auto; display: flex; gap: 0.25rem; }
  nav button,
  .ghost,
  .reset,
  .export {
    background: transparent;
    border: 1px solid var(--border);
    padding: 0.3rem 0.75rem;
    border-radius: 4px;
    cursor: pointer;
    color: var(--fg);
    text-decoration: none;
    font-size: 0.85rem;
    line-height: 1.4;
    display: inline-flex;
    align-items: center;
  }
  nav button.active {
    background: var(--accent);
    color: white;
    border-color: var(--accent);
  }
  .export {
    background: var(--accent);
    color: white;
    border-color: var(--accent);
  }
  .end {
    margin-left: auto;
  }
  .reset, .ghost {
    color: var(--muted);
  }
  .reset:hover, .ghost:hover, nav button:hover, .export:hover {
    background: var(--hover);
  }
  /* The page that is open keeps its colour under the pointer. */
  nav button.active:hover {
    background: var(--accent);
  }
  .export:hover {
    background: #1d4ed8;
  }
  .content {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
  }
  .diagrams {
    display: flex;
    flex-direction: column;
    height: 100%;
  }
  .canvas {
    flex: 1;
    min-height: 0;
  }
  .count {
    margin-left: 0.35rem;
    min-width: 1.05rem;
    padding: 0 0.25rem;
    box-sizing: border-box;
    border-radius: 999px;
    background: #dc2626;
    color: white;
    font-size: 0.7rem;
    line-height: 1.05rem;
    text-align: center;
  }
  .review-notice {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    padding: 0.45rem 1.25rem;
    background: #dbeafe;
    color: #1e3a8a;
    border-bottom: 1px solid #bfdbfe;
    font-size: 0.875rem;
  }
  .back-to a {
    color: inherit;
    font-weight: 600;
  }
  .back-to .muted {
    opacity: 0.75;
  }
  .review-notice .grow {
    flex: 1;
    min-width: 0;
  }
  .review-notice button {
    background: white;
    border: 1px solid #93c5fd;
    border-radius: 4px;
    padding: 0.2rem 0.65rem;
    color: inherit;
    cursor: pointer;
    font-size: 0.82rem;
  }
  .review-notice button.primary {
    background: var(--accent);
    border-color: var(--accent);
    color: white;
  }
  .error { color: #c63a3a; padding: 1rem; }
  .autoload { color: var(--muted); padding: 1rem; }
  .autoload code {
    background: var(--hover);
    padding: 0 0.3rem;
    border-radius: 3px;
  }
</style>
