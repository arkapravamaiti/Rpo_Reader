import { useEffect, useMemo, useRef, useState } from "react";
import {
  FileCode2,
  FunctionSquare,
  Navigation,
  Search,
  X,
} from "lucide-react";
import type { SymbolSummaryItem, TreeNode } from "../../types/repomind";

export interface PaletteNavItem {
  id: string;
  label: string;
  section: string;
}

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  navItems: PaletteNavItem[];
  symbols: SymbolSummaryItem[];
  tree: TreeNode[];
  onNavigate: (viewId: string) => void;
  onSelectSymbol: (symbol: SymbolSummaryItem) => void;
  onSelectFile: (filePath: string) => void;
  onTriggerRagSearch: (query: string) => void;
}

type ResultCategory = "all" | "navigation" | "symbols" | "files";

interface PaletteEntry {
  key: string;
  category: Exclude<ResultCategory, "all">;
  title: string;
  subtitle: string;
  meta?: string;
  onSelect: () => void;
}

function flattenFiles(nodes: TreeNode[], acc: { path: string; name: string; language: string | null }[] = []) {
  for (const node of nodes) {
    if (node.kind === "file") {
      acc.push({ path: node.path, name: node.name, language: node.language });
    } else if (node.children?.length) {
      flattenFiles(node.children, acc);
    }
  }
  return acc;
}

function highlightMatch(text: string, query: string) {
  const q = query.trim();
  if (!q) return text;
  const idx = text.toLowerCase().indexOf(q.toLowerCase());
  if (idx === -1) return text;
  return (
    <>
      {text.slice(0, idx)}
      <mark className="palette-mark">{text.slice(idx, idx + q.length)}</mark>
      {text.slice(idx + q.length)}
    </>
  );
}

