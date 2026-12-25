import { useEffect, useState } from "react";
import { GitCompare, Loader2 } from "lucide-react";
import { repomindApi } from "../../services/api";
import type { SnapshotRecord, SnapshotSourceDiffResponse } from "../../types/repomind";

interface SnapshotSourceDiffPanelProps {
  repositoryId: string;
  snapshots: SnapshotRecord[];
  filePath: string | null;
  symbolId: string | null;
}

export function SnapshotSourceDiffPanel({
  repositoryId,
  snapshots,
  filePath,
  symbolId,
}: SnapshotSourceDiffPanelProps) {
  const [fromSnap, setFromSnap] = useState<string>("");
  const [toSnap, setToSnap] = useState<string>("");
  const [scope, setScope] = useState<"file" | "symbol">("file");
  const [viewMode, setViewMode] = useState<"unified" | "side">("unified");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [diff, setDiff] = useState<SnapshotSourceDiffResponse | null>(null);

  useEffect(() => {
    if (snapshots.length >= 2) {
      setToSnap((prev) => (prev && snapshots.some((s) => s.id === prev) ? prev : snapshots[0].id));
      setFromSnap((prev) => (prev && snapshots.some((s) => s.id === prev) ? prev : snapshots[1].id));
    } else if (snapshots.length === 1) {
      setFromSnap(snapshots[0].id);
      setToSnap(snapshots[0].id);
    }
  }, [snapshots]);

  useEffect(() => {
    if (!filePath || !fromSnap || !toSnap) {
      setDiff(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    repomindApi
      .getSnapshotSourceDiff(
        repositoryId,
        fromSnap,
        toSnap,
        filePath,
        scope === "symbol" && symbolId ? symbolId : undefined,
      )
      .then((res) => {
        if (!cancelled) setDiff(res);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [repositoryId, fromSnap, toSnap, filePath, symbolId, scope]);

  if (!filePath) {
    return (
      <div className="panel-empty">
        <GitCompare size={22} className="icon-muted" />
        <p>Select a file or symbol to compare persisted source chunks across snapshots.</p>
      </div>
    );
  }

  return (
    <div className="ce-diff-panel">
      <div className="ce-diff-toolbar">
        <div className="ce-diff-selects">
          <label className="ce-diff-field">
            <span>Baseline</span>
            <select
              className="rm-repo-select"
              value={fromSnap}
              onChange={(e) => setFromSnap(e.target.value)}
              aria-label="Baseline snapshot"
            >
              {snapshots.map((s) => (
                <option key={s.id} value={s.id}>
                  v{s.graph_version} ({s.id.slice(0, 10)})
                </option>
              ))}
            </select>
          </label>
          <span className="ce-diff-arrow" aria-hidden="true">→</span>
          <label className="ce-diff-field">
            <span>Target</span>
            <select
              className="rm-repo-select"
              value={toSnap}
              onChange={(e) => setToSnap(e.target.value)}
              aria-label="Target snapshot"
            >
              {snapshots.map((s) => (
                <option key={s.id} value={s.id}>
                  v{s.graph_version} ({s.id.slice(0, 10)})
                </option>
              ))}
            </select>
          </label>
        </div>

        <div className="ce-diff-controls">
          <div className="rm-segmented">
            <button
              type="button"
              className={`rm-seg-btn ${scope === "file" ? "active" : ""}`}
              onClick={() => setScope("file")}
            >
              File
            </button>
            <button
              type="button"
              className={`rm-seg-btn ${scope === "symbol" ? "active" : ""}`}
              disabled={!symbolId}
              onClick={() => setScope("symbol")}
            >
              Symbol
            </button>
          </div>
          <div className="rm-segmented">
            <button
              type="button"
              className={`rm-seg-btn ${viewMode === "unified" ? "active" : ""}`}
              onClick={() => setViewMode("unified")}
            >
              Unified
            </button>
            <button
              type="button"
              className={`rm-seg-btn ${viewMode === "side" ? "active" : ""}`}
              onClick={() => setViewMode("side")}
            >
              Side-by-Side
            </button>
          </div>
        </div>
      </div>

      {snapshots.length < 2 && (
        <div className="ce-diff-note">
          Only {snapshots.length} snapshot is persisted for this repository. Re-index after code
          changes to compare two distinct snapshots.
        </div>
      )}

      {loading && (
        <div className="panel-empty">
          <Loader2 size={18} className="spin" />
          <p>Comparing persisted code chunks...</p>
        </div>
      )}

      {error && <div className="ce-diff-error">{error}</div>}

      {!loading && !error && diff && (
        <>
          <div className="ce-diff-stats">
            <span className="mono">{diff.symbol_name ?? diff.file_path}</span>
            <span className="badge badge-emerald">+{diff.added_lines} lines</span>
            <span className="badge badge-rose">-{diff.removed_lines} lines</span>
            {diff.changed_symbols.length > 0 && (
              <span className="badge badge-cobalt">
                {diff.changed_symbols.length} symbol change(s)
              </span>
            )}
          </div>

          {diff.changed_symbols.length > 0 && (
            <div className="ce-diff-symbols">
              {diff.changed_symbols.slice(0, 12).map((s) => (
                <span
                  key={s}
                  className={`ce-diff-sym-chip ${
                    s.startsWith("+") ? "is-add" : s.startsWith("-") ? "is-del" : "is-mod"
                  }`}
                >
                  {s}
                </span>
              ))}
            </div>
          )}

          {!diff.baseline_available && !diff.target_available ? (
            <div className="panel-empty">
              <p>
                No indexed symbol source chunks were persisted for <code>{diff.file_path}</code>{" "}
                in either selected snapshot.
              </p>
            </div>
          ) : viewMode === "unified" ? (
            <div className="ce-diff-code">
              {diff.unified_diff ? (
                diff.unified_diff.split("\n").map((line, i) => (
                  <div
                    key={i}
                    className={`ce-diff-line ${
                      line.startsWith("+") && !line.startsWith("+++")
                        ? "is-add"
                        : line.startsWith("-") && !line.startsWith("---")
                          ? "is-del"
                          : line.startsWith("@@")
                            ? "is-hunk"
                            : ""
                    }`}
                  >
                    <pre>{line || " "}</pre>
                  </div>
                ))
              ) : (
                <div className="ce-diff-note">
                  No source differences found between the selected snapshots.
                </div>
              )}
            </div>
          ) : (
            <div className="ce-diff-side">
              <div className="ce-diff-pane">
                <div className="ce-diff-pane-head">
                  Baseline v{diff.from_snapshot.graph_version} ({diff.from_snapshot.id.slice(0, 10)})
                </div>
                <pre className="ce-diff-pane-code">
                  {diff.baseline_available ? diff.baseline_source : "(not present in baseline snapshot)"}
                </pre>
              </div>
              <div className="ce-diff-pane">
                <div className="ce-diff-pane-head">
                  Target v{diff.to_snapshot.graph_version} ({diff.to_snapshot.id.slice(0, 10)})
                </div>
                <pre className="ce-diff-pane-code">
                  {diff.target_available ? diff.target_source : "(not present in target snapshot)"}
                </pre>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
