"""Incremental file parser using per-repository content-hash cache for exact graph parity."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from repomind.config import Settings
from repomind.contracts import ParsedFileResult, ScannedFile, StoredFileRecord
from repomind.parser.python_parser import PythonParser


@dataclass(slots=True)
class IncrementalParseBatch:
    """Combined parsed results from freshly re-parsed changed files and cached unchanged files."""

    parsed_files: list[ParsedFileResult]
    reparsed_paths: list[str]
    cached_paths: list[str]
    previous_parsed_by_path: dict[str, ParsedFileResult]


class IncrementalIndexer:
    """Re-parses only modified/added Python files while keeping cached ParsedFileResults."""

    def __init__(self, settings: Settings, parser: PythonParser | None = None) -> None:
        self.settings = settings
        self.parser = parser or PythonParser()

    def _cache_dir(self, repository_id: str) -> Path:
        cache_dir = self.settings.get_repository_workspace(repository_id) / "cache" / "parsed"
        cache_dir.mkdir(parents=True, exist_ok=True)
        return cache_dir

    @staticmethod
    def _cache_key(file_path: str, content_hash: str) -> str:
        return hashlib.sha256(f"{file_path}:{content_hash}".encode("utf-8")).hexdigest()[:32]

    def load_cached(self, repository_id: str, file_path: str, content_hash: str) -> ParsedFileResult | None:
        """Load a cached ParsedFileResult matching (file_path, content_hash), or None."""
        cache_file = self._cache_dir(repository_id) / f"{self._cache_key(file_path, content_hash)}.json"
        if not cache_file.is_file():
            return None
        try:
            return ParsedFileResult.model_validate_json(cache_file.read_text(encoding="utf-8"))
        except Exception:
            return None

    def save_cached(self, repository_id: str, content_hash: str, parsed: ParsedFileResult) -> None:
        """Persist a ParsedFileResult to the repository's local cache."""
        cache_file = self._cache_dir(repository_id) / f"{self._cache_key(parsed.file_path, content_hash)}.json"
        cache_file.write_text(parsed.model_dump_json(), encoding="utf-8")

    def prepare_parsed_files(
        self,
        *,
        repository_id: str,
        repo_root: Path,
        eligible_files: Sequence[ScannedFile],
        previous_files: Sequence[StoredFileRecord],
    ) -> IncrementalParseBatch:
        """Re-parse changed/new Python files and reuse cached results for unchanged files."""
        prev_hash_by_path = {f.path: f.content_hash for f in previous_files}
        previous_parsed_by_path: dict[str, ParsedFileResult] = {}
        for prev in previous_files:
            if prev.processable and prev.language == "python":
                cached_prev = self.load_cached(repository_id, prev.path, prev.content_hash)
                if cached_prev is not None:
                    previous_parsed_by_path[prev.path] = cached_prev

        parsed_files: list[ParsedFileResult] = []
        reparsed_paths: list[str] = []
        cached_paths: list[str] = []
        root = Path(repo_root)

        for entry in eligible_files:
            if not entry.processable or entry.language != "python":
                continue

            is_unchanged = prev_hash_by_path.get(entry.path) == entry.content_hash
            if is_unchanged:
                cached = self.load_cached(repository_id, entry.path, entry.content_hash)
                if cached is not None:
                    parsed_files.append(cached)
                    cached_paths.append(entry.path)
                    continue

            parsed = self.parser.parse_file(
                root / Path(entry.path),
                relative_path=entry.path,
                repository_id=repository_id,
            )
            self.save_cached(repository_id, entry.content_hash, parsed)
            parsed_files.append(parsed)
            reparsed_paths.append(entry.path)

        return IncrementalParseBatch(
            parsed_files=parsed_files,
            reparsed_paths=sorted(reparsed_paths),
            cached_paths=sorted(cached_paths),
            previous_parsed_by_path=previous_parsed_by_path,
        )
