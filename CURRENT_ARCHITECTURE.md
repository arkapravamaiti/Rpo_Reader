# Current Architecture — Rpo_Reader (RepoMind AI)

> Audit date: 2026-12-24  
> Repository: `https://github.com/arkapravamaiti/Rpo_Reader` (local commit `e43406a`)  
> Audit mode: Read-only (no application source code modified)

---

## 1. System Overview

Rpo_Reader (RepoMind AI `v0.1.0`) is a **local-first, read-only, modular monolith** for analyzing Python repositories into a SQLite-persisted dependency multigraph with FTS5 full-text search, a token-budgeted Graph RAG pipeline, an optional Gemini explanation layer, a FastAPI HTTP API, a React + React Flow workbench UI, and a hand-rolled JSON-RPC 2.0 stdio MCP server.

### High-Level Component Diagram

```mermaid
flowchart TD
    UI["React 18 + @xyflow/react UI (frontend/src)"] --> API["FastAPI REST API (api/)"]
    Agent["External Coding Agent (Claude Code / Gemini CLI)"] --> MCP["Custom JSON-RPC Stdio Server (mcp/server.py)"]
    CLI["CLI Scripts (scripts/*.py)"] --> SVC["RepoMindService (services.py)"]
    API --> SVC
    MCP --> MCPReg["MCPToolRegistry (mcp/tools.py)"] --> SVC

    SVC --> ING["Ingestion (ingestion/)"]
    SVC --> PAR["Python AST Parser (parser/)"]
    SVC --> GRF["Graph Engine (graph/)"]
    SVC --> STO["SQLite + FTS5 (storage/)"]
    SVC --> RAG["Graph RAG & Assistant (rag/)"]
    SVC --> CHG["Change Sync (changes/)"]

    RAG --> GEM["Optional Gemini Client (rag/gemini.py)"]
    API --> EVAL["BenchmarkRunner (evaluation/)"]
    EVAL --> SVC
    EVAL --> STO

    ING --> DB_CAT["data/repomind.db (Catalog)"]
    STO --> DB_REPO["data/repositories/<id>/repomind.db"]
    CHG --> CACHE["data/repositories/<id>/cache/parsed/*.json"]
```

### Runtime Packaging & Deployment

- **Backend**: Python package `repomind` (`backend/pyproject.toml`, `requires-python = ">=3.11"`). Core deps: `pydantic`, `pydantic-settings`, `fastapi`, `uvicorn`, `networkx`, `httpx`. Optional extras: `watch` (`watchdog`, `gitpython`), `mcp` (`mcp>=1.0.0`), `gemini` (`google-genai`), `dev` (`pytest`, `pytest-cov`).
- **Console script**: `repomind-mcp = "repomind.mcp.server:main"`.
- **Frontend**: React 18.3, Vite 6, TypeScript 5.6 (strict mode), `@xyflow/react` 12.4, `lucide-react` 0.468. No router, no state library, no CSS framework, no test runner, no linter.
- **Docker Compose** (`docker-compose.yml`): Two dev containers — `backend` (`python:3.12-slim` installing `git` and `pip install -e '.[all]'` on container start, binding `0.0.0.0:8000`) and `frontend` (`node:22-alpine` running `npm install && npm run dev -- --host 0.0.0.0` on port `5173`). No production Dockerfile, no CI/CD workflow, no reverse proxy.
- **Configuration** (`config.py`, `config/default.yaml`, `.env.example`): `Settings` via `pydantic-settings` with `REPOMIND_*` env prefix. Note: `config/default.yaml` is **never loaded** anywhere in `config.py` (dead config file). `.env` exists locally and is properly git-ignored (confirmed via `git ls-files .env`).

---

## 2. Backend Module Map & Dependencies

