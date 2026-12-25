<script lang="ts">
  // The tree on the left of the Diagrams page. First level: the models of the
  // project (the code, the target, each snapshot, each plan). Below a model: the
  // diagrams that it has. One click shows one diagram of one model, alone.
  import "./journey/journey.css";
  import { type Lang, type ModelChoice, type ViewDiagram } from "../lib/api";
  import {
    classViewRows,
    isBranch,
    isSavedView,
    modelTree,
    sameLoc,
    shortName,
    UNSAVED,
    viewNodes,
    type Loc,
    type ViewKind,
    type ViewLeaf,
    type ViewNode,
  } from "../lib/explorer";
  import { askRemove, askRename, canChange, modelTarget } from "../lib/state/assetActions.svelte";
  import { assets, snapshotOf } from "../lib/state/assets.svelte";
  import { classViews, dropDraft, viewKey } from "../lib/state/classViews.svelte";
  import { diagramState } from "../lib/state/diagram.svelte";
  import { loadViews, viewsOf } from "../lib/state/modelViews.svelte";
  import { diagramLabel } from "../lib/diffMarks";
  import ContextMenu, { type MenuEntry } from "./journey/ContextMenu.svelte";
  import Icon, { type IconName } from "./journey/Icon.svelte";
  import { openWizard } from "./journey/wizards.svelte";

  let {
    projectId,
    lang,
    loc,
    busy = false,
    onopen,
    onview,
    oncompare,
    onplan,
    onsnapshot,
    onlibrary,
  }: {
    projectId: string;
    lang: Lang;
    loc: Loc;
    /** A snapshot is being taken. */
    busy?: boolean;
    onopen: (loc: Loc) => void;
    /** Open a saved view: its classes, or one of its behaviour diagrams. */
    onview: (filename: string, diagram?: ViewDiagram) => void;
    /** Go to the Compare page with this model and the code of today. */
    oncompare: (ref: string) => void;
    /** Start a plan from a model. */
    onplan: (ref: string) => void;
    onsnapshot: () => void;
    onlibrary: (section: string) => void;
  } = $props();

  const ICONS: Record<ViewKind, IconName> = {
    class: "boxes",
    package: "package",
    components: "components",
    architecture: "building",
    spine: "spine",
    sequence: "sequence",
    activity: "activity",
  };
  const MODEL_ICONS: Partial<Record<ModelChoice["kind"], IconName>> = {
    code: "code",
    reference: "flag",
    snapshot: "camera",
    proposal: "proposal",
    file: "file",
    history: "clock",
  };
  const EMPTY: Record<string, string> = {
    snapshots: "No snapshot yet",
    plans: "No plan yet",
  };

  let menu: ContextMenu | undefined = $state();
  const tree = $derived(modelTree(assets.items, loc.ref));
  // The classes of a view are below each class diagram. Its behaviour diagrams are here.
  const savedDiagrams = $derived(assets.views.filter((v) => v.diagrams.length > 0));

  const draftOf = (ref: string, view: string) => classViews.drafts[viewKey(projectId, ref, view)];
  // The filter that is not saved: on the canvas now, or left there a moment ago.
  function unsavedOf(ref: string): number | null {
    const open = loc.ref === ref && loc.kind === "class" && loc.view === UNSAVED;
    return (open ? diagramState.visibleClassIds : draftOf(ref, UNSAVED)?.visible)?.size ?? (open ? 0 : null);
  }

  // The open branches. The snapshots and the plans start open; a model opens with
  // the page on it.
  let open = $state<Record<string, boolean>>({ snapshots: true, plans: true, other: true });
  $effect(() => {
    const ref = loc.ref;
    const group = tree.groups.find((g) => g.items.some((m) => m.ref === ref));
    open[ref] = true;
    if (group) open[group.id] = true;
    if (["class", "spine", "sequence", "activity"].includes(loc.kind)) open[`${ref}/${loc.kind}`] = true;
  });
  // Read the diagrams of each open model. After a new parse the entries are gone, so this runs again.
  $effect(() => {
    const listed = [...tree.roots, ...tree.groups.filter((g) => open[g.id]).flatMap((g) => g.items)];
    for (const m of listed) if (open[m.ref] && !m.error && !viewsOf(m.ref)) void loadViews(m.ref);
  });

  function discardUnsaved(ref: string) {
    // First away from it, or the page keeps the draft again.
    if (loc.ref === ref && loc.view === UNSAVED) onopen({ ref, kind: "class", target: "" });
    dropDraft(viewKey(projectId, ref, UNSAVED));
  }

  const toggle = (id: string) => (open[id] = !open[id]);
  const isCurrent = (ref: string, l: ViewLeaf) =>
    sameLoc(loc, { ref, kind: l.kind, target: l.target }) ||
    (loc.ref === ref && l.kind === "components" && loc.kind === "components");

  // The spine that is open is in the tree, also when the list does not name it.
  function itemsOf(ref: string, node: ViewNode): ViewLeaf[] {
    if (!isBranch(node)) return [];
    if (node.kind !== "spine" || loc.ref !== ref || loc.kind !== "spine" || !loc.target) return node.items;
    if (node.items.some((i) => i.target === loc.target)) return node.items;
    return [{ kind: "spine", target: loc.target, label: shortName(loc.target) }, ...node.items];
  }

  // Short, so the name has the room: the year shows only when it is another one.
  const day = (iso: string) => {
    const d = new Date(iso);
    const year = d.getFullYear() === new Date().getFullYear() ? undefined : ("2-digit" as const);
    return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year });
  };

  function modelMenu(e: MouseEvent, m: ModelChoice) {
    e.stopPropagation();
    const entries: MenuEntry[] = [{ label: "Open", action: () => onopen({ ref: m.ref, kind: "class", target: "" }) }];
    if (m.ref !== "code") entries.push({ label: "Compare with the code of today", action: () => oncompare(m.ref) });
    entries.push({ label: "New plan from here…", action: () => onplan(m.ref) });
    if (canChange(m.ref))
      entries.push(
        null,
        { label: "Rename…", action: () => askRename(modelTarget(m)) },
        { label: "Delete…", action: () => askRemove([modelTarget(m)]) },
      );
    void menu?.open(e, m.label, entries);
  }

  function viewMenu(e: MouseEvent, filename: string, label: string) {
    e.stopPropagation();
    const target = { ref: `view:${filename}`, label };
    void menu?.open(e, label, [
      { label: "Rename…", action: () => askRename(target) },
      { label: "Delete…", action: () => askRemove([target]) },
    ]);
  }
