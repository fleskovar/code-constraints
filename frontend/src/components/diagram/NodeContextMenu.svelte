<script lang="ts">
  import { tick } from "svelte";
  import { useSvelteFlow, type Node } from "@xyflow/svelte";
  import { api, type ClassKind } from "../../lib/api";
  import { KIND_PRESENTATION } from "../../lib/kinds";
  import { defaultClass, flowGraphIndex, openClassModal, openLayerModal } from "../../lib/state/editor.svelte";
  import {
    hideMany,
    notify,
    selectedIds,
    setSelected,
  } from "../../lib/state/diagram.svelte";
  import { behaviourNav, openBehaviour, takeMember } from "../../lib/state/behaviourNav.svelte";

  // The menu a right click on a canvas node opens. Must be mounted inside
  // <SvelteFlowProvider>. The canvas calls `open(event, node)` from
  // `onnodecontextmenu`, and in edit mode `openPane(event)` from
  // `onpanecontextmenu`: a right click on the empty canvas adds a class there.
  //
  // `allIds` is every node id of the diagram (Hide needs it while no filter is
  // set). `xmiId` turns on the two file items: only a class has a source file.
  // `editable` turns on the items that change the draft.
  let { allIds, xmiId, editable = false }: { allIds: string[]; xmiId?: string; editable?: boolean } = $props();

  const { fitView, screenToFlowPosition, getNode } = useSvelteFlow();
  const nodeData = (id: string) => getNode(id)?.data as { qualifiedName?: string } | undefined;

  interface Target {
    id: string;
    name: string;
    kind: string;
    package: string;
    file: string | null;
    /** What Hide and Focus act on: the selection when the node is part of it. */
    ids: string[];
    /** The qualified name of the class, and of each class of the selection. */
    qualifiedName: string;
    qualifiedNames: string[];
    /** The method row under the right click, if any. */
    method: string | null;
  }

  // The kinds that a new class can have, in the order of the legend.
  const NEW_KINDS = (Object.keys(KIND_PRESENTATION) as string[]).filter((k) => k !== "external") as ClassKind[];
  // A kind that cannot have a derived class.
  const SEALED_KINDS: Record<string, string> = {
    enum: "An enum cannot have a derived class",
    static: "A static class cannot have a derived class",
    struct: "A struct cannot have a derived class",
  };

  // `target` is null on the empty canvas. `at` is the canvas point of the click.
  let menu = $state<{ x: number; y: number; target: Target | null; at: { x: number; y: number } } | null>(null);
  let el: HTMLElement | undefined = $state();

  export async function open(event: MouseEvent | TouchEvent, node: Node) {
    event.preventDefault();
    const selected = selectedIds();
    // A right click on a node outside the selection selects that node, as a
    // file manager does. Inside the selection it keeps the selection.
    const inSelection = selected.includes(node.id);
    if (!inSelection) setSelected(node.id, false);
    const data = node.data as {
      name?: string;
      kind?: string;
      package?: string;
      qualifiedName?: string;
      location?: { file?: string } | null;
    };
    const method = takeMember();
    const qnOf = (id: string) => {
      const d = nodeData(id);
      return d?.qualifiedName ?? flowGraphIndex.qnameById.get(id) ?? id;
    };
    const ids = inSelection ? selected : [node.id];
    const at = "clientX" in event ? event : event.changedTouches[0];
    menu = {
      x: at.clientX,
      y: at.clientY,
      target: {
        id: node.id,
        name: data.name ?? node.id,
        kind: data.kind ?? "class",
        package: data.package ?? "",
        file: data.location?.file ?? null,
        ids,
        qualifiedName: data.qualifiedName ?? qnOf(node.id),
        qualifiedNames: ids.map(qnOf),
        method,
      },
      at: screenToFlowPosition({ x: at.clientX, y: at.clientY }),
    };
    lastTarget = menu.target;
    await place();
  }

  // The target of the last node menu. The values of the menu template are
  // read once more after the menu closes, when `menu` is null already.
  let lastTarget = $state<Target | null>(null);

  // A right click on the empty canvas, in edit mode: add a class at that point.
  export async function openPane(event: MouseEvent) {
    event.preventDefault();
    if (!editable) return;
    menu = {
      x: event.clientX,
      y: event.clientY,
      target: null,
      at: screenToFlowPosition({ x: event.clientX, y: event.clientY }),
    };
    await place();
  }

  async function place() {
    await tick();
    if (!menu || !el) return;
    // Keep the menu on the screen, then give it the keyboard.
    const r = el.getBoundingClientRect();
    menu.x = Math.max(4, Math.min(menu.x, window.innerWidth - r.width - 4));
    menu.y = Math.max(4, Math.min(menu.y, window.innerHeight - r.height - 4));
    items()[0]?.focus();
  }

  function close() {
    menu = null;
  }

  const items = () => [...(el?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? [])];

  // Run an item, then close. `action` gets the target the menu was opened on.
  function run(action: (t: Target) => void) {
    const target = menu?.target;
    close();
    if (target) action(target);
  }

  const hide = (t: Target) => hideMany(t.ids, allIds);

  // The class dialog opens on the new class. Save adds it at the point.
  function addClass(kind: ClassKind) {
    const at = menu?.at ?? null;
    close();
    const label = KIND_PRESENTATION[kind].label.replace(/ /g, "");
    openClassModal(defaultClass({ name: `New${label}`, kind }), false, null, at);
  }

  // A class below the base, in the package of the base. It names the base as
  // the source writes it, as a parsed model does.
  function addDerived(t: Target) {
    const at = menu?.at ?? null;
    close();
    const kind: ClassKind = t.kind === "record" ? "record" : "class";
    openClassModal(
      defaultClass({ name: `${t.name}Subclass`, kind, package: t.package, bases: [t.name] }),
      false,
      null,
      at && { x: at.x, y: at.y + 160 },
    );
  }

  // No `duration`: see FitOnSelect.svelte.
  const focus = (t: Target) =>
    void fitView({ nodes: t.ids.map((id) => ({ id })), padding: 0.3, maxZoom: 1.3 });

  function onFile(action: "reveal" | "open") {
    return (t: Target) => {
      if (!xmiId) return;
      api
        .nodeDesktopAction(xmiId, t.id, action)
        .then(() => notify(action === "reveal" ? `Shown in the file explorer: ${t.file}` : `Opened: ${t.file}`))
        .catch((e: Error) => notify(e.message, 6000));
    };
  }

  // The menu owns the keyboard while it is open: a key must not reach the
  // canvas shortcuts (`h` would hide, Tab would change the selection).
  function onKey(e: KeyboardEvent) {
    e.stopPropagation();
    if (e.key === "Escape" || e.key === "Tab") {
      e.preventDefault();
      close();
      return;
    }
    const list = items();
    const i = list.indexOf(document.activeElement as HTMLButtonElement);
    let next = -1;
    if (e.key === "ArrowDown") next = (i + 1) % list.length;
    else if (e.key === "ArrowUp") next = (i - 1 + list.length) % list.length;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = list.length - 1;
    if (next < 0) return;
    e.preventDefault();
    list[next]?.focus();
  }

  // A press outside the menu closes it. So does a scroll or a zoom: the node
  // moves away from under the menu.
  function onOutside(e: Event) {
    if (menu && !(e.target instanceof Element && el?.contains(e.target))) close();
  }
