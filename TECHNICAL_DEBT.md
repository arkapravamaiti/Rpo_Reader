# Technical Debt, Bugs, Security & Performance Audit

> Every item below was verified directly in source code or live SQLite databases during the 2026-12-24 audit.

---

## 1. Critical Bugs & Correctness Flaws

| ID | Severity | Location | Finding | Impact |
| --- | :---: | --- | --- | --- |
| **BUG-01** | **Critical** | `evaluation/dataset_generator.py:16-104`, `evaluation/benchmark.py:121-205` | **Tautological benchmark**: `DeterministicDatasetGenerator` builds expected edges from RepoMind's own `ResolvedGraph`, then scores that same graph against them. | `edge_precision` and `edge_recall` are artificially ~1.00 even when real calls are missed or mis-resolved. False confidence in graph quality. |
| **BUG-02** | **High** | `evaluation/dataset_generator.py:68`, `evaluation/benchmark.py:167-180` | Ground truth sets `expected_impact_nodes = callers` (depth 1), while `BenchmarkRunner` runs `get_impact_analysis(..., max_depth=2)`. | Artificially lowers `impact_precision` on any symbol with transitive callers. |
| **BUG-03** | **High** | `storage/schema.sql:94-109`, `storage/database.py:195-200`, `storage/graph_store.py:66` | `files` and `symbols` are **not snapshot-scoped**. `DELETE FROM files` triggers `ON DELETE CASCADE` on `code_chunks` across ALL historical snapshots; `DELETE FROM symbols` nulls `code_chunks.symbol_id`. | Deleting/renaming a file permanently corrupts historical snapshots and breaks snapshot rollback/comparison. |
| **BUG-04** | **High** | `changes/synchronizer.py:165-188` | `_build_and_activate_candidate()` mutates `files` and `symbols` tables **before** `save_snapshot()`, `replace_snapshot_chunks()`, and `activate_snapshot()`. | If snapshot creation or chunk indexing fails, DB metadata (`files`, `symbols`) no longer matches the still-active previous snapshot. |
| **BUG-05** | **High** | `api/evaluation.py:44-79` vs `evaluation/benchmark.py:249-258` | Two different JSON payload shapes are written into `evaluation_runs.metrics_payload`. | Consumers (`EvaluationPanel`, `RepoHealthAuditEngine`) see different keys depending on whether CLI or API ran the benchmark. |
| **BUG-06** | **Medium** | `rag/retriever.py:110-126` | `LocalLexicalEmbedder` uses Python's built-in `hash(feat) % self.dims`. | Hash randomization (`PYTHONHASHSEED`) makes `semantic_score` and candidate ranking **non-deterministic across process restarts**. |
| **BUG-07** | **Medium** | `api/repositories.py:65-85` | Background indexing returns hardcoded `IndexJobRecord(id="queued", ...)` and never creates an `index_jobs` row until the background task actually starts. | Clients polling `/status` immediately after `202 Accepted` cannot track their specific job ID, cancel it, or prevent duplicate concurrent indexing jobs. |
| **BUG-08** | **Medium** | `rag/gemini.py:14,151-153` | `_FALLBACK_MODEL = "gemini-3.5-flash-lite"` is identical to the default `settings.gemini_model`. | Fallback retry never switches to a different model when `NOT_FOUND` occurs. |
| **BUG-09** | **Medium** | `frontend/src/hooks/useRepoMind.ts:239-240` | `registerAndIndex()` calls `setActiveRepoId(registered.id)` and also explicitly calls `loadRepositoryWorkspace(registered.id)`. | Triggers double API fetches for every newly analyzed repository because the `useEffect` on `activeRepoId` fires simultaneously. |
| **BUG-10** | **Medium** | `frontend/src/hooks/useRepoMind.ts:87-219` | No `AbortController` or request-sequence guard in async effects (`loadRepositoryWorkspace`, symbol details, module details). | Switching repositories or symbols quickly can overwrite fresh state with stale responses (race condition). |
| **BUG-11** | **Medium** | `frontend/src/hooks/useRepoMind.ts:264-272` | `toggleExternalImports()` lacks `try/catch` error handling. | Network/API error causes unhandled promise rejection with no user feedback. |
| **BUG-12** | **Medium** | `frontend/src/components/EvaluationPanel/EvaluationPanel.tsx:72-87` | Missing metrics silently fall back to `1` (`graphMetrics.edge_precision ?? 1`). | Displays misleading `1.00` scores for incomplete or legacy evaluation records. |
| **BUG-13** | **Medium** | `frontend/src/components/ContextWindow/ContextWindow.tsx:79,108` | Hardcodes `` ```python `` code fence in exported Markdown handoff regardless of file language. | Corrupts syntax context when exporting handoffs for TS/JS/Java/Go/SQL/config files. |
| **BUG-14** | **Low** | `parser/analyzers/structural_analyzers.py:122,140,216,236,323,339` | `build_symbol_id()` is called without occurrence counter and `end_line` is always set to `start_line`. | Overloaded Java methods or Go methods with identical names on different structs produce colliding symbol IDs; snippets are truncated to 1 line. |
| **BUG-15** | **Low** | `ingestion/repository.py:310-322` | `git pull --ff-only` errors/timeouts on re-registering a GitHub URL are silently swallowed with `pass`. | Users may believe they analyzed the latest commit when the clone silently stayed stale. |
| **BUG-16** | **Low** | `api/app.py:101-109` | SPA fallback only defines `GET /`; path calculation `parents[4]` assumes editable repo layout. | Breaks on wheel installs and client-side deep links (e.g., `/repos/{id}`). |
| **BUG-17** | **Low** | `mcp/server.py:39-52` | `initialize` echoes back any client-supplied `protocolVersion` blindly. | Fails strict MCP version negotiation with clients expecting supported-version fallback. |
| **BUG-18** | **Low** | `README.md:263`, `config/default.yaml` | Documentation drift (`README.md` says "dark workbench theme" while `index.css` is light theme; `config/default.yaml` is unused). | Misleads contributors and operators configuring the platform. |

---

## 2. Security Weaknesses

| ID | Severity | Location | Issue & Recommended Remediation |
| --- | :---: | --- | --- |
| **SEC-01** | **Critical** | `docker-compose.yml:14`, `api/repositories.py:43-44`, `api/graph.py:99-113` | **Unauthenticated API bound to `0.0.0.0` allowing arbitrary local filesystem registration & read.** Anyone reaching port `8000` can `POST /api/repositories {"path": "/"}` (or any directory) and read non-secret files via `GET /api/repositories/{id}/source`. **Fix**: Default bind to `127.0.0.1`; enforce an explicit allowlist root (`REPOMIND_ALLOWED_REPO_ROOTS`) for local path registration; add optional API token auth for non-loopback mode. |
| **SEC-02** | **High** | `ingestion/repository.py:265-290` | **SSRF / arbitrary internal HTTPS git clone.** `validate_github_url()` allows *any* `https://` host (including private RFC1918/link-local IPs or internal git servers). **Fix**: Restrict allowed hosts by configurable allowlist (e.g., `github.com`, `gitlab.com`, `bitbucket.org`) and reject private/loopback IP resolutions. |
| **SEC-03** | **High** | `ingestion/repository.py:328-334` | **No disk/file limit enforcement during `git clone`** (limits only apply *after* cloning during scan). A huge or zip-bomb-like repo can exhaust disk space. **Fix**: Enforce repo size check via GitHub API preflight or capped streaming clone + timeout cleanup. |
| **SEC-04** | **Medium** | `api/app.py:56-67` | Wildcard `allow_methods=["*"]`, `allow_headers=["*"]`, `allow_credentials=True` on CORS middleware with localhost origins. Narrow methods/headers and disable `allow_credentials` if cookie auth is unused. |
| **SEC-05** | **Medium** | `api/repositories.py`, `api/assistant.py`, `api/search.py` | No rate limiting or request timeout guards on expensive operations (cloning, indexing, LLM calls, benchmark runs). |
| **SEC-06** | **Medium** | `rag/assistant.py:725-746,954-985` | Prompt-injection mitigation (`sanitize_untrusted_text`) only escapes exact `<UNTRUSTED_REPOSITORY_DATA>` tags (case-sensitive!) — variants with whitespace or uppercase bypass it. Note `rag/gemini.py:63-114` (`format_prompt`) does **not** sanitize at all before embedding source code in `explain()`. |
| **SEC-07** | **Low** | `storage/database.py:11-28`, `services.py:730` | `get_source_snippet` reads files from live disk after checking `is_relative_to`, which prevents `../` traversal, but does **not** re-check `secret_file_patterns`! If a user passes `file_path=".env"` directly to `/source`, it bypasses `FileFilter` and serves secrets over HTTP. **Fix**: Enforce `FileFilter` secret/binary/extension checks on `get_source_snippet()` too! |
| **SEC-08** | **Low** | `rag/assistant.py:480` | `RepoHealthAuditEngine._scan_file_markers` parses every production file from disk on each `/audit` or `/ask` request without size caps, enabling slow DoS on large repos. |

