import { useMemo, useState } from "react";
import { ChevronDown, ChevronRight, ChevronUp, Network } from "lucide-react";
import type {
  ActivityEventItem,
  CircularDependencyItem,
  EvaluationRunRecord,
  GraphNode,
  IndexStatusResponse,
  RepoHealthAudit,
  RepositoryOverview,
  SerializedGraph,
  SnapshotRecord,
  SymbolSummaryItem,
  TreeNode,
} from "../../types/repomind";
import {
  GROUP_DEFS,
  buildDiagramScene,
  type DiagramItem,
  type GroupId,
} from "../../utils/diagramModel";
import type { NavViewId } from "../Layout/AppShell";
import { Diagram2DCanvas } from "../OverviewDiagram/Diagram2DCanvas";
import { Diagram3DCanvas } from "../OverviewDiagram/Diagram3DCanvas";
import { Button } from "../ui/Button";

interface DashboardViewProps {
  overview: RepositoryOverview | null;
  status: IndexStatusResponse | null;
  tree: TreeNode[];
  symbols: SymbolSummaryItem[];
  archGraph: SerializedGraph | null;
  audit: RepoHealthAudit | null;
  cycles: CircularDependencyItem[];
  activity: ActivityEventItem[];
  snapshots: SnapshotRecord[];
  evalRuns: EvaluationRunRecord[];
  geminiEnabled: boolean;
  geminiModel: string | null;
  loadingWorkspace: boolean;
  loadingRepo: boolean;
  selectedModuleId: string | null;
  isDarkTheme?: boolean;
  onRefresh: () => void;
  onCompareSnapshots: () => void;
  onNavigate: (view: NavViewId) => void;
  onOpenDependencies: (mode: "function" | "impact", symbolId?: string) => void;
  onSelectModuleInGraph: (node: GraphNode) => void;
  onOpenFullGraph: (moduleId?: string) => void;
}