</script>

<svelte:window onpointerdown={onOutside} onwheel={onOutside} onblur={close} onresize={close} />

{#if menu && !menu.target}
  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <div
    class="node-menu"
    role="menu"
    aria-label="Add a class"
    tabindex="-1"
    bind:this={el}
    style="left:{menu.x}px;top:{menu.y}px"
    onkeydown={onKey}
    oncontextmenu={(e) => e.preventDefault()}
  >
    <div class="title">Add a class here</div>
    {#each NEW_KINDS as kind (kind)}
      <button role="menuitem" onclick={() => addClass(kind)}>
        <span class="kind"><i style="background:{KIND_PRESENTATION[kind].color}"></i>{KIND_PRESENTATION[kind].label}</span>
      </button>
    {/each}
  </div>
{:else if menu?.target}
  {@const t = (menu?.target ?? lastTarget)!}
  {@const many = t.ids.length > 1}
  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <div
    class="node-menu"
    role="menu"
    aria-label="Actions for {t.name}"
    tabindex="-1"
    bind:this={el}
    style="left:{menu.x}px;top:{menu.y}px"
    onkeydown={onKey}
    oncontextmenu={(e) => e.preventDefault()}
  >
    <div class="title" title={t.name}>{many ? `${t.ids.length} elements` : t.name}</div>
    <button role="menuitem" onclick={() => run(hide)}>
      <span>Hide</span><kbd>h</kbd>
    </button>
    <button role="menuitem" onclick={() => run(focus)}>
      <span>Focus</span><kbd>f</kbd>
    </button>
    {#if editable}
      <!-- The classes of the draft only: a base from a library has no tag. -->
      {@const qnames = t.ids.map((id) => flowGraphIndex.qnameById.get(id) ?? "").filter(Boolean)}
      <hr />
      <button
        role="menuitem"
        title="Put {many ? 'the selected classes' : t.name} in a layer"
        onclick={() => run(() => openLayerModal(qnames))}
      >
        <span>Set layer…</span>
      </button>
    {/if}
    {#if editable && !many}
      <button
        role="menuitem"
        disabled={t.kind in SEALED_KINDS}
        title={SEALED_KINDS[t.kind] ?? `A new class that inherits from ${t.name}`}
        onclick={() => addDerived(t)}
      >
        <span>New derived class…</span>
      </button>
    {/if}
    {#if xmiId && behaviourNav.enabled}
      <hr />
      {#if t.method && !many}
        <div class="group" title="What {t.method}() does when it runs">{t.name}.{t.method}()</div>
        <button
          role="menuitem"
          title="Its steps in program order, the lanes it touches, where it waits, its hazards"
          onclick={() =>
            run((x) => openBehaviour({ tab: "spine", member: { owner: x.qualifiedName, method: x.method!, file: x.file } }))}
        >
          <span>Execution spine</span>
        </button>
        <button
          role="menuitem"
          title="Which components {t.method}() reads, writes, calls and holds"
          onclick={() =>
            run((x) =>
              openBehaviour({ tab: "components", member: { owner: x.qualifiedName, method: x.method!, file: x.file } }),
            )}
        >
          <span>Components around it</span>
        </button>
      {/if}
      <div class="group">{many ? `${t.ids.length} classes` : t.name}</div>
      <button
        role="menuitem"
        title="The components the {many ? 'classes' : 'class'} and {many ? 'their' : 'its'} fields interact with"
        onclick={() => run((x) => openBehaviour({ tab: "components", scope: `component:${x.qualifiedNames.join(",")}` }))}
      >
        <span>Component diagram</span>
      </button>
      {#if !many}
        <button
          role="menuitem"
          disabled={!t.file}
          title={t.file ? "The service, store and topics around the container that holds this class" : "No source file is recorded for this class"}
          onclick={() => run((x) => openBehaviour({ tab: "architecture", focusFile: x.file ?? "" }))}
        >
          <span>Solution architecture</span>
        </button>
        <button
          role="menuitem"
          title="The spines of the methods of {t.name}"
          onclick={() => run((x) => openBehaviour({ tab: "spine", filter: x.qualifiedName }))}
        >
          <span>Spines of its methods</span>
        </button>
      {/if}
    {/if}
    {#if xmiId}
      <hr />
      <button
        role="menuitem"
        disabled={!t.file}
        title={t.file ?? "No source file is recorded for this element"}
        onclick={() => run(onFile("reveal"))}
      >
        <span>Reveal in file explorer</span>
      </button>
      <button
        role="menuitem"
        disabled={!t.file}
        title={t.file ?? "No source file is recorded for this element"}
        onclick={() => run(onFile("open"))}
      >
        <span>Open in editor</span>
      </button>
    {/if}
  </div>
{/if}

<style>
  .node-menu {
    position: fixed;
    z-index: 50;
    min-width: 13rem;
    padding: 0.25rem;
    background: var(--surface, #fff);
    border: 1px solid var(--border, #e5e7eb);
    border-radius: 6px;
    box-shadow: 0 6px 20px rgba(0, 0, 0, 0.18);
    font-size: 0.82rem;
  }
  .node-menu:focus {
    outline: none;
  }
  .group {
    padding: 0.15rem 0.5rem 0.1rem;
    font-size: 0.68rem;
    color: var(--muted, #6b7280);
    text-transform: uppercase;
    letter-spacing: 0.03em;
    max-width: 18rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .title {
    padding: 0.2rem 0.5rem 0.3rem;
    max-width: 18rem;
    font-weight: 600;
    color: var(--muted, #6b7280);
    font-size: 0.72rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  button {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 1.2rem;
    width: 100%;
    padding: 0.3rem 0.5rem;
    border: none;
    border-radius: 4px;
    background: transparent;
    font: inherit;
    color: var(--fg, #1a1a1a);
    text-align: left;
    cursor: pointer;
    white-space: nowrap;
  }
  button:hover:not(:disabled),
  button:focus-visible {
    background: var(--hover, #f1f5f9);
    outline: none;
  }
  button:disabled {
    opacity: 0.45;
    cursor: not-allowed;
  }
  kbd {
    font: inherit;
    font-size: 0.7rem;
    border: 1px solid var(--border, #e5e7eb);
    border-radius: 3px;
    padding: 0 0.3rem;
    color: var(--muted, #6b7280);
  }
  .kind {
    display: inline-flex;
    align-items: center;
    gap: 0.5rem;
  }
  .kind i {
    width: 0.7rem;
    height: 0.7rem;
    border-radius: 2px;
  }
  hr {
    border: none;
    border-top: 1px solid var(--border, #e5e7eb);
    margin: 0.25rem 0;
  }
</style>
