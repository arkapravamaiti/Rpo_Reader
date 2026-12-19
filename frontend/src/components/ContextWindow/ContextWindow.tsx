import { useMemo, useState } from "react";
import { Check, Copy, RefreshCw, Sparkles } from "lucide-react";
import type {
  ChangeContextResponse,
  EvidencePack,
  ModuleDetailsResponse,
  RankedSymbol,
  SuggestionItem,
  SymbolDependenciesResponse,
  SymbolDetailsResponse,
} from "../../types/repomind";

interface ContextWindowProps {
  query: string;
  onChangeQuery: (q: string) => void;
  tokenBudget: number;
  onChangeTokenBudget: (budget: number) => void;
  onRunSearch: (overrideQuery?: string) => void;
  searching: boolean;
  suggestions: SuggestionItem[];
  results: RankedSymbol[];
  evidencePack: EvidencePack | null;
  symbolDetails: SymbolDetailsResponse | null;
  dependencies: SymbolDependenciesResponse | null;
  moduleDetails: ModuleDetailsResponse | null;
  changeContext: ChangeContextResponse | null;
  onRefreshUpdates: () => void;
  syncing: boolean;
  onJumpToCitation: (filePath: string, line: number) => void;
  onSelectSymbolId: (symbolId: string) => void;
}

function buildExternalAgentMarkdown(
  pack: EvidencePack | null,
  symbolDetails: SymbolDetailsResponse | null,
  dependencies: SymbolDependenciesResponse | null,
  moduleDetails: ModuleDetailsResponse | null,
  changeContext: ChangeContextResponse | null,
): string {
  const lines: string[] = [
    "# RepoMind AI — Context Handoff for External Coding Agent",
    `Snapshot: ${symbolDetails?.snapshot_id ?? pack?.snapshot_id ?? changeContext?.snapshot_id ?? "none"} (${changeContext?.index_status ?? "READY"})`,
    "",
  ];

  if (changeContext) {
    lines.push("## Exact Repository Updates & Change Context");
    if (changeContext.git_changes.length > 0) {
      for (const chg of changeContext.git_changes) {
        const lineInfo = chg.changed_lines.length > 0
          ? ` lines ${chg.changed_lines.map(([s, e]) => `${s}-${e}`).join(", ")}`
          : "";
        lines.push(`- [${chg.status.toUpperCase()}] ${chg.path}${lineInfo}`);
      }
    } else if (changeContext.recent_events.length > 0) {
      for (const ev of changeContext.recent_events.slice(0, 8)) {
        lines.push(`- [${ev.change_type}] ${ev.file_path}: ${ev.summary ?? "Updated"}`);
      }
    } else {
      lines.push("- Working tree clean (no uncommitted edits since active snapshot).");
    }
    if (changeContext.changed_symbols.length > 0) {
      lines.push(
        `Changed symbols: ${changeContext.changed_symbols.map((s) => s.qualified_name).join(", ")}`,
      );
    }
    if (changeContext.affected_symbols.length > 0) {
      lines.push(
        `Impacted callers/symbols: ${changeContext.affected_symbols.map((s) => s.qualified_name).join(", ")}`,
      );
    }
    lines.push("");
  }

  if (symbolDetails && dependencies) {
    const sym = symbolDetails.symbol;
    lines.push(`## Focused Function: ${sym.qualified_name} (${sym.file_path}:${sym.start_line}-${sym.end_line})`);
    if (symbolDetails.source) {
      lines.push("```python", symbolDetails.source, "```");
    }
    const neighborMap = new Map(dependencies.neighbors.map((n) => [n.id, n]));
    if (dependencies.incoming.length > 0) {
      lines.push("### Direct Incoming Callers");
      for (const e of dependencies.incoming) {
        const n = neighborMap.get(e.source_id);
        lines.push(`- ${n?.qualified_name ?? e.source_id} (${e.evidence_file_path}:${e.evidence_line})`);
      }
    }
    if (dependencies.outgoing.length > 0) {
      lines.push("### Direct Outgoing Callees");
      for (const e of dependencies.outgoing) {
        const n = neighborMap.get(e.target_id);
        lines.push(`- ${n?.qualified_name ?? e.target_id} (${e.evidence_file_path}:${e.evidence_line})`);
      }
    }
    lines.push("");
  } else if (moduleDetails) {
    lines.push(`## Focused Module: ${moduleDetails.module.file_path ?? moduleDetails.module.qualified_name}`);
    lines.push(`Functions: ${moduleDetails.symbols.map((s) => s.name).join(", ")}`);
    lines.push("");
  }

  if (pack) {
    lines.push(`## Graph RAG EvidencePack (Query: "${pack.query}")`);
    lines.push(`Tokens: ${pack.estimated_tokens} / ${pack.token_budget}`);
    for (const root of pack.root_symbols) {
      lines.push(`### Root: ${root.qualified_name} (${root.file_path}:${root.start_line}-${root.end_line})`);
      if (root.source) lines.push("```python", root.source, "```");
    }
    if (pack.relevant_tests.length > 0) {
      lines.push("### Related Tests");
      for (const t of pack.relevant_tests) {
        lines.push(`- ${t.qualified_name} (${t.file_path}:${t.start_line})`);
      }
    }
  }

  return lines.join("\n");
}

