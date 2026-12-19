"""Honest structural analyzers for TypeScript, JavaScript, Java, and Go source files.

These extractors intentionally emit structural symbols (classes, interfaces/structs, functions,
and imports) without inventing dynamic runtime call graphs.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path, PurePosixPath

from repomind.contracts import (
    ExtractedImport,
    ExtractedSymbol,
    ParseErrorRecord,
    ParsedFileResult,
    ParseStatus,
    SymbolType,
)
from repomind.parser.analyzers.base import AnalyzerCapability
from repomind.parser.symbol_extractor import build_symbol_id


def _hash_slice(lines: list[str], start: int, end: int) -> str:
    payload = "\n".join(lines[max(0, start - 1) : end]).encode("utf-8")
    return f"sha256:{hashlib.sha256(payload).hexdigest()}"


def _derive_generic_module(file_path: str) -> str:
    posix = PurePosixPath(file_path)
    parts = list(posix.with_suffix("").parts)
    return ".".join(parts) if parts else posix.stem


class _BaseStructuralAnalyzer:
    """Shared disk-reading and fault-isolation base for structural regex extractors."""

    language: str = "other"
    extensions: tuple[str, ...] = ()
    capability: AnalyzerCapability = "structural"

    def parse_file(
        self,
        disk_path: Path,
        *,
        relative_path: str,
        repository_id: str = "local",
    ) -> ParsedFileResult:
        mod = _derive_generic_module(relative_path)
        try:
            source = Path(disk_path).read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            return ParsedFileResult(
                file_path=relative_path,
                module_name=mod,
                parse_status=ParseStatus.FAILED,
                parse_error=ParseErrorRecord(
                    file_path=relative_path,
                    error_type=type(exc).__name__,
                    message=str(exc),
                ),
            )
        return self.parse_source(source, file_path=relative_path, repository_id=repository_id)

    def parse_source(
        self,
        source: str,
        *,
        file_path: str,
        repository_id: str = "local",
    ) -> ParsedFileResult:
        raise NotImplementedError


class TypeScriptAnalyzer(_BaseStructuralAnalyzer):
    """Structural symbol & import extractor for TypeScript (.ts, .tsx)."""

    language = "typescript"
    extensions = (".ts", ".tsx")

    _IMPORT_RE = re.compile(r"""^\s*import\s+(?:.+?\s+from\s+)?['"]([^'"]+)['"]""")
    _CLASS_RE = re.compile(r"^\s*(?:export\s+)?(?:abstract\s+)?(?:class|interface)\s+([A-Za-z_][A-Za-z0-9_]*)")
    _FN_RE = re.compile(
        r"^\s*(?:export\s+)?(?:default\s+)?(?:(async)\s+)?function\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]*)\)"
    )
    _ARROW_RE = re.compile(
        r"^\s*(?:export\s+)?(?:const|let)\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?:(async)\s+)?\(([^)]*)\)\s*(?::[^=]*)?=>"
    )

    def parse_source(
        self,
        source: str,
        *,
        file_path: str,
        repository_id: str = "local",
    ) -> ParsedFileResult:
        mod = _derive_generic_module(file_path)
        lines = source.splitlines()
        symbols: list[ExtractedSymbol] = []
        imports: list[ExtractedImport] = []

        for idx, line in enumerate(lines, start=1):
            if m_imp := self._IMPORT_RE.match(line):
                mod_spec = m_imp.group(1)
                imports.append(
                    ExtractedImport(
                        file_path=file_path,
                        module=mod_spec,
                        name=mod_spec.split("/")[-1] or mod_spec,
                        is_from=True,
                        scope_qualified_name=mod,
                        line=idx,
                        end_line=idx,
                    )
                )
            elif m_cls := self._CLASS_RE.match(line):
                name = m_cls.group(1)
                qname = f"{mod}.{name}"
                symbols.append(
                    ExtractedSymbol(
                        id=build_symbol_id(repository_id, file_path, qname, SymbolType.CLASS),
                        file_path=file_path,
                        qualified_name=qname,
                        name=name,
                        symbol_type=SymbolType.CLASS,
                        signature=line.strip().rstrip("{").strip(),
                        start_line=idx,
                        end_line=idx,
                        content_hash=_hash_slice(lines, idx, idx),
                    )
                )
            elif m_fn := (self._FN_RE.match(line) or self._ARROW_RE.match(line)):
                is_async = bool(m_fn.group(1)) if m_fn.re is self._FN_RE else bool(m_fn.group(2))
                name = m_fn.group(2) if m_fn.re is self._FN_RE else m_fn.group(1)
                sym_type = SymbolType.ASYNC_FUNCTION if is_async else SymbolType.FUNCTION
                qname = f"{mod}.{name}"
                symbols.append(
                    ExtractedSymbol(
                        id=build_symbol_id(repository_id, file_path, qname, sym_type),
                        file_path=file_path,
                        qualified_name=qname,
                        name=name,
                        symbol_type=sym_type,
                        signature=line.strip().rstrip("{").strip(),
                        is_async=is_async,
                        start_line=idx,
                        end_line=idx,
                        content_hash=_hash_slice(lines, idx, idx),
                    )
                )

        return ParsedFileResult(
            file_path=file_path,
            module_name=mod,
            parse_status=ParseStatus.PARSED,
            symbols=symbols,
            imports=imports,
        )


class JavaScriptAnalyzer(TypeScriptAnalyzer):
    """Structural symbol & import extractor for JavaScript (.js, .jsx, .mjs, .cjs)."""

    language = "javascript"
    extensions = (".js", ".jsx", ".mjs", ".cjs")


class JavaAnalyzer(_BaseStructuralAnalyzer):
    """Structural class, interface, method, and import extractor for Java (.java)."""

    language = "java"
    extensions = (".java",)

    _IMPORT_RE = re.compile(r"^\s*import\s+(?:static\s+)?([A-Za-z0-9_.*]+)\s*;")
    _CLASS_RE = re.compile(
        r"^\s*(?:public|protected|private)?\s*(?:abstract|final|static)?\s*(?:class|interface|enum|record)\s+([A-Za-z_][A-Za-z0-9_]*)"
    )
    _METHOD_RE = re.compile(
        r"^\s*(?:public|protected|private)\s+(?:static\s+)?(?:final\s+)?(?:[A-Za-z0-9_<>\[\], ?]+)\s+([a-zA-Z_][A-Za-z0-9_]*)\s*\(([^)]*)\)"
    )

    def parse_source(
        self,
        source: str,
        *,
        file_path: str,
        repository_id: str = "local",
    ) -> ParsedFileResult:
        mod = _derive_generic_module(file_path)
        lines = source.splitlines()
        symbols: list[ExtractedSymbol] = []
        imports: list[ExtractedImport] = []
        current_class: str | None = None

        for idx, line in enumerate(lines, start=1):
            if m_imp := self._IMPORT_RE.match(line):
                full_imp = m_imp.group(1)
                imports.append(
                    ExtractedImport(
                        file_path=file_path,
                        module=full_imp.rsplit(".", 1)[0] if "." in full_imp else None,
                        name=full_imp.split(".")[-1],
                        is_from="." in full_imp,
                        scope_qualified_name=mod,
                        line=idx,
                        end_line=idx,
                    )
                )
            elif m_cls := self._CLASS_RE.match(line):
                cls_name = m_cls.group(1)
                current_class = cls_name
                qname = f"{mod}.{cls_name}"
                symbols.append(
                    ExtractedSymbol(
                        id=build_symbol_id(repository_id, file_path, qname, SymbolType.CLASS),
                        file_path=file_path,
                        qualified_name=qname,
                        name=cls_name,
                        symbol_type=SymbolType.CLASS,
                        signature=line.strip().rstrip("{").strip(),
                        start_line=idx,
                        end_line=idx,
                        content_hash=_hash_slice(lines, idx, idx),
                    )
                )
            elif m_meth := self._METHOD_RE.match(line):
                m_name = m_meth.group(1)
                if m_name in {"if", "for", "while", "switch", "catch", "return"}:
                    continue
                parent_qname = f"{mod}.{current_class}" if current_class else None
                qname = f"{parent_qname}.{m_name}" if parent_qname else f"{mod}.{m_name}"
                sym_type = SymbolType.METHOD if current_class else SymbolType.FUNCTION
                symbols.append(
                    ExtractedSymbol(
                        id=build_symbol_id(repository_id, file_path, qname, sym_type),
                        file_path=file_path,
                        qualified_name=qname,
                        name=m_name,
                        symbol_type=sym_type,
                        parent_qualified_name=parent_qname,
                        parent_class=current_class,
                        signature=line.strip().rstrip("{").strip(),
                        start_line=idx,
                        end_line=idx,
                        content_hash=_hash_slice(lines, idx, idx),
                    )
                )

        return ParsedFileResult(
            file_path=file_path,
            module_name=mod,
            parse_status=ParseStatus.PARSED,
            symbols=symbols,
            imports=imports,
        )


class GoAnalyzer(_BaseStructuralAnalyzer):
    """Structural struct/interface, function/method, and import extractor for Go (.go)."""

    language = "go"
    extensions = (".go",)

    _IMPORT_SINGLE_RE = re.compile(r'^\s*import\s+(?:[A-Za-z_][A-Za-z0-9_]*\s+)?"([^"]+)"')
    _IMPORT_LINE_RE = re.compile(r'^\s*(?:[A-Za-z_][A-Za-z0-9_]*\s+)?"([^"]+)"')
    _TYPE_RE = re.compile(r"^\s*type\s+([A-Za-z_][A-Za-z0-9_]*)\s+(?:struct|interface)\b")
    _FUNC_RE = re.compile(r"^\s*func\s+(?:\([^)]+\)\s*)?([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]*)\)")

    def parse_source(
        self,
        source: str,
        *,
        file_path: str,
        repository_id: str = "local",
    ) -> ParsedFileResult:
        mod = _derive_generic_module(file_path)
        lines = source.splitlines()
        symbols: list[ExtractedSymbol] = []
        imports: list[ExtractedImport] = []
        in_import_block = False

        for idx, line in enumerate(lines, start=1):
            stripped = line.strip()
            if stripped.startswith("import ("):
                in_import_block = True
                continue
            if in_import_block:
                if stripped.startswith(")"):
                    in_import_block = False
                    continue
                if m_imp := self._IMPORT_LINE_RE.match(line):
                    pkg = m_imp.group(1)
                    imports.append(
                        ExtractedImport(
                            file_path=file_path,
                            module=pkg,
                            name=pkg.split("/")[-1],
                            scope_qualified_name=mod,
                            line=idx,
                            end_line=idx,
                        )
                    )
                continue

            if m_imp := self._IMPORT_SINGLE_RE.match(line):
                pkg = m_imp.group(1)
                imports.append(
                    ExtractedImport(
                        file_path=file_path,
                        module=pkg,
                        name=pkg.split("/")[-1],
                        scope_qualified_name=mod,
                        line=idx,
                        end_line=idx,
                    )
                )
            elif m_typ := self._TYPE_RE.match(line):
                t_name = m_typ.group(1)
                qname = f"{mod}.{t_name}"
                symbols.append(
                    ExtractedSymbol(
                        id=build_symbol_id(repository_id, file_path, qname, SymbolType.CLASS),
                        file_path=file_path,
                        qualified_name=qname,
                        name=t_name,
                        symbol_type=SymbolType.CLASS,
                        signature=stripped.rstrip("{").strip(),
                        start_line=idx,
                        end_line=idx,
                        content_hash=_hash_slice(lines, idx, idx),
                    )
                )
            elif m_fn := self._FUNC_RE.match(line):
                fn_name = m_fn.group(1)
                qname = f"{mod}.{fn_name}"
                symbols.append(
                    ExtractedSymbol(
                        id=build_symbol_id(repository_id, file_path, qname, SymbolType.FUNCTION),
                        file_path=file_path,
                        qualified_name=qname,
                        name=fn_name,
                        symbol_type=SymbolType.FUNCTION,
                        signature=stripped.rstrip("{").strip(),
                        start_line=idx,
                        end_line=idx,
                        content_hash=_hash_slice(lines, idx, idx),
                    )
                )

        return ParsedFileResult(
            file_path=file_path,
            module_name=mod,
            parse_status=ParseStatus.PARSED,
            symbols=symbols,
            imports=imports,
        )
