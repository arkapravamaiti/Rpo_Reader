import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  Download,
  FileCode2,
  GitBranch,
  History,
  Play,
  Sparkles,
} from "lucide-react";
import { repomindApi } from "../../services/api";
import type {
  ChangeEventRecord,
  GraphNode,
  ImpactAnalysisResult,
  Phase6HistoryItem,
  Phase6ImpactReport,
  SnapshotRecord,
  SymbolSummaryItem,
  TraversalDirection,
} from "../../types/repomind";
import { triggerTextDownload } from "../../utils/graphExport";
import { ChangeTimeline } from "../ChangeTimeline/ChangeTimeline";
import { ImpactGraph } from "../ImpactGraph/ImpactGraph";
import { Button } from "../ui/Button";

type InputMode = "selection" | "snapshot" | "git_diff" | "description";

interface ChangeImpactWorkspaceProps {
  repositoryId: string;
  repositoryName: string;
  snapshots: SnapshotRecord[];
  symbols: SymbolSummaryItem[];
  selectedSymbolId: string | null;
  changes: ChangeEventRecord[];
  syncing: boolean;
  onSyncNow: () => void;
  onOpenCodeExplorer: (filePath: string, line: number, symbolId?: string | null) => void;
}

const RISK_BADGE: Record<string, string> = {
  LOW: "badge-emerald",
  MODERATE: "badge-cobalt",
  HIGH: "badge-amber",
  CRITICAL: "badge-rose",
};

