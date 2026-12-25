"""Shared Pydantic data contracts across RepoMind components."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class IndexStatus(str, Enum):
    """Freshness and lifecycle status of a repository index."""

    PENDING = "PENDING"
    INDEXING = "INDEXING"
    READY = "READY"
    STALE = "STALE"
    FAILED = "FAILED"


class ParseStatus(str, Enum):
    """Parsing outcome for a single file."""

    PENDING = "PENDING"
    PARSED = "PARSED"
    SKIPPED = "SKIPPED"
    FAILED = "FAILED"


class SymbolType(str, Enum):
    """Supported Python symbol kinds."""

    MODULE = "MODULE"
    CLASS = "CLASS"
    FUNCTION = "FUNCTION"
    ASYNC_FUNCTION = "ASYNC_FUNCTION"
    METHOD = "METHOD"
    ASYNC_METHOD = "ASYNC_METHOD"


class RelationshipType(str, Enum):
    """Typed directed relationships stored in the dependency graph."""

    CALLS = "CALLS"
    IMPORTS = "IMPORTS"
    INHERITS = "INHERITS"
    CONTAINS = "CONTAINS"
    TESTS = "TESTS"


class ResolutionType(str, Enum):
    """Confidence classification for extracted dependency edges."""

    RESOLVED = "RESOLVED"
    UNRESOLVED = "UNRESOLVED"
    AMBIGUOUS = "AMBIGUOUS"


class ScannedFile(BaseModel):
    """Metadata produced by RepositoryScanner for an eligible file."""

    path: str = Field(..., min_length=1, description="POSIX relative path inside the repository")
    language: str = Field(..., min_length=1, description="Detected language (e.g., python, other)")
    size: int = Field(..., ge=0, description="File size in bytes")
    content_hash: str = Field(..., pattern=r"^sha256:[0-9a-f]{64}$", description="Prefixed SHA-256 hex digest")
    processable: bool = Field(..., description="Whether the file should be parsed for symbols")
    excluded_reason: str | None = Field(default=None, description="Optional reason if skipped/non-processable")


class FileInventory(BaseModel):
    """Complete immutable output of a repository scan pass."""

    repository_id: str = Field(..., min_length=1)
    root_path: str = Field(..., min_length=1)
    commit_sha: str | None = Field(default=None)
    total_files_seen: int = Field(..., ge=0)
    eligible_files: list[ScannedFile] = Field(default_factory=list)
    skipped_count: int = Field(..., ge=0)
    total_size_bytes: int = Field(..., ge=0)
    scanned_at: datetime = Field(default_factory=utc_now)


class RepositoryRecord(BaseModel):
    """Persisted metadata representing a registered repository."""

    id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    root_path: str = Field(..., min_length=1)
    git_root: str | None = Field(default=None)
    commit_sha: str | None = Field(default=None)
    active_snapshot_id: str | None = Field(default=None)
    index_status: IndexStatus = Field(default=IndexStatus.PENDING)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class StoredFileRecord(BaseModel):
    """Persisted file inventory row stored in SQLite."""

    id: str = Field(..., min_length=1)
    repository_id: str = Field(..., min_length=1)
    path: str = Field(..., min_length=1)
    content_hash: str = Field(..., pattern=r"^sha256:[0-9a-f]{64}$")
    language: str = Field(..., min_length=1)
    size: int = Field(..., ge=0)
    processable: bool
    parse_status: ParseStatus = Field(default=ParseStatus.PENDING)
    updated_at: datetime = Field(default_factory=utc_now)


class SnapshotRecord(BaseModel):
    """Persisted snapshot version metadata."""

    id: str = Field(..., min_length=1)
    repository_id: str = Field(..., min_length=1)
    commit_sha: str | None = Field(default=None)
    graph_version: int = Field(..., ge=1)
    status: IndexStatus
    created_at: datetime = Field(default_factory=utc_now)


class ErrorResponse(BaseModel):
    """Consistent error envelope returned across API and MCP layers."""

    error_code: str
    message: str
    repository_id: str | None = None
    snapshot_id: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class ParseErrorRecord(BaseModel):
    """Structured error recorded when a Python file fails AST parsing."""

    file_path: str
    error_type: str
    message: str
    line: int | None = None
    column: int | None = None


class ExtractedSymbol(BaseModel):
    """Symbol metadata extracted from a Python AST without executing code."""

    id: str = Field(..., min_length=1)
    file_path: str = Field(..., min_length=1)
    qualified_name: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    symbol_type: SymbolType
    signature: str | None = None
    parent_qualified_name: str | None = None
    parent_class: str | None = None
    bases: list[str] = Field(default_factory=list)
    decorators: list[str] = Field(default_factory=list)
    is_async: bool = False
    start_line: int = Field(..., ge=1)
    end_line: int = Field(..., ge=1)
    content_hash: str = Field(..., pattern=r"^sha256:[0-9a-f]{64}$")


class ExtractedImport(BaseModel):
    """Import statement metadata extracted from a Python AST."""

    file_path: str = Field(..., min_length=1)
    module: str | None = None
    name: str = Field(..., min_length=1)
    alias: str | None = None
    level: int = Field(default=0, ge=0)
    is_from: bool = False
    is_star: bool = False
    scope_qualified_name: str = Field(..., min_length=1)
    line: int = Field(..., ge=1)
    end_line: int = Field(..., ge=1)


class ExtractedCall(BaseModel):
    """Call expression metadata extracted from a Python AST."""

    file_path: str = Field(..., min_length=1)
    caller_qualified_name: str = Field(..., min_length=1)
    callee_expression: str = Field(..., min_length=1)
    receiver: str | None = None
    callee_name: str | None = None
    is_dynamic: bool = False
    line: int = Field(..., ge=1)
    end_line: int = Field(..., ge=1)
    col_offset: int = Field(default=0, ge=0)


class TypeBindingRecord(BaseModel):
    """Static type annotation or constructor binding extracted within a Python scope."""

    scope_qualified_name: str = Field(..., min_length=1)
    target_name: str = Field(..., min_length=1)
    type_expression: str = Field(..., min_length=1)
    binding_kind: str = Field(..., description="param | attr | local | return_type")
    line: int = Field(..., ge=1)


class ExtractedReference(BaseModel):
    """Non-call callable/type symbol reference (e.g., Depends(fn), decorator, annotation)."""

    file_path: str = Field(..., min_length=1)
    scope_qualified_name: str = Field(..., min_length=1)
    target_expression: str = Field(..., min_length=1)
    ref_kind: str = Field(..., description="callback_arg | annotation | decorator")
    line: int = Field(..., ge=1)


class ParsedFileResult(BaseModel):
    """Complete AST extraction output for a single Python file."""

    file_path: str = Field(..., min_length=1)
    module_name: str = Field(..., min_length=1)
    parse_status: ParseStatus
    parse_error: ParseErrorRecord | None = None
    symbols: list[ExtractedSymbol] = Field(default_factory=list)
    imports: list[ExtractedImport] = Field(default_factory=list)
    calls: list[ExtractedCall] = Field(default_factory=list)
    type_bindings: list[TypeBindingRecord] = Field(default_factory=list)
    references: list[ExtractedReference] = Field(default_factory=list)


class GraphNode(BaseModel):
    """Node in the RepoMind dependency multigraph."""

    id: str = Field(..., min_length=1)
    node_kind: str = Field(..., description="symbol | module | external")
    qualified_name: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    symbol_type: SymbolType | None = None
    file_path: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    signature: str | None = None
    parent_class: str | None = None
    is_test: bool = False


class GraphEdge(BaseModel):
    """Directed typed edge with source evidence and resolution confidence."""

    id: str = Field(..., min_length=1)
    source_id: str = Field(..., min_length=1)
    target_id: str = Field(..., min_length=1)
    relationship: RelationshipType
    resolution: ResolutionType
    evidence_file_path: str | None = None
    evidence_line: int | None = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    expression: str | None = None
    resolution_category: str | None = None


class ResolvedGraph(BaseModel):
    """Validated collection of graph nodes and edges produced by DependencyResolver."""

    repository_id: str = Field(..., min_length=1)
    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)
    unresolved_count: int = Field(default=0, ge=0)


class SerializedGraph(BaseModel):
    """JSON-serializable graph payload returned to FastAPI and MCP clients."""

    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)
    snapshot_id: str | None = None
    index_status: IndexStatus = IndexStatus.READY


class ImpactAnalysisResult(BaseModel):
    """Level 1-N dependency and impact traversal result."""

    root: str = Field(..., min_length=1)
    root_node: GraphNode | None = None
    snapshot_id: str | None = None
    index_status: IndexStatus = IndexStatus.READY
    levels: dict[int, list[GraphNode]] = Field(default_factory=dict)
    incoming: list[GraphEdge] = Field(default_factory=list)
    outgoing: list[GraphEdge] = Field(default_factory=list)
    related_tests: list[GraphNode] = Field(default_factory=list)
    unresolved_dependencies: list[GraphEdge] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)


class ExecutionPathResult(BaseModel):
    """Directed call paths between a start symbol and a target symbol."""

    start_id: str
    target_id: str
    paths: list[list[GraphNode]] = Field(default_factory=list)
    snapshot_id: str | None = None
    index_status: IndexStatus = IndexStatus.READY


class RetrievalCandidate(BaseModel):
    """Candidate symbol/chunk retrieved from exact index, FTS5, or semantic matching."""

    symbol_id: str
    qualified_name: str
    name: str
    symbol_type: SymbolType | None = None
    file_path: str
    start_line: int = Field(..., ge=1)
    end_line: int = Field(..., ge=1)
    signature: str | None = None
    content: str = ""
    exact_score: float = 0.0
    fts_score: float = 0.0
    semantic_score: float = 0.0


class RankedSymbol(BaseModel):
    """Candidate symbol scored by relevance, symbol type, and graph proximity."""

    symbol_id: str
    qualified_name: str
    name: str
    symbol_type: SymbolType | None = None
    file_path: str
    start_line: int = Field(..., ge=1)
    end_line: int = Field(..., ge=1)
    signature: str | None = None
    content: str = ""
    score: float = 0.0
    graph_degree: int = 0
    is_test: bool = False


class ContextSymbolEntry(BaseModel):
    """Symbol metadata and optional source snippet packaged inside an EvidencePack."""

    symbol_id: str
    qualified_name: str
    name: str
    symbol_type: SymbolType | None = None
    file_path: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    signature: str | None = None
    depth: int = Field(default=0, ge=0)
    direction: str | None = None
    source: str | None = None
    is_test: bool = False


class EvidenceItem(BaseModel):
    """Verifiable source-line citation supporting a dependency or retrieved symbol."""

    source_qualified_name: str
    target_qualified_name: str
    relationship: RelationshipType
    resolution: ResolutionType
    file_path: str | None = None
    line: int | None = None
    expression: str | None = None


class EvidencePack(BaseModel):
    """Token-budgeted, evidence-backed Graph RAG context package."""

    query: str
    root_symbols: list[ContextSymbolEntry] = Field(default_factory=list)
    direct_dependencies: list[ContextSymbolEntry] = Field(default_factory=list)
    indirect_dependencies: list[ContextSymbolEntry] = Field(default_factory=list)
    relevant_tests: list[ContextSymbolEntry] = Field(default_factory=list)
    source_evidence: list[EvidenceItem] = Field(default_factory=list)
    unresolved_dependencies: list[EvidenceItem] = Field(default_factory=list)
    snapshot_id: str | None = None
    index_status: IndexStatus = IndexStatus.READY
    token_budget: int = Field(default=4_000, ge=1)
    estimated_tokens: int = Field(default=0, ge=0)
    truncated: bool = False


class GeminiExplanation(BaseModel):
    """Optional natural-language explanation generated strictly from an EvidencePack."""

    enabled: bool
    model: str | None = None
    answer: str | None = None
    snapshot_id: str | None = None
    prompt_tokens_estimated: int = 0
    error: str | None = None


class RegisterRepositoryRequest(BaseModel):
    """Request payload for registering a local path or GitHub repository URL."""

    path: str | None = None
    github_url: str | None = None
    name: str | None = None


class SymbolSummaryItem(BaseModel):
    """Lightweight function/class/method summary with call degree for the UI directory."""

    id: str
    qualified_name: str
    name: str
    symbol_type: SymbolType
    file_path: str
    start_line: int
    end_line: int
    signature: str | None = None
    parent_class: str | None = None
    is_test: bool = False
    caller_count: int = 0
    callee_count: int = 0


class SuggestionItem(BaseModel):
    """Codebase-aware query or inspection suggestion surfaced in the UI."""

    title: str
    query: str
    category: str  # "architecture" | "impact" | "dependency" | "test"
    target_symbol: str | None = None


class TreeNode(BaseModel):
    """Hierarchical file/folder entry for the RepositoryTree UI."""

    name: str
    path: str
    kind: str  # "directory" | "file"
    language: str | None = None
    size: int | None = None
    processable: bool | None = None
    parse_status: ParseStatus | None = None
    children: list[TreeNode] = Field(default_factory=list)


class RepositoryOverview(BaseModel):
    """Architecture summary for a registered repository."""

    repository: RepositoryRecord
    active_snapshot: SnapshotRecord | None = None
    file_count: int = 0
    python_file_count: int = 0
    parse_error_count: int = 0
    symbol_counts: dict[str, int] = Field(default_factory=dict)
    edge_counts: dict[str, int] = Field(default_factory=dict)
    unresolved_edge_count: int = 0
    modules: list[str] = Field(default_factory=list)


class IndexJobRecord(BaseModel):
    """Background or synchronous indexing job metadata."""

    id: str
    repository_id: str
    snapshot_id: str | None = None
    status: IndexStatus
    error_message: str | None = None
    started_at: datetime
    finished_at: datetime | None = None


class IndexStatusResponse(BaseModel):
    """Current indexing status, active snapshot, and latest job for a repository."""

    repository_id: str
    index_status: IndexStatus
    active_snapshot: SnapshotRecord | None = None
    latest_job: IndexJobRecord | None = None
    file_count: int = 0
    symbol_count: int = 0
    edge_count: int = 0


class SymbolDetailsResponse(BaseModel):
    """Detailed symbol metadata and source snippet."""

    repository_id: str
    snapshot_id: str | None = None
    index_status: IndexStatus
    symbol: GraphNode
    source: str | None = None
    decorators: list[str] = Field(default_factory=list)
    bases: list[str] = Field(default_factory=list)


class SymbolDependenciesResponse(BaseModel):
    """Direct callers/callees and related tests for a symbol."""

    repository_id: str
    snapshot_id: str | None = None
    index_status: IndexStatus
    symbol: GraphNode
    incoming: list[GraphEdge] = Field(default_factory=list)
    outgoing: list[GraphEdge] = Field(default_factory=list)
    neighbors: list[GraphNode] = Field(default_factory=list)
    unresolved_dependencies: list[GraphEdge] = Field(default_factory=list)


class SourceSnippetResponse(BaseModel):
    """Read-only file source content returned to the CodeViewer."""

    repository_id: str
    snapshot_id: str | None = None
    file_path: str
    start_line: int = 1
    end_line: int = 1
    total_lines: int = 0
    content: str


class SearchRequest(BaseModel):
    """Search query payload for Graph RAG and FTS5 code search."""

    repository_id: str = Field(..., min_length=1)
    query: str = Field(..., min_length=1)
    limit: int = Field(default=10, ge=1, le=50)
    token_budget: int | None = Field(default=None, ge=50, le=32_000)
    max_depth: int = Field(default=2, ge=1, le=5)
    include_explanation: bool = False


class SearchResponse(BaseModel):
    """Combined ranked search hits, Graph RAG EvidencePack, and optional Gemini explanation."""

    repository_id: str
    snapshot_id: str | None = None
    index_status: IndexStatus
    results: list[RankedSymbol] = Field(default_factory=list)
    evidence_pack: EvidencePack
    explanation: GeminiExplanation | None = None


class ChangeEventRecord(BaseModel):
    """Recorded filesystem/Git modification event."""

    id: str
    repository_id: str
    snapshot_id: str | None = None
    change_type: str
    file_path: str
    summary: str | None = None
    detected_at: datetime


class EvaluationRunRecord(BaseModel):
    """Stored benchmark evaluation run summary."""

    id: str
    repository_id: str
    snapshot_id: str | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class GitFileChange(BaseModel):
    """Single changed file reported by Git status/diff."""

    path: str
    status: str  # "modified" | "added" | "deleted" | "renamed" | "untracked"
    old_path: str | None = None
    changed_lines: list[tuple[int, int]] = Field(default_factory=list)


class SymbolChangeDetail(BaseModel):
    """Symbol-level classification of a code change."""

    qualified_name: str
    file_path: str
    change_kind: str  # "added" | "removed" | "body_modified" | "signature_modified"
    symbol_type: SymbolType | None = None
    start_line: int | None = None
    end_line: int | None = None


class ClassifiedChanges(BaseModel):
    """Structured classification of changes between two repository states."""

    added_files: list[str] = Field(default_factory=list)
    modified_files: list[str] = Field(default_factory=list)
    deleted_files: list[str] = Field(default_factory=list)
    renamed_files: list[tuple[str, str]] = Field(default_factory=list)
    symbol_changes: list[SymbolChangeDetail] = Field(default_factory=list)
    import_changes: list[str] = Field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        return bool(
            self.added_files
            or self.modified_files
            or self.deleted_files
            or self.renamed_files
        )


class SyncResult(BaseModel):
    """Outcome of an atomic incremental synchronization pass."""

    repository_id: str
    previous_snapshot_id: str | None = None
    new_snapshot_id: str | None = None
    index_status: IndexStatus
    reparsed_files: list[str] = Field(default_factory=list)
    reused_cached_files: list[str] = Field(default_factory=list)
    classified_changes: ClassifiedChanges = Field(default_factory=ClassifiedChanges)
    events_recorded: int = 0


class ChangeContextResponse(BaseModel):
    """Context returned for changed files/symbols (for MCP get_change_context & dashboard)."""

    repository_id: str
    snapshot_id: str | None = None
    index_status: IndexStatus
    git_changes: list[GitFileChange] = Field(default_factory=list)
    changed_symbols: list[GraphNode] = Field(default_factory=list)
    affected_symbols: list[GraphNode] = Field(default_factory=list)
    related_tests: list[GraphNode] = Field(default_factory=list)
    recent_events: list[ChangeEventRecord] = Field(default_factory=list)


class ModuleDetailsResponse(BaseModel):
    """Connected modules and contained/cross-module functions for a selected module node."""

    repository_id: str
    snapshot_id: str | None = None
    index_status: IndexStatus
    module: GraphNode
    symbols: list[SymbolSummaryItem] = Field(default_factory=list)
    imported_by: list[GraphNode] = Field(default_factory=list)
    imports_modules: list[GraphNode] = Field(default_factory=list)
    incoming_callers: list[GraphNode] = Field(default_factory=list)
    outgoing_callees: list[GraphNode] = Field(default_factory=list)


class AuditFindingItem(BaseModel):
    """Actionable architectural, cleanup, test-gap, or metric finding backed by evidence."""

    category: str  # "unused_code" | "test_gap" | "complexity" | "unresolved" | "metrics" | "leftover_stub" | "god_module" | "high_coupling" | "duplicate_code" | "circular_dependency"
    severity: str  # "info" | "warning" | "action"
    title: str
    detail: str
    symbol_id: str | None = None
    qualified_name: str | None = None
    file_path: str | None = None
    line: int | None = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    evidence: list[str] = Field(default_factory=list)
    recommended_fix: str | None = None


class CircularDependencyItem(BaseModel):
    """Detected module import cycle, package dependency cycle, or class inheritance cycle."""

    cycle_kind: str  # "module_import" | "package_import" | "inheritance"
    severity: str  # "warning" | "action"
    nodes: list[str] = Field(default_factory=list)
    files: list[str] = Field(default_factory=list)
    cycle_path: str
    explanation: str
    recommended_fix: str
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class UnresolvedBreakdown(BaseModel):
    """Categorized breakdown of unresolved edges separating builtins/stdlib/external/dynamic/project."""

    total_unresolved_calls: int = 0
    builtin_or_stdlib_calls: int = 0
    dynamic_or_attribute_calls: int = 0
    builtin_calls: int = 0
    stdlib_calls: int = 0
    external_sdk_calls: int = 0
    dynamic_dispatch_calls: int = 0
    unresolved_project_calls: int = 0
    resolution_coverage: float = 0.0
    top_unresolved_expressions: list[tuple[str, int]] = Field(default_factory=list)


class RepoHealthAudit(BaseModel):
    """Deterministic engineering audit of a repository's graph, code hygiene, and metrics."""

    repository_id: str
    snapshot_id: str | None = None
    unused_symbols: list[AuditFindingItem] = Field(default_factory=list)
    untested_hotspots: list[AuditFindingItem] = Field(default_factory=list)
    complexity_hotspots: list[AuditFindingItem] = Field(default_factory=list)
    leftover_markers: list[AuditFindingItem] = Field(default_factory=list)
    orphan_modules: list[str] = Field(default_factory=list)
    unresolved_breakdown: UnresolvedBreakdown = Field(default_factory=UnresolvedBreakdown)
    metric_recommendations: list[AuditFindingItem] = Field(default_factory=list)
    circular_dependencies: list[CircularDependencyItem] = Field(default_factory=list)
    architecture_findings: list[AuditFindingItem] = Field(default_factory=list)