| Package / File | Lines / Role | Actual Dependencies & Integration Status |
| --- | --- | --- |
| `config.py` | 183 — `Settings`, JSON log formatter, path helpers | Loaded by `api/app.py`, `mcp/server.py`, `scripts/*`. Does not read `config/default.yaml`. |
| `contracts.py` | 730 — All Pydantic v2 models & enums | Shared across every backend subsystem. |
| `exceptions.py` | 108 — `RepoMindError` hierarchy | Mapped to HTTP status codes in `api/app.py` and `isError: true` in `mcp/server.py`. |
| `services.py` | 1,164 — `RepoMindService` facade | God-service coordinating ingestion, parsing, graph resolution, storage, RAG, changes, audit, assistant, and LRU graph cache (max 16 `(repo_id, snapshot_id)` entries). |
| `ingestion/repository.py` | 415 — `RepositoryManager`, ZIP & GitHub clone | Safe ZipSlip/symlink checks; shallow `--depth 1` GitHub clone; `git pull --ff-only` silently swallows errors. |
| `ingestion/scanner.py` | 178 — `RepositoryScanner`, SHA-256 hashing | Only marks `.py` as `processable=True`; `.ts/.tsx/.js/.jsx/.mjs/.cjs/.java/.go` are detected by language name but marked `processable=False`. |
| `ingestion/file_filter.py` | 286 — `FileFilter`, nested `.gitignore`, secrets, binary sniff | Handles nested `.gitignore` negation, symlink escape, secret patterns, null-byte/text-ratio binary detection. |
| `parser/python_parser.py` | 169 — `PythonParser` | Fault-isolated `ast.parse` runner orchestrating all 4 extractors. |
| `parser/symbol_extractor.py` | 229 — `SymbolExtractor` | Classes, functions, async functions/methods, nested defs; line-independent SHA-256 IDs with occurrence disambiguation. |
| `parser/call_extractor.py` | 130 — `CallExtractor` | Lexical-scope call extraction including `super()`, fluent `Cls().method()`, literal receivers, dynamic expressions. |
| `parser/import_extractor.py` | 76 — `ImportExtractor` | `import` / `from ... import`, aliases, relative `level`, `is_star`, lexical scope. |
| `parser/type_extractor.py` | 365 — `TypeAndReferenceExtractor` | Param/return/attr/local type bindings (`@call:` markers) + `callback_arg`, `annotation`, `decorator` refs. |
| `parser/analyzers/*` | 545 — `LanguageAnalyzerRegistry` + Python/TS/JS/Java/Go | **Unwired / dead in runtime pipeline.** Tested only in `tests/unit/test_analyzers.py`; never called by `services.py`, `scanner.py`, or `synchronizer.py`. |
| `graph/resolver.py` | 1,405 — `DependencyResolver` | Resolves `CONTAINS`, `IMPORTS`, `INHERITS`, `CALLS`, `TESTS`; handles relative imports, `src/` stripping, monorepo scoping, MRO `super()`, inferred `self.<attr>`/param/local calls, callback args, categorized `UNRESOLVED` edges. |
| `graph/builder.py` | 75 — `GraphBuilder` | Builds and validates `networkx.MultiDiGraph` (no dangling refs, required `relationship`/`resolution`). |
| `graph/traversal.py` | 189 — `GraphTraversal` | Direct deps, BFS level `1..N`, `nx.all_simple_paths` for `CALLS` execution paths (max 10 paths). |
| `graph/impact.py` | 102 — `ImpactAnalyzer` | Level `1..N` impact, incoming `TESTS` on impacted nodes, outgoing `UNRESOLVED` edges. |
| `graph/serializer.py` | 128 — `GraphSerializer` | Subgraph serialization and module-level `IMPORTS` projection. |
| `graph/architecture_intel.py` | 342 — `ArchitectureIntelligenceAnalyzer` | Tarjan SCC + `simple_cycles` for `module_import` (top-level only), `package_import`, `inheritance`; god module, high fan-in/fan-out hub, structural duplicate detectors. |
| `storage/schema.sql` | 176 — Authoritative SQLite + FTS5 DDL | 11 base tables + 1 FTS5 virtual table + 13 secondary indexes. |
| `storage/database.py` | 287 — `DatabaseManager` | Per-call `sqlite3.connect` (no pooling), WAL mode, cached schema init, ad-hoc `ALTER TABLE` for `resolution_category`. |
| `storage/repository_store.py` | 108 — `RepositoryStore` | Thin wrapper over `DatabaseManager` for repo/file inventory and parse status. |
| `storage/graph_store.py` | 468 — `GraphStore` | `symbols`, snapshot-scoped `graph_nodes`/`edges`, atomic snapshot promotion, `nx.MultiDiGraph` reload. |
| `storage/search_store.py` | 163 — `SearchStore` | Snapshot-scoped `code_chunks` and safe quoted-token FTS5 BM25 search. |
| `rag/chunker.py` | 114 — `CodeChunker` | Symbol-level chunks (class headers capped at 30 lines to avoid duplicating child methods) + module fallback (200 lines). |
| `rag/retriever.py` | 258 — `CodeRetriever` | Exact/suffix/substring match + FTS5 BM25 + `LocalLexicalEmbedder` (128-dim Python `hash()` bag-of-tokens, **non-deterministic across restarts due to `PYTHONHASHSEED`**). |
| `rag/ranker.py` | 107 — `ContextRanker` | Weighted linear score combining exact, FTS5, semantic, symbol type, degree, seed proximity, and test penalty. |
| `rag/context_builder.py` | 361 — `ContextBuilder` | Priority-ordered token-budgeted `EvidencePack` (approx. 4 chars/token). |
| `rag/gemini.py` | 194 — `GeminiClient` | Lazy `google-genai` wrapper with 25s timeout, 1 transient retry, `NOT_FOUND` fallback to same model constant. |
| `rag/assistant.py` | 1,185 — `RepoHealthAuditEngine` & `RepoAssistant` | Keyword-routed intent classifier, deterministic audit (dead code, untested hotspots, complexity, `tokenize`/AST markers, cycles), README/manifest/sample loader, optional Gemini synthesis or local template synthesis. |
| `changes/watcher.py` | 182 — `DebouncedChangeQueue`, `RepositoryWatcher` | **Unwired / dead in runtime server.** Only exercised in unit tests. |
| `changes/git_diff.py` | 153 — `GitDiffInspector` | Read-only `git status --porcelain=v1 -z`, `git diff --name-status -z`, unified-0 hunk line ranges. |
| `changes/change_classifier.py` | 149 — `ChangeClassifier` | Hash-based added/modified/deleted/renamed files, import set diff, symbol `added`/`removed`/`body_modified`/`signature_modified`. |
| `changes/incremental_indexer.py` | 104 — `IncrementalIndexer` | JSON cache at `cache/parsed/<sha256[:32]>.json` keyed by `(file_path, content_hash)`. |
| `changes/synchronizer.py` | 308 — `GraphSynchronizer` | Incremental scan/re-parse/resolve/persist/swap; records `change_events`. Mutates `files` & `symbols` before snapshot activation. |
| `evaluation/*` | 698 — Dataset gen, metrics, `BenchmarkRunner` | Auto-generates ground truth from RepoMind's own `ResolvedGraph` (tautological). `eval/` directories contain only `.gitkeep`. |
| `mcp/tools.py` | 286 — `MCPToolRegistry` | 10 read-only tools with strict Pydantic input validation delegating to `RepoMindService`. |
| `mcp/server.py` | 146 — `MCPStdioServer` | Custom newline-delimited JSON-RPC 2.0 stdio transport (`initialize`, `ping`, `tools/list`, `tools/call`). Does **not** use the `mcp` SDK. |
| `api/*` | 580 — FastAPI app + 6 routers + `deps.py` | REST endpoints covering repos, graph, cycles, module-details, paths, source, search, changes, evaluation, audit, assistant. |

