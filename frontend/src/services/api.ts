import type {
  AssistantChatMessage,
  AssistantResponse,
  ChangeContextResponse,
  ChangeEventRecord,
  EvaluationRunRecord,
  ImpactAnalysisResult,
  IndexJobRecord,
  IndexStatusResponse,
  ModuleDetailsResponse,
  RelationshipType,
  RepoHealthAudit,
  RepositoryOverview,
  RepositoryRecord,
  SearchResponse,
  SerializedGraph,
  SourceSnippetResponse,
  SuggestionItem,
  SymbolDependenciesResponse,
  SymbolDetailsResponse,
  SymbolSummaryItem,
  SyncResult,
  TraversalDirection,
  TreeNode,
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
  ): Promise<SearchResponse> {
    return requestJson<SearchResponse>("/api/search", {
      method: "POST",
      body: JSON.stringify({
        repository_id: repositoryId,
        query,
        limit: 12,
        token_budget: tokenBudget,
        max_depth: maxDepth,
        include_explanation: false,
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

  getCircularDependencies(repositoryId: string): Promise<import("../types/repomind").CircularDependencyItem[]> {
    return requestJson<import("../types/repomind").CircularDependencyItem[]>(
      `/api/repositories/${encodeURIComponent(repositoryId)}/cycles`,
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
};
