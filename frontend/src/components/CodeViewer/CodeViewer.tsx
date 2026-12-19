import { Code2 } from "lucide-react";
import type { SourceSnippetResponse, SymbolDetailsResponse } from "../../types/repomind";

interface CodeViewerProps {
  snippet: SourceSnippetResponse | null;
  symbolDetails: SymbolDetailsResponse | null;
  highlightStart?: number | null;
  highlightEnd?: number | null;
}

export function CodeViewer({
  snippet,
  symbolDetails,
  highlightStart,
  highlightEnd,
}: CodeViewerProps) {
  if (!snippet) {
    return (
      <div className="panel-empty">
        <Code2 size={20} className="icon-muted" />
        <p>Click a file, symbol, or evidence citation to inspect source lines.</p>
      </div>
    );
  }

  const lines = snippet.content.split("\n");
  const startNum = snippet.start_line;

  return (
    <div className="code-viewer">
      <div className="code-header">
        <div className="code-file">{snippet.file_path}</div>
        <div className="code-lines">
          L{snippet.start_line}–{snippet.end_line}
        </div>
      </div>

      {symbolDetails && symbolDetails.symbol.file_path === snippet.file_path && (
        <div className="code-meta">
          <div className="code-qname">{symbolDetails.symbol.qualified_name}</div>
          {symbolDetails.decorators.length > 0 && (
            <div className="code-tags">
              {symbolDetails.decorators.map((d) => (
                <span key={d} className="meta-chip">
                  @{d}
                </span>
              ))}
            </div>
          )}
        </div>
      )}

      <div className="code-scroll">
        {lines.map((line, idx) => {
          const lineNo = startNum + idx;
          const isHighlighted =
            highlightStart != null &&
            lineNo >= highlightStart &&
            lineNo <= (highlightEnd ?? highlightStart);
          return (
            <div
              key={lineNo}
              className={`code-line ${isHighlighted ? "is-highlighted" : ""}`}
            >
              <span className="line-no">{lineNo}</span>
              <pre className="line-text">{line || " "}</pre>
            </div>
          );
        })}
      </div>
    </div>
  );
}