---

## 3. Data & Persistence Architecture

State is split across a central catalog database and one isolated SQLite database per repository under `REPOMIND_DATA_DIR` (default `data/`):

```text
data/
├── repomind.db                           # Central registry (188 KB) — executes full 12-table schema.sql, uses only `repositories`
└── repositories/<repository_id>/
    ├── repomind.db                       # Authoritative per-repo DB (SQLite WAL + FTS5)
    ├── source/                           # Cloned GitHub repo or extracted ZIP
    ├── snapshots/                        # Reserved, currently empty/unused
    └── cache/parsed/<hash32>.json        # Cached ParsedFileResult JSON
```

### Observed Runtime Data (`data/repositories/`)

| Workspace ID | DB Size | Snapshots | Files (Python) | Symbols | Graph Nodes (total) | Edges (total) | Eval Runs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `rpo-reader-ab37504899` | 10,328 KB | 2 | 114 (80) | 579 | 3,128 | 11,188 | 0 |
| `fde-projects-651267b251` | 4,136 KB | 3 | 78 (29) | 187 | 1,517 | 4,508 | 3 |
| `fde-chat-ember-leaf-98ea77bda7` | 832 KB | 1 | 48 (21) | 81 | 366 | 699 | 1 |
| `elastic-miniproject-monday-408b1ab879` | 308 KB | 1 | 7 (4) | 8 | 84 | 157 | 0 |
| `3dcard-e4c7289bb6` | 192 KB | 1 | 34 (0) | 0 | 0 | 0 | 0 |
| `hospitalmanezmentproject-3219cf408d` | 192 KB | 1 | 21 (0) | 0 | 0 | 0 | 0 |
| `mall-camera-c144dbb90d` | 184 KB | 1 | 15 (0) | 0 | 0 | 0 | 0 |

