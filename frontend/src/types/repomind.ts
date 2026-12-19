export type IndexStatus = "PENDING" | "INDEXING" | "READY" | "STALE" | "FAILED";
export type ParseStatus = "PENDING" | "PARSED" | "SKIPPED" | "FAILED";
export type SymbolType =
  | "MODULE"
  | "CLASS"
  | "FUNCTION"
  | "ASYNC_FUNCTION"
  | "METHOD"
  | "ASYNC_METHOD";
export type RelationshipType = "CALLS" | "IMPORTS" | "INHERITS" | "CONTAINS" | "TESTS";
export type ResolutionType = "RESOLVED" | "UNRESOLVED" | "AMBIGUOUS";
export type TraversalDirection = "incoming" | "outgoing" | "both";

export interface RepositoryRecord {
  id: string;
  name: string;
  root_path: string;
  git_root: string | null;
  commit_sha: string | null;
  active_snapshot_id: string | null;
  index_status: IndexStatus;
  created_at: string;
  updated_at: string;
}

export interface SnapshotRecord {
  id: string;
  repository_id: string;
  commit_sha: string | null;
  graph_version: number;
  status: IndexStatus;
  created_at: string;
}

export interface RepositoryOverview {
  repository: RepositoryRecord;
  active_snapshot: SnapshotRecord | null;
  file_count: number;
  python_file_count: number;
  parse_error_count: number;
  symbol_counts: Record<string, number>;
  edge_counts: Record<string, number>;
  unresolved_edge_count: number;
  modules: string[];
}

