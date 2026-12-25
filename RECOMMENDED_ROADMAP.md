# Recommended Roadmap — Evolving Rpo_Reader into RepoMind 2.0

> Grounded directly in the verified architecture, gap analysis, and technical debt audit (2026-12-24).  
> **Principle**: Evolve the existing modular monolith incrementally — preserve the working Python AST resolver, NetworkX multigraph, SQLite/FTS5 store, and evidence-backed contracts while fixing structural flaws first.

---

## Dependency Overview

```mermaid
flowchart LR
    P0["Phase 0: Hardening & Fixes"] --> P1["Phase 1: Schema, Jobs & Evaluation"]
    P1 --> P2["Phase 2: Polyglot AST & Deep Intel"]
    P1 --> P3["Phase 3: MCP SDK v2 & Snapshot Diff"]
    P2 --> P4["Phase 4: Frontend Redesign & Execution UI"]
    P3 --> P4
    P4 --> P5["Phase 5: Agentic AI Assistant & Quality Reports"]
    P5 --> P6["Phase 6: Automated Testing, Verification & RCA"]
```

---

## Phase 0 — Security, Correctness & Developer Hygiene (Foundation)

**Goal**: Eliminate critical security vulnerabilities, deterministic bugs, and drift before adding features.  
**Dependencies**: None (start immediately).

1. **Security hardening**:
   - Enforce `FileFilter` secret/binary/extension checks inside `RepoMindService.get_source_snippet()` (`SEC-07`).
   - Add `REPOMIND_ALLOWED_REPO_ROOTS` allowlist for local path registration and default Docker/server binding guidance to `127.0.0.1` (`SEC-01`).
   - Add host/IP allowlist validation to `validate_github_url()` to prevent internal-network SSRF (`SEC-02`).
   - Fix case-insensitive XML fence escaping in `sanitize_untrusted_text()` and apply it inside `GeminiClient.format_prompt()` (`SEC-06`).
   - Restrict CORS methods/headers and fix fallback Gemini model constant (`SEC-04`, `BUG-08`).