export function ChangeImpactWorkspace({
  repositoryId,
  repositoryName,
  snapshots,
  symbols,
  selectedSymbolId,
  changes,
  syncing,
  onSyncNow,
  onOpenCodeExplorer,
}: ChangeImpactWorkspaceProps) {
  const [inputMode, setInputMode] = useState<InputMode>("selection");
  const [centerTab, setCenterTab] = useState<"graph" | "timeline">("graph");
  const [baseSnap, setBaseSnap] = useState("");
  const [targetSnap, setTargetSnap] = useState("");
  const [pickedSymbolId, setPickedSymbolId] = useState(selectedSymbolId ?? "");
  const [description, setDescription] = useState("");
  const [depth, setDepth] = useState(3);
  const [direction, setDirection] = useState<TraversalDirection>("incoming");
  const [includeAi, setIncludeAi] = useState(false);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [report, setReport] = useState<Phase6ImpactReport | null>(null);
  const [history, setHistory] = useState<Phase6HistoryItem[]>([]);

  useEffect(() => {
    if (selectedSymbolId) setPickedSymbolId(selectedSymbolId);
  }, [selectedSymbolId]);

  useEffect(() => {
    if (snapshots.length >= 2) {
      setTargetSnap(snapshots[0].id);
      setBaseSnap(snapshots[1].id);
    } else if (snapshots.length === 1) {
      setTargetSnap(snapshots[0].id);
      setBaseSnap(snapshots[0].id);
    }
  }, [snapshots]);

  const refreshHistory = useCallback(async () => {
    try {
      const list = await repomindApi.listImpactHistory(repositoryId, 20);
      setHistory(list);
    } catch {
      setHistory([]);
    }
  }, [repositoryId]);

  useEffect(() => {
    setReport(null);
    void refreshHistory();
  }, [repositoryId, refreshHistory]);

  const runAnalysis = async (aiFlag = includeAi) => {
    setLoading(true);
    setError(null);
    setCenterTab("graph");
    try {
      const res = await repomindApi.runPhase6Impact({
        repository_id: repositoryId,
        input_mode: inputMode,
        base_snapshot_id: inputMode === "snapshot" ? baseSnap || null : null,
        target_snapshot_id: inputMode === "snapshot" ? targetSnap || null : null,
        symbol_ids: inputMode === "selection" && pickedSymbolId ? [pickedSymbolId] : [],
        description: inputMode === "description" ? description : null,
        direction,
        max_depth: depth,
        include_ai_explanation: aiFlag,
        persist: true,
      });
      setReport(res);
      void refreshHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  };

  const loadHistorical = async (analysisId: string) => {
    setLoading(true);
    setError(null);
    try {
      const res = await repomindApi.getImpactReport(repositoryId, analysisId);
      setReport(res);
      setCenterTab("graph");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  };

  const handleExportMd = async () => {
    if (!report) return;
    try {
      const md = await repomindApi.exportImpactMarkdown(repositoryId, report.analysis_id);
      triggerTextDownload(`${repositoryName}-impact-${report.analysis_id}.md`, md, "text/markdown");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleExportJson = () => {
    if (!report) return;
    triggerTextDownload(
      `${repositoryName}-impact-${report.analysis_id}.json`,
      JSON.stringify(report, null, 2),
      "application/json",
    );
  };

  // Adapt Phase6ImpactReport into ImpactGraph's expected shape
  const adaptedImpact = useMemo<ImpactAnalysisResult | null>(() => {
    if (!report || report.changed_nodes.length === 0) return null;
    return {
      root: report.changed_nodes[0].id,
      root_node: report.changed_nodes[0],
      snapshot_id: report.target_snapshot_id,
      index_status: "READY",
      levels: report.levels,
      incoming: report.edges,
      outgoing: report.edges,
      related_tests: [...report.tests.direct, ...report.tests.indirect],
      unresolved_dependencies: [],
      edges: report.edges,
    };
  }, [report]);

  return (
    <div className="p6-shell">
      {/* Top toolbar */}
      <div className="p6-toolbar">
        <div className="p6-toolbar-left">
          <Activity size={16} className="icon-violet" />
          <h2 className="p6-title">Change Impact — {repositoryName}</h2>
          <div className="rm-segmented">
            {(
              [
                ["selection", "Symbol"],
                ["snapshot", "Snapshot Diff"],
                ["git_diff", "Git Diff"],
                ["description", "Proposed"],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                className={`rm-seg-btn ${inputMode === id ? "active" : ""}`}
                onClick={() => setInputMode(id)}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="p6-toolbar-right">
          <label className="p6-ai-toggle" title="Include Gemini explanation (backend-only)">
            <input
              type="checkbox"
              checked={includeAi}
              onChange={(e) => setIncludeAi(e.target.checked)}
            />
            <Sparkles size={12} /> AI Explain
          </label>
          <Button
            variant="primary"
            size="sm"
            icon={<Play size={12} />}
            loading={loading}
            onClick={() => void runAnalysis(includeAi)}
          >
            Analyze Impact
          </Button>
          {report && (
            <>
              <Button variant="secondary" size="sm" icon={<Download size={12} />} onClick={() => void handleExportMd()}>
                MD
              </Button>
              <Button variant="ghost" size="sm" onClick={handleExportJson}>
                JSON
              </Button>
            </>
          )}
        </div>
      </div>

      {error && <div className="ce-diff-error">{error}</div>}

      {/* Main 3-column grid */}
      <div className="p6-body">
        {/* LEFT: Change scope & history */}
        <aside className="p6-left" aria-label="Change scope">
          <div className="p6-panel-section">
            <div className="rm-inspector-section-title">Change Input</div>

            {inputMode === "selection" && (
              <select
                className="rm-repo-select p6-full-select"
                value={pickedSymbolId}
                onChange={(e) => setPickedSymbolId(e.target.value)}
                aria-label="Select symbol to analyze"
              >
                <option value="">Select symbol...</option>
                {symbols.slice(0, 300).map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name} ({s.file_path}:{s.start_line})
                  </option>
                ))}
              </select>
            )}

            {inputMode === "snapshot" && (
              <div className="p6-snap-pair">
                <label className="ce-diff-field">
                  <span>Base</span>
                  <select className="rm-repo-select" value={baseSnap} onChange={(e) => setBaseSnap(e.target.value)}>
                    {snapshots.map((s) => (
                      <option key={s.id} value={s.id}>
                        v{s.graph_version} ({s.id.slice(0, 8)})
                      </option>
                    ))}
                  </select>
                </label>
                <label className="ce-diff-field">
                  <span>Target</span>
                  <select className="rm-repo-select" value={targetSnap} onChange={(e) => setTargetSnap(e.target.value)}>
                    {snapshots.map((s) => (
                      <option key={s.id} value={s.id}>
                        v{s.graph_version} ({s.id.slice(0, 8)})
                      </option>
                    ))}
                  </select>
                </label>
              </div>
            )}

            {inputMode === "git_diff" && (
              <p className="subtle-text">
                Inspects read-only Git working-tree changes without modifying files or executing hooks.
              </p>
            )}

            {inputMode === "description" && (
              <>
                <textarea
                  className="p6-textarea"
                  rows={3}
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="Describe intended change (e.g., modify token expiration)..."
                />
                <span className="meta-chip">Proposed-change analysis (not observed diff)</span>
              </>
            )}
          </div>

          {report && (
            <div className="p6-panel-section">
              <div className="rm-inspector-section-title">
                Changed Files ({report.changed_files.length})
              </div>
              {report.changed_files.slice(0, 14).map((fp) => (
                <button
                  key={fp}
                  type="button"
                  className="p6-file-btn mono"
                  onClick={() => onOpenCodeExplorer(fp, 1)}
                >
                  <FileCode2 size={11} /> {fp}
                </button>
              ))}
            </div>
          )}

          <div className="p6-panel-section p6-history">
            <div className="rm-inspector-section-title">
              <History size={11} /> History ({history.length})
            </div>
            {history.length === 0 ? (
              <p className="subtle-text">No saved impact reports yet.</p>
            ) : (
              history.map((h) => (
                <button
                  key={h.id}
                  type="button"
                  className={`p6-hist-item ${report?.analysis_id === h.id ? "is-active" : ""}`}
                  onClick={() => void loadHistorical(h.id)}
                >
                  <span className={`badge ${RISK_BADGE[h.risk_level] ?? "badge-cobalt"}`}>
                    {h.risk_level}
                  </span>
                  <span className="p6-hist-meta">
                    {h.input_mode} · {h.affected_count} impacted
                  </span>
                </button>
              ))
            )}
          </div>
        </aside>

        {/* CENTER: Impact graph / Timeline */}
        <section className="p6-center">
          <div className="p6-center-tabs">
            <button
              type="button"
              className={`ce-left-tab ${centerTab === "graph" ? "active" : ""}`}
              onClick={() => setCenterTab("graph")}
            >
              <Activity size={12} /> Impact Graph
            </button>
            <button
              type="button"
              className={`ce-left-tab ${centerTab === "timeline" ? "active" : ""}`}
              onClick={() => setCenterTab("timeline")}
            >
              <GitBranch size={12} /> Change Timeline ({changes.length})
            </button>
          </div>

          {centerTab === "graph" ? (
            <div className="p6-graph-fill">
              <ImpactGraph
                impact={adaptedImpact}
                depth={depth}
                onChangeDepth={setDepth}
                direction={direction}
                onChangeDirection={setDirection}
                onSelectNode={(node: GraphNode) => {
                  if (node.file_path) {
                    onOpenCodeExplorer(node.file_path, node.start_line ?? 1, node.id);
                  }
                }}
              />
            </div>
          ) : (
            <ChangeTimeline events={changes} syncing={syncing} onSyncNow={onSyncNow} />
          )}
        </section>

        {/* RIGHT: Risk & Evidence inspector */}
        <aside className="p6-right" aria-label="Risk and impact inspector">
          {!report ? (
            <p className="subtle-text">
              Choose a symbol, snapshot pair, Git diff, or proposed change and click{" "}
              <strong>Analyze Impact</strong>.
            </p>
          ) : (
            <>
              <div className="p6-risk-card">
                <div className="p6-risk-top">
                  <span className={`badge ${RISK_BADGE[report.risk.level] ?? "badge-cobalt"}`}>
                    {report.risk.level} RISK
                  </span>
                  <span className="mono">{report.risk.score}/100 (heuristic)</span>
                </div>
                {report.proposed_change && (
                  <span className="badge badge-amber">Proposed Change — Not Observed</span>
                )}
                <ul className="p6-reasons">
                  {report.risk.reasons.map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
              </div>

              <div className="rm-kv-list">
                <div className="rm-kv-row">
                  <span>Direct Impact (L1)</span>
                  <strong>{report.direct_impact.length}</strong>
                </div>
                <div className="rm-kv-row">
                  <span>Indirect Impact (L2+)</span>
                  <strong>{report.indirect_impact.length}</strong>
                </div>
                <div className="rm-kv-row">
                  <span>Affected Files</span>
                  <strong>{report.affected_files.length}</strong>
                </div>
                <div className="rm-kv-row">
                  <span>API / DB Leads</span>
                  <strong>
                    {report.api_impact.length} / {report.database_impact.length}
                  </strong>
                </div>
              </div>

              {report.ai_explanation && (
                <div className="rm-inspector-section">
                  <div className="rm-inspector-section-title">AI Explanation</div>
                  <pre className="ce-ai-answer">{report.ai_explanation}</pre>
                </div>
              )}

              <div className="rm-inspector-section">
                <div className="rm-inspector-section-title">
                  Verified Citations ({report.citations.filter((c) => c.verified).length})
                </div>
                {report.citations.slice(0, 12).map((c, idx) =>
                  c.verified ? (
                    <button
                      key={`${c.file_path}:${c.start_line}:${idx}`}
                      type="button"
                      className="p6-file-btn mono"
                      onClick={() => onOpenCodeExplorer(c.file_path, c.start_line, c.symbol_id)}
                    >
                      {c.file_path}:{c.start_line}
                    </button>
                  ) : null,
                )}
              </div>
            </>
          )}
        </aside>
      </div>

      {/* Bottom Validation Plan strip */}
      {report && (
        <footer className="p6-bottom">
          <div>
            <strong>Validation Plan (Read-Only — Not Executed):</strong>{" "}
            <span>
              Tests: {report.tests.direct.length} direct · {report.tests.indirect.length} indirect ·{" "}
              {report.tests.uncertain.length} uncertain
            </span>
          </div>
          <div className="p6-bottom-files">
            {report.validation_plan.suggested_test_files.slice(0, 5).map((tf) => (
              <button
                key={tf}
                type="button"
                className="pill-btn"
                onClick={() => onOpenCodeExplorer(tf, 1)}
              >
                {tf}
              </button>
            ))}
          </div>
          <span className="p6-disclaimer">{report.tests.scope_disclaimer}</span>
        </footer>
      )}
    </div>
  );
}
