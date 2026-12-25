import { useEffect, useMemo, useRef, useState } from "react";
import {
  Background,
  Controls,
  MiniMap,
  ReactFlow,
  type Edge,
  type Node,
  type ReactFlowInstance,
} from "@xyflow/react";
import type {
  GraphEdge,
  GraphLayoutMode,
  GraphNode,
  ModuleDetailsResponse,
  SerializedGraph,
  SymbolSummaryItem,
} from "../../types/repomind";
import { layoutArchitectureFlow } from "../../utils/graphLayout";
import { RepoFlowNode } from "../GraphNodes/RepoFlowNode";

interface ArchitectureGraphProps {
  graph: SerializedGraph | null;
  includeExternal: boolean;
  onToggleExternal: (next: boolean) => void;
  selectedModuleId: string | null;
  moduleDetails: ModuleDetailsResponse | null;
  onSelectModule: (node: GraphNode) => void;
  onSelectSymbol: (symbol: SymbolSummaryItem) => void;
  onSelectGraphNode: (node: GraphNode) => void;
  onSelectEdge?: (edge: GraphEdge) => void;
  onDoubleClickNode?: (node: GraphNode) => void;
  previewMode?: boolean;
  layoutMode?: GraphLayoutMode;
  showMinimap?: boolean;
  showGrid?: boolean;
  showNodeLabels?: boolean;
  showEdgeLabels?: boolean;
  selectedEdgeId?: string | null;
  searchMatchIds?: Set<string> | null;
  cycleNodeIds?: Set<string> | null;
  pathNodeIds?: Set<string> | null;
  pathEdgeKeys?: Set<string> | null;
  depthByNodeId?: Map<string, number> | null;
  resetSignal?: number;
  zoomSignal?: { action: "in" | "out" | "fit"; seq: number } | null;
  onLayoutReady?: (flowNodes: Node[], flowEdges: Edge[]) => void;
  onZoomChange?: (zoom: number) => void;
}

const NODE_TYPES = { repoNode: RepoFlowNode };