</script>

{#snippet chevron(id: string, label: string)}
  <button class="chev" aria-expanded={!!open[id]} aria-label="{open[id] ? 'Close' : 'Open'} {label}" onclick={() => toggle(id)}
    >{open[id] ? "▾" : "▸"}</button
  >
{/snippet}

{#snippet leaf(ref: string, l: ViewLeaf)}
  <li>
    <button
      class="leaf"
      class:current={isCurrent(ref, l)}
      aria-current={isCurrent(ref, l) ? "page" : undefined}
      title={l.target || l.label}
      onclick={() => onopen({ ref, kind: l.kind, target: l.target })}
      ><Icon name={ICONS[l.kind]} size={13} /><span class="name">{l.label}</span></button
    >
  </li>
{/snippet}

{#snippet classDiagram(ref: string)}
  {@const id = `${ref}/class`}
  <li>
    <div class="row-line">
      {@render chevron(id, "Class diagram")}
      <button class="leaf" title="The default view: every class" onclick={() => onopen({ ref, kind: "class", target: "" })}
        ><Icon name={ICONS.class} size={13} /><span class="name">Class diagram</span></button
      >
    </div>
    {#if open[id]}
      <ul>
        {#each classViewRows(unsavedOf(ref), assets.views) as v (v.view)}
          {@const current = sameLoc(loc, { ref, kind: "class", target: "", view: v.view })}
          {@const draft = isSavedView(v.view) && !!draftOf(ref, v.view)}
          <li>
            <!-- svelte-ignore a11y_no_static_element_interactions -->
            <div class="row-line" oncontextmenu={(e) => isSavedView(v.view) && viewMenu(e, v.view, v.label)}>
              <button
                class="leaf"
                class:current
                class:unsaved={v.view === UNSAVED}
                aria-current={current ? "page" : undefined}
                title={v.view === UNSAVED
                  ? "The classes that you chose. “Save view…” above the diagram gives them a name."
                  : v.view
                    ? `${v.label}${draft ? "\nIt has changes that are not saved." : ""}`
                    : "Every class of this model"}
                onclick={() => onopen({ ref, kind: "class", target: "", view: v.view })}
                ><Icon name={v.view ? "eye" : "boxes"} size={13} /><span class="name">{v.label}</span>{#if draft}<span class="dot"></span>{/if}<span class="n"
                  >{v.classes ?? ""}</span
                ></button
              >
              {#if isSavedView(v.view)}
                <button class="icon more" aria-label="Actions for {v.label}" title="Rename, delete" onclick={(e) => viewMenu(e, v.view, v.label)}
                  ><Icon name="more" size={14} /></button
                >
              {:else if v.view === UNSAVED}
                <button class="icon more" aria-label="Discard the unsaved view" title="Discard it" onclick={() => discardUnsaved(ref)}>✕</button>
              {/if}
            </div>
          </li>
        {/each}
      </ul>
    {/if}
  </li>
{/snippet}

{#snippet views(ref: string)}
  {@const entry = viewsOf(ref)}
  <ul>
    {#if !entry || (!entry.views && !entry.error)}
      <li class="hint">Reading its diagrams…</li>
    {:else if entry.error}
      <li class="hint error">{entry.error}</li>
    {:else if entry.views}
      {#each viewNodes(entry.views) as node (node.kind)}
        {#if isBranch(node)}
          {@const id = `${ref}/${node.kind}`}
          <li>
            <div class="row-line">
              {@render chevron(id, node.label)}
              <button class="leaf" onclick={() => toggle(id)}
                ><span class="name">{node.label}</span><span class="n">{node.items.filter((i) => i.target).length || ""}</span></button
              >
            </div>
            {#if open[id]}
              <ul>{#each itemsOf(ref, node) as l (l.target)}{@render leaf(ref, l)}{/each}</ul>
            {/if}
          </li>
        {:else if node.kind === "class"}
          {@render classDiagram(ref)}
        {:else}
          {@render leaf(ref, node)}
        {/if}
      {:else}
        <li class="hint">This model has no class.</li>
      {/each}
      {#if ref === "code" && entry.views.classes > 0 && !entry.views.sequences.length}
        <!-- The user looks for this kind: say why it is not here. -->
        {#if lang === "python" || lang === "csharp"}
          <li class="hint">
            No sequence yet. <button class="link" title="A function with the tag “spine” gets a sequence diagram" onclick={() => openWizard({ kind: "tag", tag: "spine" })}
              >Tag a function…</button
            >
          </li>
        {:else}
          <li class="hint" title="cdec draws sequence and activity diagrams for Python and C#. A spine shows the steps of one function in every language here.">
            Sequences: Python and C# only ⓘ
          </li>
        {/if}
      {/if}
      {#if entry.views.note && ref !== "code" && ref.startsWith("snapshot:")}
        <li class="hint" title={entry.views.note}>Recorded diagrams only ⓘ</li>
      {/if}
    {/if}
  </ul>
{/snippet}

{#snippet model(m: ModelChoice, label: string)}
  {@const old = snapshotOf(m.ref)?.outdated ?? ""}
  <li>
    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <div class="row-line" class:on={loc.ref === m.ref} oncontextmenu={(e) => modelMenu(e, m)}>
      {@render chevron(m.ref, label)}
      <button
        class="model"
        title={[label, m.detail, old, m.error].filter(Boolean).join("\n")}
        onclick={() => onopen({ ref: m.ref, kind: "class", target: "" })}
      >
        <Icon name={MODEL_ICONS[m.kind] ?? "code"} size={14} />
        <span class="name">{label}</span>
        {#if old}<span class="dot" title={old}></span>{/if}
        {#if m.pending}<span class="tag">to review</span>{/if}
        {#if m.created && m.kind !== "reference"}<span class="n">{day(m.created)}</span>{/if}
      </button>
      <button class="icon more" aria-label="Actions for {label}" title="Rename, delete, compare" onclick={(e) => modelMenu(e, m)}
        ><Icon name="more" size={14} /></button
      >
    </div>
    {#if open[m.ref]}{#if m.error}<ul><li class="hint error">{m.error}</li></ul>{:else}{@render views(m.ref)}{/if}{/if}
  </li>
{/snippet}

<nav class="jy tree" aria-label="The models of the project and their diagrams">
  <ul class="top">
    {#each tree.roots as m (m.ref)}
      {@render model(m, m.ref === "code" ? "Code of today" : m.label)}
    {/each}
    {#each tree.groups as g (g.id)}
      {#if g.items.length > 0 || EMPTY[g.id]}
        <li class="group">
          <div class="row-line head">
            {@render chevron(g.id, g.title)}
            <button class="title" onclick={() => toggle(g.id)}>{g.title} <span class="n">{g.items.length}</span></button>
            {#if g.id === "snapshots"}
              <button class="icon" disabled={busy} title="Take a snapshot of the code of today" aria-label="Take a snapshot" onclick={onsnapshot}
                ><Icon name="camera" size={15} /></button
              >
            {:else if g.id === "plans"}
              <button class="icon" title="New plan: edit a copy of the code" aria-label="New plan" onclick={() => onplan("code")}
                ><Icon name="pencil" size={14} /></button
              >
            {/if}
            {#if g.id !== "other"}
              <button class="icon" title="See them all in the Library" aria-label="{g.title} in the Library" onclick={() => onlibrary(g.id)}
                ><Icon name="book" size={14} /></button
              >
            {/if}
          </div>
          {#if open[g.id]}
            <ul>
              {#each g.items as m (m.ref)}{@render model(m, m.label)}{:else}<li class="hint">{EMPTY[g.id]}</li>{/each}
            </ul>
          {/if}
        </li>
      {/if}
    {/each}
    {#if savedDiagrams.length}
      <li class="group">
        <div class="row-line head">
          {@render chevron("views", "Saved behaviour diagrams")}
          <button class="title" onclick={() => toggle("views")}>Saved behaviour <span class="n">{savedDiagrams.length}</span></button>
          <button class="icon" title="See them all in the Library" aria-label="Saved views in the Library" onclick={() => onlibrary("views")}
            ><Icon name="book" size={14} /></button
          >
        </div>
        {#if open.views}
          <ul>
            {#each savedDiagrams as v (v.filename)}
              {@const id = `view:${v.filename}`}
              <li>
                <!-- svelte-ignore a11y_no_static_element_interactions -->
                <div class="row-line" oncontextmenu={(e) => viewMenu(e, v.filename, v.name)}>
                  {@render chevron(id, v.name)}
                  <button class="model" onclick={() => toggle(id)}><Icon name="eye" size={14} /><span class="name">{v.name}</span></button>
                  <button class="icon more" aria-label="Actions for {v.name}" onclick={(e) => viewMenu(e, v.filename, v.name)}
                    ><Icon name="more" size={14} /></button
                  >
                </div>
                {#if open[id]}
                  <ul>
                    {#each v.diagrams as d, i (i)}
                      <li>
                        <button class="leaf" onclick={() => onview(v.filename, d)} title="{d.kind} {d.target}"
                          ><Icon name={ICONS[d.kind]} size={13} /><span class="name">{diagramLabel(d)}</span></button
                        >
                      </li>
                    {/each}
                  </ul>
                {/if}
              </li>
            {/each}
          </ul>
        {/if}
      </li>
    {/if}
  </ul>
</nav>
<ContextMenu bind:this={menu} />

<style>
  .tree {
    font-size: 0.82rem;
    padding: 0.5rem 0.35rem 1rem;
    overflow-y: auto;
    flex: 1;
    min-height: 0;
  }
  ul {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  /* Each level goes in under the chevron of its parent, with a guide line. */
  .tree ul ul {
    margin-left: 0.55rem;
    padding-left: 0.45rem;
    border-left: 1px solid var(--border);
  }
  .group {
    margin-top: 0.6rem;
  }
  .row-line {
    display: flex;
    align-items: center;
    border-radius: 4px;
  }
  .row-line:hover {
    background: var(--hover);
  }
  .row-line.on > .model .name {
    font-weight: 600;
  }
  .tree button {
    border: 0;
    background: none;
    font: inherit;
    font-size: 0.82rem;
    border-radius: 4px;
  }
  .tree button:hover:not(:disabled) {
    background: none;
  }
  .tree .chev {
    flex: none;
    width: 1.1rem;
    padding: 0.2rem 0;
    color: var(--muted);
    font-size: 0.7rem;
  }
  .tree .title {
    flex: 1;
    text-align: left;
    padding: 0.2rem 0.1rem;
    font-size: 0.72rem;
    font-weight: 600;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: var(--muted);
  }
  .tree .model,
  .tree .leaf {
    flex: 1;
    min-width: 0;
    width: 100%;
    display: flex;
    align-items: center;
    gap: 0.4rem;
    padding: 0.22rem 0.3rem;
    text-align: left;
    color: var(--fg);
  }
  .tree .leaf:hover:not(:disabled) {
    background: var(--hover);
  }
  .tree .leaf.current,
  .tree .leaf.current:hover {
    background: #dbeafe;
    color: #1e40af;
    font-weight: 600;
  }
  .tree :global(svg) {
    flex: none;
    opacity: 0.75;
  }
  .name {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .tree .leaf.unsaved .name {
    font-style: italic;
  }
  .n {
    color: var(--muted);
    font-size: 0.7rem;
    font-weight: 400;
    white-space: nowrap;
  }
  .tag {
    font-size: 0.68rem;
    padding: 0 0.35rem;
    border-radius: 999px;
    background: #dbeafe;
    color: #1e40af;
    white-space: nowrap;
  }
  .dot {
    flex: none;
    width: 0.5rem;
    height: 0.5rem;
    border-radius: 50%;
    background: #f59e0b;
  }
  /* The actions of a row show under the pointer. A keyboard reaches them too. */
  .more {
    opacity: 0;
  }
  .row-line:hover .more,
  .row-line.on .more,
  .more:focus-visible {
    opacity: 1;
  }
  .hint {
    padding: 0.2rem 0.3rem;
    color: var(--muted);
    font-size: 0.76rem;
  }
</style>
