# Phase 5 Readiness Report — Advanced Graph RAG & AI Engineering Assistant

**Repository:** `repomind-ai` (`c:\Users\HP\OneDrive\Desktop\project\repomind-ai`)  
**Audit Date:** 2026-12-25  
**Mode:** Read-only code inspection prior to Phase 5 implementation.

---

## 1. Dependency Readiness Matrix

| Capability / Dependency | Status | Evidence & Notes |
| --- | --- | --- |
| **Phase 3 — Architecture Graph 2.0** | `READY` | `ArchitectureWorkspace.tsx`, `NodeInspector.tsx`, `ExportGraphModal.tsx`, `computeNeighborhoodByDepth()`, `/graph` (fixed internal-node degree ranking), `/paths`, `/cycles`, `/module-details` all implemented and verified against real repos (`fde-projects-651267b251`, `rpo-reader-ab37504899`). |
| **Phase 4 — Code Explorer 2.0** | `READY` | `CodeExplorerWorkspace.tsx`, `CodeExplorerInspector.tsx`, `RepoSearchPanel.tsx`, `SnapshotSourceDiffPanel.tsx`, upgraded `CodeViewer.tsx`, `/text-search`, and `/snapshots/source-diff` implemented and verified (`npm run build` exit 0, pytest 8/8). |
| **SQLite Schema & FTS5 Indexes** | `READY` | `storage/schema.sql` defines `repositories`, `snapshots`, `files`, `symbols`, `graph_nodes`, `edges`, `code_chunks`, and `code_chunks_fts` (BM25 full-text index scoped strictly by `snapshot_id`). |
| **NetworkX Graph Representation** | `READY` | `GraphBuilder` and `GraphSerializer` load snapshot-scoped `MultiDiGraph` instances with `IMPORTS`, `CALLS`, `INHERITS`, `TESTS`, `CONTAINS` edges and `evidence_file_path` / `evidence_line` metadata. |
| **Existing RAG Retrieval Pipeline** | `PARTIALLY READY` | `rag/retriever.py`, `rag/ranker.py`, and `rag/context_builder.py` implement exact identifier matching, FTS5 BM25, graph traversal, and token-budgeted `EvidencePack`. **Gap:** `LocalLexicalEmbedder` uses non-deterministic Python `hash()` (`BUG-06`), and no explainable ranking breakdown or workspace context injection exists. |
| **Embeddings & Vector Retrieval** | `PARTIALLY READY` | Zero-dependency `LocalLexicalEmbedder` (128-dim hashed sub-token cosine scorer) exists in `rag/retriever.py`. No external vector database is installed or required for the Python-only MVP. Making hashing deterministic (`blake2b`) stabilizes local semantic scoring without adding dependencies. |
| **Existing Gemini Integration** | `PARTIALLY READY` | `rag/gemini.py` provides backend-only `GeminiClient` with lazy SDK import, 25s timeout, transient retry, fallback model, and `sanitize_untrusted_text()`. **Gap:** Needs explicit Phase 5 read-only system instruction, API-key error redaction, and explicit `429`/rate-limit handling. |
| **Query Classification & Entities** | `NOT IMPLEMENTED` | Only basic ad-hoc keyword checks exist in `rag/assistant.py`. Needs deterministic classification for all 12 intents and entity extraction. |
| **Citation Validation** | `NOT IMPLEMENTED` | Citations are emitted directly from edges/findings without a dedicated validator checking `file_path` existence and line bounds against active snapshot inventory. |
| **Conversation Persistence** | `NOT IMPLEMENTED` | `AssistantPanel` keeps turns only in ephemeral React state (`useState`). Needs SQLite `assistant_conversations` and `assistant_messages` tables isolated by `repository_id`. |
| **Specialized Engineering Workflows** | `PARTIALLY READY` | Hygiene audit covers unused code, untested hotspots, complexity, and cycles (`RepoHealthAuditEngine`). Needs structured workflows for Explain Code, Trace Flow, Architecture, Bug Investigation, Change Impact, Security Investigation (static leads), and Snapshot Comparison. |
| **Assistant UI (`AssistantPanel.tsx`)** | `PARTIALLY READY` | Single-column chat UI with starter questions, findings, and basic citations. Needs upgrade to 3-column layout (Conversation History | Chat Workspace | Evidence Inspector) with workspace context pill, workflow triggers, code-block copy, Stop/Abort, and Regenerate. |
| **Repository & Snapshot Isolation** | `READY` | Per-repository SQLite DBs isolate repositories; `code_chunks`, `code_chunks_fts`, `graph_nodes`, and `edges` are strictly scoped by `snapshot_id`. |
| **Security & Technical Debt** | `PARTIALLY READY` | `text-search` skips `.env`/key files and binaries; `gemini.py` fences `<UNTRUSTED_REPOSITORY_DATA>`. Pre-existing `SEC-01`, `SEC-02`, `SEC-07` (aligning `/source` secret filter) and `test_mcp.py` Windows sandbox stall remain deferred/documented in `TECHNICAL_DEBT.md`. |

---

## 2. Blockers Assessment

- **Hard blockers:** **None.** Phase 3 and Phase 4 foundations, SQLite FTS5, NetworkX graph traversal, and backend-only Gemini SDK integration are all operational.
- **Deferred items (non-blocking):**
  - External dense vector DB (e.g., Qdrant/Chroma) is intentionally omitted; deterministic `LocalLexicalEmbedder` satisfies the Python-only zero-new-dependency constraint.
  - Token-by-token SSE streaming is deferred if not supported by existing `google.genai` wrapper; request cancellation via frontend `AbortController` and clear stage indicators are implemented instead.
