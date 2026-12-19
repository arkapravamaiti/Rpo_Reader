"""Python AST parser orchestrating symbol, import, and call extraction with fault isolation."""

from __future__ import annotations

import ast
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

from repomind.contracts import (
    ParseErrorRecord,
    ParsedFileResult,
    ParseStatus,
    ScannedFile,
    StoredFileRecord,
)
from repomind.parser.call_extractor import CallExtractor
from repomind.parser.import_extractor import ImportExtractor
from repomind.parser.symbol_extractor import SymbolExtractor
from repomind.parser.type_extractor import TypeAndReferenceExtractor


def derive_module_name(relative_path: str) -> str:
    """Convert a POSIX relative Python file path into a dotted module name."""
    posix = PurePosixPath(relative_path)
    parts = list(posix.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    if not parts:
        return posix.stem or "module"
    return ".".join(parts)


class PythonParser:
    """Parses Python source files into structured symbols, imports, calls, or parse errors."""

    def __init__(
        self,
        symbol_extractor: SymbolExtractor | None = None,
        import_extractor: ImportExtractor | None = None,
        call_extractor: CallExtractor | None = None,
        type_extractor: TypeAndReferenceExtractor | None = None,
    ) -> None:
        self.symbol_extractor = symbol_extractor or SymbolExtractor()
        self.import_extractor = import_extractor or ImportExtractor()
        self.call_extractor = call_extractor or CallExtractor()
        self.type_extractor = type_extractor or TypeAndReferenceExtractor()

    def parse_source(
        self,
        source: str,
        *,
        file_path: str,
        repository_id: str = "local",
    ) -> ParsedFileResult:
        """Parse Python source text into a ParsedFileResult without raising on syntax errors."""
        module_name = derive_module_name(file_path)
        try:
            tree = ast.parse(source, filename=file_path)
        except SyntaxError as exc:
            return ParsedFileResult(
                file_path=file_path,
                module_name=module_name,
                parse_status=ParseStatus.FAILED,
                parse_error=ParseErrorRecord(
                    file_path=file_path,
                    error_type=type(exc).__name__,
                    message=exc.msg or str(exc),
                    line=exc.lineno,
                    column=exc.offset,
                ),
            )
        except ValueError as exc:
            # e.g., source string containing null bytes
            return ParsedFileResult(
                file_path=file_path,
                module_name=module_name,
                parse_status=ParseStatus.FAILED,
                parse_error=ParseErrorRecord(
                    file_path=file_path,
                    error_type=type(exc).__name__,
                    message=str(exc),
                ),
            )

        symbols = self.symbol_extractor.extract(
            tree,
            source=source,
            file_path=file_path,
            module_name=module_name,
            repository_id=repository_id,
        )
        imports = self.import_extractor.extract(
            tree,
            file_path=file_path,
            module_name=module_name,
        )
        calls = self.call_extractor.extract(
            tree,
            file_path=file_path,
            module_name=module_name,
        )
        type_bindings, references = self.type_extractor.extract(
            tree,
            file_path=file_path,
            module_name=module_name,
        )

        return ParsedFileResult(
            file_path=file_path,
            module_name=module_name,
            parse_status=ParseStatus.PARSED,
            symbols=symbols,
            imports=imports,
            calls=calls,
            type_bindings=type_bindings,
            references=references,
        )

    def parse_file(
        self,
        disk_path: Path,
        *,
        relative_path: str,
        repository_id: str = "local",
    ) -> ParsedFileResult:
        """Read a Python file from disk and parse it, isolating encoding or I/O errors."""
        module_name = derive_module_name(relative_path)
        try:
            source = Path(disk_path).read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            return ParsedFileResult(
                file_path=relative_path,
                module_name=module_name,
                parse_status=ParseStatus.FAILED,
                parse_error=ParseErrorRecord(
                    file_path=relative_path,
                    error_type=type(exc).__name__,
                    message=str(exc),
                ),
            )

        return self.parse_source(
            source,
            file_path=relative_path,
            repository_id=repository_id,
        )

    def parse_repository_files(
        self,
        repo_root: Path,
        files: Sequence[ScannedFile | StoredFileRecord],
        *,
        repository_id: str = "local",
    ) -> list[ParsedFileResult]:
        """Parse all processable Python files in a repository inventory without crashing on failures."""
        root = Path(repo_root)
        results: list[ParsedFileResult] = []
        for entry in files:
            if not entry.processable or entry.language != "python":
                continue
            disk_path = root / Path(entry.path)
            results.append(
                self.parse_file(
                    disk_path,
                    relative_path=entry.path,
                    repository_id=repository_id,
                )
            )
        return results
