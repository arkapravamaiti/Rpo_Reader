# Rpo_Reader — RepoMind AI (End-to-End Architecture & Guide)

**Rpo_Reader (RepoMind AI)** is a local-first, read-only, MCP-enabled **Code Intelligence & Graph RAG Workbench** for Python repositories (with file, manifest, and README intelligence for polyglot/non-Python projects).

Its core engineering principle is:

> **Analyze a codebase once locally, persist its dependency graph and search index in SQLite, and serve only the exact, evidence-backed dependency context whenever an engineer or AI coding agent needs it.**

RepoMind **never modifies your repository source files**. External coding agents (such as Claude Code or Gemini CLI) read context from RepoMind over MCP or the Context Window, make edits on their own, and RepoMind observes those changes and atomically updates its graph snapshot.

---

## 1. End-to-End Data Flow

```text
GitHub URL / Local Folder / ZIP
        │
        ▼
[1. Ingestion]  repository.py + scanner.py + file_filter.py
        │       Safe clone/extract, .gitignore + secret/binary filtering, SHA-256 hashes
        ▼
[2. AST Parser] python_parser.py + symbol/call/import_extractor.py
        │       Parses Python ASTs (fault-isolated per file) into symbols, imports, calls
        ▼
[3. Graph]      resolver.py + builder.py + traversal.py + impact.py + serializer.py
        │       Resolves CALLS, IMPORTS, INHERITS, CONTAINS, TESTS + flags UNRESOLVED
        ▼
[4. Storage]    SQLite (repomind.db) + FTS5 + snapshots + cache/parsed/
        │       Source of truth; NetworkX MultiDiGraph is cached per (repo_id, snapshot_id)
        ├──────────────────────────────────────────────────────────┐
        ▼                                                          ▼
[5. Graph RAG & AI Assistant]                              [6. Change Intelligence]
  chunker.py → retriever.py → ranker.py → context_builder   watcher.py + git_diff.py
  → assistant.py / gemini.py (optional Gemini 3.5 Flash)     → change_classifier.py → synchronizer.py
        │                                                          │
        └──────────────────────┬───────────────────────────────────┘
                               ▼
                RepoMindService (services.py)
               /                             \
              ▼                               ▼
     FastAPI REST + React UI           MCP Stdio Server
     (http://127.0.0.1:8000)           (10 read-only tools)
```

---

## 2. AI, RAG, Graph & Efficiency Concepts Used

### A. Deterministic AST & Directed Typed Multigraph (Zero LLM Cost)
- Instead of sending thousands of lines of source code to an LLM just to figure out what calls what, RepoMind parses Python locally using `ast.parse` (`parser/`).
- `graph/resolver.py` builds a directed `networkx.MultiDiGraph` with five typed relationships (`CALLS`, `IMPORTS`, `INHERITS`, `CONTAINS`, `TESTS`), supporting relative imports, aliases, `src/` layouts, multi-project monorepos, `self`/`cls` method inheritance, and evidence-only test discovery.
- Dynamic/uncertain expressions (like `getattr(obj, name)()`, subscript callbacks, or external stdlib calls) are **never fabricated**—they are explicitly marked `UNRESOLVED` with file and line evidence.

### B. Hybrid Graph RAG (Token-Budgeted Retrieval)
When you search or ask a question in the Context Window or AI Assistant:
1. **`rag/chunker.py` (`CodeChunker`)**: Splits parsed code at symbol boundaries (functions, async functions, methods, and concise class headers without duplicating child method bodies) so search matches stay sharp.
2. **`rag/retriever.py` (`CodeRetriever`)**: Runs a hybrid local lookup combining:
   - **Exact & suffix identifier matching** directly against graph nodes (`qualified_name`, `name`).
   - **SQLite FTS5 BM25 full-text search** over `code_chunks_fts` with CamelCase/snake_case sub-token expansion.
   - **Optional local embedding hook** (`EmbeddingProvider` protocol for cosine similarity).
3. **`rag/ranker.py` (`ContextRanker`)**: Scores candidates by exact match weight, BM25 score, symbol kind (preferring production functions/methods over test wrappers unless searching for tests), graph degree, and proximity to high-confidence seed matches.
4. **`rag/context_builder.py` (`ContextBuilder`)**: Expands top ranked matches through the NetworkX graph (`ImpactAnalyzer`), then packs context in strict priority order within your configured `token_budget` (default `4,000` tokens):
   - Root symbol source code (`Always`)
   - Level 1 caller/callee metadata + `Related tests` metadata (`Always`)
   - Level 1 and test source snippets (`if budget remains`)
   - Level 2–3 indirect dependency metadata + line-level `EvidenceItem` citations + `unresolved_dependencies`