class AssistantChatMessage(BaseModel):
    """Single message turn in the repository assistant conversation."""

    role: str  # "user" | "assistant"
    content: str


class AssistantRequest(BaseModel):
    """Query payload for the RepoMind AI Repository Assistant."""

    repository_id: str = Field(..., min_length=1)
    question: str = Field(..., min_length=1)
    history: list[AssistantChatMessage] = Field(default_factory=list)
    token_budget: int = Field(default=4_000, ge=200, le=32_000)


class AssistantResponse(BaseModel):
    """Evidence-backed answer from the RepoMind AI Repository Assistant."""

    repository_id: str
    snapshot_id: str | None = None
    mode: str  # "local" | "gemini"
    answer: str
    findings: list[AuditFindingItem] = Field(default_factory=list)
    citations: list[EvidenceItem] = Field(default_factory=list)
    suggested_followups: list[str] = Field(default_factory=list)
    audit: RepoHealthAudit
    evidence_pack: EvidencePack | None = None


class SnapshotDiffSummary(BaseModel):
    """Structural diff between two persisted graph snapshots."""

    repository_id: str
    from_snapshot: SnapshotRecord
    to_snapshot: SnapshotRecord
    added_nodes: list[GraphNode] = Field(default_factory=list)
    removed_nodes: list[GraphNode] = Field(default_factory=list)
    modified_nodes: list[GraphNode] = Field(default_factory=list)
    added_edges: list[GraphEdge] = Field(default_factory=list)
    removed_edges: list[GraphEdge] = Field(default_factory=list)
    from_node_count: int = 0
    to_node_count: int = 0
    from_edge_count: int = 0
    to_edge_count: int = 0


