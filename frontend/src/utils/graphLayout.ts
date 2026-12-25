import { MarkerType, Position, type Edge, type Node } from "@xyflow/react";
import type {
  GraphEdge,
  GraphLayoutMode,
  GraphNode,
  RelationshipType,
  TraversalDirection,
} from "../types/repomind";
import type { RepoFlowNodeData } from "../components/GraphNodes/RepoFlowNode";

const RELATIONSHIP_COLORS: Record<string, string> = {
  CALLS: "var(--graph-module)",
  IMPORTS: "var(--graph-storage)",
  INHERITS: "var(--graph-root)",
  TESTS: "var(--graph-class)",
  CONTAINS: "var(--graph-external)",
};

const MAX_ROWS_PER_SUBCOL = 5;

function shortSubtitle(node: GraphNode): string {
  if (node.file_path) {
    const parts = node.file_path.split("/");
    if (parts.length > 1) {
      const parent = parts.slice(0, -1).join("/");
      return node.start_line ? `${parent} :${node.start_line}` : parent;
    }
    return node.start_line ? `${node.file_path}:${node.start_line}` : node.file_path;
  }
  const qParts = node.qualified_name.split(".");
  return qParts.length > 1 ? qParts.slice(0, -1).join(".") : "external";
}

function shortTitle(node: GraphNode): string {
  if (node.node_kind === "module" && node.file_path) {
    return node.file_path.split("/").pop() ?? node.name;
  }
  return node.name;
}

function resolveNodeRole(node: GraphNode, selectedNodeId?: string | null): RepoFlowNodeData["role"] {
  if (node.id === selectedNodeId) return "center";
  if (node.node_kind === "external") return "unresolved";
  if (node.is_test) return "test";
  if (node.symbol_type === "CLASS") return "class";
  if (
    node.symbol_type === "FUNCTION" ||
    node.symbol_type === "ASYNC_FUNCTION" ||
    node.symbol_type === "METHOD" ||
    node.symbol_type === "ASYNC_METHOD"
  ) {
    return "function";
  }
  return "module";
}

function buildDegreeMaps(edges: GraphEdge[]): {
  inCounts: Map<string, number>;
  outCounts: Map<string, number>;
} {
  const inCounts = new Map<string, number>();
  const outCounts = new Map<string, number>();
  for (const e of edges) {
    outCounts.set(e.source_id, (outCounts.get(e.source_id) ?? 0) + 1);
    inCounts.set(e.target_id, (inCounts.get(e.target_id) ?? 0) + 1);
  }
  return { inCounts, outCounts };
}

function computeSpotlightSets(
  edges: GraphEdge[],
  focusedNodeId: string | null | undefined,
): { connectedNodes: Set<string>; connectedEdges: Set<string> } {
  const connectedNodes = new Set<string>();
  const connectedEdges = new Set<string>();
  if (!focusedNodeId) return { connectedNodes, connectedEdges };

  connectedNodes.add(focusedNodeId);
  for (const e of edges) {
    if (e.source_id === focusedNodeId || e.target_id === focusedNodeId) {
      connectedEdges.add(e.id);
      connectedNodes.add(e.source_id);
      connectedNodes.add(e.target_id);
    }
  }
  return { connectedNodes, connectedEdges };
}

/**
 * Cycle-safe BFS depth traversal around a root node supporting depth 0..4 or ALL.
 */
