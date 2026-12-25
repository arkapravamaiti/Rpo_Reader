import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  Activity,
  BookOpen,
  Bot,
  ChevronDown,
  Database,
  FlaskConical,
  FolderGit2,
  GitBranch,
  GitFork,
  LayoutDashboard,
  Menu,
  Moon,
  Network,
  Plus,
  RefreshCw,
  Search,
  Settings,
  ShieldCheck,
  Sun,
  X,
} from "lucide-react";
import type { IndexStatus, RepositoryRecord } from "../../types/repomind";
import type { ThemeMode } from "../../hooks/useTheme";
import { Button } from "../ui/Button";

export type NavViewId =
  | "overview"
  | "explorer"
  | "architecture"
  | "search"
  | "assistant"
  | "dependencies"
  | "changes"
  | "knowledge"
  | "testing"
  | "evaluation"
  | "settings"
  | "docs";

export interface NavSectionDef {
  section: string;
  items: {
    id: NavViewId;
    label: string;
    icon: typeof LayoutDashboard;
  }[];
}

export const NAV_SECTIONS: NavSectionDef[] = [
  {
    section: "Overview",
    items: [{ id: "overview", label: "Overview", icon: LayoutDashboard }],
  },
  {
    section: "Explore",
    items: [
      { id: "explorer", label: "Repository Explorer", icon: FolderGit2 },
      { id: "search", label: "Code Search", icon: Search },
    ],
  },
  {
    section: "Analyse",
    items: [
      { id: "architecture", label: "Architecture Graph", icon: Network },
      { id: "dependencies", label: "Dependency Analysis", icon: GitFork },
      { id: "changes", label: "Change Impact", icon: GitBranch },
      { id: "knowledge", label: "Knowledge Base", icon: Database },
      { id: "assistant", label: "AI Assistant", icon: Bot },
    ],
  },
  {
    section: "Quality",
    items: [
      { id: "testing", label: "Testing Lab", icon: FlaskConical },
      { id: "evaluation", label: "RAG Evaluation", icon: ShieldCheck },
    ],
  },
  {
    section: "Settings",
    items: [
      { id: "settings", label: "Preferences & System", icon: Settings },
      { id: "docs", label: "Documentation", icon: BookOpen },
    ],
  },
];

interface AppShellProps {
  activeView: NavViewId;
  onSelectView: (view: NavViewId) => void;
  repositories: RepositoryRecord[];
  activeRepoId: string | null;
  onSelectRepo: (repoId: string) => void;
  indexStatus: IndexStatus;
  graphVersion: number | null;
  loadingRepo: boolean;
  geminiEnabled: boolean;
  theme: ThemeMode;
  onToggleTheme: () => void;
  onOpenImport: () => void;
  onOpenPalette: () => void;
  onRefresh: () => void;
  children: ReactNode;
}

