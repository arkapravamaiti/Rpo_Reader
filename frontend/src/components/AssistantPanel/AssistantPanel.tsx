import { useState, type ReactNode } from "react";
import { Bot, Send, Sparkles } from "lucide-react";
import type {
  AssistantResponse,
  AuditFindingItem,
  RepoHealthAudit,
} from "../../types/repomind";

export interface AssistantTurn {
  id: string;
  role: "user" | "assistant";
  content: string;
  response?: AssistantResponse;
}

interface AssistantPanelProps {
  repoName: string;
  geminiEnabled: boolean;
  geminiModel: string | null;
  audit: RepoHealthAudit | null;
  turns: AssistantTurn[];
  asking: boolean;
  onAsk: (question: string) => void;
  onSelectSymbolId: (symbolId: string) => void;
  onJumpToFile: (filePath: string, line: number) => void;
}

const STARTER_QUESTIONS = [
  "What does this project do and how is it structured?",
  "How can I improve this project?",
  "How do I improve the evaluation metrics & reduce unresolved calls?",
  "What unused or leftover AI-generated code can be cleaned up?",
  "Which high-impact functions are missing tests?",
];

function renderInlineFormatting(text: string): ReactNode[] {
  const tokens = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return tokens.map((tok, i) => {
    if (tok.startsWith("**") && tok.endsWith("**") && tok.length > 4) {
      return <strong key={i}>{tok.slice(2, -2)}</strong>;
    }
    if (tok.startsWith("`") && tok.endsWith("`") && tok.length > 2) {
      return (
        <code key={i} className="inline-code">
          {tok.slice(1, -1)}
        </code>
      );
    }
    return <span key={i}>{tok}</span>;
  });
}