export function computeNeighborhoodByDepth(
  nodes: GraphNode[],
  edges: GraphEdge[],
  rootId: string | null,
  maxDepth: number | "ALL",
  direction: TraversalDirection,
  allowedRelationships?: Set<RelationshipType>,
): {
  nodes: GraphNode[];
  edges: GraphEdge[];
  depthByNodeId: Map<string, number>;
  countsByDepth: Record<number, number>;
} {
  const filteredEdges = allowedRelationships
    ? edges.filter((e) => allowedRelationships.has(e.relationship))
    : edges;

  const depthByNodeId = new Map<string, number>();
  const countsByDepth: Record<number, number> = {};

  if (!rootId || maxDepth === "ALL") {
    for (const n of nodes) depthByNodeId.set(n.id, 0);
    countsByDepth[0] = nodes.length;
    const validIds = new Set(nodes.map((n) => n.id));
    return {
      nodes,
      edges: filteredEdges.filter((e) => validIds.has(e.source_id) && validIds.has(e.target_id)),
      depthByNodeId,
      countsByDepth,
    };
  }

  const nodeMap = new Map(nodes.map((n) => [n.id, n]));
  if (!nodeMap.has(rootId)) {
    return { nodes: [], edges: [], depthByNodeId, countsByDepth };
  }

  const incoming = new Map<string, GraphEdge[]>();
  const outgoing = new Map<string, GraphEdge[]>();
  for (const e of filteredEdges) {
    const outArr = outgoing.get(e.source_id) ?? [];
    outArr.push(e);
    outgoing.set(e.source_id, outArr);
    const inArr = incoming.get(e.target_id) ?? [];
    inArr.push(e);
    incoming.set(e.target_id, inArr);
  }

  const visited = new Set<string>([rootId]);
  depthByNodeId.set(rootId, 0);
  countsByDepth[0] = 1;
  const queue: { id: string; depth: number }[] = [{ id: rootId, depth: 0 }];

  while (queue.length > 0) {
    const curr = queue.shift()!;
    if (curr.depth >= maxDepth) continue;
    const nextDepth = curr.depth + 1;

    const neighborIds: string[] = [];
    if (direction === "incoming" || direction === "both") {
      for (const e of incoming.get(curr.id) ?? []) neighborIds.push(e.source_id);
    }
    if (direction === "outgoing" || direction === "both") {
      for (const e of outgoing.get(curr.id) ?? []) neighborIds.push(e.target_id);
    }

    for (const nid of neighborIds) {
      if (!visited.has(nid) && nodeMap.has(nid)) {
        visited.add(nid);
        depthByNodeId.set(nid, nextDepth);
        countsByDepth[nextDepth] = (countsByDepth[nextDepth] ?? 0) + 1;
        queue.push({ id: nid, depth: nextDepth });
      }
    }
  }

  const subNodes = Array.from(visited)
    .map((id) => nodeMap.get(id)!)
    .filter(Boolean);
  const subEdges = filteredEdges.filter((e) => visited.has(e.source_id) && visited.has(e.target_id));

  return { nodes: subNodes, edges: subEdges, depthByNodeId, countsByDepth };
}

