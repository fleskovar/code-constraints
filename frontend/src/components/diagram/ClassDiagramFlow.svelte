<script lang="ts">
  // The class canvas of the Diagrams page, in view mode and in edit mode.
  // View mode reads the graph of a model (`xmi`). Edit mode gets the graph of
  // the editor draft (`source`) after each edit, with editable nodes, and
  // passes a new line and a click on a line to the editor. The two modes share
  // every control: the class list, the toolbar, the visibility card and the keys.
  import { untrack } from "svelte";
  import {
    SvelteFlow,
    SvelteFlowProvider,
    Background,
    Controls,
    MiniMap,
    MarkerType,
    type Connection,
    type Edge,
    type Node,
  } from "@xyflow/svelte";
  import "@xyflow/svelte/dist/style.css";

  import {
    api,
    type ClassGraph,
    type ClassGraphEdge,
    type ClassGraphNode,
    type XmiInfo,
  } from "../../lib/api";
  import { layoutGroups, layoutNodes, upward } from "../../lib/layout/dagre";
  import {
    diagramState,
    notify,
    requestRelayout,
    setSelected,
    selectSet,
    toggleSelected,
    setVisibleSet,
    clearEdgeSelection,
    selectEdge,
    setNodePosition,
    setNodePositions,
    setLodTier,
    tierForZoom,
  } from "../../lib/state/diagram.svelte";
  import { applyServerView } from "../../lib/views";
  import ClassNode from "./ClassNode.svelte";
  import EditableClassNode from "../editor/EditableClassNode.svelte";
  import { placements } from "../../lib/state/editor.svelte";
  import NamespaceNode from "./NamespaceNode.svelte";
  import { groupChain } from "../../lib/layers";
  import {
    abovePosition,
    areaBounds,
    groupOf,
    namespaceId,
    namespaceLinks,
    type NamespaceData,
  } from "../../lib/namespaces";
  import { refStyle } from "../../lib/refGroups";
  import FitOnSelect from "./FitOnSelect.svelte";
  import ReadingFit, { READING } from "./ReadingFit.svelte";
  import NodeContextMenu from "./NodeContextMenu.svelte";
  import DiagramLegend from "./DiagramLegend.svelte";
  import LineKey from "./LineKey.svelte";
  import { LINE_KINDS, lineKind, lineStyle, type LineKind } from "../../lib/lines";
  import { focused } from "../../lib/walkthrough";
  import { sizeOfClass, type ClassFlowNode, type ClassNodeData } from "./types";
  import {
    setEdgeFocusGraph,
    openEdgeFocus,
  } from "../../lib/state/edgeFocus.svelte";

  let {
    xmi = null,
    given = null,
    frame = null,
    source = null,
    onconnect,
    onedgeedit,
  }: {
    /** View mode: the model to show. */
    xmi?: XmiInfo | null;
    /** Reading mode: the graph of a step of a review, with no controls. */
    given?: ClassGraph | null;
    /** Reading mode: the graph that gives the places. It has the classes of the next
     *  steps too, so a class stays where it is while the diagram grows. */
    frame?: ClassGraph | null;
    /** Edit mode: the graph of the draft. A new graph keeps the place of each class. */
    source?: ClassGraph | null;
    /** Edit mode: the user drew a line from one class to another. */
    onconnect?: (c: Connection) => void;
    /** Edit mode: the user clicked a line, to edit it. The line is selected too. */
    onedgeedit?: (edge: Edge) => void;
  } = $props();

  const editable = $derived(source !== null);
  const nodeTypes = $derived({ class: editable ? EditableClassNode : ClassNode, namespace: NamespaceNode });

  let contextMenu = $state<ReturnType<typeof NodeContextMenu>>();

  // Full unfiltered model — kept once so filter changes don't trigger refetch.
  let allNodes = $state<ClassFlowNode[]>([]);
  let allEdges = $state<Edge[]>([]);
  let graph = $state<ClassGraph | null>(null);
  let error = $state("");

  // Bindable working copies SvelteFlow drives (drag, selection, etc.)
  // Class nodes, and the namespace nodes or areas of `namespaceMode`.
  let nodes = $state<Node[]>([]);
  let edges = $state<Edge[]>([]);
  // The kinds of line on the screen, for the key of a walkthrough.
  const shownLines = $derived(
    LINE_KINDS.filter((k) => edges.some((e) => e.data?.line === k)),
  );

  const HEADER_HEIGHT = 40;
  const sizeOf = (c: ClassGraphNode) =>
    sizeOfClass(c, diagramState.showAttributes, diagramState.showOperations);

  // Namespaces. A node box is sized from its label. An area has `AREA_PAD`
  // around its classes and `AREA_HEADER` more on top for the label.
  const NS_HEIGHT = 40;
  const nsWidth = (pkg: string) => Math.max(120, pkg.length * 7 + 28);
  const AREA_PAD = 24;
  const AREA_HEADER = 28;
  const NS_EDGE_STYLE = "stroke:#7c8db5;stroke-width:1.2;stroke-dasharray:5 4";
  // The namespace node positions of the first layout (Node mode). A drag or a
  // re-layout writes `nodePositions`, which comes first.
  let nsSeed = new Map<string, { x: number; y: number }>();
  // The group of a class for `groupBy`: its namespace or its layer tag.
  const group = (c: ClassGraphNode) => groupOf(c, diagramState.groupBy);
  const asMember = (c: ClassGraphNode) => ({ id: c.id, package: group(c) });
  // The areas that hold a class in Area mode: a sub-layer is inside its layer.
  const chainOf = (c: ClassGraphNode) => groupChain(group(c), diagramState.groupBy);

  // The colour of a reference line, "" for plain, `null` when the line is hidden
  // (the References box, or a line of no group with "only these").
  const refColor = (e: { source: string; target: string }) =>
    diagramState.showReferenceEdges
      ? refStyle(e.source, e.target, diagramState.refGroups, diagramState.refGroupsOnly)
      : null;

  // dagre over these classes, with the namespaces of the current mode: Node
  // adds a node for each namespace, ranked above its top classes; Area lays
  // out each namespace as one block, so the areas do not overlap.
  function layoutClasses(cls: ClassGraphNode[], lines: ClassGraphEdge[] = graph?.edges ?? []) {
    const ids = new Set(cls.map((c) => c.id));
    // The model orientation (child→parent), NOT the rendered `edges`:
    // inheritance edges are swapped there, which under BT would flip the base
    // below the derived class. Only the kinds of line on the canvas count: a
    // hidden reference line must not pull the classes apart.
    const shown = (e: ClassGraphEdge) =>
      e.kind === "inheritance"
        ? diagramState.showInheritanceEdges
        : refColor(e) !== null;
    const model = lines.filter(
      (e) => shown(e) && ids.has(e.source) && ids.has(e.target),
    );
    const layoutN = cls.map((n) => ({
      id: n.id,
      ...sizeOf(n),
    }));
    const layoutE = toLayoutEdges(model);
    // A reader sees the diagram next to a text: closer levels make it larger.
    const opts = { direction: "BT", nodeSep: 60, rankSep: given ? 56 : 100, align: "top" } as const;
    const mode = diagramState.namespaceMode;
    if (mode === "area") {
      const groups = new Map(
        cls.filter((c) => group(c)).map((c) => [c.id, chainOf(c)]),
      );
      return layoutGroups(layoutN, layoutE, groups, opts, { pad: AREA_PAD, header: AREA_HEADER });
    }
    if (mode === "node") {
      const links = namespaceLinks(cls.map(asMember), model.filter((e) => e.kind === "inheritance"));
      for (const pkg of new Set(links.map((l) => l.namespace)))
        layoutN.push({ id: namespaceId(pkg), width: nsWidth(pkg), height: NS_HEIGHT });
      for (const l of links)
        layoutE.push({ source: l.id, target: namespaceId(l.namespace), weight: 10 });
    }
    return layoutNodes(layoutN, layoutE, opts);
  }

  // The namespace nodes and their lines (Node mode) for the visible classes.
  // `inheritance` is the visible inheritance lines in model orientation: a
  // class whose base is hidden links to its namespace.
  function namespaceNodes(
    placed: ClassFlowNode[],
    inheritance: ClassGraphEdge[],
    overrides: Map<string, { x: number; y: number }>,
  ): { nsNodes: Node[]; nsEdges: Edge[] } {
    const links = namespaceLinks(
      placed.map((n) => asMember(n.data)),
      inheritance,
    );
    const at = new Map(placed.map((n) => [n.id, n]));
    const byNs = new Map<string, ClassFlowNode[]>();
    for (const l of links) {
      const list = byNs.get(l.namespace) ?? [];
      list.push(at.get(l.id)!);
      byNs.set(l.namespace, list);
    }
    const nsNodes: Node[] = [...byNs].map(([pkg, linked]) => {
      const id = namespaceId(pkg);
      const position =
        overrides.get(id) ??
        nsSeed.get(id) ??
        abovePosition(
          linked.map((n) => ({
            ...n.position,
            ...sizeOf(n.data),
          })),
          nsWidth(pkg),
          NS_HEIGHT + 60,
        );
      const data: NamespaceData = { name: pkg, mode: "node", kind: diagramState.groupBy };
      return { id, type: "namespace", data, position, selectable: false, focusable: false };
    });
    const nsEdges: Edge[] = links.map((l) => ({
      id: `${namespaceId(l.namespace)}--${l.id}--namespace`,
      source: namespaceId(l.namespace),
      target: l.id,
      data: { kind: "namespace" },
      selectable: false,
      style: NS_EDGE_STYLE,
    }));
    return { nsNodes, nsEdges };
  }

  // Area mode: one parent node for each namespace, sized around its visible
  // classes. A sub-layer is an area inside the area of its layer. A child
  // position is relative to its parent (SvelteFlow subflows), and a parent
  // must come before its children in the array. While the LOD shows headers
  // only, a class is a header high. The layout keeps the full height, or the
  // classes overlap at full zoom.
  function namespaceAreas(placed: ClassFlowNode[]): Node[] {
    const compact = diagramState.lodEnabled && diagramState.lodTier !== "full";
    const boxes = areaBounds(
      placed.map((n) => ({
        chain: chainOf(n.data),
        ...n.position,
        ...sizeOf(n.data),
        ...(compact ? { height: HEADER_HEIGHT } : {}),
      })),
      AREA_PAD,
      AREA_HEADER,
    );
    const areas: Node[] = [...boxes].map(([pkg, b]) => {
      const data: NamespaceData = { name: pkg, mode: "area", kind: diagramState.groupBy, depth: b.depth };
      const up = b.parent ? boxes.get(b.parent)! : { x: 0, y: 0 };
      return {
        id: namespaceId(pkg),
        type: "namespace",
        data,
        ...(b.parent ? { parentId: namespaceId(b.parent) } : {}),
        position: { x: b.x - up.x, y: b.y - up.y },
        width: b.width,
        height: b.height,
        selectable: false,
        focusable: false,
      };
    });
    const children = placed.map((n) => {
      const g = chainOf(n.data).at(-1);
      const b = g ? boxes.get(g) : undefined;
      return b
        ? {
            ...n,
            parentId: namespaceId(g!),
            position: { x: n.position.x - b.x, y: n.position.y - b.y },
          }
        : n;
    });
    return [...areas, ...children];
  }

  // Map a model edge to a dagre layout edge (rankdir "BT", so the fed target
  // ends up above the fed source). Inheritance keeps its child→base orientation
  // (base on top, weighted high to stay straight). Associations are REVERSED so
  // the field holder ranks ABOVE the type it references — the natural top-down
  // reading of a layered class diagram (controller → view → model).
  // Only the first base of a class (the base class in C#, before the
  // interfaces) pulls with weight 10. Its other bases only keep it below them:
  // a class pulled by two bases spread the siblings of both over 2500 px.
  function toLayoutEdges(model: ClassGraphEdge[]) {
    const placed = new Set<string>();
    return model.map((e) => {
      if (e.kind !== "inheritance")
        return { source: e.target, target: e.source, weight: 1 };
      const first = !placed.has(e.source);
      placed.add(e.source);
      return { source: e.source, target: e.target, weight: first ? 10 : 0.01 };
    });
  }

  // Re-seed `nodes`/`edges` whenever:
  //  - the upstream model loads, OR
  //  - the visibility filter changes.
  // We apply any persisted position overrides on re-seed but DO NOT depend on
  // nodePositions reactively (the drag handler writes to it, which would
  // otherwise cause feedback).
  // Nodes that are a child in some inheritance edge (model stores child→parent).
  // At far LOD these are hidden so only base/standalone classes remain.
  const derivedIds = $derived(
    graph
      ? new Set(
          graph.edges
            .filter((e) => e.kind === "inheritance")
            .map((e) => e.source),
        )
      : new Set<string>(),
  );

  $effect(() => {
    const filter = diagramState.visibleClassIds;
    // Level-of-detail: at the `far` tier, drop derived classes and hide edges.
    // Only in the unfiltered overview. A filter is the user's own choice of
    // classes: dropping those leaves an empty canvas with nothing to fit, so
    // the zoom, and with it the tier, can never recover.
    const far =
      diagramState.lodEnabled && diagramState.lodTier === "far" && filter === null;
    const dropped = far ? derivedIds : null;
    // The selected class stays for the same reason: FitOnSelect must find it.
    const selected = far ? diagramState.selectedClassId : null;
    const visibleN = allNodes.filter(
      (n) =>
        (filter === null || filter.has(n.id)) &&
        !(dropped && dropped.has(n.id) && n.id !== selected),
    );
    const visibleIds = new Set(visibleN.map((n) => n.id));
    const overrides = diagramState.nodePositions;
    const placed = visibleN.map((n) => ({
      ...n,
      position: overrides.get(n.id) ?? n.position,
    }));
    const hideInh = !diagramState.showInheritanceEdges;
    const mode = diagramState.namespaceMode;
    let nsEdges: Edge[] = [];
    if (mode === "node") {
      const inheritance = (graph?.edges ?? []).filter(
        (e) =>
          !far &&
          !hideInh &&
          e.kind === "inheritance" &&
          visibleIds.has(e.source) &&
          visibleIds.has(e.target),
      );
      const ns = namespaceNodes(placed, inheritance, overrides);
      nodes = [...ns.nsNodes, ...placed];
      nsEdges = ns.nsEdges;
    } else if (mode === "area") nodes = namespaceAreas(placed);
    else nodes = placed;
    if (far) {
      edges = [];
      return;
    }
    // Associations keep the model orientation on the canvas, so `refColor`
    // reads the rendered ends. A line of a group gets the colour of the group.
    const visibleE: Edge[] = [];
    for (const e of allEdges) {
      if (!visibleIds.has(e.source) || !visibleIds.has(e.target)) continue;
      if (e.data?.kind === "inheritance") {
        if (!hideInh) visibleE.push(e);
        continue;
      }
      const color = refColor(e);
      if (color === null) continue;
      visibleE.push(
        color
          ? { ...e, style: lineStyle((e.data?.line ?? "holds") as LineKind, color, 2), markerEnd: { type: MarkerType.Arrow, color } }
          : e,
      );
    }
    // Overlay the selected-edge highlight so clicking an edge restyles it
    // reactively without touching the base `allEdges`.
    const selEdge = diagramState.selectedEdgeId;
    edges = [
      ...nsEdges,
      ...(source ? visibleE : upward(visibleE, placed)).map((e) =>
        e.id === selEdge
          ? { ...e, style: lineStyle((e.data?.line ?? "holds") as LineKind, "#2563eb", 3), zIndex: 1000 }
          : e,
      ),
    ];
  });

  $effect(() => {
    if (source || !(xmi || given)) return;
    const xmiId = xmi?.id ?? "";
    error = "";
    graph = null;
    allNodes = [];
    allEdges = [];
    setEdgeFocusGraph(null);
    if (given) setLodTier("full");
    (given ? Promise.resolve(given) : api.classGraph(xmiId))
      .then((g) => load(g, false))
      .catch((e: Error) => (error = e.message));
  });

  // Edit mode: each edit gives a new graph of the draft.
  $effect(() => {
    const g = source;
    if (g) untrack(() => load(g, allNodes.length > 0));
  });

  // Show a graph. `keep`: a class that is on the canvas stays where it is, and
  // only a new class takes its place from the layout.
  function load(g: ClassGraph, keep: boolean) {
        const before = keep ? new Map(allNodes.map((n) => [n.id, n.position])) : null;
        graph = g;
        setEdgeFocusGraph(g);
        // Publish model-orientation edges so the top toolbar can drive
        // focus / upstream / downstream reveal.
        diagramState.currentEdges = g.edges.map((e) => ({
          source: e.source,
          target: e.target,
          kind: e.kind,
        }));
        // An edit with no new class needs no layout: dagre takes seconds on a large model.
        // A class that the user added at a point (a right click) goes there.
        const isNew = (n: ClassGraphNode) => !before || !before.has(n.id);
        const fresh = !before || g.nodes.some((n) => isNew(n) && !placements.has(n.qualifiedName));
        const inFrame = new Set(frame?.nodes.map((n) => n.id));
        const whole = frame && g.nodes.every((n) => inFrame.has(n.id)) ? frame : g;
        const positions = fresh ? layoutClasses(whole.nodes, whole.edges) : new Map<string, { x: number; y: number }>();
        const classIds = new Set(g.nodes.map((n) => n.id));
        if (fresh) nsSeed = new Map([...positions].filter(([id]) => !classIds.has(id)));
        const place = (n: ClassGraphNode) => {
          const at = before && isNew(n) ? placements.get(n.qualifiedName) : undefined;
          placements.delete(n.qualifiedName);
          return at;
        };
        allNodes = g.nodes.map<ClassFlowNode>((n) => ({
          id: n.id,
          type: "class",
          data: n as ClassNodeData,
          position: before?.get(n.id) ?? place(n) ?? positions.get(n.id) ?? { x: 0, y: 0 },
        }));
        diagramState.currentClasses = allNodes.map((n) => ({
          id: n.id,
          name: n.data.name,
          qualifiedName: n.data.qualifiedName,
          at: n.position,
        }));
        diagramState.currentModel = xmi?.id ?? "";
        takePending(g);
        allEdges = g.edges.map<Edge>((e) => {
          const inheritance = e.kind === "inheritance";
          const line = lineKind(e.kind, e.holds);
          return {
            id: e.id,
            // Inheritance renders base→derived so the base node's bottom
            // handle connects to the derived node's top handle (the model
            // stores it child→parent). Associations keep their orientation.
            source: inheritance ? e.target : e.source,
            target: inheritance ? e.source : e.target,
            label: e.multiplicity || undefined,
            data: { kind: e.kind, line },
            // UML generalization: a hollow triangle at the base end (start),
            // no marker at the derived end.
            markerStart: inheritance ? "uml-inheritance" : undefined,
            markerEnd: inheritance
              ? undefined
              : { type: MarkerType.Arrow, color: "#94a3b8" },
            style: lineStyle(line),
          };
        });
  }

  // Another view of the model that is on the canvas: no new load.
  $effect(() => {
    if (!diagramState.pendingView && !diagramState.pendingFocusQnames) return;
    if (graph && !source && !given) untrack(() => takePending(graph!));
  });

  // Show the classes that a deep link, a proposal or a saved view asks for. Only now can
  // their qualified names be resolved to node ids.
  function takePending(g: ClassGraph) {
    const view = given || source ? null : diagramState.pendingView;
    if (view) {
      diagramState.pendingView = null;
      const { dropped } = applyServerView(view, g);
      if (dropped.length)
        notify(`${dropped.length} of the ${view.visible.length} classes of this view ${dropped.length === 1 ? "is" : "are"} not in this model.`, 6000);
    }
    // Unknown names are dropped silently, so a focus list from an older proposal
    // survives model drift.
    const pending = diagramState.pendingFocusQnames;
    if (!pending?.length) return;
    // A walkthrough focus can name a member (`pkg.Class.member`): it shows the class.
    const hit = focused(g, pending);
    const ids = hit === g ? [] : hit.nodes.map((n) => n.id);
    if (ids.length > 0) {
      setVisibleSet(ids);
      if (ids.length === 1) setSelected(ids[0]);
      else {
        // Show all of them: their places in the full layout can be far
        // apart. No selection, because a selection says "this one".
        setSelected(null);
        requestRelayout();
      }
    }
    diagramState.pendingFocusQnames = null;
  }

  // `nodePositions` holds absolute positions. In Area mode a class position
  // is relative to its area, an area inside an area is relative to that one,
  // and an area moves every class inside it, also in its sub-areas.
  function onDragStop({ targetNode }: { targetNode: Node | null }) {
    if (!targetNode) return;
    diagramState.moved = true;
    const byId = new Map(nodes.map((n) => [n.id, n]));
    byId.set(targetNode.id, targetNode);
    const ancestors = (n: Node) => {
      const out: Node[] = [];
      for (let up = n.parentId; up && byId.has(up); up = byId.get(up)!.parentId) out.push(byId.get(up)!);
      return out;
    };
    const absolute = (n: Node) =>
      ancestors(n).reduce((p, a) => ({ x: p.x + a.position.x, y: p.y + a.position.y }), { ...n.position });
    if (targetNode.type === "namespace" && (targetNode.data as NamespaceData).mode === "area") {
      setNodePositions(
        nodes
          .filter((n) => n.type === "class" && ancestors(n).some((a) => a.id === targetNode.id))
          .map((n) => [n.id, absolute(n)]),
      );
      return;
    }
    setNodePosition(targetNode.id, absolute(targetNode));
  }

  // Press `f` with an edge selected to pop up just its two endpoints, side by
  // side. Ignored while typing in a form field.
  function onKey(e: KeyboardEvent) {
    if (e.key !== "f" && e.key !== "F") return;
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const t = e.target as HTMLElement | null;
    if (
      t &&
      (t.tagName === "INPUT" ||
        t.tagName === "TEXTAREA" ||
        t.isContentEditable)
    )
      return;
    const sel = diagramState.selectedEdgeId;
    if (!sel) return;
    e.preventDefault();
    openEdgeFocus(sel);
  }

  function onEdgeClick(edge: Edge) {
    if (edge.data?.kind === "namespace") return;
    // Map the rendered edge back to its model endpoints (inheritance edges are
    // rendered with source/target swapped).
    const model = graph?.edges.find((ge) => ge.id === edge.id);
    if (model) selectEdge(edge.id, model.source, model.target);
    else selectEdge(edge.id, edge.source, edge.target);
    onedgeedit?.(edge);
  }

  // Re-run dagre over the currently-visible subgraph when the panel asks for
  // a compact layout. Writes the new positions into `nodePositions`; the
  // visibility effect above picks them up and rewrites `nodes`.
  $effect(() => {
    const token = diagramState.relayoutToken;
    if (token === 0) return;
    untrack(() => {
      const cls = nodes
        .filter((n) => n.type === "class")
        .map((n) => (n as ClassFlowNode).data);
      if (cls.length === 0) return;
      setNodePositions(layoutClasses(cls));
    });
  });
