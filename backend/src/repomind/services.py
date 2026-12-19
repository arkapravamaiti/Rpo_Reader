"""Unified application services shared by the FastAPI dashboard API and MCP server."""

from __future__ import annotations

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
    AssistantRequest,
    AssistantResponse,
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
    SnapshotRecord,
    SourceSnippetResponse,
    SuggestionItem,
    SymbolDependenciesResponse,
    SymbolDetailsResponse,
    SymbolSummaryItem,
    SymbolType,
    SyncResult,
    TreeNode,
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
from repomind.rag.context_builder import ContextBuilder
from repomind.rag.gemini import GeminiClient
from repomind.rag.ranker import ContextRanker
from repomind.rag.retriever import CodeRetriever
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
        """Return a bounded, relationship-filtered graph snapshot."""
        repo, snap, nx_graph = self._load_active_graph(repository_id, snapshot_id=snapshot_id)
        selected_ids = sorted(nx_graph.nodes)[:max_nodes]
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
        """Safely read read-only source lines from a repository file without path traversal."""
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