export function ContextWindow({
  query,
  onChangeQuery,
  tokenBudget,
  onChangeTokenBudget,
  onRunSearch,
  searching,
  suggestions,
  results,
  evidencePack,
  symbolDetails,
  dependencies,
  moduleDetails,
  changeContext,
  onRefreshUpdates,
  syncing,
  onJumpToCitation,
  onSelectSymbolId,
}: ContextWindowProps) {
  const [viewMode, setViewMode] = useState<"readable" | "json">("readable");
  const [copiedMode, setCopiedMode] = useState<"prompt" | "json" | null>(null);

  const neighborMap = useMemo(() => {
    const map = new Map<string, string>();
    if (dependencies) {
      for (const n of dependencies.neighbors) {
        map.set(n.id, n.qualified_name);
      }
    }
    return map;
  }, [dependencies]);

  const mcpHandoffPayload = useMemo(
    () => ({
      snapshot_id: symbolDetails?.snapshot_id ?? evidencePack?.snapshot_id ?? changeContext?.snapshot_id ?? null,
      index_status: changeContext?.index_status ?? evidencePack?.index_status ?? "READY",
      focused_symbol: symbolDetails
        ? {
            qualified_name: symbolDetails.symbol.qualified_name,
            file_path: symbolDetails.symbol.file_path,
            start_line: symbolDetails.symbol.start_line,
            end_line: symbolDetails.symbol.end_line,
            incoming_callers: dependencies?.incoming.map((e) => ({
              caller: neighborMap.get(e.source_id) ?? e.source_id,
              file_path: e.evidence_file_path,
              line: e.evidence_line,
            })) ?? [],
            outgoing_callees: dependencies?.outgoing.map((e) => ({
              callee: neighborMap.get(e.target_id) ?? e.target_id,
              file_path: e.evidence_file_path,
              line: e.evidence_line,
            })) ?? [],
          }
        : null,
      exact_updates: changeContext
        ? {
            git_changes: changeContext.git_changes,
            changed_symbols: changeContext.changed_symbols.map((s) => s.qualified_name),
            affected_symbols: changeContext.affected_symbols.map((s) => s.qualified_name),
            related_tests: changeContext.related_tests.map((s) => s.qualified_name),
            recent_events: changeContext.recent_events,
          }
        : null,
      evidence_pack: evidencePack,
    }),
    [symbolDetails, dependencies, neighborMap, changeContext, evidencePack],
  );

  const handleCopyPrompt = async () => {
    const md = buildExternalAgentMarkdown(
      evidencePack,
      symbolDetails,
      dependencies,
      moduleDetails,
      changeContext,
    );
    await navigator.clipboard.writeText(md);
    setCopiedMode("prompt");
    setTimeout(() => setCopiedMode(null), 1800);
  };

  const handleCopyJson = async () => {
    await navigator.clipboard.writeText(JSON.stringify(mcpHandoffPayload, null, 2));
    setCopiedMode("json");
    setTimeout(() => setCopiedMode(null), 1800);
  };

  const budgetPct = evidencePack
    ? Math.min(100, Math.round((evidencePack.estimated_tokens / evidencePack.token_budget) * 100))
    : 0;

  const hasLiveUpdates = Boolean(
    changeContext &&
      (changeContext.git_changes.length > 0 ||
        changeContext.changed_symbols.length > 0 ||
        changeContext.recent_events.length > 0),
  );

  return (
    <div className="context-window">
      <form
        className="context-search-form"
        onSubmit={(e) => {
          e.preventDefault();
          onRunSearch();
        }}
      >
        <input
          type="text"
          value={query}
          onChange={(e) => onChangeQuery(e.target.value)}
          placeholder="Ask about a function, flow, or bug..."
          aria-label="Graph RAG query"
        />
        <select
          value={tokenBudget}
          onChange={(e) => onChangeTokenBudget(Number(e.target.value))}
          aria-label="Context token budget"
        >
          <option value={1500}>1.5k tok</option>
          <option value={4000}>4k tok</option>
          <option value={8000}>8k tok</option>
        </select>
        <button type="submit" className="btn-primary" disabled={searching || !query.trim()}>
          {searching ? "Searching..." : "Build context"}
        </button>
      </form>

      <div className="handoff-bar">
        <div className="handoff-tabs">
          <button
            type="button"
            className={`pill-btn ${viewMode === "readable" ? "active" : ""}`}
            onClick={() => setViewMode("readable")}
          >
            Agent Context &amp; Updates
          </button>
          <button
            type="button"
            className={`pill-btn ${viewMode === "json" ? "active" : ""}`}
            onClick={() => setViewMode("json")}
          >
            MCP JSON
          </button>
        </div>

        <div className="handoff-actions">
          <button type="button" className="btn-secondary btn-xs" onClick={handleCopyPrompt}>
            {copiedMode === "prompt" ? <Check size={12} /> : <Copy size={12} />}
            <span>{copiedMode === "prompt" ? "Copied" : "Copy prompt"}</span>
          </button>
          <button type="button" className="btn-secondary btn-xs" onClick={handleCopyJson}>
            {copiedMode === "json" ? <Check size={12} /> : <Copy size={12} />}
            <span>{copiedMode === "json" ? "Copied" : "Copy JSON"}</span>
          </button>
        </div>
      </div>

      {viewMode === "json" ? (
        <div className="evidence-scroll">
          <pre className="ctx-json">{JSON.stringify(mcpHandoffPayload, null, 2)}</pre>
        </div>
      ) : (
        <div className="evidence-scroll">
          {/* Exact Updates Box for External AI Tools */}
          <div className="updates-box">
            <div className="updates-header">
              <span className="ctx-title">Exact Updates &amp; AI Sync State</span>
              <button
                type="button"
                className="btn-secondary btn-xs"
                onClick={onRefreshUpdates}
                disabled={syncing}
                title="Scan working tree for edits and update graph snapshot"
              >
                <RefreshCw size={11} className={syncing ? "spin" : ""} />
                <span>{syncing ? "Syncing..." : "Sync updates"}</span>
              </button>
            </div>
            {hasLiveUpdates && changeContext ? (
              <div className="updates-body">
                {changeContext.git_changes.map((chg) => (
                  <div key={chg.path} className="update-line">
                    <span className="badge badge-amber">{chg.status}</span>
                    <span className="ctx-qname">{chg.path}</span>
                    {chg.changed_lines.length > 0 && (
                      <span className="ctx-meta">
                        L{chg.changed_lines.map(([s, e]) => `${s}-${e}`).join(",")}
                      </span>
                    )}
                  </div>
                ))}
                {changeContext.changed_symbols.length > 0 && (
                  <div className="update-summary">
                    Changed symbols:{" "}
                    <strong>
                      {changeContext.changed_symbols.map((s) => s.name).join(", ")}
                    </strong>
                    {changeContext.affected_symbols.length > 0 && (
                      <>
                        {" "}
                        → Impacts:{" "}
                        <strong>
                          {changeContext.affected_symbols.map((s) => s.name).join(", ")}
                        </strong>
                      </>
                    )}
                  </div>
                )}
                {changeContext.recent_events.slice(0, 4).map((ev) => (
                  <div key={ev.id} className="update-line">
                    <span className="badge badge-cobalt">{ev.change_type}</span>
                    <span className="ctx-qname">{ev.file_path}</span>
                    <span className="ctx-meta">{ev.summary ?? "Updated"}</span>
                  </div>
                ))}
              </div>
            ) : (
              <div className="subtle-inline">
                No pending working-tree edits. Active snapshot{" "}
                <strong>{changeContext?.snapshot_id ?? "ready"}</strong> reflects the saved codebase; edit any file and click{" "}
                <strong>Sync updates</strong> to stream diffs to external AI tools.
              </div>
            )}
          </div>

          {suggestions.length > 0 && (
            <div className="suggestions-box-inline">
              <div className="section-heading">
                <Sparkles size={13} />
                <span>Suggested queries &amp; hotspots</span>
              </div>
              <div className="suggestions-list">
                {suggestions.map((item) => (
                  <button
                    key={`${item.title}-${item.query}`}
                    type="button"
                    className="suggestion-chip"
                    onClick={() => {
                      onChangeQuery(item.query);
                      onRunSearch(item.query);
                      if (item.target_symbol) {
                        onSelectSymbolId(item.target_symbol);
                      }
                    }}
                    title={item.query}
                  >
                    <span className={`cat-dot cat-${item.category}`} />
                    <span>{item.title}</span>
                  </button>
                ))}
              </div>
            </div>
          )}

          {dependencies && (
            <div className="ctx-section">
              <div className="ctx-title">
                Connected context for {dependencies.symbol.name} (
                {dependencies.incoming.length} callers · {dependencies.outgoing.length} callees)
              </div>
              {dependencies.incoming.slice(0, 5).map((e) => (
                <button
                  key={e.id}
                  type="button"
                  className="ctx-row"
                  onClick={() => onSelectSymbolId(e.source_id)}
                >
                  <span className="ctx-qname">← {neighborMap.get(e.source_id) ?? e.source_id}</span>
                  <span className="ctx-meta">
                    {e.evidence_file_path}:{e.evidence_line}
                  </span>
                </button>
              ))}
              {dependencies.outgoing.slice(0, 5).map((e) => (
                <button
                  key={e.id}
                  type="button"
                  className="ctx-row"
                  onClick={() => onSelectSymbolId(e.target_id)}
                >
                  <span className="ctx-qname">→ {neighborMap.get(e.target_id) ?? e.target_id}</span>
                  <span className="ctx-meta">
                    {e.evidence_file_path}:{e.evidence_line}
                  </span>
                </button>
              ))}
            </div>
          )}

          {evidencePack && (
            <>
              <div className="budget-row">
                <div>
                  <div className="budget-label">
                    Context budget: <strong>{evidencePack.estimated_tokens}</strong> /{" "}
                    {evidencePack.token_budget} tokens
                    {evidencePack.truncated && <span className="badge badge-amber">truncated</span>}
                  </div>
                  <div className="budget-bar">
                    <div className="budget-fill" style={{ width: `${budgetPct}%` }} />
                  </div>
                </div>
              </div>

              {results.length > 0 && (
                <div className="ctx-section">
                  <div className="ctx-title">Ranked matches ({results.length})</div>
                  {results.slice(0, 5).map((r) => (
                    <button
                      key={r.symbol_id}
                      type="button"
                      className="ctx-row"
                      onClick={() => onSelectSymbolId(r.symbol_id)}
                    >
                      <span className="ctx-qname">{r.qualified_name}</span>
                      <span className="ctx-meta">
                        score {r.score.toFixed(1)} · deg {r.graph_degree}
                      </span>
                    </button>
                  ))}
                </div>
              )}

              {evidencePack.root_symbols.length > 0 && (
                <div className="ctx-section">
                  <div className="ctx-title">Root symbols ({evidencePack.root_symbols.length})</div>
                  {evidencePack.root_symbols.map((sym) => (
                    <div key={sym.symbol_id} className="ctx-card">
                      <button
                        type="button"
                        className="ctx-link"
                        onClick={() => {
                          onSelectSymbolId(sym.symbol_id);
                          if (sym.file_path && sym.start_line) {
                            onJumpToCitation(sym.file_path, sym.start_line);
                          }
                        }}
                      >
                        {sym.qualified_name} ({sym.file_path}:{sym.start_line})
                      </button>
                      {sym.source && <pre className="ctx-code">{sym.source}</pre>}
                    </div>
                  ))}
                </div>
              )}

              {evidencePack.relevant_tests.length > 0 && (
                <div className="ctx-section">
                  <div className="ctx-title">Related tests ({evidencePack.relevant_tests.length})</div>
                  {evidencePack.relevant_tests.map((test) => (
                    <button
                      key={test.symbol_id}
                      type="button"
                      className="ctx-row"
                      onClick={() => onSelectSymbolId(test.symbol_id)}
                    >
                      <span className="ctx-qname">{test.qualified_name}</span>
                      <span className="ctx-meta">
                        {test.file_path}:{test.start_line}
                      </span>
                    </button>
                  ))}
                </div>
              )}

              {evidencePack.source_evidence.length > 0 && (
                <div className="ctx-section">
                  <div className="ctx-title">
                    Source citations ({evidencePack.source_evidence.length})
                  </div>
                  {evidencePack.source_evidence.slice(0, 12).map((ev, idx) => (
                    <button
                      key={`${ev.file_path}-${ev.line}-${idx}`}
                      type="button"
                      className="ctx-row"
                      onClick={() => {
                        if (ev.file_path && ev.line) {
                          onJumpToCitation(ev.file_path, ev.line);
                        }
                      }}
                    >
                      <span className="ctx-qname">
                        {ev.source_qualified_name.split(".").pop()} →{" "}
                        {ev.target_qualified_name.split(".").pop()}
                      </span>
                      <span className="ctx-meta">
                        {ev.file_path}:{ev.line}
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
