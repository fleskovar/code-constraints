<script lang="ts">
  // The edit mode of the class diagram. The canvas is ClassDiagramFlow, the
  // canvas of view mode, so both modes have the same controls. This component
  // builds the graph of the draft (POST /api/edit/model, the same
  // `build_class_graph` as view mode) and turns canvas events into edits.
  import { untrack } from "svelte";
  import type { Connection, Edge } from "@xyflow/svelte";

  import { api } from "../../lib/api";
  import {
    diagramState,
    setSelected,
    setVisibleSet,
  } from "../../lib/state/diagram.svelte";
  import {
    defaultClass,
    editorGraph,
    editorState,
    findClass,
    flowGraphIndex,
    openAssocModal,
    openClassModal,
    openEdgePicker,
    modalState,
    removeClass,
    toggleCodePanel,
    toggleCompare,
  } from "../../lib/state/editor.svelte";
  import ClassDiagramFlow from "../diagram/ClassDiagramFlow.svelte";
  import EditorTextPanel from "./EditorTextPanel.svelte";

  // Only the newest request counts: a fast series of edits sends several.
  let requestSeq = 0;
  $effect(() => {
    const proj = editorState.project;
    // Touch nested slices so Svelte 5's per-property tracking picks up adds
    // and edits on classes / attributes / operations / bases / associations.
    void proj.packages;
    void proj.associations;
    for (const p of proj.packages) {
      void p.classes;
      for (const c of p.classes) {
        void c.attributes;
        void c.operations;
        void c.bases;
        void c.kind;
        void c.name;
        void c.qualified_name;
        void c.rules; // a layer, or another tag
      }
    }
    const token = ++requestSeq;
    const payload = $state.snapshot(proj);
    // With a baseline and Compare on, the graph has the diff statuses.
    const baseline =
      editorState.compare && editorState.baseline ? $state.snapshot(editorState.baseline) : null;
    (baseline ? api.editDiffGraph(baseline, payload) : api.editClassGraph(payload))
      .then((graph) => {
        if (token !== requestSeq) return;
        flowGraphIndex.qnameById.clear();
        for (const n of graph.nodes) flowGraphIndex.qnameById.set(n.id, n.qualifiedName);
        // A class that the user just added must not vanish behind the filter
        // of the view, so a new class of the draft joins the visible set.
        const filter = untrack(() => diagramState.visibleClassIds);
        const before = untrack(() => editorGraph.graph);
        if (filter !== null && before) {
          const known = new Set(before.nodes.map((n) => n.id));
          const added = graph.nodes.filter((n) => !known.has(n.id) && findClass(n.qualifiedName));
          if (added.length) setVisibleSet([...filter, ...added.map((n) => n.id)]);
        }
        editorGraph.graph = graph;
        editorGraph.error = "";
      })
      .catch((e: Error) => {
        if (token === requestSeq) editorGraph.error = e.message;
      });
  });
  // The graph of an old draft must not show when the editor opens again.
  $effect(() => () => {
    editorGraph.graph = null;
    editorGraph.error = "";
  });

  // Resolve a SvelteFlow node id back to a class qualified name. The map is
  // populated by the graph effect above each time the backend returns a fresh graph.
  function qnameOf(id: string): string | undefined {
    return flowGraphIndex.qnameById.get(id);
  }

  function onConnect(c: Connection) {
    if (!c.source || !c.target || c.source === c.target) return;
    openEdgePicker(
      c.source,
      c.target,
      qnameOf(c.source) ?? c.source,
      qnameOf(c.target) ?? c.target,
    );
  }

  function onEditClassEvent(e: Event) {
    const { qualifiedName } = (e as CustomEvent).detail as {
      qualifiedName: string;
    };
    const cls = findClass(qualifiedName);
    if (!cls) return;
    openClassModal(cls, true, qualifiedName);
  }

  function openAddClassModal() {
    openClassModal(defaultClass({ name: "NewClass" }), false, null);
  }

  function onEdgeClick(edge: Edge) {
    const kind = (edge.data as { kind?: string } | undefined)?.kind;
    if (kind === "inheritance") {
      const sourceQname = qnameOf(edge.source);
      const cls = sourceQname ? findClass(sourceQname) : null;
      if (cls && sourceQname) {
        openClassModal(cls, true, sourceQname);
      }
      return;
    }
    const sQ = qnameOf(edge.source);
    const tQ = qnameOf(edge.target);
    if (!sQ || !tQ) return;
    const idx = editorState.project.associations.findIndex(
      (a) => a.source === sQ && a.target === tQ,
    );
    if (idx >= 0) {
      openAssocModal(
        { ...editorState.project.associations[idx] },
        idx,
        true,
      );
    }
  }

  // Delete / Backspace removes the selected class (with its inheritance refs
  // and associations). Ignored while typing or while a modal is open.
  function onKeydown(e: KeyboardEvent) {
    if (e.key !== "Delete" && e.key !== "Backspace") return;
    if (modalState.classOpen || modalState.assocOpen || modalState.edgePickerOpen)
      return;
    const t = e.target as HTMLElement | null;
    if (
      t &&
      (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable)
    )
      return;
    const selectedId = diagramState.selectedClassId;
    if (!selectedId) return;
    const qname = qnameOf(selectedId);
    if (!qname || !findClass(qname)) return;
    e.preventDefault();
    removeClass(qname);
    setSelected(null);
  }

  $effect(() => {
    const handler = (e: Event) => onEditClassEvent(e);
    window.addEventListener("editor:edit-class", handler);
    return () => window.removeEventListener("editor:edit-class", handler);
  });
