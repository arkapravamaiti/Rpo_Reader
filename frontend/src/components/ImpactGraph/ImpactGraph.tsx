import { useMemo, useState } from "react";
import {
  Background,
  Controls,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type Node,
} from "@xyflow/react";
import type {
  GraphNode,
  ImpactAnalysisResult,
  TraversalDirection,
} from "../../types/repomind";
import { RepoFlowNode, type RepoFlowNodeData } from "../GraphNodes/RepoFlowNode";

interface ImpactGraphProps {
  impact: ImpactAnalysisResult | null;
  depth: number;
  onChangeDepth: (depth: number) => void;
  direction: TraversalDirection;
  onChangeDirection: (dir: TraversalDirection) => void;
  onSelectNode: (node: GraphNode) => void;
}

const NODE_TYPES = { repoNode: RepoFlowNode };

export function ImpactGraph({
  impact,
  depth,
  onChangeDepth,
  direction,
  onChangeDirection,
  onSelectNode,
}: ImpactGraphProps) {
  const [hoveredNodeId, setHoveredNodeId] = useState<string | null>(null);

  const { flowNodes, flowEdges } = useMemo(() => {
    if (!impact || !impact.root_node) {
      return { flowNodes: [], flowEdges: [] };
    }

    const connectedNodes = new Set<string>();
    const connectedEdges = new Set<string>();
    if (hoveredNodeId) {
      connectedNodes.add(hoveredNodeId);
      for (const e of impact.edges) {
        if (e.source_id === hoveredNodeId || e.target_id === hoveredNodeId) {
          connectedEdges.add(e.id);
          connectedNodes.add(e.source_id);
          connectedNodes.add(e.target_id);
        }
      }
    }

    const flowNodes: Node[] = [];
    const added = new Set<string>();

    const addNode = (
      n: GraphNode,
      x: number,
      y: number,
      role: RepoFlowNodeData["role"],
      subLabel?: string,
    ) => {
      if (added.has(n.id)) return;
      added.add(n.id);
      const data: RepoFlowNodeData = {
        label: n.name,
        subtitle: subLabel ?? (n.file_path ? `${n.file_path}:${n.start_line ?? 1}` : n.qualified_name),
        role,
        selected: role === "center",
        dimmed: Boolean(hoveredNodeId && !connectedNodes.has(n.id)),
        node: n,
      };
      flowNodes.push({
        id: n.id,
        type: "repoNode",
        sourcePosition: Position.Right,
        targetPosition: Position.Left,
        position: { x, y },
        data,
      });
    };

    addNode(impact.root_node, 20, 140, "center");

    const levelKeys = Object.keys(impact.levels)
      .map(Number)
      .sort((a, b) => a - b);

    const MAX_ROWS = 5;
    let xCursor = 290;

    for (const lvl of levelKeys) {
      const nodes = impact.levels[String(lvl)] ?? [];
      if (nodes.length === 0) continue;
      const subCols = Math.max(1, Math.ceil(nodes.length / MAX_ROWS));
      nodes.forEach((n, idx) => {
        const subCol = Math.floor(idx / MAX_ROWS);
        const row = idx % MAX_ROWS;
        addNode(
          n,
          xCursor + subCol * 255,
          row * 104 + 20,
          n.is_test ? "test" : "level",
          `Level ${lvl} · ${n.file_path?.split("/").pop() ?? ""}:${n.start_line ?? 1}`,
        );
      });
      xCursor += subCols * 255 + 55;
    }

    impact.related_tests.forEach((t, idx) => {
      const subCol = Math.floor(idx / MAX_ROWS);
      const row = idx % MAX_ROWS;
      addNode(t, xCursor + subCol * 255, row * 104 + 20, "test");
    });

    const flowEdges: Edge[] = impact.edges
      .filter((e) => added.has(e.source_id) && added.has(e.target_id))
      .map((e) => {
        const isHighlighted = !hoveredNodeId || connectedEdges.has(e.id);
        const stroke = e.relationship === "TESTS" ? "var(--graph-class)" : "var(--graph-module)";
        return {
          id: e.id,
          type: "smoothstep",
          source: e.source_id,
          target: e.target_id,
          label: `${e.relationship}${e.evidence_line ? ` :${e.evidence_line}` : ""}`,
          animated: Boolean(hoveredNodeId && connectedEdges.has(e.id)),
          style: {
            stroke,
            strokeWidth: hoveredNodeId && connectedEdges.has(e.id) ? 2.4 : 1.6,
            opacity: isHighlighted ? 0.95 : 0.16,
          },
          labelBgStyle: { fill: "var(--bg-panel)", fillOpacity: 0.92 },
          labelBgPadding: [4, 2] as [number, number],
          labelBgBorderRadius: 4,
          labelStyle: { fontSize: 10, fill: "var(--ink-primary)", fontWeight: 600 },
          markerEnd: { type: MarkerType.ArrowClosed, color: stroke },
        };
      });

    return { flowNodes, flowEdges };
  }, [impact, hoveredNodeId]);

  if (!impact || !impact.root_node) {
    return (
      <div className="canvas-empty">
        <h3>Select a symbol for impact analysis</h3>
        <p>Inspect Level 1–N downstream and upstream blast radius plus graph-linked tests.</p>
      </div>
    );
  }

  return (
    <div className="graph-stage">
      <div className="graph-toolbar">
        <div className="toolbar-group">
          <span className="toolbar-label">Depth:</span>
          {[1, 2, 3, 4].map((d) => (
            <button
              key={d}
              type="button"
              className={`pill-btn ${depth === d ? "active" : ""}`}
              onClick={() => onChangeDepth(d)}
            >
              L{d}
            </button>
          ))}
        </div>

        <div className="toolbar-group">
          <span className="toolbar-label">Scope:</span>
          {(["both", "incoming", "outgoing"] as const).map((dir) => (
            <button
              key={dir}
              type="button"
              className={`pill-btn ${direction === dir ? "active" : ""}`}
              onClick={() => onChangeDirection(dir)}
            >
              {dir}
            </button>
          ))}
        </div>

        <span className="toolbar-stat">
          Impacted: <strong>{Math.max(0, flowNodes.length - 1)}</strong> · Tests:{" "}
          <strong className="text-emerald">{impact.related_tests.length}</strong>
        </span>
      </div>

      <div className="flow-container">
        <ReactFlow
          nodes={flowNodes}
          edges={flowEdges}
          nodeTypes={NODE_TYPES}
          fitView
          fitViewOptions={{ padding: 0.16 }}
          minZoom={0.2}
          maxZoom={2}
          onNodeMouseEnter={(_e, node: Node) => setHoveredNodeId(node.id)}
          onNodeMouseLeave={() => setHoveredNodeId(null)}
          onNodeClick={(_event, node: Node) => {
            const raw = node.data?.node as GraphNode | undefined;
            if (raw && raw.node_kind === "symbol") onSelectNode(raw);
          }}
        >
          <Background color="var(--graph-dot)" gap={20} />
          <Controls />
        </ReactFlow>
      </div>
    </div>
  );
}
