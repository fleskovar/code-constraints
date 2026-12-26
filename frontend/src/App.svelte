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
    type ViewDiagram,
    type WorkspaceView,
    type XmiInfo,
  } from "./lib/api";
  import { orderPair, reviewNotice } from "./lib/assets";
  import { CODE, isKind, sameLoc, UNSAVED, type Loc } from "./lib/explorer";
  import { askRename, shot, snapshotTarget, takeSnapshot } from "./lib/state/assetActions.svelte";
  import { assets, pollProposals, refreshAssets, snapshots, waiting } from "./lib/state/assets.svelte";
  import { forgetViews, syncViews } from "./lib/state/modelViews.svelte";
  import Icon from "./components/journey/Icon.svelte";
  import RulesPage from "./components/journey/RulesPage.svelte";
  import WizardHost from "./components/journey/WizardHost.svelte";
  import { closeWizard, projectChanged, wizards } from "./components/journey/wizards.svelte";
  import AssetDialogs from "./components/AssetDialogs.svelte";
  import CodebaseForm from "./components/CodebaseForm.svelte";
  import ComparePage from "./components/ComparePage.svelte";
  import DiagramsPage from "./components/DiagramsPage.svelte";
  import HomePage, { type HomeIntent } from "./components/HomePage.svelte";
  import LibraryPage from "./components/LibraryPage.svelte";
  import OptionsPage from "./components/OptionsPage.svelte";
  import OverviewPage from "./components/OverviewPage.svelte";
  import ProjectPage from "./components/ProjectPage.svelte";
  import TimelinePage from "./components/TimelinePage.svelte";
  import { behaviourNav, openBehaviour } from "./lib/state/behaviourNav.svelte";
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
  import { plansOf } from "./lib/walkthrough";
  import { classViews, viewKey } from "./lib/state/classViews.svelte";
  import { applyWorkspaceState, viewOfLayout } from "./lib/views";
  import {
    exploreLink,
    fromQuery,
    parseExplore,
    parseFrom,
    readingLink,
    type Explore,
    type From,
  } from "./lib/links";

  // The pages of a project:
  //   guide     "Project": what the project has. The first page.
  //   browse    "Diagrams": a tree of the models, and one diagram of one model
  //   compare   the change from one model to another
  //   timeline  the snapshots and the plans, in time
  //   library   every asset, to open, rename and delete
  //   rules, checks, options
  // `review` shows what an agent shows, and `document` a saved walkthrough
  // (`review.doc`). Both fill the window: the other pages are one click away.
  const PAGES = [
    ["guide", "Project", "What the project has: diagrams, snapshots, plans, walkthroughs, rules"],
    ["browse", "Diagrams", "One diagram of one model: the code, a snapshot or a plan"],
    ["compare", "Compare", "What changed between two models"],
    ["timeline", "Timeline", "The snapshots and the plans, in time"],
    ["library", "Library", "Every asset: open it, rename it, delete it"],
    ["rules", "Rules", "The rules of rules.yaml, the constraint tags in the code, the locks"],
    ["checks", "Checks", "The report of the check: the rules on a model, against a baseline"],
  ] as const;
  type Mode =
    | "guide" | "browse" | "compare" | "timeline" | "library" | "rules" | "checks" | "options"
    | "editor" | "review" | "document";

  let project = $state<ProjectInfo | null>(null);
  // The folder that `cdec ui` ran in, for the home page.
  let here = $state<StartInfo | null>(null);
  // The project that holds the open codebase, with the others in it.
  let site = $state<StartInfo | null>(null);
  // The page of a project with several codebases. No codebase is open then.
  let overview = $state(false);
  // The dialog that sets up a project or adds a codebase.
  let setup = $state<{ site: StartInfo; sources: string[] } | null>(null);
  // The model of the code: the parse. A model from another command
  // (`cdec reference show`) is here too, and has no project (`isSynthetic`).
  let xmi = $state<XmiInfo | null>(null);
  // The Diagrams page: one diagram of one model.
  let loc = $state<Loc>(CODE);
  // The classes that the next page with a diagram shows, by qualified name.
  let focus = $state<string[] | null>(null);
  // "Explore" of a review shows the code as a model to look at, not in the layout of
  // the user: the classes of a step must not change that layout.
  let framed = $state(false);
  // The Compare page: the new model and the original, as model references.
  let pair = $state({ show: "", against: "" });
  // One more when a plan on the canvas changed on the disk.
  let planStamp = $state(0);
  // The step that the Timeline page selects, and the open part of two pages.
  let step = $state("");
  let librarySection = $state("all");
  let optionsSection = $state("codebase");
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
  // The settings and the counts of the project.
  let journey = $state<JourneyStatus | null>(null);
  // True for the next mount of the diagram: it opens in edit mode.
  let openInEdit = $state(false);
  // A new value mounts the diagram again, in edit mode.
  let editSeq = $state(0);
  let journeyError = $state("");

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
  function go(next: Mode) {
    if (next !== "document") leaveDocument();
    if (next === mode) return;
    // The edit mode is module-level state too. A page that shows a diagram
    // would open on the draft of the editor and not on its own model.
    if (!leaveEdit()) return;
    const reads = next === "review" || next === "document";
    // The Diagrams page sets the state of its own diagram when it opens.
    if (mode === "browse" || mode === "compare" || reads || reading) applyWorkspaceState(null);
    if (reads && !reading) behind = mode;
    if (next !== "browse") openInEdit = false;
    mode = next;
  }

  // Show one diagram of one model on the Diagrams page. `edit` opens it as a draft.
  // False: the user keeps the edits of another draft.
  function openLoc(next: Loc, options: { edit?: boolean; focus?: string[] | null; frame?: boolean } = {}): boolean {
    if (!leaveEdit()) return false;
    focus = options.focus?.length ? options.focus : null;
    // Some of the classes, and no saved view that names them: it is not the default view.
    loc = { ...next, ...(focus && next.kind === "class" ? { view: UNSAVED } : {}) };
    framed = options.frame ?? false;
    openInEdit = options.edit ?? false;
    if (openInEdit) editSeq++;
    go("browse");
    return true;
  }

  // Show two models on the Compare page. The later state is always the new model, or
  // the colours say the opposite of what happened. `exact` keeps the order: the swap
  // button, Back, and a goal that the assets do not list yet.
  function openCompare(show: string, against: string, exact = false, classes: string[] | null = null) {
    if (!leaveEdit()) return;
    const [a, b] = against && !exact ? orderPair(show, against, assets.items) : [show, against];
    pair = { show: a, against: b };
    focus = classes?.length ? classes : null;
    go("compare");
  }

  function openLibrary(section: string) {
    librarySection = section;
    go("library");
  }
  function openOptions(section: string) {
    optionsSection = section;
    go("options");
  }
  function openTimeline(next: string) {
    step = next;
    go("timeline");
  }

  // A snapshot or a plan that is gone (deleted here, or by `cdec`) leaves the pages that
  // show it. An explore link keeps its models: the page says what is missing.
  const missing = (ref: string) => /^(snapshot|proposal):/.test(ref) && !assets.items.some((m) => m.ref === ref);
  $effect(() => {
    if (!project || isSynthetic || !assets.ready || assets.projectId !== project.id || framed) return;
    if (missing(loc.ref)) {
      arriving = mode === "browse";
      loc = CODE;
    }
    if (!pair.show || missing(pair.show) || !pair.against || missing(pair.against)) {
      const newest = snapshots().find((s) => !s.outdated);
      const against = newest ? `snapshot:${newest.id}` : assets.items.some((m) => m.ref === "reference") ? "reference" : "";
      if (pair.show !== "code" || pair.against !== against) {
        arriving = mode === "compare";
        pair = { show: "code", against };
      }
    }
  });

  // The class diagram, a saved view or a review asks for a behaviour diagram: go to its
  // place. `BehaviourPage` reads the rest of the request. This runs before the effects
  // of the pages: the page that is open must not take a request for another model.
  $effect(() => {
    behaviourNav.enabled = !!project && !isSynthetic && ["python", "csharp", "typescript"].includes(project.lang);
  });
  let lastRequest = 0;
  $effect.pre(() => {
    const req = behaviourNav.request;
    if (!req || req.seq === lastRequest) return;
    lastRequest = req.seq;
    untrack(() => {
      if (!openLoc({ ref: req.at || "code", kind: req.tab, target: req.fn ?? req.scope ?? "" })) behaviourNav.request = null;
    });
  });

  // Edit a model on the Diagrams page as a plan. Save writes the plan
  // `plan.name` (a revision), or a new plan that starts from the snapshot `plan.base`.
  function editPlan(ref: string, plan: { name: string; base: string }) {
    if (!openLoc({ ref, kind: "class", target: "" }, { edit: true })) return;
    // After `openLoc`: leaving edit mode clears the plan target. The diagram
    // mounts later and reads it when it starts the edit.
    editorState.plan = plan;
  }
  // A new plan from a model. It hangs below its snapshot on the timeline; with no
  // snapshot, below the newest one.
  const newPlan = (ref: string) =>
    editPlan(ref, {
      name: "",
      base: ref.startsWith("snapshot:") ? ref.slice(9) : (assets.timeline?.plans.find((p) => p.ref === ref)?.base ?? ""),
    });

  // ---- the browser history ----------------------------------------------
  // Each page, each diagram and each comparison is one entry of the browser
  // history, so Back and Forward move between them. The entry
  // holds the project, so Back also goes from the home page to a project.
  type NavState = {
    page: Mode | "home" | "overview";
    project?: ProjectInfo;
    root?: string; // of the overview
    loc?: Loc;
    pair?: { show: string; against: string };
    section?: string; // of the Library and the Options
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
  // The page opened another diagram than the user asked for: that is no new entry.
  let arriving = false;
  const navKey = (s: NavState | null) => {
    if (s?.root) return `overview|${s.root}`;
    if (!s?.project) return "home";
    const place =
      s.page === "browse"
        ? `${s.loc?.ref}|${s.loc?.kind}|${s.loc?.target}|${s.loc?.view ?? ""}`
        : s.page === "compare"
          ? `${s.pair?.show}|${s.pair?.against}`
          : s.page === "document"
            ? s.doc
            : (s.section ?? "");
    return `${s.project.id}|${s.page}|${place}`;
  };
  const navState = (): NavState =>
    project
      ? {
          page: mode, project: $state.snapshot(project),
          ...(mode === "browse" ? { loc: $state.snapshot(loc) } : {}),
          ...(mode === "compare" ? { pair: $state.snapshot(pair) } : {}),
          ...(mode === "library" ? { section: librarySection } : {}),
          ...(mode === "options" ? { section: optionsSection } : {}),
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
    if (restoring || landing || editorOnly || autoloading) return;
    const address = addressOf(now);
    const replaces = arriving;
    arriving = false;
    if (navKey(history.state) !== navKey(now)) history[replaces ? "replaceState" : "pushState"](now, "", address);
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
      // The entries of an older version have other pages: the diagram of a behaviour
      // page was no part of the entry, and the timeline was a part of the diagrams.
      const old = to as { page: string; shown?: string };
      if (to.page === "browse") openLoc(to.loc ?? { ...CODE, ref: old.shown || "code" });
      else if (to.page === "compare" && to.pair) openCompare(to.pair.show, to.pair.against, true);
      else if (old.page === "behaviour") openLoc({ ref: "code", kind: "spine", target: "" });
      else if (old.page === "history") go("timeline");
      else {
        if (to.page === "library") librarySection = to.section ?? "all";
        if (to.page === "options") optionsSection = to.section ?? "codebase";
        go(to.page as Mode);
      }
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
    if (row && project && row.path !== project.path) await openCodebase(row);
    else await reparse();
    projectChanged(); // the snapshots of the old folders are outdated now
  }

  // The language changed. The id of a project has its language in it, so the
  // project opens again, on the same page.
  const onLanguage = (next: ProjectInfo) => openCodebase({ ...next, name: next.codebase, folders: [], error: "" });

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

  // A proposal opens with its own comparison and its own classes. When the agent explains
  // it in the open review, that is the place to read it and to decide.
  function reviewProposal(m: ModelChoice) {
    if (review.data && plansOf(review.data.steps, [m]).length) return void openReview(review.step);
    openCompare(m.ref, m.against || "code", false, m.focus);
  }

  // A saved view: its classes on the class diagram of the code, or one of its other
  // diagrams.
  function openView(filename: string, diagram?: ViewDiagram, ref = "code") {
    if (!project) return;
    if (diagram) {
      const target = diagram.kind === "spine" ? { fn: diagram.target } : diagram.kind === "components" ? { scope: diagram.target } : {};
      return openBehaviour({ tab: diagram.kind, ...target, at: "", view: filename });
    }
    openLoc({ ...CODE, ref, view: filename });
  }

  // The user decided on the proposal on the canvas. Show what comes next: the
  // goal against the code, or the code.
  function onProposalDecided(decision: "accepted" | "dismissed") {
    if (decision === "accepted") openCompare("reference", "code", true);
    else openLoc(CODE);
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
    pageError = "";
    try {
      enterDocument(await api.walkthrough(project.id, id), step);
      go("document");
    } catch (e) {
      pageError = (e as Error).message;
    }
  }
  let pageError = $state("");

  // The pages come from the disk, and the diagrams from a process that can be older: an
  // agent starts a viewer that no terminal shows, and an update does not stop it.
  const KILL = navigator.platform.startsWith("Win") ? "taskkill /F /PID" : "kill";
  let oldViewer = $state<{ pid: number | null } | null>(null);
  async function checkViewer() {
    try {
      const r = await fetch("/api/viewer");
      const now = r.ok ? await r.json() : { pid: null, outdated: r.status === 404 };
      oldViewer = now.outdated ? now : null;
    } catch {
      // No viewer answers. Each page says it with its own error.
    }
  }
  $effect(() => {
    void checkViewer();
    window.addEventListener("focus", checkViewer);
    return () => window.removeEventListener("focus", checkViewer);
  });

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
  function exploreNow(ask: Explore) {
    const { diagram, target, show, against } = ask;
    if (diagram === "spine" || diagram === "components" || diagram === "architecture") {
      const key = { spine: "fn", components: "scope", architecture: "focusFile" }[diagram];
      const at = !against && show.startsWith("snapshot:") ? show : "";
      return openBehaviour({ tab: diagram, [key]: target, against, at });
    }
    if (!isKind(diagram)) return;
    const classes = diagram === "class" ? ask.focus : null;
    framed = true;
    if (!against) return void openLoc({ ref: show, kind: diagram, target }, { focus: classes, frame: true });
    openCompare(show, against, false, classes);
    diagramState.pendingDiagram = { diagram, ...(target ? { name: target } : {}) };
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
    openLoc({ ref: d.ref, kind: "class", target: "" });
  }

  $effect(() => {
    const id = project && !isSynthetic ? project.id : null;
    if (id) return untrack(() => followReview(id, onReviewPush));
  });

  // Show these classes on the class diagram: the issues of a check, or the class of a
  // function. `ref` is the model.
  function showClasses(qualifiedNames: string[], ref = "code") {
    if (qualifiedNames.length > 0) openLoc({ ref, kind: "class", target: "" }, { focus: qualifiedNames });
  }

  $effect(() => {
    const id = project && !isSynthetic ? project.id : null;
    void wizards.done; // a page changed the project: read the counts again
    if (!id) return;
    api
      .journey(id)
      .then((s) => project?.id === id && ((journey = s), (journeyError = "")))
      .catch((e: Error) => project?.id === id && (journeyError = e.message));
  });
  const codeFolders = $derived((journey?.diagrams_folders ?? []).map((f) => (f === "." ? (project?.path ?? f) : f)));

  // The trees read the diagrams of each model again after a new parse.
  $effect.pre(() => {
    const [id, code] = [project?.id, xmi?.id];
    if (id && code) untrack(() => syncViews(id, code));
  });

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
    // Every launch starts from the state of its view, or from a clean canvas.
    // The canvas state is one module-level object, so without this the filter
    // of the last project stays on the next one.
    applyWorkspaceState(view?.state ?? null);
    journey = null;
    openInEdit = false;
    const first = view?.state?.diagram;
    loc = first && isKind(first.diagram) ? { ref: "code", kind: first.diagram, target: first.name ?? "", view: viewOfLayout(view?.state) } : CODE;
    if (intent.kind === "parse") {
      const key = (v: string) => viewKey(intent.project.id, "code", v);
      const home = view?.state?.home ?? (loc.view ? {} : view?.state?.nodePositions);
      classViews.homes[key("")] = new Map(loc.kind === "class" ? Object.entries(home ?? {}) : []);
      // The project opens with every class. The filter of the last visit is one row below
      // it in the tree. A layout that the user chose on the home page opens as it was.
      if (loc.view === UNSAVED && intent.landing === "project") {
        classViews.drafts[key(UNSAVED)] = { visible: diagramState.visibleClassIds, positions: diagramState.nodePositions, moved: false };
        loc.view = "";
      }
    }
    pair = { show: "", against: "" };
    focus = null;
    framed = false;
    step = "";
    pageError = "";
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

  // The short name of the project in the header.
  const projectName = $derived(
    (site?.root ?? project?.path ?? "").split("/").filter(Boolean).at(-1) ?? "",
  );

  // Synthetic projects (uploaded-XMI diffs) have ids starting with `u` and a
  // placeholder path. They can't be re-parsed or diffed against git refs.
  const isSynthetic = $derived(
    !!project && (project.path.startsWith("uploaded:") || project.id.startsWith("u")),
  );

  let parsing = $state(false);
  async function reparse() {
    if (!project) return;
    parsing = true;
    try {
      xmi = await api.parse(project.id);
    } catch (e) {
      pageError = (e as Error).message;
    } finally {
      parsing = false;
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
  // The Project page and the Library list them, the diagram of a proposal has its own
  // bar, and in a review the agent leads to it.
  const showNotice = $derived(
    pending.length > 0 &&
      noticeKey !== hiddenNotice &&
      mode !== "guide" &&
      mode !== "library" &&
      !reading &&
      !pending.some((m) => m.ref === (mode === "browse" ? loc.ref : mode === "compare" ? pair.show : "")),
  );

  $effect(() => {
    const id = project && !isSynthetic ? project.id : null;
    void wizards.done; // a page changed the models of the project
    void review.data?.is_saved; // a save adds a walkthrough
    void review.data?.answered; // the answers can decide on a plan, and add a past review
    if (!id) return;
    refreshAssets(id).catch(() => {});
    const timer = setInterval(async () => {
      try {
        const changed = await pollProposals(id);
        if (!changed.length) return;
        forgetViews(changed);
        // A new push of the proposal on the canvas refreshes the diagram.
        if ([loc.ref, pair.show, pair.against].some((ref) => changed.includes(ref))) planStamp++;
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
    if (pending.length === 1) reviewProposal(pending[0]);
    else openLibrary("review");
  }

  // The message about a new snapshot goes away by itself.
  $effect(() => {
    if (!shot.message) return;
    const timer = setTimeout(() => (shot.message = ""), 15000);
    return () => clearTimeout(timer);
  });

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
        exploreNow(ask);
        await tick(); // A behaviour diagram opens from an effect.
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
    <button class="home" onclick={reset} title="All projects">code-constraints</button>
    {#if overview && site}
      <span class="path" title={site.root}>{site.root}</span>
    {/if}
    {#if project}
      <span class="sep" aria-hidden="true">/</span>
      <span class="name" title={project.path}>{projectName}</span>
      {#if site && site.codebases.length > 1 && !isSynthetic}
        <span class="sep" aria-hidden="true">/</span>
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
      {#if !isSynthetic}
        <nav aria-label="The pages of the project">
          {#each PAGES as [id, label, hint] (id)}
            <button class:active={mode === id} aria-current={mode === id ? "page" : undefined} title={hint} onclick={() => go(id)}
              >{label}{#if id === "guide" && pending.length > 0}<span class="count" aria-label="{pending.length} to review">{pending.length}</span
                >{/if}</button
            >
          {/each}
          {#if review.data}
            <button onclick={() => openReview(review.step)} title="What the agent shows you, and your comments">Review</button>
          {/if}
        </nav>
        <button class="tool" disabled={parsing} onclick={reparse} title="Read the source code again" aria-label="Read the source code again"
          ><Icon name="refresh" size={17} /></button
        >
        <button
          class="tool"
          class:active={mode === "options"}
          aria-current={mode === "options" ? "page" : undefined}
          onclick={() => openOptions(optionsSection)}
          title="Options: the language, the code folders, the engine, the automatic checks"><Icon name="gear" size={17} /> Options</button
        >
      {:else if xmi}
        <a class="tool end" href={`/api/xmi/${xmi.id}/source`} download={`${xmi.id}.xmi`}>Download the XMI</a>
      {/if}
    {/if}
  </header>
  {/if}
  {#if oldViewer}
    <div class="review-notice" role="alert">
      <span class="grow"
        >This viewer runs an older version of code-constraints than the one that is installed, so its diagrams are the old ones.
        Stop it{#if oldViewer.pid}&nbsp;with <code>{KILL} {oldViewer.pid}</code>{/if}, then run
        <code>cdec ui</code> again and reload this page.</span
      >
    </div>
  {/if}
  {#if pageError}
    <div class="review-notice" role="alert">
      <span class="grow">{pageError}</span>
      <button onclick={() => (pageError = "")}>Close</button>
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
      <ProjectPage
        {project}
        status={journey}
        name={projectName}
        several={(site?.codebases.length ?? 0) > 1}
        error={journeyError}
        onopen={openLoc}
        oncompare={openCompare}
        onreview={reviewProposal}
        onview={openView}
        onwalkthrough={openWalkthrough}
        onplan={newPlan}
        ontimeline={openTimeline}
        onlibrary={openLibrary}
        onoptions={openOptions}
        ongo={go}
        onsetup={setUpIn}
        onlanguage={onLanguage}
      />
    {:else if mode === "compare"}
      <ComparePage
        {project}
        show={pair.show}
        against={pair.against}
        stamp={`${xmi?.id}|${planStamp}`}
        bind:focus
        onselect={openCompare}
        onopen={(ref) => openLoc({ ref, kind: "class", target: "" })}
        ondecided={onProposalDecided}
      />
    {:else if mode === "timeline"}
      <TimelinePage
        {project}
        bind:step
        onopen={openLoc}
        oncompare={openCompare}
        onEdit={editPlan}
        onoptions={openOptions}
        onlibrary={openLibrary}
      />
    {:else if mode === "library"}
      <LibraryPage
        {project}
        section={librarySection}
        onsection={(id) => (librarySection = id)}
        onopen={openLoc}
        oncompare={openCompare}
        onreview={reviewProposal}
        onview={openView}
        onwalkthrough={openWalkthrough}
        onplan={newPlan}
        ontimeline={openTimeline}
      />
    {:else if mode === "options"}
      <OptionsPage
        {project}
        {site}
        status={journey}
        {xmi}
        section={optionsSection}
        onsection={(id) => (optionsSection = id)}
        onstatus={(next) => (journey = next)}
        onlanguage={onLanguage}
        onfolders={onFolders}
        oncodebase={(c) => openCodebase(c)}
        onsetup={setUpIn}
        onreparse={reparse}
        onreference={() => openLoc({ ref: "reference", kind: "class", target: "" })}
        onlibrary={openLibrary}
      />
    {:else if mode === "rules"}
      <RulesPage {project} {xmi} section="rules" onSetUp={() => go("guide")} onGo={go} onShowClasses={showClasses} />
    {:else if mode === "checks"}
      <RulesPage {project} {xmi} section="checks" onSetUp={() => go("guide")} onGo={go} onShowClasses={showClasses} />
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
      <DiagramsPage
        {project}
        {xmi}
        {loc}
        bind:view
        bind:focus
        folders={codeFolders}
        {framed}
        startInEdit={openInEdit}
        {editSeq}
        stamp={planStamp}
        busy={shot.busy}
        synthetic={isSynthetic}
        onopen={(next) => {
          if (!sameLoc(next, loc) || framed || editorState.mode === "edit") openLoc(next);
        }}
        onarrive={(next) => {
          arriving = true;
          loc = next;
        }}
        onview={openView}
        oncompare={openCompare}
        onplan={newPlan}
        onsnapshot={() => project && takeSnapshot(project.id)}
        onlibrary={openLibrary}
        onoptions={() => openOptions("codebase/language")}
        onlanguage={onLanguage}
        ondecided={onProposalDecided}
        onShowClasses={(names) => showClasses(names, loc.ref)}
      />
    {/if}
  </div>
</div>

{#if project && !isSynthetic && !editorOnly}
  <WizardHost
    {project}
    {xmi}
    onParsed={(x) => (xmi = x)}
    onShow={() => openCompare("reference", "code")}
  />
  {#if shot.message || shot.error}
    <div class="toast" class:bad={!!shot.error} role="status">
      <Icon name="camera" />
      <span class="grow">{shot.error || shot.message}</span>
      {#if shot.taken}
        {@const s = shot.taken}
        <button onclick={() => ((shot.message = ""), openLoc({ ref: `snapshot:${s.id}`, kind: "class", target: "" }))}>Open</button>
        <button onclick={() => ((shot.message = ""), askRename(snapshotTarget(s)))}>Rename…</button>
      {/if}
      <button aria-label="Close" onclick={() => (shot.message = shot.error = "")}>×</button>
    </div>
  {/if}
{/if}

<EditorModals />
{#if project}<AssetDialogs {project} />{/if}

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
    gap: 0.6rem;
    padding: 0.5rem 1rem;
    background: var(--surface);
    border-bottom: 1px solid var(--border);
  }
  .home {
    border: 0;
    background: none;
    padding: 0;
    font: inherit;
    font-size: 0.95rem;
    font-weight: 700;
    color: var(--fg);
    cursor: pointer;
  }
  .home:hover {
    color: var(--accent);
  }
  .sep {
    color: var(--muted);
  }
  header button,
  header .tool {
    white-space: nowrap;
    flex-shrink: 0;
  }
  /* The name gives way first: the page names stay on one line. */
  .name {
    font-weight: 600;
    min-width: 3rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .path {
    color: var(--muted);
    font-size: 0.875rem;
    font-family: ui-monospace, SFMono-Regular, monospace;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .codebase {
    font: inherit;
    font-size: 0.85rem;
    font-weight: 600;
    padding: 0.2rem 0.4rem;
    border: 1px solid var(--border);
    border-radius: 4px;
    background: var(--surface);
    color: var(--fg);
    flex-shrink: 0;
  }
  nav {
    display: flex;
    gap: 0.15rem;
    margin: 0 auto 0 1rem;
    flex-shrink: 0;
  }
  nav button,
  .tool {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    background: none;
    border: 0;
    border-radius: 4px;
    padding: 0.35rem 0.7rem;
    font-size: 0.88rem;
    line-height: 1.4;
    color: var(--fg);
    text-decoration: none;
    cursor: pointer;
  }
  nav button:hover,
  .tool:hover {
    background: var(--hover);
  }
  nav button.active,
  .tool.active {
    background: #dbeafe;
    color: #1e40af;
    font-weight: 600;
  }
  .tool:disabled {
    opacity: 0.5;
  }
  .end {
    margin-left: auto;
  }
  .content {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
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
  .toast {
    position: fixed;
    right: 1rem;
    bottom: 1rem;
    z-index: 40;
    display: flex;
    align-items: center;
    gap: 0.6rem;
    max-width: 36rem;
    padding: 0.6rem 0.8rem;
    border-radius: 8px;
    background: #0f172a;
    color: white;
    font-size: 0.875rem;
    box-shadow: 0 8px 24px rgba(15, 23, 42, 0.3);
  }
  .toast.bad {
    background: #991b1b;
  }
  .toast button {
    background: rgba(255, 255, 255, 0.14);
    border: 0;
    border-radius: 4px;
    padding: 0.25rem 0.6rem;
    color: inherit;
    cursor: pointer;
  }
  .error { color: #c63a3a; padding: 1rem; }
  .autoload { color: var(--muted); padding: 1rem; }
  .autoload code {
    background: var(--hover);
    padding: 0 0.3rem;
    border-radius: 3px;
  }
</style>