2. **Quick correctness fixes**:
   - Replace Python `hash()` in `LocalLexicalEmbedder` with deterministic `hashlib.blake2b` (`BUG-06`).
   - Unify `evaluation_runs.metrics_payload` schema and move SQL persistence out of `api/evaluation.py` into a service/runner method (`BUG-05`).
   - Fix `toggleExternalImports` error handling, `registerAndIndex` double load, `EvaluationPanel` misleading `?? 1` defaults, and `ContextWindow` hardcoded `` ```python `` fence (`BUG-09`–`BUG-13`).
   - Sync `frontend/src/types/repomind.ts` with backend `contracts.py` (`resolution_category`, `explanation`, `classified_changes`, `ExecutionPathResult`).
   - Fix `README.md` theme description and either load or remove `config/default.yaml` (`BUG-18`).
3. **Tooling & CI**:
   - Add `.github/workflows/ci.yml` running `pytest`, `ruff`, `mypy`, `tsc --noEmit`, and `vite build`.
   - Investigate/benchmark slow `test_mcp_stdio_subprocess_roundtrip` on Windows Python 3.14.

**Exit Criteria**: Zero critical security holes; deterministic retrieval scores; CI green.

---

## Phase 1 — Storage Integrity, Background Jobs & Real Evaluation

**Goal**: Make historical snapshots truly immutable, fix indexing jobs, and replace the tautological benchmark.  
**Dependencies**: Phase 0.

1. **Snapshot-safe schema & migrations**:
   - Introduce versioned SQLite migrations (`schema_migrations` table or `PRAGMA user_version`).
   - Separate catalog schema (`repositories` only) from per-repo schema.
   - Make `code_chunks` and `symbols` snapshot-safe (drop cascading deletes from `files` into historical snapshots; persist `file_path` + immutable symbol metadata per snapshot).
   - Fix `GraphSynchronizer._build_and_activate_candidate()` so `files` and `symbols` are only promoted atomically with snapshot activation (`BUG-04`).
   - Deduplicate `code_chunks` content by `content_hash` (content-addressed blobs) to cut per-snapshot DB size dramatically (currently ~5 MB/snapshot on `rpo-reader`).
   - Add lightweight SQLite connection reuse (thread-local or pool) and cross-process file lock for FastAPI + MCP safety.
   - Add `DELETE /api/repositories/{id}` and `GET/POST /api/repositories/{id}/snapshots` (+ rollback).
2. **Real job orchestration & watcher wiring**:
   - Create persistent `index_jobs` rows immediately on `POST /index` with real job ID, progress stage, and duplicate-job guard (`BUG-07`).
   - Add `GET /api/jobs/{job_id}` and SSE progress stream.
   - Wire `RepositoryWatcher` optionally into FastAPI lifespan (configurable via `REPOMIND_AUTO_WATCH=false|true`).
   - Add `POST /api/repositories/upload` for ZIP archives (reusing existing `register_zip_repository`).
   - Remove `--depth 1` default on GitHub clones (configurable `REPOMIND_GIT_CLONE_DEPTH`) so commit history and diffs work.
3. **Non-tautological evaluation suite**:
   - Separate **independent hand-curated ground-truth fixtures** (in `eval/ground_truth/`) from auto-generated smoke tests (`BUG-01`).
   - Fix depth-1 vs depth-2 mismatch in `impact_precision` (`BUG-02`).
   - Add retrieval benchmarks across natural-language semantic queries and multi-repo real-world fixtures.

**Exit Criteria**: Historical snapshots survive file deletions/renames intact; real async job tracking works; evaluation suite detects missing/false edges against independent fixtures.

---

## Phase 2 — Polyglot Tree-Sitter AST & Deeper Repository Intelligence

**Goal**: Make RepoMind 2.0 genuinely polyglot and deepen Python & architecture intelligence (Capabilities A, C, E).  
**Dependencies**: Phase 1.

1. **Integrate `tree-sitter` behind `LanguageAnalyzerRegistry`**:
   - Wire `LanguageAnalyzerRegistry` into `scanner.py`, `services.py`, `incremental_indexer.py`, and `synchronizer.py`.
   - Replace regex extractors for **TypeScript/JavaScript, Java, Go** (plus optional Rust/C#) with `tree-sitter` AST parsing producing accurate `end_line`, occurrence-disambiguated symbol IDs, imports, inheritance, and call expressions (`BUG-14`).
2. **Framework & Architecture Layer Inference**:
   - Detect HTTP routes/endpoints, CLI entrypoints, background tasks, ORM models, and external service clients (FastAPI, Flask, Django, Spring Boot, Express/Next.js).
   - Infer architectural layers (`Presentation/API`, `Service/Application`, `Domain`, `Data/Storage`, `Tests`, `External`).
   - Add cross-module/package metrics (instability, abstractness, coupling, cyclomatic complexity via AST).
   - Decompose `graph/resolver.py` (1,405 lines) and `services.py` (1,164 lines) into focused modules.
3. **Cache & speed**:
   - Cache `RepoHealthAudit` and `RepositoryOverview` per `(repository_id, snapshot_id)`.
   - Replace full-graph loads in `find_repository_for_symbol()` with indexed SQLite lookup in catalog/repo DBs.
   - Add `max_depth` and edge-type indexes to prevent exponential `simple_cycles` blowups.

**Exit Criteria**: `HospitalManezmentProject` and TS/JS/Go repos populate full symbol/import/call graphs; `/overview`, `/audit`, and `/symbols` respond in <50ms cached.

---

## Phase 3 — MCP Server v2 & Commit/Snapshot Comparison

**Goal**: First-class agent compatibility and structural diff intelligence (Capabilities G, H, I).  
**Dependencies**: Phase 1 (immutable snapshots & non-shallow git).

1. **Migrate MCP to official `mcp` Python SDK**:
   - Replace custom JSON-RPC loop in `mcp/server.py` with `mcp` SDK supporting strict protocol negotiation, **stdio** AND **Streamable HTTP** transports.
   - Add missing tools: `list_repositories`, `get_module_details`, `get_source_snippet`, `get_circular_dependencies`, `get_repo_audit`, `list_snapshots`, `compare_snapshots`, `get_diff_impact`.
   - Expose MCP **Resources** (`repomind://repositories`, `repomind://repo/{id}/overview`, `.../architecture`, `.../audit`, `.../cycles`) and **Prompts** (`trace_execution_flow`, `assess_change_risk`, `explain_module`).
