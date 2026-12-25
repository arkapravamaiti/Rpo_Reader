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
  resolution_category?: string | null;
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

export interface GeminiExplanation {
  enabled: boolean;
  model: string | null;
  answer: string | null;
  snapshot_id: string | null;
  prompt_tokens_estimated: number;
  error: string | null;
}

export interface SearchResponse {
  repository_id: string;
  snapshot_id: string | null;
  index_status: IndexStatus;
  results: RankedSymbol[];
  evidence_pack: EvidencePack;
  explanation?: GeminiExplanation | null;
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

export interface ExecutionPathResult {
  start_id: string;
  target_id: string;
  paths: GraphNode[][];
  snapshot_id: string | null;
  index_status: IndexStatus;
}

export interface SymbolChangeDetail {
  qualified_name: string;
  file_path: string;
  change_kind: string;
  symbol_type: SymbolType | null;
  start_line: number | null;
  end_line: number | null;
}

export interface ClassifiedChanges {
  added_files: string[];
  modified_files: string[];
  deleted_files: string[];
  renamed_files: [string, string][];
  symbol_changes: SymbolChangeDetail[];
  import_changes: string[];
}

export interface SyncResult {
  repository_id: string;
  previous_snapshot_id: string | null;
  new_snapshot_id: string | null;
  index_status: IndexStatus;
  reparsed_files: string[];
  reused_cached_files: string[];
  classified_changes?: ClassifiedChanges;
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

export interface SnapshotDiffSummary {
  repository_id: string;
  from_snapshot: SnapshotRecord;
  to_snapshot: SnapshotRecord;
  added_nodes: GraphNode[];
  removed_nodes: GraphNode[];
  modified_nodes: GraphNode[];
  added_edges: GraphEdge[];
  removed_edges: GraphEdge[];
  from_node_count: number;
  to_node_count: number;
  from_edge_count: number;
  to_edge_count: number;
}

export interface ActivityEventItem {
  id: string;
  event_type: "import" | "snapshot" | "index_job" | "change" | "evaluation";
  title: string;
  description: string;
  status: "healthy" | "warning" | "failed" | "running" | "info";
  timestamp: string;
  target_view: string | null;
  snapshot_id: string | null;
  file_path: string | null;
}

export type GraphLayoutMode = "hierarchical" | "force" | "radial" | "circular";

export interface TextSearchMatch {
  file_path: string;
  language: string;
  line_number: number;
  line_text: string;
  match_start: number;
  match_end: number;
  symbol_id: string | null;
  symbol_name: string | null;
}

export interface TextSearchResponse {
  repository_id: string;
  snapshot_id: string | null;
  query: string;
  total_matches: number;
  truncated: boolean;
  matches: TextSearchMatch[];
}

export interface SnapshotSourceDiffResponse {
  repository_id: string;
  from_snapshot: SnapshotRecord;
  to_snapshot: SnapshotRecord;
  file_path: string;
  symbol_id: string | null;
  symbol_name: string | null;
  baseline_available: boolean;
  target_available: boolean;
  baseline_source: string;
  target_source: string;
  unified_diff: string;
  added_lines: number;
  removed_lines: number;
  changed_symbols: string[];
}


export interface WorkspaceContext {
  file_path?: string | null;
  symbol_id?: string | null;
  symbol_name?: string | null;
  module_id?: string | null;
  start_line?: number | null;
  end_line?: number | null;
  edge_summary?: string | null;
}

export interface ValidatedCitation {
  file_path: string;
  start_line: number;
  end_line: number;
  symbol_id?: string | null;
  symbol_name?: string | null;
  evidence_type: string;
  retrieval_source: string;
  snapshot_id?: string | null;
  verified: boolean;
  verification_note?: string | null;
}

export interface AssistantConversationRecord {
  id: string;
  repository_id: string;
  snapshot_id: string | null;
  title: string;
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface AssistantMessageRecord {
  id: string;
  conversation_id: string;
  repository_id: string;
  snapshot_id: string | null;
  role: "user" | "assistant";
  content: string;
  intent: string | null;
  workflow: string | null;
  mode: string | null;
  model: string | null;
  prompt_tokens: number;
  citations: ValidatedCitation[];
  created_at: string;
}

export interface AssistantChatResponse {
  conversation_id: string;
  user_message: AssistantMessageRecord;
  assistant_message: AssistantMessageRecord;
  intent: string;
  workflow: string;
  mode: "gemini" | "local";
  model: string | null;
  answer: string;
  citations: ValidatedCitation[];
  evidence_pack: EvidencePack | null;
  suggested_followups: string[];
  retrieval_ms: number;
  generation_ms: number;
  token_usage_estimated: number;
  error: string | null;
}

export interface AssistantRetrieveResponse {
  repository_id: string;
  snapshot_id: string | null;
  intent: string;
  workflow: string;
  matched_rule: string;
  entities: Record<string, unknown>;
  citations: ValidatedCitation[];
  evidence_pack: EvidencePack | null;
  retrieval_ms: number;
}

export interface Phase6RiskAssessment {
  level: "LOW" | "MODERATE" | "HIGH" | "CRITICAL";
  score: number;
  factors: Record<string, number>;
  reasons: string[];
  formula: string;
}

export interface Phase6ImpactReport {
  analysis_id: string;
  repository_id: string;
  base_snapshot_id: string | null;
  target_snapshot_id: string | null;
  input_mode: "snapshot" | "git_diff" | "selection" | "description";
  proposed_change: boolean;
  change_description: string | null;
  direction: TraversalDirection;
  max_depth: number;
  truncated: boolean;
  created_at: string;
  changed_files: string[];
  changed_symbols: string[];
  changed_nodes: GraphNode[];
  direct_impact: GraphNode[];
  indirect_impact: GraphNode[];
  levels: Record<string, GraphNode[]>;
  edges: GraphEdge[];
  relationship_counts: Record<string, number>;
  affected_files: string[];
  tests: {
    direct: GraphNode[];
    indirect: GraphNode[];
    uncertain: GraphNode[];
    suggested_files: string[];
    scope_disclaimer: string;
  };
  api_impact: { qualified_name: string; file_path: string; kind: string; evidence_status: string }[];
  database_impact: { qualified_name: string; file_path: string; kind: string; evidence_status: string }[];
  risk: Phase6RiskAssessment;
  in_cycle: boolean;
  snapshot_diff_summary: Record<string, number> | null;
  validation_plan: {
    suggested_test_files: string[];
    manual_checks: string[];
    limitations: string[];
  };
  citations: ValidatedCitation[];
  ai_explanation: string | null;
}

export interface Phase6HistoryItem {
  id: string;
  repository_id: string;
  base_snapshot_id: string | null;
  target_snapshot_id: string | null;
  input_mode: string;
  risk_level: string;
  risk_score: number;
  affected_count: number;
  created_at: string;
}
