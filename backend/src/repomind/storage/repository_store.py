"""Persistence store for repository identity, revisions, file inventories, and status."""

from __future__ import annotations

from collections.abc import Sequence

from repomind.contracts import (
    IndexStatus,
    ParsedFileResult,
    RepositoryRecord,
    ScannedFile,
    StoredFileRecord,
    utc_now,
)
from repomind.exceptions import RepositoryNotFoundError
from repomind.storage.database import DatabaseManager


class RepositoryStore:
    """Manages SQLite persistence for repository metadata, index status, and file records."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def save_repository(self, repo: RepositoryRecord) -> RepositoryRecord:
        """Insert or update a repository record."""
        return self.db.save_repository(repo)

    def get_repository(self, repository_id: str) -> RepositoryRecord | None:
        """Retrieve a repository record by ID, or None if missing."""
        return self.db.get_repository(repository_id)

    def require_repository(self, repository_id: str) -> RepositoryRecord:
        """Retrieve a repository record or raise RepositoryNotFoundError."""
        repo = self.get_repository(repository_id)
        if repo is None:
            raise RepositoryNotFoundError(
                f"Repository '{repository_id}' not found in storage.",
                details={"repository_id": repository_id},
            )
        return repo

    def list_repositories(self) -> list[RepositoryRecord]:
        """Return all stored repositories ordered by creation timestamp."""
        return self.db.list_repositories()

    def update_index_status(
        self,
        repository_id: str,
        status: IndexStatus,
        *,
        commit_sha: str | None = None,
        active_snapshot_id: str | None = None,
    ) -> RepositoryRecord:
        """Update repository index status and optional commit/active snapshot metadata."""
        repo = self.require_repository(repository_id)
        now_iso = utc_now().isoformat()
        next_commit = commit_sha if commit_sha is not None else repo.commit_sha
        next_snap = active_snapshot_id if active_snapshot_id is not None else repo.active_snapshot_id

        with self.db.connect() as conn:
            conn.execute(
                """
                UPDATE repositories
                SET index_status = ?,
                    commit_sha = ?,
                    active_snapshot_id = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (status.value, next_commit, next_snap, now_iso, repository_id),
            )
        return self.require_repository(repository_id)

    def save_file_inventory(
        self,
        repository_id: str,
        files: Sequence[ScannedFile],
    ) -> list[StoredFileRecord]:
        """Synchronize the repository's scanned file inventory in SQLite."""
        return self.db.save_file_inventory(repository_id, files)

    def get_file_inventory(self, repository_id: str) -> list[StoredFileRecord]:
        """Retrieve all stored files for the repository."""
        return self.db.get_file_inventory(repository_id)

    def update_parse_statuses(
        self,
        repository_id: str,
        parsed_results: Sequence[ParsedFileResult],
    ) -> None:
        """Persist per-file parse outcomes from PythonParser into the files table."""
        if not parsed_results:
            return
        now_iso = utc_now().isoformat()
        with self.db.connect() as conn:
            conn.executemany(
                """
                UPDATE files
                SET parse_status = ?,
                    updated_at = ?
                WHERE repository_id = ? AND path = ?
                """,
                [
                    (res.parse_status.value, now_iso, repository_id, res.file_path)
                    for res in parsed_results
                ],
            )
