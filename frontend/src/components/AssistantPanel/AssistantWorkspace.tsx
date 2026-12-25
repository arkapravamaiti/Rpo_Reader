import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import {
  Activity,
  Bot,
  Check,
  Copy,
  Edit3,
  FileCode2,
  GitCompare,
  GitFork,
  MessageSquarePlus,
  Network,
  RefreshCw,
  Search,
  Send,
  ShieldAlert,
  Sparkles,
  Square,
  Trash2,
  Wrench,
} from "lucide-react";
import { repomindApi } from "../../services/api";
import type {
  AssistantConversationRecord,
  AssistantMessageRecord,
  EvidencePack,
  RepoHealthAudit,
  ValidatedCitation,
  WorkspaceContext,
} from "../../types/repomind";
import { inferLanguageFromPath, tokenizeLine } from "../../utils/syntaxHighlight";
import { Button } from "../ui/Button";

interface AssistantWorkspaceProps {
  repositoryId: string;
  repositoryName: string;
  snapshotId: string | null;
  geminiEnabled: boolean;
  geminiModel: string | null;
  audit: RepoHealthAudit | null;
  workspaceContext: WorkspaceContext | null;
  tokenBudget: number;
  onJumpToCitation: (filePath: string, line: number, symbolId?: string | null) => void;
}

const WORKFLOW_CHIPS: { id: string; label: string; prompt: string; icon: ReactNode }[] = [
  { id: "explain_code", label: "Explain Code", prompt: "Explain the selected code and its main responsibilities.", icon: <Sparkles size={12} /> },
  { id: "trace_flow", label: "Trace Flow", prompt: "Trace the static call flow and data passed between components.", icon: <GitFork size={12} /> },
  { id: "architecture", label: "Architecture", prompt: "Explain the overall architecture and key module dependencies.", icon: <Network size={12} /> },
  { id: "bug_investigation", label: "Bug Hunt", prompt: "Investigate potential root causes or dependency cycles in this area.", icon: <Wrench size={12} /> },
  { id: "change_impact", label: "Change Impact", prompt: "If I modify this component, which callers and files could be affected?", icon: <Activity size={12} /> },
  { id: "security_investigation", label: "Security Leads", prompt: "Scan for static security investigation leads and trust boundaries.", icon: <ShieldAlert size={12} /> },
  { id: "snapshot_comparison", label: "Snapshot Diff", prompt: "Compare what changed between the two most recent snapshots.", icon: <GitCompare size={12} /> },
];

const STARTER_QUESTIONS = [
  "How does this repository handle indexing and storage?",
  "Where is database connectivity configured?",
  "Explain how data moves between the frontend and backend.",
  "Find the root cause of any dependency cycles.",
];

function renderInline(text: string): ReactNode[] {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((p, i) => {
    if (p.startsWith("**") && p.endsWith("**") && p.length > 4) {
      return <strong key={i}>{p.slice(2, -2)}</strong>;
    }
    if (p.startsWith("`") && p.endsWith("`") && p.length > 2) {
      return (
        <code key={i} className="inline-code">
          {p.slice(1, -1)}
        </code>
      );
    }
    return <span key={i}>{p}</span>;
  });
}

function CodeBlock({ code, lang }: { code: string; lang: string }) {
  const [copied, setCopied] = useState(false);
  const resolved = lang || inferLanguageFromPath("a.py");
  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      setTimeout(() => setCopied(false), 1400);
    } catch {
      // Ignore clipboard failure
    }
  };
  return (
    <div className="p5-code-block">
      <div className="p5-code-head">
        <span>{resolved || "code"}</span>
        <button type="button" className="code-tool-btn" onClick={handleCopy} title="Copy code" aria-label="Copy code block">
          {copied ? <Check size={12} /> : <Copy size={12} />}
        </button>
      </div>
      <pre className="p5-code-pre">
        {code.split("\n").map((ln, idx) => (
          <div key={idx}>
            {tokenizeLine(ln, resolved).map((t, j) =>
              t.kind === "plain" ? t.text : <span key={j} className={`syn-${t.kind}`}>{t.text}</span>,
            )}
          </div>
        ))}
      </pre>
    </div>
  );
}

