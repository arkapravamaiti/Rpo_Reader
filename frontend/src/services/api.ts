import type {
  ActivityEventItem,
  AssistantChatMessage,
  AssistantChatResponse,
  AssistantConversationRecord,
  AssistantMessageRecord,
  AssistantResponse,
  AssistantRetrieveResponse,
  ChangeContextResponse,
  ChangeEventRecord,
  CircularDependencyItem,
  EvaluationRunRecord,
  ExecutionPathResult,
  ImpactAnalysisResult,
  IndexJobRecord,
  IndexStatusResponse,
  ModuleDetailsResponse,
  Phase6HistoryItem,
  Phase6ImpactReport,
  RelationshipType,
  RepoHealthAudit,
  RepositoryOverview,
  RepositoryRecord,
  SearchResponse,
  SerializedGraph,
  SnapshotDiffSummary,
  SnapshotRecord,
  SnapshotSourceDiffResponse,
  SourceSnippetResponse,
  SuggestionItem,
  SymbolDependenciesResponse,
  SymbolDetailsResponse,
  SymbolSummaryItem,
  SyncResult,
  TextSearchResponse,
  TraversalDirection,
  TreeNode,
  WorkspaceContext,
} from "../types/repomind";

const API_BASE = import.meta.env.VITE_API_BASE ?? "";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${url}`, {
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });

  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const errBody = await response.json();
      if (errBody?.message) {
        message = errBody.message;
      } else if (errBody?.detail) {
        message = typeof errBody.detail === "string" ? errBody.detail : JSON.stringify(errBody.detail);
      }
    } catch {
      // Ignore JSON parse error
    }
    throw new Error(message);
  }

  return response.json() as Promise<T>;
}

export const repomindApi = {
  getHealth(): Promise<{ status: string; app: string; version: string; gemini_enabled?: boolean; gemini_model?: string | null }> {
    return requestJson("/health");
  },

  registerRepository(input: { path?: string; github_url?: string; name?: string }): Promise<RepositoryRecord> {
    return requestJson<RepositoryRecord>("/api/repositories", {
      method: "POST",
      body: JSON.stringify(input),
    });
  },

  listRepositories(): Promise<RepositoryRecord[]> {
    return requestJson<RepositoryRecord[]>("/api/repositories");
  },

  getRepositoryOverview(repositoryId: string): Promise<RepositoryOverview> {
    return requestJson<RepositoryOverview>(`/api/repositories/${encodeURIComponent(repositoryId)}`);
  },

  indexRepository(repositoryId: string, sync = true, force = false): Promise<IndexJobRecord> {
    const params = new URLSearchParams({
      sync: String(sync),
      force: String(force),
    });
    return requestJson<IndexJobRecord>(
      `/api/repositories/${encodeURIComponent(repositoryId)}/index?${params}`,
      { method: "POST" },
    );
  },

  getIndexStatus(repositoryId: string): Promise<IndexStatusResponse> {
    return requestJson<IndexStatusResponse>(`/api/repositories/${encodeURIComponent(repositoryId)}/status`);
  },

  getFileTree(repositoryId: string): Promise<TreeNode[]> {
    return requestJson<TreeNode[]>(`/api/repositories/${encodeURIComponent(repositoryId)}/tree`);
  },

  listSymbols(repositoryId: string, query?: string): Promise<SymbolSummaryItem[]> {
    const params = new URLSearchParams({ limit: "500" });
    if (query) params.set("q", query);
    return requestJson<SymbolSummaryItem[]>(
      `/api/repositories/${encodeURIComponent(repositoryId)}/symbols?${params}`,
    );
  },

  getSuggestions(repositoryId: string): Promise<SuggestionItem[]> {
    return requestJson<SuggestionItem[]>(
      `/api/repositories/${encodeURIComponent(repositoryId)}/suggestions`,
    );
  },

  getRepositoryGraph(
    repositoryId: string,
    view: "architecture" | "full" = "architecture",
    includeExternal = false,
  ): Promise<SerializedGraph> {
    const params = new URLSearchParams({
      view,
      include_external: String(includeExternal),
      include_unresolved: "true",
    });
    return requestJson<SerializedGraph>(
      `/api/repositories/${encodeURIComponent(repositoryId)}/graph?${params}`,
    );
  },

  getSymbolDetails(symbolId: string, repositoryId: string): Promise<SymbolDetailsResponse> {
    const params = new URLSearchParams({ repository_id: repositoryId });
    return requestJson<SymbolDetailsResponse>(`/api/symbols/${encodeURIComponent(symbolId)}?${params}`);
  },

  getSymbolDependencies(
    symbolId: string,
    repositoryId: string,
    direction: TraversalDirection = "both",
    relationshipTypes: RelationshipType[] = ["CALLS"],
  ): Promise<SymbolDependenciesResponse> {
    const params = new URLSearchParams({
      repository_id: repositoryId,
      direction,
    });
    for (const rel of relationshipTypes) {
      params.append("relationship_types", rel);
    }
    return requestJson<SymbolDependenciesResponse>(
      `/api/symbols/${encodeURIComponent(symbolId)}/dependencies?${params}`,
    );
  },

  getImpactAnalysis(
    symbolId: string,
    repositoryId: string,
    maxDepth = 3,
    direction: TraversalDirection = "both",
    relationshipTypes: RelationshipType[] = ["CALLS"],
  ): Promise<ImpactAnalysisResult> {
    const params = new URLSearchParams({
      repository_id: repositoryId,
      max_depth: String(maxDepth),
      direction,
    });
    for (const rel of relationshipTypes) {
      params.append("relationship_types", rel);
    }
    return requestJson<ImpactAnalysisResult>(
      `/api/symbols/${encodeURIComponent(symbolId)}/impact?${params}`,
    );
  },

  getSourceSnippet(
    repositoryId: string,
    filePath: string,
    startLine = 1,
    endLine?: number,
  ): Promise<SourceSnippetResponse> {
    const params = new URLSearchParams({
      file_path: filePath,
      start_line: String(startLine),
    });
    if (endLine !== undefined) params.set("end_line", String(endLine));
    return requestJson<SourceSnippetResponse>(
      `/api/repositories/${encodeURIComponent(repositoryId)}/source?${params}`,
    );
  },

  searchCode(
    repositoryId: string,
    query: string,
    tokenBudget = 4000,
    maxDepth = 2,
    includeExplanation = false,
  ): Promise<SearchResponse> {
    return requestJson<SearchResponse>("/api/search", {
      method: "POST",
      body: JSON.stringify({
        repository_id: repositoryId,
        query,
        limit: 12,
        token_budget: tokenBudget,
        max_depth: maxDepth,
        include_explanation: includeExplanation,
      }),
    });
  },

  getChanges(repositoryId: string): Promise<ChangeEventRecord[]> {
    return requestJson<ChangeEventRecord[]>(
      `/api/repositories/${encodeURIComponent(repositoryId)}/changes`,
    );
  },

  syncChanges(repositoryId: string): Promise<SyncResult> {
    return requestJson<SyncResult>(
      `/api/repositories/${encodeURIComponent(repositoryId)}/sync`,
      { method: "POST" },
    );
  },

  listEvaluationRuns(repositoryId: string): Promise<EvaluationRunRecord[]> {
    const params = new URLSearchParams({ repository_id: repositoryId });
    return requestJson<EvaluationRunRecord[]>(`/api/evaluation/runs?${params}`);
  },

  runEvaluation(repositoryId: string): Promise<EvaluationRunRecord> {
    return requestJson<EvaluationRunRecord>("/api/evaluation/run", {
      method: "POST",
      body: JSON.stringify({ repository_id: repositoryId }),
    });
  },

  getModuleDetails(repositoryId: string, moduleId: string): Promise<ModuleDetailsResponse> {
    const params = new URLSearchParams({ module_id: moduleId });
    return requestJson<ModuleDetailsResponse>(
      `/api/repositories/${encodeURIComponent(repositoryId)}/module-details?${params}`,
    );
  },

  getChangeContext(repositoryId: string): Promise<ChangeContextResponse> {
    return requestJson<ChangeContextResponse>(
      `/api/repositories/${encodeURIComponent(repositoryId)}/change-context`,
    );
  },

  getRepoAudit(repositoryId: string): Promise<RepoHealthAudit> {
    return requestJson<RepoHealthAudit>(
      `/api/repositories/${encodeURIComponent(repositoryId)}/audit`,
    );
  },

  getCircularDependencies(repositoryId: string): Promise<CircularDependencyItem[]> {
    return requestJson<CircularDependencyItem[]>(
      `/api/repositories/${encodeURIComponent(repositoryId)}/cycles`,
    );
  },

  getExecutionPath(
    repositoryId: string,
    start: string,
    target: string,
    maxDepth = 8,
  ): Promise<ExecutionPathResult> {
    const params = new URLSearchParams({
      start,
      target,
      max_depth: String(maxDepth),
    });
    return requestJson<ExecutionPathResult>(
      `/api/repositories/${encodeURIComponent(repositoryId)}/paths?${params}`,
    );
  },

  listSnapshots(repositoryId: string): Promise<SnapshotRecord[]> {
    return requestJson<SnapshotRecord[]>(
      `/api/repositories/${encodeURIComponent(repositoryId)}/snapshots`,
    );
  },

  compareSnapshots(
    repositoryId: string,
    fromSnapshot: string,
    toSnapshot: string,
  ): Promise<SnapshotDiffSummary> {
    const params = new URLSearchParams({
      from_snapshot: fromSnapshot,
      to_snapshot: toSnapshot,
    });
    return requestJson<SnapshotDiffSummary>(
      `/api/repositories/${encodeURIComponent(repositoryId)}/snapshots/compare?${params}`,
    );
  },

  getActivity(repositoryId: string, limit = 30): Promise<ActivityEventItem[]> {
    const params = new URLSearchParams({ limit: String(limit) });
    return requestJson<ActivityEventItem[]>(
      `/api/repositories/${encodeURIComponent(repositoryId)}/activity?${params}`,
    );
  },

  textSearch(
    repositoryId: string,
    query: string,
    opts?: { language?: string; directory?: string; extension?: string; limit?: number },
  ): Promise<TextSearchResponse> {
    const params = new URLSearchParams({
      q: query,
      limit: String(opts?.limit ?? 80),
    });
    if (opts?.language) params.set("language", opts.language);
    if (opts?.directory) params.set("directory", opts.directory);
    if (opts?.extension) params.set("extension", opts.extension);
    return requestJson<TextSearchResponse>(
      `/api/repositories/${encodeURIComponent(repositoryId)}/text-search?${params}`,
    );
  },

  getSnapshotSourceDiff(
    repositoryId: string,
    fromSnapshot: string,
    toSnapshot: string,
    filePath: string,
    symbolId?: string,
  ): Promise<SnapshotSourceDiffResponse> {
    const params = new URLSearchParams({
      from_snapshot: fromSnapshot,
      to_snapshot: toSnapshot,
      file_path: filePath,
    });
    if (symbolId) params.set("symbol_id", symbolId);
    return requestJson<SnapshotSourceDiffResponse>(
      `/api/repositories/${encodeURIComponent(repositoryId)}/snapshots/source-diff?${params}`,
    );
  },

  askAssistant(
    repositoryId: string,
    question: string,
    history: AssistantChatMessage[] = [],
    tokenBudget = 4000,
  ): Promise<AssistantResponse> {
    return requestJson<AssistantResponse>("/api/assistant/ask", {
      method: "POST",
      body: JSON.stringify({
        repository_id: repositoryId,
        question,
        history,
        token_budget: tokenBudget,
      }),
    });
  },

  listConversations(repositoryId: string, query?: string): Promise<AssistantConversationRecord[]> {
    const params = new URLSearchParams({ repository_id: repositoryId });
    if (query) params.set("q", query);
    return requestJson<AssistantConversationRecord[]>(`/api/assistant/conversations?${params}`);
  },

  createConversation(repositoryId: string, title = "New conversation"): Promise<AssistantConversationRecord> {
    return requestJson<AssistantConversationRecord>("/api/assistant/conversations", {
      method: "POST",
      body: JSON.stringify({ repository_id: repositoryId, title }),
    });
  },

  getConversation(
    repositoryId: string,
    conversationId: string,
  ): Promise<{ conversation: AssistantConversationRecord; messages: AssistantMessageRecord[] }> {
    const params = new URLSearchParams({ repository_id: repositoryId });
    return requestJson(`/api/assistant/conversations/${encodeURIComponent(conversationId)}?${params}`);
  },

  renameConversation(
    repositoryId: string,
    conversationId: string,
    title: string,
  ): Promise<AssistantConversationRecord> {
    return requestJson<AssistantConversationRecord>(
      `/api/assistant/conversations/${encodeURIComponent(conversationId)}`,
      {
        method: "PATCH",
        body: JSON.stringify({ repository_id: repositoryId, title }),
      },
    );
  },

  deleteConversation(repositoryId: string, conversationId: string): Promise<{ deleted: boolean }> {
    const params = new URLSearchParams({ repository_id: repositoryId });
    return requestJson(`/api/assistant/conversations/${encodeURIComponent(conversationId)}?${params}`, {
      method: "DELETE",
    });
  },

  chatAssistant(
    input: {
      repository_id: string;
      question: string;
      conversation_id?: string | null;
      workflow?: string | null;
      context?: WorkspaceContext | null;
      token_budget?: number;
      use_gemini?: boolean;
    },
    signal?: AbortSignal,
  ): Promise<AssistantChatResponse> {
    return requestJson<AssistantChatResponse>("/api/assistant/chat", {
      method: "POST",
      body: JSON.stringify(input),
      signal,
    });
  },

  retrieveAssistantEvidence(input: {
    repository_id: string;
    question: string;
    workflow?: string | null;
    context?: WorkspaceContext | null;
    token_budget?: number;
  }): Promise<AssistantRetrieveResponse> {
    return requestJson<AssistantRetrieveResponse>("/api/assistant/retrieve", {
      method: "POST",
      body: JSON.stringify(input),
    });
  },

  runPhase6Impact(input: {
    repository_id: string;
    input_mode: "snapshot" | "git_diff" | "selection" | "description";
    base_snapshot_id?: string | null;
    target_snapshot_id?: string | null;
    file_paths?: string[];
    symbol_ids?: string[];
    description?: string | null;
    direction?: TraversalDirection;
    max_depth?: number;
    include_ai_explanation?: boolean;
    persist?: boolean;
  }): Promise<Phase6ImpactReport> {
    return requestJson<Phase6ImpactReport>("/api/impact/analyze", {
      method: "POST",
      body: JSON.stringify(input),
    });
  },

  listImpactHistory(repositoryId: string, limit = 25): Promise<Phase6HistoryItem[]> {
    const params = new URLSearchParams({ repository_id: repositoryId, limit: String(limit) });
    return requestJson<Phase6HistoryItem[]>(`/api/impact/history?${params}`);
  },

  getImpactReport(repositoryId: string, analysisId: string): Promise<Phase6ImpactReport> {
    const params = new URLSearchParams({ repository_id: repositoryId });
    return requestJson<Phase6ImpactReport>(
      `/api/impact/${encodeURIComponent(analysisId)}?${params}`,
    );
  },

  async exportImpactMarkdown(repositoryId: string, analysisId: string): Promise<string> {
    const params = new URLSearchParams({ repository_id: repositoryId });
    const res = await fetch(
      `${API_BASE}/api/impact/${encodeURIComponent(analysisId)}/report?${params}`,
    );
    if (!res.ok) throw new Error(`Export failed (${res.status})`);
    return res.text();
  },
};
