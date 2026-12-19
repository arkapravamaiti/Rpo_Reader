"""Common LanguageAnalyzer protocol and registry dispatching per file language."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import Literal, Protocol

from repomind.contracts import (
    ParseErrorRecord,
    ParsedFileResult,
    ParseStatus,
    ScannedFile,
    StoredFileRecord,
)

AnalyzerCapability = Literal["deep_ast", "structural"]


class LanguageAnalyzer(Protocol):
    """Unified interface for isolating per-language source parsing."""

    language: str
    extensions: tuple[str, ...]
    capability: AnalyzerCapability

    def parse_source(
        self,
        source: str,
        *,
        file_path: str,
        repository_id: str = "local",
    ) -> ParsedFileResult:
        """Parse source text into a unified ParsedFileResult."""

    def parse_file(
        self,
        disk_path: Path,
        *,
        relative_path: str,
        repository_id: str = "local",
    ) -> ParsedFileResult:
        """Read and parse a file from disk into a unified ParsedFileResult."""


class LanguageAnalyzerRegistry:
    """Maintains isolated language analyzers keyed by language and file extension."""

    def __init__(self) -> None:
        self._by_language: dict[str, LanguageAnalyzer] = {}
        self._by_extension: dict[str, LanguageAnalyzer] = {}

    def register(self, analyzer: LanguageAnalyzer) -> None:
        """Register an analyzer instance for its language and suffixes."""
        self._by_language[analyzer.language] = analyzer
        for ext in analyzer.extensions:
            self._by_extension[ext.lower()] = analyzer

    def get_by_language(self, language: str) -> LanguageAnalyzer | None:
        return self._by_language.get(language)

    def get_for_file(self, file_path: str | Path) -> LanguageAnalyzer | None:
        suffix = PurePosixPath(str(file_path)).suffix.lower()
        return self._by_extension.get(suffix)

    def supported_languages(self) -> list[str]:
        return sorted(self._by_language.keys())

    def parse_repository_files(
        self,
        repo_root: Path,
        files: Sequence[ScannedFile | StoredFileRecord],
        *,
        repository_id: str = "local",
        languages: set[str] | None = None,
    ) -> list[ParsedFileResult]:
        """Dispatch eligible repository files to matching registered analyzers."""
        root = Path(repo_root)
        results: list[ParsedFileResult] = []
        for entry in files:
            analyzer = self.get_by_language(entry.language) or self.get_for_file(entry.path)
            if analyzer is None:
                continue
            if languages is not None and analyzer.language not in languages:
                continue
            disk_path = root / Path(entry.path)
            try:
                results.append(
                    analyzer.parse_file(
                        disk_path,
                        relative_path=entry.path,
                        repository_id=repository_id,
                    )
                )
            except Exception as exc:
                results.append(
                    ParsedFileResult(
                        file_path=entry.path,
                        module_name=PurePosixPath(entry.path).stem or entry.path,
                        parse_status=ParseStatus.FAILED,
                        parse_error=ParseErrorRecord(
                            file_path=entry.path,
                            error_type=type(exc).__name__,
                            message=str(exc),
                        ),
                    )
                )
        return results
