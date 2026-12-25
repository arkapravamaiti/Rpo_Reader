"""Unified application services shared by the FastAPI dashboard API and MCP server."""

from __future__ import annotations

import difflib
import json
import threading
import time
import uuid
from collections import Counter, OrderedDict
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path, PurePosixPath

import networkx as nx

from repomind.changes.git_diff import GitDiffInspector
from repomind.changes.incremental_indexer import IncrementalIndexer
from repomind.changes.synchronizer import GraphSynchronizer
from repomind.config import Settings
from repomind.contracts import (
    ActivityEventItem,
    AssistantChatRequest,
    AssistantChatResponse,
    AssistantConversationRecord,
    AssistantMessageRecord,
    AssistantRequest,
    AssistantResponse,
    AssistantRetrieveResponse,
    ChangeContextResponse,
    ChangeEventRecord,
    CircularDependencyItem,
    EvaluationRunRecord,
    ExecutionPathResult,
    GraphEdge,
    GraphNode,
    ImpactAnalysisResult,
    IndexJobRecord,
    IndexStatus,
    IndexStatusResponse,
    ModuleDetailsResponse,
    ParseStatus,
    RelationshipType,
    RepoHealthAudit,
    RepositoryOverview,
    RepositoryRecord,
    ResolutionType,
    SearchRequest,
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
    SymbolType,
    SyncResult,
    TextSearchMatch,
    TextSearchResponse,
    TreeNode,
    ValidatedCitation,
    WorkspaceContext,
    utc_now,
)
from repomind.exceptions import PathTraversalError, SymbolNotFoundError
from repomind.graph.architecture_intel import ArchitectureIntelligenceAnalyzer
from repomind.graph.impact import ImpactAnalyzer
from repomind.graph.resolver import DependencyResolver
from repomind.graph.serializer import GraphSerializer
from repomind.graph.traversal import GraphTraversal, TraversalDirection
from repomind.ingestion.repository import RepositoryManager
from repomind.parser.python_parser import PythonParser
from repomind.rag.assistant import RepoAssistant, RepoHealthAuditEngine
from repomind.rag.chunker import CodeChunker
from repomind.rag.citation_validator import validate_citations
from repomind.rag.context_builder import ContextBuilder
from repomind.rag.gemini import GeminiClient, sanitize_untrusted_text
from repomind.rag.query_classifier import classify_query
from repomind.rag.ranker import ContextRanker
from repomind.rag.retriever import CodeRetriever
from repomind.rag.workflows import (
    followups_for_workflow,
    scan_security_leads,
    workflow_format_instructions,
)
from repomind.storage.conversation_store import ConversationStore
from repomind.storage.database import DatabaseManager
from repomind.storage.graph_store import GraphStore
from repomind.storage.repository_store import RepositoryStore
from repomind.storage.search_store import SearchStore