</script>

<svelte:window onkeydown={onKey} />

{#if error}
  <p class="error">{error}</p>
{:else if !graph}
  <p class="muted">Loading class graph…</p>
{:else}
  <div class="flow-wrap" class:reading={given}>
    <!-- Custom hollow-triangle marker for UML generalization (referenced by
         inheritance edges via markerStart="url(#uml-inheritance)"). -->
    <svg style="position:absolute;width:0;height:0" aria-hidden="true">
      <defs>
        <marker
          id="uml-inheritance"
          markerWidth="14"
          markerHeight="14"
          refX="11"
          refY="5"
          orient="auto-start-reverse"
          markerUnits="userSpaceOnUse"
        >
          <path
            d="M0,0 L11,5 L0,10 z"
            fill="#ffffff"
            stroke="#334155"
            stroke-width="1"
          />
        </marker>
      </defs>
    </svg>
    <div class="flow-area">
    <SvelteFlowProvider>
      <SvelteFlow
        bind:nodes
        bind:edges
        {nodeTypes}
        fitView
        minZoom={0.1}
        maxZoom={2}
        onlyRenderVisibleElements
        elevateNodesOnSelect={false}
        elevateEdgesOnSelect={false}
        proOptions={{ hideAttribution: true }}
        {...given ? READING : {}}
        onnodeclick={({ node, event }) => {
          if (node.type !== "class") return;
          if (event.shiftKey) toggleSelected(node.id);
          else setSelected(node.id, false);
        }}
        onnodecontextmenu={({ node, event }) => {
          if (node.type === "class" && !given) contextMenu?.open(event, node);
          else event.preventDefault();
        }}
        onselectionend={() => {
          // Shift + drag draws a box. Its classes become the selection of the
          // app, which the keys, the toolbar and the menu act on.
          const ids = nodes.filter((n) => n.selected && n.type === "class").map((n) => n.id);
          if (ids.length) selectSet(ids);
        }}
        onselectioncontextmenu={({ nodes: chosen, event }) => {
          // After a box selection a rectangle covers the selected nodes, so a
          // right click there is on the selection, not on one node.
          const first = chosen.find((n) => n.type === "class");
          if (first) contextMenu?.open(event, first);
          else event.preventDefault();
        }}
        onpanecontextmenu={({ event }) => {
          if (editable) contextMenu?.openPane(event);
        }}
        onedgeclick={({ edge }) => !given && onEdgeClick(edge)}
        onpaneclick={() => {
          setSelected(null);
          clearEdgeSelection();
        }}
        onnodedragstop={onDragStop}
        nodesConnectable={editable}
        onconnect={(c) => onconnect?.(c)}
        onmoveend={(_e, viewport) => !given && setLodTier(tierForZoom(viewport.zoom))}
      >
        {#if !given}
          <Background />
          <Controls />
          <MiniMap pannable zoomable />
        {/if}
      </SvelteFlow>
      {#if given}<ReadingFit />{:else}
      <FitOnSelect allIds={allNodes.map((n) => n.id)} />
      <NodeContextMenu
        bind:this={contextMenu}
        allIds={allNodes.map((n) => n.id)}
        xmiId={xmi?.id}
        {editable}
      />
      {/if}
    </SvelteFlowProvider>
    </div>
    {#if !given}<DiagramLegend />{:else if shownLines.length}
      <!-- The reader of a walkthrough has no legend: this key names the lines on the
           screen, in a row under the canvas, so it never covers a box. -->
      <div class="line-key"><LineKey kinds={shownLines} row /></div>
    {/if}
  </div>
{/if}

<style>
  .line-key {
    flex: none;
    font-size: 0.72rem;
    color: #475569;
    border-top: 1px solid var(--border, #e5e7eb);
  }
  .flow-wrap {
    height: 100%;
    width: 100%;
    position: relative;
    display: flex;
    flex-direction: column;
  }
  .flow-area {
    flex: 1;
    min-height: 0;
    position: relative;
  }
  .error {
    color: #c63a3a;
    padding: 1rem;
  }
  .muted {
    color: var(--muted);
    padding: 1rem;
  }
</style>