2. **Snapshot & Commit Graph Diff Engine**:
   - Implement `GraphDiffAnalyzer` comparing any two `(snapshot_a, snapshot_b)` or `(commit_a, commit_b)` -> added/removed/changed nodes, edges, cycles, coupling delta, unresolved delta.
   - Expand `get_change_context` into **PR/Diff-level Impact Analysis** with risk score and prioritized `pytest` target list.
   - Expose `GET /api/repositories/{id}/snapshots/compare` and `GET /api/repositories/{id}/commits`.

**Exit Criteria**: Claude Code / Gemini CLI / Antigravity discover repos, read resources, and compare commits/snapshots natively over MCP.

---

## Phase 4 — Frontend Redesign: Beyond GitDiagram

**Goal**: Transform the single-file light workbench into a fast, accessible, deep-linkable architecture & execution-flow platform (Capabilities B, C, D, G, H).  
**Dependencies**: Phases 2 & 3.

1. **Architecture & State Foundation**:
   - Add client-side routing (React Router or TanStack Router) with deep links (`/repos/:id/architecture`, `/repos/:id/flow`, `/repos/:id/diff`, `/repos/:id/symbol/:symId`).
   - Replace monolithic `useRepoMind.ts` with **TanStack Query** (caching, deduplication, cancellation, background polling for `INDEXING` jobs) + lightweight UI store (Zustand).
   - Add React Error Boundaries, accessible ARIA tablist/tree roles, keyboard shortcuts (`Cmd+K` symbol/file palette), responsive tab overflow, and optional dark/light theme tokens.
   - Add Vitest + React Testing Library + Playwright smoke tests.
2. **Upgraded Visualizations**:
   - Replace custom column layout with **ELK.js / Dagre** hierarchical layout supporting collapsible package/layer clusters and C4 zoom levels.
   - Memoize `RepoFlowNode`; decouple hover spotlight styling from layout recalculation.
   - Add **Execution Flow Tracer View** (pick entrypoint/route → target; sequence diagram + interactive call path + evidence citations).
   - Add **Architecture Health & Cycles View** (consuming `/cycles`, `/audit`, god-modules, hotspot matrix).
   - Add **Snapshot / Commit Diff View** (side-by-side or overlay graph with green/amber/red node/edge deltas + risk score).
   - Add **Mermaid / SVG / PNG export** for architecture diagrams (matching & exceeding GitDiagram).
   - Upgrade `CodeViewer` with syntax highlighting (Shiki or CodeMirror), auto-scroll to highlighted line, and virtualization for large files.
   - Switch `WorkbenchPage` from hardcoded external URL to a clean repo picker / recent repos / drag-drop ZIP upload.

**Exit Criteria**: Fast, zero-jank graphs on 200+ module repos; full Execution Flow, Cycles, and Snapshot Diff UIs live; core flows covered by Vitest + Playwright.

---

## Phase 5 — Agentic AI Assistant & Quality Reporting

**Goal**: Upgrade keyword-based chat to evidence-grounded agentic intelligence and exportable quality reports (Capabilities F, N).  
**Dependencies**: Phases 2, 3 & 4.

