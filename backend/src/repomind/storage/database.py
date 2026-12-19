"""SQLite connection management, schema initialization, and Batch 1 persistence."""

from __future__ import annotations

import hashlib
import sqlite3
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from importlib import resources
from pathlib import Path

from repomind.contracts import (
    IndexStatus,
    ParseStatus,
    RepositoryRecord,
    ScannedFile,
    StoredFileRecord,
    utc_now,
)
from repomind.exceptions import DatabaseMigrationError, StorageError


def _load_schema_sql() -> str:
    """Read schema.sql from package resources or sibling file."""
    try:
        return resources.files("repomind.storage").joinpath("schema.sql").read_text(encoding="utf-8")
    except (FileNotFoundError, ModuleNotFoundError):
        schema_path = Path(__file__).with_name("schema.sql")
        if not schema_path.exists():
            raise DatabaseMigrationError(
                "Could not locate schema.sql for database initialization.",
                details={"expected_path": str(schema_path)},
            )
        return schema_path.read_text(encoding="utf-8")


def _stable_file_id(repository_id: str, relative_path: str) -> str:
    """Derive a deterministic file ID from repository ID and relative POSIX path."""
    digest = hashlib.sha256(f"{repository_id}:{relative_path}".encode("utf-8")).hexdigest()[:24]
    return f"file-{digest}"


