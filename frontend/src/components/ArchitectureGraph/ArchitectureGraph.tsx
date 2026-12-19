import { useMemo, useState } from "react";
import {
  Background,
  Controls,
  MiniMap,
  ReactFlow,
  type Node,
} from "@xyflow/react";
import type {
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
}: ArchitectureGraphProps) {
  const [hoveredNodeId, setHoveredNodeId] = useState<string | null>(null);

  const { flowNodes, flowEdges } = useMemo(() => {
    if (!graph) return { flowNodes: [], flowEdges: [] };
    return layoutArchitectureFlow(
      graph.nodes,
      graph.edges,
      selectedModuleId,
      hoveredNodeId,
    );
  }, [graph, selectedModuleId, hoveredNodeId]);

  if (!graph || graph.nodes.length === 0) {
    return (
      <div className="canvas-empty">
        <h3>Architecture graph unavailable</h3>
        <p>Register and index a Python repository to inspect module imports and structural boundaries.</p>
      </div>
    );
  }

  return (
    <div className="graph-stage">
      <div className="graph-toolbar">
        <span className="toolbar-stat">
          Modules: <strong>{graph.nodes.length}</strong>
        </span>
        <span className="toolbar-stat">
          Import edges: <strong>{graph.edges.length}</strong>
        </span>
        <span className="toolbar-hint">
          Hover or click any module to spotlight connections and view its functions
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

      <div className="flow-container">
        <ReactFlow
          nodes={flowNodes}
          edges={flowEdges}
          nodeTypes={NODE_TYPES}
          fitView
          fitViewOptions={{ padding: 0.16 }}
          minZoom={0.18}
          maxZoom={2}
          onNodeMouseEnter={(_e, node: Node) => setHoveredNodeId(node.id)}
          onNodeMouseLeave={() => setHoveredNodeId(null)}
          onNodeClick={(_event, node: Node) => {
            const raw = node.data?.node as GraphNode | undefined;
            if (raw && raw.node_kind === "module") {
              onSelectModule(raw);
            }
          }}
        >
          <Background color="#e2e8f0" gap={20} />
          <Controls />
          <MiniMap pannable zoomable nodeColor="#cbd5e1" />
        </ReactFlow>
      </div>

      {moduleDetails && (
        <div className="connected-strip">
          <div className="connected-strip-header">
            <div>
              <strong>{moduleDetails.module.file_path ?? moduleDetails.module.qualified_name}</strong>
              <span className="subtle-inline">
                {" "}
                · {moduleDetails.symbols.length} symbols · {moduleDetails.imported_by.length} upstream ·{" "}
                {moduleDetails.imports_modules.length} downstream
              </span>
            </div>
          </div>

          <div className="connected-columns">
            <div className="connected-col">
              <div className="connected-col-title">
                Functions &amp; Classes in module ({moduleDetails.symbols.length})
              </div>
              <div className="connected-chips">
                {moduleDetails.symbols.length === 0 ? (
                  <span className="subtle-inline">No functions or classes defined</span>
                ) : (
                  moduleDetails.symbols.map((sym) => (
                    <button
                      key={sym.id}
                      type="button"
                      className="conn-chip conn-chip-fn"
                      onClick={() => onSelectSymbol(sym)}
                      title={`${sym.qualified_name} (${sym.caller_count} callers, ${sym.callee_count} callees)`}
                    >
                      <span>{sym.name}</span>
                      <span className="chip-count">
                        {sym.caller_count}← {sym.callee_count}→
                      </span>
                    </button>
                  ))
                )}
              </div>
            </div>

            <div className="connected-col">
              <div className="connected-col-title">
                Connected Modules ({moduleDetails.imported_by.length + moduleDetails.imports_modules.length})
              </div>
              <div className="connected-chips">
                {moduleDetails.imported_by.map((m) => (
                  <button
                    key={`in-${m.id}`}
                    type="button"
                    className="conn-chip conn-chip-in"
                    onClick={() => onSelectModule(m)}
                    title={`Imported by ${m.qualified_name}`}
                  >
                    ← {m.file_path?.split("/").pop() ?? m.name}
                  </button>
                ))}
                {moduleDetails.imports_modules.map((m) => (
                  <button
                    key={`out-${m.id}`}
                    type="button"
                    className="conn-chip conn-chip-out"
                    onClick={() => onSelectModule(m)}
                    title={`Imports ${m.qualified_name}`}
                  >
                    → {m.file_path?.split("/").pop() ?? m.name}
                  </button>
                ))}
                {moduleDetails.imported_by.length === 0 && moduleDetails.imports_modules.length === 0 && (
                  <span className="subtle-inline">No internal module import edges</span>
                )}
              </div>
            </div>

            <div className="connected-col">
              <div className="connected-col-title">
                Cross-Module Connected Functions (
                {moduleDetails.incoming_callers.length + moduleDetails.outgoing_callees.length})
              </div>
              <div className="connected-chips">
                {moduleDetails.incoming_callers.map((fn) => (
                  <button
                    key={`cin-${fn.id}`}
                    type="button"
                    className="conn-chip conn-chip-in"
                    onClick={() => onSelectGraphNode(fn)}
                    title={`Caller: ${fn.qualified_name}`}
                  >
                    ← {fn.name}
                  </button>
                ))}
                {moduleDetails.outgoing_callees.map((fn) => (
                  <button
                    key={`cout-${fn.id}`}
                    type="button"
                    className="conn-chip conn-chip-out"
                    onClick={() => onSelectGraphNode(fn)}
                    title={`Callee: ${fn.qualified_name}`}
                  >
                    → {fn.name}
                  </button>
                ))}
                {moduleDetails.incoming_callers.length === 0 &&
                  moduleDetails.outgoing_callees.length === 0 && (
                    <span className="subtle-inline">No cross-module function calls</span>
                  )}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