function computePositions(
  nodes: GraphNode[],
  edges: GraphEdge[],
  mode: GraphLayoutMode,
  selectedNodeId?: string | null,
): Map<string, { x: number; y: number }> {
  const positions = new Map<string, { x: number; y: number }>();
  if (nodes.length === 0) return positions;

  if (mode === "circular") {
    const radius = Math.max(180, Math.min(720, nodes.length * 28));
    const cx = radius + 120;
    const cy = radius + 80;
    const sorted = [...nodes].sort((a, b) => a.qualified_name.localeCompare(b.qualified_name));
    sorted.forEach((n, idx) => {
      const angle = (2 * Math.PI * idx) / sorted.length - Math.PI / 2;
      positions.set(n.id, {
        x: cx + Math.cos(angle) * radius,
        y: cy + Math.sin(angle) * radius,
      });
    });
    return positions;
  }

  if (mode === "radial") {
    const centerNode =
      (selectedNodeId ? nodes.find((n) => n.id === selectedNodeId) : undefined) ?? nodes[0];
    const { depthByNodeId } = computeNeighborhoodByDepth(
      nodes,
      edges,
      centerNode.id,
      6,
      "both",
    );
    const rings = new Map<number, GraphNode[]>();
    for (const n of nodes) {
      const d = n.id === centerNode.id ? 0 : (depthByNodeId.get(n.id) ?? 1);
      const bucket = rings.get(d) ?? [];
      bucket.push(n);
      rings.set(d, bucket);
    }
    const cx = 620;
    const cy = 420;
    positions.set(centerNode.id, { x: cx, y: cy });
    for (const [ring, bucket] of rings.entries()) {
      if (ring === 0) continue;
      const r = Math.max(240, ring * 230 + bucket.length * 10);
      bucket.forEach((n, idx) => {
        const angle = (2 * Math.PI * idx) / bucket.length - Math.PI / 2;
        positions.set(n.id, {
          x: cx + Math.cos(angle) * r,
          y: cy + Math.sin(angle) * r,
        });
      });
    }
    return positions;
  }

  if (mode === "force") {
    // Deterministic seeded Fruchterman-Reingold approximation
    const nCount = nodes.length;
    const area = Math.max(800 * 600, nCount * 36_000);
    const k = Math.sqrt(area / Math.max(1, nCount));
    const sorted = [...nodes].sort((a, b) => a.qualified_name.localeCompare(b.qualified_name));
    const coords = sorted.map((_n, idx) => {
      const angle = (2 * Math.PI * idx) / nCount;
      const r = Math.sqrt(area) * 0.32;
      return { x: Math.cos(angle) * r + 500, y: Math.sin(angle) * r + 360 };
    });
    const idxById = new Map(sorted.map((n, i) => [n.id, i]));
    const iters = nCount > 80 ? 35 : 65;

    for (let it = 0; it < iters; it += 1) {
      const disp = sorted.map(() => ({ x: 0, y: 0 }));
      for (let i = 0; i < nCount; i += 1) {
        for (let j = i + 1; j < nCount; j += 1) {
          let dx = coords[i].x - coords[j].x;
          let dy = coords[i].y - coords[j].y;
          const dist = Math.max(12, Math.hypot(dx, dy));
          const rep = (k * k) / dist;
          dx = (dx / dist) * rep;
          dy = (dy / dist) * rep;
          disp[i].x += dx;
          disp[i].y += dy;
          disp[j].x -= dx;
          disp[j].y -= dy;
        }
      }
      for (const e of edges) {
        const si = idxById.get(e.source_id);
        const ti = idxById.get(e.target_id);
        if (si === undefined || ti === undefined || si === ti) continue;
        const dx = coords[si].x - coords[ti].x;
        const dy = coords[si].y - coords[ti].y;
        const dist = Math.max(12, Math.hypot(dx, dy));
        const att = (dist * dist) / k;
        const fx = (dx / dist) * att * 0.25;
        const fy = (dy / dist) * att * 0.25;
        disp[si].x -= fx;
        disp[si].y -= fy;
        disp[ti].x += fx;
        disp[ti].y += fy;
      }
      const temp = Math.max(8, 120 * (1 - it / iters));
      for (let i = 0; i < nCount; i += 1) {
        const d = Math.max(1, Math.hypot(disp[i].x, disp[i].y));
        coords[i].x += (disp[i].x / d) * Math.min(d, temp);
        coords[i].y += (disp[i].y / d) * Math.min(d, temp);
      }
    }

    sorted.forEach((n, i) => {
      positions.set(n.id, { x: Math.round(coords[i].x), y: Math.round(coords[i].y) });
    });
    return positions;
  }

  // Default: Hierarchical left-to-right layered DAG layout
  const inDegree = new Map<string, number>();
  const adj = new Map<string, string[]>();
  for (const n of nodes) {
    inDegree.set(n.id, 0);
    adj.set(n.id, []);
  }
  for (const e of edges) {
    if (adj.has(e.source_id) && inDegree.has(e.target_id)) {
      adj.get(e.source_id)!.push(e.target_id);
      inDegree.set(e.target_id, (inDegree.get(e.target_id) ?? 0) + 1);
    }
  }

  const layer = new Map<string, number>();
  const queue: string[] = [];
  for (const n of nodes) {
    if ((inDegree.get(n.id) ?? 0) === 0) {
      queue.push(n.id);
      layer.set(n.id, 0);
    }
  }

  let cursor = 0;
  while (cursor < queue.length) {
    const curr = queue[cursor++];
    const currLayer = layer.get(curr) ?? 0;
    for (const next of adj.get(curr) ?? []) {
      const nextDepth = Math.min(currLayer + 1, 8);
      if ((layer.get(next) ?? -1) < nextDepth) {
        layer.set(next, nextDepth);
      }
      const rem = (inDegree.get(next) ?? 1) - 1;
      inDegree.set(next, rem);
      if (rem === 0) {
        queue.push(next);
      }
    }
  }

  for (const n of nodes) {
    if (!layer.has(n.id)) layer.set(n.id, 1);
  }

  const columns = new Map<number, GraphNode[]>();
  for (const n of nodes) {
    const col = layer.get(n.id) ?? 0;
    const bucket = columns.get(col) ?? [];
    bucket.push(n);
    columns.set(col, bucket);
  }

  const sortedCols = Array.from(columns.keys()).sort((a, b) => a - b);
  let xCursor = 20;

  for (const col of sortedCols) {
    const items = columns.get(col)!.sort((a, b) => a.qualified_name.localeCompare(b.qualified_name));
    const subColCount = Math.max(1, Math.ceil(items.length / MAX_ROWS_PER_SUBCOL));
    items.forEach((n, idx) => {
      const subCol = Math.floor(idx / MAX_ROWS_PER_SUBCOL);
      const row = idx % MAX_ROWS_PER_SUBCOL;
      positions.set(n.id, { x: xCursor + subCol * 258, y: row * 108 + 20 });
    });
    xCursor += subColCount * 258 + 75;
  }

  return positions;
}