export function AppShell({
  activeView,
  onSelectView,
  repositories,
  activeRepoId,
  onSelectRepo,
  indexStatus,
  graphVersion,
  loadingRepo,
  geminiEnabled,
  theme,
  onToggleTheme,
  onOpenImport,
  onOpenPalette,
  onRefresh,
  children,
}: AppShellProps) {
  const [openMenu, setOpenMenu] = useState<string | null>(null);
  const [mobileOpen, setMobileOpen] = useState(false);
  const navRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (navRef.current && !navRef.current.contains(e.target as Node)) {
        setOpenMenu(null);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpenMenu(null);
        setMobileOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKey);
    };
  }, []);

  const handleSelect = (id: NavViewId) => {
    onSelectView(id);
    setOpenMenu(null);
    setMobileOpen(false);
  };

  return (
    <div className="rm-app-shell">
      <header className="rm-topnav">
        <div className="rm-topnav-left">
          <button
            type="button"
            className="rm-btn rm-btn-ghost rm-btn-icon rm-mobile-btn"
            onClick={() => setMobileOpen(true)}
            aria-label="Open navigation menu"
          >
            <Menu size={18} />
          </button>

          <button
            type="button"
            className="rm-brand"
            onClick={() => handleSelect("overview")}
            title="RepoMind Overview"
          >
            <span className="rm-brand-mark" aria-hidden="true">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none">
                <circle cx="6" cy="6" r="2.6" stroke="currentColor" strokeWidth="2.2" />
                <circle cx="18" cy="6" r="2.6" stroke="currentColor" strokeWidth="2.2" />
                <circle cx="12" cy="18" r="2.6" stroke="currentColor" strokeWidth="2.2" />
                <path
                  d="M8.5 6H15.5M7.4 8.3L10.6 15.7M16.6 8.3L13.4 15.7"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                />
              </svg>
            </span>
            <span className="rm-brand-name">RepoMind</span>
          </button>

          {repositories.length > 0 && (
            <select
              className="rm-repo-pill"
              value={activeRepoId ?? ""}
              onChange={(e) => onSelectRepo(e.target.value)}
              aria-label="Select repository"
            >
              {repositories.map((repo) => (
                <option key={repo.id} value={repo.id}>
                  {repo.name}
                </option>
              ))}
            </select>
          )}
        </div>

        {/* Clean 5-group top navigation matching GitDiagram */}
        <nav className="rm-topnav-center" ref={navRef} aria-label="Primary navigation">
          {NAV_SECTIONS.map((group) => {
            const isSingle = group.items.length === 1;
            const groupActive = group.items.some((item) => item.id === activeView);
            if (isSingle) {
              return (
                <button
                  key={group.section}
                  type="button"
                  className={`rm-nav-pill ${groupActive ? "is-active" : ""}`}
                  onClick={() => handleSelect(group.items[0].id)}
                >
                  {group.section}
                </button>
              );
            }
            const isOpen = openMenu === group.section;
            return (
              <div key={group.section} className="rm-nav-group">
                <button
                  type="button"
                  className={`rm-nav-pill ${groupActive ? "is-active" : ""}`}
                  aria-expanded={isOpen}
                  aria-haspopup="menu"
                  onClick={() => setOpenMenu(isOpen ? null : group.section)}
                >
                  <span>{group.section}</span>
                  <ChevronDown size={14} aria-hidden="true" />
                </button>
                {isOpen && (
                  <div className="rm-nav-menu" role="menu">
                    {group.items.map((item) => {
                      const Icon = item.icon;
                      return (
                        <button
                          key={item.id}
                          type="button"
                          role="menuitem"
                          className={`rm-nav-menu-item ${activeView === item.id ? "is-active" : ""}`}
                          onClick={() => handleSelect(item.id)}
                        >
                          <Icon size={15} aria-hidden="true" />
                          <span>{item.label}</span>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}
        </nav>

        <div className="rm-topnav-right">
          <button
            type="button"
            className="rm-search-pill"
            onClick={onOpenPalette}
            aria-label="Quick search (Ctrl+K)"
            title="Quick search (Ctrl+K)"
          >
            <Search size={14} aria-hidden="true" />
            <span>Search</span>
            <kbd className="rm-kbd">⌘K</kbd>
          </button>

          {activeRepoId && (
            <>
              <span
                className={`status-pill status-${indexStatus.toLowerCase()}`}
                title={`Status: ${indexStatus}${graphVersion ? `, v${graphVersion}` : ""} · ${geminiEnabled ? "Gemini active" : "Local RAG"}`}
              >
                <Activity size={12} aria-hidden="true" />
                <span>{graphVersion ? `v${graphVersion}` : indexStatus}</span>
              </span>

              <Button
                variant="ghost"
                size="icon"
                onClick={onRefresh}
                disabled={loadingRepo}
                aria-label="Refresh analysis"
                title="Refresh analysis"
              >
                <RefreshCw size={15} className={loadingRepo ? "spin" : ""} />
              </Button>
            </>
          )}

          <Button
            variant="ghost"
            size="icon"
            onClick={onToggleTheme}
            aria-label={`Switch to ${theme === "light" ? "dark" : "light"} theme`}
            title={`Switch to ${theme === "light" ? "dark" : "light"} theme`}
          >
            {theme === "light" ? <Moon size={15} /> : <Sun size={15} />}
          </Button>

          <Button variant="secondary" size="sm" icon={<Plus size={14} />} onClick={onOpenImport}>
            Import
          </Button>
        </div>
      </header>

      {/* Mobile slide-over drawer */}
      {mobileOpen && (
        <div className="rm-drawer-backdrop" onClick={() => setMobileOpen(false)}>
          <aside className="rm-mobile-drawer" onClick={(e) => e.stopPropagation()} aria-label="Mobile navigation">
            <div className="rm-mobile-drawer-head">
              <span className="rm-brand-name">RepoMind</span>
              <button
                type="button"
                className="rm-btn rm-btn-ghost rm-btn-icon"
                onClick={() => setMobileOpen(false)}
                aria-label="Close navigation"
              >
                <X size={18} />
              </button>
            </div>
            {NAV_SECTIONS.map((group) => (
              <div key={group.section} className="rm-nav-section">
                <div className="rm-nav-section-label">{group.section}</div>
                {group.items.map((item) => {
                  const Icon = item.icon;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      className={`rm-nav-menu-item ${activeView === item.id ? "is-active" : ""}`}
                      onClick={() => handleSelect(item.id)}
                    >
                      <Icon size={15} />
                      <span>{item.label}</span>
                    </button>
                  );
                })}
              </div>
            ))}
          </aside>
        </div>
      )}

      <main className="rm-main-content">{children}</main>
    </div>
  );
}
