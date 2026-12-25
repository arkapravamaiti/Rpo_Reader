import { useMemo, useState } from "react";
import {
  Activity,
  Bot,
  GitFork,
  Info,
  Loader2,
  Network,
  Sparkles,
  Trash2,
} from "lucide-react";
import { repomindApi } from "../../services/api";
import type {
  GeminiExplanation,
  GraphNode,
  ImpactAnalysisResult,
  SourceSnippetResponse,
  SymbolDependenciesResponse,
  SymbolDetailsResponse,
} from "../../types/repomind";
import { extractDocstringHint } from "../../utils/syntaxHighlight";
import { Button } from "../ui/Button";

export type ExplorerInspectorTab = "symbol" | "calls" | "graph" | "ai";

interface AiEntry {
  id: string;
  question: string;
  answer: string | null;
  mode: "gemini" | "local" | "error";
  error?: string | null;
  evidence?: GeminiExplanation | null;
}

interface CodeExplorerInspectorProps {
  repositoryId: string;
  snapshotId: string | null;
  geminiEnabled: boolean;
  symbolDetails: SymbolDetailsResponse | null;
  dependencies: SymbolDependenciesResponse | null;
  impact: ImpactAnalysisResult | null;
  snippet: SourceSnippetResponse | null;
  tab: ExplorerInspectorTab;
  onChangeTab: (tab: ExplorerInspectorTab) => void;
  onSelectSymbolId: (symbolId: string) => void;
  onOpenFileAtLine: (filePath: string, line: number, symbolId?: string | null) => void;
  onOpenArchitectureGraph: (symbolOrModuleId?: string | null) => void;
  onOpenImpactAnalysis: (symbolId: string) => void;
}

const SUGGESTED_QUESTIONS = [
  "What does this function do?",
  "Why is this dependency required?",
  "Where is this function used?",
  "What could break if this changes?",
  "Which tests cover this function?",
  "Explain this module in simple terms.",
];