</script>

<svelte:window onkeydown={onKeydown} />

<div class="flow-wrap">
  <div class="toolbar">
    <button type="button" onclick={openAddClassModal}>+ Add class</button>
    <button
      type="button"
      class:active={editorState.codePanelOpen}
      onclick={toggleCodePanel}
      title="Edit the model as JSON side-by-side with the canvas"
    >Code</button>
    {#if editorState.baseline}
      <button
        type="button"
        class:active={editorState.compare}
        onclick={toggleCompare}
        title="Toggle live diff styling against the loaded baseline"
      >Compare{editorState.compare ? " ✓" : ""}</button>
    {/if}
    <span class="hint"
      >Drag between nodes to draw a relationship · Delete removes the selected
      class</span
    >
  </div>
  <div class="split">
    <div class="canvas-cell">
      {#if editorGraph.error}
        <p class="error">The graph of the draft failed: {editorGraph.error}</p>
      {:else if editorGraph.graph}
        <ClassDiagramFlow source={editorGraph.graph} onconnect={onConnect} onedgeedit={onEdgeClick} />
      {/if}
    </div>
    {#if editorState.codePanelOpen}
      <div class="code-cell">
        <EditorTextPanel />
      </div>
    {/if}
  </div>
</div>

<style>
  .flow-wrap {
    height: 100%;
    width: 100%;
    display: flex;
    flex-direction: column;
  }
  .toolbar {
    display: flex;
    gap: 0.5rem;
    align-items: center;
    padding: 0.5rem 0.75rem;
    border-bottom: 1px solid var(--border, #e2e8f0);
    background: var(--surface, #fff);
  }
  .toolbar button {
    background: var(--surface, #fff);
    border: 1px solid var(--border, #cbd5e1);
    border-radius: 4px;
    padding: 0.3rem 0.7rem;
    font-size: 0.85rem;
    cursor: pointer;
  }
  .toolbar button:hover {
    background: var(--hover, #f1f5f9);
  }
  .toolbar button.active {
    background: var(--accent, #2563eb);
    color: white;
    border-color: var(--accent, #2563eb);
  }
  .hint {
    font-size: 0.8rem;
    color: var(--muted, #64748b);
  }
  .split {
    flex: 1;
    min-height: 0;
    display: flex;
  }
  .canvas-cell {
    flex: 1;
    min-width: 0;
    min-height: 0;
    position: relative;
  }
  .error {
    color: #b91c1c;
    padding: 1rem;
  }
  .code-cell {
    flex: 0 0 clamp(320px, 34%, 560px);
    min-height: 0;
  }
</style>
