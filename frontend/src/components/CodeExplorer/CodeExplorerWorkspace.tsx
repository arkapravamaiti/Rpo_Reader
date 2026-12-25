import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  Clock,
  Code2,
  FileCode2,
  FileText,
  Folder,
  FolderOpen,
  FunctionSquare,
  GitCompare,
  GitFork,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  Search,
  ShieldCheck,
} from "lucide-react";
import { repomindApi } from "../../services/api";
import type {
  GraphNode,
  ImpactAnalysisResult,
  RelationshipType,
  SnapshotRecord,
  SourceSnippetResponse,
  SymbolDependenciesResponse,
  SymbolDetailsResponse,
  SymbolSummaryItem,
  TraversalDirection,
  TreeNode,
} from "../../types/repomind";
import { inferLanguageFromPath } from "../../utils/syntaxHighlight";
import { CodeViewer, type CodeTab } from "../CodeViewer/CodeViewer";
import { FunctionGraph } from "../FunctionGraph/FunctionGraph";
import {
  CodeExplorerInspector,
  type ExplorerInspectorTab,
} from "./CodeExplorerInspector";
import { RepoSearchPanel } from "./RepoSearchPanel";
import { SnapshotSourceDiffPanel } from "./SnapshotSourceDiffPanel";

type LeftTab = "files" | "symbols" | "search";
type CenterMode = "source" | "flow" | "diff";

interface CodeExplorerWorkspaceProps {
  repositoryId: string;
  repositoryName: string;
  commitSha: string | null;
  snapshotId: string | null;
  snapshots: SnapshotRecord[];
  tree: TreeNode[];
  symbols: SymbolSummaryItem[];
  geminiEnabled: boolean;
  sourceSnippet: SourceSnippetResponse | null;
  highlightRange: [number, number] | null;
  symbolDetails: SymbolDetailsResponse | null;
  dependencies: SymbolDependenciesResponse | null;
  impact: ImpactAnalysisResult | null;
  depDirection: TraversalDirection;
  onChangeDepDirection: (dir: TraversalDirection) => void;
  depRelationships: RelationshipType[];
  onToggleDepRelationship: (rel: RelationshipType) => void;
  onOpenFileAtLine: (filePath: string, line: number) => void;
  onSelectSymbolId: (symbolId: string) => void;
  onOpenArchitectureGraph: (symbolOrModuleId?: string | null) => void;
  onOpenImpactAnalysis: (symbolId: string) => void;
}

function collectFilesMeta(nodes: TreeNode[]): {
  count: number;
  languages: string[];
  dirs: string[];
  sizeByPath: Map<string, number | null>;
  langByPath: Map<string, string | null>;
} {
  let count = 0;
  const langs = new Set<string>();
  const dirs: string[] = [];
  const sizeByPath = new Map<string, number | null>();
  const langByPath = new Map<string, string | null>();

  const walk = (list: TreeNode[], depth: number) => {
    for (const node of list) {
      if (node.kind === "directory") {
        if (depth <= 1) dirs.push(node.path);
        walk(node.children, depth + 1);
      } else {
        count++;
        if (node.language && node.language !== "unknown") langs.add(node.language);
        sizeByPath.set(node.path, node.size);
        langByPath.set(node.path, node.language);
      }
    }
  };
  walk(nodes, 0);
  return {
    count,
    languages: Array.from(langs).sort(),
    dirs: dirs.sort(),
    sizeByPath,
    langByPath,
  };
}