class RepoMindService:
    """Single source of truth for repository indexing, graph queries, search, and source reading."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.repo_manager = RepositoryManager(settings)
        self.parser = PythonParser()
        self.resolver = DependencyResolver()
        self.traversal = GraphTraversal()
        self.impact_analyzer = ImpactAnalyzer(self.traversal)
        self.serializer = GraphSerializer(self.traversal)
        self.chunker = CodeChunker()
        self.ranker = ContextRanker()
        self.gemini = GeminiClient(settings)
        self.incremental_indexer = IncrementalIndexer(settings, self.parser)
        self.synchronizer = GraphSynchronizer(settings)
        self.git_diff = GitDiffInspector(settings.git_timeout_seconds)
        self._cache_lock = threading.Lock()
        self._graph_cache: OrderedDict[tuple[str, str], tuple[SnapshotRecord, nx.MultiDiGraph]] = OrderedDict()
        self._max_cached_snapshots = 16
        self._repo_locks_guard = threading.Lock()
        self._repo_locks: dict[str, threading.RLock] = {}
        self._cache_hits = 0
        self._cache_misses = 0

    def _get_repo_lock(self, repository_id: str) -> threading.RLock:
        with self._repo_locks_guard:
            lock = self._repo_locks.get(repository_id)
            if lock is None:
                lock = threading.RLock()
                self._repo_locks[repository_id] = lock
            return lock

    def _repo_db(self, repository_id: str) -> DatabaseManager:
        db = DatabaseManager(self.settings.get_repository_db_path(repository_id))
        db.initialize_schema()
        return db

    def _sync_catalog(self, repository_id: str) -> RepositoryRecord:
        repo_store = RepositoryStore(self._repo_db(repository_id))
        repo = repo_store.require_repository(repository_id)
        self.repo_manager.catalog_db.save_repository(repo)
        return repo

    def register_local_repository(self, path: str | Path, *, name: str | None = None) -> RepositoryRecord:
        """Register a local repository directory."""
        return self.repo_manager.register_local_repository(Path(path), name=name)

    def register_zip_repository(self, zip_path: str | Path, *, name: str | None = None) -> RepositoryRecord:
        """Safely extract and register a ZIP repository."""
        return self.repo_manager.register_zip_repository(Path(zip_path), name=name)

    def register_github_repository(self, github_url: str, *, name: str | None = None) -> RepositoryRecord:
        """Clone an HTTPS GitHub repository and register it."""
        return self.repo_manager.register_github_repository(github_url, name=name)

    def list_repositories(self) -> list[RepositoryRecord]:
        """List all registered repositories synced with their live statuses."""
        repos = self.repo_manager.list_repositories()
        synced: list[RepositoryRecord] = []
        for repo in repos:
            synced.append(self.repo_manager.get_repository(repo.id))
        return synced

    def get_repository(self, repository_id: str) -> RepositoryRecord:
        """Retrieve a registered repository by ID."""
        return self.repo_manager.get_repository(repository_id)

    def index_repository(self, repository_id: str, *, force: bool = False) -> IndexJobRecord:
        """Execute Algorithm 1 end-to-end: scan, parse, resolve, persist candidate, index FTS, activate."""
        with self._get_repo_lock(repository_id):
            return self._index_repository_locked(repository_id, force=force)

    def _index_repository_locked(self, repository_id: str, *, force: bool = False) -> IndexJobRecord:
        repo = self.get_repository(repository_id)
        db = self._repo_db(repository_id)
        repo_store = RepositoryStore(db)
        graph_store = GraphStore(db)
        search_store = SearchStore(db)

        job_id = f"job-{uuid.uuid4().hex[:12]}"
        started_at = utc_now()
        with db.connect() as conn:
            conn.execute(
                """
                INSERT INTO index_jobs (id, repository_id, snapshot_id, status, error_message, started_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (job_id, repository_id, None, IndexStatus.INDEXING.value, None, started_at.isoformat()),
            )

        previous_snapshot = graph_store.get_active_snapshot(repository_id)
        if previous_snapshot is None:
            repo_store.update_index_status(repository_id, IndexStatus.INDEXING)
            self._sync_catalog(repository_id)

        try:
            inventory, stored_files = self.repo_manager.scan_and_save_inventory(repository_id)

            # Skip redundant rebuild when repository already has an active READY snapshot and nothing changed
            has_pending = any(f.processable and f.parse_status == ParseStatus.PENDING for f in stored_files)
            stored_paths = {f.path for f in stored_files if f.processable}
            if not force and previous_snapshot is not None and not has_pending:
                with db.connect() as conn:
                    prev_rows = conn.execute(
                        "SELECT file_path FROM graph_nodes WHERE snapshot_id = ? AND node_kind = 'module' AND file_path IS NOT NULL",
                        (previous_snapshot.id,),
                    ).fetchall()
                prev_paths = {row["file_path"] for row in prev_rows}
                if stored_paths == prev_paths and previous_snapshot.commit_sha == inventory.commit_sha:
                    finished_at = utc_now()
                    with db.connect() as conn:
                        conn.execute(
                            """
                            UPDATE index_jobs
                            SET snapshot_id = ?, status = ?, finished_at = ?
                            WHERE id = ?
                            """,
                            (
                                previous_snapshot.id,
                                IndexStatus.READY.value,
                                finished_at.isoformat(),
                                job_id,
                            ),
                        )
                    return IndexJobRecord(
                        id=job_id,
                        repository_id=repository_id,
                        snapshot_id=previous_snapshot.id,
                        status=IndexStatus.READY,
                        started_at=started_at,
                        finished_at=finished_at,
                    )

            parsed_files = self.parser.parse_repository_files(
                Path(repo.root_path),
                inventory.eligible_files,
                repository_id=repository_id,
            )
            hash_by_path = {f.path: f.content_hash for f in inventory.eligible_files}
            for pf in parsed_files:
                file_hash = hash_by_path.get(pf.file_path)
                if file_hash:
                    self.incremental_indexer.save_cached(repository_id, file_hash, pf)
            graph_store.save_parsed_symbols(repository_id, parsed_files)
            resolved = self.resolver.resolve(parsed_files, repository_id=repository_id)

            candidate_snapshot = graph_store.save_snapshot(
                repository_id,
                resolved,
                commit_sha=inventory.commit_sha,
                status=IndexStatus.INDEXING,
                activate=False,
            )
            chunks = self.chunker.build_chunks(
                snapshot_id=candidate_snapshot.id,
                repo_root=Path(repo.root_path),
                parsed_files=parsed_files,
                stored_files=stored_files,
            )
            search_store.replace_snapshot_chunks(candidate_snapshot.id, chunks)
            activated = graph_store.activate_snapshot(
                repository_id,
                candidate_snapshot.id,
                status=IndexStatus.READY,
            )
            self._sync_catalog(repository_id)

            finished_at = utc_now()
            with db.connect() as conn:
                conn.execute(
                    """
                    UPDATE index_jobs
                    SET snapshot_id = ?, status = ?, finished_at = ?
                    WHERE id = ?
                    """,
                    (activated.id, IndexStatus.READY.value, finished_at.isoformat(), job_id),
                )

            return IndexJobRecord(
                id=job_id,
                repository_id=repository_id,
                snapshot_id=activated.id,
                status=IndexStatus.READY,
                started_at=started_at,
                finished_at=finished_at,
            )
        except Exception as exc:
            finished_at = utc_now()
            with db.connect() as conn:
                conn.execute(
                    """
                    UPDATE index_jobs
                    SET status = ?, error_message = ?, finished_at = ?
                    WHERE id = ?
                    """,
                    (IndexStatus.FAILED.value, str(exc), finished_at.isoformat(), job_id),
                )
            if previous_snapshot is None:
                repo_store.update_index_status(repository_id, IndexStatus.FAILED)
                self._sync_catalog(repository_id)
            raise

    def get_index_status(self, repository_id: str) -> IndexStatusResponse:
        """Return active snapshot, job status, and counts for repository_id."""
        repo = self.get_repository(repository_id)
        db = self._repo_db(repository_id)
        repo_store = RepositoryStore(db)
        graph_store = GraphStore(db)

        active_snapshot = graph_store.get_active_snapshot(repository_id)
        files = repo_store.get_file_inventory(repository_id)

        symbol_count = 0
        edge_count = 0
        if active_snapshot is not None:
            with db.connect() as conn:
                sym_row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM graph_nodes WHERE snapshot_id = ? AND node_kind = 'symbol'",
                    (active_snapshot.id,),
                ).fetchone()
                edge_row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM edges WHERE snapshot_id = ?",
                    (active_snapshot.id,),
                ).fetchone()
                symbol_count = int(sym_row["cnt"]) if sym_row else 0
                edge_count = int(edge_row["cnt"]) if edge_row else 0

        latest_job: IndexJobRecord | None = None
        with db.connect() as conn:
            row = conn.execute(
                """
                SELECT id, repository_id, snapshot_id, status, error_message, started_at, finished_at
                FROM index_jobs
                WHERE repository_id = ?
                ORDER BY started_at DESC
                LIMIT 1
                """,
                (repository_id,),
            ).fetchone()
            if row is not None:
                latest_job = IndexJobRecord(
                    id=row["id"],
                    repository_id=row["repository_id"],
                    snapshot_id=row["snapshot_id"],
                    status=IndexStatus(row["status"]),
                    error_message=row["error_message"],
                    started_at=datetime.fromisoformat(row["started_at"]),
                    finished_at=datetime.fromisoformat(row["finished_at"]) if row["finished_at"] else None,
                )

        return IndexStatusResponse(
            repository_id=repository_id,
            index_status=repo.index_status,
            active_snapshot=active_snapshot,
            latest_job=latest_job,
            file_count=len(files),
            symbol_count=symbol_count,
            edge_count=edge_count,
        )

    def get_repository_overview(self, repository_id: str) -> RepositoryOverview:
        """Return architecture summary counts and module list for repository_id."""
        repo = self.get_repository(repository_id)
        db = self._repo_db(repository_id)
        repo_store = RepositoryStore(db)
        graph_store = GraphStore(db)

        files = repo_store.get_file_inventory(repository_id)
        active_snapshot = graph_store.get_active_snapshot(repository_id)
        symbol_counts: Counter[str] = Counter()
        edge_counts: Counter[str] = Counter()
        unresolved_count = 0
        modules: list[str] = []

        if active_snapshot is not None:
            _, _, nx_graph = self._load_active_graph(repository_id, snapshot_id=active_snapshot.id)
            for _nid, attrs in nx_graph.nodes(data=True):
                if attrs.get("node_kind") == "module":
                    modules.append(attrs["qualified_name"])
                elif attrs.get("node_kind") == "symbol" and attrs.get("symbol_type"):
                    symbol_counts[str(attrs["symbol_type"])] += 1
            for _u, _v, _k, data in nx_graph.edges(keys=True, data=True):
                edge_counts[str(data["relationship"])] += 1
                if data.get("resolution") != ResolutionType.RESOLVED.value:
                    unresolved_count += 1

        return RepositoryOverview(
            repository=repo,
            active_snapshot=active_snapshot,
            file_count=len(files),
            python_file_count=sum(1 for f in files if f.language == "python"),
            parse_error_count=sum(1 for f in files if f.parse_status == ParseStatus.FAILED),
            symbol_counts=dict(sorted(symbol_counts.items())),
            edge_counts=dict(sorted(edge_counts.items())),
            unresolved_edge_count=unresolved_count,
            modules=sorted(modules),
        )

    def get_file_tree(self, repository_id: str) -> list[TreeNode]:
        """Build a hierarchical folder/file tree from persisted file inventory."""
        self.get_repository(repository_id)
        files = RepositoryStore(self._repo_db(repository_id)).get_file_inventory(repository_id)

        tree_dict: dict = {}
        for f in files:
            parts = PurePosixPath(f.path).parts
            cursor = tree_dict
            for part in parts[:-1]:
                cursor = cursor.setdefault(part, {})
            cursor[parts[-1]] = f

        def _materialize(mapping: dict, prefix: str) -> list[TreeNode]:
            nodes: list[TreeNode] = []
            dirs = sorted((k, v) for k, v in mapping.items() if isinstance(v, dict))
            leafs = sorted((k, v) for k, v in mapping.items() if not isinstance(v, dict))
            for name, sub in dirs:
                rel = f"{prefix}/{name}" if prefix else name
                nodes.append(
                    TreeNode(
                        name=name,
                        path=rel,
                        kind="directory",
                        children=_materialize(sub, rel),
                    )
                )
            for name, rec in leafs:
                nodes.append(
                    TreeNode(
                        name=name,
                        path=rec.path,
                        kind="file",
                        language=rec.language,
                        size=rec.size,
                        processable=rec.processable,
                        parse_status=rec.parse_status,
                    )
                )
            return nodes

        return _materialize(tree_dict, "")

    def _load_active_graph(
        self,
        repository_id: str,
        *,
        snapshot_id: str | None = None,
    ) -> tuple[RepositoryRecord, SnapshotRecord, nx.MultiDiGraph]:
        repo = self.get_repository(repository_id)
        target_snap_id = snapshot_id or repo.active_snapshot_id

        if target_snap_id:
            cache_key = (repository_id, target_snap_id)
            with self._cache_lock:
                cached = self._graph_cache.get(cache_key)
                if cached is not None:
                    self._cache_hits += 1
                    self._graph_cache.move_to_end(cache_key)
                    return (repo, cached[0], cached[1])

        graph_store = GraphStore(self._repo_db(repository_id))
        snap, nx_graph = graph_store.load_networkx_graph(repository_id, snapshot_id=target_snap_id)

        with self._cache_lock:
            self._cache_misses += 1
            cache_key = (repository_id, snap.id)
            self._graph_cache[cache_key] = (snap, nx_graph)
            self._graph_cache.move_to_end(cache_key)
            while len(self._graph_cache) > self._max_cached_snapshots:
                self._graph_cache.popitem(last=False)

        return (repo, snap, nx_graph)

    def get_cache_stats(self) -> dict[str, float]:
        """Return thread-safe LRU graph cache hit/miss telemetry."""
        with self._cache_lock:
            hits = self._cache_hits
            misses = self._cache_misses
            total = hits + misses
            return {
                "cache_hits": float(hits),
                "cache_misses": float(misses),
                "cache_hit_ratio": round(hits / total, 4) if total > 0 else 0.0,
            }

    def _resolve_symbol_node(self, graph: nx.MultiDiGraph, symbol_id_or_qname: str) -> GraphNode:
        if graph.has_node(symbol_id_or_qname):
            return self.traversal.node_to_model(graph, symbol_id_or_qname)

        exact_qname_matches: list[str] = []
        name_matches: list[str] = []
        for nid, attrs in graph.nodes(data=True):
            if attrs.get("qualified_name") == symbol_id_or_qname:
                exact_qname_matches.append(nid)
            elif attrs.get("name") == symbol_id_or_qname:
                name_matches.append(nid)

        if exact_qname_matches:
            return self.traversal.node_to_model(graph, sorted(exact_qname_matches)[0])
        if len(name_matches) == 1:
            return self.traversal.node_to_model(graph, name_matches[0])

        raise SymbolNotFoundError(
            f"Symbol '{symbol_id_or_qname}' was not found in the active graph snapshot.",
            details={"symbol": symbol_id_or_qname},
        )

    def find_repository_for_symbol(self, symbol_id: str) -> str | None:
        """Find which registered repository contains symbol_id in its active snapshot."""
        for repo in self.list_repositories():
            if repo.active_snapshot_id is None:
                continue
            try:
                _, _, graph = self._load_active_graph(repo.id, snapshot_id=repo.active_snapshot_id)
                if graph.has_node(symbol_id):
                    return repo.id
            except Exception:
                continue
        return None

    def get_architecture_graph(
        self,
        repository_id: str,
        *,
        include_external: bool = False,
        snapshot_id: str | None = None,
    ) -> SerializedGraph:
        """Return module-level IMPORTS graph for the Architecture Graph view."""
        repo, snap, nx_graph = self._load_active_graph(repository_id, snapshot_id=snapshot_id)
        return self.serializer.project_architecture_graph(
            nx_graph,
            include_external=include_external,
            snapshot_id=snap.id,
            index_status=repo.index_status,
        )

    def get_graph_snapshot(
        self,
        repository_id: str,
        *,
        relationship_types: Sequence[RelationshipType] | None = None,
        include_unresolved: bool = True,
        max_nodes: int = 250,
        snapshot_id: str | None = None,
    ) -> SerializedGraph:
        """Return a bounded, relationship-filtered graph snapshot.

        Prioritizes internal (module/symbol) nodes ordered by connectivity within
        the active filter before external nodes so bounded snapshots do not get
        filled with disconnected alphabetically sorted ``ext:*`` nodes.
        """
        repo, snap, nx_graph = self._load_active_graph(repository_id, snapshot_id=snapshot_id)
        allowed_rels = {r.value for r in relationship_types} if relationship_types else None

        if allowed_rels is not None or not include_unresolved:
            degrees: dict[str, int] = {nid: 0 for nid in nx_graph.nodes}
            for u, v, _key, data in nx_graph.edges(keys=True, data=True):
                if allowed_rels is not None and data.get("relationship") not in allowed_rels:
                    continue
                if not include_unresolved and data.get("resolution") != ResolutionType.RESOLVED.value:
                    continue
                degrees[u] += 1
                degrees[v] += 1
        else:
            degrees = {nid: int(nx_graph.degree(nid)) for nid in nx_graph.nodes}

        ranked_ids = sorted(
            nx_graph.nodes,
            key=lambda nid: (
                1 if nx_graph.nodes[nid].get("node_kind") == "external" else 0,
                -degrees.get(nid, 0),
                nid,
            ),
        )
        selected_ids = ranked_ids[:max_nodes]
        return self.serializer.serialize_subgraph(
            nx_graph,
            node_ids=selected_ids,
            relationship_types=relationship_types,
            include_unresolved=include_unresolved,
            snapshot_id=snap.id,
            index_status=repo.index_status,
        )

    def get_symbol_details(
        self,
        repository_id: str,
        symbol_id_or_qname: str,
    ) -> SymbolDetailsResponse:
        """Return symbol metadata, stored decorators/bases, and exact source lines."""
        repo, snap, nx_graph = self._load_active_graph(repository_id)
        node = self._resolve_symbol_node(nx_graph, symbol_id_or_qname)

        source_text: str | None = None
        if node.file_path and node.start_line is not None:
            snippet = self.get_source_snippet(
                repository_id,
                node.file_path,
                start_line=node.start_line,
                end_line=node.end_line or node.start_line,
            )
            source_text = snippet.content

        decorators: list[str] = []
        bases: list[str] = []
        with self._repo_db(repository_id).connect() as conn:
            row = conn.execute(
                "SELECT bases_json, decorators_json FROM symbols WHERE id = ?",
                (node.id,),
            ).fetchone()
            if row is not None:
                bases = json.loads(row["bases_json"] or "[]")
                decorators = json.loads(row["decorators_json"] or "[]")

        return SymbolDetailsResponse(
            repository_id=repository_id,
            snapshot_id=snap.id,
            index_status=repo.index_status,
            symbol=node,
            source=source_text,
            decorators=decorators,
            bases=bases,
        )

    def get_symbol_dependencies(
        self,
        repository_id: str,
        symbol_id_or_qname: str,
        *,
        direction: TraversalDirection = "both",
        relationship_types: Sequence[RelationshipType] = (RelationshipType.CALLS,),
    ) -> SymbolDependenciesResponse:
        """Return direct incoming and outgoing dependencies for a symbol."""
        repo, snap, nx_graph = self._load_active_graph(repository_id)
        node = self._resolve_symbol_node(nx_graph, symbol_id_or_qname)
        incoming, outgoing = self.traversal.get_direct_dependencies(
            nx_graph,
            node.id,
            direction=direction,
            relationship_types=relationship_types,
            include_unresolved=False,
        )

        neighbor_ids = {e.source_id for e in incoming} | {e.target_id for e in outgoing}
        neighbors = [
            self.traversal.node_to_model(nx_graph, nid)
            for nid in sorted(neighbor_ids)
            if nx_graph.has_node(nid)
        ]

        unresolved: list[GraphEdge] = []
        for _u, _v, _k, data in nx_graph.out_edges(node.id, keys=True, data=True):
            if data.get("resolution") != ResolutionType.RESOLVED.value:
                unresolved.append(self.traversal.edge_to_model(data))

        return SymbolDependenciesResponse(
            repository_id=repository_id,
            snapshot_id=snap.id,
            index_status=repo.index_status,
            symbol=node,
            incoming=incoming,
            outgoing=outgoing,
            neighbors=neighbors,
            unresolved_dependencies=unresolved,
        )

    def get_impact_analysis(
        self,
        repository_id: str,
        symbol_id_or_qname: str,
        *,
        max_depth: int = 3,
        direction: TraversalDirection = "both",
        relationship_types: Sequence[RelationshipType] = (RelationshipType.CALLS,),
    ) -> ImpactAnalysisResult:
        """Return Level 1-N impact graph, related tests, and unresolved dependencies."""
        repo, snap, nx_graph = self._load_active_graph(repository_id)
        node = self._resolve_symbol_node(nx_graph, symbol_id_or_qname)
        return self.impact_analyzer.analyze(
            nx_graph,
            node.id,
            max_depth=max_depth,
            relationship_types=relationship_types,
            direction=direction,
            snapshot_id=snap.id,
            index_status=repo.index_status,
        )

    def get_execution_path(
        self,
        repository_id: str,
        start_symbol: str,
        target_symbol: str,
        *,
        max_depth: int = 8,
    ) -> ExecutionPathResult:
        """Find directed CALLS execution paths between two symbols."""
        repo, snap, nx_graph = self._load_active_graph(repository_id)
        start_node = self._resolve_symbol_node(nx_graph, start_symbol)
        target_node = self._resolve_symbol_node(nx_graph, target_symbol)
        paths = self.traversal.find_execution_paths(
            nx_graph,
            start_node.id,
            target_node.id,
            max_depth=max_depth,
        )
        return ExecutionPathResult(
            start_id=start_node.id,
            target_id=target_node.id,
            paths=paths,
            snapshot_id=snap.id,
            index_status=repo.index_status,
        )

    def get_related_tests(self, repository_id: str, symbol_id_or_qname: str) -> list[GraphNode]:
        """Return test symbols linked via TESTS edges to the symbol or its callers."""
        impact = self.get_impact_analysis(
            repository_id,
            symbol_id_or_qname,
            max_depth=2,
            direction="incoming",
        )
        return impact.related_tests

    def search_code(self, request: SearchRequest) -> SearchResponse:
        """Execute Graph RAG retrieval, ranking, evidence packaging, and optional Gemini explanation."""
        repo, snap, nx_graph = self._load_active_graph(request.repository_id)
        db = self._repo_db(request.repository_id)
        search_store = SearchStore(db)
        retriever = CodeRetriever(search_store, db)
        builder = ContextBuilder(retriever, self.ranker, self.impact_analyzer, db)

        candidates = retriever.retrieve(
            request.query,
            snapshot_id=snap.id,
            graph=nx_graph,
            limit=max(request.limit, 12),
        )
        ranked = self.ranker.rank(
            candidates,
            graph=nx_graph,
            query=request.query,
            limit=request.limit,
        )
        budget = request.token_budget or self.settings.context_token_budget
        evidence_pack = builder.build_context(
            request.query,
            snapshot_id=snap.id,
            graph=nx_graph,
            index_status=repo.index_status,
            token_budget=budget,
            max_depth=request.max_depth,
            precomputed_ranked=ranked,
        )
        explanation = self.gemini.explain(evidence_pack) if request.include_explanation else None
        return SearchResponse(
            repository_id=request.repository_id,
            snapshot_id=snap.id,
            index_status=repo.index_status,
            results=ranked,
            evidence_pack=evidence_pack,
            explanation=explanation,
        )

    def get_source_snippet(
        self,
        repository_id: str,
        file_path: str,
        *,
        start_line: int = 1,
        end_line: int | None = None,
    ) -> SourceSnippetResponse:
        """Safely read read-only source lines from a repository file without path traversal or secret exposure."""
        if self._is_sensitive_filename(file_path):
            raise PathTraversalError(
                f"Access to sensitive file '{file_path}' is blocked by RepoMind security policy.",
                details={"repository_id": repository_id, "file_path": file_path},
            )
        repo = self.get_repository(repository_id)
        root_resolved = Path(repo.root_path).resolve()
        candidate = (root_resolved / Path(file_path)).resolve()
        if not candidate.is_relative_to(root_resolved) or not candidate.is_file():
            raise PathTraversalError(
                f"Requested file path '{file_path}' is invalid or outside the repository.",
                details={"repository_id": repository_id, "file_path": file_path},
            )

        lines = candidate.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        total = len(lines)
        start = max(1, start_line)
        end = min(total, end_line) if end_line is not None else total
        snippet = "\n".join(lines[start - 1 : end]) if total > 0 and start <= end else ""
        return SourceSnippetResponse(
            repository_id=repository_id,
            snapshot_id=repo.active_snapshot_id,
            file_path=file_path.replace("\\", "/"),
            start_line=start,
            end_line=max(start, end),
            total_lines=total,
            content=snippet,
        )

    def get_change_history(self, repository_id: str, *, limit: int = 50) -> list[ChangeEventRecord]:
        """Return recorded filesystem/Git change events for a repository."""
        self.get_repository(repository_id)
        with self._repo_db(repository_id).connect() as conn:
            rows = conn.execute(
                """
                SELECT id, repository_id, snapshot_id, change_type, file_path, summary, detected_at
                FROM change_events
                WHERE repository_id = ?
                ORDER BY detected_at DESC
                LIMIT ?
                """,
                (repository_id, limit),
            ).fetchall()
        return [
            ChangeEventRecord(
                id=row["id"],
                repository_id=row["repository_id"],
                snapshot_id=row["snapshot_id"],
                change_type=row["change_type"],
                file_path=row["file_path"],
                summary=row["summary"],
                detected_at=datetime.fromisoformat(row["detected_at"]),
            )
            for row in rows
        ]

    def list_evaluation_runs(self, repository_id: str | None = None) -> list[EvaluationRunRecord]:
        """List stored evaluation runs across one or all registered repositories."""
        repo_ids = [repository_id] if repository_id else [r.id for r in self.list_repositories()]
        runs: list[EvaluationRunRecord] = []
        for rid in repo_ids:
            self.get_repository(rid)
            with self._repo_db(rid).connect() as conn:
                rows = conn.execute(
                    """
                    SELECT id, repository_id, snapshot_id, metrics_payload, created_at
                    FROM evaluation_runs
                    WHERE repository_id = ?
                    ORDER BY created_at DESC
                    """,
                    (rid,),
                ).fetchall()
                for row in rows:
                    runs.append(
                        EvaluationRunRecord(
                            id=row["id"],
                            repository_id=row["repository_id"],
                            snapshot_id=row["snapshot_id"],
                            metrics=json.loads(row["metrics_payload"]),
                            created_at=datetime.fromisoformat(row["created_at"]),
                        )
                    )
        runs.sort(key=lambda r: r.created_at, reverse=True)
        return runs

    def sync_repository_changes(self, repository_id: str, *, force: bool = False) -> SyncResult:
        """Incrementally detect, classify, and atomically synchronize repository changes."""
        with self._get_repo_lock(repository_id):
            return self.synchronizer.synchronize(repository_id, force=force)

    def get_change_context(
        self,
        repository_id: str,
        *,
        changed_paths: Sequence[str] | None = None,
        base_ref: str | None = None,
    ) -> ChangeContextResponse:
        """Return changed files, affected symbols, impacted callers, and related tests."""
        repo, snap, nx_graph = self._load_active_graph(repository_id)
        git_changes = self.git_diff.get_changed_files(Path(repo.root_path), base_ref=base_ref)

        target_paths = {p.replace("\\", "/") for p in (changed_paths or [])}
        if not target_paths:
            target_paths = {c.path for c in git_changes}

        recent_events = self.get_change_history(repository_id, limit=25)
        if not target_paths and recent_events:
            latest_snap = recent_events[0].snapshot_id
            target_paths = {
                ev.file_path for ev in recent_events if ev.snapshot_id == latest_snap
            }

        changed_symbols: dict[str, GraphNode] = {}
        affected_symbols: dict[str, GraphNode] = {}
        related_tests: dict[str, GraphNode] = {}

        for nid, attrs in nx_graph.nodes(data=True):
            if attrs.get("node_kind") != "symbol":
                continue
            fpath = attrs.get("file_path")
            if fpath not in target_paths:
                continue

            # If line hunks are available for modified files, filter to overlapping symbols when possible
            matching_git = next((c for c in git_changes if c.path == fpath), None)
            if matching_git and matching_git.changed_lines and attrs.get("start_line"):
                s_line = int(attrs["start_line"])
                e_line = int(attrs.get("end_line") or s_line)
                overlaps = any(
                    not (e_line < h_start or s_line > h_end)
                    for h_start, h_end in matching_git.changed_lines
                )
                if not overlaps:
                    continue

            changed_symbols[nid] = self.traversal.node_to_model(nx_graph, nid)

        for sym_id in changed_symbols:
            impact = self.impact_analyzer.analyze(
                nx_graph,
                sym_id,
                max_depth=2,
                direction="incoming",
                snapshot_id=snap.id,
                index_status=repo.index_status,
            )
            for nodes in impact.levels.values():
                for node in nodes:
                    if node.id not in changed_symbols:
                        affected_symbols[node.id] = node
            for test_node in impact.related_tests:
                related_tests[test_node.id] = test_node

        return ChangeContextResponse(
            repository_id=repository_id,
            snapshot_id=snap.id,
            index_status=repo.index_status,
            git_changes=git_changes,
            changed_symbols=sorted(changed_symbols.values(), key=lambda n: (n.file_path or "", n.start_line or 0)),
            affected_symbols=sorted(affected_symbols.values(), key=lambda n: (n.qualified_name, n.id)),
            related_tests=sorted(related_tests.values(), key=lambda n: (n.qualified_name, n.id)),
            recent_events=recent_events,
        )

    def list_repository_symbols(
        self,
        repository_id: str,
        *,
        query: str | None = None,
        symbol_type: SymbolType | None = None,
        limit: int = 500,
    ) -> list[SymbolSummaryItem]:
        """List all indexed symbols for a repository with caller/callee degree counts."""
        _repo, _snap, nx_graph = self._load_active_graph(repository_id)
        q_lower = query.strip().lower() if query else None
        items: list[SymbolSummaryItem] = []

        for nid, attrs in nx_graph.nodes(data=True):
            if attrs.get("node_kind") != "symbol":
                continue
            raw_type = attrs.get("symbol_type")
            if not raw_type:
                continue
            sym_type = SymbolType(raw_type)
            if symbol_type is not None and sym_type != symbol_type:
                continue

            qname = attrs.get("qualified_name", "")
            name = attrs.get("name", "")
            file_path = attrs.get("file_path") or ""
            if q_lower and (
                q_lower not in qname.lower()
                and q_lower not in name.lower()
                and q_lower not in file_path.lower()
            ):
                continue

            caller_count = sum(
                1
                for _u, _v, _k, d in nx_graph.in_edges(nid, keys=True, data=True)
                if d.get("relationship") == RelationshipType.CALLS.value
                and d.get("resolution") == ResolutionType.RESOLVED.value
            )
            callee_count = sum(
                1
                for _u, _v, _k, d in nx_graph.out_edges(nid, keys=True, data=True)
                if d.get("relationship") == RelationshipType.CALLS.value
                and d.get("resolution") == ResolutionType.RESOLVED.value
            )

            items.append(
                SymbolSummaryItem(
                    id=nid,
                    qualified_name=qname,
                    name=name,
                    symbol_type=sym_type,
                    file_path=file_path,
                    start_line=int(attrs.get("start_line") or 1),
                    end_line=int(attrs.get("end_line") or 1),
                    signature=attrs.get("signature"),
                    parent_class=attrs.get("parent_class"),
                    is_test=bool(attrs.get("is_test", False)),
                    caller_count=caller_count,
                    callee_count=callee_count,
                )
            )

        items.sort(key=lambda s: (-(s.caller_count + s.callee_count), s.file_path, s.start_line))
        return items[:limit]

    def get_repository_suggestions(self, repository_id: str) -> list[SuggestionItem]:
        """Generate smart, repository-specific suggestions and starter queries from the graph."""
        symbols = self.list_repository_symbols(repository_id, limit=250)
        if not symbols:
            return []

        suggestions: list[SuggestionItem] = []
        prod_symbols = [
            s
            for s in symbols
            if not s.is_test
            and s.symbol_type != SymbolType.CLASS
            and "/tests/" not in f"/{s.file_path}"
            and not s.file_path.startswith("tests/")
        ]
        public_prod = [s for s in prod_symbols if not s.name.startswith("_")] or prod_symbols
        classes = [
            s
            for s in symbols
            if s.symbol_type == SymbolType.CLASS
            and "/tests/" not in f"/{s.file_path}"
            and not s.file_path.startswith("tests/")
        ]

        seen_targets: set[str] = set()
        seen_names: set[str] = set()

        # Most-called core functions (high blast radius / impact)
        most_called = sorted(public_prod, key=lambda s: (-s.caller_count, s.qualified_name))
        for sym in most_called:
            if len([s for s in suggestions if s.category == "impact"]) >= 3:
                break
            if sym.caller_count > 0 and sym.name not in seen_names:
                seen_targets.add(sym.id)
                seen_names.add(sym.name)
                suggestions.append(
                    SuggestionItem(
                        title=f"Impact of {sym.name} ({sym.caller_count} callers)",
                        query=f"Where is {sym.qualified_name} called and what depends on it?",
                        category="impact",
                        target_symbol=sym.id,
                    )
                )

        # Orchestrator / high-callee entrypoints
        orchestrators = sorted(public_prod, key=lambda s: (-s.callee_count, s.qualified_name))
        for sym in orchestrators:
            if len([s for s in suggestions if s.category == "dependency"]) >= 3:
                break
            if sym.callee_count > 0 and sym.id not in seen_targets and sym.name not in seen_names:
                seen_targets.add(sym.id)
                seen_names.add(sym.name)
                suggestions.append(
                    SuggestionItem(
                        title=f"Trace {sym.name} ({sym.callee_count} callees)",
                        query=f"How does {sym.qualified_name} work and what functions does it call?",
                        category="dependency",
                        target_symbol=sym.id,
                    )
                )

        # Top distinct classes
        for cls in classes:
            if len([s for s in suggestions if s.category == "architecture"]) >= 2:
                break
            if cls.id not in seen_targets and cls.name not in seen_names:
                seen_targets.add(cls.id)
                seen_names.add(cls.name)
                suggestions.append(
                    SuggestionItem(
                        title=f"Inspect class {cls.name}",
                        query=f"Explain the responsibilities and dependencies of {cls.qualified_name}",
                        category="architecture",
                        target_symbol=cls.id,
                    )
                )

        # Fallback if no call edges exist yet (e.g., standalone scripts)
        if not suggestions:
            for sym in prod_symbols[:4]:
                suggestions.append(
                    SuggestionItem(
                        title=f"Inspect {sym.name}",
                        query=f"Where is {sym.qualified_name} implemented?",
                        category="dependency",
                        target_symbol=sym.id,
                    )
                )

        return suggestions[:8]

    def get_module_details(
        self,
        repository_id: str,
        module_id_or_qname: str,
    ) -> ModuleDetailsResponse:
        """Return symbols defined inside a module and its connected modules/functions."""
        repo, snap, nx_graph = self._load_active_graph(repository_id)
        mod_node = self._resolve_symbol_node(nx_graph, module_id_or_qname)

        all_symbols = self.list_repository_symbols(repository_id, limit=1000)
        mod_symbols = [
            s for s in all_symbols if mod_node.file_path and s.file_path == mod_node.file_path
        ]
        mod_symbol_ids = {s.id for s in mod_symbols}

        # Module-level IMPORTS connections
        arch = self.serializer.project_architecture_graph(
            nx_graph,
            include_external=False,
            snapshot_id=snap.id,
            index_status=repo.index_status,
        )
        arch_nodes = {n.id: n for n in arch.nodes}
        imported_by = [
            arch_nodes[e.source_id]
            for e in arch.edges
            if e.target_id == mod_node.id and e.source_id in arch_nodes
        ]
        imports_modules = [
            arch_nodes[e.target_id]
            for e in arch.edges
            if e.source_id == mod_node.id and e.target_id in arch_nodes
        ]

        # Cross-module CALLS edges touching any symbol inside this module
        incoming_callers: dict[str, GraphNode] = {}
        outgoing_callees: dict[str, GraphNode] = {}
        for sid in mod_symbol_ids:
            if not nx_graph.has_node(sid):
                continue
            for u, _v, _k, d in nx_graph.in_edges(sid, keys=True, data=True):
                if (
                    d.get("relationship") == RelationshipType.CALLS.value
                    and d.get("resolution") == ResolutionType.RESOLVED.value
                    and u not in mod_symbol_ids
                ):
                    incoming_callers[u] = self.traversal.node_to_model(nx_graph, u)
            for _u, v, _k, d in nx_graph.out_edges(sid, keys=True, data=True):
                if (
                    d.get("relationship") == RelationshipType.CALLS.value
                    and d.get("resolution") == ResolutionType.RESOLVED.value
                    and v not in mod_symbol_ids
                ):
                    outgoing_callees[v] = self.traversal.node_to_model(nx_graph, v)

        return ModuleDetailsResponse(
            repository_id=repository_id,
            snapshot_id=snap.id,
            index_status=repo.index_status,
            module=mod_node,
            symbols=mod_symbols,
            imported_by=sorted(imported_by, key=lambda n: n.qualified_name),
            imports_modules=sorted(imports_modules, key=lambda n: n.qualified_name),
            incoming_callers=sorted(incoming_callers.values(), key=lambda n: n.qualified_name),
            outgoing_callees=sorted(outgoing_callees.values(), key=lambda n: n.qualified_name),
        )

    def _load_decorators_map(self, repository_id: str) -> dict[str, list[str]]:
        with self._repo_db(repository_id).connect() as conn:
            rows = conn.execute(
                """
                SELECT s.id, s.decorators_json
                FROM symbols s
                JOIN files f ON s.file_id = f.id
                WHERE f.repository_id = ?
                """,
                (repository_id,),
            ).fetchall()
        return {row["id"]: json.loads(row["decorators_json"] or "[]") for row in rows}

    def get_circular_dependencies(self, repository_id: str) -> list[CircularDependencyItem]:
        """Detect module import, package dependency, and class inheritance cycles."""
        _repo, _snap, nx_graph = self._load_active_graph(repository_id)
        cycles, _ = ArchitectureIntelligenceAnalyzer().analyze(nx_graph)
        return cycles

    def get_repo_audit(self, repository_id: str) -> RepoHealthAudit:
        """Compute deterministic dead-code, test-gap, unresolved, and metric health audit."""
        repo, snap, nx_graph = self._load_active_graph(repository_id)
        overview = self.get_repository_overview(repository_id)
        decorators = self._load_decorators_map(repository_id)
        eval_runs = self.list_evaluation_runs(repository_id)
        return RepoHealthAuditEngine().audit(
            repository_id=repository_id,
            snapshot_id=snap.id,
            repo_root=Path(repo.root_path),
            nx_graph=nx_graph,
            overview=overview,
            decorators_by_symbol_id=decorators,
            latest_eval=eval_runs[0] if eval_runs else None,
        )

    def ask_assistant(self, request: AssistantRequest) -> AssistantResponse:
        """Answer repository improvement, cleanup, or metric questions with evidence."""
        repo, snap, nx_graph = self._load_active_graph(request.repository_id)
        db = self._repo_db(request.repository_id)
        search_store = SearchStore(db)
        retriever = CodeRetriever(search_store, db)
        builder = ContextBuilder(retriever, self.ranker, self.impact_analyzer, db)
        assistant = RepoAssistant(self.settings, builder, self.gemini)

        overview = self.get_repository_overview(request.repository_id)
        decorators = self._load_decorators_map(request.repository_id)
        eval_runs = self.list_evaluation_runs(request.repository_id)
        file_paths = [f.path for f in RepositoryStore(db).get_file_inventory(request.repository_id)]

        return assistant.ask(
            request,
            repo_name=repo.name,
            repo_root=Path(repo.root_path),
            snapshot_id=snap.id,
            index_status=repo.index_status,
            nx_graph=nx_graph,
            overview=overview,
            decorators_by_symbol_id=decorators,
            latest_eval=eval_runs[0] if eval_runs else None,
            file_paths=file_paths,
        )

    def list_snapshots(self, repository_id: str) -> list[SnapshotRecord]:
        """List all persisted snapshots for a repository (newest first)."""
        self.get_repository(repository_id)
        snaps = GraphStore(self._repo_db(repository_id)).list_snapshots(repository_id)
        return list(reversed(snaps))

    def compare_snapshots(
        self,
        repository_id: str,
        from_snapshot_id: str,
        to_snapshot_id: str,
    ) -> SnapshotDiffSummary:
        """Compute structural node and edge differences between two persisted snapshots."""
        self.get_repository(repository_id)
        store = GraphStore(self._repo_db(repository_id))
        from_snap, from_graph = store.load_resolved_graph(repository_id, snapshot_id=from_snapshot_id)
        to_snap, to_graph = store.load_resolved_graph(repository_id, snapshot_id=to_snapshot_id)

        from_nodes = {n.id: n for n in from_graph.nodes}
        to_nodes = {n.id: n for n in to_graph.nodes}
        added_nodes = sorted((n for nid, n in to_nodes.items() if nid not in from_nodes), key=lambda n: n.qualified_name)
        removed_nodes = sorted((n for nid, n in from_nodes.items() if nid not in to_nodes), key=lambda n: n.qualified_name)
        modified_nodes: list[GraphNode] = []
        for nid in sorted(set(from_nodes.keys()) & set(to_nodes.keys())):
            a, b = from_nodes[nid], to_nodes[nid]
            if (a.qualified_name, a.signature, a.start_line, a.end_line, a.file_path) != (
                b.qualified_name,
                b.signature,
                b.start_line,
                b.end_line,
                b.file_path,
            ):
                modified_nodes.append(b)

        def _edge_sig(e: GraphEdge) -> tuple[str, str, str, str]:
            return (e.source_id, e.target_id, e.relationship.value, e.resolution.value)

        from_edge_map = {_edge_sig(e): e for e in from_graph.edges}
        to_edge_map = {_edge_sig(e): e for e in to_graph.edges}
        added_edges = [e for sig, e in to_edge_map.items() if sig not in from_edge_map]
        removed_edges = [e for sig, e in from_edge_map.items() if sig not in to_edge_map]

        return SnapshotDiffSummary(
            repository_id=repository_id,
            from_snapshot=from_snap,
            to_snapshot=to_snap,
            added_nodes=added_nodes[:200],
            removed_nodes=removed_nodes[:200],
            modified_nodes=modified_nodes[:200],
            added_edges=added_edges[:300],
            removed_edges=removed_edges[:300],
            from_node_count=len(from_graph.nodes),
            to_node_count=len(to_graph.nodes),
            from_edge_count=len(from_graph.edges),
            to_edge_count=len(to_graph.edges),
        )

    def get_activity_events(self, repository_id: str, *, limit: int = 30) -> list[ActivityEventItem]:
        """Aggregate real chronological events strictly from persisted SQLite tables."""
        repo = self.get_repository(repository_id)
        db = self._repo_db(repository_id)
        events: list[ActivityEventItem] = [
            ActivityEventItem(
                id=f"import-{repo.id}",
                event_type="import",
                title=f"Repository imported: {repo.name}",
                description=f"Registered from {repo.root_path}",
                status="healthy",
                timestamp=repo.created_at,
                target_view="overview",
            )
        ]

        with db.connect() as conn:
            snap_rows = conn.execute(
                """
                SELECT id, commit_sha, graph_version, status, created_at
                FROM snapshots
                WHERE repository_id = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (repository_id, limit),
            ).fetchall()
            for r in snap_rows:
                sha_note = f" (commit {r['commit_sha'][:7]})" if r["commit_sha"] else ""
                st = r["status"]
                events.append(
                    ActivityEventItem(
                        id=f"snap-{r['id']}",
                        event_type="snapshot",
                        title=f"Snapshot v{r['graph_version']} created",
                        description=f"Snapshot {r['id']}{sha_note} — status {st}",
                        status="healthy" if st == "READY" else "failed" if st == "FAILED" else "running" if st == "INDEXING" else "warning",
                        timestamp=datetime.fromisoformat(r["created_at"]),
                        target_view="architecture",
                        snapshot_id=r["id"],
                    )
                )

            job_rows = conn.execute(
                """
                SELECT id, snapshot_id, status, error_message, started_at, finished_at
                FROM index_jobs
                WHERE repository_id = ?
                ORDER BY started_at DESC
                LIMIT ?
                """,
                (repository_id, limit),
            ).fetchall()
            for r in job_rows:
                st = r["status"]
                ts = r["finished_at"] or r["started_at"]
                desc = r["error_message"] if r["error_message"] else f"Indexing job {r['id']} ({st})"
                events.append(
                    ActivityEventItem(
                        id=f"job-{r['id']}",
                        event_type="index_job",
                        title=f"Analysis {st.lower()}",
                        description=desc,
                        status="healthy" if st == "READY" else "failed" if st == "FAILED" else "running" if st == "INDEXING" else "warning",
                        timestamp=datetime.fromisoformat(ts),
                        target_view="overview",
                        snapshot_id=r["snapshot_id"],
                    )
                )

            chg_rows = conn.execute(
                """
                SELECT id, snapshot_id, change_type, file_path, summary, detected_at
                FROM change_events
                WHERE repository_id = ?
                ORDER BY detected_at DESC
                LIMIT ?
                """,
                (repository_id, limit),
            ).fetchall()
            for r in chg_rows:
                events.append(
                    ActivityEventItem(
                        id=f"chg-{r['id']}",
                        event_type="change",
                        title=f"File {r['change_type'].lower()}: {r['file_path']}",
                        description=r["summary"] or "Detected modification",
                        status="warning" if r["change_type"] == "DELETED" else "info",
                        timestamp=datetime.fromisoformat(r["detected_at"]),
                        target_view="changes",
                        snapshot_id=r["snapshot_id"],
                        file_path=r["file_path"],
                    )
                )

            eval_rows = conn.execute(
                """
                SELECT id, snapshot_id, created_at
                FROM evaluation_runs
                WHERE repository_id = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (repository_id, limit),
            ).fetchall()
            for r in eval_rows:
                events.append(
                    ActivityEventItem(
                        id=f"eval-{r['id']}",
                        event_type="evaluation",
                        title=f"RAG evaluation executed ({r['id']})",
                        description=f"Evaluated against snapshot {r['snapshot_id'] or 'unknown'}",
                        status="healthy",
                        timestamp=datetime.fromisoformat(r["created_at"]),
                        target_view="evaluation",
                        snapshot_id=r["snapshot_id"],
                    )
                )

        events.sort(key=lambda e: e.timestamp, reverse=True)
        return events[:limit]

    @staticmethod
    def _is_sensitive_filename(relative_path: str) -> bool:
        lower = relative_path.lower().replace("\\", "/")
        name = PurePosixPath(lower).name
        if name == ".env" or name.startswith(".env."):
            return True
        if name.endswith((".pem", ".key", ".p12", ".pfx", ".jks", ".kdbx")):
            return True
        if name in {"id_rsa", "id_ed25519", "id_ecdsa", "credentials.json", "secrets.yaml", "secrets.yml"}:
            return True
        return False

    def text_search_repository(
        self,
        repository_id: str,
        query: str,
        *,
        language: str | None = None,
        directory: str | None = None,
        extension: str | None = None,
        limit: int = 80,
    ) -> TextSearchResponse:
        """Exact case-insensitive substring search across safe, non-binary repository files."""
        repo = self.get_repository(repository_id)
        needle = query.strip()
        if not needle:
            return TextSearchResponse(
                repository_id=repository_id,
                snapshot_id=repo.active_snapshot_id,
                query=query,
                total_matches=0,
                truncated=False,
                matches=[],
            )

        needle_lower = needle.lower()
        dir_prefix = (directory or "").strip().replace("\\", "/").strip("/")
        ext_filter = (extension or "").strip().lower()
        if ext_filter and not ext_filter.startswith("."):
            ext_filter = f".{ext_filter}"
        lang_filter = (language or "").strip().lower()

        db = self._repo_db(repository_id)
        files = RepositoryStore(db).get_file_inventory(repository_id)
        root_resolved = Path(repo.root_path).resolve()

        # Optional line-range map to annotate matching lines with containing symbol
        symbol_spans_by_file: dict[str, list[tuple[int, int, str, str]]] = {}
        if repo.active_snapshot_id:
            with db.connect() as conn:
                sym_rows = conn.execute(
                    """
                    SELECT id, qualified_name, file_path, start_line, end_line
                    FROM graph_nodes
                    WHERE snapshot_id = ? AND node_kind = 'symbol' AND file_path IS NOT NULL
                    ORDER BY (COALESCE(end_line, start_line) - start_line) ASC
                    """,
                    (repo.active_snapshot_id,),
                ).fetchall()
                for row in sym_rows:
                    fp = row["file_path"]
                    s_ln = int(row["start_line"] or 1)
                    e_ln = int(row["end_line"] or s_ln)
                    symbol_spans_by_file.setdefault(fp, []).append(
                        (s_ln, e_ln, row["id"], row["qualified_name"])
                    )

        matches: list[TextSearchMatch] = []
        truncated = False
        max_file_bytes = 1_048_576  # 1 MiB safety cap per file

        for rec in files:
            rel_path = rec.path.replace("\\", "/")
            if self._is_sensitive_filename(rel_path):
                continue
            if lang_filter and rec.language.lower() != lang_filter:
                continue
            if dir_prefix and not (rel_path == dir_prefix or rel_path.startswith(f"{dir_prefix}/")):
                continue
            if ext_filter and not rel_path.lower().endswith(ext_filter):
                continue
            if rec.size > max_file_bytes:
                continue

            candidate = (root_resolved / Path(rel_path)).resolve()
            if not candidate.is_relative_to(root_resolved) or not candidate.is_file():
                continue

            try:
                raw = candidate.read_bytes()
            except OSError:
                continue
            if b"\x00" in raw[:4096]:
                continue

            text = raw.decode("utf-8-sig", errors="replace")
            if needle_lower not in text.lower():
                continue

            spans = symbol_spans_by_file.get(rel_path, [])
            for line_no, line in enumerate(text.splitlines(), start=1):
                col = line.lower().find(needle_lower)
                if col == -1:
                    continue
                sym_id: str | None = None
                sym_name: str | None = None
                for s_ln, e_ln, sid, sname in spans:
                    if s_ln <= line_no <= e_ln:
                        sym_id = sid
                        sym_name = sname
                        break
                matches.append(
                    TextSearchMatch(
                        file_path=rel_path,
                        language=rec.language,
                        line_number=line_no,
                        line_text=line[:320],
                        match_start=col,
                        match_end=col + len(needle),
                        symbol_id=sym_id,
                        symbol_name=sym_name,
                    )
                )
                if len(matches) >= limit:
                    truncated = True
                    break
            if truncated:
                break

        return TextSearchResponse(
            repository_id=repository_id,
            snapshot_id=repo.active_snapshot_id,
            query=needle,
            total_matches=len(matches),
            truncated=truncated,
            matches=matches,
        )

    def get_snapshot_source_diff(
        self,
        repository_id: str,
        from_snapshot_id: str,
        to_snapshot_id: str,
        file_path: str,
        *,
        symbol_id: str | None = None,
    ) -> SnapshotSourceDiffResponse:
        """Compute a read-only diff of persisted code_chunks between two snapshots."""
        self.get_repository(repository_id)
        norm_path = file_path.replace("\\", "/")
        db = self._repo_db(repository_id)
        store = GraphStore(db)
        from_snap, _ = store.load_resolved_graph(repository_id, snapshot_id=from_snapshot_id)
        to_snap, _ = store.load_resolved_graph(repository_id, snapshot_id=to_snapshot_id)

        def _load_chunks(snap_id: str) -> dict[str, tuple[str, str, int]]:
            with db.connect() as conn:
                if symbol_id:
                    rows = conn.execute(
                        """
                        SELECT symbol_id, qualified_name, start_line, content
                        FROM code_chunks
                        WHERE snapshot_id = ? AND symbol_id = ?
                        ORDER BY start_line ASC
                        """,
                        (snap_id, symbol_id),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT symbol_id, qualified_name, start_line, content
                        FROM code_chunks
                        WHERE snapshot_id = ? AND file_path = ?
                        ORDER BY start_line ASC
                        """,
                        (snap_id, norm_path),
                    ).fetchall()
            out: dict[str, tuple[str, str, int]] = {}
            for r in rows:
                key = r["symbol_id"] or f"{r['qualified_name']}:{r['start_line']}"
                out[key] = (r["qualified_name"], r["content"] or "", int(r["start_line"] or 1))
            return out

        base_chunks = _load_chunks(from_snapshot_id)
        tgt_chunks = _load_chunks(to_snapshot_id)

        def _join_chunks(chunks: dict[str, tuple[str, str, int]]) -> str:
            ordered = sorted(chunks.values(), key=lambda item: (item[2], item[0]))
            return "\n\n".join(item[1] for item in ordered)

        baseline_source = _join_chunks(base_chunks)
        target_source = _join_chunks(tgt_chunks)

        changed_symbols: list[str] = []
        for key in sorted(set(base_chunks.keys()) | set(tgt_chunks.keys())):
            b_item = base_chunks.get(key)
            t_item = tgt_chunks.get(key)
            if b_item is None and t_item is not None:
                changed_symbols.append(f"+ {t_item[0]}")
            elif t_item is None and b_item is not None:
                changed_symbols.append(f"- {b_item[0]}")
            elif b_item is not None and t_item is not None and b_item[1] != t_item[1]:
                changed_symbols.append(f"~ {t_item[0]}")

        diff_lines = list(
            difflib.unified_diff(
                baseline_source.splitlines(),
                target_source.splitlines(),
                fromfile=f"{norm_path} ({from_snap.id[:12]} v{from_snap.graph_version})",
                tofile=f"{norm_path} ({to_snap.id[:12]} v{to_snap.graph_version})",
                lineterm="",
            )
        )
        added_lines = sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++"))
        removed_lines = sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---"))

        symbol_name: str | None = None
        if symbol_id:
            if symbol_id in tgt_chunks:
                symbol_name = tgt_chunks[symbol_id][0]
            elif symbol_id in base_chunks:
                symbol_name = base_chunks[symbol_id][0]

        return SnapshotSourceDiffResponse(
            repository_id=repository_id,
            from_snapshot=from_snap,
            to_snapshot=to_snap,
            file_path=norm_path,
            symbol_id=symbol_id,
            symbol_name=symbol_name,
            baseline_available=bool(base_chunks),
            target_available=bool(tgt_chunks),
            baseline_source=baseline_source,
            target_source=target_source,
            unified_diff="\n".join(diff_lines),
            added_lines=added_lines,
            removed_lines=removed_lines,
            changed_symbols=changed_symbols,
        )

    # === PHASE 5: CONVERSATION PERSISTENCE & ADVANCED GRAPH RAG CHAT ===

    def _conv_store(self, repository_id: str) -> ConversationStore:
        self.get_repository(repository_id)
        return ConversationStore(self._repo_db(repository_id))

    def create_conversation(
        self,
        repository_id: str,
        *,
        title: str = "New conversation",
    ) -> AssistantConversationRecord:
        repo = self.get_repository(repository_id)
        return self._conv_store(repository_id).create_conversation(
            repository_id,
            title=title,
            snapshot_id=repo.active_snapshot_id,
        )

    def list_conversations(
        self,
        repository_id: str,
        *,
        query: str | None = None,
        limit: int = 50,
    ) -> list[AssistantConversationRecord]:
        return self._conv_store(repository_id).list_conversations(
            repository_id,
            query=query,
            limit=limit,
        )

    def get_conversation_detail(
        self,
        repository_id: str,
        conversation_id: str,
    ) -> tuple[AssistantConversationRecord, list[AssistantMessageRecord]] | None:
        store = self._conv_store(repository_id)
        conv = store.get_conversation(repository_id, conversation_id)
        if conv is None:
            return None
        return conv, store.list_messages(repository_id, conversation_id)

    def rename_conversation(
        self,
        repository_id: str,
        conversation_id: str,
        title: str,
    ) -> AssistantConversationRecord | None:
        return self._conv_store(repository_id).rename_conversation(
            repository_id,
            conversation_id,
            title,
        )

    def delete_conversation(self, repository_id: str, conversation_id: str) -> bool:
        return self._conv_store(repository_id).delete_conversation(
            repository_id,
            conversation_id,
        )

    def _assemble_phase5_retrieval(
        self,
        repository_id: str,
        question: str,
        *,
        workflow: str | None = None,
        context: WorkspaceContext | None = None,
        token_budget: int = 4_000,
    ) -> dict[str, object]:
        t0 = time.perf_counter()
        repo, snap, nx_graph = self._load_active_graph(repository_id)
        db = self._repo_db(repository_id)
        classified = classify_query(question, workflow_override=workflow)

        search_query = question
        if context:
            hints = [h for h in (context.symbol_name, context.file_path, context.edge_summary) if h]
            if hints:
                search_query = f"{' '.join(hints)} {question}"

        search_store = SearchStore(db)
        retriever = CodeRetriever(search_store, db)
        builder = ContextBuilder(retriever, self.ranker, self.impact_analyzer, db)
        candidates = retriever.retrieve(search_query, snapshot_id=snap.id, graph=nx_graph, limit=14)
        ranked = self.ranker.rank(candidates, graph=nx_graph, query=search_query, limit=10)
        evidence_pack = builder.build_context(
            search_query,
            snapshot_id=snap.id,
            graph=nx_graph,
            index_status=repo.index_status,
            token_budget=token_budget,
            max_depth=2,
            precomputed_ranked=ranked,
        )

        file_records = RepositoryStore(db).get_file_inventory(repository_id)
        indexed_paths = {f.path.replace("\\", "/") for f in file_records}

        raw_citations: list[ValidatedCitation] = []
        if context and context.file_path:
            raw_citations.append(
                ValidatedCitation(
                    file_path=context.file_path,
                    start_line=context.start_line or 1,
                    end_line=context.end_line or context.start_line or 1,
                    symbol_id=context.symbol_id,
                    symbol_name=context.symbol_name,
                    evidence_type="SYMBOL" if context.symbol_id else "SOURCE",
                    retrieval_source="workspace",
                    snapshot_id=snap.id,
                )
            )
        for root in evidence_pack.root_symbols:
            if root.file_path:
                raw_citations.append(
                    ValidatedCitation(
                        file_path=root.file_path,
                        start_line=root.start_line or 1,
                        end_line=root.end_line or root.start_line or 1,
                        symbol_id=root.symbol_id,
                        symbol_name=root.qualified_name,
                        evidence_type="SYMBOL",
                        retrieval_source="symbol",
                        snapshot_id=snap.id,
                    )
                )
        for ev in evidence_pack.source_evidence[:14]:
            if ev.file_path:
                raw_citations.append(
                    ValidatedCitation(
                        file_path=ev.file_path,
                        start_line=ev.line or 1,
                        end_line=ev.line or 1,
                        symbol_name=f"{ev.source_qualified_name} -> {ev.target_qualified_name}",
                        evidence_type="GRAPH_RELATIONSHIP",
                        retrieval_source="graph",
                        snapshot_id=snap.id,
                    )
                )

        security_leads: list[dict[str, str | int]] = []
        if classified.workflow == "security_investigation":
            leads, sec_cites = scan_security_leads(
                repo_root=Path(repo.root_path),
                indexed_files=sorted(indexed_paths),
                snapshot_id=snap.id,
                limit=16,
            )
            security_leads = leads
            raw_citations.extend(sec_cites)

        snap_diff_summary: str | None = None
        if classified.workflow == "snapshot_comparison":
            snaps = self.list_snapshots(repository_id)
            if len(snaps) >= 2:
                diff = self.compare_snapshots(repository_id, snaps[1].id, snaps[0].id)
                snap_diff_summary = (
                    f"Compared v{diff.from_snapshot.graph_version} ({diff.from_snapshot.id[:10]}) -> "
                    f"v{diff.to_snapshot.graph_version} ({diff.to_snapshot.id[:10]}): "
                    f"added_nodes={len(diff.added_nodes)}, removed_nodes={len(diff.removed_nodes)}, "
                    f"modified_nodes={len(diff.modified_nodes)}, added_edges={len(diff.added_edges)}, "
                    f"removed_edges={len(diff.removed_edges)}."
                )
                for n in (diff.added_nodes + diff.modified_nodes)[:8]:
                    if n.file_path:
                        raw_citations.append(
                            ValidatedCitation(
                                file_path=n.file_path,
                                start_line=n.start_line or 1,
                                end_line=n.end_line or n.start_line or 1,
                                symbol_id=n.id,
                                symbol_name=n.qualified_name,
                                evidence_type="SNAPSHOT_DIFF",
                                retrieval_source="snapshot_diff",
                                snapshot_id=snap.id,
                            )
                        )
            else:
                snap_diff_summary = f"Only {len(snaps)} snapshot exists for this repository; two snapshots are required for comparison."

        validated = validate_citations(
            raw_citations,
            repo_root=Path(repo.root_path),
            indexed_paths=indexed_paths,
            snapshot_id=snap.id,
        )
        retrieval_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "repo": repo,
            "snap": snap,
            "classified": classified,
            "evidence_pack": evidence_pack,
            "citations": validated,
            "security_leads": security_leads,
            "snap_diff_summary": snap_diff_summary,
            "retrieval_ms": round(retrieval_ms, 2),
        }

    def retrieve_assistant_evidence(
        self,
        request: AssistantChatRequest,
    ) -> AssistantRetrieveResponse:
        bundle = self._assemble_phase5_retrieval(
            request.repository_id,
            request.question,
            workflow=request.workflow,
            context=request.context,
            token_budget=request.token_budget,
        )
        classified = bundle["classified"]
        return AssistantRetrieveResponse(
            repository_id=request.repository_id,
            snapshot_id=bundle["snap"].id,  # type: ignore[union-attr]
            intent=classified.intent.value,  # type: ignore[union-attr]
            workflow=classified.workflow,  # type: ignore[union-attr]
            matched_rule=classified.matched_rule,  # type: ignore[union-attr]
            entities=classified.entities.model_dump(),  # type: ignore[union-attr]
            citations=bundle["citations"],  # type: ignore[arg-type]
            evidence_pack=bundle["evidence_pack"],  # type: ignore[arg-type]
            retrieval_ms=bundle["retrieval_ms"],  # type: ignore[arg-type]
        )

    def chat_assistant(self, request: AssistantChatRequest) -> AssistantChatResponse:
        store = self._conv_store(request.repository_id)
        bundle = self._assemble_phase5_retrieval(
            request.repository_id,
            request.question,
            workflow=request.workflow,
            context=request.context,
            token_budget=request.token_budget,
        )
        repo = bundle["repo"]
        snap = bundle["snap"]
        classified = bundle["classified"]
        evidence_pack = bundle["evidence_pack"]
        citations: list[ValidatedCitation] = bundle["citations"]  # type: ignore[assignment]
        security_leads: list[dict[str, str | int]] = bundle["security_leads"]  # type: ignore[assignment]
        snap_diff_summary: str | None = bundle["snap_diff_summary"]  # type: ignore[assignment]
        retrieval_ms: float = bundle["retrieval_ms"]  # type: ignore[assignment]

        conv = (
            store.get_conversation(request.repository_id, request.conversation_id)
            if request.conversation_id
            else None
        )
        if conv is None:
            conv = store.create_conversation(
                request.repository_id,
                title=request.question[:64],
                snapshot_id=snap.id,  # type: ignore[union-attr]
            )

        prior_messages = store.list_messages(request.repository_id, conv.id)[-6:]
        user_msg = store.append_message(
            conversation_id=conv.id,
            repository_id=request.repository_id,
            snapshot_id=snap.id,  # type: ignore[union-attr]
            role="user",
            content=request.question,
            intent=classified.intent.value,  # type: ignore[union-attr]
            workflow=classified.workflow,  # type: ignore[union-attr]
        )

        # Build bounded, fenced prompt
        history_lines = "\n".join(f"{m.role}: {m.content[:400]}" for m in prior_messages)
        ctx_line = ""
        if request.context:
            parts = []
            if request.context.file_path:
                rng = f":{request.context.start_line}-{request.context.end_line}" if request.context.start_line else ""
                parts.append(f"file={request.context.file_path}{rng}")
            if request.context.symbol_name:
                parts.append(f"symbol={request.context.symbol_name}")
            if request.context.edge_summary:
                parts.append(f"edge={request.context.edge_summary}")
            ctx_line = ", ".join(parts)

        extra_evidence = ""
        if security_leads:
            extra_evidence += "\n## Static Security Investigation Leads\n<UNTRUSTED_REPOSITORY_DATA>\n"
            for lead in security_leads[:12]:
                extra_evidence += (
                    f"- [{lead['category']}] {lead['file_path']}:{lead['line']} — "
                    f"{sanitize_untrusted_text(str(lead['snippet']))} ({lead['note']})\n"
                )
            extra_evidence += "</UNTRUSTED_REPOSITORY_DATA>\n"
        if snap_diff_summary:
            extra_evidence += f"\n## Snapshot Comparison Summary\n{snap_diff_summary}\n"

        evidence_text = sanitize_untrusted_text(GeminiClient.format_prompt(evidence_pack))  # type: ignore[arg-type]
        prompt = (
            f"Repository: {repo.name} (snapshot={snap.id})\n"  # type: ignore[union-attr]
            f"Classified Intent: {classified.intent.value} | Workflow: {classified.workflow}\n"  # type: ignore[union-attr]
            f"Active Workspace Context: {ctx_line or '(none)'}\n"
            f"Recent Conversation:\n{history_lines or '(none)'}\n\n"
            f"Workflow Formatting Guidance:\n{workflow_format_instructions(classified.workflow)}\n\n"  # type: ignore[union-attr]
            f"User Question: {request.question}\n\n"
            f"Graph RAG Evidence Context:\n<UNTRUSTED_REPOSITORY_DATA>\n{evidence_text}\n</UNTRUSTED_REPOSITORY_DATA>\n"
            f"{extra_evidence}"
        )

        t_gen = time.perf_counter()
        mode = "local"
        used_model: str | None = None
        answer: str | None = None
        err_msg: str | None = None
        prompt_tokens = 0

        if request.use_gemini and self.gemini.is_configured:
            gem = self.gemini.generate_from_prompt(prompt, snapshot_id=snap.id)  # type: ignore[union-attr]
            prompt_tokens = gem.prompt_tokens_estimated
            if gem.answer:
                mode = "gemini"
                used_model = gem.model
                answer = gem.answer
            else:
                err_msg = gem.error

        if answer is None:
            # Honest deterministic local synthesis grounded strictly in retrieved evidence
            lines = [
                f"### {classified.workflow.replace('_', ' ').title()} — `{repo.name}`",  # type: ignore[union-attr]
                f"*Intent:* `{classified.intent.value}` · *Snapshot:* `{snap.id}` · *Mode:* local deterministic synthesis",  # type: ignore[union-attr]
            ]
            if err_msg:
                lines.append(f"\n> Gemini fallback notice: {err_msg}")
            if snap_diff_summary:
                lines.append(f"\n**Snapshot Comparison:**\n{snap_diff_summary}")
            if security_leads:
                lines.append(f"\n**Static Investigation Leads ({len(security_leads)}):** *(verify manually — not confirmed vulnerabilities)*")
                for lead in security_leads[:10]:
                    lines.append(f"- `{lead['category']}` at `{lead['file_path']}:{lead['line']}` — {lead['note']}")
            if evidence_pack and evidence_pack.root_symbols:  # type: ignore[union-attr]
                lines.append("\n**Verified Source Symbols:**")
                for s in evidence_pack.root_symbols:  # type: ignore[union-attr]
                    lines.append(f"- `{s.qualified_name}` (`{s.file_path}:{s.start_line}-{s.end_line}`)")
                if evidence_pack.direct_dependencies:  # type: ignore[union-attr]
                    deps = ", ".join(
                        f"`{d.name}` ({d.direction})" for d in evidence_pack.direct_dependencies[:8]  # type: ignore[union-attr]
                    )
                    lines.append(f"- Direct static connections: {deps}")
            else:
                lines.append("\nNo matching AST symbol chunks were found for this query in the active snapshot.")
            verified_cnt = sum(1 for c in citations if c.verified)
            lines.append(f"\n**Verified Citations:** {verified_cnt} source location(s) validated against indexed files.")
            answer = "\n".join(lines)

        generation_ms = round((time.perf_counter() - t_gen) * 1000.0, 2)
        asst_msg = store.append_message(
            conversation_id=conv.id,
            repository_id=request.repository_id,
            snapshot_id=snap.id,  # type: ignore[union-attr]
            role="assistant",
            content=answer,
            intent=classified.intent.value,  # type: ignore[union-attr]
            workflow=classified.workflow,  # type: ignore[union-attr]
            mode=mode,
            model=used_model,
            prompt_tokens=prompt_tokens,
            citations=citations,
        )

        return AssistantChatResponse(
            conversation_id=conv.id,
            user_message=user_msg,
            assistant_message=asst_msg,
            intent=classified.intent.value,  # type: ignore[union-attr]
            workflow=classified.workflow,  # type: ignore[union-attr]
            mode=mode,
            model=used_model,
            answer=answer,
            citations=citations,
            evidence_pack=evidence_pack,  # type: ignore[arg-type]
            suggested_followups=followups_for_workflow(classified.workflow),  # type: ignore[union-attr]
            retrieval_ms=retrieval_ms,
            generation_ms=generation_ms,
            token_usage_estimated=prompt_tokens or (evidence_pack.estimated_tokens if evidence_pack else 0),  # type: ignore[union-attr]
            error=err_msg,
        )

    # === PHASE 6: CHANGE IMPACT & ENGINEERING INTELLIGENCE ===

    def run_phase6_impact_analysis(
        self,
        *,
        repository_id: str,
        input_mode: str = "selection",
        base_snapshot_id: str | None = None,
        target_snapshot_id: str | None = None,
        file_paths: Sequence[str] = (),
        symbol_ids: Sequence[str] = (),
        description: str | None = None,
        direction: TraversalDirection = "incoming",
        max_depth: int = 3,
        relationship_types: Sequence[RelationshipType] | None = None,
        max_nodes: int = 200,
        include_ai_explanation: bool = False,
        persist: bool = True,
    ) -> dict[str, object]:
        from repomind.impact.engine import analyze_change_impact
        from repomind.storage.impact_store import ImpactStore

        repo, snap, nx_graph = self._load_active_graph(repository_id, snapshot_id=target_snapshot_id)
        db = self._repo_db(repository_id)
        indexed_paths = {f.path.replace("\\", "/") for f in RepositoryStore(db).get_file_inventory(repository_id)}

        seed_ids: list[str] = []
        changed_files: list[str] = [p.replace("\\", "/") for p in file_paths if p]
        changed_symbols: list[str] = []
        proposed_change = False
        snap_diff_summary: dict[str, object] | None = None
        used_base_snap: str | None = base_snapshot_id

        if input_mode == "snapshot":
            snaps = self.list_snapshots(repository_id)
            if not target_snapshot_id and snaps:
                target_snapshot_id = snaps[0].id
            if not used_base_snap and len(snaps) >= 2:
                used_base_snap = snaps[1].id
            elif not used_base_snap and snaps:
                used_base_snap = snaps[0].id
            if used_base_snap and target_snapshot_id:
                diff = self.compare_snapshots(repository_id, used_base_snap, target_snapshot_id)
                snap_diff_summary = {
                    "added_nodes": len(diff.added_nodes),
                    "removed_nodes": len(diff.removed_nodes),
                    "modified_nodes": len(diff.modified_nodes),
                    "added_edges": len(diff.added_edges),
                    "removed_edges": len(diff.removed_edges),
                }
                for n in (diff.modified_nodes + diff.added_nodes)[:60]:
                    if nx_graph.has_node(n.id):
                        seed_ids.append(n.id)
                    changed_symbols.append(n.qualified_name)
                    if n.file_path:
                        changed_files.append(n.file_path)

        elif input_mode == "git_diff":
            git_changes = self.git_diff.get_changed_files(Path(repo.root_path))
            for gc in git_changes:
                changed_files.append(gc.path.replace("\\", "/"))
            cf_set = set(changed_files)
            for nid, attrs in nx_graph.nodes(data=True):
                fp = (attrs.get("file_path") or "").replace("\\", "/")
                if fp and fp in cf_set:
                    seed_ids.append(nid)
                    if attrs.get("node_kind") == "symbol":
                        changed_symbols.append(attrs.get("qualified_name", nid))

        elif input_mode == "description":
            proposed_change = True
            q = (description or "").strip()
            if q:
                retriever = CodeRetriever(SearchStore(db), db)
                cands = retriever.retrieve(q, snapshot_id=snap.id, graph=nx_graph, limit=8)
                ranked = self.ranker.rank(cands, graph=nx_graph, query=q, limit=6)
                for r in ranked:
                    if nx_graph.has_node(r.symbol_id):
                        seed_ids.append(r.symbol_id)
                    changed_symbols.append(r.qualified_name)
                    if r.file_path:
                        changed_files.append(r.file_path)

        else:  # selection
            for sid in symbol_ids:
                if nx_graph.has_node(sid):
                    seed_ids.append(sid)
                    changed_symbols.append(nx_graph.nodes[sid].get("qualified_name", sid))
                    fp = nx_graph.nodes[sid].get("file_path")
                    if fp:
                        changed_files.append(fp)
            if changed_files:
                cf_set = set(changed_files)
                for nid, attrs in nx_graph.nodes(data=True):
                    fp = (attrs.get("file_path") or "").replace("\\", "/")
                    if fp and fp in cf_set and nid not in seed_ids:
                        seed_ids.append(nid)
                        if attrs.get("node_kind") == "symbol":
                            changed_symbols.append(attrs.get("qualified_name", nid))

        # Cycle node IDs for risk assessment
        cycle_node_ids: set[str] = set()
        try:
            for cyc in self.get_circular_dependencies(repository_id):
                for cname in cyc.nodes:
                    for nid, attrs in nx_graph.nodes(data=True):
                        if attrs.get("qualified_name") == cname or nid == cname:
                            cycle_node_ids.add(nid)
        except Exception:
            pass

        report = analyze_change_impact(
            repository_id=repository_id,
            repo_root=Path(repo.root_path),
            snapshot_id=snap.id,
            base_snapshot_id=used_base_snap,
            input_mode=input_mode,
            graph=nx_graph,
            seed_node_ids=seed_ids,
            changed_files=list(dict.fromkeys(changed_files)),
            changed_symbols=list(dict.fromkeys(changed_symbols))[:80],
            indexed_paths=indexed_paths,
            cycle_node_ids=cycle_node_ids,
            direction=direction,
            max_depth=max_depth,
            relationship_types=relationship_types,
            max_nodes=max_nodes,
            proposed_change=proposed_change,
            change_description=description,
            snapshot_diff_summary=snap_diff_summary,
        )

        if include_ai_explanation and self.gemini.is_configured:
            prompt = (
                f"Explain this static change impact report for `{repo.name}`.\n"
                f"Mode: {input_mode} | Proposed: {proposed_change}\n"
                f"Risk: {report['risk']['level']} ({report['risk']['score']}/100) — {report['risk']['reasons']}\n"
                f"Changed symbols (sample): {report['changed_symbols'][:12]}\n"
                f"Direct impact count: {len(report['direct_impact'])}\n"
                f"Indirect impact count: {len(report['indirect_impact'])}\n"
                f"Affected files (sample): {report['affected_files'][:16]}\n"
                f"Direct tests: {[t['qualified_name'] for t in report['tests']['direct'][:8]]}\n"
                f"API impact count: {len(report['api_impact'])} | DB impact count: {len(report['database_impact'])}\n"
                "Provide sections: **Impact Summary**, **Affected Components**, **Potential Regression Areas**, "
                "**Recommended Validation**, and **Unknowns / Limitations**. Do not invent dependencies or tests."
            )
            gem = self.gemini.generate_from_prompt(prompt, snapshot_id=snap.id)
            report["ai_explanation"] = gem.answer or f"AI fallback notice: {gem.error}"

        if persist:
            ImpactStore(db).save(report)
        return report

    def list_impact_analyses(self, repository_id: str, *, limit: int = 30) -> list[dict[str, object]]:
        from repomind.storage.impact_store import ImpactStore
        self.get_repository(repository_id)
        return ImpactStore(self._repo_db(repository_id)).list_by_repo(repository_id, limit=limit)

    def get_impact_analysis_report(self, repository_id: str, analysis_id: str) -> dict[str, object] | None:
        from repomind.storage.impact_store import ImpactStore
        self.get_repository(repository_id)
        return ImpactStore(self._repo_db(repository_id)).get(repository_id, analysis_id)