### C. AI Repository Advisor (`rag/assistant.py` + `rag/gemini.py`)
- **`RepoHealthAuditEngine`** runs a deterministic audit over the active graph and latest benchmark run:
  - **Unused / 0-caller symbols**: Finds production functions/classes with zero incoming `CALLS`, `IMPORTS`, `INHERITS`, or `TESTS` edges (excluding dunders, CLI/HTTP entrypoints, and decorated routes).
  - **Untested hotspots**: High-traffic symbols (`>= 2` callers or `>= 4` callees) with `0` `TESTS` edges.
  - **Complexity & Stub markers**: Long/high-fanout functions (`>= 45` lines or `>= 8` callees) and `TODO`/`FIXME`/`NotImplementedError` stubs.
  - **Unresolved call breakdown**: Separates harmless Python builtins/stdlib calls (`len`, `print`, `json.*`) from dynamic or untyped attribute calls.
  - **Repository README / Manifest / Source Sampling**: Reads `README.md`, `pom.xml`, `package.json`, `pyproject.toml`, `docker-compose.yml`, and non-Python source samples so it can explain polyglot or Java/JS repositories accurately too.
- **`RepoAssistant`** combines the audit + `EvidencePack` + repository file digest and calls **Gemini (`gemini-3.5-flash-lite`)** when `REPOMIND_GEMINI_API_KEY` is configured—or automatically falls back to a deterministic local synthesis engine if offline or unconfigured.

### D. Runtime Speed & Reliability Optimizations
- **Snapshot-keyed LRU Graph Cache** (`services.py`): Caches up to 16 immutable `(repository_id, snapshot_id)` NetworkX graphs in memory, dropping repeated query latency and avoiding redundant SQLite edge reloads.
- **Schema Initialization Cache & WAL Mode** (`storage/database.py`): Applies `schema.sql` once per DB path per process, with `PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = WAL`, `PRAGMA synchronous = NORMAL`, and `PRAGMA busy_timeout = 5000`.
- **Incremental Parsing Cache** (`changes/incremental_indexer.py`): Caches `ParsedFileResult` JSON per `(file_path, content_hash)` so incremental syncs only re-parse changed files while producing a graph 100% identical to a clean full re-index.
- **Atomic Snapshot Activation** (`storage/graph_store.py`): Candidate snapshots are built, validated, and chunk-indexed before swapping `repositories.active_snapshot_id`. Failed updates leave the previous valid snapshot untouched and mark status `STALE`.

---

## 3. How Data Is Stored

All state lives locally under `data/` (configurable via `REPOMIND_DATA_DIR`):

```text
data/
├── repomind.db                           # Central catalog registry of registered repos
└── repositories/
    └── <repository_id>/                  # Isolated workspace per repository
        ├── repomind.db                   # Repository's authoritative SQLite + FTS5 database
        ├── source/                       # Cloned GitHub repo or extracted ZIP (never edited by RepoMind)
        ├── snapshots/                    # Reserved snapshot artifact directory
        └── cache/
            └── parsed/<hash>.json        # Cached ParsedFileResult per (file_path, sha256)
```

### SQLite Tables (`backend/src/repomind/storage/schema.sql`)