1. **Semantic Search & Agentic Assistant**:
   - Add optional real local embedding provider (e.g., `fastembed` / `sentence-transformers` + `sqlite-vec`) behind `EmbeddingProvider`, keeping zero-LLM mode intact.
   - Replace keyword intent routing in `rag/assistant.py` with structured LLM tool-calling over `RepoMindService` (graph traversal, source reader, diff inspector, cycle finder).
   - Support streaming SSE responses, persistent conversation threads per repo, and full Markdown rendering (`react-markdown` + `rehype-highlight` / code copy / clickable verified citations).
2. **Quality Reporting & Trends**:
   - Compute and store unified `QualityReport` per snapshot (complexity, coupling, cycles, dead code, test coverage, resolution coverage, architecture layer violations).
   - Track quality trends across snapshots/commits.
   - Export reports as HTML, Markdown, JSON, and **SARIF** (for GitHub Code Scanning / CI gates).

**Exit Criteria**: Multi-turn tool-calling assistant answers cross-file/architecture/bug questions with verified citations; exportable trended quality reports live.

---

## Phase 6 — Automated Test Generation, Sandboxed Testing & Root Cause Analysis

**Goal**: Complete the RepoMind 2.0 vision with closed-loop verification (Capabilities J, K, L, M).  
**Dependencies**: Phase 5 (and explicit security sandboxing design approval).

1. **Automated Test Generation (Capability J)**:
   - Generate unit/integration test proposals for `untested_hotspots` and `changed_symbols` grounded in signatures, callers, and existing test conventions.
   - Output as reviewable diffs/patches in UI/MCP — never overwrite source files automatically.
2. **Sandboxed API & Browser Testing (Capability K)**:
   - Discover OpenAPI / HTTP routes and frontend flows.
   - Run generated or user-defined API (`httpx`) and browser (`Playwright`) checks in an isolated subprocess/container with strict resource, network, and filesystem limits.
3. **Test Result Evaluation & Runtime Graph Overlay (Capability L)**:
   - Ingest pytest JUnit XML, `coverage.py` JSON, and Playwright trace artifacts.
   - Attach runtime-verified coverage/pass-fail status to graph nodes & `TESTS` edges (distinct from static AST-inferred `TESTS`).
4. **Root Cause Analysis Engine (Capability M)**:
   - Ingest stack traces, failing test logs, or HTTP error payloads.
   - Map frames → graph symbols → recent commit/snapshot diffs → upstream dependency chain → ranked root-cause hypotheses with clickable source evidence and suggested remediation patches.

**Exit Criteria**: Full closed loop from architecture graph → change impact → test generation → sandboxed execution → coverage overlay → root cause analysis.

---

## Summary Priority Table

| Priority | Phase | Est. Risk Reduction / Value | Blocking Dependencies |
| :---: | --- | --- | --- |
| **P0** | Phase 0 — Security, Correctness & CI | Eliminates critical arbitrary-read/SSRF & tautology bugs | None |
| **P1** | Phase 1 — Snapshot Integrity, Jobs & Real Eval | Unlocks safe diffing, rollback & trustworthy metrics | Phase 0 |
| **P2** | Phase 2 — Tree-Sitter Polyglot & Deep Intel | Unlocks real non-Python graphs & layer inference | Phase 1 |
| **P2** | Phase 3 — MCP SDK v2 & Snapshot/Commit Diff | Unlocks external agents & diff-level impact | Phase 1 |
| **P3** | Phase 4 — Frontend Redesign (Beyond GitDiagram) | Delivers ELK diagrams, Flow Tracer, Cycles & Diff UI | Phases 2 & 3 |
| **P3** | Phase 5 — Agentic AI Assistant & Quality Reports | Replaces keyword routing; adds trends & SARIF export | Phases 2, 3 & 4 |
| **P4** | Phase 6 — Test Gen, Sandboxed Runner, Eval & RCA | Completes autonomous quality & debugging loop | Phase 5 + sandbox sign-off |
