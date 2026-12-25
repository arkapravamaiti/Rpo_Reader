import { useState } from "react";
import { Check, Copy, Download } from "lucide-react";
import type { Edge, Node } from "@xyflow/react";
import type { GraphEdge, GraphNode } from "../../types/repomind";
import {
  buildGraphJsonExport,
  buildGraphSummaryText,
  buildMermaidDiagram,
  buildSvgExport,
  exportPngFromSvg,
  triggerTextDownload,
} from "../../utils/graphExport";
import { Button } from "../ui/Button";
import { Modal } from "../ui/Modal";

interface ExportGraphModalProps {
  open: boolean;
  onClose: () => void;
  repositoryId: string;
  snapshotId: string | null;
  scopeLabel: string;
  nodes: GraphNode[];
  edges: GraphEdge[];
  flowNodes: Node[];
  flowEdges: Edge[];
  defaultDark: boolean;
}

export function ExportGraphModal({
  open,
  onClose,
  repositoryId,
  snapshotId,
  scopeLabel,
  nodes,
  edges,
  flowNodes,
  flowEdges,
  defaultDark,
}: ExportGraphModalProps) {
  const [darkBg, setDarkBg] = useState(defaultDark);
  const [busy, setBusy] = useState<string | null>(null);
  const [copied, setCopied] = useState<"mermaid" | "summary" | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const safeSlug = repositoryId.replace(/[^a-zA-Z0-9_-]/g, "_");

  const handleSvg = () => {
    setErr(null);
    const svg = buildSvgExport(flowNodes, flowEdges, darkBg);
    triggerTextDownload(svg, `${safeSlug}-${scopeLabel}.svg`, "image/svg+xml;charset=utf-8");
  };

  const handlePng = async () => {
    setBusy("png");
    setErr(null);
    try {
      const svg = buildSvgExport(flowNodes, flowEdges, darkBg);
      await exportPngFromSvg(svg, `${safeSlug}-${scopeLabel}.png`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const handleJson = () => {
    setErr(null);
    const json = buildGraphJsonExport(repositoryId, snapshotId, scopeLabel, nodes, edges);
    triggerTextDownload(json, `${safeSlug}-${scopeLabel}.json`, "application/json;charset=utf-8");
  };

  const handleCopyMermaid = async () => {
    try {
      await navigator.clipboard.writeText(buildMermaidDiagram(nodes, edges));
      setCopied("mermaid");
      setTimeout(() => setCopied(null), 1800);
    } catch {
      setErr("Clipboard write failed.");
    }
  };

  const handleCopySummary = async () => {
    try {
      await navigator.clipboard.writeText(
        buildGraphSummaryText(repositoryId, snapshotId, scopeLabel, nodes, edges),
      );
      setCopied("summary");
      setTimeout(() => setCopied(null), 1800);
    } catch {
      setErr("Clipboard write failed.");
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Export Graph"
      subtitle={`Exporting ${nodes.length} visible nodes and ${edges.length} visible edges (${scopeLabel}).`}
      maxWidth={540}
    >
      <div className="rm-export-body">
        <div className="rm-kv-row">
          <span>Image background theme (PNG / SVG)</span>
          <div className="rm-segmented">
            <button
              type="button"
              className={`rm-seg-btn ${darkBg ? "active" : ""}`}
              onClick={() => setDarkBg(true)}
            >
              Dark
            </button>
            <button
              type="button"
              className={`rm-seg-btn ${!darkBg ? "active" : ""}`}
              onClick={() => setDarkBg(false)}
            >
              Light
            </button>
          </div>
        </div>

        {err && <div className="rm-inline-error">{err}</div>}

        <div className="rm-export-grid">
          <Button variant="secondary" icon={<Download size={14} />} loading={busy === "png"} onClick={handlePng}>
            Download PNG
          </Button>
          <Button variant="secondary" icon={<Download size={14} />} onClick={handleSvg}>
            Download SVG
          </Button>
          <Button variant="secondary" icon={<Download size={14} />} onClick={handleJson}>
            Download JSON
          </Button>
          <Button
            variant="secondary"
            icon={copied === "mermaid" ? <Check size={14} /> : <Copy size={14} />}
            onClick={handleCopyMermaid}
          >
            {copied === "mermaid" ? "Copied Mermaid" : "Copy Mermaid"}
          </Button>
          <Button
            variant="secondary"
            icon={copied === "summary" ? <Check size={14} /> : <Copy size={14} />}
            onClick={handleCopySummary}
          >
            {copied === "summary" ? "Copied Summary" : "Copy Summary"}
          </Button>
        </div>

        <pre className="ctx-json rm-export-preview">
          {buildMermaidDiagram(nodes.slice(0, 20), edges.slice(0, 30))}
        </pre>
      </div>
    </Modal>
  );
}