| Table | What It Stores |
| --- | --- |
| `repositories` | Repository ID, name, canonical `root_path`, `git_root`, `commit_sha`, `index_status`, and `active_snapshot_id`. |
| `snapshots` | Versioned graph snapshots (`graph_version`, `commit_sha`, `status`, `created_at`) allowing rollback and before/after comparisons. |
| `files` | Scanned files (`path`, `content_hash`, `language`, `size_bytes`, `processable`, `parse_status`). |
| `symbols` | Extracted classes, functions, async functions, methods, signatures, bases, decorators, line ranges, and stable line-independent IDs. |
| `graph_nodes` | Snapshot-scoped `(snapshot_id, id)` nodes (`symbol`, `module`, `external`) used to reconstruct exact NetworkX graphs across restarts. |
| `edges` | Snapshot-scoped `(snapshot_id, id)` directed edges (`relationship`, `resolution`, `evidence_file_path`, `evidence_line`, `confidence`, `expression`). |
| `code_chunks` | Snapshot-scoped symbol/module text chunks and hashes. |
| `code_chunks_fts` | SQLite FTS5 virtual table indexing `qualified_name`, `file_path`, and `content` for fast BM25 search. |
| `change_events` | Recorded `ADDED`, `MODIFIED`, `DELETED`, and `RENAMED` change intelligence events. |
| `index_jobs` | Indexing job history, timestamps, and failure diagnostics. |
| `evaluation_cases` | Stored deterministic/semantic ground-truth benchmark questions. |
| `evaluation_runs` | Persisted JSON evaluation metrics (`graph_metrics`, `retrieval_metrics`, `citation_metrics`, `operational_metrics`). |

---

## 4. Complete Folder-by-Folder & File-by-File Guide

### Repository Root (`Rpo_Reader/`)

| File / Folder | Type | Responsibility |
| --- | --- | --- |
| `README.md` | File | End-to-end architecture, Graph RAG/AI design, SQLite schema, UI guide, and complete file/folder reference. |
| `.env.example` | File | Template environment variables (`REPOMIND_DATA_DIR`, `REPOMIND_CONTEXT_TOKEN_BUDGET`, `REPOMIND_GEMINI_API_KEY`, `REPOMIND_GEMINI_MODEL`). Copy to `.env` for local overrides (`.env` is git-ignored). |
| `.gitignore` | File | Excludes local virtual environments, caches, SQLite workspace databases (`data/*.db*`, `data/repositories/`), built frontend assets (`frontend/dist/`), `node_modules/`, and secret `.env` files. |
| `docker-compose.yml` | File | Multi-container Docker Compose definition launching the FastAPI `backend` service on port `8000` (with `git` + `.[all]`) and Vite `frontend` service on port `5173`. |
| `config/` | Folder | Default runtime configuration files shared across deployments. |
| `config/default.yaml` | File | Baseline YAML defaults (`app_name`, `max_file_size_bytes`, `max_repo_size_bytes`, `max_files`, `context_token_budget`, `git_timeout_seconds`, `gemini_model`). |
| `data/` | Folder | Local runtime storage root (git-ignored databases and cloned workspaces). |
| `data/.gitkeep` | File | Preserves the empty `data/` mount directory in Git while database/repository files stay ignored. |
| `eval/` | Folder | Benchmark datasets, ground truth suites, and exported evaluation reports. |
| `eval/datasets/.gitkeep` | File | Preserves the `eval/datasets/` directory for custom JSON benchmark datasets. |
| `eval/ground_truth/.gitkeep` | File | Preserves `eval/ground_truth/` for curated golden dependency/retrieval cases. |
| `eval/reports/.gitkeep` | File | Preserves `eval/reports/` where `scripts/run_benchmark.py` outputs JSON & Markdown reports. |
| `scripts/` | Folder | Standalone CLI operational scripts for headless indexing, graph rebuilding, and benchmarking. |
| `scripts/index_repository.py` | File | CLI entrypoint to register a local folder path, run initial indexing, and print file/symbol/edge counts. |
| `scripts/rebuild_graph.py` | File | CLI entrypoint to trigger a clean forced graph re-index (`force=True`) for an existing repository ID. |
| `scripts/run_benchmark.py` | File | CLI entrypoint executing `BenchmarkRunner`, persisting results to SQLite, and writing `.json`/`.md` reports under `eval/reports/`. |
| `backend/` | Folder | Installable Python modular monolith (FastAPI, AST parser, NetworkX graph engine, SQLite storage, Graph RAG, MCP server, change watcher, tests). |
| `frontend/` | Folder | React + TypeScript + `@xyflow/react` interactive engineering workbench UI. |

---

### Backend Package (`backend/` & `backend/src/repomind/`)