export interface ArchitectureLayoutOptions {
  layoutMode?: GraphLayoutMode;
  showNodeLabels?: boolean;
  showEdgeLabels?: boolean;
  selectedEdgeId?: string | null;
  searchMatchIds?: Set<string> | null;
  cycleNodeIds?: Set<string> | null;
  pathNodeIds?: Set<string> | null;
  pathEdgeKeys?: Set<string> | null;
  depthByNodeId?: Map<string, number> | null;
}

/**
 * Compute React Flow nodes and edges with support for 4 layouts, search highlights,
 * cycle highlighting, path highlighting, and depth badges.
 */
export function layoutArchitectureFlow(
  nodes: GraphNode[],
  edges: GraphEdge[],
  selectedNodeId?: string | null,
  hoveredNodeId?: string | null,
  options: ArchitectureLayoutOptions = {},
): { flowNodes: Node[]; flowEdges: Edge[] } {
  const {
    layoutMode = "hierarchical",
    showNodeLabels = true,
    showEdgeLabels = true,
    selectedEdgeId = null,
    searchMatchIds = null,
    cycleNodeIds = null,
    pathNodeIds = null,
    pathEdgeKeys = null,
    depthByNodeId = null,
  } = options;

  const activeFocusId = hoveredNodeId ?? selectedNodeId ?? null;
  const hasSearchFilter = Boolean(searchMatchIds && searchMatchIds.size > 0);
  const hasCycleFilter = Boolean(cycleNodeIds && cycleNodeIds.size > 0);
  const hasPathFilter = Boolean(pathNodeIds && pathNodeIds.size > 0);

  const { connectedNodes, connectedEdges } = computeSpotlightSets(edges, activeFocusId);
  const { inCounts, outCounts } = buildDegreeMaps(edges);
  const positions = computePositions(nodes, edges, layoutMode, selectedNodeId);

  const flowNodes: Node[] = nodes.map((n) => {
    const pos = positions.get(n.id) ?? { x: 20, y: 20 };
    const isSelected = n.id === selectedNodeId;
    const inCycle = Boolean(hasCycleFilter && cycleNodeIds!.has(n.id));
    const inPath = Boolean(hasPathFilter && pathNodeIds!.has(n.id));
    const isSearchHit = Boolean(hasSearchFilter && searchMatchIds!.has(n.id));

    let isDimmed = false;
    if (hasPathFilter) {
      isDimmed = !inPath;
    } else if (hasCycleFilter) {
      isDimmed = !inCycle;
    } else if (hasSearchFilter) {
      isDimmed = !isSearchHit;
    } else if (activeFocusId) {
      isDimmed = !connectedNodes.has(n.id);
    }

    const role = resolveNodeRole(n, selectedNodeId);
    const data: RepoFlowNodeData = {
      label: shortTitle(n),
      subtitle: shortSubtitle(n),
      role,
      inCount: inCounts.get(n.id) ?? 0,
      outCount: outCounts.get(n.id) ?? 0,
      depth: depthByNodeId?.get(n.id),
      selected: isSelected,
      dimmed: isDimmed,
      inCycle,
      inPath,
      showLabel: showNodeLabels,
      node: n,
    };

    return {
      id: n.id,
      type: "repoNode",
      sourcePosition: Position.Right,
      targetPosition: Position.Left,
      position: pos,
      data,
    };
  });

  const flowEdges: Edge[] = edges.map((e) => {
    const isUnresolved = e.resolution !== "RESOLVED";
    const isEdgeSelected = e.id === selectedEdgeId;
    const edgePairKey = `${e.source_id}->${e.target_id}`;
    const isPathEdge = Boolean(hasPathFilter && pathEdgeKeys?.has(edgePairKey));
    const isCycleEdge = Boolean(
      hasCycleFilter && cycleNodeIds!.has(e.source_id) && cycleNodeIds!.has(e.target_id),
    );
    const isHighlighted =
      isEdgeSelected || isPathEdge || isCycleEdge || connectedEdges.has(e.id);

    let isDimmed = false;
    if (hasPathFilter) {
      isDimmed = !isPathEdge;
    } else if (hasCycleFilter) {
      isDimmed = !isCycleEdge;
    } else if (hasSearchFilter) {
      isDimmed = !(searchMatchIds!.has(e.source_id) && searchMatchIds!.has(e.target_id));
    } else if (activeFocusId) {
      isDimmed = !connectedEdges.has(e.id);
    }

    const isIncomingToFocus = activeFocusId != null && e.target_id === activeFocusId;
    const isOutgoingFromFocus = activeFocusId != null && e.source_id === activeFocusId;

    const stroke = isCycleEdge
      ? "var(--graph-error)"
      : isPathEdge || isEdgeSelected
        ? "var(--accent-primary)"
        : isUnresolved
          ? "var(--graph-function)"
          : isIncomingToFocus
            ? "var(--graph-module)"
            : isOutgoingFromFocus
              ? "var(--graph-class)"
              : RELATIONSHIP_COLORS[e.relationship] ?? "var(--graph-external)";

    const labelText =
      showEdgeLabels && (isHighlighted || !activeFocusId || isEdgeSelected)
        ? e.relationship
        : undefined;

    return {
      id: e.id,
      type: "smoothstep",
      source: e.source_id,
      target: e.target_id,
      label: labelText,
      animated: isEdgeSelected || isPathEdge || isCycleEdge || (isHighlighted && Boolean(activeFocusId)),
      data: { edge: e },
      style: {
        stroke,
        strokeWidth: isEdgeSelected || isPathEdge || isCycleEdge ? 2.8 : isHighlighted ? 2.2 : 1.4,
        opacity: isDimmed ? 0.14 : 0.94,
        strokeDasharray: isUnresolved ? "5 4" : e.relationship === "CONTAINS" ? "2 3" : undefined,
      },
      labelBgStyle: { fill: "var(--bg-panel)", fillOpacity: 0.9 },
      labelBgPadding: [4, 2] as [number, number],
      labelBgBorderRadius: 4,
      labelStyle: { fontSize: 10, fill: "var(--ink-primary)", fontWeight: isHighlighted ? 600 : 500 },
      markerEnd: { type: MarkerType.ArrowClosed, color: stroke },
    };
  });

  return { flowNodes, flowEdges };
}

