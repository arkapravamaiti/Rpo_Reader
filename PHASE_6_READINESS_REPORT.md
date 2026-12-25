# Phase 6 Readiness Report — Change Impact & Engineering Intelligence

**Repository:** `repomind-ai`  
**Audit Date:** 2026-12-25  
**Mode:** Read-only inspection prior to Phase 6 implementation.

---

## 1. Dependency Readiness Matrix

| Capability / Dependency | Status | Evidence & Notes |
| --- | --- | --- |
| **Phase 3 — Architecture Graph 2.0** | `READY` | `ArchitectureWorkspace`, `/graph` (degree-ranked internal nodes), `/paths`, `/cycles`, `/module-details` verified on real repositories. |
| **Phase 4 — Code Explorer 2.0** | `READY` | `CodeExplorerWorkspace`, `CodeViewer`, `/text-search`, `/snapshots/source-diff` verified (`npm run build` exit 0, pytest passing). |
| **Phase 5 — Graph RAG & AI Assistant** | `READY` | `query_classifier.py`, `citation_validator.py`, `workflows.py`, `conversation_store.py`, hardened `GeminiClient`, and `AssistantWorkspace` implemented and verified (`14/14` pytest passing). |
| **Existing Impact & Traversal Engine** | `READY` | `graph/impact.py` (`ImpactAnalyzer`) and `graph/traversal.py` (`GraphTraversal`) support bounded BFS, incoming/outgoing/both directions, `TESTS` edge lookup, and unresolved edge capture. |
| **Snapshot Comparison & Git Integration** | `READY` | `services.py:compare_snapshots()`, `get_snapshot_source_diff()`, `get_change_context()`, and `changes/git_diff.py` exist. Read-only; never executes hooks or mutates Git history. |
| **Symbol Identity & Graph Relationships** | `READY` | `build_symbol_id()` creates SHA-256 line-independent IDs. Supported edges: `IMPORTS`, `CALLS`, `INHERITS`, `TESTS`, `CONTAINS`. |
| **Explainable Risk Assessment** | `NOT IMPLEMENTED` | Needs deterministic rule-based classifier (`LOW` / `MODERATE` / `HIGH` / `CRITICAL`) with documented formula, factor breakdown, and explicit reasons. |
| **API & Database Impact Correlation** | `NOT IMPLEMENTED` | Needs static decorator/route & SQLite/persistence correlation separating observed vs inferred links. |
| **Categorized Test Impact Analysis** | `PARTIALLY READY` | `ImpactAnalyzer` finds direct/transitive `TESTS` edges; needs grouping into direct, indirect, uncertain (import/naming), and no-tests-identified (with honest scope disclaimer). |
| **Impact Analysis Persistence & History** | `NOT IMPLEMENTED` | Needs SQLite `impact_analyses` table scoped per repository for reproducible historical reports and JSON/Markdown export. |
| **Change Impact Workspace UI** | `PARTIALLY READY` | `ChangeTimeline.tsx` and `ImpactGraph.tsx` exist. Needs unified Change Impact workspace with 4 input modes, risk inspector, validation plan, report export, and timeline history. |

---

## 2. Blockers & Constraints

- **Hard blockers:** **None.**
- **Read-only guarantees preserved:** No repository edits, no Git mutations, no hook execution, no automatic test execution, backend-only Gemini keys.
