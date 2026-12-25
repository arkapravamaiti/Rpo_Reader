import { useEffect, useMemo, useRef, useState } from "react";
import ELK from "elkjs/lib/elk.bundled.js";
import {
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
  type ReactFlowInstance,
} from "@xyflow/react";
import { Download, Maximize2, Minimize2, ZoomIn, ZoomOut } from "lucide-react";
import { GROUP_DEFS, type DiagramItem, type DiagramSceneData, type GroupId } from "../../utils/diagramModel";
import { buildSvgExport, exportPngFromSvg, triggerTextDownload } from "../../utils/graphExport";

interface Diagram2DCanvasProps {
  scene: DiagramSceneData;
  selectedId: string | null;
  onSelectItem: (item: DiagramItem) => void;
  onSelectGroup?: (groupId: GroupId) => void;
}

const elk = new ELK();

function ZoneNode({ data }: NodeProps) {
  const d = data as { title: string; fill: string; border: string; accent: string };
  return (
    <div
      className="dg-zone-box"
      style={{
        background: d.fill,
        borderColor: d.border,
      }}
    >
      <span className="dg-zone-label" style={{ color: d.accent }}>
        {d.title}
      </span>
    </div>
  );
}

function CardNode({ data }: NodeProps) {
  const d = data as {
    item: DiagramItem;
    accent: string;
    selected: boolean;
    dimmed: boolean;
  };
  const isActor = d.item.kind === "actor";
  const isMore = d.item.kind === "more";

  return (
    <div
      className={`dg-node ${isActor ? "is-actor" : ""} ${isMore ? "is-more" : ""} ${d.selected ? "is-selected" : ""}`}
      style={{
        borderColor: d.selected ? "var(--accent)" : d.accent,
        opacity: d.dimmed ? 0.15 : 1,
      }}
    >
      <Handle type="target" position={Position.Top} className="dg-handle" />
      <div className="dg-node-title">{d.item.label}</div>
      <div className="dg-node-sub mono">{d.item.subtitle}</div>
      <Handle type="source" position={Position.Bottom} className="dg-handle" />
    </div>
  );
}

const NODE_TYPES = { zoneNode: ZoneNode, cardNode: CardNode };