export function CommandPalette({
  open,
  onClose,
  navItems,
  symbols,
  tree,
  onNavigate,
  onSelectSymbol,
  onSelectFile,
  onTriggerRagSearch,
}: CommandPaletteProps) {
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState<ResultCategory>("all");
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  const flatFiles = useMemo(() => flattenFiles(tree), [tree]);

  useEffect(() => {
    if (open) {
      setQuery("");
      setActiveIndex(0);
      setTimeout(() => inputRef.current?.focus(), 20);
    }
  }, [open]);

  const entries = useMemo<PaletteEntry[]>(() => {
    const q = query.trim().toLowerCase();
    const list: PaletteEntry[] = [];

    if (category === "all" || category === "navigation") {
      for (const item of navItems) {
        if (!q || item.label.toLowerCase().includes(q) || item.section.toLowerCase().includes(q)) {
          list.push({
            key: `nav-${item.id}`,
            category: "navigation",
            title: item.label,
            subtitle: `Go to ${item.section}`,
            meta: "View",
            onSelect: () => {
              onNavigate(item.id);
              onClose();
            },
          });
        }
      }
    }

    if (category === "all" || category === "symbols") {
      const symMatches = symbols
        .filter(
          (s) =>
            !q ||
            s.name.toLowerCase().includes(q) ||
            s.qualified_name.toLowerCase().includes(q) ||
            s.file_path.toLowerCase().includes(q),
        )
        .slice(0, q ? 18 : 8);
      for (const sym of symMatches) {
        list.push({
          key: `sym-${sym.id}`,
          category: "symbols",
          title: sym.name,
          subtitle: `${sym.file_path}:${sym.start_line}`,
          meta: sym.symbol_type.toLowerCase().replace("_", " "),
          onSelect: () => {
            onSelectSymbol(sym);
            onClose();
          },
        });
      }
    }

    if (category === "all" || category === "files") {
      const fileMatches = flatFiles
        .filter((f) => !q || f.path.toLowerCase().includes(q) || f.name.toLowerCase().includes(q))
        .slice(0, q ? 14 : 6);
      for (const file of fileMatches) {
        list.push({
          key: `file-${file.path}`,
          category: "files",
          title: file.name,
          subtitle: file.path,
          meta: file.language ?? "file",
          onSelect: () => {
            onSelectFile(file.path);
            onClose();
          },
        });
      }
    }

    return list;
  }, [query, category, navItems, symbols, flatFiles, onNavigate, onSelectSymbol, onSelectFile, onClose]);

  useEffect(() => {
    setActiveIndex(0);
  }, [query, category]);

  useEffect(() => {
    if (!open) return;
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        setActiveIndex((prev) => (entries.length ? (prev + 1) % entries.length : 0));
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        setActiveIndex((prev) => (entries.length ? (prev - 1 + entries.length) % entries.length : 0));
      } else if (e.key === "Enter") {
        e.preventDefault();
        if (entries[activeIndex]) {
          entries[activeIndex].onSelect();
        } else if (query.trim()) {
          onTriggerRagSearch(query.trim());
          onClose();
        }
      }
    };
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [open, entries, activeIndex, query, onTriggerRagSearch, onClose]);

  if (!open) return null;

  return (
    <div
      className="rm-palette-backdrop"
      role="presentation"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="rm-palette" role="dialog" aria-modal="true" aria-label="Global search and command palette">
        <div className="rm-palette-input-row">
          <Search size={16} className="palette-icon" aria-hidden="true" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search files, symbols, or jump to a workspace..."
            aria-label="Global search query"
          />
          {query && (
            <button
              type="button"
              className="rm-btn rm-btn-ghost rm-btn-xs"
              onClick={() => setQuery("")}
              aria-label="Clear search"
            >
              <X size={13} />
            </button>
          )}
          <kbd className="rm-kbd">Esc</kbd>
        </div>

        <div className="rm-palette-filters" role="tablist" aria-label="Filter results">
          {(["all", "navigation", "symbols", "files"] as const).map((cat) => (
            <button
              key={cat}
              type="button"
              role="tab"
              aria-selected={category === cat}
              className={`pill-btn ${category === cat ? "active" : ""}`}
              onClick={() => setCategory(cat)}
            >
              {cat}
            </button>
          ))}
        </div>

        <div className="rm-palette-results" role="listbox" aria-label="Search results">
          {entries.length === 0 ? (
            <div className="rm-palette-empty">
              <p>No matching files or symbols found.</p>
              {query.trim() && (
                <button
                  type="button"
                  className="rm-btn rm-btn-primary rm-btn-sm"
                  onClick={() => {
                    onTriggerRagSearch(query.trim());
                    onClose();
                  }}
                >
                  Run Graph RAG search for &ldquo;{query.trim()}&rdquo;
                </button>
              )}
            </div>
          ) : (
            entries.map((entry, idx) => (
              <button
                key={entry.key}
                type="button"
                role="option"
                aria-selected={idx === activeIndex}
                className={`rm-palette-item ${idx === activeIndex ? "is-active" : ""}`}
                onMouseEnter={() => setActiveIndex(idx)}
                onClick={entry.onSelect}
              >
                <span className={`palette-cat-icon cat-${entry.category}`}>
                  {entry.category === "navigation" ? (
                    <Navigation size={14} />
                  ) : entry.category === "symbols" ? (
                    <FunctionSquare size={14} />
                  ) : (
                    <FileCode2 size={14} />
                  )}
                </span>
                <span className="palette-item-main">
                  <span className="palette-item-title">{highlightMatch(entry.title, query)}</span>
                  <span className="palette-item-sub">{highlightMatch(entry.subtitle, query)}</span>
                </span>
                {entry.meta && <span className="palette-item-meta">{entry.meta}</span>}
              </button>
            ))
          )}
        </div>

        <div className="rm-palette-footer">
          <span><kbd className="rm-kbd">↑↓</kbd> Navigate</span>
          <span><kbd className="rm-kbd">Enter</kbd> Open</span>
          <span><kbd className="rm-kbd">Ctrl+K</kbd> Toggle</span>
        </div>
      </div>
    </div>
  );
}