| File / Folder | Responsibility |
| --- | --- |
| `backend/pyproject.toml` | Package specification (`repomind`), core dependencies, optional extras (`watch`, `mcp`, `gemini`, `all`, `dev`), `*.sql` package-data rule, `repomind-mcp` console entrypoint, and pytest configuration. |
| `backend/src/` | Source-layout root keeping `repomind` cleanly isolated for editable/wheel installs. |
| `backend/src/repomind/` | Main Python package namespace containing all core subsystems and adapters. |
| `backend/src/repomind/__init__.py` | Package docstring and `__version__` metadata (`0.1.0`). |
| `backend/src/repomind/config.py` | `Settings` (`pydantic-settings` loading `.env` / `REPOMIND_*`), positive limit validators, path helpers, and structured JSON logging setup. |
| `backend/src/repomind/contracts.py` | Shared Pydantic v2 schemas and enums across ingestion, AST, graph, RAG, assistant, API, changes, and evaluation layers. |
| `backend/src/repomind/exceptions.py` | Typed `RepoMindError` exception hierarchy (`ValidationError`, `RepositoryNotFoundError`, `PathSecurityError`, etc.) mapped cleanly to HTTP/MCP error envelopes. |
| `backend/src/repomind/services.py` | Unified `RepoMindService` application facade shared by both FastAPI and MCP, managing indexing workflows, query methods, and the snapshot-keyed LRU graph cache. |
| **`ingestion/`** | **Safe repository acquisition, file discovery, and filtering** |
| `ingestion/__init__.py` | Package marker and exports for repository ingestion components. |
| `ingestion/repository.py` | Validates local paths, safely extracts ZIP archives (ZipSlip/symlink guards), clones HTTPS GitHub URLs, detects Git root/SHA, and registers repository metadata. |
| `ingestion/scanner.py` | Read-only recursive file discovery, streaming SHA-256 hashing, duplicate-path rejection, and file-count/size guardrails. |
| `ingestion/file_filter.py` | Nested `.gitignore` matcher, built-in directory/binary exclusions, secret-file blocking, invalid-filename check, and symlink-escape protection. |
| **`parser/`** | **Fault-isolated Python AST parsing, lexical extraction, and multi-language adapters** |
| `parser/__init__.py` | Package marker and exports for AST parsers and extractors. |
| `parser/python_parser.py` | Fault-isolated `ast.parse` runner converting `.py` files into `ParsedFileResult` objects without failing the whole repo on syntax/encoding errors. |
| `parser/symbol_extractor.py` | Extracts classes, methods, async methods, functions, async functions, nested functions, signatures, decorators, bases, and line-independent stable symbol IDs. |
| `parser/call_extractor.py` | Extracts call expressions (including `super()`, fluent `Cls().method()`, literal string receivers, and dynamic expressions) attributed to enclosing lexical scopes. |
| `parser/import_extractor.py` | Extracts `import` and `from ... import ...` statements with aliases, relative `level`, and wildcard flags. |
| `parser/type_extractor.py` | Extracts parameter annotations, return types, `self.<attr>` / local constructor bindings, and callback/DI/decorator references (`Depends(...)`). |
| `parser/analyzers/` | Pluggable multi-language analyzer protocol, registry, Python deep-AST adapter, and structural TypeScript/JavaScript/Java/Go extractors. |
| `parser/analyzers/__init__.py` | Exposes `LanguageAnalyzerRegistry`, `build_default_registry()`, and language adapters. |
| `parser/analyzers/base.py` | `LanguageAnalyzer` protocol, `AnalyzerCapability` (`deep_ast` vs `structural`), and `LanguageAnalyzerRegistry` dispatcher. |
| `parser/analyzers/python_analyzer.py` | `PythonLanguageAnalyzer` wrapping `PythonParser` (`capability="deep_ast"`). |
| `parser/analyzers/structural_analyzers.py` | Structural class/interface/function/import extractors for TypeScript, JavaScript, Java, and Go without fabricating runtime call graphs. |
| **`graph/`** | **Typed directed multigraph resolution, traversal, and architecture intelligence** |
| `graph/__init__.py` | Package marker and exports for graph resolution and traversal. |
| `graph/resolver.py` | Resolves imports (local + stdlib vs external SDK), `super()` MRO calls, inferred `self.<attr>`/param/local calls, callbacks, inheritance, containment, `TESTS`, and structured unresolved categories. |
| `graph/builder.py` | Constructs and validates structural invariants of `networkx.MultiDiGraph`. |
| `graph/traversal.py` | Direct caller/callee queries, depth `1..N` BFS traversal, and directed `CALLS` execution path search. |
| `graph/impact.py` | Computes Level `1..N` blast radius, related tests, and unresolved dependencies around a target symbol. |
| `graph/serializer.py` | Converts subgraphs and module-level `IMPORTS` architecture projections into API/UI JSON payloads. |
| `graph/architecture_intel.py` | Tarjan SCC / cycle detector (`module_import`, `package_import`, `inheritance`) and architecture anti-pattern analyzer (God modules, high coupling hubs, structural duplicates). |
| **`storage/`** | **SQLite + FTS5 persistence and atomic snapshot activation** |
| `storage/__init__.py` | Package marker and exports for database stores. |
| `storage/schema.sql` | Authoritative SQLite + FTS5 DDL tables, foreign keys, and indexes. |
| `storage/database.py` | Connection manager (`WAL`, `foreign_keys`, cached schema initialization) and central repository registry persistence. |
| `storage/repository_store.py` | Per-repo inventory, index status updates, index jobs, and file parse status persistence. |
| `storage/graph_store.py` | Snapshot-scoped node/edge persistence, atomic candidate snapshot activation, rollback, and `nx.MultiDiGraph` reconstruction. |
| `storage/search_store.py` | Snapshot-scoped chunk storage and safe FTS5 BM25 query execution. |
| **`rag/`** | **Hybrid Graph RAG retrieval, ranking, budgeting, and AI explanations** |
| `rag/__init__.py` | Package marker and exports for Graph RAG and assistant services. |
| `rag/chunker.py` | Generates symbol-level and fallback module chunks for FTS5 indexing without duplicating method bodies into class chunks. |
| `rag/retriever.py` | Hybrid exact identifier, FTS5 BM25 (with CamelCase/snake_case expansion), and optional local embedding retrieval. |
| `rag/ranker.py` | Deterministic relevance + symbol-type + graph-proximity ranker. |
| `rag/context_builder.py` | Priority-ordered, token-budgeted `EvidencePack` assembler. |
| `rag/gemini.py` | Optional `google-genai` wrapper (`gemini-3.5-flash-lite`) with transient network retry and automatic model/local fallback. |
| `rag/assistant.py` | `RepoHealthAuditEngine` and `RepoAssistant` powering project explanations, dead-code audits, test gaps, and metric optimization advice. |
| **`changes/`** | **File watching, Git diff analysis, and incremental snapshot syncing** |
| `changes/__init__.py` | Package marker and exports for change intelligence components. |
| `changes/watcher.py` | `DebouncedChangeQueue` and `RepositoryWatcher` (watchdog/watchfiles/stat fallback) coalescing rapid editor saves. |
| `changes/git_diff.py` | Read-only `git status` and unified diff hunk line-range inspector. |
| `changes/change_classifier.py` | Classifies added/removed/renamed files, import diffs, and body vs signature symbol changes. |
| `changes/incremental_indexer.py` | Re-parses only modified/added Python files while reusing `(file_path, hash)` cache for unchanged files. |
| `changes/synchronizer.py` | Validates and atomically swaps updated graph/search snapshots and records `change_events`. |
| **`mcp/`** | **Read-only Model Context Protocol server for external coding agents** |
| `mcp/__init__.py` | Package marker and exports for the MCP adapter. |
| `mcp/tools.py` | Validates tool parameters and dispatches the 10 read-only MCP tools to `RepoMindService`. |
| `mcp/server.py` | JSON-RPC 2.0 stdio transport (`initialize`, `tools/list`, `tools/call`) for Claude Code and Gemini CLI. |
| **`api/`** | **FastAPI HTTP routes, validation, and static frontend hosting** |
| `api/__init__.py` | Package marker and exports for API routers. |
| `api/app.py` | FastAPI factory, `/health`, CORS, structured `ErrorResponse` handlers, and built `frontend/dist` SPA serving. |
| `api/deps.py` | Shared `get_service` FastAPI dependency injection helper used across all API routers. |
| `api/repositories.py` | Repository registration (`path` / `github_url`), indexing triggers, status polling, file tree, symbols, and suggested query endpoints. |
| `api/graph.py` | Architecture graph, circular dependency cycles (`/cycles`), module details, symbol details/dependencies/impact/tests, execution paths, and safe source snippet endpoints. |
| `api/search.py` | `POST /api/search` Graph RAG search endpoint. |
| `api/changes.py` | Change history, incremental sync trigger, and change-context endpoints. |
| `api/evaluation.py` | Benchmark evaluation runner and history endpoints. |
| `api/assistant.py` | `GET /api/repositories/{id}/audit` and `POST /api/assistant/ask` AI Advisor endpoints. |
| **`evaluation/`** | **Deterministic benchmark generation and accuracy/latency scoring** |
| `evaluation/__init__.py` | Package marker and exports for evaluation metrics and benchmarks. |
| `evaluation/ground_truth.py` | Ground-truth dataset schemas (`deterministic`, `semantic`, `change_impact`) and JSON/SQLite helpers. |
| `evaluation/dataset_generator.py` | Auto-generates deterministic caller/callee/citation questions from `ResolvedGraph`. |
| `evaluation/graph_metrics.py` | Computes `edge_precision`, `edge_recall`, `impact_precision`, `impact_recall`, `execution_path_accuracy`. |
| `evaluation/retrieval_metrics.py` | Computes `recall_at_5`, `precision_at_5`, `mrr`, `context_coverage`. |
| `evaluation/citation_metrics.py` | Validates `source_evidence` citations against expected lines and actual disk files. |
| `evaluation/benchmark.py` | Runs end-to-end benchmarks, records latencies/tokens, saves SQLite runs, and renders Markdown reports. |