export function DashboardView({
  overview,
  status,
  symbols,
  archGraph,
  audit,
  cycles,
  loadingWorkspace,
  loadingRepo,
  selectedModuleId,
  onRefresh,
  onSelectModuleInGraph,
  onOpenFullGraph,
}: DashboardViewProps) {
  const [viewMode, setViewMode] = useState<"2d" | "3d">("2d");
  const [level, setLevel] = useState<1 | 2 | 3>(1);
  const [activeGroupId, setActiveGroupId] = useState<GroupId | null>(null);
  const [activeModuleId, setActiveModuleId] = useState<string | null>(null);
  const [showAllInLevel, setShowAllInLevel] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(selectedModuleId);

  const [compOpen, setCompOpen] = useState(false);
  const [connOpen, setConnOpen] = useState(false);

  const scene = useMemo(
    () => buildDiagramScene(archGraph, symbols, level, activeGroupId, activeModuleId, showAllInLevel),
    [archGraph, symbols, level, activeGroupId, activeModuleId, showAllInLevel],
  );

  // Main entry points derived strictly from real graph data
  const entryPoints = useMemo(() => {
    const nodes = archGraph?.nodes ?? [];
    const edges = archGraph?.edges ?? [];
    const deg = new Map<string, number>();
    for (const e of edges) {
      deg.set(e.source_id, (deg.get(e.source_id) ?? 0) + 1);
      deg.set(e.target_id, (deg.get(e.target_id) ?? 0) + 1);
    }
    return [...nodes]
      .filter((n) => n.node_kind === "module")
      .sort((a, b) => (deg.get(b.id) ?? 0) - (deg.get(a.id) ?? 0) || a.name.localeCompare(b.name))
      .slice(0, 5);
  }, [archGraph]);

  const handleSelectItem = (item: DiagramItem) => {
    if (item.kind === "more") {
      if (level === 1) {
        setActiveGroupId(item.groupId);
        setLevel(2);
        setShowAllInLevel(false);
      } else {
        setShowAllInLevel(true);
      }
      return;
    }
    setSelectedId(item.id);
    if (item.rawNode) {
      onSelectModuleInGraph(item.rawNode);
      if (level === 2) {
        setActiveModuleId(item.rawNode.id);
        setLevel(3);
        setShowAllInLevel(false);
      }
    }
  };

  const handleSelectGroup = (gid: GroupId) => {
    setActiveGroupId(gid);
    setActiveModuleId(null);
    setLevel(2);
    setShowAllInLevel(false);
    setSelectedId(null);
  };

  const goToLevel1 = () => {
    setLevel(1);
    setActiveGroupId(null);
    setActiveModuleId(null);
    setShowAllInLevel(false);
    setSelectedId(null);
  };

  const goToLevel2 = () => {
    if (!activeGroupId) {
      goToLevel1();
      return;
    }
    setLevel(2);
    setActiveModuleId(null);
    setShowAllInLevel(false);
    setSelectedId(null);
  };

  if (loadingWorkspace && !overview) {
    return (
      <div className="ov-page">
        <div className="rm-skeleton" style={{ height: 48, width: 320, borderRadius: 12 }} />
        <div className="rm-skeleton" style={{ height: 68, borderRadius: 12 }} />
        <div className="rm-skeleton" style={{ height: 500, borderRadius: 16 }} />
      </div>
    );
  }

  if (!overview) {
    return (
      <div className="ov-page">
        <div className="ov-empty-card">
          <h1>No repository loaded yet</h1>
          <p>Click <strong>Import</strong> in the top bar to scan a local project or GitHub URL.</p>
        </div>
      </div>
    );
  }

  const totalEdges = Object.values(overview.edge_counts).reduce((a, b) => a + b, 0);
  const totalSymbols = Object.values(overview.symbol_counts).reduce((a, b) => a + b, 0);
  const statusVal = status?.index_status ?? overview.repository.index_status;
  const lastIndexed = status?.active_snapshot
    ? new Date(status.active_snapshot.created_at).toLocaleString()
    : "Not indexed yet";
  const unusedCount = audit?.unused_symbols.length ?? 0;
  const topModuleLabel = entryPoints[0]?.file_path?.split("/").pop() ?? entryPoints[0]?.name ?? "core files";
  const activeModNode = activeModuleId ? archGraph?.nodes.find((n) => n.id === activeModuleId) : null;

  return (
    <div className="ov-page">
      {/* 1. Repo name, status, last indexed time (+ ONE primary button) */}
      <header className="ov-top-row">
        <div className="ov-identity">
          <h1 className="ov-heading">{overview.repository.name}</h1>
          <div className="ov-meta-row">
            <span className={`ov-status-badge is-${statusVal.toLowerCase()}`}>{statusVal}</span>
            <span>Last indexed: {lastIndexed}</span>
            {cycles.length > 0 && <span className="ov-warn-chip">{cycles.length} circular link(s)</span>}
            {unusedCount > 0 && <span className="ov-muted-chip">Find unused code ({unusedCount})</span>}
          </div>
        </div>
        <Button
          variant="primary"
          size="sm"
          icon={<Network size={15} />}
          onClick={() => onOpenFullGraph(selectedId ?? selectedModuleId ?? undefined)}
        >
          Explore full graph
        </Button>
      </header>

      {/* 2. "How this repo works" — 2-3 plain sentences */}
      <section className="ov-summary-block" aria-label="How this repository works">
        <h2 className="ov-subheading">How this repo works</h2>
        <p className="ov-summary-text">
          {overview.python_file_count > 0 ? (
            <>
              <strong>{overview.repository.name}</strong> has {overview.file_count} files (
              {overview.python_file_count} parsed Python modules) organised around{" "}
              {scene.groups.length || 1} core areas with {totalSymbols} functions/classes and{" "}
              {totalEdges} mapped connections. Work mainly flows through{" "}
              <code className="ov-inline-code">{topModuleLabel}</code>. Click any group or tile
              below to zoom in, or switch between 2D Diagram and 3D View.
            </>
          ) : (
            <>
              <strong>{overview.repository.name}</strong> contains {overview.file_count} files,
              mostly outside Python. RepoMind shows the file layout and search right now — import
              a Python project to unlock full function and dependency maps.
            </>
          )}
        </p>
      </section>

      {/* 3. Main entry points as clickable chips */}
      {entryPoints.length > 0 && (
        <section className="ov-entry-row" aria-label="Main entry points">
          <span className="ov-eyebrow">Main entry points</span>
          <div className="ov-chips">
            {entryPoints.map((node) => {
              const norm = (node.file_path ?? "").replace(/\\/g, "/");
              const segs = norm.split("/").filter(Boolean);
              const base = segs[segs.length - 1] ?? node.name;
              const dup = entryPoints.filter(
                (other) => (other.file_path ?? "").replace(/\\/g, "/").split("/").pop() === base,
              ).length > 1;
              const shortFile = dup && segs.length >= 2 ? `${segs[segs.length - 2]}/${base}` : base;
              const friendly = shortFile
                .split("/")
                .pop()!
                .replace(/\.(py|ts|tsx|js|jsx)$/i, "")
                .replace(/[_-]+/g, " ");
              const active = selectedId === node.id;
              return (
                <button
                  key={node.id}
                  type="button"
                  className={`ov-chip ${active ? "is-active" : ""}`}
                  onClick={() => {
                    setSelectedId(node.id);
                    onSelectModuleInGraph(node);
                  }}
                >
                  <strong className="mono">{shortFile}</strong>
                  <span>{friendly}</span>
                </button>
              );
            })}
          </div>
        </section>
      )}

      {/* 4. The graph — fully visible on a 1080p screen without scrolling */}
      <section className="ov-graph-card" aria-label="Architecture graph">
        <div className="ov-graph-toolbar">
          <nav className="ov-breadcrumbs" aria-label="Graph level breadcrumb">
            <button
              type="button"
              className={`ov-crumb-btn ${level === 1 ? "is-current" : ""}`}
              onClick={goToLevel1}
            >
              All areas
            </button>
            {level >= 2 && activeGroupId && (
              <>
                <ChevronRight size={14} className="ov-crumb-sep" />
                <button
                  type="button"
                  className={`ov-crumb-btn ${level === 2 ? "is-current" : ""}`}
                  onClick={goToLevel2}
                >
                  {GROUP_DEFS[activeGroupId].title}
                </button>
              </>
            )}
            {level === 3 && activeModNode && (
              <>
                <ChevronRight size={14} className="ov-crumb-sep" />
                <span className="ov-crumb-btn is-current mono">{activeModNode.name}</span>
              </>
            )}
            <span className="ov-graph-hint">
              {loadingRepo
                ? "Refreshing analysis…"
                : `${scene.items.length} shown of ${scene.totalComponents} · click to focus or drill down`}
            </span>
          </nav>

          <div className="ov-mode-pills" role="tablist" aria-label="Diagram mode">
            <button
              type="button"
              role="tab"
              aria-selected={viewMode === "2d"}
              className={`ov-mode-btn ${viewMode === "2d" ? "is-active" : ""}`}
              onClick={() => setViewMode("2d")}
            >
              2D Diagram
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={viewMode === "3d"}
              className={`ov-mode-btn ${viewMode === "3d" ? "is-active" : ""}`}
              onClick={() => setViewMode("3d")}
            >
              3D View
            </button>
          </div>
        </div>

        <div className="ov-graph-stage">
          {archGraph && archGraph.nodes.length === 0 ? (
            <div className="dg-empty">
              <p>No diagram nodes yet. Click <strong>Refresh</strong> in the top bar to re-scan.</p>
              <Button variant="secondary" size="sm" onClick={onRefresh}>
                Refresh analysis
              </Button>
            </div>
          ) : viewMode === "2d" ? (
            <Diagram2DCanvas
              scene={scene}
              selectedId={selectedId}
              onSelectItem={handleSelectItem}
              onSelectGroup={handleSelectGroup}
            />
          ) : (
            <Diagram3DCanvas
              scene={scene}
              selectedId={selectedId}
              onSelectItem={handleSelectItem}
              onSelectGroup={handleSelectGroup}
              onFallbackTo2D={() => setViewMode("2d")}
            />
          )}
        </div>
      </section>

      {/* 5. Collapsible "Components" and "Connections" lists */}
      <section className="ov-accordions" aria-label="Components and connections lists">
        <div className="lg-accordion">
          <button
            type="button"
            className="lg-accordion-trigger"
            aria-expanded={compOpen}
            onClick={() => setCompOpen((p) => !p)}
          >
            <span>
              Components
              <span className="lg-accordion-count">{scene.totalComponents}</span>
            </span>
            {compOpen ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
          </button>
          {compOpen && (
            <div className="lg-accordion-body">
              {(archGraph?.nodes ?? []).slice(0, 40).map((n) => (
                <button
                  key={n.id}
                  type="button"
                  className="lg-accordion-item"
                  onClick={() => {
                    setSelectedId(n.id);
                    onSelectModuleInGraph(n);
                    onOpenFullGraph(n.id);
                  }}
                >
                  <strong className="mono">{n.name}</strong>
                  <span>{n.node_kind}</span>
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="lg-accordion">
          <button
            type="button"
            className="lg-accordion-trigger"
            aria-expanded={connOpen}
            onClick={() => setConnOpen((p) => !p)}
          >
            <span>
              Connections
              <span className="lg-accordion-count">{scene.links.length}</span>
            </span>
            {connOpen ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
          </button>
          {connOpen && (
            <div className="lg-accordion-body">
              {scene.links.length === 0 ? (
                <p className="ov-summary-text">No merged connections at this level yet.</p>
              ) : (
                scene.links.map((l) => {
                  const src = scene.items.find((i) => i.id === l.sourceId);
                  const dst = scene.items.find((i) => i.id === l.targetId);
                  return (
                    <button
                      key={l.id}
                      type="button"
                      className="lg-accordion-item"
                      onClick={() => setSelectedId(l.sourceId)}
                    >
                      <span className="mono">
                        {src?.label ?? l.sourceId} → {dst?.label ?? l.targetId}
                      </span>
                      <span>{l.label}</span>
                    </button>
                  );
                })
              )}
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