---

## 3. Performance Bottlenecks

1. **Per-query SQLite connection churn (`storage/database.py:54-83`)**: Opens, sets 3 PRAGMAs, and closes a new `sqlite3.Connection` on every single query (even inside loops in `list_repositories()`, `list_evaluation_runs()`, and `search_code()`).
2. **N+1 multi-DB scanning (`services.py:131-137,482-493,772-799`)**: `list_repositories()`, `find_repository_for_symbol()`, and `list_evaluation_runs()` open every repository's SQLite DB sequentially. `find_repository_for_symbol()` even **loads every repo's full NetworkX graph into memory**!
3. **Full-graph reload for lightweight endpoints (`services.py:336-372,880-944,1037-1102`)**: `get_repository_overview`, `list_repository_symbols`, and `get_module_details` all pull the entire `nx.MultiDiGraph` (and `get_module_details` calls `list_repository_symbols(limit=1000)` + `project_architecture_graph()` every click).
4. **Full graph duplication per snapshot**: Observed `rpo-reader-ab37504899` at **10.3 MB for just 2 snapshots** (~5 MB/snapshot for an 80-file repo) because `graph_nodes`, `edges`, and `code_chunks` are copied in full on every single edit sync.
5. **Re-parsing and full disk reads on `/audit` and `/assistant/ask` (`rag/assistant.py:203-219,462-480`)**: Re-reads every production `.py` file from disk, tokenizes it, and runs `ast.parse()` synchronously on every API call instead of caching per `(repository_id, snapshot_id)`.
6. **`nx.simple_cycles` exponential worst-case (`graph/architecture_intel.py:100,156,195`)**: Dense cyclic SCCs can explode runtime because `nx.simple_cycles` is unbounded (it breaks after 15 cycles in Python loop, which still helps, except inside `inheritance` where there's no cap, and constructing `all_simple_paths` in `traversal.py:185` builds a fresh `nx.DiGraph` on every call!).
7. **Frontend unvirtualized DOM & layout recalculations**:
   - `CodeViewer` renders all lines as individual DOM `<div>`s with no virtualization.
   - `useRepoMind.ts` calls `layoutArchitectureFlow` / `layoutFocusedNeighborhood` on every hover state change (`hoveredNodeId` triggers full graph position recomputation instead of just CSS/edge style updates!).
   - `RepoFlowNode` is not wrapped in `React.memo`.
   - `MAX_ROWS_PER_SUBCOL = 5` creates massive horizontal layouts on repos with >30 modules.
8. **Catalog DB bloat (`data/repomind.db`)**: Applies all 12 tables + FTS5 schema even though only `repositories` is used.

---

## 4. Technical Debt Summary

### Code Structure & Duplication
- **God-service (`services.py`, 1,164 lines)** and **God-module (`rag/assistant.py`, 1,185 lines)** and **God-resolver (`graph/resolver.py`, 1,405 lines)**: Should be decomposed into cohesive domain services/strategies.
- **Duplicate `repo_locks` dictionaries** in `services.py:95-96` and `changes/synchronizer.py:41-42` (no cross-process file lock between FastAPI and MCP).
- **Duplicate DB initialization/write logic**: `api/evaluation.py` bypasses service layer and executes raw SQL directly.
- **Unused/unwired code**:
  - `parser/analyzers/*` (multi-language registry) — never wired into indexing.
  - `changes/watcher.py` (`RepositoryWatcher`) — never wired into runtime server.
  - `config/default.yaml` — never loaded.
  - `RepositoryManager.register_zip_repository()` — no API endpoint.
  - `frontend/src/services/api.ts:getCircularDependencies()` — never called in UI.
  - `data/repositories/<id>/snapshots/` directory — created, never used.
  - `eval/datasets/`, `eval/ground_truth/`, `eval/reports/` — empty.
- **Hand-rolled protocol/infrastructure instead of mature libraries**:
  - Custom JSON-RPC stdio MCP server instead of official `mcp` SDK.
  - Custom regex structural parsers instead of `tree-sitter`.
  - Custom regex markdown renderer in `AssistantPanel.tsx`.
  - Custom graph layout algorithm in `utils/graphLayout.ts` instead of ELK.js/Dagre.
  - `hash()` lexical embedder instead of deterministic/real embedding model.
- **TypeScript contract drift**: `GraphEdge.resolution_category`, `SearchResponse.explanation`, `SyncResult.classified_changes`, and `ExecutionPathResult` missing in `frontend/src/types/repomind.ts`.
- **Database migrations**: Ad-hoc `ALTER TABLE` check in `database.py:96-98` instead of versioned schema migrations (`PRAGMA user_version` or migration table).
- **Missing quality tooling**: No `ruff`, `mypy`, `eslint`, `prettier`, `vitest`, `playwright`, CI workflows (`.github/workflows/`), or production `Dockerfile`.

### Testing Debt
- **Backend**: 43 collected pytest items across 14 files — strong unit coverage on scanner, parser, Python resolver, storage, RAG, changes, and MCP happy paths. **Gaps**:
  - Zero concurrency/locking tests (concurrent index + sync + read).
  - Zero security tests for `/source` secret-file bypass (`SEC-07`), SSRF URL validation, or CORS.
  - Zero tests for `BenchmarkRunner` non-tautological real-world fixtures.
  - Zero tests for `RepositoryWatcher` end-to-end (`start()` -> file edit -> callback -> `stop()`).
  - Zero tests for `services.py` LRU eviction & cache invalidation across snapshot swaps.
  - Verified during audit: `pytest tests/unit` passed **38 passed, 1 skipped** (Windows symlink privilege skip) in 32.24s, with 1 `StarletteDeprecationWarning`; `test_end_to_end.py` and `test_api.py` passed in the earlier full-suite run before `test_mcp.py`'s stdio subprocess test stalled (>60s) in the sandboxed Windows environment — investigate slow subprocess/OneDrive I/O.
- **Frontend**: **0 automated tests** (no unit, component, hook, or E2E tests). Verified `npx tsc --noEmit` exits cleanly (`0`).
