import { RefreshCw } from "lucide-react";
import type { ChangeEventRecord } from "../../types/repomind";

interface ChangeTimelineProps {
  events: ChangeEventRecord[];
  syncing: boolean;
  onSyncNow: () => void;
}

export function ChangeTimeline({ events, syncing, onSyncNow }: ChangeTimelineProps) {
  return (
    <div className="panel-stage">
      <div className="panel-toolbar">
        <div>
          <h3>Change Intelligence Timeline</h3>
          <p className="subtle-text">
            Observes Git &amp; filesystem edits outside RepoMind and atomically swaps graph snapshots.
          </p>
        </div>
        <button type="button" className="btn-primary" onClick={onSyncNow} disabled={syncing}>
          <RefreshCw size={14} className={syncing ? "spin" : ""} />
          <span>{syncing ? "Syncing..." : "Detect & sync changes"}</span>
        </button>
      </div>

      {events.length === 0 ? (
        <div className="canvas-empty">
          <h3>No incremental edits recorded yet</h3>
          <p>
            Modify files in the repository workspace and click <strong>Detect &amp; sync changes</strong> to see symbol-level diffs and updated snapshots.
          </p>
        </div>
      ) : (
        <div className="timeline-list">
          {events.map((ev) => (
            <div key={ev.id} className="timeline-item">
              <span className={`badge badge-${ev.change_type === "DELETED" ? "rose" : ev.change_type === "ADDED" ? "emerald" : "cobalt"}`}>
                {ev.change_type}
              </span>
              <div className="timeline-body">
                <div className="timeline-path">{ev.file_path}</div>
                <div className="timeline-summary">{ev.summary ?? "File updated"}</div>
              </div>
              <div className="timeline-meta">
                <span>{ev.snapshot_id ?? "-"}</span>
                <span>{new Date(ev.detected_at).toLocaleTimeString()}</span>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
