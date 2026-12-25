# Implementation Gap Analysis — RepoMind 2.0

> Compares actual verified implementation in `Rpo_Reader` (commit `e43406a`) against the 14 target capabilities for **RepoMind 2.0**.

---

## 1. Feature Maturity Classification

Legend:
1. **Fully implemented & tested** — verified in source code and covered by meaningful automated tests.
2. **Implemented but insufficiently tested** — working implementation exists, but key edge cases, UI paths, or real-world scales lack automated verification.
3. **Partially implemented** — core pieces exist, but significant functionality is missing, unwired, or restricted (e.g., Python-only).
4. **Planned but not implemented** — absent from codebase (or only placeholder directories/docs).
5. **Broken or unreliable** — contains logic flaws, misleading outputs, or critical defects.

| Feature / Subsystem | Status | Evidence & Notes |
| --- | :---: | --- |
| Local / GitHub repository ingestion & safe filtering | **2** | Safe ZipSlip/symlink/secret/`.gitignore` filtering well unit-tested (`test_scanner.py`). GitHub clone (`--depth 1`) and ZIP upload API endpoint are missing/untested end-to-end. |
| Python AST parsing & symbol/import/call/type extraction | **1** | Fault-isolated `ast.parse` with stable IDs, decorators, `super()`, type bindings, callbacks. Well covered by `test_parser.py`, `test_graph.py`, `test_hotspots.py`. |
| Multi-language structural analyzers (TS/JS/Java/Go) | **3** | Implemented in `parser/analyzers/structural_analyzers.py` and tested in `test_analyzers.py`, but **completely unwired** from `scanner.py`, `services.py`, and `synchronizer.py`. Non-Python repos produce 0 symbols/nodes/edges in DB. |
| Dependency graph resolution & evidence storage | **1** | Solid Python resolver (`graph/resolver.py`) with 5 typed relationships, line evidence, categorized `UNRESOLVED` edges. ~81.8% project call resolution verified on `rpo-reader` itself. |
| Architecture graph & cycle/anti-pattern intelligence | **2** | Backend SCC/cycle detection (`architecture_intel.py`) tested in `test_architecture_intel.py`. Frontend `getCircularDependencies()` is unused; no cycle overlay or architecture diagram layers; regex-based god-module/duplicate heuristics are basic. |
| Execution flow tracing | **2** | Backend BFS/`all_simple_paths` + API `/paths` + MCP `get_execution_path` work and are tested (`test_graph.py`, `test_api.py`, `test_mcp.py`). **Zero frontend UI or API client support.** No branching/sequence/entry-to-sink visualization. |
| Graph RAG retrieval & token-budgeted context packing | **2** | Exact + FTS5 + `ContextRanker` + `ContextBuilder` work (`test_rag.py`). `LocalLexicalEmbedder` uses non-deterministic Python `hash()` (no real semantic embeddings). No vector store. |
| AI codebase assistant & health audit | **2** | Deterministic audit + optional Gemini work (`test_assistant.py`). Intent routing is naive keyword matching; Gemini prompt has no true multi-turn tool-calling or RAG grounding loop; frontend markdown renderer lacks code blocks/tables/links. |
| Incremental indexing & change classification | **2** | `IncrementalIndexer` + `ChangeClassifier` + `GraphSynchronizer` tested for parity vs clean re-index (`test_changes.py`). Mutates `files`/`symbols` before snapshot activation (partial rollback flaw). |
| Real-time filesystem watcher (`RepositoryWatcher`) | **3** | Implemented in `changes/watcher.py` (`DebouncedChangeQueue` unit-tested). **Never instantiated or started by the API or MCP server.** |
| Git diff & commit/snapshot comparison | **3** | `GitDiffInspector` handles working tree + optional `base_ref` (`--depth 1` breaks clones!). **No snapshot-vs-snapshot graph diff** API, service, or UI. |
| Evaluation framework & benchmark runner | **5** | **Tautological ground truth**: `DeterministicDatasetGenerator` derives expected edges from RepoMind's own `ResolvedGraph` (`edge_precision/recall ≈ 1.0` by construction). `impact_precision` mixes depth-1 ground truth with depth-2 queries. Two incompatible `evaluation_runs` JSON schemas. `eval/` dirs empty. |
| MCP server & external agent integration | **3** | 10 read-only tools work with strict Pydantic validation (`test_mcp.py`). Hand-rolled JSON-RPC (ignores `mcp` SDK); no `resources`/`prompts`; no `list_repositories`/audit/cycles/source tools; echoes arbitrary `protocolVersion`; no Streamable HTTP/SSE. |
| Frontend engineering workbench | **3** | Functional 3-column UI compiling cleanly (`tsc --noEmit` exit 0). Zero frontend tests; no routing; no execution path UI; no cycle view; no snapshot diff UI; naive React Flow layout; hook race conditions & double-loads; `indexRepository` runs synchronously only. |
| Background job orchestration | **5** | `POST /api/repositories/{id}/index` uses FastAPI `BackgroundTasks` returning hardcoded `id="queued"` with no tracking/cancel/dedup; frontend bypasses it (`sync=true`). |
| Automated test generation | **4** | Not implemented. |
| Browser & API testing automation | **4** | Not implemented. |
| Test result evaluation & failure triage | **4** | Not implemented. |
| Root cause analysis (RCA) | **4** | Not implemented. |
| Software quality reporting (exports/trends/gates) | **4** | Basic read-only `/audit` JSON and single Markdown benchmark string only; no trend history, PDF/HTML/SARIF export, or CI quality gates. |

