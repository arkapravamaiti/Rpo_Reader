import type { Edge, Node } from "@xyflow/react";
import type { GraphEdge, GraphNode } from "../types/repomind";

function sanitizeMermaidId(raw: string): string {
  return `n_${raw.replace(/[^a-zA-Z0-9_]/g, "_")}`;
}

function escapeMermaidLabel(raw: string): string {
  return raw.replace(/"/g, "'").replace(/[\r\n]+/g, " ").replace(/[\[\]{}|<>]/g, " ");
}

export function buildMermaidDiagram(nodes: GraphNode[], edges: GraphEdge[]): string {
  const lines: string[] = ["flowchart LR"];
  const validIds = new Set(nodes.map((n) => n.id));
  for (const n of nodes) {
    const mid = sanitizeMermaidId(n.id);
    const label = escapeMermaidLabel(n.file_path ? n.file_path.split("/").pop() ?? n.name : n.name);
    if (n.node_kind === "external") {
      lines.push(`  ${mid}(["${label}"])`);
    } else if (n.symbol_type === "CLASS") {
      lines.push(`  ${mid}[["${label}"]]`);
    } else {
      lines.push(`  ${mid}["${label}"]`);
    }
  }
  for (const e of edges) {
    if (!validIds.has(e.source_id) || !validIds.has(e.target_id)) continue;
    const src = sanitizeMermaidId(e.source_id);
    const dst = sanitizeMermaidId(e.target_id);
    const rel = e.resolution === "RESOLVED" ? e.relationship : `${e.relationship} (unresolved)`;
    const arrow = e.resolution === "RESOLVED" ? "-->" : "-.->";
    lines.push(`  ${src} ${arrow}|"${escapeMermaidLabel(rel)}"| ${dst}`);
  }
  return lines.join("\n");
}

export function buildGraphSummaryText(
  repositoryId: string,
  snapshotId: string | null,
  scope: string,
  nodes: GraphNode[],
  edges: GraphEdge[],
): string {
  const relCounts: Record<string, number> = {};
  let unresolved = 0;
  for (const e of edges) {
    relCounts[e.relationship] = (relCounts[e.relationship] ?? 0) + 1;
    if (e.resolution !== "RESOLVED") unresolved += 1;
  }
  const breakdown = Object.entries(relCounts)
    .map(([k, v]) => `  - ${k}: ${v}`)
    .join("\n");
  return [
    `RepoMind Graph Summary`,
    `Repository: ${repositoryId}`,
    `Snapshot: ${snapshotId ?? "unknown"}`,
    `Scope: ${scope}`,
    `Visible Nodes: ${nodes.length}`,
    `Visible Edges: ${edges.length} (unresolved: ${unresolved})`,
    breakdown ? `Relationships:\n${breakdown}` : "Relationships: none",
  ].join("\n");
}

export function buildGraphJsonExport(
  repositoryId: string,
  snapshotId: string | null,
  scope: string,
  nodes: GraphNode[],
  edges: GraphEdge[],
): string {
  return JSON.stringify(
    {
      repository_id: repositoryId,
      snapshot_id: snapshotId,
      scope,
      exported_at: new Date().toISOString(),
      node_count: nodes.length,
      edge_count: edges.length,
      nodes,
      edges,
    },
    null,
    2,
  );
}

const NODE_COLORS_DARK: Record<string, { fill: string; stroke: string }> = {
  module: { fill: "#1a2234", stroke: "#5797f7" },
  CLASS: { fill: "#152622", stroke: "#35c98b" },
  FUNCTION: { fill: "#282217", stroke: "#f5b942" },
  ASYNC_FUNCTION: { fill: "#282217", stroke: "#f5b942" },
  METHOD: { fill: "#182330", stroke: "#45b8e8" },
  ASYNC_METHOD: { fill: "#182330", stroke: "#45b8e8" },
  external: { fill: "#1a1f29", stroke: "#737f91" },
  test: { fill: "#152622", stroke: "#35c98b" },
};

const NODE_COLORS_LIGHT: Record<string, { fill: string; stroke: string }> = {
  module: { fill: "#eff6ff", stroke: "#2563eb" },
  CLASS: { fill: "#ecfdf5", stroke: "#168b61" },
  FUNCTION: { fill: "#fffbeb", stroke: "#b7791f" },
  ASYNC_FUNCTION: { fill: "#fffbeb", stroke: "#b7791f" },
  METHOD: { fill: "#ecfeff", stroke: "#168ebb" },
  ASYNC_METHOD: { fill: "#ecfeff", stroke: "#168ebb" },
  external: { fill: "#f1f5f9", stroke: "#64748b" },
  test: { fill: "#ecfdf5", stroke: "#168b61" },
};

function escapeXml(raw: string): string {
  return raw
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function nodePalette(node: GraphNode | undefined, darkBg: boolean) {
  const table = darkBg ? NODE_COLORS_DARK : NODE_COLORS_LIGHT;
  if (!node) return table.module;
  if (node.node_kind === "external") return table.external;
  if (node.is_test) return table.test;
  if (node.symbol_type && table[node.symbol_type]) return table[node.symbol_type];
  return table.module;
}

export function buildSvgExport(
  flowNodes: Node[],
  flowEdges: Edge[],
  darkBg: boolean,
): string {
  const CARD_W = 226;
  const CARD_H = 68;
  const PAD = 40;

  if (flowNodes.length === 0) {
    return `<svg xmlns="http://www.w3.org/2000/svg" width="400" height="120"><rect width="100%" height="100%" fill="${darkBg ? "#0b0d12" : "#f6f8fc"}"/></svg>`;
  }

  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  const posMap = new Map<string, { x: number; y: number; data: Record<string, unknown> }>();

  for (const n of flowNodes) {
    const x = n.position.x;
    const y = n.position.y;
    minX = Math.min(minX, x);
    minY = Math.min(minY, y);
    maxX = Math.max(maxX, x + CARD_W);
    maxY = Math.max(maxY, y + CARD_H);
    posMap.set(n.id, { x, y, data: (n.data ?? {}) as Record<string, unknown> });
  }

  const width = Math.ceil(maxX - minX + PAD * 2);
  const height = Math.ceil(maxY - minY + PAD * 2);
  const bg = darkBg ? "#0b0d12" : "#f6f8fc";
  const textPrimary = darkBg ? "#f1f5f9" : "#172033";
  const textMuted = darkBg ? "#94a3b8" : "#5f6b7d";
  const edgeColor = darkBg ? "#5b6a82" : "#64748b";

  const out: string[] = [
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">`,
    `<defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="${edgeColor}"/></marker></defs>`,
    `<rect width="${width}" height="${height}" fill="${bg}" />`,
  ];

  for (const e of flowEdges) {
    const src = posMap.get(e.source);
    const dst = posMap.get(e.target);
    if (!src || !dst) continue;
    const x1 = src.x - minX + PAD + CARD_W;
    const y1 = src.y - minY + PAD + CARD_H / 2;
    const x2 = dst.x - minX + PAD;
    const y2 = dst.y - minY + PAD + CARD_H / 2;
    const mx = (x1 + x2) / 2;
    const dashed = e.style?.strokeDasharray ? ' stroke-dasharray="5 4"' : "";
    out.push(
      `<path d="M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}" fill="none" stroke="${edgeColor}" stroke-width="1.5"${dashed} marker-end="url(#arr)" />`,
    );
  }

  for (const n of flowNodes) {
    const x = n.position.x - minX + PAD;
    const y = n.position.y - minY + PAD;
    const rawNode = n.data?.node as GraphNode | undefined;
    const pal = nodePalette(rawNode, darkBg);
    const title = String(n.data?.label ?? n.id).slice(0, 26);
    const sub = String(n.data?.subtitle ?? "").slice(0, 32);
    out.push(
      `<rect x="${x}" y="${y}" width="${CARD_W}" height="${CARD_H}" rx="10" fill="${pal.fill}" stroke="${pal.stroke}" stroke-width="1.6" />`,
      `<text x="${x + 12}" y="${y + 28}" fill="${textPrimary}" font-family="JetBrains Mono, monospace" font-size="12" font-weight="600">${escapeXml(title)}</text>`,
      `<text x="${x + 12}" y="${y + 48}" fill="${textMuted}" font-family="JetBrains Mono, monospace" font-size="10">${escapeXml(sub)}</text>`,
    );
  }

  out.push("</svg>");
  return out.join("\n");
}

export async function exportPngFromSvg(svgString: string, filename: string): Promise<void> {
  const blob = new Blob([svgString], { type: "image/svg+xml;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  try {
    const img = new Image();
    await new Promise<void>((resolve, reject) => {
      img.onload = () => resolve();
      img.onerror = () => reject(new Error("Failed to render SVG into image for PNG export."));
      img.src = url;
    });
    const scale = 2;
    const canvas = document.createElement("canvas");
    canvas.width = Math.min(4096, Math.max(400, img.width * scale));
    canvas.height = Math.min(4096, Math.max(240, img.height * scale));
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("Canvas 2D context unavailable.");
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    const pngUrl = canvas.toDataURL("image/png");
    triggerDownload(pngUrl, filename);
  } finally {
    URL.revokeObjectURL(url);
  }
}

export function triggerTextDownload(content: string, filename: string, mime: string): void {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  triggerDownload(url, filename);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function triggerDownload(url: string, filename: string): void {
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
}