### Backend Tests (`backend/tests/`)

| File / Folder | Coverage |
| --- | --- |
| `backend/tests/unit/` | Fast isolated tests verifying each subsystem's inputs, outputs, and edge cases. |
| `backend/tests/unit/test_scanner.py` | Batch 1 tests for configuration validation, `.gitignore`/secret/symlink filtering, hashing, and SQLite inventory persistence. |
| `backend/tests/unit/test_parser.py` | AST parsing fault isolation, nested/async functions, methods, calls, imports, and stable line-independent symbol IDs. |
| `backend/tests/unit/test_graph.py` | Import/call/inheritance/test edge resolution, golden-graph precision/recall, traversal, and Level 1–N impact analysis. |
| `backend/tests/unit/test_storage.py` | Snapshot persistence, atomic activation, previous-snapshot rollback, foreign keys, and FTS5 search. |
| `backend/tests/unit/test_rag.py` | Symbol chunking, FTS5/exact/embedding hybrid retrieval, ranking, token-budget packing, and mocked Gemini formatting. |
| `backend/tests/unit/test_assistant.py` | `RepoHealthAuditEngine` heuristics, `RepoAssistant` improvement/metric queries, and polyglot README/file project explanation tests. |
| `backend/tests/unit/test_hotspots.py` | Direct unit tests for repository IDs, signatures, hashes, incremental caching, edge deduplication, MCP registry specs, and comment/AST marker scanning. |
| `backend/tests/unit/test_architecture_intel.py` | Circular dependency detection (`module_import`, `package_import`, `inheritance`), lazy-import exclusion, and `/cycles` + `/audit` API contract tests. |
| `backend/tests/unit/test_analyzers.py` | Multi-language `LanguageAnalyzerRegistry` tests across Python, TypeScript, JavaScript, Java, and Go. |
| `backend/tests/unit/test_changes.py` | Git diff hunk inspection, debounced queue, body/signature/import change classification, and incremental vs full re-index parity. |
| `backend/tests/unit/test_evaluation.py` | Deterministic benchmark generation, metrics calculation, intentional graph error detection, and SQLite run persistence. |
| `backend/tests/integration/` | Cross-layer HTTP & MCP protocol contract tests. |
| `backend/tests/integration/test_api.py` | End-to-end `FastAPI` + `RepoMindService` tests across registration, indexing, graph queries, search, changes, and evaluation. |
| `backend/tests/integration/test_mcp.py` | MCP JSON-RPC 2.0 stdio handshake (`initialize`, `tools/list`, `tools/call`) and parity checks against backend outputs. |
| `backend/tests/acceptance/` | Full lifecycle acceptance simulation. |
| `backend/tests/acceptance/test_end_to_end.py` | Simulates repository import, agent MCP lookup, external file edit, incremental sync, before/after diff, and benchmark validation. |

