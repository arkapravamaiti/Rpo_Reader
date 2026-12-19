"""Atomic graph and search index synchronization following code modifications."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from pathlib import Path

from repomind.changes.change_classifier import ChangeClassifier
from repomind.changes.git_diff import GitDiffInspector
from repomind.changes.incremental_indexer import IncrementalIndexer
from repomind.config import Settings
from repomind.contracts import IndexStatus, ParseStatus, SyncResult, utc_now
from repomind.graph.resolver import DependencyResolver
from repomind.ingestion.repository import RepositoryManager
from repomind.rag.chunker import CodeChunker
from repomind.storage.database import DatabaseManager
from repomind.storage.graph_store import GraphStore
from repomind.storage.repository_store import RepositoryStore
from repomind.storage.search_store import SearchStore


class GraphSynchronizer:
    """Atomically validates and activates updated graph snapshots when code changes."""

    def __init__(
        self,
        settings: Settings,
        *,
        on_sync: Callable[[SyncResult], None] | None = None,
    ) -> None:
        self.settings = settings
        self.repo_manager = RepositoryManager(settings)
        self.git_diff = GitDiffInspector(settings.git_timeout_seconds)
        self.indexer = IncrementalIndexer(settings)
        self.classifier = ChangeClassifier()
        self.resolver = DependencyResolver()
        self.chunker = CodeChunker()
        self._on_sync = on_sync
        self._locks_guard = threading.Lock()
        self._repo_locks: dict[str, threading.RLock] = {}

    def _get_repo_lock(self, repository_id: str) -> threading.RLock:
        with self._locks_guard:
            lock = self._repo_locks.get(repository_id)
            if lock is None:
                lock = threading.RLock()
                self._repo_locks[repository_id] = lock
            return lock

    def synchronize(self, repository_id: str, *, force: bool = False) -> SyncResult:
        """Scan, incrementally re-parse changed files, validate new snapshot, and swap atomically."""
        with self._get_repo_lock(repository_id):
            return self._synchronize_locked(repository_id, force=force)

    def _synchronize_locked(self, repository_id: str, *, force: bool = False) -> SyncResult:
        repo = self.repo_manager.get_repository(repository_id)
        db = DatabaseManager(self.settings.get_repository_db_path(repository_id))
        db.initialize_schema()

        repo_store = RepositoryStore(db)
        graph_store = GraphStore(db)
        search_store = SearchStore(db)

        previous_snapshot = graph_store.get_active_snapshot(repository_id)
        previous_files = repo_store.get_file_inventory(repository_id)
        previous_symbols = graph_store.get_symbols_for_repository(repository_id)
        candidate_snapshot_id: str | None = None

        try:
            from repomind.ingestion.repository import detect_git_metadata

            repo_root = Path(repo.root_path)
            git_root, commit_sha = detect_git_metadata(repo_root, self.settings.git_timeout_seconds)
            inventory = self.repo_manager.scanner.scan(
                repository_id=repository_id,
                root_path=repo_root,
                commit_sha=commit_sha,
            )
            current_hash_by_path = {f.path: f.content_hash for f in inventory.eligible_files}

            batch = self.indexer.prepare_parsed_files(
                repository_id=repository_id,
                repo_root=repo_root,
                eligible_files=inventory.eligible_files,
                previous_files=previous_files,
            )
            classified = self.classifier.classify(
                previous_files=previous_files,
                current_hash_by_path=current_hash_by_path,
                previous_symbols=previous_symbols,
                new_parsed_files=batch.parsed_files,
                previous_parsed_by_path=batch.previous_parsed_by_path,
            )

            if not force and previous_snapshot is not None and not classified.has_changes:
                return SyncResult(
                    repository_id=repository_id,
                    previous_snapshot_id=previous_snapshot.id,
                    new_snapshot_id=previous_snapshot.id,
                    index_status=repo.index_status,
                    reparsed_files=[],
                    reused_cached_files=batch.cached_paths,
                    classified_changes=classified,
                    events_recorded=0,
                )

            candidate_snapshot_id, activated = self._build_and_activate_candidate(
                db=db,
                repo_store=repo_store,
                graph_store=graph_store,
                search_store=search_store,
                repository_id=repository_id,
                repo_root=repo_root,
                commit_sha=commit_sha,
                eligible_files=inventory.eligible_files,
                parsed_files=batch.parsed_files,
            )
            self._update_repo_git_metadata(repo_store, repository_id, git_root=git_root, commit_sha=commit_sha)
            events_recorded = self._record_change_events(
                db,
                repository_id=repository_id,
                snapshot_id=activated.id,
                classified=classified,
            )

            result = SyncResult(
                repository_id=repository_id,
                previous_snapshot_id=previous_snapshot.id if previous_snapshot else None,
                new_snapshot_id=activated.id,
                index_status=IndexStatus.READY,
                reparsed_files=batch.reparsed_paths,
                reused_cached_files=batch.cached_paths,
                classified_changes=classified,
                events_recorded=events_recorded,
            )
            if self._on_sync is not None:
                self._on_sync(result)
            return result

        except Exception:
            self._recover_on_failure(
                db=db,
                repo_store=repo_store,
                repository_id=repository_id,
                has_previous_snapshot=previous_snapshot is not None,
                orphaned_snapshot_id=candidate_snapshot_id,
            )
            raise

    def _build_and_activate_candidate(
        self,
        *,
        db: DatabaseManager,
        repo_store: RepositoryStore,
        graph_store: GraphStore,
        search_store: SearchStore,
        repository_id: str,
        repo_root: Path,
        commit_sha: str | None,
        eligible_files,
        parsed_files,
    ):
        resolved = self.resolver.resolve(parsed_files, repository_id=repository_id)
        stored_files = repo_store.save_file_inventory(repository_id, eligible_files)
        graph_store.save_parsed_symbols(repository_id, parsed_files)

        candidate = graph_store.save_snapshot(
            repository_id,
            resolved,
            commit_sha=commit_sha,
            status=IndexStatus.INDEXING,
            activate=False,
        )
        chunks = self.chunker.build_chunks(
            snapshot_id=candidate.id,
            repo_root=repo_root,
            parsed_files=parsed_files,
            stored_files=stored_files,
        )
        search_store.replace_snapshot_chunks(candidate.id, chunks)
        activated = graph_store.activate_snapshot(
            repository_id,
            candidate.id,
            status=IndexStatus.READY,
        )
        return candidate.id, activated

    def _update_repo_git_metadata(
        self,
        repo_store: RepositoryStore,
        repository_id: str,
        *,
        git_root: str | None,
        commit_sha: str | None,
    ) -> None:
        live_repo = repo_store.require_repository(repository_id).model_copy(
            update={
                "git_root": git_root,
                "commit_sha": commit_sha,
                "updated_at": utc_now(),
            }
        )
        repo_store.save_repository(live_repo)
        self.repo_manager.catalog_db.save_repository(live_repo)

    def _recover_on_failure(
        self,
        *,
        db: DatabaseManager,
        repo_store: RepositoryStore,
        repository_id: str,
        has_previous_snapshot: bool,
        orphaned_snapshot_id: str | None,
    ) -> None:
        # Remove partial unactivated candidate snapshot and clean orphaned FTS rows
        if orphaned_snapshot_id is not None:
            try:
                with db.connect() as conn:
                    conn.execute("DELETE FROM code_chunks_fts WHERE snapshot_id = ?", (orphaned_snapshot_id,))
                    conn.execute(
                        "DELETE FROM snapshots WHERE id = ? AND status = ?",
                        (orphaned_snapshot_id, IndexStatus.INDEXING.value),
                    )
            except Exception:
                pass

        fallback_status = IndexStatus.STALE if has_previous_snapshot else IndexStatus.FAILED
        repo_store.update_index_status(repository_id, fallback_status)
        live_repo = repo_store.require_repository(repository_id)
        self.repo_manager.catalog_db.save_repository(live_repo)

    @staticmethod
    def _record_change_events(
        db: DatabaseManager,
        *,
        repository_id: str,
        snapshot_id: str,
        classified,
    ) -> int:
        now_iso = utc_now().isoformat()
        rows: list[tuple[str, str, str, str, str, str, str]] = []

        sym_by_file: dict[str, list[str]] = {}
        for sc in classified.symbol_changes:
            sym_by_file.setdefault(sc.file_path, []).append(f"{sc.change_kind}:{sc.qualified_name}")

        for fpath in classified.added_files:
            rows.append(
                (
                    f"chg-{uuid.uuid4().hex[:12]}",
                    repository_id,
                    snapshot_id,
                    "ADDED",
                    fpath,
                    ", ".join(sym_by_file.get(fpath, [])) or "File added",
                    now_iso,
                )
            )
        for fpath in classified.modified_files:
            rows.append(
                (
                    f"chg-{uuid.uuid4().hex[:12]}",
                    repository_id,
                    snapshot_id,
                    "MODIFIED",
                    fpath,
                    ", ".join(sym_by_file.get(fpath, [])) or "File modified",
                    now_iso,
                )
            )
        for fpath in classified.deleted_files:
            rows.append(
                (
                    f"chg-{uuid.uuid4().hex[:12]}",
                    repository_id,
                    snapshot_id,
                    "DELETED",
                    fpath,
                    ", ".join(sym_by_file.get(fpath, [])) or "File deleted",
                    now_iso,
                )
            )
        for old_path, new_path in classified.renamed_files:
            rows.append(
                (
                    f"chg-{uuid.uuid4().hex[:12]}",
                    repository_id,
                    snapshot_id,
                    "RENAMED",
                    new_path,
                    f"Renamed from {old_path}",
                    now_iso,
                )
            )

        if rows:
            with db.connect() as conn:
                conn.executemany(
                    """
                    INSERT INTO change_events (
                        id, repository_id, snapshot_id, change_type, file_path, summary, detected_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    rows,
                )
        return len(rows)
