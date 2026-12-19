import { useState } from "react";
import {
  Activity,
  AlertCircle,
  Bot,
  Code2,
  GitBranch,
  GitFork,
  Layers,
  MessageSquareCode,
  RefreshCw,
  ShieldCheck,
  X,
} from "lucide-react";
import { ArchitectureGraph } from "../components/ArchitectureGraph/ArchitectureGraph";
import { AssistantPanel } from "../components/AssistantPanel/AssistantPanel";
import { ChangeTimeline } from "../components/ChangeTimeline/ChangeTimeline";
import { CodeViewer } from "../components/CodeViewer/CodeViewer";
import { ContextWindow } from "../components/ContextWindow/ContextWindow";
import { EvaluationPanel } from "../components/EvaluationPanel/EvaluationPanel";
import { FunctionGraph } from "../components/FunctionGraph/FunctionGraph";
import { ImpactGraph } from "../components/ImpactGraph/ImpactGraph";
import { RepositoryTree } from "../components/RepositoryTree/RepositoryTree";
import { useRepoMind } from "../hooks/useRepoMind";
import type { RelationshipType } from "../types/repomind";

type CenterTab = "architecture" | "function" | "impact" | "assistant" | "changes" | "evaluation";
type RightMode = "context" | "code" | "split";

const EXAMPLE_GITHUB_URL = "https://github.com/Asresh/FDE-projects.git";