### Frontend (`frontend/` & `frontend/src/`)

| File / Folder | Responsibility |
| --- | --- |
| `frontend/index.html` | HTML document shell loading Google Fonts (`Plus Jakarta Sans`, `JetBrains Mono`) and mounting `/src/main.tsx`. |
| `frontend/package.json` | React 18, `@xyflow/react`, `lucide-react`, TypeScript, and Vite build scripts (`dev`, `build`, `preview`). |
| `frontend/package-lock.json` | Locked npm dependency tree for deterministic installs. |
| `frontend/tsconfig.json` | Strict TypeScript compiler configuration (`strict`, `noUnusedLocals`, `noUnusedParameters`). |
| `frontend/vite.config.ts` | Vite bundler config proxying `/api` and `/health` calls to the local backend (`127.0.0.1:8000`). |
| `frontend/src/` | React application source root. |
| `frontend/src/main.tsx` | React 18 `StrictMode` root entry mounting `<App />` and global styles. |
| `frontend/src/App.tsx` | Top-level application component importing `@xyflow/react/dist/style.css` and rendering `WorkbenchPage`. |
| `frontend/src/index.css` | Design tokens, layout styling, dark workbench theme, and React Flow edge/node animation rules. |
| `frontend/src/vite-env.d.ts` | Vite client ambient TypeScript declarations. |
| `frontend/src/types/repomind.ts` | TypeScript interfaces matching all FastAPI / `contracts.py` payloads. |
| `frontend/src/services/api.ts` | Typed `fetch` client wrapping `/api/*` and `/health` endpoints with structured error extraction. |
| `frontend/src/hooks/useRepoMind.ts` | Central React state hook coordinating repository registration/polling, graph focus, search, AI Assistant history, changes, and benchmarks. |
| `frontend/src/utils/graphLayout.ts` | Left-to-right wrapped topological & neighborhood graph layout helpers, custom node roles, and hover/click edge spotlighting. |
| `frontend/src/components/GraphNodes/RepoFlowNode.tsx` | Custom React Flow node card with source/target handles, role tags, and `in← · out→` connection counts. |
| `frontend/src/components/RepositoryTree/RepositoryTree.tsx` | Left rail toggling between searchable `Functions` directory and hierarchical `Files` tree. |
| `frontend/src/components/ArchitectureGraph/ArchitectureGraph.tsx` | Module-level `IMPORTS` canvas + clickable Selected Module Inspector (contained functions, connected modules, cross-module calls). |
| `frontend/src/components/FunctionGraph/FunctionGraph.tsx` | Focused symbol neighborhood canvas (`callers → focal → callees/unresolved`), direction/relationship filters, and clickable chips. |
| `frontend/src/components/ImpactGraph/ImpactGraph.tsx` | Depth `L1–L4` blast-radius canvas highlighting downstream/upstream impacted functions and linked tests. |
| `frontend/src/components/AssistantPanel/AssistantPanel.tsx` | AI Repository Advisor chat tab with live audit strip, starter prompts, clickable findings, and Gemini/Local badge. |
| `frontend/src/components/ContextWindow/ContextWindow.tsx` | Graph RAG query bar, token budget meter, live `Exact Updates & AI Sync State`, suggestions, and `Copy prompt` / `Copy JSON`. |
| `frontend/src/components/CodeViewer/CodeViewer.tsx` | Read-only line-numbered source viewer with exact symbol range highlighting and decorator badges. |
| `frontend/src/components/ChangeTimeline/ChangeTimeline.tsx` | Displays `ADDED` / `MODIFIED` / `DELETED` / `RENAMED` events and triggers incremental sync. |
| `frontend/src/components/EvaluationPanel/EvaluationPanel.tsx` | Displays benchmark metrics and run history, and triggers deterministic evaluations. |
| `frontend/src/pages/WorkbenchPage.tsx` | Full-viewport 3-column engineering workbench shell tying command bar, left rail, center canvas, and right drawer together. |