/**
 * Left-to-right focused function neighborhood: callers -> focal symbol -> callees/unresolved.
 */
export function layoutFocusedNeighborhood(
  centerNode: GraphNode,
  incomingEdges: GraphEdge[],
  outgoingEdges: GraphEdge[],
  neighbors: GraphNode[],
  unresolvedEdges: GraphEdge[],
  hoveredNodeId?: string | null,
): { flowNodes: Node[]; flowEdges: Edge[] } {
  const neighborMap = new Map<string, GraphNode>(neighbors.map((n) => [n.id, n]));
  const callerIds = Array.from(new Set(incomingEdges.map((e) => e.source_id)));
  const calleeIds = Array.from(new Set(outgoingEdges.map((e) => e.target_id)));

  const allEdges = [...incomingEdges, ...outgoingEdges, ...unresolvedEdges];
  const { connectedNodes, connectedEdges } = computeSpotlightSets(allEdges, hoveredNodeId);
  const { inCounts, outCounts } = buildDegreeMaps(allEdges);

  const flowNodes: Node[] = [];
  const addedNodeIds = new Set<string>();

  const pushNode = (
    node: GraphNode,
    x: number,
    y: number,
    role: RepoFlowNodeData["role"],
  ) => {
    if (addedNodeIds.has(node.id)) return;
    addedNodeIds.add(node.id);
    const isDimmed = Boolean(hoveredNodeId && !connectedNodes.has(node.id));
    const data: RepoFlowNodeData = {
      label: node.name,
      subtitle: shortSubtitle(node),
      role,
      inCount: inCounts.get(node.id) ?? 0,
      outCount: outCounts.get(node.id) ?? 0,
      selected: role === "center",
      dimmed: isDimmed,
      node,
    };
    flowNodes.push({
      id: node.id,
      type: "repoNode",
      sourcePosition: Position.Right,
      targetPosition: Position.Left,
      position: { x, y },
      data,
    });
  };

  const callerCols = Math.max(1, Math.ceil(callerIds.length / MAX_ROWS_PER_SUBCOL));
  const centerX = 20 + callerCols * 250 + 55;
  const maxRows = Math.min(MAX_ROWS_PER_SUBCOL, Math.max(callerIds.length, calleeIds.length, 1));
  const centerY = ((maxRows - 1) * 104) / 2 + 20;

  pushNode(centerNode, centerX, centerY, "center");

  callerIds.forEach((id, idx) => {
    const n = neighborMap.get(id);
    if (!n) return;
    const subCol = Math.floor(idx / MAX_ROWS_PER_SUBCOL);
    const row = idx % MAX_ROWS_PER_SUBCOL;
    pushNode(n, 20 + subCol * 250, row * 104 + 20, n.is_test ? "test" : "caller");
  });

  const calleeStartX = centerX + 295;
  let rightIdx = 0;
  calleeIds.forEach((id) => {
    const n = neighborMap.get(id);
    if (!n) return;
    const subCol = Math.floor(rightIdx / MAX_ROWS_PER_SUBCOL);
    const row = rightIdx % MAX_ROWS_PER_SUBCOL;
    pushNode(n, calleeStartX + subCol * 250, row * 104 + 20, n.is_test ? "test" : "callee");
    rightIdx += 1;
  });

  unresolvedEdges.forEach((edge) => {
    if (!addedNodeIds.has(edge.target_id)) {
      const subCol = Math.floor(rightIdx / MAX_ROWS_PER_SUBCOL);
      const row = rightIdx % MAX_ROWS_PER_SUBCOL;
      pushNode(
        {
          id: edge.target_id,
          node_kind: "external",
          qualified_name: edge.expression ?? edge.target_id,
          name: edge.expression ?? edge.target_id,
          symbol_type: null,
          file_path: null,
          start_line: null,
          end_line: null,
          signature: null,
          parent_class: null,
          is_test: false,
        },
        calleeStartX + subCol * 250,
        row * 104 + 20,
        "unresolved",
      );
      rightIdx += 1;
    }
  });

  const seenEdgeIds = new Set<string>();
  const flowEdges: Edge[] = [];
  for (const e of allEdges) {
    if (seenEdgeIds.has(e.id) || !addedNodeIds.has(e.source_id) || !addedNodeIds.has(e.target_id)) continue;
    seenEdgeIds.add(e.id);
    const isUnresolved = e.resolution !== "RESOLVED";
    const isHighlighted = !hoveredNodeId || connectedEdges.has(e.id);
    const isIncoming = e.target_id === centerNode.id;
    const stroke = isUnresolved
      ? "var(--graph-function)"
      : isIncoming
        ? "var(--graph-module)"
        : "var(--graph-class)";

    flowEdges.push({
      id: e.id,
      type: "smoothstep",
      source: e.source_id,
      target: e.target_id,
      label: isUnresolved
        ? "unresolved"
        : `${e.relationship}${e.evidence_line ? ` :${e.evidence_line}` : ""}`,
      animated: Boolean(hoveredNodeId && connectedEdges.has(e.id)) || isUnresolved,
      style: {
        stroke,
        strokeWidth: hoveredNodeId && connectedEdges.has(e.id) ? 2.4 : 1.7,
        opacity: isHighlighted ? 0.95 : 0.16,
        strokeDasharray: isUnresolved ? "5 4" : undefined,
      },
      labelBgStyle: { fill: "var(--bg-panel)", fillOpacity: 0.92 },
      labelBgPadding: [4, 2] as [number, number],
      labelBgBorderRadius: 4,
      labelStyle: { fontSize: 10, fill: "var(--ink-primary)", fontWeight: 600 },
      markerEnd: { type: MarkerType.ArrowClosed, color: stroke },
    });
  }

  return { flowNodes, flowEdges };
}