export interface IndexJobRecord {
  id: string;
  repository_id: string;
  snapshot_id: string | null;
  status: IndexStatus;
  error_message: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface IndexStatusResponse {
  repository_id: string;
  index_status: IndexStatus;
  active_snapshot: SnapshotRecord | null;
  latest_job: IndexJobRecord | null;
  file_count: number;
  symbol_count: number;
  edge_count: number;
}

export interface TreeNode {
  name: string;
  path: string;
  kind: "directory" | "file";
  language: string | null;
  size: number | null;
  processable: boolean | null;
  parse_status: ParseStatus | null;
  children: TreeNode[];
}

export interface SymbolSummaryItem {
  id: string;
  qualified_name: string;
  name: string;
  symbol_type: SymbolType;
  file_path: string;
  start_line: number;
  end_line: number;
  signature: string | null;
  parent_class: string | null;
  is_test: boolean;
  caller_count: number;
  callee_count: number;
}

export interface SuggestionItem {
  title: string;
  query: string;
  category: "architecture" | "impact" | "dependency" | "test";
  target_symbol: string | null;
}

export interface GraphNode {
  id: string;
  node_kind: "symbol" | "module" | "external";
  qualified_name: string;
  name: string;
  symbol_type: SymbolType | null;
  file_path: string | null;
  start_line: number | null;
  end_line: number | null;
  signature: string | null;
  parent_class: string | null;
  is_test: boolean;
}

export interface GraphEdge {
  id: string;
  source_id: string;
  target_id: string;
  relationship: RelationshipType;
  resolution: ResolutionType;
  evidence_file_path: string | null;
  evidence_line: number | null;
  confidence: number;
  expression: string | null;
}

export interface SerializedGraph {
  nodes: GraphNode[];
  edges: GraphEdge[];
  snapshot_id: string | null;
  index_status: IndexStatus;
}

export interface SymbolDetailsResponse {
  repository_id: string;
  snapshot_id: string | null;
  index_status: IndexStatus;
  symbol: GraphNode;
  source: string | null;
  decorators: string[];
  bases: string[];
}

export interface SymbolDependenciesResponse {
  repository_id: string;
  snapshot_id: string | null;
  index_status: IndexStatus;
  symbol: GraphNode;
  incoming: GraphEdge[];
  outgoing: GraphEdge[];
  neighbors: GraphNode[];
  unresolved_dependencies: GraphEdge[];
}

export interface ImpactAnalysisResult {
  root: string;
  root_node: GraphNode | null;
  snapshot_id: string | null;
  index_status: IndexStatus;
  levels: Record<string, GraphNode[]>;
  incoming: GraphEdge[];
  outgoing: GraphEdge[];
  related_tests: GraphNode[];
  unresolved_dependencies: GraphEdge[];
  edges: GraphEdge[];
}

export interface SourceSnippetResponse {
  repository_id: string;
  snapshot_id: string | null;
  file_path: string;
  start_line: number;
  end_line: number;
  total_lines: number;
  content: string;
}

export interface ContextSymbolEntry {
  symbol_id: string;
  qualified_name: string;
  name: string;
  symbol_type: SymbolType | null;
  file_path: string | null;
  start_line: number | null;
  end_line: number | null;
  signature: string | null;
  depth: number;
  direction: string | null;
  source: string | null;
  is_test: boolean;
}

export interface EvidenceItem {
  source_qualified_name: string;
  target_qualified_name: string;
  relationship: RelationshipType;
  resolution: ResolutionType;
  file_path: string | null;
  line: number | null;
  expression: string | null;
}

export interface EvidencePack {
  query: string;
  root_symbols: ContextSymbolEntry[];
  direct_dependencies: ContextSymbolEntry[];
  indirect_dependencies: ContextSymbolEntry[];
  relevant_tests: ContextSymbolEntry[];
  source_evidence: EvidenceItem[];
  unresolved_dependencies: EvidenceItem[];
  snapshot_id: string | null;
  index_status: IndexStatus;
  token_budget: number;
  estimated_tokens: number;
  truncated: boolean;
}

export interface RankedSymbol {
  symbol_id: string;
  qualified_name: string;
  name: string;
  symbol_type: SymbolType | null;
  file_path: string;
  start_line: number;
  end_line: number;
  signature: string | null;
  content: string;
  score: number;
  graph_degree: number;
  is_test: boolean;
}

export interface SearchResponse {
  repository_id: string;
  snapshot_id: string | null;
  index_status: IndexStatus;
  results: RankedSymbol[];
  evidence_pack: EvidencePack;
}

export interface ChangeEventRecord {
  id: string;
  repository_id: string;
  snapshot_id: string | null;
  change_type: string;
  file_path: string;
  summary: string | null;
  detected_at: string;
}

export interface SyncResult {
  repository_id: string;
  previous_snapshot_id: string | null;
  new_snapshot_id: string | null;
  index_status: IndexStatus;
  reparsed_files: string[];
  reused_cached_files: string[];
  events_recorded: number;
}

export interface EvaluationRunRecord {
  id: string;
  repository_id: string;
  snapshot_id: string | null;
  metrics: Record<string, unknown>;
  created_at: string;
}

export interface GitFileChange {
  path: string;
  status: string;
  old_path: string | null;
  changed_lines: [number, number][];
}

export interface ChangeContextResponse {
  repository_id: string;
  snapshot_id: string | null;
  index_status: IndexStatus;
  git_changes: GitFileChange[];
  changed_symbols: GraphNode[];
  affected_symbols: GraphNode[];
  related_tests: GraphNode[];
  recent_events: ChangeEventRecord[];
}

export interface ModuleDetailsResponse {
  repository_id: string;
  snapshot_id: string | null;
  index_status: IndexStatus;
  module: GraphNode;
  symbols: SymbolSummaryItem[];
  imported_by: GraphNode[];
  imports_modules: GraphNode[];
  incoming_callers: GraphNode[];
  outgoing_callees: GraphNode[];
}

export interface AuditFindingItem {
  category: string;
  severity: string;
  title: string;
  detail: string;
  symbol_id: string | null;
  qualified_name: string | null;
  file_path: string | null;
  line: number | null;
  confidence?: number;
  evidence?: string[];
  recommended_fix?: string | null;
}

export interface CircularDependencyItem {
  cycle_kind: string;
  severity: string;
  nodes: string[];
  files: string[];
  cycle_path: string;
  explanation: string;
  recommended_fix: string;
  confidence: number;
}

export interface UnresolvedBreakdown {
  total_unresolved_calls: number;
  builtin_or_stdlib_calls: number;
  dynamic_or_attribute_calls: number;
  builtin_calls?: number;
  stdlib_calls?: number;
  external_sdk_calls?: number;
  dynamic_dispatch_calls?: number;
  unresolved_project_calls?: number;
  resolution_coverage?: number;
  top_unresolved_expressions: [string, number][];
}

export interface RepoHealthAudit {
  repository_id: string;
  snapshot_id: string | null;
  unused_symbols: AuditFindingItem[];
  untested_hotspots: AuditFindingItem[];
  complexity_hotspots: AuditFindingItem[];
  leftover_markers: AuditFindingItem[];
  orphan_modules: string[];
  unresolved_breakdown: UnresolvedBreakdown;
  metric_recommendations: AuditFindingItem[];
  circular_dependencies?: CircularDependencyItem[];
  architecture_findings?: AuditFindingItem[];
}

export interface AssistantChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface AssistantResponse {
  repository_id: string;
  snapshot_id: string | null;
  mode: "local" | "gemini";
  answer: string;
  findings: AuditFindingItem[];
  citations: EvidenceItem[];
  suggested_followups: string[];
  audit: RepoHealthAudit;
  evidence_pack: EvidencePack | null;
}