function renderLines(text: string) {
  return text.split("\n").map((line, idx) => {
    if (line.startsWith("### ") || line.startsWith("## ")) {
      const heading = line.replace(/^#{2,3}\s+/, "");
      return (
        <h4 key={idx} className="asst-h4">
          {renderInlineFormatting(heading)}
        </h4>
      );
    }
    if (line.startsWith("- ") || line.startsWith("* ")) {
      return (
        <div key={idx} className="asst-bullet">
          • {renderInlineFormatting(line.slice(2))}
        </div>
      );
    }
    if (!line.trim()) {
      return <div key={idx} className="asst-spacer" />;
    }
    return (
      <p key={idx} className="asst-p">
        {renderInlineFormatting(line)}
      </p>
    );
  });
}

export function AssistantPanel({
  repoName,
  geminiEnabled,
  geminiModel,
  audit,
  turns,
  asking,
  onAsk,
  onSelectSymbolId,
  onJumpToFile,
}: AssistantPanelProps) {
  const [draft, setDraft] = useState("");

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const q = draft.trim();
    if (!q || asking) return;
    setDraft("");
    onAsk(q);
  };

  const handleClickFinding = (f: AuditFindingItem) => {
    if (f.symbol_id) {
      onSelectSymbolId(f.symbol_id);
    } else if (f.file_path && f.line) {
      onJumpToFile(f.file_path, f.line);
    }
  };

  return (
    <div className="assistant-stage">
      <div className="panel-toolbar">
        <div>
          <h3>AI Repository Advisor — {repoName}</h3>
          <p className="subtle-text">
            Answers questions on project improvements, evaluation metrics, unresolved calls, and unused/leftover code using live graph &amp; AST evidence.
          </p>
        </div>
        <span className={`badge ${geminiEnabled ? "badge-emerald" : "badge-cobalt"}`}>
          {geminiEnabled ? `Gemini (${geminiModel ?? "active"})` : "Local Engine"}
        </span>
      </div>

      {audit && (
        <div className="audit-strip">
          <div className="audit-stat">
            <span className="audit-label">Unused / 0-caller symbols</span>
            <strong className={audit.unused_symbols.length > 0 ? "text-amber" : "text-emerald"}>
              {audit.unused_symbols.length}
            </strong>
          </div>
          <div className="audit-stat">
            <span className="audit-label">Untested hotspots</span>
            <strong className={audit.untested_hotspots.length > 0 ? "text-cobalt" : "text-emerald"}>
              {audit.untested_hotspots.length}
            </strong>
          </div>
          <div className="audit-stat">
            <span className="audit-label">Resolution Coverage</span>
            <strong className="text-emerald">
              {((audit.unresolved_breakdown.resolution_coverage ?? 1) * 100).toFixed(1)}%
            </strong>
          </div>
          <div className="audit-stat">
            <span className="audit-label">Unresolved (stdlib / external / dyn)</span>
            <strong>
              {audit.unresolved_breakdown.builtin_or_stdlib_calls} /{" "}
              {audit.unresolved_breakdown.external_sdk_calls ?? 0} /{" "}
              <span className="text-amber">
                {(audit.unresolved_breakdown.dynamic_dispatch_calls ?? 0) +
                  (audit.unresolved_breakdown.unresolved_project_calls ??
                    audit.unresolved_breakdown.dynamic_or_attribute_calls)}
              </span>
            </strong>
          </div>
          <div className="audit-stat">
            <span className="audit-label">Cycles / Arch / Complexity</span>
            <strong>
              <span className={(audit.circular_dependencies?.length ?? 0) > 0 ? "text-amber" : "text-emerald"}>
                {audit.circular_dependencies?.length ?? 0}
              </span>{" "}
              / {audit.architecture_findings?.length ?? 0} / {audit.complexity_hotspots.length}
            </strong>
          </div>
        </div>
      )}

      {audit && (audit.circular_dependencies?.length ?? 0) > 0 && (
        <div className="asst-findings">
          <div className="ctx-title">
            Circular Dependencies Detected ({audit.circular_dependencies?.length})
          </div>
          {(audit.circular_dependencies ?? []).slice(0, 4).map((cyc, idx) => (
            <button
              key={`${cyc.cycle_path}-${idx}`}
              type="button"
              className="asst-finding-card"
              onClick={() => cyc.files[0] && onJumpToFile(cyc.files[0], 1)}
            >
              <div className="asst-finding-top">
                <span className="badge badge-amber">{cyc.cycle_kind}</span>
                <strong>{cyc.cycle_path}</strong>
              </div>
              <div className="asst-finding-detail">
                {cyc.explanation} Fix: {cyc.recommended_fix}
              </div>
            </button>
          ))}
        </div>
      )}

      <div className="asst-starters">
        <div className="section-heading">
          <Sparkles size={13} />
          <span>Ask about improvements, parameters, or cleanup</span>
        </div>
        <div className="suggestions-list">
          {STARTER_QUESTIONS.map((q) => (
            <button
              key={q}
              type="button"
              className="suggestion-chip"
              disabled={asking}
              onClick={() => onAsk(q)}
            >
              {q}
            </button>
          ))}
        </div>
      </div>

      <div className="asst-thread">
        {turns.length === 0 ? (
          <div className="canvas-empty">
            <Bot size={24} className="icon-muted" />
            <h3>Ask RepoMind Assistant about {repoName}</h3>
            <p>
              Click any question above or type your own below to inspect dead/unused code, understand evaluation metrics, or get targeted refactoring advice.
            </p>
          </div>
        ) : (
          turns.map((turn) => (
            <div
              key={turn.id}
              className={`asst-msg ${turn.role === "user" ? "asst-user" : "asst-bot"}`}
            >
              <div className="asst-msg-head">
                <strong>{turn.role === "user" ? "You" : "RepoMind Assistant"}</strong>
                {turn.response && (
                  <span className={`badge ${turn.response.mode === "gemini" ? "badge-emerald" : "badge-cobalt"}`}>
                    {turn.response.mode === "gemini" ? "Gemini + Graph" : "Local Graph Audit"}
                  </span>
                )}
              </div>

              <div className="asst-msg-body">{renderLines(turn.content)}</div>

              {turn.response && turn.response.findings.length > 0 && (
                <div className="asst-findings">
                  <div className="ctx-title">Actionable findings ({turn.response.findings.length})</div>
                  {turn.response.findings.map((f, idx) => (
                    <button
                      key={`${f.title}-${idx}`}
                      type="button"
                      className="asst-finding-card"
                      onClick={() => handleClickFinding(f)}
                    >
                      <div className="asst-finding-top">
                        <span className={`badge badge-${f.severity === "warning" ? "amber" : f.severity === "action" ? "cobalt" : "emerald"}`}>
                          {f.category}
                        </span>
                        <strong>{f.title}</strong>
                        {f.file_path && (
                          <span className="ctx-meta">
                            {f.file_path}:{f.line ?? 1}
                          </span>
                        )}
                      </div>
                      <div className="asst-finding-detail">
                        {f.detail}
                        {f.recommended_fix ? ` Suggested fix: ${f.recommended_fix}` : ""}
                      </div>
                    </button>
                  ))}
                </div>
              )}

              {turn.response && turn.response.citations.length > 0 && (
                <div className="asst-followups">
                  {turn.response.citations.slice(0, 6).map((c, idx) => (
                    <button
                      key={`${c.file_path}-${c.line}-${idx}`}
                      type="button"
                      className="pill-btn"
                      onClick={() => c.file_path && onJumpToFile(c.file_path, c.line ?? 1)}
                    >
                      {c.source_qualified_name.split(".").pop()} → {c.target_qualified_name.split(".").pop()} ({c.file_path}:{c.line ?? 1})
                    </button>
                  ))}
                </div>
              )}

              {turn.response && turn.response.suggested_followups.length > 0 && (
                <div className="asst-followups">
                  {turn.response.suggested_followups.map((fq) => (
                    <button
                      key={fq}
                      type="button"
                      className="pill-btn"
                      disabled={asking}
                      onClick={() => onAsk(fq)}
                    >
                      {fq}
                    </button>
                  ))}
                </div>
              )}
            </div>
          ))
        )}
      </div>

      <form className="asst-input-bar" onSubmit={handleSubmit}>
        <input
          type="text"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="Ask how to improve metrics, remove unused AI code, reduce unresolved calls..."
          aria-label="Ask AI repository assistant"
        />
        <button type="submit" className="btn-primary" disabled={asking || !draft.trim()}>
          <Send size={14} />
          <span>{asking ? "Analyzing..." : "Ask assistant"}</span>
        </button>
      </form>
    </div>
  );
}