---

## 5. Frontend Page Guide — Meaning of Every Element

### Top Command Bar
- **Repository Input + `Analyze repository`**: Paste any HTTPS GitHub URL (e.g. `https://github.com/arkapravamaiti/FDE_chat_Ember_leaf.git`) or local folder path to clone/register and index it.
- **Repository Dropdown**: Switch between already-indexed repositories stored in `data/`.
- **`AI Assistant · Gemini` Button**: Jumps straight to the AI Repository Advisor (`Gemini` badge when an API key is configured, `AI Assistant` in local mode).
- **Status Pill (`READY · v2`, `INDEXING`, `STALE`, `FAILED`)**: Shows index freshness and the active graph snapshot version.
- **`Refresh`**: Forces a full re-scan and rebuilds a new snapshot.

### Left Rail (`Functions` & `Files`)
- **`Functions (N)`**: Lists every extracted class, function, async function, method, and test with `caller← · callee→` counts. Filter by `all`, `functions`, `classes`, or `tests`. Clicking any function opens its `Function Graph` and highlights its lines in `Code Viewer`.
- **`Files`**: Hierarchical directory tree of scanned files. Clicking any file opens it in `Code Viewer`.

### Center Workbench Tabs & Graph Colors
- **Node Role Badges**:
  - **Focused** (blue border): Currently selected module or symbol.
  - **Caller** (blue tag): Symbol calling into the focused symbol.
  - **Callee** (green tag): Symbol called by the focused symbol.
  - **Impacted** (Level 1–4): Downstream/upstream functions reached in `Impact 1–N`.
  - **Test** (emerald card): Test function with graph-verified `TESTS` evidence.
  - **Unresolved** (amber dashed card/edge): Dynamic call (`getattr`), external library, or Python builtin that AST cannot statically bind to a local file.
