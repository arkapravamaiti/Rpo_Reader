import { useMemo, useState } from "react";
import {
  Background,
  Controls,
  ReactFlow,
  type Node,
} from "@xyflow/react";
import type {
  GraphNode,
  RelationshipType,
  SymbolDependenciesResponse,
  TraversalDirection,
} from "../../types/repomind";
import { layoutFocusedNeighborhood } from "../../utils/graphLayout";
import { RepoFlowNode } from "../GraphNodes/RepoFlowNode";

interface FunctionGraphProps {
  dependencies: SymbolDependenciesResponse | null;
  direction: TraversalDirection;
  onChangeDirection: (dir: TraversalDirection) => void;
  relationshipTypes: RelationshipType[];
  onToggleRelationship: (rel: RelationshipType) => void;
  onSelectNode: (node: GraphNode) => void;
}

const AVAILABLE_RELS: RelationshipType[] = ["CALLS", "INHERITS", "TESTS", "IMPORTS"];
const NODE_TYPES = { repoNode: RepoFlowNode };

export function FunctionGraph({
  dependencies,
  direction,
  onChangeDirection,
  relationshipTypes,
  onToggleRelationship,
  onSelectNode,
}: FunctionGraphProps) {
  const [hoveredNodeId, setHoveredNodeId] = useState<string | null>(null);

  const { flowNodes, flowEdges } = useMemo(() => {
    if (!dependencies) return { flowNodes: [], flowEdges: [] };
    return layoutFocusedNeighborhood(
      dependencies.symbol,
      dependencies.incoming,
      dependencies.outgoing,
      dependencies.neighbors,
      dependencies.unresolved_dependencies,
      hoveredNodeId,
    );
  }, [dependencies, hoveredNodeId]);

  const neighborMap = useMemo(() => {
    const map = new Map<string, GraphNode>();
    if (dependencies) {
      for (const n of dependencies.neighbors) {
        map.set(n.id, n);
      }
    }
    return map;
  }, [dependencies]);

  if (!dependencies) {
    return (
      <div className="canvas-empty">
        <h3>Select a function or class</h3>
        <p>
          Pick any symbol from the Functions rail or click a module in Architecture to inspect its callers, callees, and unresolved calls.
        </p>
      </div>
    );
  }

  return (
    <div className="graph-stage">
      <div className="graph-toolbar">
        <div className="toolbar-group">
          <span className="toolbar-label">Direction:</span>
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

        <div className="toolbar-group">
          <span className="toolbar-label">Relationships:</span>
          {AVAILABLE_RELS.map((rel) => (
            <button
              key={rel}
              type="button"
              className={`pill-btn ${relationshipTypes.includes(rel) ? "active" : ""}`}
              onClick={() => onToggleRelationship(rel)}
            >
              {rel}
            </button>
          ))}
        </div>

        <span className="toolbar-stat">
          In: <strong className="text-cobalt">{dependencies.incoming.length}</strong> · Out:{" "}
          <strong className="text-emerald">{dependencies.outgoing.length}</strong>
          {dependencies.unresolved_dependencies.length > 0 && (
            <> · Unresolved: <strong className="text-amber">{dependencies.unresolved_dependencies.length}</strong></>
          )}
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
            if (raw && raw.node_kind === "symbol") {
              onSelectNode(raw);
            }
          }}
        >
          <Background color="var(--graph-dot)" gap={20} />
          <Controls />
        </ReactFlow>
      </div>

      <div className="connected-strip">
        <div className="connected-strip-header">
          <strong>{dependencies.symbol.qualified_name}</strong>
          <span className="subtle-inline">
            {" "}
            ({dependencies.symbol.file_path}:{dependencies.symbol.start_line}) — click any connected function to inspect
          </span>
        </div>

        <div className="connected-columns">
          <div className="connected-col">
            <div className="connected-col-title">
              Incoming Callers ({dependencies.incoming.length})
            </div>
            <div className="connected-chips">
              {dependencies.incoming.length === 0 ? (
                <span className="subtle-inline">No direct callers found</span>
              ) : (
                dependencies.incoming.map((edge) => {
                  const caller = neighborMap.get(edge.source_id);
                  return (
                    <button
                      key={edge.id}
                      type="button"
                      className="conn-chip conn-chip-in"
                      onClick={() => caller && onSelectNode(caller)}
                      title={`${caller?.qualified_name ?? edge.source_id} (${edge.evidence_file_path}:${edge.evidence_line})`}
                    >
                      ← {caller?.name ?? edge.source_id}
                      {edge.evidence_line ? ` :${edge.evidence_line}` : ""}
                    </button>
                  );
                })
              )}
            </div>
          </div>

          <div className="connected-col">
            <div className="connected-col-title">
              Outgoing Callees ({dependencies.outgoing.length})
            </div>
            <div className="connected-chips">
              {dependencies.outgoing.length === 0 ? (
                <span className="subtle-inline">No outgoing calls</span>
              ) : (
                dependencies.outgoing.map((edge) => {
                  const callee = neighborMap.get(edge.target_id);
                  return (
                    <button
                      key={edge.id}
                      type="button"
                      className="conn-chip conn-chip-out"
                      onClick={() => callee && onSelectNode(callee)}
                      title={`${callee?.qualified_name ?? edge.target_id} (${edge.evidence_file_path}:${edge.evidence_line})`}
                    >
                      → {callee?.name ?? edge.target_id}
                      {edge.evidence_line ? ` :${edge.evidence_line}` : ""}
                    </button>
                  );
                })
              )}
            </div>
          </div>

          {dependencies.unresolved_dependencies.length > 0 && (
            <div className="connected-col">
              <div className="connected-col-title">
                External / Unresolved ({dependencies.unresolved_dependencies.length})
              </div>
              <div className="connected-chips">
                {dependencies.unresolved_dependencies.slice(0, 10).map((edge) => (
                  <span key={edge.id} className="conn-chip conn-chip-amber">
                    {edge.expression ?? edge.target_id}
                    {edge.evidence_line ? ` :${edge.evidence_line}` : ""}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
