import { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  Bot,
  Check,
  Code2,
  Copy,
  MessageSquareCode,
  X,
} from "lucide-react";
import { AssistantWorkspace } from "../components/AssistantPanel/AssistantWorkspace";
import { ChangeImpactWorkspace } from "../components/ChangeImpact/ChangeImpactWorkspace";
import { CodeExplorerWorkspace } from "../components/CodeExplorer/CodeExplorerWorkspace";
import { CodeViewer } from "../components/CodeViewer/CodeViewer";
import { ContextWindow } from "../components/ContextWindow/ContextWindow";
import { CompareSnapshotsModal } from "../components/Dashboard/CompareSnapshotsModal";
import { DashboardView } from "../components/Dashboard/DashboardView";
import { TestingLabWorkspace } from "../components/EvaluationPanel/TestingLabWorkspace";
import { FunctionGraph } from "../components/FunctionGraph/FunctionGraph";
import { ArchitectureWorkspace } from "../components/GraphWorkspace/ArchitectureWorkspace";
import { ImpactGraph } from "../components/ImpactGraph/ImpactGraph";
import { AppShell, NAV_SECTIONS, type NavViewId } from "../components/Layout/AppShell";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { CommandPalette, type PaletteNavItem } from "../components/ui/CommandPalette";
import { Modal } from "../components/ui/Modal";
import { useRepoMind } from "../hooks/useRepoMind";
import { useTheme } from "../hooks/useTheme";
import type { RelationshipType } from "../types/repomind";

type RightMode = "context" | "code" | "split";
type DependencySubView = "function" | "impact";

const MCP_CONFIG_SNIPPET = JSON.stringify(
  {
    mcpServers: {
      repomind: {
        command: "python",
        args: ["-m", "repomind.mcp.server"],
        env: {
          REPOMIND_DATA_DIR: "<path-to-repomind-ai>/data",
        },
      },
    },
  },
  null,
  2,
);

const GRAPH_LEGEND = [
  { label: "Repository / Root", color: "var(--graph-root)" },
  { label: "Module / Directory", color: "var(--graph-module)" },
  { label: "File", color: "var(--graph-file)" },
  { label: "Class / Test", color: "var(--graph-class)" },
  { label: "Function / Unresolved", color: "var(--graph-function)" },
  { label: "Storage / Imports", color: "var(--graph-storage)" },
  { label: "Service / API", color: "var(--graph-service)" },
  { label: "External Dependency", color: "var(--graph-external)" },
  { label: "Error / Broken", color: "var(--graph-error)" },
];