function MarkdownBody({ content }: { content: string }) {
  const blocks = content.split(/```(\w*)\n([\s\S]*?)```/g);
  const nodes: ReactNode[] = [];
  for (let i = 0; i < blocks.length; i += 3) {
    const prose = blocks[i];
    if (prose) {
      prose.split("\n").forEach((line, idx) => {
        if (line.startsWith("### ") || line.startsWith("## ")) {
          nodes.push(
            <h4 key={`${i}-${idx}`} className="asst-h4">
              {renderInline(line.replace(/^#{2,3}\s+/, ""))}
            </h4>,
          );
        } else if (line.startsWith("- ") || line.startsWith("* ")) {
          nodes.push(
            <div key={`${i}-${idx}`} className="asst-bullet">
              • {renderInline(line.slice(2))}
            </div>,
          );
        } else if (line.startsWith("> ")) {
          nodes.push(
            <div key={`${i}-${idx}`} className="p5-blockquote">
              {renderInline(line.slice(2))}
            </div>,
          );
        } else if (!line.trim()) {
          nodes.push(<div key={`${i}-${idx}`} className="asst-spacer" />);
        } else {
          nodes.push(
            <p key={`${i}-${idx}`} className="asst-p">
              {renderInline(line)}
            </p>,
          );
        }
      });
    }
    if (i + 2 < blocks.length) {
      nodes.push(<CodeBlock key={`code-${i}`} lang={blocks[i + 1]} code={blocks[i + 2].replace(/\n$/, "")} />);
    }
  }
  return <>{nodes}</>;
}

export function AssistantWorkspace({
  repositoryId,
  repositoryName,
  snapshotId,
  geminiEnabled,
  geminiModel,
  audit,
  workspaceContext,
  tokenBudget,
  onJumpToCitation,
}: AssistantWorkspaceProps) {
  const [conversations, setConversations] = useState<AssistantConversationRecord[]>([]);
  const [convSearch, setConvSearch] = useState("");
  const [activeConvId, setActiveConvId] = useState<string | null>(null);
  const [messages, setMessages] = useState<AssistantMessageRecord[]>([]);
  const [selectedWorkflow, setSelectedWorkflow] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [statusLabel, setStatusLabel] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameDraft, setRenameDraft] = useState("");
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const [activeCitations, setActiveCitations] = useState<ValidatedCitation[]>([]);
  const [activeEvidence, setActiveEvidence] = useState<EvidencePack | null>(null);
  const [followups, setFollowups] = useState<string[]>([]);
  const [lastTelemetry, setLastTelemetry] = useState<{
    retrievalMs: number;
    generationMs: number;
    tokens: number;
    intent: string;
  } | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const threadEndRef = useRef<HTMLDivElement | null>(null);

  const loadConversations = useCallback(async (searchText?: string) => {
    try {
      const list = await repomindApi.listConversations(repositoryId, searchText);
      setConversations(list);
      return list;
    } catch {
      return [];
    }
  }, [repositoryId]);

  useEffect(() => {
    setActiveConvId(null);
    setMessages([]);
    setActiveCitations([]);
    setActiveEvidence(null);
    setFollowups([]);
    setLastTelemetry(null);
    void loadConversations();
  }, [repositoryId, loadConversations]);

  useEffect(() => {
    const t = setTimeout(() => {
      void loadConversations(convSearch);
    }, 220);
    return () => clearTimeout(t);
  }, [convSearch, loadConversations]);

  useEffect(() => {
    threadEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, sending]);

  const openConversation = async (convId: string) => {
    setErrorMsg(null);
    try {
      const res = await repomindApi.getConversation(repositoryId, convId);
      setActiveConvId(res.conversation.id);
      setMessages(res.messages);
      const lastBot = [...res.messages].reverse().find((m) => m.role === "assistant");
      setActiveCitations(lastBot?.citations ?? []);
      setActiveEvidence(null);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const handleNewConversation = async () => {
    setActiveConvId(null);
    setMessages([]);
    setActiveCitations([]);
    setActiveEvidence(null);
    setFollowups([]);
    setLastTelemetry(null);
    setErrorMsg(null);
  };

  const handleRenameSubmit = async (convId: string) => {
    const nextTitle = renameDraft.trim();
    if (!nextTitle) {
      setRenamingId(null);
      return;
    }
    try {
      await repomindApi.renameConversation(repositoryId, convId, nextTitle);
      setRenamingId(null);
      await loadConversations(convSearch);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const handleDeleteConversation = async (convId: string) => {
    try {
      await repomindApi.deleteConversation(repositoryId, convId);
      if (activeConvId === convId) {
        await handleNewConversation();
      }
      await loadConversations(convSearch);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const handleStop = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setSending(false);
    setStatusLabel("Cancelled");
  };

  const sendQuestion = async (questionText: string, workflowOverride?: string | null) => {
    const q = questionText.trim();
    if (!q || sending) return;
    setErrorMsg(null);
    setSending(true);
    setStatusLabel("Retrieving evidence & generating...");
    const ctrl = new AbortController();
    abortRef.current = ctrl;

    try {
      const res = await repomindApi.chatAssistant(
        {
          repository_id: repositoryId,
          question: q,
          conversation_id: activeConvId,
          workflow: workflowOverride ?? selectedWorkflow,
          context: workspaceContext,
          token_budget: tokenBudget,
          use_gemini: true,
        },
        ctrl.signal,
      );
      setActiveConvId(res.conversation_id);
      setMessages((prev) => [...prev, res.user_message, res.assistant_message]);
      setActiveCitations(res.citations);
      setActiveEvidence(res.evidence_pack);
      setFollowups(res.suggested_followups);
      setLastTelemetry({
        retrievalMs: res.retrieval_ms,
        generationMs: res.generation_ms,
        tokens: res.token_usage_estimated,
        intent: res.intent,
      });
      setStatusLabel("Completed");
      void loadConversations(convSearch);
    } catch (err) {
      if ((err as Error).name === "AbortError") {
        setStatusLabel("Cancelled");
      } else {
        setErrorMsg(err instanceof Error ? err.message : String(err));
        setStatusLabel("Failed");
      }
    } finally {
      abortRef.current = null;
      setSending(false);
    }
  };

  const handleCopyAnswer = async (id: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(id);
      setTimeout(() => setCopiedId(null), 1400);
    } catch {
      // Ignore
    }
  };

  const lastUserMessage = [...messages].reverse().find((m) => m.role === "user");

  return (
    <div className="p5-shell">
      {/* LEFT: Conversation history */}
      <aside className="p5-sidebar" aria-label="Conversation history">
        <div className="p5-sidebar-head">
          <Button variant="primary" size="sm" icon={<MessageSquarePlus size={13} />} onClick={handleNewConversation}>
            New Chat
          </Button>
        </div>

        <div className="p5-conv-search">
          <Search size={13} className="icon-muted" aria-hidden="true" />
          <input
            type="text"
            value={convSearch}
            onChange={(e) => setConvSearch(e.target.value)}
            placeholder="Search conversations..."
            aria-label="Search conversations"
          />
        </div>

        <div className="p5-conv-list">
          {conversations.length === 0 ? (
            <div className="empty-inline">No saved conversations for this repository yet.</div>
          ) : (
            conversations.map((conv) => (
              <div
                key={conv.id}
                className={`p5-conv-item ${conv.id === activeConvId ? "is-active" : ""}`}
              >
                {renamingId === conv.id ? (
                  <form
                    className="p5-rename-form"
                    onSubmit={(e) => {
                      e.preventDefault();
                      void handleRenameSubmit(conv.id);
                    }}
                  >
                    <input
                      type="text"
                      value={renameDraft}
                      onChange={(e) => setRenameDraft(e.target.value)}
                      autoFocus
                      onBlur={() => void handleRenameSubmit(conv.id)}
                    />
                  </form>
                ) : (
                  <button
                    type="button"
                    className="p5-conv-btn"
                    onClick={() => void openConversation(conv.id)}
                    title={conv.title}
                  >
                    <span className="p5-conv-title">{conv.title}</span>
                    <span className="p5-conv-meta">
                      {conv.message_count} msg · {conv.snapshot_id ? conv.snapshot_id.slice(0, 8) : "no snap"}
                    </span>
                  </button>
                )}
                <div className="p5-conv-actions">
                  <button
                    type="button"
                    className="code-tool-btn"
                    title="Rename conversation"
                    aria-label="Rename conversation"
                    onClick={() => {
                      setRenamingId(conv.id);
                      setRenameDraft(conv.title);
                    }}
                  >
                    <Edit3 size={11} />
                  </button>
                  <button
                    type="button"
                    className="code-tool-btn"
                    title="Delete conversation"
                    aria-label="Delete conversation"
                    onClick={() => void handleDeleteConversation(conv.id)}
                  >
                    <Trash2 size={11} />
                  </button>
                </div>
              </div>
            ))
          )}
        </div>
      </aside>

      {/* CENTER: Chat workspace */}
      <section className="p5-main" aria-label="AI Engineering Assistant chat">
        <div className="p5-topbar">
          <div>
            <h2 className="p5-title">AI Engineering Assistant — {repositoryName}</h2>
            <div className="p5-sub">
              {workspaceContext?.symbol_name || workspaceContext?.file_path ? (
                <span className="p5-ctx-pill mono">
                  Context: {workspaceContext.symbol_name ?? workspaceContext.file_path}
                  {workspaceContext.start_line ? `:${workspaceContext.start_line}` : ""}
                </span>
              ) : (
                <span>Repository-wide Graph RAG context (read-only)</span>
              )}
            </div>
          </div>
          <div className="p5-topbar-badges">
            {statusLabel && <span className="badge badge-cobalt">{statusLabel}</span>}
            <span className={`badge ${geminiEnabled ? "badge-emerald" : "badge-amber"}`}>
              {geminiEnabled ? `Gemini (${geminiModel ?? "active"})` : "Local Deterministic"}
            </span>
          </div>
        </div>

        {/* Workflow quick selector */}
        <div className="p5-workflows">
          {WORKFLOW_CHIPS.map((wf) => (
            <button
              key={wf.id}
              type="button"
              className={`p5-wf-chip ${selectedWorkflow === wf.id ? "is-active" : ""}`}
              onClick={() => {
                setSelectedWorkflow((prev) => (prev === wf.id ? null : wf.id));
                if (!draft.trim()) setDraft(wf.prompt);
              }}
              title={wf.prompt}
            >
              {wf.icon}
              <span>{wf.label}</span>
            </button>
          ))}
        </div>

        {errorMsg && <div className="ce-diff-error">{errorMsg}</div>}

        <div className="p5-thread">
          {messages.length === 0 ? (
            <div className="p5-welcome">
              <Bot size={26} className="icon-muted" />
              <h3>Ask anything about {repositoryName}</h3>
              <p>
                Hybrid FTS5 + AST symbol + NetworkX graph retrieval feeds bounded evidence to{" "}
                {geminiEnabled ? "Gemini (backend-only)" : "local deterministic synthesis"} with
                validated citations.
              </p>
              <div className="p5-starters">
                {STARTER_QUESTIONS.map((q) => (
                  <button
                    key={q}
                    type="button"
                    className="suggestion-chip"
                    onClick={() => void sendQuestion(q)}
                  >
                    {q}
                  </button>
                ))}
              </div>
              {audit && (audit.circular_dependencies?.length ?? 0) > 0 && (
                <div className="p5-cycle-alert">
                  {audit.circular_dependencies?.length} circular dependency cycle(s) detected in the
                  active snapshot. Use <strong>Bug Hunt</strong> to inspect them.
                </div>
              )}
            </div>
          ) : (
            messages.map((msg) => (
              <div
                key={msg.id}
                className={`asst-msg ${msg.role === "user" ? "asst-user" : "asst-bot"}`}
              >
                <div className="asst-msg-head">
                  <strong>{msg.role === "user" ? "You" : "RepoMind Assistant"}</strong>
                  <div className="p5-msg-meta">
                    {msg.intent && <span className="meta-chip">{msg.intent}</span>}
                    {msg.mode && (
                      <span className={`badge ${msg.mode === "gemini" ? "badge-emerald" : "badge-cobalt"}`}>
                        {msg.mode === "gemini" ? msg.model ?? "Gemini" : "Local RAG"}
                      </span>
                    )}
                    {msg.role === "assistant" && (
                      <button
                        type="button"
                        className="code-tool-btn"
                        title="Copy answer"
                        aria-label="Copy answer"
                        onClick={() => void handleCopyAnswer(msg.id, msg.content)}
                      >
                        {copiedId === msg.id ? <Check size={12} /> : <Copy size={12} />}
                      </button>
                    )}
                  </div>
                </div>
                <div className="asst-msg-body">
                  {msg.role === "user" ? (
                    <p className="asst-p">{msg.content}</p>
                  ) : (
                    <MarkdownBody content={msg.content} />
                  )}
                </div>
                {msg.role === "assistant" && msg.citations.length > 0 && (
                  <div className="p5-msg-cites">
                    {msg.citations.slice(0, 6).map((c, idx) =>
                      c.verified ? (
                        <button
                          key={`${c.file_path}:${c.start_line}:${idx}`}
                          type="button"
                          className="pill-btn"
                          onClick={() => onJumpToCitation(c.file_path, c.start_line, c.symbol_id)}
                        >
                          <FileCode2 size={11} /> {c.file_path}:{c.start_line}
                        </button>
                      ) : (
                        <span key={`${c.file_path}:${idx}`} className="meta-chip" title={c.verification_note ?? "Unverified"}>
                          {c.file_path}:{c.start_line} (unverified)
                        </span>
                      ),
                    )}
                  </div>
                )}
              </div>
            ))
          )}
          <div ref={threadEndRef} />
        </div>

        {followups.length > 0 && !sending && (
          <div className="p5-followups">
            {followups.map((fq) => (
              <button
                key={fq}
                type="button"
                className="ce-ai-chip"
                onClick={() => void sendQuestion(fq)}
              >
                {fq}
              </button>
            ))}
          </div>
        )}

        <form
          className="p5-input-bar"
          onSubmit={(e) => {
            e.preventDefault();
            const q = draft;
            setDraft("");
            void sendQuestion(q);
          }}
        >
          <input
            type="text"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="Ask about architecture, call flow, impact, bugs, or security leads..."
            aria-label="Ask AI engineering assistant"
          />
          {sending ? (
            <Button variant="secondary" size="sm" icon={<Square size={12} />} onClick={handleStop}>
              Stop
            </Button>
          ) : (
            <>
              {lastUserMessage && (
                <Button
                  variant="ghost"
                  size="sm"
                  icon={<RefreshCw size={12} />}
                  title="Regenerate last answer"
                  onClick={() => void sendQuestion(lastUserMessage.content)}
                >
                  Retry
                </Button>
              )}
              <Button
                type="submit"
                variant="primary"
                size="sm"
                icon={<Send size={13} />}
                disabled={!draft.trim()}
              >
                Send
              </Button>
            </>
          )}
        </form>
      </section>

      {/* RIGHT: Evidence inspector */}
      <aside className="p5-evidence" aria-label="Evidence inspector">
        <div className="p5-ev-head">
          <h3>Evidence Inspector</h3>
          <span className="mono">{snapshotId ? snapshotId.slice(0, 10) : "—"}</span>
        </div>

        <div className="p5-ev-body">
          {lastTelemetry && (
            <div className="rm-kv-list" style={{ marginBottom: 12 }}>
              <div className="rm-kv-row">
                <span>Intent</span>
                <span className="mono">{lastTelemetry.intent}</span>
              </div>
              <div className="rm-kv-row">
                <span>Retrieval</span>
                <span>{lastTelemetry.retrievalMs.toFixed(1)} ms</span>
              </div>
              <div className="rm-kv-row">
                <span>Generation</span>
                <span>{lastTelemetry.generationMs.toFixed(1)} ms</span>
              </div>
              <div className="rm-kv-row">
                <span>Est. Tokens</span>
                <span>
                  {lastTelemetry.tokens} / {tokenBudget}
                </span>
              </div>
            </div>
          )}

          <div className="rm-inspector-section">
            <div className="rm-inspector-section-title">
              Validated Citations ({activeCitations.length})
            </div>
            {activeCitations.length === 0 ? (
              <p className="subtle-text">Ask a question to inspect retrieved source citations.</p>
            ) : (
              <div className="p5-ev-list">
                {activeCitations.map((c, idx) => (
                  <div key={`${c.file_path}:${c.start_line}:${idx}`} className="p5-ev-card">
                    <div className="p5-ev-top">
                      <span className={`badge ${c.verified ? "badge-emerald" : "badge-amber"}`}>
                        {c.evidence_type}
                      </span>
                      <span className="meta-chip">{c.retrieval_source}</span>
                    </div>
                    {c.symbol_name && <div className="p5-ev-sym mono">{c.symbol_name}</div>}
                    {c.verified ? (
                      <button
                        type="button"
                        className="ce-link-btn mono"
                        onClick={() => onJumpToCitation(c.file_path, c.start_line, c.symbol_id)}
                      >
                        {c.file_path} (L{c.start_line}–{c.end_line})
                      </button>
                    ) : (
                      <div className="subtle-text">
                        {c.file_path}:{c.start_line} — {c.verification_note ?? "Unverified"}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>

          {activeEvidence && activeEvidence.root_symbols.length > 0 && (
            <div className="rm-inspector-section">
              <div className="rm-inspector-section-title">
                Context Symbols ({activeEvidence.root_symbols.length})
              </div>
              {activeEvidence.root_symbols.map((s) => (
                <button
                  key={s.symbol_id}
                  type="button"
                  className="p5-ev-sym-btn"
                  onClick={() => s.file_path && onJumpToCitation(s.file_path, s.start_line ?? 1, s.symbol_id)}
                >
                  <strong className="mono">{s.name}</strong>
                  <span>{s.file_path}:{s.start_line}</span>
                </button>
              ))}
            </div>
          )}

          {activeEvidence && activeEvidence.source_evidence.length > 0 && (
            <div className="rm-inspector-section">
              <div className="rm-inspector-section-title">
                Graph Relationships ({activeEvidence.source_evidence.length})
              </div>
              {activeEvidence.source_evidence.slice(0, 10).map((ev, idx) => (
                <div key={idx} className="p5-ev-edge">
                  <span className="mono">{ev.source_qualified_name.split(".").pop()}</span>
                  <span className="p5-ev-rel">[{ev.relationship}]→</span>
                  <span className="mono">{ev.target_qualified_name.split(".").pop()}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      </aside>
    </div>
  );
}