export function CodeExplorerInspector({
  repositoryId,
  snapshotId,
  geminiEnabled,
  symbolDetails,
  dependencies,
  impact,
  snippet,
  tab,
  onChangeTab,
  onSelectSymbolId,
  onOpenFileAtLine,
  onOpenArchitectureGraph,
  onOpenImpactAnalysis,
}: CodeExplorerInspectorProps) {
  const [aiDraft, setAiDraft] = useState("");
  const [aiLoading, setAiLoading] = useState(false);
  const [aiHistory, setAiHistory] = useState<AiEntry[]>([]);

  const sym = symbolDetails?.symbol ?? null;
  const docstring = useMemo(
    () => extractDocstringHint(symbolDetails?.source),
    [symbolDetails?.source],
  );

  const neighborMap = useMemo(() => {
    const map = new Map<string, GraphNode>();
    for (const n of dependencies?.neighbors ?? []) {
      map.set(n.id, n);
    }
    return map;
  }, [dependencies]);

  const runAiExplain = async (questionOverride?: string) => {
    const targetName = sym?.qualified_name ?? snippet?.file_path ?? "this repository";
    const question =
      questionOverride ??
      `Explain ${targetName} with structured sections: SUMMARY, INPUTS, OUTPUTS, EXECUTION LOGIC, DEPENDENCIES, EDGE CASES, EVIDENCE (file paths + line numbers), and LIMITATIONS.`;
    if (aiLoading) return;
    setAiLoading(true);
    onChangeTab("ai");
    try {
      const searchRes = await repomindApi.searchCode(
        repositoryId,
        `${targetName} ${question}`,
        4000,
        2,
        true,
      );
      if (searchRes.explanation?.enabled && searchRes.explanation.answer) {
        setAiHistory((prev) => [
          ...prev,
          {
            id: `${Date.now()}`,
            question: questionOverride ?? `Explain ${sym?.name ?? targetName}`,
            answer: searchRes.explanation?.answer ?? null,
            mode: "gemini",
            evidence: searchRes.explanation ?? null,
          },
        ]);
      } else {
        // Local deterministic fallback via assistant endpoint (no fabricated claims)
        const localRes = await repomindApi.askAssistant(repositoryId, question, [], 3000);
        setAiHistory((prev) => [
          ...prev,
          {
            id: `${Date.now()}`,
            question: questionOverride ?? `Explain ${sym?.name ?? targetName}`,
            answer: localRes.answer,
            mode: localRes.mode === "gemini" ? "gemini" : "local",
            error: searchRes.explanation?.error ?? null,
          },
        ]);
      }
    } catch (err) {
      setAiHistory((prev) => [
        ...prev,
        {
          id: `${Date.now()}`,
          question: questionOverride ?? `Explain ${sym?.name ?? targetName}`,
          answer: null,
          mode: "error",
          error: err instanceof Error ? err.message : String(err),
        },
      ]);
    } finally {
      setAiLoading(false);
    }
  };

  return (
    <aside className="ce-inspector" aria-label="Symbol and code inspector">
      <div className="rm-inspector-tabs" role="tablist" aria-label="Code inspector tabs">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "symbol"}
          className={`rm-inspector-tab ${tab === "symbol" ? "active" : ""}`}
          onClick={() => onChangeTab("symbol")}
        >
          <Info size={12} /> Symbol
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "calls"}
          className={`rm-inspector-tab ${tab === "calls" ? "active" : ""}`}
          onClick={() => onChangeTab("calls")}
        >
          <GitFork size={12} /> Calls
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "graph"}
          className={`rm-inspector-tab ${tab === "graph" ? "active" : ""}`}
          onClick={() => onChangeTab("graph")}
        >
          <Network size={12} /> Graph
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "ai"}
          className={`rm-inspector-tab ${tab === "ai" ? "active" : ""}`}
          onClick={() => onChangeTab("ai")}
        >
          <Bot size={12} /> AI
        </button>
      </div>

      <div className="rm-inspector-body">
        {/* SYMBOL TAB */}
        {tab === "symbol" && (
          <>
            {!sym ? (
              <p className="subtle-text">
                Select a class, function, or method from the tree or file dropdown to inspect its
                signature, docstring, and dependencies.
              </p>
            ) : (
              <>
                <div className="ce-insp-head">
                  <span className={`kind-tag kind-${(sym.symbol_type ?? "function").toLowerCase()}`}>
                    {sym.symbol_type ?? sym.node_kind}
                  </span>
                  <h3 className="ce-insp-title">{sym.name}</h3>
                </div>
                <div className="ce-insp-qname mono">{sym.qualified_name}</div>

                {sym.signature && <pre className="ce-insp-sig mono">{sym.signature}</pre>}

                <div className="rm-kv-list">
                  <div className="rm-kv-row">
                    <span>File</span>
                    <button
                      type="button"
                      className="ce-link-btn mono"
                      onClick={() =>
                        sym.file_path &&
                        onOpenFileAtLine(sym.file_path, sym.start_line ?? 1, sym.id)
                      }
                    >
                      {sym.file_path ?? "—"}
                    </button>
                  </div>
                  <div className="rm-kv-row">
                    <span>Lines</span>
                    <span className="mono">
                      L{sym.start_line ?? 1}–{sym.end_line ?? sym.start_line ?? 1}
                    </span>
                  </div>
                  {sym.parent_class && (
                    <div className="rm-kv-row">
                      <span>Parent Class</span>
                      <span className="mono">{sym.parent_class}</span>
                    </div>
                  )}
                  <div className="rm-kv-row">
                    <span>Snapshot</span>
                    <span className="mono">{snapshotId ? snapshotId.slice(0, 12) : "—"}</span>
                  </div>
                </div>

                {docstring && (
                  <div className="rm-inspector-section">
                    <div className="rm-inspector-section-title">Docstring</div>
                    <p className="ce-insp-doc">{docstring}</p>
                  </div>
                )}

                {symbolDetails && symbolDetails.decorators.length > 0 && (
                  <div className="rm-inspector-section">
                    <div className="rm-inspector-section-title">Decorators</div>
                    <div className="code-tags">
                      {symbolDetails.decorators.map((d) => (
                        <span key={d} className="meta-chip">
                          @{d}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                <div className="rm-inspector-section">
                  <div className="rm-inspector-section-title">Investigation Actions</div>
                  <div className="rm-action-stack">
                    <Button
                      variant="primary"
                      size="sm"
                      icon={<Sparkles size={13} />}
                      onClick={() => runAiExplain()}
                      loading={aiLoading}
                    >
                      Explain With AI
                    </Button>
                    <Button
                      variant="secondary"
                      size="sm"
                      icon={<GitFork size={13} />}
                      onClick={() => onChangeTab("calls")}
                    >
                      Show Call Hierarchy
                    </Button>
                    <Button
                      variant="secondary"
                      size="sm"
                      icon={<Network size={13} />}
                      onClick={() => onOpenArchitectureGraph(sym.id)}
                    >
                      Show in Architecture Graph
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      icon={<Activity size={13} />}
                      onClick={() => onOpenImpactAnalysis(sym.id)}
                    >
                      Analyze Change Impact
                    </Button>
                  </div>
                </div>
              </>
            )}
          </>
        )}

        {/* CALL HIERARCHY TAB */}
        {tab === "calls" && (
          <>
            <div className="ce-insp-note">
              Static call extraction (AST-confirmed edges). Not a runtime execution trace.
            </div>

            {!dependencies ? (
              <p className="subtle-text">Select a symbol to inspect callers and callees.</p>
            ) : (
              <>
                <div className="rm-inspector-section">
                  <div className="rm-inspector-section-title">
                    Callers / Incoming ({dependencies.incoming.length})
                  </div>
                  {dependencies.incoming.length === 0 ? (
                    <p className="subtle-text">No direct callers recorded.</p>
                  ) : (
                    <div className="rm-edge-list">
                      {dependencies.incoming.map((edge) => {
                        const caller = neighborMap.get(edge.source_id);
                        return (
                          <button
                            key={edge.id}
                            type="button"
                            className="rm-edge-item"
                            onClick={() => {
                              if (caller?.file_path) {
                                onOpenFileAtLine(
                                  caller.file_path,
                                  edge.evidence_line ?? caller.start_line ?? 1,
                                  caller.id,
                                );
                              } else if (caller) {
                                onSelectSymbolId(caller.id);
                              }
                            }}
                          >
                            <span className="rm-edge-arrow">←</span>
                            <span className="rm-edge-name">{caller?.name ?? edge.source_id}</span>
                            <span className="rm-edge-rel">
                              {edge.relationship}
                              {edge.evidence_line ? ` :${edge.evidence_line}` : ""}
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>

                <div className="rm-inspector-section">
                  <div className="rm-inspector-section-title">
                    Callees / Outgoing ({dependencies.outgoing.length})
                  </div>
                  {dependencies.outgoing.length === 0 ? (
                    <p className="subtle-text">No direct outgoing calls recorded.</p>
                  ) : (
                    <div className="rm-edge-list">
                      {dependencies.outgoing.map((edge) => {
                        const callee = neighborMap.get(edge.target_id);
                        return (
                          <button
                            key={edge.id}
                            type="button"
                            className="rm-edge-item"
                            onClick={() => {
                              if (callee?.file_path) {
                                onOpenFileAtLine(
                                  callee.file_path,
                                  callee.start_line ?? 1,
                                  callee.id,
                                );
                              } else if (callee) {
                                onSelectSymbolId(callee.id);
                              }
                            }}
                          >
                            <span className="rm-edge-arrow">→</span>
                            <span className="rm-edge-name">{callee?.name ?? edge.target_id}</span>
                            <span className="rm-edge-rel">
                              {edge.relationship}
                              {edge.evidence_line ? ` :${edge.evidence_line}` : ""}
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>

                {impact && impact.related_tests.length > 0 && (
                  <div className="rm-inspector-section">
                    <div className="rm-inspector-section-title">
                      Related Tests ({impact.related_tests.length})
                    </div>
                    <div className="rm-edge-list">
                      {impact.related_tests.map((t) => (
                        <button
                          key={t.id}
                          type="button"
                          className="rm-edge-item"
                          onClick={() =>
                            t.file_path
                              ? onOpenFileAtLine(t.file_path, t.start_line ?? 1, t.id)
                              : onSelectSymbolId(t.id)
                          }
                        >
                          <span className="badge badge-emerald">test</span>
                          <span className="rm-edge-name">{t.name}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {dependencies.unresolved_dependencies.length > 0 && (
                  <div className="rm-inspector-section">
                    <div className="rm-inspector-section-title">
                      External / Unresolved ({dependencies.unresolved_dependencies.length})
                    </div>
                    <div className="code-tags">
                      {dependencies.unresolved_dependencies.slice(0, 14).map((edge) => (
                        <span key={edge.id} className="meta-chip">
                          {edge.expression ?? edge.target_id}
                          {edge.evidence_line ? ` :${edge.evidence_line}` : ""}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </>
            )}
          </>
        )}

        {/* GRAPH SYNC TAB */}
        {tab === "graph" && (
          <div className="rm-inspector-section">
            <div className="rm-inspector-section-title">Synchronized Graph Context</div>
            {sym ? (
              <>
                <div className="rm-kv-list">
                  <div className="rm-kv-row">
                    <span>Selected Node</span>
                    <strong className="mono">{sym.name}</strong>
                  </div>
                  <div className="rm-kv-row">
                    <span>Direct Callers</span>
                    <strong>{dependencies?.incoming.length ?? 0}</strong>
                  </div>
                  <div className="rm-kv-row">
                    <span>Direct Callees</span>
                    <strong>{dependencies?.outgoing.length ?? 0}</strong>
                  </div>
                  <div className="rm-kv-row">
                    <span>Impacted Tests</span>
                    <strong>{impact?.related_tests.length ?? 0}</strong>
                  </div>
                </div>
                <div className="rm-action-stack" style={{ marginTop: 12 }}>
                  <Button
                    variant="primary"
                    size="sm"
                    icon={<Network size={13} />}
                    onClick={() => onOpenArchitectureGraph(sym.id)}
                  >
                    Open &amp; Focus in Architecture Graph
                  </Button>
                  <Button
                    variant="secondary"
                    size="sm"
                    icon={<Activity size={13} />}
                    onClick={() => onOpenImpactAnalysis(sym.id)}
                  >
                    Open Change Impact Analysis
                  </Button>
                </div>
              </>
            ) : (
              <p className="subtle-text">Select a symbol to sync with the architecture graph.</p>
            )}
          </div>
        )}

        {/* AI CONTEXT TAB */}
        {tab === "ai" && (
          <div className="ce-ai-pane">
            <div className="ce-ai-context">
              <div className="rm-inspector-section-title">
                Active Context ({geminiEnabled ? "Gemini Backend" : "Local Fallback"})
              </div>
              <div className="ce-ai-ctx-row mono">
                {sym ? sym.qualified_name : snippet?.file_path ?? "Repository"}
              </div>
              {aiHistory.length > 0 && (
                <button
                  type="button"
                  className="ce-clear-btn"
                  onClick={() => setAiHistory([])}
                >
                  <Trash2 size={11} /> Clear context
                </button>
              )}
            </div>

            <div className="ce-ai-suggestions">
              {SUGGESTED_QUESTIONS.map((q) => (
                <button
                  key={q}
                  type="button"
                  className="ce-ai-chip"
                  disabled={aiLoading}
                  onClick={() => runAiExplain(q)}
                >
                  {q}
                </button>
              ))}
            </div>

            <form
              className="ce-ai-form"
              onSubmit={(e) => {
                e.preventDefault();
                const q = aiDraft.trim();
                if (!q) return;
                setAiDraft("");
                runAiExplain(q);
              }}
            >
              <input
                type="text"
                className="rm-input"
                value={aiDraft}
                onChange={(e) => setAiDraft(e.target.value)}
                placeholder="Ask about this symbol or file..."
                aria-label="Ask AI about selected code"
              />
              <Button type="submit" variant="primary" size="sm" loading={aiLoading} disabled={!aiDraft.trim()}>
                Ask
              </Button>
            </form>

            {aiLoading && (
              <div className="ce-search-status">
                <Loader2 size={13} className="spin" /> Retrieving bounded evidence...
              </div>
            )}

            <div className="ce-ai-turns">
              {aiHistory.map((item) => (
                <div key={item.id} className="ce-ai-turn">
                  <div className="ce-ai-q">{item.question}</div>
                  <span
                    className={`badge ${
                      item.mode === "gemini"
                        ? "badge-emerald"
                        : item.mode === "error"
                          ? "badge-rose"
                          : "badge-cobalt"
                    }`}
                  >
                    {item.mode === "gemini" ? "Gemini RAG" : item.mode === "error" ? "Error" : "Local Synthesis"}
                  </span>
                  {item.error && <div className="ce-diff-error">{item.error}</div>}
                  {item.answer && <pre className="ce-ai-answer">{item.answer}</pre>}
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </aside>
  );
}
