"""Repository file scanner producing deterministic inventories and SHA-256 hashes."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from repomind.config import Settings
from repomind.contracts import FileInventory, ScannedFile
from repomind.exceptions import InvalidRepositoryPathError, RepositoryLimitExceededError, ScanError
from repomind.ingestion.file_filter import FileFilter

_HASH_CHUNK_SIZE = 65_536
_PYTHON_EXTENSIONS = {".py"}
_KNOWN_LANGUAGES = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".java": "java",
    ".go": "go",
}


def compute_sha256(file_path: Path) -> str:
    """Compute a prefixed SHA-256 hex digest for a file without loading it fully into memory."""
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        while True:
            chunk = handle.read(_HASH_CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return f"sha256:{digest.hexdigest()}"


def detect_language(file_path: Path) -> tuple[str, bool]:
    """Return (language, processable) for an eligible non-binary file."""
    ext = file_path.suffix.lower()
    if ext in _PYTHON_EXTENSIONS:
        return ("python", True)
    return (_KNOWN_LANGUAGES.get(ext, "other"), False)


class RepositoryScanner:
    """Read-only recursive scanner that inventories eligible files in a local repository."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def scan(
        self,
        repository_id: str,
        root_path: Path,
        *,
        commit_sha: str | None = None,
    ) -> FileInventory:
        """Recursively scan root_path and return a deterministic FileInventory."""
        repo_root = Path(root_path)
        if not repo_root.exists() or not repo_root.is_dir():
            raise InvalidRepositoryPathError(
                f"Repository root does not exist or is not a directory: {repo_root}",
                details={"root_path": str(repo_root)},
            )

        resolved_root = repo_root.resolve()
        file_filter = FileFilter(resolved_root, self.settings)

        eligible_files: list[ScannedFile] = []
        seen_paths: set[str] = set()
        total_files_seen = 0
        skipped_count = 0
        total_size_bytes = 0

        def _walk_dir(current_dir: Path, rel_dir: str) -> None:
            nonlocal total_files_seen, skipped_count, total_size_bytes

            file_filter.load_gitignore_for_dir(current_dir, rel_dir)

            try:
                with os.scandir(current_dir) as entries:
                    sorted_entries = sorted(entries, key=lambda e: e.name)
            except OSError as exc:
                raise ScanError(
                    f"Failed to scan directory: {current_dir}",
                    details={"directory": str(current_dir), "error": str(exc)},
                ) from exc

            dirs_to_visit: list[tuple[Path, str]] = []

            for entry in sorted_entries:
                entry_path = Path(entry.path)
                rel_posix = f"{rel_dir}/{entry.name}" if rel_dir else entry.name

                try:
                    is_symlink = entry.is_symlink()
                    is_dir = entry.is_dir(follow_symlinks=False)
                except OSError:
                    skipped_count += 1
                    continue

                if is_dir or (is_symlink and entry_path.is_dir()):
                    decision = file_filter.evaluate_directory(entry_path, rel_posix)
                    if decision.included:
                        dirs_to_visit.append((entry_path, rel_posix))
                    continue

                total_files_seen += 1
                try:
                    size_bytes = entry.stat(follow_symlinks=False).st_size
                except OSError:
                    skipped_count += 1
                    continue

                decision = file_filter.evaluate_file(entry_path, rel_posix, size_bytes)
                if not decision.included:
                    skipped_count += 1
                    continue

                if rel_posix in seen_paths:
                    raise ScanError(
                        f"Duplicate relative path detected during scan: {rel_posix}",
                        details={"path": rel_posix},
                    )

                if len(eligible_files) + 1 > self.settings.max_files:
                    raise RepositoryLimitExceededError(
                        f"Repository exceeds maximum file limit of {self.settings.max_files}.",
                        details={"max_files": self.settings.max_files},
                    )

                if total_size_bytes + size_bytes > self.settings.max_repo_size_bytes:
                    raise RepositoryLimitExceededError(
                        f"Repository exceeds maximum total size limit of {self.settings.max_repo_size_bytes} bytes.",
                        details={"max_repo_size_bytes": self.settings.max_repo_size_bytes},
                    )

                try:
                    content_hash = compute_sha256(entry_path)
                except OSError as exc:
                    raise ScanError(
                        f"Failed to read file for hashing: {rel_posix}",
                        details={"path": rel_posix, "error": str(exc)},
                    ) from exc

                seen_paths.add(rel_posix)
                total_size_bytes += size_bytes
                language, processable = detect_language(entry_path)

                eligible_files.append(
                    ScannedFile(
                        path=rel_posix,
                        language=language,
                        size=size_bytes,
                        content_hash=content_hash,
                        processable=processable,
                    )
                )

            for sub_dir, sub_rel in dirs_to_visit:
                _walk_dir(sub_dir, sub_rel)

        _walk_dir(resolved_root, "")
        eligible_files.sort(key=lambda item: item.path)

        return FileInventory(
            repository_id=repository_id,
            root_path=str(resolved_root),
            commit_sha=commit_sha,
            total_files_seen=total_files_seen,
            eligible_files=eligible_files,
            skipped_count=skipped_count,
            total_size_bytes=total_size_bytes,
        )