---

## 2. Capability Gap Matrix (A–N)

| ID | Target Capability | Current State | Maturity | Key Gaps to Reach RepoMind 2.0 |
| --- | --- | --- | :---: | --- |
| **A** | Repository intelligence | Deep Python AST + file tree + README/manifest sampling | **Partial (3)** | Wire `LanguageAnalyzerRegistry` into ingestion/graph; upgrade TS/JS/Java/Go from regex to **tree-sitter** ASTs with call/type resolution; add repo-level summary, framework/entrypoint detection (FastAPI, Django, Flask, Spring, Express, Next.js), and service/monorepo topology discovery. |
| **B** | System architecture visualization | Flat module-level `IMPORTS` graph via custom column layout | **Partial (3)** | Go beyond GitDiagram: adopt **ELK.js/Dagre** hierarchical layout with collapsible package/service clusters, architecture layer inference (API → Service → Domain → Storage → External), C4-style drill-down (System → Container → Module → Symbol), cycle highlighting, Mermaid/SVG/PNG export, and interactive diagram filtering. |
| **C** | File and function dependency graphs | Module `IMPORTS` + symbol 1-hop neighborhood in React Flow | **Implemented / Untested UI (2–3)** | Add multi-hop file dependency graph, class hierarchy (`INHERITS`) diagram, cross-file call edges, interactive path expansion/collapse, search-and-focus inside graph, minimap on all graphs, and virtualized/culled rendering for 500+ node repos. |
| **D** | Execution flow tracing | Backend `all_simple_paths` + API `/paths` + MCP tool | **Partial (3)** | Build interactive **Execution Flow Tracer UI** (pick start/end or entrypoint → auto-discover routes/handlers/CLI entrypoints); render step-by-step **sequence/swimlane view** and call tree with line citations, async boundaries, conditional/branch hints, and side-effects (DB/HTTP/file I/O). |
| **E** | Evidence-backed graph relationships | Every edge has `evidence_file_path`, `evidence_line`, `confidence`, `expression`, `resolution_category` | **Implemented (1)** | Expose `resolution_category` and `confidence` in frontend TypeScript types & UI edge tooltips; track **multi-site evidence** (keep call counts/locations cleanly); separate AST-verified vs inferred vs heuristic edges visually; fix snapshot-scoping on `files`/`symbols` so historical evidence stays immutable. |
| **F** | AI codebase assistant | Keyword-routed intent + single-shot Gemini or local templates | **Partial (3)** | Replace keyword routing with **structured tool-calling / agentic RAG** over `RepoMindService`; add real semantic vector embeddings (sentence-transformers/local ONNX or configurable provider); replace `LocalLexicalEmbedder` Python `hash()`; support streaming SSE responses, persisted chat history per repo/snapshot, rich Markdown + code-block rendering, and clickable inline citations verifying every claim against graph evidence. |
| **G** | Commit and snapshot comparison | `snapshots` table + `GitDiffInspector` (working tree / `base_ref`) | **Partial (3)** | Stop shallow `--depth 1` clones (or support configurable depth + fetch); add **snapshot-to-snapshot & commit-to-commit graph diff engine** (added/removed/modified nodes, edges, cycles, coupling delta, unresolved delta); expose REST + MCP + visual side-by-side diff graph UI with snapshot rollback. |
| **H** | Change impact analysis | Level `1..N` BFS around a single symbol + `change-context` | **Implemented / Insufficient UI (2)** | Expand from single-symbol blast radius to **PR/commit/diff-level aggregated blast radius** with risk scoring (fan-in, untested hotspots, signature breaks, contract/schema changes, API route impact), prioritized test selection (`pytest` nodeids), and visual overlay on the architecture graph. |
| **I** | MCP integration | Custom stdio JSON-RPC server with 10 read-only tools | **Partial (3)** | Migrate to official `mcp` Python SDK (`FastMCP` / `Server`); add `resources` (e.g., `repomind://repos`, `repomind://repos/{id}/overview`, `.../audit`, `.../cycles`) and `prompts` (e.g., `analyze_change_impact`, `trace_bug_flow`); add missing tools (`list_repositories`, `get_circular_dependencies`, `get_repo_audit`, `get_module_details`, `get_source_snippet`, `compare_snapshots`); add Streamable HTTP/SSE transport; validate MCP protocol versions. |
| **J** | Automated test generation | None | **Not implemented (4)** | Design LLM + AST-guided test generator targeting `untested_hotspots` and `changed_symbols`; emit pytest/unit/integration stubs strictly into an isolated preview/patch/sandbox workflow (never silently mutating user repos — honor read-only invariant unless explicitly approved). |
| **K** | Browser and API testing | None | **Not implemented (4)** | Add API schema/route discovery (FastAPI OpenAPI, Flask/Express routes) + Playwright-based browser smoke/E2E runner executing inside an isolated sandboxed worker with network/filesystem guardrails, screenshot/console/trace capture, and explicit user consent. |
| **L** | Test result evaluation | None (only static `TESTS` call edges) | **Not implemented (4)** | Ingest pytest JUnit XML / coverage.py / Playwright traces; map runtime failures & line coverage back onto graph nodes (replace heuristic `TESTS` edges with verified coverage edges labeled `runtime_verified`); track pass/fail/flakiness across snapshots. |
| **M** | Root cause analysis | None | **Not implemented (4)** | Given a stack trace, failing test, or HTTP 5xx log, parse frame/file/line → map onto graph snapshot → correlate recent `git diff` / `change_events` → trace upstream callers/data flow → rank suspect symbols/commits with evidence-backed hypotheses and suggested fixes. |
| **N** | Software quality reporting | Basic `/audit` JSON + benchmark Markdown string | **Partial (3)** | Unify quality metrics schema (maintainability, cyclomatic/cognitive complexity, coupling, cohesion, cycle count, dead code, test coverage, resolution coverage, security smells); persist longitudinal trend snapshots; export HTML/PDF/Markdown/SARIF reports; support configurable CI quality gates and PR summaries. |