class ActivityEventItem(BaseModel):
    """Genuine chronological repository activity derived from persisted SQLite tables."""

    id: str
    event_type: str  # "import" | "snapshot" | "index_job" | "change" | "evaluation"
    title: str
    description: str
    status: str  # "healthy" | "warning" | "failed" | "running" | "info"
    timestamp: datetime
    target_view: str | None = None
    snapshot_id: str | None = None
    file_path: str | None = None


class TextSearchMatch(BaseModel):
    """Single exact substring match returned by read-only repository text search."""

    file_path: str
    language: str
    line_number: int
    line_text: str
    match_start: int
    match_end: int
    symbol_id: str | None = None
    symbol_name: str | None = None


class TextSearchResponse(BaseModel):
    """Exact text search results across indexed safe repository files."""

    repository_id: str
    snapshot_id: str | None = None
    query: str
    total_matches: int
    truncated: bool = False
    matches: list[TextSearchMatch] = Field(default_factory=list)


class SnapshotSourceDiffResponse(BaseModel):
    """Read-only source diff for a file or symbol between two persisted snapshots."""

    repository_id: str
    from_snapshot: SnapshotRecord
    to_snapshot: SnapshotRecord
    file_path: str
    symbol_id: str | None = None
    symbol_name: str | None = None
    baseline_available: bool = False
    target_available: bool = False
    baseline_source: str = ""
    target_source: str = ""
    unified_diff: str = ""
    added_lines: int = 0
    removed_lines: int = 0
    changed_symbols: list[str] = Field(default_factory=list)





