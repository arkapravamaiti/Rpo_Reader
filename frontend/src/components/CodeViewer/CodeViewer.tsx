import { memo, useEffect, useMemo, useRef, useState } from "react";
import {
  Check,
  ChevronDown,
  ChevronUp,
  Code2,
  Copy,
  FileCode2,
  Minus,
  Plus,
  Search,
  WrapText,
  X,
} from "lucide-react";
import type {
  SourceSnippetResponse,
  SymbolDetailsResponse,
  SymbolSummaryItem,
} from "../../types/repomind";
import { inferLanguageFromPath, tokenizeLine } from "../../utils/syntaxHighlight";

export interface CodeTab {
  filePath: string;
  label: string;
}

interface CodeViewerProps {
  snippet: SourceSnippetResponse | null;
  symbolDetails: SymbolDetailsResponse | null;
  highlightStart?: number | null;
  highlightEnd?: number | null;
  language?: string | null;
  fileSizeBytes?: number | null;
  fileSymbols?: SymbolSummaryItem[];
  tabs?: CodeTab[];
  onSelectTab?: (filePath: string) => void;
  onCloseTab?: (filePath: string) => void;
  onSelectSymbol?: (symbol: SymbolSummaryItem) => void;
  loading?: boolean;
  compact?: boolean;
}

const CodeLineRow = memo(function CodeLineRow({
  lineNo,
  text,
  language,
  isHighlighted,
  isSearchMatch,
  isActiveMatch,
  searchTerm,
  wrap,
}: {
  lineNo: number;
  text: string;
  language: string;
  isHighlighted: boolean;
  isSearchMatch: boolean;
  isActiveMatch: boolean;
  searchTerm: string;
  wrap: boolean;
}) {
  const tokens = useMemo(() => tokenizeLine(text, language), [text, language]);

  const content = useMemo(() => {
    if (!searchTerm || !isSearchMatch) {
      return tokens.map((tok, idx) =>
        tok.kind === "plain" ? (
          tok.text
        ) : (
          <span key={idx} className={`syn-${tok.kind}`}>
            {tok.text}
          </span>
        ),
      );
    }
    const lower = text.toLowerCase();
    const needle = searchTerm.toLowerCase();
    const parts: React.ReactNode[] = [];
    let cursor = 0;
    let found = lower.indexOf(needle, cursor);
    let key = 0;
    while (found !== -1) {
      if (found > cursor) {
        parts.push(<span key={key++}>{text.slice(cursor, found)}</span>);
      }
      parts.push(
        <mark key={key++} className={`code-mark ${isActiveMatch ? "is-active" : ""}`}>
          {text.slice(found, found + needle.length)}
        </mark>,
      );
      cursor = found + needle.length;
      found = lower.indexOf(needle, cursor);
    }
    if (cursor < text.length) {
      parts.push(<span key={key++}>{text.slice(cursor)}</span>);
    }
    return parts;
  }, [tokens, text, searchTerm, isSearchMatch, isActiveMatch]);

  return (
    <div
      data-line={lineNo}
      className={`code-line ${isHighlighted ? "is-highlighted" : ""} ${
        isActiveMatch ? "is-match-active" : isSearchMatch ? "is-match" : ""
      }`}
    >
      <span className="line-no">{lineNo}</span>
      <pre className={`line-text ${wrap ? "is-wrap" : ""}`}>{content}</pre>
    </div>
  );
});

