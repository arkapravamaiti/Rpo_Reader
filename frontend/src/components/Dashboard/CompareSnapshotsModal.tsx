import { useEffect, useState } from "react";
import { ArrowRight, GitCompare } from "lucide-react";
import { repomindApi } from "../../services/api";
import type { SnapshotDiffSummary, SnapshotRecord } from "../../types/repomind";
import { Modal } from "../ui/Modal";
import { Button } from "../ui/Button";

interface CompareSnapshotsModalProps {
  open: boolean;
  onClose: () => void;
  repositoryId: string;
  snapshots: SnapshotRecord[];
}

export function CompareSnapshotsModal({
  open,
  onClose,
  repositoryId,
  snapshots,
}: CompareSnapshotsModalProps) {
  const [fromId, setFromId] = useState("");
  const [toId, setToId] = useState("");
  const [diff, setDiff] = useState<SnapshotDiffSummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open || snapshots.length === 0) return;
    setToId(snapshots[0]?.id ?? "");
    setFromId(snapshots[1]?.id ?? snapshots[0]?.id ?? "");
    setDiff(null);
    setError(null);
  }, [open, snapshots]);

  const handleCompare = async () => {
    if (!fromId || !toId) return;
    setLoading(true);
    setError(null);
    try {
      const res = await repomindApi.compareSnapshots(repositoryId, fromId, toId);
      setDiff(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Compare Snapshots"
      subtitle="Inspect structural node and edge differences between persisted graph snapshots."
      maxWidth={680}
    >
      {snapshots.length < 2 ? (
        <div className="rm-empty-inline-box">
          <GitCompare size={20} className="icon-muted" />
          <p>
            At least two snapshots are required to compare changes. Modify files in your repository
            and run <strong>Detect &amp; sync changes</strong> (or re-index) to generate a new
            snapshot.
          </p>
        </div>
      ) : (
        <div className="rm-compare-body">
          <div className="rm-compare-controls">
            <div className="rm-compare-field">
              <label className="rm-field-label" htmlFor="cmp-from">Base Snapshot</label>
              <select
                id="cmp-from"
                className="rm-repo-select"
                value={fromId}
                onChange={(e) => setFromId(e.target.value)}
              >
                {snapshots.map((s) => (
                  <option key={s.id} value={s.id}>
                    v{s.graph_version} · {s.id}
                    {s.commit_sha ? ` (${s.commit_sha.slice(0, 7)})` : ""}
                  </option>
                ))}
              </select>
            </div>
            <ArrowRight size={16} className="icon-muted" aria-hidden="true" />
            <div className="rm-compare-field">
              <label className="rm-field-label" htmlFor="cmp-to">Target Snapshot</label>
              <select
                id="cmp-to"
                className="rm-repo-select"
                value={toId}
                onChange={(e) => setToId(e.target.value)}
              >
                {snapshots.map((s) => (
                  <option key={s.id} value={s.id}>
                    v{s.graph_version} · {s.id}
                    {s.commit_sha ? ` (${s.commit_sha.slice(0, 7)})` : ""}
                  </option>
                ))}
              </select>
            </div>
            <Button
              variant="primary"
              size="sm"
              loading={loading}
              onClick={handleCompare}
              disabled={!fromId || !toId}
            >
              Compare
            </Button>
          </div>

          {error && <div className="rm-inline-error">{error}</div>}

          {diff && (
            <div className="rm-compare-results">
              <div className="metrics-grid">
                <div className="metric-box">
                  <div className="metric-label">Nodes</div>
                  <div className="metric-value">
                    {diff.from_node_count} → {diff.to_node_count}
                  </div>
                </div>
                <div className="metric-box">
                  <div className="metric-label">Edges</div>
                  <div className="metric-value">
                    {diff.from_edge_count} → {diff.to_edge_count}
                  </div>
                </div>
                <div className="metric-box">
                  <div className="metric-label">Added / Removed Nodes</div>
                  <div className="metric-value">
                    <span className="text-emerald">+{diff.added_nodes.length}</span> /{" "}
                    <span className="text-rose">-{diff.removed_nodes.length}</span>
                  </div>
                </div>
                <div className="metric-box">
                  <div className="metric-label">Added / Removed Edges</div>
                  <div className="metric-value">
                    <span className="text-emerald">+{diff.added_edges.length}</span> /{" "}
                    <span className="text-rose">-{diff.removed_edges.length}</span>
                  </div>
                </div>
              </div>

              {diff.added_nodes.length === 0 &&
              diff.removed_nodes.length === 0 &&
              diff.modified_nodes.length === 0 &&
              diff.added_edges.length === 0 &&
              diff.removed_edges.length === 0 ? (
                <p className="subtle-text">No structural differences between these two snapshots.</p>
              ) : (
                <div className="rm-diff-lists">
                  {diff.added_nodes.length > 0 && (
                    <div>
                      <div className="ctx-title">Added Nodes ({diff.added_nodes.length})</div>
                      <div className="rm-diff-chips">
                        {diff.added_nodes.slice(0, 12).map((n) => (
                          <span key={n.id} className="badge badge-emerald">
                            + {n.qualified_name}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                  {diff.removed_nodes.length > 0 && (
                    <div>
                      <div className="ctx-title">Removed Nodes ({diff.removed_nodes.length})</div>
                      <div className="rm-diff-chips">
                        {diff.removed_nodes.slice(0, 12).map((n) => (
                          <span key={n.id} className="badge badge-rose">
                            - {n.qualified_name}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                  {diff.modified_nodes.length > 0 && (
                    <div>
                      <div className="ctx-title">Modified Nodes ({diff.modified_nodes.length})</div>
                      <div className="rm-diff-chips">
                        {diff.modified_nodes.slice(0, 12).map((n) => (
                          <span key={n.id} className="badge badge-amber">
                            ~ {n.qualified_name}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}