class WorkspaceContext(BaseModel):
    """Optional active workspace selection forwarded to the context-aware assistant."""

    file_path: str | None = None
    symbol_id: str | None = None
    symbol_name: str | None = None
    module_id: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    edge_summary: str | None = None


class ValidatedCitation(BaseModel):
    """Citation verified against the active repository inventory and file line bounds."""

    file_path: str
    start_line: int = 1
    end_line: int = 1
    symbol_id: str | None = None
    symbol_name: str | None = None
    evidence_type: str = "SOURCE"  # "SOURCE" | "SYMBOL" | "GRAPH_RELATIONSHIP" | "DOCUMENTATION" | "SNAPSHOT_DIFF" | "INFERENCE"
    retrieval_source: str = "graph"  # "fts5" | "symbol" | "graph" | "security_scan" | "snapshot_diff" | "workspace"
    snapshot_id: str | None = None
    verified: bool = False
    verification_note: str | None = None


class AssistantConversationRecord(BaseModel):
    """Metadata for a persisted, repository-isolated assistant conversation."""

    id: str
    repository_id: str
    snapshot_id: str | None = None
    title: str
    message_count: int = 0
    created_at: str
    updated_at: str


class AssistantMessageRecord(BaseModel):
    """Single persisted user or assistant message inside a conversation."""

    id: str
    conversation_id: str
    repository_id: str
    snapshot_id: str | None = None
    role: str
    content: str
    intent: str | None = None
    workflow: str | None = None
    mode: str | None = None
    model: str | None = None
    prompt_tokens: int = 0
    citations: list[ValidatedCitation] = Field(default_factory=list)
    created_at: str


