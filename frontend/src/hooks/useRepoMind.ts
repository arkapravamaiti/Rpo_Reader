import { useCallback, useEffect, useState } from "react";
import { repomindApi } from "../services/api";
import type { AssistantTurn } from "../components/AssistantPanel/AssistantPanel";
import type {
  AssistantChatMessage,
  ChangeContextResponse,
  ChangeEventRecord,
  EvaluationRunRecord,
  EvidencePack,
  GraphNode,
  ImpactAnalysisResult,
  IndexStatusResponse,
  ModuleDetailsResponse,
  RankedSymbol,
  RelationshipType,
  RepoHealthAudit,
  RepositoryOverview,
  RepositoryRecord,
  SerializedGraph,
  SourceSnippetResponse,
  SuggestionItem,
  SymbolDependenciesResponse,
  SymbolDetailsResponse,
  SymbolSummaryItem,
  TraversalDirection,
  TreeNode,
} from "../types/repomind";

export function useRepoMind() {
  const [repositories, setRepositories] = useState<RepositoryRecord[]>([]);
  const [activeRepoId, setActiveRepoId] = useState<string | null>(null);
  const [overview, setOverview] = useState<RepositoryOverview | null>(null);
  const [status, setStatus] = useState<IndexStatusResponse | null>(null);
  const [tree, setTree] = useState<TreeNode[]>([]);
  const [symbols, setSymbols] = useState<SymbolSummaryItem[]>([]);
  const [suggestions, setSuggestions] = useState<SuggestionItem[]>([]);
  const [archGraph, setArchGraph] = useState<SerializedGraph | null>(null);
  const [includeExternal, setIncludeExternal] = useState(false);

  const [selectedModuleId, setSelectedModuleId] = useState<string | null>(null);
  const [moduleDetails, setModuleDetails] = useState<ModuleDetailsResponse | null>(null);

  const [selectedSymbolId, setSelectedSymbolId] = useState<string | null>(null);
  const [symbolDetails, setSymbolDetails] = useState<SymbolDetailsResponse | null>(null);
  const [dependencies, setDependencies] = useState<SymbolDependenciesResponse | null>(null);
  const [depDirection, setDepDirection] = useState<TraversalDirection>("both");
  const [depRelationships, setDepRelationships] = useState<RelationshipType[]>(["CALLS"]);

  const [impact, setImpact] = useState<ImpactAnalysisResult | null>(null);
  const [impactDepth, setImpactDepth] = useState(3);
  const [impactDirection, setImpactDirection] = useState<TraversalDirection>("both");

  const [sourceSnippet, setSourceSnippet] = useState<SourceSnippetResponse | null>(null);
  const [highlightRange, setHighlightRange] = useState<[number, number] | null>(null);

  const [searchQuery, setSearchQuery] = useState("");
  const [tokenBudget, setTokenBudget] = useState(4000);
  const [searchResults, setSearchResults] = useState<RankedSymbol[]>([]);
  const [evidencePack, setEvidencePack] = useState<EvidencePack | null>(null);

  const [changes, setChanges] = useState<ChangeEventRecord[]>([]);
  const [changeContext, setChangeContext] = useState<ChangeContextResponse | null>(null);
  const [evalRuns, setEvalRuns] = useState<EvaluationRunRecord[]>([]);
  const [audit, setAudit] = useState<RepoHealthAudit | null>(null);
  const [assistantTurns, setAssistantTurns] = useState<AssistantTurn[]>([]);
  const [askingAssistant, setAskingAssistant] = useState(false);

  const [loadingRepo, setLoadingRepo] = useState(false);
  const [searching, setSearching] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [evaluating, setEvaluating] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [geminiStatus, setGeminiStatus] = useState<{ enabled: boolean; model: string | null }>({
    enabled: false,
    model: null,
  });

  const refreshRepositories = useCallback(async () => {
    const list = await repomindApi.listRepositories();
    setRepositories(list);
    if (list.length > 0 && !activeRepoId) {
      setActiveRepoId(list[0].id);
    }
    return list;
  }, [activeRepoId]);

  const loadRepositoryWorkspace = useCallback(
    async (repoId: string, extFlag = includeExternal) => {
      setErrorMessage(null);
      const [ov, st, tr, chg, evs] = await Promise.all([
        repomindApi.getRepositoryOverview(repoId),
        repomindApi.getIndexStatus(repoId),
        repomindApi.getFileTree(repoId),
        repomindApi.getChanges(repoId),
        repomindApi.listEvaluationRuns(repoId),
      ]);
      setOverview(ov);
      setStatus(st);
      setTree(tr);
      setChanges(chg);
      setEvalRuns(evs);

      if (st.active_snapshot) {
        const [syms, sugg, arch, chgCtx, repoAudit] = await Promise.all([
          repomindApi.listSymbols(repoId),
          repomindApi.getSuggestions(repoId),
          repomindApi.getRepositoryGraph(repoId, "architecture", extFlag),
          repomindApi.getChangeContext(repoId),
          repomindApi.getRepoAudit(repoId),
        ]);
        setSymbols(syms);
        setSuggestions(sugg);
        setArchGraph(arch);
        setChangeContext(chgCtx);
        setAudit(repoAudit);

        // Auto-select first connected module in Architecture view
        const connectedMod =
          arch.edges.length > 0
            ? arch.nodes.find((n) => n.id === arch.edges[0].source_id) ?? arch.nodes[0]
            : arch.nodes[0];
        if (connectedMod) {
          setSelectedModuleId(connectedMod.id);
        }

        // Auto-select top non-test function for Function/Impact graphs
        const firstSymbol = syms.find((s) => !s.is_test) ?? syms[0];
        if (firstSymbol) {
          setSelectedSymbolId(firstSymbol.id);
        }
      } else {
        setSymbols([]);
        setSuggestions([]);
        setArchGraph(null);
        setChangeContext(null);
        setModuleDetails(null);
        setAudit(null);
      }
    },
    [includeExternal],
  );

  useEffect(() => {
    repomindApi
      .getHealth()
      .then((h) => setGeminiStatus({ enabled: Boolean(h.gemini_enabled), model: h.gemini_model ?? null }))
      .catch(() => {});
    refreshRepositories().catch((err) => setErrorMessage(String(err.message ?? err)));
  }, [refreshRepositories]);

  useEffect(() => {
    if (!activeRepoId) return;
    setAssistantTurns([]);
    loadRepositoryWorkspace(activeRepoId).catch((err) => setErrorMessage(String(err.message ?? err)));
  }, [activeRepoId, loadRepositoryWorkspace]);

  // Load selected module details whenever selectedModuleId changes
  useEffect(() => {
    if (!activeRepoId || !selectedModuleId || !status?.active_snapshot) return;
    let cancelled = false;
    repomindApi
      .getModuleDetails(activeRepoId, selectedModuleId)
      .then((res) => {
        if (!cancelled) setModuleDetails(res);
      })
      .catch(() => {
        // Ignore transient module lookup errors
      });
    return () => {
      cancelled = true;
    };
  }, [activeRepoId, selectedModuleId, status?.active_snapshot?.id]);

  // Reload symbol inspection views whenever selectedSymbolId or filters change
  useEffect(() => {
    if (!activeRepoId || !selectedSymbolId || !status?.active_snapshot) return;
    let cancelled = false;
    (async () => {
      try {
        const [details, deps, imp] = await Promise.all([
          repomindApi.getSymbolDetails(selectedSymbolId, activeRepoId),
          repomindApi.getSymbolDependencies(selectedSymbolId, activeRepoId, depDirection, depRelationships),
          repomindApi.getImpactAnalysis(selectedSymbolId, activeRepoId, impactDepth, impactDirection),
        ]);
        if (cancelled) return;
        setSymbolDetails(details);
        setDependencies(deps);
        setImpact(imp);

        if (details.symbol.file_path) {
          const fileSrc = await repomindApi.getSourceSnippet(activeRepoId, details.symbol.file_path, 1);
          if (!cancelled) {
            setSourceSnippet(fileSrc);
            if (details.symbol.start_line) {
              setHighlightRange([
                details.symbol.start_line,
                details.symbol.end_line ?? details.symbol.start_line,
              ]);
            }
          }
        }
      } catch (err) {
        if (!cancelled) {
          setErrorMessage(err instanceof Error ? err.message : String(err));
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [
    activeRepoId,
    selectedSymbolId,
    status?.active_snapshot?.id,
    depDirection,
    depRelationships,
    impactDepth,
    impactDirection,
  ]);

  const registerAndIndex = useCallback(
    async (inputValue: string) => {
      const trimmed = inputValue.trim();
      if (!trimmed) return;
      setLoadingRepo(true);
      setErrorMessage(null);
      try {
        const payload = trimmed.startsWith("http://") || trimmed.startsWith("https://")
          ? { github_url: trimmed }
          : { path: trimmed };
        const registered = await repomindApi.registerRepository(payload);
        await repomindApi.indexRepository(registered.id, true, false);
        await refreshRepositories();
        setSelectedSymbolId(null);
        setSelectedModuleId(null);
        setEvidencePack(null);
        setSearchResults([]);
        setAssistantTurns([]);
        setActiveRepoId(registered.id);
        await loadRepositoryWorkspace(registered.id);
      } catch (err) {
        setErrorMessage(err instanceof Error ? err.message : String(err));
      } finally {
        setLoadingRepo(false);
      }
    },
    [loadRepositoryWorkspace, refreshRepositories],
  );

  const reindexActive = useCallback(async () => {
    if (!activeRepoId) return;
    setLoadingRepo(true);
    setErrorMessage(null);
    try {
      await repomindApi.indexRepository(activeRepoId, true, true);
      await loadRepositoryWorkspace(activeRepoId);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : String(err));
    } finally {
      setLoadingRepo(false);
    }
  }, [activeRepoId, loadRepositoryWorkspace]);

  const toggleExternalImports = useCallback(
    async (next: boolean) => {
      setIncludeExternal(next);
      if (!activeRepoId) return;
      const arch = await repomindApi.getRepositoryGraph(activeRepoId, "architecture", next);
      setArchGraph(arch);
    },
    [activeRepoId],
  );

  const openFileAtLine = useCallback(
    async (filePath: string, line = 1) => {
      if (!activeRepoId) return;
      try {
        const snip = await repomindApi.getSourceSnippet(activeRepoId, filePath, 1);
        setSourceSnippet(snip);
        setHighlightRange([line, line]);
      } catch (err) {
        setErrorMessage(err instanceof Error ? err.message : String(err));
      }
    },
    [activeRepoId],
  );

  const selectModuleNode = useCallback(
    async (node: GraphNode) => {
      setSelectedModuleId(node.id);
      if (node.file_path) {
        openFileAtLine(node.file_path, 1);
      }
    },
    [openFileAtLine],
  );

  const runSearch = useCallback(
    async (overrideQuery?: string) => {
      const q = (overrideQuery ?? searchQuery).trim();
      if (!activeRepoId || !q) return;
      setSearching(true);
      setErrorMessage(null);
      try {
        const res = await repomindApi.searchCode(activeRepoId, q, tokenBudget, 2);
        setSearchResults(res.results);
        setEvidencePack(res.evidence_pack);
        if (res.results.length > 0) {
          setSelectedSymbolId(res.results[0].symbol_id);
        }
      } catch (err) {
        setErrorMessage(err instanceof Error ? err.message : String(err));
      } finally {
        setSearching(false);
      }
    },
    [activeRepoId, searchQuery, tokenBudget],
  );

  const syncChanges = useCallback(async () => {
    if (!activeRepoId) return;
    setSyncing(true);
    setErrorMessage(null);
    try {
      await repomindApi.syncChanges(activeRepoId);
      await loadRepositoryWorkspace(activeRepoId);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : String(err));
    } finally {
      setSyncing(false);
    }
  }, [activeRepoId, loadRepositoryWorkspace]);

  const runEvaluation = useCallback(async () => {
    if (!activeRepoId) return;
    setEvaluating(true);
    setErrorMessage(null);
    try {
      await repomindApi.runEvaluation(activeRepoId);
      const [runs, refreshedAudit] = await Promise.all([
        repomindApi.listEvaluationRuns(activeRepoId),
        repomindApi.getRepoAudit(activeRepoId),
      ]);
      setEvalRuns(runs);
      setAudit(refreshedAudit);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : String(err));
    } finally {
      setEvaluating(false);
    }
  }, [activeRepoId]);

  const askAssistant = useCallback(
    async (question: string) => {
      if (!activeRepoId || !question.trim()) return;
      const userTurn: AssistantTurn = {
        id: `u-${Date.now()}`,
        role: "user",
        content: question.trim(),
      };
      const history: AssistantChatMessage[] = assistantTurns.slice(-6).map((t) => ({
        role: t.role,
        content: t.content,
      }));
      setAssistantTurns((prev) => [...prev, userTurn]);
      setAskingAssistant(true);
      setErrorMessage(null);
      try {
        const res = await repomindApi.askAssistant(activeRepoId, question.trim(), history, tokenBudget);
        setAudit(res.audit);
        setAssistantTurns((prev) => [
          ...prev,
          {
            id: `a-${Date.now()}`,
            role: "assistant",
            content: res.answer,
            response: res,
          },
        ]);
      } catch (err) {
        setErrorMessage(err instanceof Error ? err.message : String(err));
      } finally {
        setAskingAssistant(false);
      }
    },
    [activeRepoId, assistantTurns, tokenBudget],
  );

  const selectGraphNode = useCallback(
    (node: GraphNode) => {
      if (node.node_kind === "symbol") {
        setSelectedSymbolId(node.id);
      } else if (node.node_kind === "module") {
        selectModuleNode(node);
      } else if (node.file_path) {
        openFileAtLine(node.file_path, node.start_line ?? 1);
      }
    },
    [openFileAtLine, selectModuleNode],
  );

  return {
    repositories,
    activeRepoId,
    setActiveRepoId,
    overview,
    status,
    tree,
    symbols,
    suggestions,
    archGraph,
    includeExternal,
    toggleExternalImports,
    selectedModuleId,
    moduleDetails,
    selectModuleNode,
    selectedSymbolId,
    setSelectedSymbolId,
    symbolDetails,
    dependencies,
    depDirection,
    setDepDirection,
    depRelationships,
    setDepRelationships,
    impact,
    impactDepth,
    setImpactDepth,
    impactDirection,
    setImpactDirection,
    sourceSnippet,
    highlightRange,
    searchQuery,
    setSearchQuery,
    tokenBudget,
    setTokenBudget,
    searchResults,
    evidencePack,
    changes,
    changeContext,
    evalRuns,
    audit,
    assistantTurns,
    askingAssistant,
    askAssistant,
    setAssistantTurns,
    loadingRepo,
    searching,
    syncing,
    evaluating,
    geminiStatus,
    errorMessage,
    setErrorMessage,
    registerAndIndex,
    reindexActive,
    openFileAtLine,
    runSearch,
    syncChanges,
    runEvaluation,
    selectGraphNode,
  };
}