class DatabaseManager:
    """Manages SQLite connections, schema initialization, and core repository/file storage."""

    _init_lock = threading.Lock()
    _initialized_paths: set[str] = set()

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Open a configured SQLite connection with foreign keys enabled and automatic transaction handling."""
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self.db_path, timeout=30.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA synchronous = NORMAL;")
            conn.execute("PRAGMA busy_timeout = 5000;")
        except sqlite3.Error as exc:
            raise StorageError(
                f"Failed to connect to SQLite database at {self.db_path}.",
                details={"db_path": str(self.db_path), "error": str(exc)},
            ) from exc

        try:
            yield conn
            conn.commit()
        except sqlite3.Error as exc:
            conn.rollback()
            raise StorageError(
                "SQLite transaction failed and was rolled back.",
                details={"db_path": str(self.db_path), "error": str(exc)},
            ) from exc
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize_schema(self, *, force: bool = False) -> None:
        """Apply schema.sql idempotently to the target SQLite database (cached per path)."""
        key = str(self.db_path.resolve())
        with self._init_lock:
            if not force and key in self._initialized_paths and self.db_path.is_file() and self.db_path.stat().st_size > 0:
                return
            sql = _load_schema_sql()
            try:
                with self.connect() as conn:
                    conn.execute("PRAGMA journal_mode = WAL;")
                    conn.executescript(sql)
                    edge_cols = {row["name"] for row in conn.execute("PRAGMA table_info(edges)").fetchall()}
                    if "resolution_category" not in edge_cols:
                        conn.execute("ALTER TABLE edges ADD COLUMN resolution_category TEXT")
                    conn.execute("PRAGMA foreign_keys = ON;")
                self._initialized_paths.add(key)
            except StorageError:
                raise
            except sqlite3.Error as exc:
                raise DatabaseMigrationError(
                    f"Failed to initialize SQLite schema: {exc}",
                    details={"db_path": str(self.db_path)},
                ) from exc

    def save_repository(self, repo: RepositoryRecord) -> RepositoryRecord:
        """Insert or update a repository record."""
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO repositories (
                    id, name, root_path, git_root, commit_sha,
                    index_status, created_at, updated_at, active_snapshot_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    root_path = excluded.root_path,
                    git_root = excluded.git_root,
                    commit_sha = excluded.commit_sha,
                    index_status = excluded.index_status,
                    updated_at = excluded.updated_at,
                    active_snapshot_id = excluded.active_snapshot_id
                """,
                (
                    repo.id,
                    repo.name,
                    repo.root_path,
                    repo.git_root,
                    repo.commit_sha,
                    repo.index_status.value,
                    repo.created_at.isoformat(),
                    repo.updated_at.isoformat(),
                    repo.active_snapshot_id,
                ),
            )
        return repo

    def get_repository(self, repository_id: str) -> RepositoryRecord | None:
        """Retrieve a repository record by ID, or None if absent."""
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT id, name, root_path, git_root, commit_sha,
                       index_status, created_at, updated_at, active_snapshot_id
                FROM repositories
                WHERE id = ?
                """,
                (repository_id,),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_repository(row)

    def list_repositories(self) -> list[RepositoryRecord]:
        """List all persisted repositories ordered by creation time."""
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, name, root_path, git_root, commit_sha,
                       index_status, created_at, updated_at, active_snapshot_id
                FROM repositories
                ORDER BY created_at ASC, id ASC
                """
            ).fetchall()
        return [self._row_to_repository(row) for row in rows]

    def save_file_inventory(
        self,
        repository_id: str,
        files: Sequence[ScannedFile],
    ) -> list[StoredFileRecord]:
        """Atomically synchronize the scanned file inventory for a repository.

        New or changed files are upserted; files no longer present in the scan are removed.
        Unchanged files preserve their existing parse_status.
        """
        now = utc_now()
        now_iso = now.isoformat()
        scanned_paths = {f.path for f in files}

        with self.connect() as conn:
            existing_rows = conn.execute(
                """
                SELECT id, path, content_hash, parse_status
                FROM files
                WHERE repository_id = ?
                """,
                (repository_id,),
            ).fetchall()
            existing_by_path = {row["path"]: row for row in existing_rows}

            removed_paths = set(existing_by_path.keys()) - scanned_paths
            if removed_paths:
                conn.executemany(
                    "DELETE FROM files WHERE repository_id = ? AND path = ?",
                    [(repository_id, path) for path in removed_paths],
                )

            records_to_upsert: list[tuple[str, str, str, str, str, int, int, str, str]] = []
            for scanned in files:
                existing = existing_by_path.get(scanned.path)
                file_id = existing["id"] if existing else _stable_file_id(repository_id, scanned.path)
                if not scanned.processable:
                    parse_status = ParseStatus.SKIPPED.value
                elif existing and existing["content_hash"] == scanned.content_hash:
                    parse_status = existing["parse_status"]
                else:
                    parse_status = ParseStatus.PENDING.value

                records_to_upsert.append(
                    (
                        file_id,
                        repository_id,
                        scanned.path,
                        scanned.content_hash,
                        scanned.language,
                        scanned.size,
                        1 if scanned.processable else 0,
                        parse_status,
                        now_iso,
                    )
                )

            if records_to_upsert:
                conn.executemany(
                    """
                    INSERT INTO files (
                        id, repository_id, path, content_hash, language,
                        size_bytes, processable, parse_status, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(repository_id, path) DO UPDATE SET
                        content_hash = excluded.content_hash,
                        language = excluded.language,
                        size_bytes = excluded.size_bytes,
                        processable = excluded.processable,
                        parse_status = excluded.parse_status,
                        updated_at = excluded.updated_at
                    """,
                    records_to_upsert,
                )

        return self.get_file_inventory(repository_id)

    def get_file_inventory(self, repository_id: str) -> list[StoredFileRecord]:
        """Return all persisted files for a repository sorted by relative path."""
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, repository_id, path, content_hash, language,
                       size_bytes, processable, parse_status, updated_at
                FROM files
                WHERE repository_id = ?
                ORDER BY path ASC
                """,
                (repository_id,),
            ).fetchall()
        return [
            StoredFileRecord(
                id=row["id"],
                repository_id=row["repository_id"],
                path=row["path"],
                content_hash=row["content_hash"],
                language=row["language"],
                size=row["size_bytes"],
                processable=bool(row["processable"]),
                parse_status=ParseStatus(row["parse_status"]),
                updated_at=datetime.fromisoformat(row["updated_at"]),
            )
            for row in rows
        ]

    @staticmethod
    def _row_to_repository(row: sqlite3.Row) -> RepositoryRecord:
        return RepositoryRecord(
            id=row["id"],
            name=row["name"],
            root_path=row["root_path"],
            git_root=row["git_root"],
            commit_sha=row["commit_sha"],
            active_snapshot_id=row["active_snapshot_id"],
            index_status=IndexStatus(row["index_status"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )
