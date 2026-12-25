import { useCallback, useEffect, useState } from "react";
import { Download, Play, Plus, Trash2 } from "lucide-react";
import type { EvaluationRunRecord, RepositoryOverview } from "../../types/repomind";
import { triggerTextDownload } from "../../utils/graphExport";
import { EvaluationPanel } from "../EvaluationPanel/EvaluationPanel";
import { Button } from "../ui/Button";

interface DatasetSummary {
  id: string;
  name: string;
  version: number;
  case_count: number;
}

interface LabCaseResult {
  case_id: string;
  question: string;
  expected_files: string[];
  expected_symbols: string[];
  retrieved_files: string[];
  retrieved_symbols: string[];
  precision_at_k: number;
  recall_at_k: number;
  mrr: number;
  ndcg_at_k: number;
  citation_validity: number;
  latency_ms: number;
  passed: boolean;
  failure_category: string | null;
}

interface LabRun {
  id: string;
  dataset_id: string;
  dataset_version: number;
  snapshot_id: string | null;
  summary: {
    total_cases: number;
    passed_cases: number;
    failed_cases: number;
    precision_at_k: number;
    recall_at_k: number;
    mrr: number;
    hit_rate_at_k: number;
    ndcg_at_k: number;
    citation_validity_rate: number;
    avg_latency_ms: number;
    p50_latency_ms: number;
    p95_latency_ms: number;
    percentile_warning?: string | null;
  };
  cases?: LabCaseResult[];
  created_at: string;
}

interface TestingLabWorkspaceProps {
  repositoryId: string;
  overview: RepositoryOverview | null;
  runs: EvaluationRunRecord[];
  runningBenchmark: boolean;
  onRunBenchmark: () => void;
}

