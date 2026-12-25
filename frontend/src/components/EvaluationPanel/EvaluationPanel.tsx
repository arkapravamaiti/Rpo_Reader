import { Play } from "lucide-react";
import type { EvaluationRunRecord, RepositoryOverview } from "../../types/repomind";

interface EvaluationPanelProps {
  overview: RepositoryOverview | null;
  runs: EvaluationRunRecord[];
  running: boolean;
  onRunEvaluation: () => void;
}

export function EvaluationPanel({
  overview,
  runs,
  running,
  onRunEvaluation,
}: EvaluationPanelProps) {
  const latest = runs[0];
  const metrics = (latest?.metrics ?? {}) as Record<string, Record<string, number> | number>;
  const graphMetrics = (metrics.graph_metrics ?? {}) as Record<string, number>;
  const retrievalMetrics = (metrics.retrieval_metrics ?? {}) as Record<string, number>;
  const citationMetrics = (metrics.citation_metrics ?? {}) as Record<string, number>;
  const opMetrics = (metrics.operational_metrics ?? {}) as Record<string, number>;

  return (
    <div className="panel-stage">
      <div className="panel-toolbar">
        <div>
          <h3>Evaluation &amp; Structural Accuracy</h3>
          <p className="subtle-text">
            Runs deterministic AST/graph benchmark questions against the active snapshot.
          </p>
        </div>
        <button type="button" className="btn-primary" onClick={onRunEvaluation} disabled={running}>
          <Play size={14} />
          <span>{running ? "Running benchmark..." : "Run benchmark"}</span>
        </button>
      </div>

      {overview && (
        <div className="metrics-grid">
          <div className="metric-box">
            <div className="metric-label">Files / Python</div>
            <div className="metric-value">
              {overview.file_count} / {overview.python_file_count}
            </div>
          </div>
          <div className="metric-box">
            <div className="metric-label">Symbols Extracted</div>
            <div className="metric-value">
              {Object.values(overview.symbol_counts).reduce((a, b) => a + b, 0)}
            </div>
          </div>
          <div className="metric-box">
            <div className="metric-label">Graph Edges</div>
            <div className="metric-value">
              {Object.values(overview.edge_counts).reduce((a, b) => a + b, 0)}
            </div>
          </div>
          <div className="metric-box">
            <div className="metric-label">Unresolved Calls</div>
            <div className="metric-value text-amber">{overview.unresolved_edge_count}</div>
          </div>
        </div>
      )}

      {latest ? (
        <div className="eval-details">
          <div className="metrics-grid">
            <div className="metric-box">
              <div className="metric-label">Edge Precision / Recall</div>
              <div className="metric-value">
                {graphMetrics.edge_precision != null ? graphMetrics.edge_precision.toFixed(2) : "—"} /{" "}
                {graphMetrics.edge_recall != null ? graphMetrics.edge_recall.toFixed(2) : "—"}
              </div>
            </div>
            <div className="metric-box">
              <div className="metric-label">Retrieval Recall@5</div>
              <div className="metric-value">
                {retrievalMetrics.recall_at_5 != null ? retrievalMetrics.recall_at_5.toFixed(2) : "—"}
              </div>
            </div>
            <div className="metric-box">
              <div className="metric-label">MRR</div>
              <div className="metric-value">
                {retrievalMetrics.mrr != null ? retrievalMetrics.mrr.toFixed(2) : "—"}
              </div>
            </div>
            <div className="metric-box">
              <div className="metric-label">Citation Accuracy</div>
              <div className="metric-value text-emerald">
                {citationMetrics.citation_accuracy != null ? citationMetrics.citation_accuracy.toFixed(2) : "—"}
              </div>
            </div>
            <div className="metric-box">
              <div className="metric-label">Query Latency (Avg / P50 / P95)</div>
              <div className="metric-value">
                {opMetrics.avg_query_ms != null ? opMetrics.avg_query_ms.toFixed(1) : "—"} /{" "}
                {opMetrics.p50_query_ms != null ? opMetrics.p50_query_ms.toFixed(1) : "—"} /{" "}
                {opMetrics.p95_query_ms != null ? opMetrics.p95_query_ms.toFixed(1) : "—"} ms
              </div>
            </div>
            <div className="metric-box">
              <div className="metric-label">Graph Cache Hit Ratio</div>
              <div className="metric-value text-emerald">
                {opMetrics.cache_hit_ratio != null ? `${(opMetrics.cache_hit_ratio * 100).toFixed(1)}%` : "—"}
              </div>
            </div>
            <div className="metric-box">
              <div className="metric-label">Avg Context Tokens</div>
              <div className="metric-value">
                {opMetrics.avg_context_tokens != null ? opMetrics.avg_context_tokens.toFixed(0) : "—"}
              </div>
            </div>
          </div>

          <div className="ctx-title">Benchmark history ({runs.length})</div>
          <div className="timeline-list">
            {runs.map((run) => (
              <div key={run.id} className="timeline-item">
                <span className="badge badge-emerald">{run.id}</span>
                <div className="timeline-body">
                  <div className="timeline-path">Snapshot {run.snapshot_id ?? "-"}</div>
                </div>
                <div className="timeline-meta">
                  <span>{new Date(run.created_at).toLocaleString()}</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      ) : (
        <div className="canvas-empty">
          <h3>No benchmark runs recorded</h3>
          <p>Click <strong>Run benchmark</strong> to evaluate precision, recall, MRR, and citation accuracy.</p>
        </div>
      )}
    </div>
  );
}