export function CodeViewer({
  snippet,
  symbolDetails,
  highlightStart,
  highlightEnd,
  language,
  fileSizeBytes,
  fileSymbols = [],
  tabs,
  onSelectTab,
  onCloseTab,
  onSelectSymbol,
  loading = false,
  compact = false,
}: CodeViewerProps) {
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const [wrap, setWrap] = useState(false);
  const [fontSize, setFontSize] = useState(compact ? 12 : 13);
  const [findOpen, setFindOpen] = useState(false);
  const [findText, setFindText] = useState("");
  const [activeMatchIdx, setActiveMatchIdx] = useState(0);
  const [jumpInput, setJumpInput] = useState("");
  const [copiedPath, setCopiedPath] = useState(false);
  const [copiedCode, setCopiedCode] = useState(false);

  const lines = useMemo(() => (snippet ? snippet.content.split("\n") : []), [snippet]);
  const startNum = snippet?.start_line ?? 1;
  const resolvedLang = useMemo(
    () => (language && language !== "unknown" ? language : inferLanguageFromPath(snippet?.file_path ?? "")),
    [language, snippet?.file_path],
  );

  const matchLineIndexes = useMemo(() => {
    const q = findText.trim().toLowerCase();
    if (!q || !snippet) return [];
    const hits: number[] = [];
    for (let i = 0; i < lines.length; i++) {
      if (lines[i].toLowerCase().includes(q)) hits.push(i);
    }
    return hits;
  }, [findText, lines, snippet]);

  useEffect(() => {
    setActiveMatchIdx(0);
  }, [findText, snippet?.file_path]);

  // Scroll highlighted symbol/line into view smoothly when navigation changes
  useEffect(() => {
    if (!snippet || highlightStart == null || !scrollRef.current) return;
    const target = scrollRef.current.querySelector(`[data-line="${highlightStart}"]`) as HTMLElement | null;
    if (target) {
      target.scrollIntoView({ block: "center", behavior: "smooth" });
    }
  }, [snippet?.file_path, snippet?.start_line, highlightStart]);

  // Scroll active in-file search match into view
  useEffect(() => {
    if (!findOpen || matchLineIndexes.length === 0 || !scrollRef.current) return;
    const lineNo = startNum + matchLineIndexes[activeMatchIdx % matchLineIndexes.length];
    const target = scrollRef.current.querySelector(`[data-line="${lineNo}"]`) as HTMLElement | null;
    if (target) {
      target.scrollIntoView({ block: "center", behavior: "smooth" });
    }
  }, [activeMatchIdx, findOpen, matchLineIndexes, startNum]);

  const handleCopy = async (text: string, which: "path" | "code") => {
    try {
      await navigator.clipboard.writeText(text);
      if (which === "path") {
        setCopiedPath(true);
        setTimeout(() => setCopiedPath(false), 1400);
      } else {
        setCopiedCode(true);
        setTimeout(() => setCopiedCode(false), 1400);
      }
    } catch {
      // Ignore clipboard error
    }
  };

  const handleJumpLine = (e: React.FormEvent) => {
    e.preventDefault();
    const num = Number.parseInt(jumpInput, 10);
    if (!Number.isFinite(num) || !scrollRef.current) return;
    const target = scrollRef.current.querySelector(`[data-line="${num}"]`) as HTMLElement | null;
    if (target) {
      target.scrollIntoView({ block: "center", behavior: "smooth" });
    }
    setJumpInput("");
  };

  const matchSet = useMemo(() => new Set(matchLineIndexes), [matchLineIndexes]);
  const activeMatchLineIdx =
    matchLineIndexes.length > 0 ? matchLineIndexes[activeMatchIdx % matchLineIndexes.length] : -1;

  if (!snippet) {
    return (
      <div className="panel-empty">
        <Code2 size={22} className="icon-muted" />
        <p>{loading ? "Loading source file..." : "Select a file, symbol, or evidence citation to inspect source lines."}</p>
      </div>
    );
  }

  return (
    <div className="code-viewer">
      {/* Multi-file tabs */}
      {tabs && tabs.length > 0 && onSelectTab && (
        <div className="code-tabs" role="tablist" aria-label="Open files">
          {tabs.map((tab) => {
            const active = tab.filePath === snippet.file_path;
            return (
              <div
                key={tab.filePath}
                role="tab"
                aria-selected={active}
                tabIndex={0}
                className={`code-tab ${active ? "is-active" : ""}`}
                onClick={() => onSelectTab(tab.filePath)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onSelectTab(tab.filePath);
                  }
                }}
                title={tab.filePath}
              >
                <FileCode2 size={12} aria-hidden="true" />
                <span className="code-tab-label">{tab.label}</span>
                {onCloseTab && (
                  <button
                    type="button"
                    className="code-tab-close"
                    aria-label={`Close ${tab.label}`}
                    onClick={(e) => {
                      e.stopPropagation();
                      onCloseTab(tab.filePath);
                    }}
                  >
                    <X size={11} />
                  </button>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* Header bar */}
      <div className="code-header">
        <div className="code-header-left">
          <span className="code-file" title={snippet.file_path}>
            {snippet.file_path}
          </span>
          <span className="code-lang-chip">{resolvedLang}</span>
          <span className="code-lines">
            L{snippet.start_line}–{snippet.end_line}
            {snippet.total_lines > 0 ? ` / ${snippet.total_lines}` : ""}
          </span>
          {fileSizeBytes != null && fileSizeBytes > 0 && (
            <span className="code-size">
              {fileSizeBytes >= 1024 ? `${(fileSizeBytes / 1024).toFixed(1)} KB` : `${fileSizeBytes} B`}
            </span>
          )}
        </div>

        <div className="code-header-actions">
          {!compact && fileSymbols.length > 0 && onSelectSymbol && (
            <select
              className="code-sym-select"
              aria-label="Jump to symbol in file"
              value={
                symbolDetails && symbolDetails.symbol.file_path === snippet.file_path
                  ? symbolDetails.symbol.id
                  : ""
              }
              onChange={(e) => {
                const sym = fileSymbols.find((s) => s.id === e.target.value);
                if (sym) onSelectSymbol(sym);
              }}
            >
              <option value="">Jump to symbol...</option>
              {fileSymbols.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} (L{s.start_line})
                </option>
              ))}
            </select>
          )}

          {!compact && (
            <form className="code-jump-form" onSubmit={handleJumpLine}>
              <input
                type="number"
                min={1}
                max={Math.max(1, snippet.total_lines)}
                className="code-jump-input"
                placeholder="Line #"
                value={jumpInput}
                onChange={(e) => setJumpInput(e.target.value)}
                aria-label="Jump to line number"
              />
            </form>
          )}

          <button
            type="button"
            className={`code-tool-btn ${findOpen ? "is-active" : ""}`}
            onClick={() => setFindOpen((prev) => !prev)}
            title="Search within file"
            aria-label="Search within file"
          >
            <Search size={13} />
          </button>
          <button
            type="button"
            className={`code-tool-btn ${wrap ? "is-active" : ""}`}
            onClick={() => setWrap((prev) => !prev)}
            title="Toggle word wrap"
            aria-label="Toggle word wrap"
          >
            <WrapText size={13} />
          </button>
          {!compact && (
            <>
              <button
                type="button"
                className="code-tool-btn"
                onClick={() => setFontSize((s) => Math.max(11, s - 1))}
                title="Decrease font size"
                aria-label="Decrease font size"
              >
                <Minus size={12} />
              </button>
              <button
                type="button"
                className="code-tool-btn"
                onClick={() => setFontSize((s) => Math.min(18, s + 1))}
                title="Increase font size"
                aria-label="Increase font size"
              >
                <Plus size={12} />
              </button>
            </>
          )}
          <button
            type="button"
            className="code-tool-btn"
            onClick={() => handleCopy(snippet.file_path, "path")}
            title="Copy file path"
            aria-label="Copy file path"
          >
            {copiedPath ? <Check size={13} /> : <Copy size={13} />}
          </button>
          {!compact && (
            <button
              type="button"
              className="code-tool-btn"
              onClick={() => handleCopy(snippet.content, "code")}
              title="Copy file source"
              aria-label="Copy file source"
            >
              {copiedCode ? <Check size={13} /> : <Code2 size={13} />}
            </button>
          )}
        </div>
      </div>

      {/* Find-in-file bar */}
      {findOpen && (
        <div className="code-find-bar">
          <Search size={13} className="icon-muted" aria-hidden="true" />
          <input
            type="text"
            value={findText}
            onChange={(e) => setFindText(e.target.value)}
            placeholder="Find in file..."
            aria-label="Find text in file"
            autoFocus
          />
          <span className="code-find-count">
            {findText.trim()
              ? matchLineIndexes.length === 0
                ? "0 matches"
                : `${(activeMatchIdx % matchLineIndexes.length) + 1} / ${matchLineIndexes.length}`
              : ""}
          </span>
          <button
            type="button"
            className="code-tool-btn"
            disabled={matchLineIndexes.length === 0}
            onClick={() =>
              setActiveMatchIdx(
                (i) => (i - 1 + matchLineIndexes.length) % matchLineIndexes.length,
              )
            }
            aria-label="Previous match"
            title="Previous match"
          >
            <ChevronUp size={13} />
          </button>
          <button
            type="button"
            className="code-tool-btn"
            disabled={matchLineIndexes.length === 0}
            onClick={() => setActiveMatchIdx((i) => (i + 1) % matchLineIndexes.length)}
            aria-label="Next match"
            title="Next match"
          >
            <ChevronDown size={13} />
          </button>
          <button
            type="button"
            className="code-tool-btn"
            onClick={() => {
              setFindOpen(false);
              setFindText("");
            }}
            aria-label="Close find bar"
            title="Close"
          >
            <X size={13} />
          </button>
        </div>
      )}

      {/* Selected symbol metadata ribbon */}
      {symbolDetails && symbolDetails.symbol.file_path === snippet.file_path && (
        <div className="code-meta">
          <div className="code-qname">{symbolDetails.symbol.qualified_name}</div>
          <div className="code-tags">
            {symbolDetails.symbol.symbol_type && (
              <span className="meta-chip">{symbolDetails.symbol.symbol_type}</span>
            )}
            {symbolDetails.decorators.map((d) => (
              <span key={d} className="meta-chip">
                @{d}
              </span>
            ))}
            {symbolDetails.bases.length > 0 && (
              <span className="meta-chip">extends {symbolDetails.bases.join(", ")}</span>
            )}
          </div>
        </div>
      )}

      {/* Source lines */}
      <div
        ref={scrollRef}
        className="code-scroll"
        style={{ fontSize: `${fontSize}px`, lineHeight: 1.6 }}
      >
        {loading && <div className="code-loading-bar">Loading source...</div>}
        {lines.map((line, idx) => {
          const lineNo = startNum + idx;
          const isHighlighted =
            highlightStart != null &&
            lineNo >= highlightStart &&
            lineNo <= (highlightEnd ?? highlightStart);
          return (
            <CodeLineRow
              key={lineNo}
              lineNo={lineNo}
              text={line}
              language={resolvedLang}
              isHighlighted={isHighlighted}
              isSearchMatch={matchSet.has(idx)}
              isActiveMatch={idx === activeMatchLineIdx}
              searchTerm={findOpen ? findText.trim() : ""}
              wrap={wrap}
            />
          );
        })}
      </div>
    </div>
  );
}