export function TestingLabWorkspace({
  repositoryId,
  overview,
  runs,
  runningBenchmark,
  onRunBenchmark,
}: TestingLabWorkspaceProps) {
  const [tab, setTab] = useState<"benchmark" | "datasets" | "compare">("benchmark");
  const [datasets, setDatasets] = useState<DatasetSummary[]>([]);
  const [selectedDsId, setSelectedDsId] = useState<string>("");
  const [newDsName, setNewDsName] = useState("");
  const [caseQ, setCaseQ] = useState("");
  const [caseFiles, setCaseFiles] = useState("");
  const [caseSyms, setCaseSyms] = useState("");

  const [labRuns, setLabRuns] = useState<LabRun[]>([]);
  const [activeRun, setActiveRun] = useState<LabRun | null>(null);
  const [runA, setRunA] = useState("");
  const [runB, setRunB] = useState("");
  const [comparison, setComparison] = useState<{
    compatible_datasets: boolean;
    warning: string | null;
    deltas: Record<string, number>;
    regressed_cases: string[];
    improved_cases: string[];
  } | null>(null);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [dsRes, rRes] = await Promise.all([
        fetch(`/api/evaluation/datasets?repository_id=${encodeURIComponent(repositoryId)}`).then((r) => r.json()),
        fetch(`/api/evaluation/lab/runs?repository_id=${encodeURIComponent(repositoryId)}`).then((r) => r.json()),
      ]);
      if (Array.isArray(dsRes)) {
        setDatasets(dsRes);
        if (!selectedDsId && dsRes.length > 0) setSelectedDsId(dsRes[0].id);
      }
      if (Array.isArray(rRes)) {
        setLabRuns(rRes);
        if (rRes.length >= 2) {
          setRunB((p) => p || rRes[0].id);
          setRunA((p) => p || rRes[1].id);
        }
      }
    } catch {
      // ignore transient error
    }
  }, [repositoryId, selectedDsId]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const handleCreateDataset = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newDsName.trim()) return;
    setError(null);
    setBusy(true);
    try {
      const res = await fetch("/api/evaluation/datasets", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ repository_id: repositoryId, name: newDsName.trim() }),
      });
      if (!res.ok) throw new Error(await res.text());
      const created = await res.json();
      setNewDsName("");
      setSelectedDsId(created.id);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleAddCase = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedDsId || !caseQ.trim()) return;
    setError(null);
    setBusy(true);
    try {
      const res = await fetch(`/api/evaluation/datasets/${encodeURIComponent(selectedDsId)}/cases`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          repository_id: repositoryId,
          question: caseQ.trim(),
          expected_files: caseFiles.split(",").map((s) => s.trim()).filter(Boolean),
          expected_symbols: caseSyms.split(",").map((s) => s.trim()).filter(Boolean),
        }),
      });
      if (!res.ok) throw new Error(await res.text());
      setCaseQ("");
      setCaseFiles("");
      setCaseSyms("");
      setNotice("Test case added.");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleRunLab = async () => {
    if (!selectedDsId) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const res = await fetch("/api/evaluation/lab/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ repository_id: repositoryId, dataset_id: selectedDsId, k: 5 }),
      });
      if (!res.ok) throw new Error(await res.text());
      const data = await res.json();
      setActiveRun(data);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleExport = async (dsId: string) => {
    const res = await fetch(
      `/api/evaluation/datasets/${encodeURIComponent(dsId)}/export?repository_id=${encodeURIComponent(repositoryId)}&format=json`,
    );
    if (res.ok) {
      triggerTextDownload(`dataset-${dsId}.json`, await res.text(), "application/json");
    }
  };

  const handleDelete = async (dsId: string) => {
    await fetch(
      `/api/evaluation/datasets/${encodeURIComponent(dsId)}?repository_id=${encodeURIComponent(repositoryId)}`,
      { method: "DELETE" },
    );
    if (selectedDsId === dsId) setSelectedDsId("");
    await refresh();
  };

  const handleCompare = async () => {
    if (!runA || !runB) return;
    setError(null);
    const res = await fetch(
      `/api/evaluation/lab/runs/compare?repository_id=${encodeURIComponent(repositoryId)}&run_a=${encodeURIComponent(runA)}&run_b=${encodeURIComponent(runB)}`,
    );
    if (!res.ok) {
      setError(await res.text());
      return;
    }
    setComparison(await res.json());
  };

  const handleReview = async (caseId: string, verdict: "correct" | "incorrect") => {
    if (!activeRun) return;
    await fetch("/api/evaluation/reviews", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        repository_id: repositoryId,
        run_id: activeRun.id,
        case_id: caseId,
        verdict,
      }),
    });
    setNotice(`Saved human review '${verdict}' for ${caseId}.`);
  };

  return (
    <div className="p7-shell">
      <div className="p7-tabs" role="tablist" aria-label="Testing lab views">
        <button
          type="button"
          className={`rm-seg-btn ${tab === "benchmark" ? "active" : ""}`}
          onClick={() => setTab("benchmark")}
        >
          Structural Benchmark
        </button>
        <button
          type="button"
          className={`rm-seg-btn ${tab === "datasets" ? "active" : ""}`}
          onClick={() => setTab("datasets")}
        >
          Custom Datasets &amp; Lab ({datasets.length})
        </button>
        <button
          type="button"
          className={`rm-seg-btn ${tab === "compare" ? "active" : ""}`}
          onClick={() => setTab("compare")}
        >
          Regression Compare ({labRuns.length})
        </button>
      </div>

      {error && <div className="ce-diff-error">{error}</div>}
      {notice && <div className="ce-diff-note">{notice}</div>}

      {tab === "benchmark" && (
        <EvaluationPanel
          overview={overview}
          runs={runs}
          running={runningBenchmark}
          onRunEvaluation={onRunBenchmark}
        />
      )}

      {tab === "datasets" && (
        <div className="p7-grid">
          <div className="p7-card">
            <h3>Datasets</h3>
            <form className="p7-row" onSubmit={handleCreateDataset}>
              <input
                className="rm-input"
                value={newDsName}
                onChange={(e) => setNewDsName(e.target.value)}
                placeholder="New dataset name..."
              />
              <Button type="submit" variant="primary" size="sm" icon={<Plus size={12} />} loading={busy}>
                Create
              </Button>
            </form>
            <div className="p7-list">
              {datasets.map((d) => (
                <div
                  key={d.id}
                  className={`p7-ds-item ${selectedDsId === d.id ? "is-active" : ""}`}
                  onClick={() => setSelectedDsId(d.id)}
                >
                  <div>
                    <strong>{d.name}</strong>
                    <div className="subtle-text">v{d.version} · {d.case_count} cases</div>
                  </div>
                  <div className="p7-ds-actions">
                    <button type="button" className="code-tool-btn" onClick={(e) => { e.stopPropagation(); void handleExport(d.id); }} title="Export JSON">
                      <Download size={12} />
                    </button>
                    <button type="button" className="code-tool-btn" onClick={(e) => { e.stopPropagation(); void handleDelete(d.id); }} title="Delete dataset">
                      <Trash2 size={12} />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="p7-card">
            <div className="p7-head-row">
              <h3>Add Case &amp; Execute</h3>
              <Button
                variant="primary"
                size="sm"
                icon={<Play size={12} />}
                disabled={!selectedDsId}
                loading={busy}
                onClick={() => void handleRunLab()}
              >
                Run Evaluation
              </Button>
            </div>
            <form className="p7-form" onSubmit={handleAddCase}>
              <input className="rm-input" value={caseQ} onChange={(e) => setCaseQ(e.target.value)} placeholder="Question (e.g., Where is indexing handled?)" />
              <input className="rm-input" value={caseFiles} onChange={(e) => setCaseFiles(e.target.value)} placeholder="Expected files (comma-separated)" />
              <input className="rm-input" value={caseSyms} onChange={(e) => setCaseSyms(e.target.value)} placeholder="Expected symbols (comma-separated)" />
              <Button type="submit" variant="secondary" size="sm" disabled={!selectedDsId || !caseQ.trim()}>
                Add Test Case
              </Button>
            </form>

            {activeRun && (
              <div className="p7-results">
                <div className="metrics-grid">
                  <div className="metric-box"><div className="metric-label">P@5 / R@5</div><div className="metric-value">{activeRun.summary.precision_at_k.toFixed(2)} / {activeRun.summary.recall_at_k.toFixed(2)}</div></div>
                  <div className="metric-box"><div className="metric-label">MRR / NDCG@5</div><div className="metric-value">{activeRun.summary.mrr.toFixed(2)} / {activeRun.summary.ndcg_at_k.toFixed(2)}</div></div>
                  <div className="metric-box"><div className="metric-label">Citation Valid</div><div className="metric-value">{(activeRun.summary.citation_validity_rate * 100).toFixed(0)}%</div></div>
                  <div className="metric-box"><div className="metric-label">Avg / P95 ms</div><div className="metric-value">{activeRun.summary.avg_latency_ms} / {activeRun.summary.p95_latency_ms}</div></div>
                </div>
                {activeRun.summary.percentile_warning && (
                  <p className="subtle-text">{activeRun.summary.percentile_warning}</p>
                )}
                {(activeRun.cases ?? []).map((c) => (
                  <div key={c.case_id} className="p7-case-row">
                    <div>
                      <span className={`badge ${c.passed ? "badge-emerald" : "badge-rose"}`}>
                        {c.passed ? "PASS" : c.failure_category ?? "FAIL"}
                      </span>{" "}
                      <strong>{c.question}</strong>
                      <div className="subtle-text mono">
                        Retrieved: {c.retrieved_files.slice(0, 3).join(", ") || "none"}
                      </div>
                    </div>
                    <div className="p7-review-btns">
                      <button type="button" className="pill-btn" onClick={() => void handleReview(c.case_id, "correct")}>Correct</button>
                      <button type="button" className="pill-btn" onClick={() => void handleReview(c.case_id, "incorrect")}>Incorrect</button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {tab === "compare" && (
        <div className="p7-card">
          <h3>Regression Run Comparison</h3>
          <div className="p7-row">
            <select className="rm-repo-select" value={runA} onChange={(e) => setRunA(e.target.value)}>
              <option value="">Baseline run...</option>
              {labRuns.map((r) => (
                <option key={r.id} value={r.id}>{r.id} (v{r.dataset_version})</option>
              ))}
            </select>
            <select className="rm-repo-select" value={runB} onChange={(e) => setRunB(e.target.value)}>
              <option value="">Target run...</option>
              {labRuns.map((r) => (
                <option key={r.id} value={r.id}>{r.id} (v{r.dataset_version})</option>
              ))}
            </select>
            <Button variant="primary" size="sm" onClick={() => void handleCompare()} disabled={!runA || !runB}>
              Compare
            </Button>
          </div>
          {comparison && (
            <div className="p7-results">
              {comparison.warning && <div className="ce-diff-note">{comparison.warning}</div>}
              <div className="metrics-grid">
                {Object.entries(comparison.deltas).map(([k, v]) => (
                  <div key={k} className="metric-box">
                    <div className="metric-label">{k}</div>
                    <div className={`metric-value ${v > 0 && k !== "avg_latency_ms" ? "text-emerald" : v < 0 && k !== "avg_latency_ms" ? "text-rose" : ""}`}>
                      {v > 0 ? `+${v}` : v}
                    </div>
                  </div>
                ))}
              </div>
              <div className="subtle-text">
                Regressed cases: {comparison.regressed_cases.length} · Improved cases: {comparison.improved_cases.length}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
