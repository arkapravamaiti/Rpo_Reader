import { MarkerType, Position, type Edge, type Node } from "@xyflow/react";
import type { GraphEdge, GraphNode } from "../types/repomind";
import type { RepoFlowNodeData } from "../components/GraphNodes/RepoFlowNode";

const RELATIONSHIP_COLORS: Record<string, string> = {
  CALLS: "#1d4ed8",
  IMPORTS: "#0f766e",
  INHERITS: "#6d28d9",
  TESTS: "#047857",
  CONTAINS: "#64748b",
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
    const fname = node.file_path.split("/").pop() ?? node.name;
    return fname;
  }
  return node.name;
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
 * Compute left-to-right layered architecture layout with spotlight edge highlighting.
 */
export function layoutArchitectureFlow(
  nodes: GraphNode[],
  edges: GraphEdge[],
  selectedNodeId?: string | null,
  hoveredNodeId?: string | null,
): { flowNodes: Node[]; flowEdges: Edge[] } {
  const activeFocusId = hoveredNodeId ?? selectedNodeId ?? null;
  const { connectedNodes, connectedEdges } = computeSpotlightSets(edges, activeFocusId);
  const { inCounts, outCounts } = buildDegreeMaps(edges);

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

  const flowNodes: Node[] = [];
  const sortedCols = Array.from(columns.keys()).sort((a, b) => a - b);
  let xCursor = 20;

  for (const col of sortedCols) {
    const items = columns.get(col)!.sort((a, b) => a.qualified_name.localeCompare(b.qualified_name));
    const subColCount = Math.max(1, Math.ceil(items.length / MAX_ROWS_PER_SUBCOL));
    items.forEach((n, idx) => {
      const subCol = Math.floor(idx / MAX_ROWS_PER_SUBCOL);
      const row = idx % MAX_ROWS_PER_SUBCOL;
      const isSelected = n.id === selectedNodeId;
      const isDimmed = Boolean(activeFocusId && !connectedNodes.has(n.id));
      const role: RepoFlowNodeData["role"] =
        n.node_kind === "external" ? "unresolved" : n.is_test ? "test" : "module";

      const data: RepoFlowNodeData = {
        label: shortTitle(n),
        subtitle: shortSubtitle(n),
        role,
        inCount: inCounts.get(n.id) ?? 0,
        outCount: outCounts.get(n.id) ?? 0,
        selected: isSelected,
        dimmed: isDimmed,
        node: n,
      };

      flowNodes.push({
        id: n.id,
        type: "repoNode",
        sourcePosition: Position.Right,
        targetPosition: Position.Left,
        position: { x: xCursor + subCol * 255, y: row * 106 + 20 },
        data,
      });
    });
    xCursor += subColCount * 255 + 75;
  }

  const flowEdges: Edge[] = edges.map((e) => {
    const isUnresolved = e.resolution !== "RESOLVED";
    const isHighlighted = connectedEdges.has(e.id);
    const isDimmed = Boolean(activeFocusId && !isHighlighted);
    const isIncomingToFocus = activeFocusId != null && e.target_id === activeFocusId;
    const isOutgoingFromFocus = activeFocusId != null && e.source_id === activeFocusId;

    const stroke = isUnresolved
      ? "#b45309"
      : isIncomingToFocus
        ? "#1d4ed8"
        : isOutgoingFromFocus
          ? "#047857"
          : RELATIONSHIP_COLORS[e.relationship] ?? "#475569";

    return {
      id: e.id,
      type: "smoothstep",
      source: e.source_id,
      target: e.target_id,
      label: isHighlighted || !activeFocusId ? e.relationship : undefined,
      animated: isHighlighted || isUnresolved,
      style: {
        stroke,
        strokeWidth: isHighlighted ? 2.5 : 1.4,
        opacity: isDimmed ? 0.14 : 0.95,
        strokeDasharray: isUnresolved ? "5 4" : undefined,
      },
      labelStyle: { fontSize: 10, fill: "#111827", fontWeight: isHighlighted ? 700 : 500 },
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
      ? "#b45309"
      : isIncoming
        ? "#1d4ed8"
        : "#047857";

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
        strokeWidth: hoveredNodeId && connectedEdges.has(e.id) ? 2.5 : 1.75,
        opacity: isHighlighted ? 0.95 : 0.14,
        strokeDasharray: isUnresolved ? "5 4" : undefined,
      },
      labelStyle: { fontSize: 10, fill: "#111827", fontWeight: 600 },
      markerEnd: { type: MarkerType.ArrowClosed, color: stroke },
    });
  }

  return { flowNodes, flowEdges };
}