class CreateConversationRequest(BaseModel):
    repository_id: str = Field(..., min_length=1)
    title: str = Field(default="New conversation", max_length=120)


class RenameConversationRequest(BaseModel):
    repository_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1, max_length=120)


class AssistantChatRequest(BaseModel):
    """Phase 5 context-aware Graph RAG chat request."""

    repository_id: str = Field(..., min_length=1)
    question: str = Field(..., min_length=1, max_length=4000)
    conversation_id: str | None = None
    workflow: str | None = None
    context: WorkspaceContext | None = None
    token_budget: int = Field(default=4_000, ge=200, le=32_000)
    use_gemini: bool = True


class AssistantRetrieveResponse(BaseModel):
    """Inspectable retrieval payload without calling Gemini."""

    repository_id: str
    snapshot_id: str | None = None
    intent: str
    workflow: str
    matched_rule: str
    entities: dict[str, Any] = Field(default_factory=dict)
    citations: list[ValidatedCitation] = Field(default_factory=list)
    evidence_pack: EvidencePack | None = None
    retrieval_ms: float = 0.0


class AssistantChatResponse(BaseModel):
    """Grounded Phase 5 response with validated citations and conversation metadata."""

    conversation_id: str
    user_message: AssistantMessageRecord
    assistant_message: AssistantMessageRecord
    intent: str
    workflow: str
    mode: str  # "gemini" | "local"
    model: str | None = None
    answer: str
    citations: list[ValidatedCitation] = Field(default_factory=list)
    evidence_pack: EvidencePack | None = None
    suggested_followups: list[str] = Field(default_factory=list)
    retrieval_ms: float = 0.0
    generation_ms: float = 0.0
    token_usage_estimated: int = 0
    error: str | None = None