export function Diagram2DCanvas({ scene, selectedId, onSelectItem, onSelectGroup }: Diagram2DCanvasProps) {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const rfRef = useRef<ReactFlowInstance | null>(null);
  const [flowNodes, setFlowNodes] = useState<Node[]>([]);
  const [flowEdges, setFlowEdges] = useState<Edge[]>([]);
  const [zoomPct, setZoomPct] = useState(100);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [layoutError, setLayoutError] = useState<string | null>(null);

  // Connected set for 15% fade on selection
  const connectedIds = useMemo(() => {
    if (!selectedId) return null;
    const set = new Set<string>([selectedId]);
    for (const l of scene.links) {
      if (l.sourceId === selectedId || l.targetId === selectedId) {
        set.add(l.sourceId);
        set.add(l.targetId);
      }
    }
    return set;
  }, [selectedId, scene.links]);

  useEffect(() => {
    if (scene.items.length === 0) {
      setFlowNodes([]);
      setFlowEdges([]);
      return;
    }

    let cancelled = false;
    setLayoutError(null);

    const elkGraph = {
      id: "root",
      layoutOptions: {
        "elk.algorithm": "layered",
        "elk.direction": "DOWN",
        "elk.aspectRatio": "1.9",
        "elk.spacing.nodeNode": "52",
        "elk.layered.spacing.nodeNodeBetweenLayers": "72",
        "elk.layered.spacing.edgeEdgeBetweenLayers": "22",
        "elk.padding": "[top=24,left=28,bottom=28,right=28]",
      },
      children: scene.groups.map((g) => ({
        id: `zone:${g.id}`,
        layoutOptions: {
          "elk.algorithm": "layered",
          "elk.direction": "DOWN",
          "elk.aspectRatio": "1.8",
          "elk.spacing.nodeNode": "34",
          "elk.layered.spacing.nodeNodeBetweenLayers": "48",
          "elk.padding": "[top=48,left=24,bottom=24,right=24]",
        },
        children: scene.items
          .filter((it) => it.groupId === g.id)
          .map((it) => ({
            id: it.id,
            width: it.kind === "actor" ? 130 : 184,
            height: it.kind === "actor" ? 130 : 68,
          })),
      })),
      edges: scene.links
        .filter((l) => scene.items.some((i) => i.id === l.sourceId) && scene.items.some((i) => i.id === l.targetId))
        .map((l) => ({
          id: l.id,
          sources: [l.sourceId],
          targets: [l.targetId],
        })),
    };

    elk
      .layout(elkGraph)
      .then((layout) => {
        if (cancelled) return;
        const nodes: Node[] = [];
        for (const zNode of layout.children ?? []) {
          const gid = zNode.id.replace("zone:", "") as GroupId;
          const g = GROUP_DEFS[gid];
          nodes.push({
            id: zNode.id,
            type: "zoneNode",
            position: { x: zNode.x ?? 0, y: zNode.y ?? 0 },
            style: { width: zNode.width ?? 240, height: zNode.height ?? 160, zIndex: 0 },
            draggable: false,
            selectable: true,
            data: { title: g.title, fill: g.fill, border: g.border, accent: g.accent, groupId: gid },
          });

          for (const child of zNode.children ?? []) {
            const item = scene.items.find((i) => i.id === child.id);
            if (!item) continue;
            nodes.push({
              id: item.id,
              type: "cardNode",
              parentId: zNode.id,
              extent: "parent",
              position: { x: child.x ?? 0, y: child.y ?? 0 },
              style: { width: child.width ?? 178, height: child.height ?? 70, zIndex: 2 },
              data: {
                item,
                accent: g.border,
                selected: item.id === selectedId,
                dimmed: Boolean(connectedIds && !connectedIds.has(item.id)),
              },
            });
          }
        }

        const edges: Edge[] = scene.links.map((l, idx) => {
          const isActive = !selectedId || l.sourceId === selectedId || l.targetId === selectedId;
          const srcItem = scene.items.find((i) => i.id === l.sourceId);
          const targetItem = scene.items.find((i) => i.id === l.targetId);
          const crossGroup = Boolean(srcItem && targetItem && srcItem.groupId !== targetItem.groupId);
          const showLabel = Boolean(selectedId ? isActive : crossGroup || idx < 6);
          const stroke = isActive
            ? (targetItem ? GROUP_DEFS[targetItem.groupId].accent : "var(--accent)")
            : "var(--border-strong)";
          return {
            id: l.id,
            source: l.sourceId,
            target: l.targetId,
            type: "smoothstep",
            pathOptions: { borderRadius: 12 },
            label: showLabel ? l.label : undefined,
            style: {
              stroke,
              strokeWidth: isActive && selectedId ? 2.2 : 1.5,
              strokeDasharray: l.dashed ? "5 4" : undefined,
              opacity: isActive ? 0.92 : 0.15,
            },
            labelBgStyle: { fill: "var(--bg-white)", fillOpacity: 0.96 },
            labelBgPadding: [6, 3] as [number, number],
            labelBgBorderRadius: 6,
            labelStyle: { fontSize: 10.5, fontFamily: "var(--font-mono)", fill: "var(--ink-body)", fontWeight: 500 },
            markerEnd: { type: MarkerType.ArrowClosed, color: stroke, width: 14, height: 14 },
          };
        });

        setFlowNodes(nodes);
        setFlowEdges(edges);
        window.setTimeout(() => {
          rfRef.current?.fitView({ padding: 0.08, maxZoom: 1.0, duration: 220 });
        }, 60);
      })
      .catch((err) => {
        if (!cancelled) setLayoutError(err instanceof Error ? err.message : String(err));
      });

    return () => {
      cancelled = true;
    };
  }, [scene, selectedId, connectedIds]);

  const handleToggleFullscreen = () => {
    const el = wrapRef.current;
    if (!el) return;
    if (document.fullscreenElement) {
      void document.exitFullscreen();
      setIsFullscreen(false);
    } else {
      void el.requestFullscreen?.();
      setIsFullscreen(true);
    }
  };

  const handleExportPng = async () => {
    const svg = buildSvgExport(flowNodes, flowEdges, false);
    try {
      await exportPngFromSvg(svg, `repomind-diagram-L${scene.level}.png`);
    } catch {
      triggerTextDownload(svg, `repomind-diagram-L${scene.level}.svg`, "image/svg+xml");
    }
  };

  if (scene.items.length === 0) {
    return (
      <div className="dg-empty">
        <p>No diagram components yet. Click <strong>Refresh</strong> to scan this repository.</p>
      </div>
    );
  }

  return (
    <div ref={wrapRef} className="dg-2d-wrap">
      {layoutError && <div className="dg-error">Layout error: {layoutError}</div>}

      {/* Top-right floating glass zoom & export bar (matches Screenshot 1!) */}
      <div className="dg-controls" role="toolbar" aria-label="2D diagram controls">
        <button
          type="button"
          className="dg-ctrl-btn"
          onClick={() => rfRef.current?.zoomOut({ duration: 180 })}
          title="Zoom out"
          aria-label="Zoom out"
        >
          <ZoomOut size={14} />
        </button>
        <span className="dg-zoom-readout mono">{zoomPct}%</span>
        <button
          type="button"
          className="dg-ctrl-btn"
          onClick={() => rfRef.current?.zoomIn({ duration: 180 })}
          title="Zoom in"
          aria-label="Zoom in"
        >
          <ZoomIn size={14} />
        </button>
        <button
          type="button"
          className="dg-ctrl-pill"
          onClick={() => rfRef.current?.fitView({ padding: 0.14, duration: 220 })}
          title="Fit diagram"
        >
          Fit
        </button>
        <button
          type="button"
          className="dg-ctrl-btn"
          onClick={handleToggleFullscreen}
          title={isFullscreen ? "Exit fullscreen" : "Fullscreen"}
          aria-label={isFullscreen ? "Exit fullscreen" : "Fullscreen"}
        >
          {isFullscreen ? <Minimize2 size={14} /> : <Maximize2 size={14} />}
        </button>
        <button
          type="button"
          className="dg-ctrl-btn"
          onClick={() => void handleExportPng()}
          title="Export PNG"
          aria-label="Export PNG"
        >
          <Download size={14} />
        </button>
      </div>

      <ReactFlow
        nodes={flowNodes}
        edges={flowEdges}
        nodeTypes={NODE_TYPES}
        onInit={(inst) => {
          rfRef.current = inst;
          inst.fitView({ padding: 0.14, duration: 0 });
        }}
        onMoveEnd={(_e, vp) => setZoomPct(Math.round(vp.zoom * 100))}
        fitView
        fitViewOptions={{ padding: 0.14 }}
        minZoom={0.2}
        maxZoom={2.2}
        nodesDraggable={false}
        proOptions={{ hideAttribution: true }}
        onNodeClick={(_e, node) => {
          if (node.type === "zoneNode") {
            const gid = node.data?.groupId as GroupId | undefined;
            if (gid) onSelectGroup?.(gid);
            return;
          }
          const item = node.data?.item as DiagramItem | undefined;
          if (item) onSelectItem(item);
        }}
        style={{ width: "100%", height: "100%", background: "var(--bg-panel)" }}
      />
    </div>
  );
}
