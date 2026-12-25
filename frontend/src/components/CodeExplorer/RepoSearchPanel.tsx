import { useEffect, useMemo, useState } from "react";
import { Loader2, Search, X } from "lucide-react";
import { repomindApi } from "../../services/api";
import type {
  RankedSymbol,
  SymbolSummaryItem,
  TextSearchMatch,
} from "../../types/repomind";

type SearchMode = "text" | "symbol" | "semantic";

interface RepoSearchPanelProps {
  repositoryId: string;
  symbols: SymbolSummaryItem[];
  availableLanguages: string[];
  availableDirectories: string[];
  onOpenFileAtLine: (filePath: string, line: number, symbolId?: string | null) => void;
  onSelectSymbol: (symbol: SymbolSummaryItem) => void;
}

function renderHighlightedLine(text: string, start: number, end: number) {
  if (start < 0 || end <= start || start >= text.length) return text;
  return (
    <>
      {text.slice(0, start)}
      <mark className="code-mark is-active">{text.slice(start, Math.min(end, text.length))}</mark>
      {text.slice(Math.min(end, text.length))}
    </>
  );
}

export function RepoSearchPanel({
  repositoryId,
  symbols,
  availableLanguages,
  availableDirectories,
  onOpenFileAtLine,
  onSelectSymbol,
}: RepoSearchPanelProps) {
  const [mode, setMode] = useState<SearchMode>("text");
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [language, setLanguage] = useState("");
  const [directory, setDirectory] = useState("");
  const [extension, setExtension] = useState("");
  const [symbolType, setSymbolType] = useState("");

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [textMatches, setTextMatches] = useState<TextSearchMatch[]>([]);
  const [truncated, setTruncated] = useState(false);
  const [semanticHits, setSemanticHits] = useState<RankedSymbol[]>([]);

  useEffect(() => {
    const t = setTimeout(() => setDebouncedQuery(query.trim()), 260);
    return () => clearTimeout(t);
  }, [query]);

  // Exact text search (backend safe read-only substring scan)
  useEffect(() => {
    if (mode !== "text") return;
    if (debouncedQuery.length < 2) {
      setTextMatches([]);
      setTruncated(false);
      setError(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    repomindApi
      .textSearch(repositoryId, debouncedQuery, {
        language: language || undefined,
        directory: directory || undefined,
        extension: extension || undefined,
        limit: 80,
      })
      .then((res) => {
        if (!cancelled) {
          setTextMatches(res.matches);
          setTruncated(res.truncated);
        }
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [repositoryId, mode, debouncedQuery, language, directory, extension]);

  // Semantic / FTS5 Graph RAG retrieval
  useEffect(() => {
    if (mode !== "semantic") return;
    if (debouncedQuery.length < 2) {
      setSemanticHits([]);
      setError(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    repomindApi
      .searchCode(repositoryId, debouncedQuery, 2500, 2, false)
      .then((res) => {
        if (!cancelled) setSemanticHits(res.results);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [repositoryId, mode, debouncedQuery]);

  // Local AST symbol search
  const symbolMatches = useMemo(() => {
    if (mode !== "symbol") return [];
    const needle = debouncedQuery.toLowerCase();
    return symbols
      .filter((s) => {
        if (symbolType && s.symbol_type !== symbolType) return false;
        if (directory && !s.file_path.startsWith(`${directory}/`) && s.file_path !== directory) {
          return false;
        }
        if (extension && !s.file_path.toLowerCase().endsWith(extension.toLowerCase())) {
          return false;
        }
        if (!needle) return false;
        return (
          s.name.toLowerCase().includes(needle) ||
          s.qualified_name.toLowerCase().includes(needle) ||
          s.file_path.toLowerCase().includes(needle)
        );
      })
      .slice(0, 80);
  }, [mode, debouncedQuery, symbols, symbolType, directory, extension]);

  return (
    <div className="ce-search-panel">
      <div className="rm-segmented ce-search-modes">
        <button
          type="button"
          className={`rm-seg-btn ${mode === "text" ? "active" : ""}`}
          onClick={() => setMode("text")}
          title="Exact substring match across safe repository files"
        >
          Text
        </button>
        <button
          type="button"
          className={`rm-seg-btn ${mode === "symbol" ? "active" : ""}`}
          onClick={() => setMode("symbol")}
          title="AST-indexed classes, functions, and methods"
        >
          Symbol
        </button>
        <button
          type="button"
          className={`rm-seg-btn ${mode === "semantic" ? "active" : ""}`}
          onClick={() => setMode("semantic")}
          title="FTS5 BM25 + Graph RAG ranked retrieval"
        >
          RAG / FTS5
        </button>
      </div>

      <div className="rail-search">
        <Search size={13} className="icon-muted" aria-hidden="true" />
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={
            mode === "text"
              ? "Exact code text..."
              : mode === "symbol"
                ? "Symbol or class name..."
                : "Ask/search code concepts..."
          }
          aria-label="Repository search query"
        />
        {query && (
          <button
            type="button"
            className="code-tool-btn"
            onClick={() => setQuery("")}
            aria-label="Clear search"
          >
            <X size={12} />
          </button>
        )}
      </div>

      <div className="ce-search-filters">
        {mode === "text" && availableLanguages.length > 0 && (
          <select
            className="ce-filter-select"
            value={language}
            onChange={(e) => setLanguage(e.target.value)}
            aria-label="Filter by language"
          >
            <option value="">All langs</option>
            {availableLanguages.map((lang) => (
              <option key={lang} value={lang}>
                {lang}
              </option>
            ))}
          </select>
        )}
        {mode === "symbol" && (
          <select
            className="ce-filter-select"
            value={symbolType}
            onChange={(e) => setSymbolType(e.target.value)}
            aria-label="Filter by symbol type"
          >
            <option value="">All types</option>
            <option value="CLASS">CLASS</option>
            <option value="FUNCTION">FUNCTION</option>
            <option value="ASYNC_FUNCTION">ASYNC_FUNCTION</option>
            <option value="METHOD">METHOD</option>
            <option value="ASYNC_METHOD">ASYNC_METHOD</option>
          </select>
        )}
        {availableDirectories.length > 0 && (
          <select
            className="ce-filter-select"
            value={directory}
            onChange={(e) => setDirectory(e.target.value)}
            aria-label="Filter by directory"
          >
            <option value="">All dirs</option>
            {availableDirectories.map((dir) => (
              <option key={dir} value={dir}>
                {dir}
              </option>
            ))}
          </select>
        )}
        <input
          type="text"
          className="ce-filter-ext"
          value={extension}
          onChange={(e) => setExtension(e.target.value)}
          placeholder=".py"
          aria-label="Filter by file extension"
        />
      </div>

      <div className="ce-search-hint">
        {mode === "text" && "Exact substring match (skips binaries & secrets)."}
        {mode === "symbol" && "Parser-confirmed AST symbols only."}
        {mode === "semantic" && "SQLite FTS5 BM25 + graph-degree ranking."}
      </div>

      {loading && (
        <div className="ce-search-status">
          <Loader2 size={13} className="spin" /> Searching...
        </div>
      )}
      {error && <div className="ce-diff-error">{error}</div>}

      <div className="ce-search-results">
        {!loading && debouncedQuery.length < 2 && (
          <div className="empty-inline">Type at least 2 characters to search.</div>
        )}

        {mode === "text" && !loading && debouncedQuery.length >= 2 && (
          <>
            {textMatches.length === 0 ? (
              <div className="empty-inline">No exact text matches found.</div>
            ) : (
              <>
                <div className="ce-search-count">
                  {textMatches.length} match{textMatches.length === 1 ? "" : "es"}
                  {truncated ? " (truncated)" : ""}
                </div>
                {textMatches.map((m, i) => (
                  <button
                    key={`${m.file_path}:${m.line_number}:${i}`}
                    type="button"
                    className="ce-hit-card"
                    onClick={() => onOpenFileAtLine(m.file_path, m.line_number, m.symbol_id)}
                  >
                    <div className="ce-hit-top">
                      <span className="mono">{m.file_path}</span>
                      <span className="ce-hit-line">:{m.line_number}</span>
                    </div>
                    <div className="ce-hit-snippet mono">
                      {renderHighlightedLine(m.line_text, m.match_start, m.match_end)}
                    </div>
                    {m.symbol_name && <div className="ce-hit-sym">in {m.symbol_name}</div>}
                  </button>
                ))}
              </>
            )}
          </>
        )}

        {mode === "symbol" && debouncedQuery.length >= 2 && (
          <>
            {symbolMatches.length === 0 ? (
              <div className="empty-inline">No matching AST symbols.</div>
            ) : (
              symbolMatches.map((s) => (
                <button
                  key={s.id}
                  type="button"
                  className="ce-hit-card"
                  onClick={() => onSelectSymbol(s)}
                >
                  <div className="ce-hit-top">
                    <span className={`kind-tag kind-${s.symbol_type.toLowerCase()}`}>
                      {s.symbol_type}
                    </span>
                    <strong>{s.name}</strong>
                  </div>
                  <div className="ce-hit-sym mono">
                    {s.file_path}:{s.start_line}–{s.end_line}
                  </div>
                </button>
              ))
            )}
          </>
        )}

        {mode === "semantic" && !loading && debouncedQuery.length >= 2 && (
          <>
            {semanticHits.length === 0 ? (
              <div className="empty-inline">No FTS5 / RAG results found.</div>
            ) : (
              semanticHits.map((r) => (
                <button
                  key={r.symbol_id}
                  type="button"
                  className="ce-hit-card"
                  onClick={() => onOpenFileAtLine(r.file_path, r.start_line, r.symbol_id)}
                >
                  <div className="ce-hit-top">
                    <strong>{r.name}</strong>
                    <span className="ce-hit-line">score {r.score.toFixed(2)}</span>
                  </div>
                  <div className="ce-hit-sym mono">
                    {r.file_path}:{r.start_line}–{r.end_line}
                  </div>
                </button>
              ))
            )}
          </>
        )}
      </div>
    </div>
  );
}
