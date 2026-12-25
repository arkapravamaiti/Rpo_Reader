import { useCallback, useEffect, useMemo, useState } from "react";
import type { Edge, Node } from "@xyflow/react";
import {
  AlertTriangle,
  Crosshair,
  Download,
  Grid,
  Map as MapIcon,
  Maximize2,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  RotateCcw,
  Route,
  Search,
  Tag,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { repomindApi } from "../../services/api";
import type {
  CircularDependencyItem,
  GraphEdge,
  GraphLayoutMode,
  GraphNode,
  ModuleDetailsResponse,
  RelationshipType,
  SerializedGraph,
  SourceSnippetResponse,
  SymbolDetailsResponse,
  SymbolSummaryItem,
  TraversalDirection,
  TreeNode,
} from "../../types/repomind";
import { computeNeighborhoodByDepth } from "../../utils/graphLayout";
import { ArchitectureGraph } from "../ArchitectureGraph/ArchitectureGraph";
import { RepositoryTree } from "../RepositoryTree/RepositoryTree";
import { Button } from "../ui/Button";
import { Architecture3DCanvas } from "../ThreeScene/Architecture3DCanvas";
import { ExportGraphModal } from "./ExportGraphModal";
import { NodeInspector } from "./NodeInspector";

interface ArchitectureWorkspaceProps {
  repositoryId: string;
  repositoryName: string;
  archGraph: SerializedGraph | null;
  fullGraph: SerializedGraph | null;
  onLoadFullGraph: () => void;
  includeExternal: boolean;
  onToggleExternal: (next: boolean) => void;
  tree: TreeNode[];
  symbols: SymbolSummaryItem[];
  cycles: CircularDependencyItem[];
  selectedModuleId: string | null;
  moduleDetails: ModuleDetailsResponse | null;
  symbolDetails: SymbolDetailsResponse | null;
  sourceSnippet: SourceSnippetResponse | null;
  isDarkTheme: boolean;
  onSelectModule: (node: GraphNode) => void;
  onSelectSymbolId: (symbolId: string) => void;
  onOpenCodeExplorer: (filePath: string, line: number) => void;
  onAskAiAboutNode: (question: string) => void;
  onOpenImpactForNode: (node: GraphNode) => void;
}

const ALL_RELS: RelationshipType[] = ["IMPORTS", "CALLS", "INHERITS", "TESTS", "CONTAINS"];
const DEPTH_OPTIONS: (number | "ALL")[] = [0, 1, 2, 3, 4, "ALL"];
const LAYOUT_OPTIONS: { id: GraphLayoutMode; label: string }[] = [
  { id: "hierarchical", label: "Hierarchical" },
  { id: "force", label: "Force" },
  { id: "radial", label: "Radial" },
  { id: "circular", label: "Circular" },
];

export function ArchitectureWorkspace({
  repositoryId,
  repositoryName,
  archGraph,
  fullGraph,
  onLoadFullGraph,
  includeExternal,
  onToggleExternal,
  tree,
  symbols,
  cycles,
  selectedModuleId,
  moduleDetails,
  symbolDetails,
  sourceSnippet,
  isDarkTheme,
  onSelectModule,
  onSelectSymbolId,
  onOpenCodeExplorer,
  onAskAiAboutNode,
  onOpenImpactForNode,
}: ArchitectureWorkspaceProps) {
  const [scope, setScope] = useState<"architecture" | "full">("architecture");
  const [renderMode, setRenderMode] = useState<"2d" | "3d">("3d");
  const [layoutMode, setLayoutMode] = useState<GraphLayoutMode>("hierarchical");
  const [depth, setDepth] = useState<number | "ALL">("ALL");
  const [direction, setDirection] = useState<TraversalDirection>("both");
  const [activeRels, setActiveRels] = useState<RelationshipType[]>(["IMPORTS", "CALLS", "INHERITS", "TESTS"]);

  const [leftOpen, setLeftOpen] = useState(true);
  const [rightOpen, setRightOpen] = useState(true);
  const [showMinimap, setShowMinimap] = useState(true);
  const [showGrid, setShowGrid] = useState(true);
  const [showNodeLabels, setShowNodeLabels] = useState(true);
  const [showEdgeLabels, setShowEdgeLabels] = useState(true);
  const [focusMode, setFocusMode] = useState(false);

  const [searchInput, setSearchInput] = useState("");
  const [searchDebounced, setSearchDebounced] = useState("");
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(selectedModuleId);
  const [selectedEdge, setSelectedEdge] = useState<GraphEdge | null>(null);
  const [activeCycleIdx, setActiveCycleIdx] = useState<number | null>(null);

  // Path exploration state
  const [pathOpen, setPathOpen] = useState(false);
  const [pathStart, setPathStart] = useState("");
  const [pathTarget, setPathTarget] = useState("");
  const [pathLoading, setPathLoading] = useState(false);
  const [pathError, setPathError] = useState<string | null>(null);
  const [foundPaths, setFoundPaths] = useState<GraphNode[][] | null>(null);
  const [activePathIdx, setActivePathIdx] = useState(0);

  const [zoomPct, setZoomPct] = useState(100);
  const [resetSignal, setResetSignal] = useState(0);
  const [zoomSignal, setZoomSignal] = useState<{ action: "in" | "out" | "fit"; seq: number } | null>(null);
  const [exportOpen, setExportOpen] = useState(false);
  const [exportedFlow, setExportedFlow] = useState<{ nodes: Node[]; edges: Edge[] }>({
    nodes: [],
    edges: [],
  });

  // Sync external selectedModuleId when navigating from Dashboard/Overview
  useEffect(() => {
    if (selectedModuleId && scope === "architecture") {
      setSelectedNodeId(selectedModuleId);
    }
  }, [selectedModuleId, scope]);

  // Debounce graph search
  useEffect(() => {
    const timer = window.setTimeout(() => setSearchDebounced(searchInput.trim().toLowerCase()), 180);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  // Load full graph lazily only when user switches scope to Full
  useEffect(() => {
    if (scope === "full" && !fullGraph) {
      onLoadFullGraph();
    }
  }, [scope, fullGraph, onLoadFullGraph]);

  const rawGraph = scope === "full" && fullGraph ? fullGraph : archGraph;

  const allowedRelSet = useMemo(() => new Set(activeRels), [activeRels]);

  const { filteredGraph, depthByNodeId, countsByDepth } = useMemo(() => {
    if (!rawGraph) {
      return {
        filteredGraph: null as SerializedGraph | null,
        depthByNodeId: new Map<string, number>(),
        countsByDepth: {} as Record<number, number>,
      };
    }
    const effectiveRoot =
      selectedNodeId && rawGraph.nodes.some((n) => n.id === selectedNodeId)
        ? selectedNodeId
        : null;
    const bfs = computeNeighborhoodByDepth(
      rawGraph.nodes,
      rawGraph.edges,
      effectiveRoot,
      depth,
      direction,
      scope === "architecture" ? new Set<RelationshipType>(["IMPORTS"]) : allowedRelSet,
    );
    return {
      filteredGraph: {
        ...rawGraph,
        nodes: bfs.nodes,
        edges: bfs.edges,
      },
      depthByNodeId: bfs.depthByNodeId,
      countsByDepth: bfs.countsByDepth,
    };
  }, [rawGraph, selectedNodeId, depth, direction, scope, allowedRelSet]);

  const nodeMap = useMemo(() => {
    const map = new Map<string, GraphNode>();
    for (const n of rawGraph?.nodes ?? []) map.set(n.id, n);
    return map;
  }, [rawGraph]);

  const selectedNode = selectedNodeId ? (nodeMap.get(selectedNodeId) ?? null) : null;

  const searchMatchIds = useMemo(() => {
    if (!searchDebounced || !filteredGraph) return null;
    const hits = new Set<string>();
    for (const n of filteredGraph.nodes) {
      if (
        n.name.toLowerCase().includes(searchDebounced) ||
        n.qualified_name.toLowerCase().includes(searchDebounced) ||
        (n.file_path ?? "").toLowerCase().includes(searchDebounced)
      ) {
        hits.add(n.id);
      }
    }
    return hits;
  }, [searchDebounced, filteredGraph]);

  const cycleNodeIds = useMemo(() => {
    if (activeCycleIdx === null || !cycles[activeCycleIdx] || !filteredGraph) return null;
    const targetNames = new Set(cycles[activeCycleIdx].nodes);
    const ids = new Set<string>();
    for (const n of filteredGraph.nodes) {
      if (targetNames.has(n.qualified_name) || targetNames.has(n.name)) {
        ids.add(n.id);
      }
    }
    return ids.size > 0 ? ids : null;
  }, [activeCycleIdx, cycles, filteredGraph]);

  const { pathNodeIds, pathEdgeKeys } = useMemo(() => {
    const pNodes = new Set<string>();
    const pEdges = new Set<string>();
    const path = foundPaths?.[activePathIdx];
    if (path && path.length > 0) {
      for (const n of path) pNodes.add(n.id);
      for (let i = 0; i < path.length - 1; i += 1) {
        pEdges.add(`${path[i].id}->${path[i + 1].id}`);
      }
    }
    return {
      pathNodeIds: pNodes.size > 0 ? pNodes : null,
      pathEdgeKeys: pEdges.size > 0 ? pEdges : null,
    };
  }, [foundPaths, activePathIdx]);

  const handleFindPath = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!pathStart.trim() || !pathTarget.trim()) return;
    setPathLoading(true);
    setPathError(null);
    setFoundPaths(null);
    try {
      const res = await repomindApi.getExecutionPath(repositoryId, pathStart.trim(), pathTarget.trim(), 8);
      setFoundPaths(res.paths);
      setActivePathIdx(0);
      if (res.paths.length > 0 && scope !== "full") {
        setScope("full");
      }
    } catch (err) {
      setPathError(err instanceof Error ? err.message : String(err));
    } finally {
      setPathLoading(false);
    }
  };

  const handleToggleRel = (rel: RelationshipType) => {
    setActiveRels((prev) =>
      prev.includes(rel)
        ? prev.length > 1
          ? prev.filter((r) => r !== rel)
          : prev
        : [...prev, rel],
    );
  };

  const handleSelectNode = useCallback(
    (node: GraphNode) => {
      setSelectedEdge(null);
      setSelectedNodeId(node.id);
      if (node.node_kind === "module") {
        onSelectModule(node);
      } else if (node.node_kind === "symbol") {
        onSelectSymbolId(node.id);
      }
    },
    [onSelectModule, onSelectSymbolId],
  );

  const handleLayoutReady = useCallback((nodes: Node[], edges: Edge[]) => {
    setExportedFlow({ nodes, edges });
  }, []);

  const showLeftPanel = leftOpen && !focusMode;
  const showRightPanel = rightOpen && !focusMode;

  return (
    <div className="rm-gws">
      {/* 56px Graph Toolbar */}
      <div className="rm-gws-toolbar">
        <div className="rm-gws-tb-left">
          <Button
            variant="ghost"
            size="icon"
            onClick={() => setLeftOpen((p) => !p)}
            aria-label={leftOpen ? "Collapse explorer panel" : "Expand explorer panel"}
            title={leftOpen ? "Hide Explorer" : "Show Explorer"}
          >
            {leftOpen ? <PanelLeftClose size={15} /> : <PanelLeftOpen size={15} />}
          </Button>
          <span className="rm-gws-title">{repositoryName}</span>
          <span className="rm-gws-sep">/</span>
          <span className="rm-gws-sub">Architecture Graph</span>

          <div className="rm-segmented" role="tablist" aria-label="Graph scope">
            <button
              type="button"
              role="tab"
              aria-selected={scope === "architecture"}
              className={`rm-seg-btn ${scope === "architecture" ? "active" : ""}`}
              onClick={() => setScope("architecture")}
            >
              Modules
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={scope === "full"}
              className={`rm-seg-btn ${scope === "full" ? "active" : ""}`}
              onClick={() => setScope("full")}
            >
              Full Graph
            </button>
          </div>
        </div>

        <div className="rm-gws-tb-right">
          <div className="rm-gws-search">
            <Search size={13} className="icon-muted" aria-hidden="true" />
            <input
              type="text"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder="Find node..."
              aria-label="Search graph nodes"
            />
            {searchInput && (
              <button
                type="button"
                className="rm-clear-btn"
                onClick={() => setSearchInput("")}
                aria-label="Clear graph search"
              >
                <X size={12} />
              </button>
            )}
          </div>

          <select
            className="rm-repo-select"
            value={layoutMode}
            onChange={(e) => setLayoutMode(e.target.value as GraphLayoutMode)}
            aria-label="Graph layout mode"
            title="Switch layout algorithm"
          >
            {LAYOUT_OPTIONS.map((opt) => (
              <option key={opt.id} value={opt.id}>
                {opt.label}
              </option>
            ))}
          </select>

          <Button
            variant={pathOpen ? "primary" : "secondary"}
            size="sm"
            icon={<Route size={13} />}
            onClick={() => setPathOpen((p) => !p)}
            title="Find directed CALLS path between two symbols"
          >
            Path
          </Button>

          <Button
            variant="secondary"
            size="sm"
            icon={<Download size={13} />}
            onClick={() => setExportOpen(true)}
            title="Export visible graph (PNG, SVG, Mermaid, JSON)"
          >
            Export
          </Button>

          <Button
            variant="ghost"
            size="icon"
            onClick={() => setRightOpen((p) => !p)}
            aria-label={rightOpen ? "Collapse node inspector" : "Expand node inspector"}
            title={rightOpen ? "Hide Inspector" : "Show Inspector"}
          >
            {rightOpen ? <PanelRightClose size={15} /> : <PanelRightOpen size={15} />}
          </Button>
        </div>
      </div>

      {/* Main 3-Column Body */}
      <div
        className={`rm-gws-body ${showLeftPanel ? "has-left" : ""} ${showRightPanel ? "has-right" : ""}`}
      >
        {/* Left Explorer Panel */}
        {showLeftPanel && (
          <aside className="rm-gws-left" aria-label="Graph explorer and filters">
            <div className="rm-gws-filters">
              <div className="ctx-title">
                Relationships {scope === "architecture" ? "(Modules = IMPORTS)" : ""}
              </div>
              {scope === "full" && (
                <div className="rail-pills rm-p-0">
                  {ALL_RELS.map((rel) => (
                    <button
                      key={rel}
                      type="button"
                      className={`pill-btn ${activeRels.includes(rel) ? "active" : ""}`}
                      onClick={() => handleToggleRel(rel)}
                    >
                      {rel}
                    </button>
                  ))}
                </div>
              )}
              <label className="rm-check-row">
                <input
                  type="checkbox"
                  checked={includeExternal}
                  onChange={(e) => onToggleExternal(e.target.checked)}
                />
                <span>Include external packages</span>
              </label>
              {cycles.length > 0 && (
                <div className="rm-cycle-box">
                  <div className="ctx-title">
                    <AlertTriangle size={12} className="text-amber" /> Cycles ({cycles.length})
                  </div>
                  <div className="rm-cycle-chips">
                    {cycles.slice(0, 6).map((c, idx) => (
                      <button
                        key={`${c.cycle_path}-${idx}`}
                        type="button"
                        className={`pill-btn ${activeCycleIdx === idx ? "active" : ""}`}
                        onClick={() => setActiveCycleIdx((prev) => (prev === idx ? null : idx))}
                        title={c.cycle_path}
                      >
                        #{idx + 1} {c.cycle_kind.replace("_import", "")}
                      </button>
                    ))}
                    {activeCycleIdx !== null && (
                      <button
                        type="button"
                        className="pill-btn"
                        onClick={() => setActiveCycleIdx(null)}
                      >
                        Clear
                      </button>
                    )}
                  </div>
                </div>
              )}
            </div>

            <div className="rm-gws-tree-wrap">
              <RepositoryTree
                tree={tree}
                symbols={symbols}
                selectedFilePath={selectedNode?.file_path ?? null}
                selectedSymbolId={selectedNodeId}
                onSelectFile={(fp) => {
                  const modNode = rawGraph?.nodes.find((n) => n.file_path === fp && n.node_kind === "module");
                  if (modNode) handleSelectNode(modNode);
                  else onOpenCodeExplorer(fp, 1);
                }}
                onSelectSymbol={(sym) => {
                  if (scope !== "full") setScope("full");
                  setSelectedNodeId(sym.id);
                  onSelectSymbolId(sym.id);
                }}
              />
            </div>
          </aside>
        )}

        {/* Center Graph Canvas + Floating Toolbar + Depth Bar */}
        <div className="rm-gws-center">
          {/* Depth [0][1][2][3][4][ALL] + Direction Bar */}
          <div className="rm-gws-depthbar">
            <div className="toolbar-group">
              <span className="toolbar-label">Depth:</span>
              <div className="rm-segmented" role="tablist" aria-label="Dependency depth">
                {DEPTH_OPTIONS.map((opt) => (
                  <button
                    key={String(opt)}
                    type="button"
                    role="tab"
                    aria-selected={depth === opt}
                    className={`rm-seg-btn ${depth === opt ? "active" : ""}`}
                    onClick={() => setDepth(opt)}
                    title={
                      opt === "ALL"
                        ? "Show all nodes in active scope"
                        : `Show nodes within ${opt} hop${opt === 1 ? "" : "s"}`
                    }
                  >
                    {opt === "ALL" ? "ALL" : `L${opt}`}
                    {typeof opt === "number" && countsByDepth[opt] ? ` (${countsByDepth[opt]})` : ""}
                  </button>
                ))}
              </div>
            </div>

            <div className="toolbar-group">
              <span className="toolbar-label">Direction:</span>
              {(["both", "incoming", "outgoing"] as const).map((dir) => (
                <button
                  key={dir}
                  type="button"
                  className={`pill-btn ${direction === dir ? "active" : ""}`}
                  onClick={() => setDirection(dir)}
                >
                  {dir}
                </button>
              ))}
            </div>

            {searchMatchIds && (
              <span className="badge badge-cobalt">
                {searchMatchIds.size} match{searchMatchIds.size === 1 ? "" : "es"}
              </span>
            )}
          </div>

          {/* Optional Path Explorer Bar */}
          {pathOpen && (
            <form className="rm-path-bar" onSubmit={handleFindPath}>
              <input
                type="text"
                className="rm-input rm-input-sm"
                list="rm-symbol-options"
                value={pathStart}
                onChange={(e) => setPathStart(e.target.value)}
                placeholder="Start symbol (e.g. create_invoice)"
                aria-label="Path start symbol"
              />
              <span className="icon-muted">→</span>
              <input
                type="text"
                className="rm-input rm-input-sm"
                list="rm-symbol-options"
                value={pathTarget}
                onChange={(e) => setPathTarget(e.target.value)}
                placeholder="Target symbol (e.g. apply_tax)"
                aria-label="Path target symbol"
              />
              <datalist id="rm-symbol-options">
                {symbols.slice(0, 200).map((s) => (
                  <option key={s.id} value={s.qualified_name} />
                ))}
              </datalist>
              <Button type="submit" variant="primary" size="sm" loading={pathLoading}>
                Find Connection
              </Button>
              {foundPaths && (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setFoundPaths(null);
                    setPathError(null);
                  }}
                >
                  Clear
                </Button>
              )}
              {pathError && <span className="text-rose rm-text-xs">{pathError}</span>}
              {foundPaths && foundPaths.length === 0 && (
                <span className="subtle-inline">No supported CALLS path found in active snapshot.</span>
              )}
              {foundPaths && foundPaths.length > 0 && (
                <div className="rm-path-results">
                  {foundPaths.map((p, idx) => (
                    <button
                      key={idx}
                      type="button"
                      className={`pill-btn ${activePathIdx === idx ? "active" : ""}`}
                      onClick={() => setActivePathIdx(idx)}
                    >
                      Path {idx + 1} ({p.length - 1} hops): {p.map((n) => n.name).join(" → ")}
                    </button>
                  ))}
                </div>
              )}
            </form>
          )}

          {/* Floating Canvas Controls */}
          <div className="rm-canvas-wrap">
            <div style={{ position: "absolute", top: 12, left: 14, zIndex: 15 }}>
              <div className="lg-mode-toggle" role="tablist" aria-label="Graph render mode">
                <button
                  type="button"
                  role="tab"
                  aria-selected={renderMode === "3d"}
                  className={`lg-mode-btn ${renderMode === "3d" ? "is-active" : ""}`}
                  onClick={() => setRenderMode("3d")}
                >
                  3D Glass
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={renderMode === "2d"}
                  className={`lg-mode-btn ${renderMode === "2d" ? "is-active" : ""}`}
                  onClick={() => setRenderMode("2d")}
                >
                  2D Diagram
                </button>
              </div>
            </div>

            {renderMode === "3d" ? (
              <Architecture3DCanvas
                graph={filteredGraph}
                selectedNodeId={selectedNodeId}
                isDarkTheme={isDarkTheme}
                height="100%"
                onSelectNode={handleSelectNode}
                onFallbackTo2D={() => setRenderMode("2d")}
                onDoubleClickNode={(node) => {
                  setSelectedNodeId(node.id);
                  if (depth === "ALL") setDepth(1);
                  else if (typeof depth === "number" && depth < 4) setDepth(depth + 1);
                }}
              />
            ) : (
              <>
                <div className="rm-floating-toolbar" role="toolbar" aria-label="Canvas controls">
              <button
                type="button"
                className="rm-float-btn"
                onClick={() => setZoomSignal({ action: "in", seq: Date.now() })}
                title="Zoom in"
                aria-label="Zoom in"
              >
                <ZoomIn size={14} />
              </button>
              <button
                type="button"
                className="rm-float-btn"
                onClick={() => setZoomSignal({ action: "out", seq: Date.now() })}
                title="Zoom out"
                aria-label="Zoom out"
              >
                <ZoomOut size={14} />
              </button>
              <button
                type="button"
                className="rm-float-btn"
                onClick={() => setZoomSignal({ action: "fit", seq: Date.now() })}
                title="Fit to view"
                aria-label="Fit to view"
              >
                <Maximize2 size={14} />
              </button>
              <button
                type="button"
                className="rm-float-btn"
                onClick={() => {
                  setLayoutMode("hierarchical");
                  setResetSignal((n) => n + 1);
                }}
                title="Reset layout"
                aria-label="Reset layout"
              >
                <RotateCcw size={14} />
              </button>
              <button
                type="button"
                className={`rm-float-btn ${showMinimap ? "is-on" : ""}`}
                onClick={() => setShowMinimap((p) => !p)}
                title="Toggle minimap"
                aria-label="Toggle minimap"
              >
                <MapIcon size={14} />
              </button>
              <button
                type="button"
                className={`rm-float-btn ${showGrid ? "is-on" : ""}`}
                onClick={() => setShowGrid((p) => !p)}
                title="Toggle background grid"
                aria-label="Toggle background grid"
              >
                <Grid size={14} />
              </button>
              <button
                type="button"
                className={`rm-float-btn ${showNodeLabels && showEdgeLabels ? "is-on" : ""}`}
                onClick={() => {
                  const next = !(showNodeLabels && showEdgeLabels);
                  setShowNodeLabels(next);
                  setShowEdgeLabels(next);
                }}
                title="Toggle node & edge labels"
                aria-label="Toggle labels"
              >
                <Tag size={14} />
              </button>
              <button
                type="button"
                className={`rm-float-btn ${focusMode ? "is-on" : ""}`}
                onClick={() => setFocusMode((p) => !p)}
                title="Toggle focus mode"
                aria-label="Toggle focus mode"
              >
                <Crosshair size={14} />
              </button>
            </div>

            <ArchitectureGraph
              graph={filteredGraph}
              includeExternal={includeExternal}
              onToggleExternal={onToggleExternal}
              selectedModuleId={selectedNodeId}
              moduleDetails={moduleDetails}
              onSelectModule={handleSelectNode}
              onSelectSymbol={(sym) => onSelectSymbolId(sym.id)}
              onSelectGraphNode={handleSelectNode}
              onSelectEdge={(edge) => {
                setSelectedEdge(edge);
                setRightOpen(true);
              }}
              onDoubleClickNode={(node) => {
                setSelectedNodeId(node.id);
                if (depth === "ALL") setDepth(1);
                else if (typeof depth === "number" && depth < 4) setDepth(depth + 1);
              }}
              layoutMode={layoutMode}
              showMinimap={showMinimap}
              showGrid={showGrid}
              showNodeLabels={showNodeLabels}
              showEdgeLabels={showEdgeLabels}
              selectedEdgeId={selectedEdge?.id ?? null}
              searchMatchIds={searchMatchIds}
              cycleNodeIds={cycleNodeIds}
              pathNodeIds={pathNodeIds}
              pathEdgeKeys={pathEdgeKeys}
              depthByNodeId={depthByNodeId}
              resetSignal={resetSignal}
              zoomSignal={zoomSignal}
              onLayoutReady={handleLayoutReady}
              onZoomChange={setZoomPct}
            />
              </>
            )}
          </div>
        </div>

        {/* Right Node/Edge Inspector */}
        {showRightPanel && (
          <aside className="rm-gws-right" aria-label="Node and relationship inspector">
            <NodeInspector
              selectedNode={selectedNode}
              selectedEdge={selectedEdge}
              snapshotId={rawGraph?.snapshot_id ?? null}
              nodeMap={nodeMap}
              allEdges={filteredGraph?.edges ?? []}
              moduleDetails={moduleDetails}
              symbolDetails={symbolDetails}
              sourceSnippet={sourceSnippet}
              onSelectNode={handleSelectNode}
              onClearEdge={() => setSelectedEdge(null)}
              onOpenCodeExplorer={onOpenCodeExplorer}
              onAskAiAboutNode={onAskAiAboutNode}
              onOpenImpactForNode={onOpenImpactForNode}
            />
          </aside>
        )}
      </div>

      {/* 32px Bottom Status Bar */}
      <footer className="rm-gws-status">
        <span>Status: <strong>{rawGraph?.index_status ?? "—"}</strong></span>
        <span>Selected: <strong className="mono">{selectedEdge ? `${selectedEdge.relationship} edge` : (selectedNode?.name ?? "None")}</strong></span>
        <span>Visible: <strong>{filteredGraph?.nodes.length ?? 0} nodes · {filteredGraph?.edges.length ?? 0} edges</strong></span>
        <span>Layout: <strong>{layoutMode}</strong></span>
        <span>Zoom: <strong>{zoomPct}%</strong></span>
        <span className="rm-gws-snap">Snapshot: <span className="mono">{rawGraph?.snapshot_id ?? "—"}</span></span>
      </footer>

      <ExportGraphModal
        open={exportOpen}
        onClose={() => setExportOpen(false)}
        repositoryId={repositoryId}
        snapshotId={rawGraph?.snapshot_id ?? null}
        scopeLabel={`${scope}-${depth === "ALL" ? "all" : `L${depth}`}`}
        nodes={filteredGraph?.nodes ?? []}
        edges={filteredGraph?.edges ?? []}
        flowNodes={exportedFlow.nodes}
        flowEdges={exportedFlow.edges}
        defaultDark={isDarkTheme}
      />
    </div>
  );
}
