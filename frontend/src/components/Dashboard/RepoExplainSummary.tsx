import { useMemo, useState } from "react";
import { ChevronDown, ChevronUp } from "lucide-react";
import type { GraphNode, RepositoryOverview, SerializedGraph } from "../../types/repomind";

interface RepoExplainSummaryProps {
  overview: RepositoryOverview;
  archGraph: SerializedGraph | null;
  onSelectModule: (node: GraphNode) => void;
  onOpenFullGraph: (moduleId?: string) => void;
}

export function RepoExplainSummary({
  overview,
  archGraph,
  onSelectModule,
  onOpenFullGraph,
}: RepoExplainSummaryProps) {
  const [compOpen, setCompOpen] = useState(false);
  const [connOpen, setConnOpen] = useState(false);

  const nodes = archGraph?.nodes ?? [];
  const edges = archGraph?.edges ?? [];

  const nodeMap = useMemo(() => {
    const map = new Map<string, GraphNode>();
    for (const n of nodes) map.set(n.id, n);
    return map;
  }, [nodes]);

  // Real entry points: modules with highest outgoing/incoming connectivity
  const entryPoints = useMemo(() => {
    const deg = new Map<string, number>();
    for (const e of edges) {
      deg.set(e.source_id, (deg.get(e.source_id) ?? 0) + 1);
      deg.set(e.target_id, (deg.get(e.target_id) ?? 0) + 1);
    }
    return [...nodes]
      .filter((n) => n.node_kind === "module")
      .sort((a, b) => (deg.get(b.id) ?? 0) - (deg.get(a.id) ?? 0) || a.name.localeCompare(b.name))
      .slice(0, 6);
  }, [nodes, edges]);

  const totalSymbols = Object.values(overview.symbol_counts).reduce((a, b) => a + b, 0);
  const totalEdges = Object.values(overview.edge_counts).reduce((a, b) => a + b, 0);

  return (
    <section className="lg-explain-card" aria-label={`How ${overview.repository.name} works`}>
      <h2 className="lg-explain-title">How {overview.repository.name} works</h2>
      <p className="lg-explain-body">
        Indexed <strong>{overview.file_count}</strong> repository files (
        <strong>{overview.python_file_count}</strong> parsed Python modules), extracting{" "}
        <strong>{totalSymbols}</strong> AST symbols and <strong>{totalEdges}</strong> static
        dependency edges across <strong>{nodes.length}</strong> architecture components. Select any
        entry point or 3D glass node above to inspect its source lines, callers, and change impact.
      </p>

      {entryPoints.length > 0 && (
        <>
          <div className="lg-entry-eyebrow">Main Entry Points &amp; Core Modules</div>
          <div className="lg-entry-pills">
            {entryPoints.map((node) => (
              <button
                key={node.id}
                type="button"
                className="lg-entry-pill"
                onClick={() => {
                  onSelectModule(node);
                  onOpenFullGraph(node.id);
                }}
              >
                <strong className="mono">{node.file_path ? node.file_path.split("/").pop() : node.name}</strong>
                <span>{node.qualified_name}</span>
              </button>
            ))}
          </div>
        </>
      )}

      <div className="lg-accordions">
        <div className="lg-accordion">
          <button
            type="button"
            className="lg-accordion-trigger"
            onClick={() => setCompOpen((p) => !p)}
            aria-expanded={compOpen}
          >
            <span>
              Components
              <span className="lg-accordion-count">{nodes.length}</span>
            </span>
            {compOpen ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
          </button>
          {compOpen && (
            <div className="lg-accordion-body">
              {nodes.slice(0, 36).map((n) => (
                <button
                  key={n.id}
                  type="button"
                  className="lg-accordion-item"
                  onClick={() => {
                    onSelectModule(n);
                    onOpenFullGraph(n.id);
                  }}
                >
                  <strong className="mono">{n.name}</strong>
                  <span>{n.node_kind}</span>
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="lg-accordion">
          <button
            type="button"
            className="lg-accordion-trigger"
            onClick={() => setConnOpen((p) => !p)}
            aria-expanded={connOpen}
          >
            <span>
              Connections
              <span className="lg-accordion-count">{edges.length}</span>
            </span>
            {connOpen ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
          </button>
          {connOpen && (
            <div className="lg-accordion-body">
              {edges.slice(0, 36).map((e) => {
                const src = nodeMap.get(e.source_id);
                const dst = nodeMap.get(e.target_id);
                return (
                  <button
                    key={e.id}
                    type="button"
                    className="lg-accordion-item"
                    onClick={() => {
                      if (src) {
                        onSelectModule(src);
                        onOpenFullGraph(src.id);
                      }
                    }}
                  >
                    <span className="mono">
                      {src?.name ?? e.source_id} → {dst?.name ?? e.target_id}
                    </span>
                    <span>{e.relationship}</span>
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
