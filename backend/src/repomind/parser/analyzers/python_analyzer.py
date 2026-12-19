"""Python LanguageAnalyzer wrapping PythonParser for full deep AST extraction."""

from __future__ import annotations

from pathlib import Path

from repomind.contracts import ParsedFileResult
from repomind.parser.analyzers.base import AnalyzerCapability
from repomind.parser.python_parser import PythonParser


class PythonLanguageAnalyzer:
    """Deep AST Python analyzer preserving full symbol, import, call, and type resolution."""

    language: str = "python"
    extensions: tuple[str, ...] = (".py",)
    capability: AnalyzerCapability = "deep_ast"

    def __init__(self, parser: PythonParser | None = None) -> None:
        self._parser = parser or PythonParser()

    def parse_source(
        self,
        source: str,
        *,
        file_path: str,
        repository_id: str = "local",
    ) -> ParsedFileResult:
        return self._parser.parse_source(
            source,
            file_path=file_path,
            repository_id=repository_id,
        )

    def parse_file(
        self,
        disk_path: Path,
        *,
        relative_path: str,
        repository_id: str = "local",
    ) -> ParsedFileResult:
        return self._parser.parse_file(
            disk_path,
            relative_path=relative_path,
            repository_id=repository_id,
        )
