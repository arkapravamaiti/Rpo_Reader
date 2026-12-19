"""Repository registration, Git metadata inspection, safe ZIP extraction, and persistence."""

from __future__ import annotations

import hashlib
import logging
import re
import stat
import subprocess
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

from repomind.config import Settings
from repomind.contracts import (
    FileInventory,
    IndexStatus,
    RepositoryRecord,
    StoredFileRecord,
    utc_now,
)
from repomind.exceptions import (
    InvalidRepositoryPathError,
    PathTraversalError,
    RepositoryLimitExceededError,
    RepositoryNotFoundError,
)
from repomind.ingestion.scanner import RepositoryScanner
from repomind.storage.database import DatabaseManager

logger = logging.getLogger("repomind.ingestion.repository")

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _build_repository_id(name: str, canonical_path: Path) -> str:
    """Create a stable, filesystem-safe repository identifier."""
    slug = _SLUG_RE.sub("-", name.lower()).strip("-") or "repo"
    short_hash = hashlib.sha256(str(canonical_path).encode("utf-8")).hexdigest()[:10]
    return f"{slug[:32]}-{short_hash}"


def _run_git_command(args: list[str], cwd: Path, timeout: int) -> str | None:
    """Execute a read-only git command safely without invoking a shell."""
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None

    if completed.returncode != 0:
        return None
    output = completed.stdout.strip()
    return output or None


def detect_git_metadata(repo_path: Path, timeout: int = 10) -> tuple[str | None, str | None]:
    """Identify Git repository root and current HEAD commit SHA if inside a Git repository."""
    git_root = _run_git_command(["rev-parse", "--show-toplevel"], repo_path, timeout)
    if not git_root:
        return (None, None)
    commit_sha = _run_git_command(["rev-parse", "HEAD"], repo_path, timeout)
    return (str(Path(git_root).resolve()), commit_sha)


def extract_zip_safely(
    zip_path: Path,
    destination: Path,
    *,
    max_total_bytes: int,
    max_files: int,
) -> Path:
    """Safely extract a ZIP archive into destination, rejecting path traversal and symlinks."""
    if not zip_path.exists() or not zip_path.is_file():
        raise InvalidRepositoryPathError(
            f"ZIP archive does not exist: {zip_path}",
            details={"zip_path": str(zip_path)},
        )

    dest_resolved = destination.resolve()
    dest_resolved.mkdir(parents=True, exist_ok=True)

    try:
        with zipfile.ZipFile(zip_path, "r") as archive:
            infos = archive.infolist()
            if len(infos) > max_files:
                raise RepositoryLimitExceededError(
                    f"ZIP archive exceeds maximum entry limit of {max_files}.",
                    details={"max_files": max_files},
                )

            total_uncompressed = sum(info.file_size for info in infos)
            if total_uncompressed > max_total_bytes:
                raise RepositoryLimitExceededError(
                    f"ZIP uncompressed size ({total_uncompressed} bytes) exceeds limit ({max_total_bytes}).",
                    details={"max_repo_size_bytes": max_total_bytes},
                )

            for info in infos:
                # Reject symlinks stored inside ZIP archives (POSIX S_IFLNK = 0o120000)
                mode = (info.external_attr >> 16) & 0o170000
                if stat.S_ISLNK(mode):
                    raise PathTraversalError(
                        f"ZIP archive contains a symbolic link entry: {info.filename}",
                        details={"entry": info.filename},
                    )

                posix_entry = PurePosixPath(info.filename.replace("\\", "/"))
                if posix_entry.is_absolute() or ".." in posix_entry.parts:
                    raise PathTraversalError(
                        f"ZIP archive entry escapes target workspace: {info.filename}",
                        details={"entry": info.filename},
                    )

                target_path = (dest_resolved / Path(*posix_entry.parts)).resolve()
                if not target_path.is_relative_to(dest_resolved):
                    raise PathTraversalError(
                        f"ZIP archive entry resolves outside workspace: {info.filename}",
                        details={"entry": info.filename},
                    )

            # Extract entries one by one into verified target paths
            extracted_bytes = 0
            for info in infos:
                posix_entry = PurePosixPath(info.filename.replace("\\", "/"))
                if not posix_entry.parts:
                    continue
                target_path = (dest_resolved / Path(*posix_entry.parts)).resolve()
                if info.is_dir():
                    target_path.mkdir(parents=True, exist_ok=True)
                    continue

                target_path.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info, "r") as src, target_path.open("wb") as dst:
                    while True:
                        chunk = src.read(65_536)
                        if not chunk:
                            break
                        extracted_bytes += len(chunk)
                        if extracted_bytes > max_total_bytes:
                            raise RepositoryLimitExceededError(
                                "ZIP extraction exceeded maximum allowed uncompressed size.",
                                details={"max_repo_size_bytes": max_total_bytes},
                            )
                        dst.write(chunk)
    except zipfile.BadZipFile as exc:
        raise InvalidRepositoryPathError(
            f"Invalid ZIP archive: {zip_path}",
            details={"zip_path": str(zip_path), "error": str(exc)},
        ) from exc

    return dest_resolved