### Actual Edge Resolution Profile (`rpo-reader-ab37504899` latest snapshot)

- **`CALLS` RESOLVED**: 1,566 (`static`: 1,098, `inferred_type`: 244, `inferred_attr`: 129, `callback_ref`: 84, `super_call`: 11)
- **`CALLS` UNRESOLVED**: 2,805 (`builtin`: 1,505, `external_sdk`: 504, `stdlib`: 447, `unresolved_project`: 254, `dynamic_dispatch`: 95)
- **Project-only call resolution coverage**: ~81.8% (`1566 / (1566 + 254 + 95)`)
- **Snapshot schema drift confirmed**: Snapshot v1 edges all carry `resolution_category = NULL` (predating the ad-hoc `ALTER TABLE` added in `database.py:96-98`).

### Schema Scoping Summary (`storage/schema.sql`)

| Table | Scoping | Notes |
| --- | --- | --- |
| `repositories` | global | Tracks `active_snapshot_id`, `index_status`, `commit_sha`. |
| `snapshots` | per-repo | Versioned `graph_version`, `commit_sha`, `status`. |
| `files` | **per-repo (NOT snapshot-scoped)** | `DELETE FROM files` cascades to `code_chunks` across **all** historical snapshots. |
| `symbols` | **per-file (NOT snapshot-scoped)** | Overwritten on re-parse; mutates historical `code_chunks.symbol_id` (`ON DELETE SET NULL`). |
| `graph_nodes` | snapshot-scoped | `(snapshot_id, id)` PK; full copy duplicated per snapshot. |
| `edges` | snapshot-scoped | `(snapshot_id, id)` PK; full copy duplicated per snapshot; `evidence_file_id` can be nulled by file deletion. |
| `code_chunks` | snapshot-scoped | `(snapshot_id, id)` PK, but FK `file_id -> files(id) ON DELETE CASCADE` breaks immutability. |
| `code_chunks_fts` | snapshot-scoped (FTS5) | Virtual table indexing `qualified_name`, `file_path`, `content`. No orphan cleanup on snapshot delete. |
| `change_events`, `index_jobs`, `evaluation_cases`, `evaluation_runs` | per-repo | `evaluation_runs.metrics_payload` has two incompatible JSON schemas depending on caller. |

---

## 4. API Endpoint Inventory

| Method & Path | Router | Service Method | Notes |
| --- | --- | --- | --- |
| `GET /health` | `api/app.py` | `service.gemini` | Returns version and Gemini status. |
| `POST /api/repositories` | `api/repositories.py` | `register_github_repository` / `register_local_repository` | **No ZIP upload endpoint** despite `register_zip_repository()` existing. Accepts arbitrary local paths. |
| `GET /api/repositories` | `api/repositories.py` | `list_repositories` | Syncs live status from each repo DB (N+1 DB opens). |
| `GET /api/repositories/{id}` | `api/repositories.py` | `get_repository_overview` | Loads full NetworkX graph to count nodes/edges. |
| `POST /api/repositories/{id}/index` | `api/repositories.py` | `index_repository` | Async mode returns hardcoded `id="queued"`; no real job lookup/cancel. |
| `GET /api/repositories/{id}/status` | `api/repositories.py` | `get_index_status` | Live snapshot + latest `index_jobs` row. |
| `GET /api/repositories/{id}/tree` | `api/repositories.py` | `get_file_tree` | Hierarchical file tree. |
| `GET /api/repositories/{id}/symbols` | `api/repositories.py` | `list_repository_symbols` | Computes caller/callee counts by scanning full graph. |
| `GET /api/repositories/{id}/suggestions` | `api/repositories.py` | `get_repository_suggestions` | Graph-derived starter queries. |
| `GET /api/repositories/{id}/graph` | `api/graph.py` | `get_architecture_graph` / `get_graph_snapshot` | Supports `view=architecture|full`. |
| `GET /api/repositories/{id}/paths` | `api/graph.py` | `get_execution_path` | **Unused by frontend.** |
| `GET /api/repositories/{id}/cycles` | `api/graph.py` | `get_circular_dependencies` | Client method exists in `api.ts`, **never called by UI**. |
| `GET /api/repositories/{id}/module-details` | `api/graph.py` | `get_module_details` | Reloads up to 1,000 symbols + projects full arch graph per click. |
| `GET /api/repositories/{id}/source` | `api/graph.py` | `get_source_snippet` | Path traversal guarded (`is_relative_to`). |
| `GET /api/symbols/{symbol_id}` | `api/graph.py` | `get_symbol_details` | Optional `repository_id`; omits it -> scans all repos. |
| `GET /api/symbols/{symbol_id}/dependencies` | `api/graph.py` | `get_symbol_dependencies` | Direct callers/callees/unresolved. |
| `GET /api/symbols/{symbol_id}/impact` | `api/graph.py` | `get_impact_analysis` | `max_depth` 1–8. |
| `GET /api/symbols/{symbol_id}/tests` | `api/graph.py` | `get_related_tests` | Incoming `TESTS` within depth 2. |
| `POST /api/search` | `api/search.py` | `search_code` | Graph RAG search + `EvidencePack`; frontend always sends `include_explanation: false`. |
| `GET /api/repositories/{id}/changes` | `api/changes.py` | `get_change_history` | Lists `change_events`. |
| `POST /api/repositories/{id}/sync` | `api/changes.py` | `sync_repository_changes` | Incremental sync + snapshot swap. |
| `GET /api/repositories/{id}/change-context` | `api/changes.py` | `get_change_context` | Git diff + changed/affected symbols + related tests. |
| `GET /api/evaluation/runs` | `api/evaluation.py` | `list_evaluation_runs` | N+1 across repos when `repository_id` omitted. |
| `POST /api/evaluation/run` | `api/evaluation.py` | `BenchmarkRunner` + inline SQL | Duplicates SQL insert in router with different payload schema. |
| `GET /api/repositories/{id}/audit` | `api/assistant.py` | `get_repo_audit` | Runs full audit + cycle detection + disk file reads on every request. |
| `POST /api/assistant/ask` | `api/assistant.py` | `ask_assistant` | Re-runs full audit + disk reads + RAG + optional Gemini. |

*(No DELETE repository endpoint, no snapshot list/rollback/diff endpoints, no test-generation/execution endpoints, no streaming/SSE endpoints.)*

---

## 5. MCP Server Architecture

- **Files**: `backend/src/repomind/mcp/server.py`, `backend/src/repomind/mcp/tools.py`.
- **Transport**: Custom newline-delimited JSON-RPC 2.0 over stdin/stdout (does **not** use the installed/declared `mcp>=1.0.0` SDK).
- **Capabilities advertised**: `{"tools": {"listChanged": False}}` only. **No** `resources`, **no** `prompts`, **no** Streamable HTTP/SSE transport.
- **Registered tools (10, all read-only)**: `get_repository_overview`, `search_code`, `get_function_details`, `get_function_dependencies`, `get_impact_analysis`, `get_execution_path`, `get_related_tests`, `get_change_context`, `get_index_status`, `get_graph_snapshot`.
- **Shared service layer**: All 10 tools delegate exclusively to `RepoMindService` with Pydantic `extra="forbid"` input schemas.
- **Missing tools**: No `list_repositories` (agents cannot discover `repository_id`), no `get_circular_dependencies`, no `get_repo_audit`, no `get_source_snippet`, no `get_module_details`, no snapshot listing/comparison tool.

---

## 6. Frontend Architecture

- **Entry**: `main.tsx` -> `App.tsx` -> `WorkbenchPage.tsx` (single page, no router, no error boundary).
- **Theme**: **Light theme** (`#f7f8fa` canvas, `#ffffff` surfaces, cobalt `#1d4ed8` accent, `Plus Jakarta Sans` + `JetBrains Mono`) — contrary to `README.md:263`, which falsely states "dark workbench theme".
- **State management**: Single monolithic hook `useRepoMind.ts` (461 lines, 30+ `useState` hooks) with no caching layer (TanStack Query/SWR), no AbortController/cancellation, and no URL synchronization.
- **Layout**: Fixed 3-column grid (`270px | minmax(420px, 1fr) | 410px`) with top command bar, left rail (`RepositoryTree`: `Functions` / `Files`), center 6-tab pane (`Architecture`, `Function Graph`, `Impact 1–N`, `AI Assistant`, `Change Timeline`, `Evaluation`), and right drawer (`Context Window` | `Code Viewer` | `Split`).
- **Graph visualization**: `@xyflow/react` v12 with custom `RepoFlowNode` (not memoized) and hand-rolled grid/column layout (`utils/graphLayout.ts`, `MAX_ROWS_PER_SUBCOL = 5`) that causes horizontal sprawl and overlapping edges on medium/large graphs.
