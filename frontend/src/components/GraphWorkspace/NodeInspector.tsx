import { useState } from "react";
import {
  Activity,
  Bot,
  Check,
  Code2,
  Copy,
  GitFork,
  Info,
  X,
} from "lucide-react";
import type {
  GraphEdge,
  GraphNode,
  ModuleDetailsResponse,
  SourceSnippetResponse,
  SymbolDetailsResponse,
} from "../../types/repomind";
import { Button } from "../ui/Button";

type InspectorTab = "overview" | "dependencies" | "source" | "ai";

interface NodeInspectorProps {
  selectedNode: GraphNode | null;
  selectedEdge: GraphEdge | null;
  snapshotId: string | null;
  nodeMap: Map<string, GraphNode>;
  allEdges: GraphEdge[];
  moduleDetails: ModuleDetailsResponse | null;
  symbolDetails: SymbolDetailsResponse | null;
  sourceSnippet: SourceSnippetResponse | null;
  onSelectNode: (node: GraphNode) => void;
  onClearEdge: () => void;
  onOpenCodeExplorer: (filePath: string, line: number) => void;
  onAskAiAboutNode: (question: string) => void;
  onOpenImpactForNode: (node: GraphNode) => void;
}

export function NodeInspector({
  selectedNode,
  selectedEdge,
  snapshotId,
  nodeMap,
  allEdges,
  moduleDetails,
  symbolDetails,
  sourceSnippet,
  onSelectNode,
  onClearEdge,
  onOpenCodeExplorer,
  onAskAiAboutNode,
  onOpenImpactForNode,
}: NodeInspectorProps) {
  const [tab, setTab] = useState<InspectorTab>("overview");
  const [copiedPath, setCopiedPath] = useState(false);

  const handleCopyPath = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedPath(true);
      setTimeout(() => setCopiedPath(false), 1500);
    } catch {
      // Ignore clipboard failure
    }
  };

  if (selectedEdge) {
    const src = nodeMap.get(selectedEdge.source_id);
    const dst = nodeMap.get(selectedEdge.target_id);
    return (
      <div className="rm-inspector">
        <div className="rm-inspector-head">
          <div>
            <div className="rm-inspector-eyebrow">Relationship Evidence</div>
            <h2 className="rm-inspector-title">{selectedEdge.relationship}</h2>
          </div>
          <Button variant="ghost" size="icon" onClick={onClearEdge} aria-label="Close edge inspector" title="Close">
            <X size={15} />
          </Button>
        </div>

        <div className="rm-inspector-body">
          <div className="rm-kv-list">
            <div className="rm-kv-row">
              <span>Source</span>
              <strong className="mono">{src?.name ?? selectedEdge.source_id}</strong>
            </div>
            <div className="rm-kv-row">
              <span>Target</span>
              <strong className="mono">{dst?.name ?? selectedEdge.target_id}</strong>
            </div>
            <div className="rm-kv-row">
              <span>Resolution</span>
              <span className={`badge ${selectedEdge.resolution === "RESOLVED" ? "badge-emerald" : "badge-amber"}`}>
                {selectedEdge.resolution}
              </span>
            </div>
            <div className="rm-kv-row">
              <span>Extraction Category</span>
              <span className="mono">{selectedEdge.resolution_category ?? "unknown"}</span>
            </div>
            <div className="rm-kv-row">
              <span>Confidence</span>
              <span className="mono">{(selectedEdge.confidence * 100).toFixed(0)}%</span>
            </div>
            <div className="rm-kv-row">
              <span>Source File</span>
              <span className="mono">{selectedEdge.evidence_file_path ?? "—"}</span>
            </div>
            <div className="rm-kv-row">
              <span>Evidence Line</span>
              <span className="mono">{selectedEdge.evidence_line ?? "—"}</span>
            </div>
            {selectedEdge.expression && (
              <div className="rm-kv-row">
                <span>Expression</span>
                <span className="mono">{selectedEdge.expression}</span>
              </div>
            )}
          </div>

          {selectedEdge.evidence_file_path && (
            <Button
              variant="secondary"
              size="sm"
              icon={<Code2 size={13} />}
              onClick={() =>
                onOpenCodeExplorer(
                  selectedEdge.evidence_file_path!,
                  selectedEdge.evidence_line ?? 1,
                )
              }
            >
              Open Source Evidence
            </Button>
          )}
        </div>
      </div>
    );
  }

  if (!selectedNode) {
    return (
      <div className="rm-inspector">
        <div className="canvas-empty">
          <Info size={20} className="icon-muted" aria-hidden="true" />
          <h3>Node Inspector</h3>
          <p>Select a component or relationship edge to inspect its architecture, dependencies, and evidence.</p>
        </div>
      </div>
    );
  }

  const incoming = allEdges.filter((e) => e.target_id === selectedNode.id);
  const outgoing = allEdges.filter((e) => e.source_id === selectedNode.id);
  const lineRange =
    selectedNode.start_line != null
      ? `L${selectedNode.start_line}${selectedNode.end_line ? `–${selectedNode.end_line}` : ""}`
      : "—";

  const previewSource =
    symbolDetails?.symbol.id === selectedNode.id
      ? symbolDetails.source
      : sourceSnippet && selectedNode.file_path && sourceSnippet.file_path === selectedNode.file_path
        ? sourceSnippet.content.split("\n").slice(0, 35).join("\n")
        : null;

  return (
    <div className="rm-inspector">
      <div className="rm-inspector-head">
        <div className="rm-min-w-0">
          <div className="rm-inspector-eyebrow">
            {selectedNode.symbol_type ?? selectedNode.node_kind}
          </div>
          <h2 className="rm-inspector-title" title={selectedNode.qualified_name}>
            {selectedNode.name}
          </h2>
        </div>
      </div>

      <div className="drawer-tabs" role="tablist" aria-label="Node inspector tabs">
        {(
          [
            ["overview", "Overview"],
            ["dependencies", "Deps"],
            ["source", "Source"],
            ["ai", "AI"],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            className={`drawer-tab ${tab === id ? "active" : ""}`}
            onClick={() => setTab(id)}
          >
            {label}
          </button>
        ))}
      </div>

      <div className="rm-inspector-body">
        {tab === "overview" && (
          <>
            <div className="rm-kv-list">
              <div className="rm-kv-row">
                <span>Qualified Name</span>
                <span className="mono rm-truncate">{selectedNode.qualified_name}</span>
              </div>
              <div className="rm-kv-row">
                <span>Type</span>
                <span className="badge badge-cobalt">
                  {selectedNode.symbol_type ?? selectedNode.node_kind}
                </span>
              </div>
              <div className="rm-kv-row">
                <span>File Path</span>
                <span className="mono rm-truncate">{selectedNode.file_path ?? "external"}</span>
              </div>
              <div className="rm-kv-row">
                <span>Lines</span>
                <span className="mono">{lineRange}</span>
              </div>
              <div className="rm-kv-row">
                <span>Snapshot</span>
                <span className="mono">{snapshotId ?? "—"}</span>
              </div>
              <div className="rm-kv-row">
                <span>Incoming / Outgoing</span>
                <strong>{incoming.length}← · {outgoing.length}→</strong>
              </div>
            </div>

            <div className="rm-inspector-actions">
              {selectedNode.file_path && (
                <Button
                  variant="secondary"
                  size="sm"
                  icon={copiedPath ? <Check size={13} /> : <Copy size={13} />}
                  onClick={() => handleCopyPath(selectedNode.file_path!)}
                >
                  {copiedPath ? "Copied" : "Copy Path"}
                </Button>
              )}
              <Button
                variant="secondary"
                size="sm"
                icon={<Activity size={13} />}
                onClick={() => onOpenImpactForNode(selectedNode)}
              >
                Impact 1–N
              </Button>
            </div>
          </>
        )}

        {tab === "dependencies" && (
          <div className="rm-insp-deps">
            <div>
              <div className="ctx-title">Incoming ({incoming.length})</div>
              {incoming.length === 0 ? (
                <p className="subtle-text">No incoming edges in current scope.</p>
              ) : (
                incoming.slice(0, 20).map((e) => {
                  const n = nodeMap.get(e.source_id);
                  return (
                    <button
                      key={e.id}
                      type="button"
                      className="ctx-row rm-full-width rm-mb-1"
                      onClick={() => n && onSelectNode(n)}
                    >
                      <span className="ctx-qname">← {n?.name ?? e.source_id}</span>
                      <span className="ctx-meta">{e.relationship}{e.evidence_line ? `:${e.evidence_line}` : ""}</span>
                    </button>
                  );
                })
              )}
            </div>
            <div>
              <div className="ctx-title">Outgoing ({outgoing.length})</div>
              {outgoing.length === 0 ? (
                <p className="subtle-text">No outgoing edges in current scope.</p>
              ) : (
                outgoing.slice(0, 20).map((e) => {
                  const n = nodeMap.get(e.target_id);
                  return (
                    <button
                      key={e.id}
                      type="button"
                      className="ctx-row rm-full-width rm-mb-1"
                      onClick={() => n && onSelectNode(n)}
                    >
                      <span className="ctx-qname">→ {n?.name ?? e.target_id}</span>
                      <span className="ctx-meta">{e.relationship}{e.evidence_line ? `:${e.evidence_line}` : ""}</span>
                    </button>
                  );
                })
              )}
            </div>
            {moduleDetails && selectedNode.id === moduleDetails.module.id && moduleDetails.symbols.length > 0 && (
              <div>
                <div className="ctx-title">Symbols in Module ({moduleDetails.symbols.length})</div>
                {moduleDetails.symbols.slice(0, 20).map((s) => (
                  <div key={s.id} className="rm-kv-row">
                    <span className="mono rm-truncate">{s.name}</span>
                    <span className="ctx-meta">{s.caller_count}← {s.callee_count}→</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {tab === "source" && (
          <div className="rm-insp-source">
            {selectedNode.file_path && (
              <div className="rm-inspector-actions">
                <Button
                  variant="secondary"
                  size="sm"
                  icon={<Code2 size={13} />}
                  onClick={() =>
                    onOpenCodeExplorer(
                      selectedNode.file_path!,
                      selectedNode.start_line ?? 1,
                    )
                  }
                >
                  Open in Code Explorer
                </Button>
              </div>
            )}
            {previewSource ? (
              <pre className="ctx-code rm-source-box">{previewSource}</pre>
            ) : (
              <p className="subtle-text">
                {selectedNode.file_path
                  ? "Click 'Open in Code Explorer' to load the full source file."
                  : "External dependency — no local source file available."}
              </p>
            )}
          </div>
        )}

        {tab === "ai" && (
          <div className="rm-insp-ai">
            <p className="subtle-text">
              AI explanations are user-triggered and grounded strictly in retrieved graph evidence.
            </p>
            <Button
              variant="primary"
              size="sm"
              icon={<Bot size={14} />}
              onClick={() =>
                onAskAiAboutNode(
                  `Explain the responsibilities and role of ${selectedNode.qualified_name} in this repository.`,
                )
              }
            >
              Explain this component
            </Button>
            <Button
              variant="secondary"
              size="sm"
              icon={<GitFork size={14} />}
              onClick={() =>
                onAskAiAboutNode(
                  `Why does ${selectedNode.qualified_name} depend on its connected components and what calls it?`,
                )
              }
            >
              Explain dependencies
            </Button>
            <Button
              variant="secondary"
              size="sm"
              icon={<Activity size={14} />}
              onClick={() =>
                onAskAiAboutNode(
                  `What could break if I modify ${selectedNode.qualified_name}? Include related tests and evidence.`,
                )
              }
            >
              Assess change impact
            </Button>
          </div>
        )}
      </div>
    </div>
  );
}