class RepositoryManager:
    """Coordinates repository validation, workspace setup, scanning, and SQLite persistence."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.scanner = RepositoryScanner(settings)
        self.catalog_db = DatabaseManager(settings.get_catalog_db_path())
        self.catalog_db.initialize_schema()

    def _repo_db(self, repository_id: str) -> DatabaseManager:
        """Return the isolated per-repository DatabaseManager."""
        db = DatabaseManager(self.settings.get_repository_db_path(repository_id))
        db.initialize_schema()
        return db

    def _prepare_workspace_dirs(self, repository_id: str) -> Path:
        """Create isolated workspace subdirectories for a repository."""
        workspace = self.settings.get_repository_workspace(repository_id)
        (workspace / "snapshots").mkdir(parents=True, exist_ok=True)
        (workspace / "cache").mkdir(parents=True, exist_ok=True)
        return workspace

    def register_local_repository(
        self,
        path: Path,
        *,
        name: str | None = None,
    ) -> RepositoryRecord:
        """Validate and register a local directory repository in SQLite."""
        repo_path = Path(path)
        if not repo_path.exists() or not repo_path.is_dir():
            raise InvalidRepositoryPathError(
                f"Repository path does not exist or is not a directory: {repo_path}",
                details={"path": str(repo_path)},
            )

        canonical_root = repo_path.resolve()
        repo_name = name or canonical_root.name
        repo_id = _build_repository_id(repo_name, canonical_root)
        git_root, commit_sha = detect_git_metadata(canonical_root, self.settings.git_timeout_seconds)

        self._prepare_workspace_dirs(repo_id)
        repo_db = self._repo_db(repo_id)
        existing = repo_db.get_repository(repo_id) or self.catalog_db.get_repository(repo_id)
        now = utc_now()
        record = RepositoryRecord(
            id=repo_id,
            name=repo_name,
            root_path=str(canonical_root),
            git_root=git_root,
            commit_sha=commit_sha,
            active_snapshot_id=existing.active_snapshot_id if existing else None,
            index_status=existing.index_status if existing else IndexStatus.PENDING,
            created_at=existing.created_at if existing else now,
            updated_at=now,
        )

        self.catalog_db.save_repository(record)
        repo_db.save_repository(record)

        logger.info(
            "Registered local repository",
            extra={"extra_data": {"repository_id": repo_id, "root_path": str(canonical_root)}},
        )
        return record

    def register_zip_repository(
        self,
        zip_path: Path,
        *,
        name: str | None = None,
    ) -> RepositoryRecord:
        """Safely extract a ZIP archive into an isolated workspace and register it."""
        zip_file = Path(zip_path)
        repo_name = name or zip_file.stem
        repo_id = _build_repository_id(repo_name, zip_file.resolve())
        workspace = self._prepare_workspace_dirs(repo_id)
        extracted_dir = workspace / "source"

        extract_zip_safely(
            zip_file,
            extracted_dir,
            max_total_bytes=self.settings.max_repo_size_bytes,
            max_files=self.settings.max_files,
        )

        now = utc_now()
        record = RepositoryRecord(
            id=repo_id,
            name=repo_name,
            root_path=str(extracted_dir.resolve()),
            git_root=None,
            commit_sha=None,
            active_snapshot_id=None,
            index_status=IndexStatus.PENDING,
            created_at=now,
            updated_at=now,
        )

        self.catalog_db.save_repository(record)
        self._repo_db(repo_id).save_repository(record)
        return record

    @staticmethod
    def validate_github_url(raw_url: str) -> tuple[str, str]:
        """Validate an HTTPS Git repository URL and return (normalized_url, repo_name)."""
        cleaned = raw_url.strip()
        if not cleaned or cleaned.startswith("-") or any(ch.isspace() for ch in cleaned):
            raise InvalidRepositoryPathError(
                f"Invalid repository URL: {raw_url}",
                details={"github_url": raw_url},
            )
        parsed = urlparse(cleaned)
        if parsed.scheme != "https" or not parsed.netloc:
            raise InvalidRepositoryPathError(
                "Only HTTPS repository URLs (e.g. https://github.com/owner/repo.git) are supported.",
                details={"github_url": raw_url},
            )
        path_parts = [p for p in parsed.path.split("/") if p]
        if len(path_parts) < 2:
            raise InvalidRepositoryPathError(
                f"Repository URL must include owner and repository name: {raw_url}",
                details={"github_url": raw_url},
            )
        repo_name = path_parts[-1]
        if repo_name.endswith(".git"):
            repo_name = repo_name[:-4]
        canonical_key = f"{parsed.scheme}://{parsed.netloc}/{'/'.join(path_parts)}".removesuffix(".git")
        clone_url = cleaned if cleaned.endswith(".git") else f"{canonical_key}.git"
        return (clone_url, repo_name)

    def register_github_repository(
        self,
        github_url: str,
        *,
        name: str | None = None,
    ) -> RepositoryRecord:
        """Clone an HTTPS GitHub repository into an isolated workspace and register it."""
        clone_url, inferred_name = self.validate_github_url(github_url)
        repo_name = name or inferred_name
        canonical_url_key = clone_url.removesuffix(".git")
        short_hash = hashlib.sha256(canonical_url_key.encode("utf-8")).hexdigest()[:10]
        slug = _SLUG_RE.sub("-", repo_name.lower()).strip("-") or "repo"
        repo_id = f"{slug[:32]}-{short_hash}"

        workspace = self._prepare_workspace_dirs(repo_id)
        source_dir = workspace / "source"
        timeout = max(60, self.settings.git_timeout_seconds * 6)

        if (source_dir / ".git").exists():
            try:
                subprocess.run(
                    ["git", "pull", "--ff-only"],
                    cwd=str(source_dir),
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                pass
        else:
            if source_dir.exists():
                import shutil

                shutil.rmtree(source_dir, ignore_errors=True)
            try:
                completed = subprocess.run(
                    ["git", "clone", "--depth", "1", "--", clone_url, str(source_dir)],
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise InvalidRepositoryPathError(
                    f"Failed to clone GitHub repository '{clone_url}': {exc}",
                    details={"github_url": clone_url},
                ) from exc

            if completed.returncode != 0:
                err_msg = (completed.stderr or completed.stdout or "git clone failed").strip()
                raise InvalidRepositoryPathError(
                    f"Failed to clone repository '{clone_url}': {err_msg}",
                    details={"github_url": clone_url},
                )

        canonical_root = source_dir.resolve()
        git_root, commit_sha = detect_git_metadata(canonical_root, self.settings.git_timeout_seconds)
        repo_db = self._repo_db(repo_id)
        existing = repo_db.get_repository(repo_id) or self.catalog_db.get_repository(repo_id)
        now = utc_now()
        record = RepositoryRecord(
            id=repo_id,
            name=repo_name,
            root_path=str(canonical_root),
            git_root=git_root,
            commit_sha=commit_sha,
            active_snapshot_id=existing.active_snapshot_id if existing else None,
            index_status=existing.index_status if existing else IndexStatus.PENDING,
            created_at=existing.created_at if existing else now,
            updated_at=now,
        )
        self.catalog_db.save_repository(record)
        repo_db.save_repository(record)
        return record

    def scan_and_save_inventory(self, repository_id: str) -> tuple[FileInventory, list[StoredFileRecord]]:
        """Scan a registered repository's files and persist the inventory into SQLite."""
        repo = self.get_repository(repository_id)
        repo_db = self._repo_db(repository_id)
        authoritative = repo_db.get_repository(repository_id) or repo
        git_root, commit_sha = detect_git_metadata(Path(authoritative.root_path), self.settings.git_timeout_seconds)

        inventory = self.scanner.scan(
            repository_id=authoritative.id,
            root_path=Path(authoritative.root_path),
            commit_sha=commit_sha,
        )

        updated_repo = authoritative.model_copy(
            update={
                "git_root": git_root,
                "commit_sha": commit_sha,
                "updated_at": utc_now(),
            }
        )
        repo_db.save_repository(updated_repo)
        self.catalog_db.save_repository(updated_repo)
        stored_files = repo_db.save_file_inventory(repository_id, inventory.eligible_files)
        return inventory, stored_files

    def get_repository(self, repository_id: str) -> RepositoryRecord:
        """Retrieve a registered repository by ID from SQLite."""
        repo_db_path = self.settings.get_repository_db_path(repository_id)
        if repo_db_path.exists():
            live_repo = self._repo_db(repository_id).get_repository(repository_id)
            if live_repo is not None:
                return live_repo
        catalog_repo = self.catalog_db.get_repository(repository_id)
        if catalog_repo is None:
            raise RepositoryNotFoundError(
                f"Repository '{repository_id}' is not registered.",
                details={"repository_id": repository_id},
            )
        return catalog_repo

    def list_repositories(self) -> list[RepositoryRecord]:
        """List all registered repositories from SQLite."""
        return self.catalog_db.list_repositories()

    def get_file_inventory(self, repository_id: str) -> list[StoredFileRecord]:
        """Retrieve the persisted file inventory for a registered repository."""
        self.get_repository(repository_id)
        return self._repo_db(repository_id).get_file_inventory(repository_id)