- **Hover/Click Spotlight**: Hovering or clicking any node highlights incoming edges in **cobalt**, outgoing edges in **emerald**, and dims unrelated nodes/edges so you immediately see who connects to whom.
- **`Architecture` Bottom Strip**: Clicking a module shows all functions inside it, connected modules (`← upstream`, `→ downstream`), and cross-module function calls.

### Right Drawer (`Context Window` | `Code Viewer` | `Split`)
- **`Agent Context & Updates` / `MCP JSON`**: Packages the focused function's connected callers/callees, `Exact Updates` (`git_changes`, `changed_symbols`, `affected_symbols`), and the Graph RAG `EvidencePack` into a ready-to-paste Markdown prompt (**`Copy prompt`**) or structured JSON (**`Copy JSON`**) for Claude Code, Gemini CLI, or other AI tools.
- **`Context budget` bar**: Shows `estimated_tokens / token_budget` (`1.5k`, `4k`, `8k`) so prompts stay compact instead of dumping entire repositories.
- **`Suggested queries & hotspots`**: Automatically derived from high-caller and high-callee functions in the active repository.

### Evaluation Metrics Meaning
- **Files / Python**: Total eligible non-binary files vs parsed `.py` modules.
- **Symbols Extracted**: Total classes, functions, async functions, and methods found in Python files.
- **Graph Edges**: Total typed relationships (`CALLS`, `IMPORTS`, `INHERITS`, `CONTAINS`, `TESTS`).
- **Unresolved Calls**: Calls to Python builtins/stdlib (e.g. `len`, `print`, `.append`), external SDKs, or dynamic expressions (`getattr`). Check **AI Assistant** for the exact stdlib vs dynamic split.
- **Edge Precision / Recall**: Accuracy of resolved call edges against deterministic ground truth (`1.00 / 1.00` = no missing or fabricated edges).
- **Retrieval Recall@5 & MRR**: Whether Graph RAG retrieves the right root symbol in the top 5 (`Recall@5`) and at rank #1 (`MRR = 1.00`).
- **Citation Accuracy**: Percentage of `file:line` citations that match ground truth and point to valid file lines.
- **Avg Query Latency & Avg Context Tokens**: Average milliseconds per Graph RAG search and average tokens packaged per response.

---

## 6. Quick Start, Tests & MCP Setup

### Backend + Built UI (Single Port `8000`)

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -e ".[all,dev]"
uvicorn repomind.api.app:create_app --factory --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`.

### Frontend Development Mode (Hot Reload on `5173`)

```bash
cd frontend
npm install
npm run dev
```

### Run Automated Tests

```bash
cd backend
pytest tests -v
```

### Optional Gemini Configuration (`.env`)

```env
REPOMIND_DATA_DIR=data
REPOMIND_CONTEXT_TOKEN_BUDGET=4000
REPOMIND_GEMINI_API_KEY=your_api_key_here
REPOMIND_GEMINI_MODEL=gemini-3.5-flash-lite
```

### Connect Claude Code / Gemini CLI via MCP (Read-Only)

```json
{
  "mcpServers": {
    "repomind": {
      "command": "python",
      "args": ["-m", "repomind.mcp.server"],
      "env": {
        "REPOMIND_DATA_DIR": "/path/to/repomind-ai/data"
      }
    }
  }
}
```
