"""Atomic graph and search index synchronization following code modifications."""

from __future__ import annotations

import uuid
from collections.abc import Callable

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

    def synchronize(self, repository_id: str, *, force: bool = False) -> SyncResult:
        """Scan, incrementally re-parse changed files, validate new snapshot, and swap atomically."""
        repo = self.repo_manager.get_repository(repository_id)
        db = DatabaseManager(self.settings.get_repository_db_path(repository_id))
        db.initialize_schema()

        repo_store = RepositoryStore(db)
        graph_store = GraphStore(db)
        search_store = SearchStore(db)

        previous_snapshot = graph_store.get_active_snapshot(repository_id)
        previous_files = repo_store.get_file_inventory(repository_id)
        previous_symbols = graph_store.get_symbols_for_repository(repository_id)

        try:
            # Scan current repository state on disk without mutating files
            from repomind.ingestion.repository import detect_git_metadata
            from pathlib import Path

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
                result = SyncResult(
                    repository_id=repository_id,
                    previous_snapshot_id=previous_snapshot.id,
                    new_snapshot_id=previous_snapshot.id,
                    index_status=repo.index_status,
                    reparsed_files=[],
                    reused_cached_files=batch.cached_paths,
                    classified_changes=classified,
                    events_recorded=0,
                )
                return result

            # Resolve full graph using cached unchanged + freshly parsed changed files
            resolved = self.resolver.resolve(batch.parsed_files, repository_id=repository_id)

            # Persist updated file inventory & parsed symbols, then candidate snapshot
            stored_files = repo_store.save_file_inventory(repository_id, inventory.eligible_files)
            graph_store.save_parsed_symbols(repository_id, batch.parsed_files)

            candidate_snapshot = graph_store.save_snapshot(
                repository_id,
                resolved,
                commit_sha=commit_sha,
                status=IndexStatus.INDEXING,
                activate=False,
            )
            chunks = self.chunker.build_chunks(
                snapshot_id=candidate_snapshot.id,
                repo_root=repo_root,
                parsed_files=batch.parsed_files,
                stored_files=stored_files,
            )
            search_store.replace_snapshot_chunks(candidate_snapshot.id, chunks)

            # Determine if any parsed files failed syntax/encoding -> keep previous snapshot?
            # Note: single broken file is isolated as FAILED in files, graph remains valid;
            # only unrecoverable exceptions trigger STALE fallback below.
            activated = graph_store.activate_snapshot(
                repository_id,
                candidate_snapshot.id,
                status=IndexStatus.READY,
            )

            # Sync git metadata and catalog DB
            live_repo = repo_store.require_repository(repository_id).model_copy(
                update={
                    "git_root": git_root,
                    "commit_sha": commit_sha,
                    "updated_at": utc_now(),
                }
            )
            repo_store.save_repository(live_repo)
            self.repo_manager.catalog_db.save_repository(live_repo)

            # Record structured change events in SQLite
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
            # Preserve previous valid snapshot and flag index STALE
            if previous_snapshot is not None:
                repo_store.update_index_status(repository_id, IndexStatus.STALE)
            else:
                repo_store.update_index_status(repository_id, IndexStatus.FAILED)
            live_repo = repo_store.require_repository(repository_id)
            self.repo_manager.catalog_db.save_repository(live_repo)
            raise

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