function ExplorerTreeBranch({
  node,
  depth,
  selectedFilePath,
  onSelectFile,
}: {
  node: TreeNode;
  depth: number;
  selectedFilePath: string | null;
  onSelectFile: (filePath: string) => void;
}) {
  const [expanded, setExpanded] = useState(depth < 2);

  if (node.kind === "directory") {
    return (
      <div>
        <button
          type="button"
          className="tree-row tree-dir"
          style={{ paddingLeft: `${8 + depth * 12}px` }}
          onClick={() => setExpanded((p) => !p)}
        >
          {expanded ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
          {expanded ? (
            <FolderOpen size={13} className="icon-folder" />
          ) : (
            <Folder size={13} className="icon-folder" />
          )}
          <span className="tree-label">{node.name}</span>
        </button>
        {expanded &&
          node.children.map((child) => (
            <ExplorerTreeBranch
              key={child.path}
              node={child}
              depth={depth + 1}
              selectedFilePath={selectedFilePath}
              onSelectFile={onSelectFile}
            />
          ))}
      </div>
    );
  }

  const isSelected = node.path === selectedFilePath;
  const isPython = node.language === "python";
  const unsupported = node.processable === false;

  return (
    <button
      type="button"
      className={`tree-row tree-file ${isSelected ? "is-selected" : ""}`}
      style={{ paddingLeft: `${22 + depth * 12}px` }}
      onClick={() => onSelectFile(node.path)}
      title={node.path}
    >
      {isPython ? (
        <FileCode2 size={13} className="icon-py" />
      ) : (
        <FileText size={13} className="icon-muted" />
      )}
      <span className="tree-label">{node.name}</span>
      {node.parse_status === "FAILED" && <span className="badge badge-rose">err</span>}
      {unsupported && <span className="ce-unsup-dot" title="Read-only preview (no AST parser)">raw</span>}
    </button>
  );
}

const SYMBOL_BADGE: Record<string, string> = {
  CLASS: "cls",
  FUNCTION: "fn",
  ASYNC_FUNCTION: "async",
  METHOD: "meth",
  ASYNC_METHOD: "a-meth",
};

export function CodeExplorerWorkspace({
  repositoryId,
  repositoryName,
  commitSha,
  snapshotId,
  snapshots,
  tree,
  symbols,
  geminiEnabled,
  sourceSnippet,
  highlightRange,
  symbolDetails,
  dependencies,
  impact,
  depDirection,
  onChangeDepDirection,
  depRelationships,
  onToggleDepRelationship,
  onOpenFileAtLine,
  onSelectSymbolId,
  onOpenArchitectureGraph,
  onOpenImpactAnalysis,
}: CodeExplorerWorkspaceProps) {
  const [leftOpen, setLeftOpen] = useState(true);
  const [rightOpen, setRightOpen] = useState(true);
  const [leftTab, setLeftTab] = useState<LeftTab>("files");
  const [centerMode, setCenterMode] = useState<CenterMode>("source");
  const [inspectorTab, setInspectorTab] = useState<ExplorerInspectorTab>("symbol");

  const [symbolFilter, setSymbolFilter] = useState("");
  const [symbolKindFilter, setSymbolKindFilter] = useState<"all" | "classes" | "functions" | "tests">("all");

  // Multi-file tabs + per-session read-only source cache
  const [openTabs, setOpenTabs] = useState<CodeTab[]>([]);
  const [cachedSnippet, setCachedSnippet] = useState<SourceSnippetResponse | null>(null);
  const [loadingFile, setLoadingFile] = useState(false);
  const sourceCacheRef = useRef<Map<string, SourceSnippetResponse>>(new Map());
  const [recentFiles, setRecentFiles] = useState<string[]>([]);

  const recentStorageKey = `repomind.recentFiles.${repositoryId}`;

  useEffect(() => {
    sourceCacheRef.current.clear();
    setOpenTabs([]);
    setCachedSnippet(null);
    try {
      const saved = localStorage.getItem(recentStorageKey);
      setRecentFiles(saved ? JSON.parse(saved) : []);
    } catch {
      setRecentFiles([]);
    }
  }, [repositoryId, snapshotId, recentStorageKey]);

  const recordRecentAndTab = useCallback(
    (filePath: string) => {
      const norm = filePath.replace(/\\/g, "/");
      const label = norm.split("/").pop() || norm;
      setOpenTabs((prev) => {
        if (prev.some((t) => t.filePath === norm)) return prev;
        return [...prev.slice(-9), { filePath: norm, label }];
      });
      setRecentFiles((prev) => {
        const next = [norm, ...prev.filter((p) => p !== norm)].slice(0, 6);
        try {
          localStorage.setItem(recentStorageKey, JSON.stringify(next));
        } catch {
          // Ignore storage quota errors
        }
        return next;
      });
    },
    [recentStorageKey],
  );

  // Sync incoming external sourceSnippet (e.g., from Dashboard/Graph/CommandPalette)
  useEffect(() => {
    if (!sourceSnippet) return;
    const key = `${repositoryId}:${snapshotId ?? ""}:${sourceSnippet.file_path}`;
    sourceCacheRef.current.set(key, sourceSnippet);
    setCachedSnippet(sourceSnippet);
    recordRecentAndTab(sourceSnippet.file_path);
  }, [sourceSnippet, repositoryId, snapshotId, recordRecentAndTab]);

  const activeSnippet = cachedSnippet ?? sourceSnippet;
  const activeFilePath = activeSnippet?.file_path ?? null;

  const openFile = useCallback(
    async (filePath: string, line = 1, symbolId?: string | null) => {
      const norm = filePath.replace(/\\/g, "/");
      setCenterMode("source");
      recordRecentAndTab(norm);
      if (symbolId) {
        onSelectSymbolId(symbolId);
      }

      const key = `${repositoryId}:${snapshotId ?? ""}:${norm}`;
      const hit = sourceCacheRef.current.get(key);
      if (hit) {
        setCachedSnippet(hit);
        onOpenFileAtLine(norm, line);
        return;
      }

      setLoadingFile(true);
      try {
        const fetched = await repomindApi.getSourceSnippet(repositoryId, norm, 1);
        sourceCacheRef.current.set(key, fetched);
        setCachedSnippet(fetched);
        onOpenFileAtLine(norm, line);
      } catch {
        onOpenFileAtLine(norm, line);
      } finally {
        setLoadingFile(false);
      }
    },
    [repositoryId, snapshotId, recordRecentAndTab, onOpenFileAtLine, onSelectSymbolId],
  );

  const handleCloseTab = useCallback(
    (filePath: string) => {
      setOpenTabs((prev) => {
        const idx = prev.findIndex((t) => t.filePath === filePath);
        const next = prev.filter((t) => t.filePath !== filePath);
        if (activeFilePath === filePath && next.length > 0) {
          const fallback = next[Math.max(0, idx - 1)];
          void openFile(fallback.filePath, 1);
        }
        return next;
      });
    },
    [activeFilePath, openFile],
  );

  const handleSelectSymbol = useCallback(
    (sym: SymbolSummaryItem) => {
      onSelectSymbolId(sym.id);
      recordRecentAndTab(sym.file_path);
      if (sym.file_path !== activeFilePath) {
        void openFile(sym.file_path, sym.start_line, sym.id);
      }
    },
    [onSelectSymbolId, recordRecentAndTab, activeFilePath, openFile],
  );

  const treeMeta = useMemo(() => collectFilesMeta(tree), [tree]);

  const fileSymbols = useMemo(() => {
    if (!activeFilePath) return [];
    return symbols
      .filter((s) => s.file_path === activeFilePath)
      .sort((a, b) => a.start_line - b.start_line);
  }, [symbols, activeFilePath]);

  const filteredSymbols = useMemo(() => {
    const q = symbolFilter.trim().toLowerCase();
    return symbols.filter((s) => {
      if (symbolKindFilter === "classes" && s.symbol_type !== "CLASS") return false;
      if (symbolKindFilter === "functions" && (s.symbol_type === "CLASS" || s.is_test)) return false;
      if (symbolKindFilter === "tests" && !s.is_test) return false;
      if (!q) return true;
      return (
        s.name.toLowerCase().includes(q) ||
        s.qualified_name.toLowerCase().includes(q) ||
        s.file_path.toLowerCase().includes(q)
      );
    });
  }, [symbols, symbolFilter, symbolKindFilter]);

  const activeLanguage = useMemo(() => {
    if (!activeFilePath) return null;
    const known = treeMeta.langByPath.get(activeFilePath);
    if (known && known !== "unknown") return known;
    return inferLanguageFromPath(activeFilePath);
  }, [activeFilePath, treeMeta.langByPath]);

  const activeFileSize = activeFilePath ? treeMeta.sizeByPath.get(activeFilePath) ?? null : null;
  const activeModuleName = symbolDetails?.symbol.qualified_name
    ? symbolDetails.symbol.qualified_name.split(".").slice(0, -1).join(".")
    : null;

  return (
    <div className="ce-workspace">
      {/* Top breadcrumb & mode toolbar */}
      <div className="ce-topbar">
        <div className="ce-topbar-left">
          <button
            type="button"
            className="code-tool-btn"
            onClick={() => setLeftOpen((p) => !p)}
            title={leftOpen ? "Collapse explorer" : "Expand explorer"}
            aria-label={leftOpen ? "Collapse explorer" : "Expand explorer"}
          >
            {leftOpen ? <PanelLeftClose size={15} /> : <PanelLeftOpen size={15} />}
          </button>

          <nav className="ce-breadcrumb" aria-label="Source breadcrumb">
            <span className="ce-crumb-repo">{repositoryName}</span>
            {activeModuleName && (
              <>
                <span className="ce-crumb-sep">/</span>
                <span className="ce-crumb-mod">{activeModuleName}</span>
              </>
            )}
            {activeFilePath && (
              <>
                <span className="ce-crumb-sep">/</span>
                <span className="ce-crumb-file mono">{activeFilePath}</span>
              </>
            )}
            {symbolDetails?.symbol && symbolDetails.symbol.file_path === activeFilePath && (
              <>
                <span className="ce-crumb-sep">/</span>
                <span className="ce-crumb-sym">{symbolDetails.symbol.name}</span>
              </>
            )}
          </nav>
        </div>

        <div className="ce-topbar-right">
          <div className="rm-segmented" role="tablist" aria-label="Code explorer view mode">
            <button
              type="button"
              role="tab"
              aria-selected={centerMode === "source"}
              className={`rm-seg-btn ${centerMode === "source" ? "active" : ""}`}
              onClick={() => setCenterMode("source")}
            >
              <Code2 size={12} /> Source
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={centerMode === "flow"}
              className={`rm-seg-btn ${centerMode === "flow" ? "active" : ""}`}
              onClick={() => setCenterMode("flow")}
            >
              <GitFork size={12} /> Call Flow
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={centerMode === "diff"}
              className={`rm-seg-btn ${centerMode === "diff" ? "active" : ""}`}
              onClick={() => setCenterMode("diff")}
            >
              <GitCompare size={12} /> Diff
            </button>
          </div>

          <button
            type="button"
            className="code-tool-btn"
            onClick={() => setRightOpen((p) => !p)}
            title={rightOpen ? "Collapse inspector" : "Expand inspector"}
            aria-label={rightOpen ? "Collapse inspector" : "Expand inspector"}
          >
            {rightOpen ? <PanelRightClose size={15} /> : <PanelRightOpen size={15} />}
          </button>
        </div>
      </div>

      {/* Main 3-column grid */}
      <div
        className={`ce-body ${leftOpen ? "" : "left-collapsed"} ${rightOpen ? "" : "right-collapsed"}`}
      >
        {/* Left explorer */}
        {leftOpen && (
          <aside className="ce-left" aria-label="Repository files, symbols, and search">
            <div className="ce-left-tabs" role="tablist" aria-label="Explorer panel mode">
              <button
                type="button"
                role="tab"
                aria-selected={leftTab === "files"}
                className={`ce-left-tab ${leftTab === "files" ? "active" : ""}`}
                onClick={() => setLeftTab("files")}
              >
                <Folder size={13} /> Files
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={leftTab === "symbols"}
                className={`ce-left-tab ${leftTab === "symbols" ? "active" : ""}`}
                onClick={() => setLeftTab("symbols")}
              >
                <FunctionSquare size={13} /> Symbols
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={leftTab === "search"}
                className={`ce-left-tab ${leftTab === "search" ? "active" : ""}`}
                onClick={() => setLeftTab("search")}
              >
                <Search size={13} /> Search
              </button>
            </div>

            {leftTab === "files" && (
              <div className="ce-left-scroll">
                <div className="ce-left-meta">{treeMeta.count} files indexed</div>
                {recentFiles.length > 0 && (
                  <div className="ce-recent-box">
                    <div className="ce-recent-title">
                      <Clock size={11} /> Recent
                    </div>
                    {recentFiles.map((fp) => (
                      <button
                        key={fp}
                        type="button"
                        className={`ce-recent-item ${fp === activeFilePath ? "is-selected" : ""}`}
                        onClick={() => void openFile(fp, 1)}
                        title={fp}
                      >
                        {fp.split("/").pop()}
                      </button>
                    ))}
                  </div>
                )}
                {tree.length === 0 ? (
                  <div className="empty-inline">No files indexed yet.</div>
                ) : (
                  tree.map((node) => (
                    <ExplorerTreeBranch
                      key={node.path}
                      node={node}
                      depth={0}
                      selectedFilePath={activeFilePath}
                      onSelectFile={(fp) => void openFile(fp, 1)}
                    />
                  ))
                )}
              </div>
            )}

            {leftTab === "symbols" && (
              <div className="ce-left-symbols">
                <div className="rail-search">
                  <Search size={13} className="icon-muted" />
                  <input
                    type="text"
                    value={symbolFilter}
                    onChange={(e) => setSymbolFilter(e.target.value)}
                    placeholder="Filter symbols..."
                    aria-label="Filter indexed symbols"
                  />
                </div>
                <div className="rail-pills">
                  {(["all", "classes", "functions", "tests"] as const).map((k) => (
                    <button
                      key={k}
                      type="button"
                      className={`pill-btn ${symbolKindFilter === k ? "active" : ""}`}
                      onClick={() => setSymbolKindFilter(k)}
                    >
                      {k}
                    </button>
                  ))}
                </div>
                <div className="ce-left-scroll">
                  {filteredSymbols.length === 0 ? (
                    <div className="empty-inline">No matching AST symbols.</div>
                  ) : (
                    filteredSymbols.slice(0, 300).map((sym) => {
                      const selected = sym.id === symbolDetails?.symbol.id;
                      return (
                        <button
                          key={sym.id}
                          type="button"
                          className={`symbol-item ${selected ? "is-selected" : ""}`}
                          onClick={() => handleSelectSymbol(sym)}
                          title={sym.qualified_name}
                        >
                          <div className="symbol-item-top">
                            <span className={`kind-tag kind-${sym.symbol_type.toLowerCase()}`}>
                              {SYMBOL_BADGE[sym.symbol_type] ?? sym.symbol_type}
                            </span>
                            <span className="symbol-name">{sym.name}</span>
                            <span className="symbol-degree">
                              {sym.caller_count}←·{sym.callee_count}→
                            </span>
                          </div>
                          <div className="symbol-item-sub">
                            {sym.file_path}:{sym.start_line}
                          </div>
                        </button>
                      );
                    })
                  )}
                </div>
              </div>
            )}

            {leftTab === "search" && (
              <RepoSearchPanel
                repositoryId={repositoryId}
                symbols={symbols}
                availableLanguages={treeMeta.languages}
                availableDirectories={treeMeta.dirs}
                onOpenFileAtLine={(fp, ln, sid) => void openFile(fp, ln, sid)}
                onSelectSymbol={handleSelectSymbol}
              />
            )}
          </aside>
        )}

        {/* Center main pane */}
        <div className="ce-center">
          {centerMode === "source" && (
            <CodeViewer
              snippet={activeSnippet}
              symbolDetails={symbolDetails}
              highlightStart={highlightRange?.[0]}
              highlightEnd={highlightRange?.[1]}
              language={activeLanguage}
              fileSizeBytes={activeFileSize}
              fileSymbols={fileSymbols}
              tabs={openTabs}
              onSelectTab={(fp) => void openFile(fp, 1)}
              onCloseTab={handleCloseTab}
              onSelectSymbol={handleSelectSymbol}
              loading={loadingFile}
            />
          )}

          {centerMode === "flow" && (
            <div className="ce-flow-wrap">
              <div className="ce-flow-banner">
                <strong>Static Call Graph</strong> — AST-extracted caller/callee relationships (not a
                control-flow graph or runtime execution trace).
              </div>
              <FunctionGraph
                dependencies={dependencies}
                direction={depDirection}
                onChangeDirection={onChangeDepDirection}
                relationshipTypes={depRelationships}
                onToggleRelationship={onToggleDepRelationship}
                onSelectNode={(node: GraphNode) => {
                  if (node.file_path) {
                    void openFile(node.file_path, node.start_line ?? 1, node.id);
                  } else {
                    onSelectSymbolId(node.id);
                  }
                }}
              />
            </div>
          )}

          {centerMode === "diff" && (
            <SnapshotSourceDiffPanel
              repositoryId={repositoryId}
              snapshots={snapshots}
              filePath={activeFilePath}
              symbolId={symbolDetails?.symbol.id ?? null}
            />
          )}
        </div>

        {/* Right inspector */}
        {rightOpen && (
          <CodeExplorerInspector
            repositoryId={repositoryId}
            snapshotId={snapshotId}
            geminiEnabled={geminiEnabled}
            symbolDetails={symbolDetails}
            dependencies={dependencies}
            impact={impact}
            snippet={activeSnippet}
            tab={inspectorTab}
            onChangeTab={setInspectorTab}
            onSelectSymbolId={onSelectSymbolId}
            onOpenFileAtLine={(fp, ln, sid) => void openFile(fp, ln, sid)}
            onOpenArchitectureGraph={onOpenArchitectureGraph}
            onOpenImpactAnalysis={onOpenImpactAnalysis}
          />
        )}
      </div>

      {/* Bottom 32px status bar */}
      <footer className="ce-statusbar">
        <span>{repositoryName}</span>
        {commitSha && <span className="mono">{commitSha.slice(0, 7)}</span>}
        <span className="mono">snap {snapshotId ? snapshotId.slice(0, 10) : "none"}</span>
        <span>{activeLanguage ?? "—"}</span>
        {activeSnippet && <span>{activeSnippet.total_lines} lines</span>}
        <span className="ce-status-ro">
          <ShieldCheck size={12} /> Read-Only
        </span>
      </footer>
    </div>
  );
}