export function WorkbenchPage() {
  const rm = useRepoMind();
  const [repoInput, setRepoInput] = useState(EXAMPLE_GITHUB_URL);
  const [centerTab, setCenterTab] = useState<CenterTab>("architecture");
  const [rightMode, setRightMode] = useState<RightMode>("split");

  const handleToggleRel = (rel: RelationshipType) => {
    rm.setDepRelationships((prev) => {
      if (prev.includes(rel)) {
        return prev.length > 1 ? prev.filter((r) => r !== rel) : prev;
      }
      return [...prev, rel];
    });
  };

  const activeRepo = rm.repositories.find((r) => r.id === rm.activeRepoId) ?? null;
  const statusVal = rm.status?.index_status ?? activeRepo?.index_status ?? "PENDING";

  return (
    <div className="workbench-shell">
      <header className="top-bar">
        <div className="brand-block">
          <div className="brand-mark">RM</div>
          <div>
            <div className="brand-title">RepoMind AI</div>
            <div className="brand-sub">Local Graph RAG workbench</div>
          </div>
        </div>

        <form
          className="repo-form"
          onSubmit={(e) => {
            e.preventDefault();
            rm.registerAndIndex(repoInput);
          }}
        >
          <input
            type="text"
            value={repoInput}
            onChange={(e) => setRepoInput(e.target.value)}
            placeholder="Paste GitHub URL (https://github.com/owner/repo.git) or local folder path..."
            aria-label="Repository URL or path"
          />
          <button type="submit" className="btn-primary" disabled={rm.loadingRepo || !repoInput.trim()}>
            {rm.loadingRepo ? "Cloning & indexing..." : "Analyze repository"}
          </button>
        </form>

        <div className="top-controls">
          {rm.repositories.length > 0 && (
            <select
              className="repo-select"
              value={rm.activeRepoId ?? ""}
              onChange={(e) => rm.setActiveRepoId(e.target.value)}
              aria-label="Select repository"
            >
              {rm.repositories.map((repo) => (
                <option key={repo.id} value={repo.id}>
                  {repo.name}
                </option>
              ))}
            </select>
          )}

          {rm.activeRepoId && (
            <>
              <button
                type="button"
                className={`btn-assistant-top ${centerTab === "assistant" ? "active" : ""}`}
                onClick={() => setCenterTab("assistant")}
                title="Open AI Repository Advisor"
              >
                <Bot size={14} />
                <span>{rm.geminiStatus.enabled ? "AI Assistant · Gemini" : "AI Assistant"}</span>
              </button>
              <span className={`status-pill status-${statusVal.toLowerCase()}`}>
                {statusVal}
                {rm.status?.active_snapshot ? ` · v${rm.status.active_snapshot.graph_version}` : ""}
              </span>
              <button
                type="button"
                className="btn-secondary"
                onClick={rm.reindexActive}
                disabled={rm.loadingRepo}
                title="Rebuild full dependency graph"
              >
                <RefreshCw size={14} className={rm.loadingRepo ? "spin" : ""} />
                <span>Refresh</span>
              </button>
            </>
          )}
        </div>
      </header>

      {rm.errorMessage && (
        <div className="error-banner" role="alert">
          <AlertCircle size={15} />
          <span>{rm.errorMessage}</span>
          <button type="button" onClick={() => rm.setErrorMessage(null)} aria-label="Dismiss error">
            <X size={14} />
          </button>
        </div>
      )}

      {!rm.activeRepoId ? (
        <main className="empty-workspace">
          <div className="empty-box">
            <h2>Inspect any Python codebase once, query dependencies in milliseconds</h2>
            <p>
              Paste a GitHub repository URL or local directory path above. RepoMind parses Python ASTs locally,
              maps call and import graphs in NetworkX &amp; SQLite, and builds token-budgeted Graph RAG context windows.
            </p>
            <div className="empty-actions">
              <button
                type="button"
                className="btn-primary"
                disabled={rm.loadingRepo}
                onClick={() => {
                  setRepoInput(EXAMPLE_GITHUB_URL);
                  rm.registerAndIndex(EXAMPLE_GITHUB_URL);
                }}
              >
                {rm.loadingRepo ? "Cloning & indexing..." : `Load sample repo (${EXAMPLE_GITHUB_URL})`}
              </button>
            </div>
          </div>
        </main>
      ) : (
        <div className="workspace-grid">
          <RepositoryTree
            tree={rm.tree}
            symbols={rm.symbols}
            selectedFilePath={rm.sourceSnippet?.file_path ?? null}
            selectedSymbolId={rm.selectedSymbolId}
            onSelectFile={(path) => {
              rm.openFileAtLine(path, 1);
              if (rightMode === "context") setRightMode("split");
            }}
            onSelectSymbol={(sym) => {
              rm.setSelectedSymbolId(sym.id);
              if (centerTab === "architecture" || centerTab === "changes" || centerTab === "evaluation") {
                setCenterTab("function");
              }
            }}
          />

          <main className="center-pane">
            <nav className="center-tabs" aria-label="Graph and analysis views">
              <button
                type="button"
                className={`center-tab ${centerTab === "architecture" ? "active" : ""}`}
                onClick={() => setCenterTab("architecture")}
              >
                <Layers size={14} />
                <span>Architecture</span>
              </button>
              <button
                type="button"
                className={`center-tab ${centerTab === "function" ? "active" : ""}`}
                onClick={() => setCenterTab("function")}
              >
                <GitFork size={14} />
                <span>Function Graph</span>
              </button>
              <button
                type="button"
                className={`center-tab ${centerTab === "impact" ? "active" : ""}`}
                onClick={() => setCenterTab("impact")}
              >
                <Activity size={14} />
                <span>Impact 1–N</span>
              </button>
              <button
                type="button"
                className={`center-tab ${centerTab === "assistant" ? "active" : ""}`}
                onClick={() => setCenterTab("assistant")}
              >
                <Bot size={14} />
                <span>AI Assistant</span>
              </button>
              <button
                type="button"
                className={`center-tab ${centerTab === "changes" ? "active" : ""}`}
                onClick={() => setCenterTab("changes")}
              >
                <GitBranch size={14} />
                <span>Change Timeline</span>
              </button>
              <button
                type="button"
                className={`center-tab ${centerTab === "evaluation" ? "active" : ""}`}
                onClick={() => setCenterTab("evaluation")}
              >
                <ShieldCheck size={14} />
                <span>Evaluation</span>
              </button>
            </nav>

            <div className="center-content">
              {centerTab === "architecture" && (
                <ArchitectureGraph
                  graph={rm.archGraph}
                  includeExternal={rm.includeExternal}
                  onToggleExternal={rm.toggleExternalImports}
                  selectedModuleId={rm.selectedModuleId}
                  moduleDetails={rm.moduleDetails}
                  onSelectModule={(node) => rm.selectModuleNode(node)}
                  onSelectSymbol={(sym) => {
                    rm.setSelectedSymbolId(sym.id);
                    setCenterTab("function");
                  }}
                  onSelectGraphNode={(node) => {
                    rm.selectGraphNode(node);
                    if (node.node_kind === "symbol") setCenterTab("function");
                  }}
                />
              )}
              {centerTab === "function" && (
                <FunctionGraph
                  dependencies={rm.dependencies}
                  direction={rm.depDirection}
                  onChangeDirection={rm.setDepDirection}
                  relationshipTypes={rm.depRelationships}
                  onToggleRelationship={handleToggleRel}
                  onSelectNode={(node) => rm.selectGraphNode(node)}
                />
              )}
              {centerTab === "impact" && (
                <ImpactGraph
                  impact={rm.impact}
                  depth={rm.impactDepth}
                  onChangeDepth={rm.setImpactDepth}
                  direction={rm.impactDirection}
                  onChangeDirection={rm.setImpactDirection}
                  onSelectNode={(node) => rm.selectGraphNode(node)}
                />
              )}
              {centerTab === "assistant" && (
                <AssistantPanel
                  repoName={activeRepo?.name ?? "Repository"}
                  geminiEnabled={rm.geminiStatus.enabled}
                  geminiModel={rm.geminiStatus.model}
                  audit={rm.audit}
                  turns={rm.assistantTurns}
                  asking={rm.askingAssistant}
                  onAsk={rm.askAssistant}
                  onSelectSymbolId={(sid) => {
                    rm.setSelectedSymbolId(sid);
                    setCenterTab("function");
                  }}
                  onJumpToFile={(fp, ln) => {
                    rm.openFileAtLine(fp, ln);
                    if (rightMode === "context") setRightMode("split");
                  }}
                />
              )}
              {centerTab === "changes" && (
                <ChangeTimeline
                  events={rm.changes}
                  syncing={rm.syncing}
                  onSyncNow={rm.syncChanges}
                />
              )}
              {centerTab === "evaluation" && (
                <EvaluationPanel
                  overview={rm.overview}
                  runs={rm.evalRuns}
                  running={rm.evaluating}
                  onRunEvaluation={rm.runEvaluation}
                />
              )}
            </div>
          </main>

          <aside className="right-drawer">
            <div className="drawer-tabs">
              <button
                type="button"
                className={`drawer-tab ${rightMode === "context" ? "active" : ""}`}
                onClick={() => setRightMode("context")}
              >
                <MessageSquareCode size={14} />
                <span>Context Window</span>
              </button>
              <button
                type="button"
                className={`drawer-tab ${rightMode === "code" ? "active" : ""}`}
                onClick={() => setRightMode("code")}
              >
                <Code2 size={14} />
                <span>Code Viewer</span>
              </button>
              <button
                type="button"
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
                      if (centerTab === "architecture") setCenterTab("function");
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
                  />
                </div>
              )}
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}