export function WorkbenchPage() {
  const rm = useRepoMind();
  const { theme, setTheme, toggleTheme } = useTheme();

  const [activeView, setActiveView] = useState<NavViewId>("overview");
  const [depSubView, setDepSubView] = useState<DependencySubView>("function");
  const [rightMode, setRightMode] = useState<RightMode>("split");
  const [showInspector, setShowInspector] = useState(true);

  const [importOpen, setImportOpen] = useState(false);
  const [compareOpen, setCompareOpen] = useState(false);
  const [repoInput, setRepoInput] = useState("");
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [copiedMcp, setCopiedMcp] = useState(false);

  // Global Ctrl+K / Cmd+K shortcut for command palette
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((prev) => !prev);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  const paletteNavItems = useMemo<PaletteNavItem[]>(
    () =>
      NAV_SECTIONS.flatMap((group) =>
        group.items.map((item) => ({
          id: item.id,
          label: item.label,
          section: group.section,
        })),
      ),
    [],
  );

  const handleToggleRel = (rel: RelationshipType) => {
    rm.setDepRelationships((prev) => {
      if (prev.includes(rel)) {
        return prev.length > 1 ? prev.filter((r) => r !== rel) : prev;
      }
      return [...prev, rel];
    });
  };

  const handleImportSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const ok = await rm.registerAndIndex(repoInput);
    if (ok) {
      setImportOpen(false);
      setRepoInput("");
      setActiveView("overview");
    }
  };

  const handleCopyMcp = async () => {
    try {
      await navigator.clipboard.writeText(MCP_CONFIG_SNIPPET);
      setCopiedMcp(true);
      setTimeout(() => setCopiedMcp(false), 1800);
    } catch {
      rm.setErrorMessage("Clipboard write failed. Copy the MCP JSON snippet manually.");
    }
  };

  const activeRepo = rm.repositories.find((r) => r.id === rm.activeRepoId) ?? null;
  const statusVal = rm.status?.index_status ?? activeRepo?.index_status ?? "PENDING";
  const graphVersion = rm.status?.active_snapshot?.graph_version ?? null;
  const totalSymbols = rm.overview
    ? Object.values(rm.overview.symbol_counts).reduce((a, b) => a + b, 0)
    : 0;
  void totalSymbols;

  const showRightDrawer =
    Boolean(rm.activeRepoId) &&
    showInspector &&
    activeView === "dependencies";

  return (
    <AppShell
      activeView={activeView}
      onSelectView={setActiveView}
      repositories={rm.repositories}
      activeRepoId={rm.activeRepoId}
      onSelectRepo={(repoId) => rm.setActiveRepoId(repoId)}
      indexStatus={statusVal}
      graphVersion={graphVersion}
      loadingRepo={rm.loadingRepo}
      geminiEnabled={rm.geminiStatus.enabled}
      theme={theme}
      onToggleTheme={toggleTheme}
      onOpenImport={() => setImportOpen(true)}
      onOpenPalette={() => setPaletteOpen(true)}
      onRefresh={rm.reindexActive}
    >
      {rm.errorMessage && (
        <div className="error-banner" role="alert">
          <AlertCircle size={15} aria-hidden="true" />
          <span>{rm.errorMessage}</span>
          <button
            type="button"
            className="error-dismiss"
            onClick={() => rm.setErrorMessage(null)}
            aria-label="Dismiss error"
          >
            <X size={14} />
          </button>
        </div>
      )}

      {!rm.activeRepoId && activeView !== "docs" && activeView !== "settings" ? (
        <div className="empty-workspace">
          <Card className="empty-box">
            <div className="empty-brand-eyebrow">RepoMind 2.1</div>
            <h1>Understand Your Codebase. Discover Its Connections. Debug With Context.</h1>
            <p>
              Import a Python repository to parse ASTs locally, build an evidence-backed dependency
              graph in NetworkX &amp; SQLite, and query exact context windows through Graph RAG or
              MCP.
            </p>
            <div className="empty-actions">
              <Button variant="primary" onClick={() => setImportOpen(true)}>
                Import Repository
              </Button>
              <Button variant="secondary" onClick={() => setActiveView("docs")}>
                View Documentation
              </Button>
            </div>
          </Card>
        </div>
      ) : (
        <div className={`rm-workspace-split ${showRightDrawer ? "has-drawer" : ""}`}>
          <div className="rm-workspace-main">
            {/* PHASE 2: INTELLIGENCE DASHBOARD */}
            {activeView === "overview" && (
              <DashboardView
                overview={rm.overview}
                status={rm.status}
                tree={rm.tree}
                symbols={rm.symbols}
                archGraph={rm.archGraph}
                audit={rm.audit}
                cycles={rm.cycles}
                activity={rm.activity}
                snapshots={rm.snapshots}
                evalRuns={rm.evalRuns}
                geminiEnabled={rm.geminiStatus.enabled}
                geminiModel={rm.geminiStatus.model}
                loadingWorkspace={rm.loadingWorkspace}
                loadingRepo={rm.loadingRepo}
                selectedModuleId={rm.selectedModuleId}
                isDarkTheme={theme === "dark"}
                onRefresh={rm.reindexActive}
                onCompareSnapshots={() => setCompareOpen(true)}
                onNavigate={setActiveView}
                onOpenDependencies={(mode, symId) => {
                  setDepSubView(mode);
                  if (symId) rm.setSelectedSymbolId(symId);
                  setActiveView("dependencies");
                }}
                onSelectModuleInGraph={(node) => rm.selectModuleNode(node)}
                onOpenFullGraph={(modId) => {
                  if (modId) {
                    const node = rm.archGraph?.nodes.find((n) => n.id === modId);
                    if (node) rm.selectModuleNode(node);
                  }
                  setActiveView("architecture");
                }}
              />
            )}

            {/* PHASE 4: ADVANCED CODE EXPLORER 2.0 */}
            {activeView === "explorer" && rm.activeRepoId && (
              <CodeExplorerWorkspace
                repositoryId={rm.activeRepoId}
                repositoryName={activeRepo?.name ?? "Repository"}
                commitSha={activeRepo?.commit_sha ?? null}
                snapshotId={rm.status?.active_snapshot?.id ?? null}
                snapshots={rm.snapshots}
                tree={rm.tree}
                symbols={rm.symbols}
                geminiEnabled={rm.geminiStatus.enabled}
                sourceSnippet={rm.sourceSnippet}
                highlightRange={rm.highlightRange}
                symbolDetails={rm.symbolDetails}
                dependencies={rm.dependencies}
                impact={rm.impact}
                depDirection={rm.depDirection}
                onChangeDepDirection={rm.setDepDirection}
                depRelationships={rm.depRelationships}
                onToggleDepRelationship={handleToggleRel}
                onOpenFileAtLine={(fp, ln) => rm.openFileAtLine(fp, ln)}
                onSelectSymbolId={(sid) => rm.setSelectedSymbolId(sid)}
                onOpenArchitectureGraph={(nodeId) => {
                  if (nodeId) {
                    const sym = rm.symbols.find((s) => s.id === nodeId);
                    if (sym) {
                      rm.setSelectedSymbolId(sym.id);
                    } else {
                      const modNode = rm.archGraph?.nodes.find((n) => n.id === nodeId);
                      if (modNode) rm.selectModuleNode(modNode);
                    }
                  }
                  setActiveView("architecture");
                }}
                onOpenImpactAnalysis={(sid) => {
                  rm.setSelectedSymbolId(sid);
                  setDepSubView("impact");
                  setActiveView("dependencies");
                }}
              />
            )}

            {/* PHASE 3: ADVANCED INTERACTIVE ARCHITECTURE GRAPH WORKSPACE */}
            {activeView === "architecture" && rm.activeRepoId && (
              <ArchitectureWorkspace
                repositoryId={rm.activeRepoId}
                repositoryName={activeRepo?.name ?? "Repository"}
                archGraph={rm.archGraph}
                fullGraph={rm.fullGraph}
                onLoadFullGraph={rm.loadFullGraph}
                includeExternal={rm.includeExternal}
                onToggleExternal={rm.toggleExternalImports}
                tree={rm.tree}
                symbols={rm.symbols}
                cycles={rm.cycles}
                selectedModuleId={rm.selectedModuleId}
                moduleDetails={rm.moduleDetails}
                symbolDetails={rm.symbolDetails}
                sourceSnippet={rm.sourceSnippet}
                isDarkTheme={theme === "dark"}
                onSelectModule={(node) => rm.selectModuleNode(node)}
                onSelectSymbolId={(sid) => rm.setSelectedSymbolId(sid)}
                onOpenCodeExplorer={(fp, ln) => {
                  rm.openFileAtLine(fp, ln);
                  setActiveView("explorer");
                }}
                onAskAiAboutNode={(q) => {
                  setActiveView("assistant");
                  rm.askAssistant(q);
                }}
                onOpenImpactForNode={(node) => {
                  if (node.node_kind === "symbol") {
                    rm.setSelectedSymbolId(node.id);
                  }
                  setDepSubView("impact");
                  setActiveView("dependencies");
                }}
              />
            )}

            {/* CODE SEARCH */}
            {activeView === "search" && (
              <div className="rm-search-layout">
                <div className="rm-search-main">
                  <ContextWindow
                    query={rm.searchQuery}
                    onChangeQuery={rm.setSearchQuery}
                    tokenBudget={rm.tokenBudget}
                    onChangeTokenBudget={rm.setTokenBudget}
                    onRunSearch={rm.runSearch}
                    searching={rm.searching}
                    suggestions={rm.suggestions}
                    results={rm.searchResults}
                    evidencePack={rm.evidencePack}
                    symbolDetails={rm.symbolDetails}
                    dependencies={rm.dependencies}
                    moduleDetails={rm.moduleDetails}
                    changeContext={rm.changeContext}
                    onRefreshUpdates={rm.syncChanges}
                    syncing={rm.syncing}
                    onJumpToCitation={(fp, ln) => rm.openFileAtLine(fp, ln)}
                    onSelectSymbolId={(sid) => rm.setSelectedSymbolId(sid)}
                  />
                </div>
                <div className="rm-search-code">
                  <CodeViewer
                    snippet={rm.sourceSnippet}
                    symbolDetails={rm.symbolDetails}
                    highlightStart={rm.highlightRange?.[0]}
                    highlightEnd={rm.highlightRange?.[1]}
                  />
                </div>
              </div>
            )}

            {/* PHASE 5: ADVANCED GRAPH RAG & AI ENGINEERING ASSISTANT */}
            {activeView === "assistant" && rm.activeRepoId && (
              <AssistantWorkspace
                repositoryId={rm.activeRepoId}
                repositoryName={activeRepo?.name ?? "Repository"}
                snapshotId={rm.status?.active_snapshot?.id ?? null}
                geminiEnabled={rm.geminiStatus.enabled}
                geminiModel={rm.geminiStatus.model}
                audit={rm.audit}
                workspaceContext={{
                  file_path: rm.sourceSnippet?.file_path ?? null,
                  symbol_id: rm.symbolDetails?.symbol.id ?? null,
                  symbol_name: rm.symbolDetails?.symbol.qualified_name ?? null,
                  module_id: rm.selectedModuleId,
                  start_line: rm.highlightRange?.[0] ?? rm.symbolDetails?.symbol.start_line ?? null,
                  end_line: rm.highlightRange?.[1] ?? rm.symbolDetails?.symbol.end_line ?? null,
                }}
                tokenBudget={rm.tokenBudget}
                onJumpToCitation={(fp, ln, sid) => {
                  if (sid) rm.setSelectedSymbolId(sid);
                  rm.openFileAtLine(fp, ln);
                  setActiveView("explorer");
                }}
              />
            )}

            {/* DEPENDENCY ANALYSIS (Function Graph + Level 1-4 Impact) */}
            {activeView === "dependencies" && (
              <div className="rm-view-fill">
                <div className="rm-view-bar">
                  <div className="rm-view-bar-left">
                    <h1 className="rm-view-title">Dependency Analysis</h1>
                    <div className="rm-segmented" role="tablist" aria-label="Dependency mode">
                      <button
                        type="button"
                        role="tab"
                        aria-selected={depSubView === "function"}
                        className={`rm-seg-btn ${depSubView === "function" ? "active" : ""}`}
                        onClick={() => setDepSubView("function")}
                      >
                        Function Graph
                      </button>
                      <button
                        type="button"
                        role="tab"
                        aria-selected={depSubView === "impact"}
                        className={`rm-seg-btn ${depSubView === "impact" ? "active" : ""}`}
                        onClick={() => setDepSubView("impact")}
                      >
                        Impact 1–N
                      </button>
                    </div>
                  </div>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => setShowInspector((prev) => !prev)}
                  >
                    {showInspector ? "Hide Inspector" : "Show Inspector"}
                  </Button>
                </div>

                {depSubView === "function" ? (
                  <FunctionGraph
                    dependencies={rm.dependencies}
                    direction={rm.depDirection}
                    onChangeDirection={rm.setDepDirection}
                    relationshipTypes={rm.depRelationships}
                    onToggleRelationship={handleToggleRel}
                    onSelectNode={(node) => rm.selectGraphNode(node)}
                  />
                ) : (
                  <ImpactGraph
                    impact={rm.impact}
                    depth={rm.impactDepth}
                    onChangeDepth={rm.setImpactDepth}
                    direction={rm.impactDirection}
                    onChangeDirection={rm.setImpactDirection}
                    onSelectNode={(node) => rm.selectGraphNode(node)}
                  />
                )}
              </div>
            )}

            {/* PHASE 6: CHANGE IMPACT & ENGINEERING INTELLIGENCE */}
            {activeView === "changes" && rm.activeRepoId && (
              <ChangeImpactWorkspace
                repositoryId={rm.activeRepoId}
                repositoryName={activeRepo?.name ?? "Repository"}
                snapshots={rm.snapshots}
                symbols={rm.symbols}
                selectedSymbolId={rm.selectedSymbolId}
                changes={rm.changes}
                syncing={rm.syncing}
                onSyncNow={rm.syncChanges}
                onOpenCodeExplorer={(fp, ln, sid) => {
                  if (sid) rm.setSelectedSymbolId(sid);
                  rm.openFileAtLine(fp, ln);
                  setActiveView("explorer");
                }}
              />
            )}

            {/* KNOWLEDGE BASE (Real audit findings & circular dependencies) */}
            {activeView === "knowledge" && (
              <div className="rm-page">
                <div className="rm-page-header">
                  <div>
                    <h1 className="rm-page-title">Knowledge Base &amp; Architecture Findings</h1>
                    <p className="rm-page-subtitle">
                      Deterministic findings computed from the active dependency graph snapshot.
                    </p>
                  </div>
                  <Button
                    variant="secondary"
                    icon={<Bot size={14} />}
                    onClick={() => setActiveView("assistant")}
                  >
                    Investigate with AI
                  </Button>
                </div>

                {!rm.audit ? (
                  <Card className="canvas-empty">
                    <h3>No audit data available</h3>
                    <p>Run repository analysis to extract architecture findings and cycles.</p>
                  </Card>
                ) : (
                  <div className="rm-kb-grid">
                    <Card>
                      <h2 className="rm-section-title">
                        Circular Dependencies ({rm.audit.circular_dependencies?.length ?? 0})
                      </h2>
                      {(rm.audit.circular_dependencies?.length ?? 0) === 0 ? (
                        <p className="subtle-text">No import, package, or inheritance cycles detected.</p>
                      ) : (
                        <div className="asst-findings">
                          {(rm.audit.circular_dependencies ?? []).map((cyc, idx) => (
                            <button
                              key={`${cyc.cycle_path}-${idx}`}
                              type="button"
                              className="asst-finding-card"
                              onClick={() => {
                                if (cyc.files[0]) {
                                  rm.openFileAtLine(cyc.files[0], 1);
                                  setActiveView("explorer");
                                }
                              }}
                            >
                              <div className="asst-finding-top">
                                <span className="badge badge-amber">{cyc.cycle_kind}</span>
                                <strong>{cyc.cycle_path}</strong>
                              </div>
                              <div className="asst-finding-detail">{cyc.explanation}</div>
                            </button>
                          ))}
                        </div>
                      )}
                    </Card>

                    <Card>
                      <h2 className="rm-section-title">
                        Untested Hotspots ({rm.audit.untested_hotspots.length})
                      </h2>
                      {rm.audit.untested_hotspots.length === 0 ? (
                        <p className="subtle-text">No untested high-traffic hotspots found.</p>
                      ) : (
                        <div className="asst-findings">
                          {rm.audit.untested_hotspots.slice(0, 12).map((item, idx) => (
                            <button
                              key={`${item.title}-${idx}`}
                              type="button"
                              className="asst-finding-card"
                              onClick={() => {
                                if (item.symbol_id) {
                                  rm.setSelectedSymbolId(item.symbol_id);
                                  setDepSubView("impact");
                                  setActiveView("dependencies");
                                }
                              }}
                            >
                              <div className="asst-finding-top">
                                <span className="badge badge-cobalt">test_gap</span>
                                <strong>{item.title}</strong>
                              </div>
                              <div className="asst-finding-detail">{item.detail}</div>
                            </button>
                          ))}
                        </div>
                      )}
                    </Card>

                    <Card>
                      <h2 className="rm-section-title">
                        Unreferenced Symbols ({rm.audit.unused_symbols.length})
                      </h2>
                      {rm.audit.unused_symbols.length === 0 ? (
                        <p className="subtle-text">No unreferenced symbols detected.</p>
                      ) : (
                        <div className="asst-findings">
                          {rm.audit.unused_symbols.slice(0, 12).map((item, idx) => (
                            <button
                              key={`${item.title}-${idx}`}
                              type="button"
                              className="asst-finding-card"
                              onClick={() => {
                                if (item.symbol_id) {
                                  rm.setSelectedSymbolId(item.symbol_id);
                                  setActiveView("explorer");
                                }
                              }}
                            >
                              <div className="asst-finding-top">
                                <span className="badge badge-amber">unused</span>
                                <strong>{item.title}</strong>
                              </div>
                              <div className="asst-finding-detail">{item.detail}</div>
                            </button>
                          ))}
                        </div>
                      )}
                    </Card>
                  </div>
                )}
              </div>
            )}

            {/* PHASE 7: TESTING LAB & RAG EVALUATION */}
            {(activeView === "testing" || activeView === "evaluation") && rm.activeRepoId && (
              <TestingLabWorkspace
                repositoryId={rm.activeRepoId}
                overview={rm.overview}
                runs={rm.evalRuns}
                runningBenchmark={rm.evaluating}
                onRunBenchmark={rm.runEvaluation}
              />
            )}

            {/* SETTINGS */}
            {activeView === "settings" && (
              <div className="rm-page">
                <div className="rm-page-header">
                  <div>
                    <h1 className="rm-page-title">Settings</h1>
                    <p className="rm-page-subtitle">
                      Workspace preferences, token budget, and backend service status.
                    </p>
                  </div>
                </div>
                <div className="rm-overview-grid">
                  <Card>
                    <h2 className="rm-section-title">Appearance</h2>
                    <div className="rm-kv-list">
                      <div className="rm-kv-row">
                        <span>Interface Theme</span>
                        <div className="rm-segmented">
                          <button
                            type="button"
                            className={`rm-seg-btn ${theme === "dark" ? "active" : ""}`}
                            onClick={() => setTheme("dark")}
                          >
                            Dark
                          </button>
                          <button
                            type="button"
                            className={`rm-seg-btn ${theme === "light" ? "active" : ""}`}
                            onClick={() => setTheme("light")}
                          >
                            Light
                          </button>
                        </div>
                      </div>
                      <div className="rm-kv-row">
                        <span>Default Context Budget</span>
                        <select
                          className="rm-repo-select"
                          value={rm.tokenBudget}
                          onChange={(e) => rm.setTokenBudget(Number(e.target.value))}
                          aria-label="Default context token budget"
                        >
                          <option value={1500}>1,500 tokens</option>
                          <option value={4000}>4,000 tokens</option>
                          <option value={8000}>8,000 tokens</option>
                        </select>
                      </div>
                      <div className="rm-kv-row">
                        <span>Show External Imports in Graph</span>
                        <input
                          type="checkbox"
                          checked={rm.includeExternal}
                          onChange={(e) => rm.toggleExternalImports(e.target.checked)}
                          aria-label="Show external imports in architecture graph"
                        />
                      </div>
                    </div>
                  </Card>

                  <Card>
                    <h2 className="rm-section-title">Backend &amp; AI Provider</h2>
                    <div className="rm-kv-list">
                      <div className="rm-kv-row">
                        <span>Gemini Integration</span>
                        <span
                          className={`badge ${rm.geminiStatus.enabled ? "badge-emerald" : "badge-cobalt"}`}
                        >
                          {rm.geminiStatus.enabled ? "Configured (Backend-Only)" : "Local Fallback"}
                        </span>
                      </div>
                      <div className="rm-kv-row">
                        <span>Active Model</span>
                        <span className="mono">{rm.geminiStatus.model ?? "None"}</span>
                      </div>
                      <div className="rm-kv-row">
                        <span>Registered Repositories</span>
                        <strong>{rm.repositories.length}</strong>
                      </div>
                    </div>
                  </Card>
                </div>
              </div>
            )}

            {/* DOCUMENTATION */}
            {activeView === "docs" && (
              <div className="rm-page">
                <div className="rm-page-header">
                  <div>
                    <h1 className="rm-page-title">Documentation &amp; MCP Setup</h1>
                    <p className="rm-page-subtitle">
                      Workflow guide, semantic graph color legend, and read-only MCP configuration.
                    </p>
                  </div>
                </div>

                <div className="rm-overview-grid">
                  <Card>
                    <h2 className="rm-section-title">Core Workflow</h2>
                    <ol className="rm-workflow-list">
                      <li><strong>Import</strong> — Clone an HTTPS GitHub URL or register a local Python repository.</li>
                      <li><strong>Analyze</strong> — Deterministic local AST parsing builds a typed NetworkX &amp; SQLite graph.</li>
                      <li><strong>Explore</strong> — Navigate modules, functions, and Level 1–4 blast radius with line evidence.</li>
                      <li><strong>Ask AI</strong> — Query via Graph RAG using optional backend-only Gemini or local synthesis.</li>
                      <li><strong>Compare</strong> — Sync external code edits and inspect symbol-level change impact.</li>
                      <li><strong>Test</strong> — Run evaluation benchmarks to measure precision, recall, MRR, and citations.</li>
                    </ol>
                  </Card>

                  <Card>
                    <h2 className="rm-section-title">Semantic Graph Legend</h2>
                    <div className="rm-legend-grid">
                      {GRAPH_LEGEND.map((item) => (
                        <div key={item.label} className="rm-legend-item">
                          <span
                            className="rm-legend-swatch"
                            style={{ background: item.color }}
                            aria-hidden="true"
                          />
                          <span>{item.label}</span>
                        </div>
                      ))}
                    </div>
                  </Card>
                </div>

                <Card>
                  <div className="rm-code-card-head">
                    <h2 className="rm-section-title">Read-Only MCP Configuration</h2>
                    <Button
                      variant="secondary"
                      size="xs"
                      onClick={handleCopyMcp}
                      icon={copiedMcp ? <Check size={12} /> : <Copy size={12} />}
                    >
                      {copiedMcp ? "Copied" : "Copy JSON"}
                    </Button>
                  </div>
                  <pre className="ctx-json">{MCP_CONFIG_SNIPPET}</pre>
                </Card>
              </div>
            )}
          </div>

          {/* Reusable Right Evidence / Code Drawer */}
          {showRightDrawer && (
            <aside className="right-drawer" aria-label="Evidence and source inspector">
              <div className="drawer-tabs" role="tablist" aria-label="Inspector mode">
                <button
                  type="button"
                  role="tab"
                  aria-selected={rightMode === "context"}
                  className={`drawer-tab ${rightMode === "context" ? "active" : ""}`}
                  onClick={() => setRightMode("context")}
                >
                  <MessageSquareCode size={14} />
                  <span>Context</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={rightMode === "code"}
                  className={`drawer-tab ${rightMode === "code" ? "active" : ""}`}
                  onClick={() => setRightMode("code")}
                >
                  <Code2 size={14} />
                  <span>Code</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={rightMode === "split"}
                  className={`drawer-tab ${rightMode === "split" ? "active" : ""}`}
                  onClick={() => setRightMode("split")}
                >
                  <span>Split</span>
                </button>
              </div>

              <div className={`drawer-body mode-${rightMode}`}>
                {(rightMode === "context" || rightMode === "split") && (
                  <div className="drawer-pane">
                    <ContextWindow
                      query={rm.searchQuery}
                      onChangeQuery={rm.setSearchQuery}
                      tokenBudget={rm.tokenBudget}
                      onChangeTokenBudget={rm.setTokenBudget}
                      onRunSearch={rm.runSearch}
                      searching={rm.searching}
                      suggestions={rm.suggestions}
                      results={rm.searchResults}
                      evidencePack={rm.evidencePack}
                      symbolDetails={rm.symbolDetails}
                      dependencies={rm.dependencies}
                      moduleDetails={rm.moduleDetails}
                      changeContext={rm.changeContext}
                      onRefreshUpdates={rm.syncChanges}
                      syncing={rm.syncing}
                      onJumpToCitation={(fp, ln) => {
                        rm.openFileAtLine(fp, ln);
                        if (rightMode === "context") setRightMode("split");
                      }}
                      onSelectSymbolId={(sid) => {
                        rm.setSelectedSymbolId(sid);
                      }}
                    />
                  </div>
                )}

                {(rightMode === "code" || rightMode === "split") && (
                  <div className="drawer-pane">
                    <CodeViewer
                      snippet={rm.sourceSnippet}
                      symbolDetails={rm.symbolDetails}
                      highlightStart={rm.highlightRange?.[0]}
                      highlightEnd={rm.highlightRange?.[1]}
                      compact
                    />
                  </div>
                )}
              </div>
            </aside>
          )}
        </div>
      )}

      {/* Compare Snapshots Modal */}
      {rm.activeRepoId && (
        <CompareSnapshotsModal
          open={compareOpen}
          onClose={() => setCompareOpen(false)}
          repositoryId={rm.activeRepoId}
          snapshots={rm.snapshots}
        />
      )}

      {/* Repository Import Modal */}
      <Modal
        open={importOpen}
        onClose={() => setImportOpen(false)}
        title="Bring Your Codebase Into RepoMind"
        subtitle="Build an intelligent, searchable map of your software architecture. RepoMind never edits your source files."
        maxWidth={600}
      >
        <form className="rm-import-form" onSubmit={handleImportSubmit}>
          <label className="rm-field-label" htmlFor="rm-repo-input">
            HTTPS GitHub URL or Local Folder Path
          </label>
          <input
            id="rm-repo-input"
            type="text"
            className="rm-input"
            value={repoInput}
            onChange={(e) => setRepoInput(e.target.value)}
            placeholder="https://github.com/owner/repo.git  or  C:\path\to\project"
            autoFocus
          />
          <p className="rm-field-hint">
            All AST parsing, dependency extraction, and FTS5 indexing run locally on your backend.
            Gemini keys stay exclusively server-side.
          </p>
          <div className="rm-modal-actions">
            <Button variant="ghost" onClick={() => setImportOpen(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              variant="primary"
              loading={rm.loadingRepo}
              disabled={!repoInput.trim()}
            >
              {rm.loadingRepo ? "Cloning & indexing..." : "Import & Analyze"}
            </Button>
          </div>
        </form>
      </Modal>

      {/* Global Ctrl+K Command Palette */}
      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        navItems={paletteNavItems}
        symbols={rm.symbols}
        tree={rm.tree}
        onNavigate={(id) => setActiveView(id as NavViewId)}
        onSelectSymbol={(sym) => {
          rm.setSelectedSymbolId(sym.id);
          setDepSubView("function");
          setActiveView("dependencies");
        }}
        onSelectFile={(path) => {
          rm.openFileAtLine(path, 1);
          setActiveView("explorer");
        }}
        onTriggerRagSearch={(q) => {
          rm.setSearchQuery(q);
          rm.runSearch(q);
          setActiveView("search");
        }}
      />
    </AppShell>
  );
}