export function ArchitectureGraph({
  graph,
  includeExternal,
  onToggleExternal,
  selectedModuleId,
  moduleDetails,
  onSelectModule,
  onSelectSymbol,
  onSelectGraphNode,
  onSelectEdge,
  onDoubleClickNode,
  previewMode = false,
  layoutMode = "hierarchical",
  showMinimap = true,
  showGrid = true,
  showNodeLabels = true,
  showEdgeLabels = true,
  selectedEdgeId = null,
  searchMatchIds = null,
  cycleNodeIds = null,
  pathNodeIds = null,
  pathEdgeKeys = null,
  depthByNodeId = null,
  resetSignal = 0,
  zoomSignal = null,
  onLayoutReady,
  onZoomChange,
}: ArchitectureGraphProps) {
  const [hoveredNodeId, setHoveredNodeId] = useState<string | null>(null);
  const rfRef = useRef<ReactFlowInstance | null>(null);

  const { flowNodes, flowEdges } = useMemo(() => {
    if (!graph) return { flowNodes: [], flowEdges: [] };
    return layoutArchitectureFlow(
      graph.nodes,
      graph.edges,
      selectedModuleId,
      hoveredNodeId,
      {
        layoutMode,
        showNodeLabels,
        showEdgeLabels,
        selectedEdgeId,
        searchMatchIds,
        cycleNodeIds,
        pathNodeIds,
        pathEdgeKeys,
        depthByNodeId,
      },
    );
  }, [
    graph,
    selectedModuleId,
    hoveredNodeId,
    layoutMode,
    showNodeLabels,
    showEdgeLabels,
    selectedEdgeId,
    searchMatchIds,
    cycleNodeIds,
    pathNodeIds,
    pathEdgeKeys,
    depthByNodeId,
  ]);

  useEffect(() => {
    onLayoutReady?.(flowNodes, flowEdges);
  }, [flowNodes, flowEdges, onLayoutReady]);

  useEffect(() => {
    if (!rfRef.current || resetSignal === 0) return;
    rfRef.current.fitView({ padding: 0.16, duration: 280 });
  }, [resetSignal, layoutMode]);

  useEffect(() => {
    if (!rfRef.current || !zoomSignal) return;
    if (zoomSignal.action === "in") rfRef.current.zoomIn({ duration: 180 });
    else if (zoomSignal.action === "out") rfRef.current.zoomOut({ duration: 180 });
    else rfRef.current.fitView({ padding: 0.16, duration: 260 });
  }, [zoomSignal]);

  if (!graph || graph.nodes.length === 0) {
    return (
      <div className="canvas-empty">
        <h3>Architecture graph unavailable</h3>
        <p>Architecture data is not available yet. Run repository analysis to inspect modules and relationships.</p>
      </div>
    );
  }

  return (
    <div className={`graph-stage ${previewMode ? "is-preview" : ""}`}>
      {!previewMode && !onSelectEdge && (
        <div className="graph-toolbar">
          <span className="toolbar-stat">
            Modules: <strong>{graph.nodes.length}</strong>
          </span>
          <span className="toolbar-stat">
            Edges: <strong>{graph.edges.length}</strong>
          </span>
          <span className="toolbar-hint">
            Hover or click any node to spotlight connections
          </span>
          <label className="toolbar-check">
            <input
              type="checkbox"
              checked={includeExternal}
              onChange={(e) => onToggleExternal(e.target.checked)}
            />
            <span>Show external packages</span>
          </label>
        </div>
      )}

      <div className="flow-container">
        <ReactFlow
          nodes={flowNodes}
          edges={flowEdges}
          nodeTypes={NODE_TYPES}
          fitView
          fitViewOptions={{ padding: previewMode ? 0.2 : 0.16 }}
          minZoom={0.12}
          maxZoom={2.2}
          onInit={(instance) => {
            rfRef.current = instance;
          }}
          onMoveEnd={(_e, vp) => {
            onZoomChange?.(Math.round(vp.zoom * 100));
          }}
          onNodeMouseEnter={(_e, node: Node) => setHoveredNodeId(node.id)}
          onNodeMouseLeave={() => setHoveredNodeId(null)}
          onNodeClick={(_event, node: Node) => {
            const raw = node.data?.node as GraphNode | undefined;
            if (!raw) return;
            if (raw.node_kind === "module") {
              onSelectModule(raw);
            } else {
              onSelectGraphNode(raw);
            }
          }}
          onNodeDoubleClick={(_event, node: Node) => {
            const raw = node.data?.node as GraphNode | undefined;
            if (raw && onDoubleClickNode) onDoubleClickNode(raw);
          }}
          onEdgeClick={(_event, edge: Edge) => {
            const rawEdge = (edge.data as { edge?: GraphEdge } | undefined)?.edge;
            if (rawEdge && onSelectEdge) onSelectEdge(rawEdge);
          }}
        >
          {showGrid && <Background color="var(--graph-dot)" gap={20} />}
          {previewMode ? null : <Controls showInteractive={false} />}
          {!previewMode && showMinimap && (
            <MiniMap
              pannable
              zoomable
              nodeColor="var(--graph-minimap-node)"
              maskColor="var(--graph-minimap-mask)"
            />
          )}
        </ReactFlow>
      </div>

      {!previewMode && moduleDetails && !onSelectEdge && (
        <div className="connected-strip">
          <div className="connected-strip-header">
            <strong>{moduleDetails.module.file_path ?? moduleDetails.module.qualified_name}</strong>
            <span className="subtle-inline">
              {" · "}{moduleDetails.symbols.length} symbols · {moduleDetails.imported_by.length} upstream · {moduleDetails.imports_modules.length} downstream
            </span>
          </div>
          <div className="connected-columns">
            <div className="connected-col">
              <div className="connected-col-title">Functions &amp; Classes ({moduleDetails.symbols.length})</div>
              <div className="connected-chips">
                {moduleDetails.symbols.map((sym) => (
                  <button
                    key={sym.id}
                    type="button"
                    className="conn-chip conn-chip-fn"
                    onClick={() => onSelectSymbol(sym)}
                  >
                    <span>{sym.name}</span>
                    <span className="chip-count">{sym.caller_count}← {sym.callee_count}→</span>
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
