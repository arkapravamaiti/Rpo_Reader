import { useMemo, useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  FileCode2,
  FileText,
  Folder,
  FolderOpen,
  FunctionSquare,
  Search,
} from "lucide-react";
import type { SymbolSummaryItem, TreeNode } from "../../types/repomind";

interface RepositoryTreeProps {
  tree: TreeNode[];
  symbols: SymbolSummaryItem[];
  selectedFilePath: string | null;
  selectedSymbolId: string | null;
  onSelectFile: (filePath: string) => void;
  onSelectSymbol: (symbol: SymbolSummaryItem) => void;
}

function TreeBranch({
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
          style={{ paddingLeft: `${10 + depth * 14}px` }}
          onClick={() => setExpanded((prev) => !prev)}
        >
          {expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          {expanded ? <FolderOpen size={14} className="icon-folder" /> : <Folder size={14} className="icon-folder" />}
          <span className="tree-label">{node.name}</span>
        </button>
        {expanded &&
          node.children.map((child) => (
            <TreeBranch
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

  return (
    <button
      type="button"
      className={`tree-row tree-file ${isSelected ? "is-selected" : ""}`}
      style={{ paddingLeft: `${26 + depth * 14}px` }}
      onClick={() => onSelectFile(node.path)}
      title={node.path}
    >
      {isPython ? <FileCode2 size={14} className="icon-py" /> : <FileText size={14} className="icon-muted" />}
      <span className="tree-label">{node.name}</span>
      {node.parse_status === "FAILED" && <span className="badge badge-rose">err</span>}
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

export function RepositoryTree({
  tree,
  symbols,
  selectedFilePath,
  selectedSymbolId,
  onSelectFile,
  onSelectSymbol,
}: RepositoryTreeProps) {
  const [railTab, setRailTab] = useState<"functions" | "files">("functions");
  const [filterText, setFilterText] = useState("");
  const [kindFilter, setKindFilter] = useState<"all" | "functions" | "classes" | "tests">("all");

  const filteredSymbols = useMemo(() => {
    const needle = filterText.trim().toLowerCase();
    return symbols.filter((sym) => {
      if (kindFilter === "classes" && sym.symbol_type !== "CLASS") return false;
      if (
        kindFilter === "functions" &&
        (sym.symbol_type === "CLASS" || sym.is_test)
      ) {
        return false;
      }
      if (kindFilter === "tests" && !sym.is_test) return false;
      if (!needle) return true;
      return (
        sym.qualified_name.toLowerCase().includes(needle) ||
        sym.name.toLowerCase().includes(needle) ||
        sym.file_path.toLowerCase().includes(needle)
      );
    });
  }, [symbols, filterText, kindFilter]);

  return (
    <aside className="left-rail">
      <div className="rail-tabs">
        <button
          type="button"
          className={`rail-tab ${railTab === "functions" ? "active" : ""}`}
          onClick={() => setRailTab("functions")}
        >
          <FunctionSquare size={14} />
          <span>Functions ({symbols.length})</span>
        </button>
        <button
          type="button"
          className={`rail-tab ${railTab === "files" ? "active" : ""}`}
          onClick={() => setRailTab("files")}
        >
          <Folder size={14} />
          <span>Files</span>
        </button>
      </div>

      {railTab === "functions" ? (
        <div className="rail-body">
          <div className="rail-search">
            <Search size={14} className="icon-muted" />
            <input
              type="text"
              value={filterText}
              onChange={(e) => setFilterText(e.target.value)}
              placeholder="Filter functions, classes, files..."
              aria-label="Filter functions"
            />
          </div>
          <div className="rail-pills">
            {(["all", "functions", "classes", "tests"] as const).map((kind) => (
              <button
                key={kind}
                type="button"
                className={`pill-btn ${kindFilter === kind ? "active" : ""}`}
                onClick={() => setKindFilter(kind)}
              >
                {kind}
              </button>
            ))}
          </div>
          <div className="symbol-list">
            {filteredSymbols.length === 0 ? (
              <div className="empty-inline">No matching symbols in active snapshot.</div>
            ) : (
              filteredSymbols.map((sym) => {
                const selected = sym.id === selectedSymbolId;
                return (
                  <button
                    key={sym.id}
                    type="button"
                    className={`symbol-item ${selected ? "is-selected" : ""}`}
                    onClick={() => onSelectSymbol(sym)}
                    title={sym.qualified_name}
                  >
                    <div className="symbol-item-top">
                      <span className={`kind-tag kind-${sym.symbol_type.toLowerCase()}`}>
                        {SYMBOL_BADGE[sym.symbol_type] ?? sym.symbol_type}
                      </span>
                      <span className="symbol-name">{sym.name}</span>
                      <span className="symbol-degree" title="Incoming callers / Outgoing callees">
                        {sym.caller_count}← · {sym.callee_count}→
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
      ) : (
        <div className="rail-body tree-scroll">
          {tree.length === 0 ? (
            <div className="empty-inline">No repository files scanned yet.</div>
          ) : (
            tree.map((node) => (
              <TreeBranch
                key={node.path}
                node={node}
                depth={0}
                selectedFilePath={selectedFilePath}
                onSelectFile={onSelectFile}
              />
            ))
          )}
        </div>
      )}
    </aside>
  );
}
