"""Extract classes, functions, async functions, and methods from a Python AST."""

from __future__ import annotations

import ast
import hashlib
from collections import defaultdict

from repomind.contracts import ExtractedSymbol, SymbolType


def build_symbol_id(
    repository_id: str,
    file_path: str,
    qualified_name: str,
    symbol_type: SymbolType,
    occurrence: int = 0,
) -> str:
    """Create a stable symbol ID independent of line numbers.

    Uses a structural occurrence counter to disambiguate duplicate nested symbol names.
    """
    raw = f"{repository_id}:{file_path}:{qualified_name}:{symbol_type.value}:{occurrence}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return f"sym-{digest}"


def _format_arg(arg: ast.arg, default: ast.expr | None = None, prefix: str = "") -> str:
    """Format a single AST function argument with optional type annotation and default."""
    text = f"{prefix}{arg.arg}"
    if arg.annotation is not None:
        text += f": {ast.unparse(arg.annotation)}"
    if default is not None:
        text += f" = {ast.unparse(default)}"
    return text


def _build_function_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """Construct a clean, normalized signature string for a function or method."""
    args = node.args
    parts: list[str] = []

    positional = list(args.posonlyargs) + list(args.args)
    num_defaults = len(args.defaults)
    default_offset = len(positional) - num_defaults

    for idx, arg in enumerate(positional):
        default = args.defaults[idx - default_offset] if idx >= default_offset else None
        parts.append(_format_arg(arg, default))
        if args.posonlyargs and idx == len(args.posonlyargs) - 1:
            parts.append("/")

    if args.vararg is not None:
        parts.append(_format_arg(args.vararg, prefix="*"))
    elif args.kwonlyargs:
        parts.append("*")

    for kw_arg, kw_default in zip(args.kwonlyargs, args.kw_defaults):
        parts.append(_format_arg(kw_arg, kw_default))

    if args.kwarg is not None:
        parts.append(_format_arg(args.kwarg, prefix="**"))

    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    signature = f"{prefix} {node.name}({', '.join(parts)})"
    if node.returns is not None:
        signature += f" -> {ast.unparse(node.returns)}"
    return signature


def _build_class_signature(node: ast.ClassDef, bases: list[str]) -> str:
    """Construct a normalized class header signature."""
    if bases:
        return f"class {node.name}({', '.join(bases)})"
    return f"class {node.name}"


def _compute_symbol_hash(
    source_lines: list[str],
    start_line: int,
    end_line: int,
    decorators: list[str],
) -> str:
    """Compute SHA-256 hash over decorators and the symbol's source slice."""
    slice_lines = source_lines[max(0, start_line - 1) : end_line]
    payload = "\n".join([*decorators, *slice_lines]).encode("utf-8")
    return f"sha256:{hashlib.sha256(payload).hexdigest()}"


class SymbolExtractor:
    """Extracts classes, functions, async functions, and methods from a Python AST."""

    def extract(
        self,
        tree: ast.Module,
        *,
        source: str,
        file_path: str,
        module_name: str,
        repository_id: str = "local",
    ) -> list[ExtractedSymbol]:
        """Traverse the AST and return extracted symbols in source order."""
        source_lines = source.splitlines()
        symbols: list[ExtractedSymbol] = []
        occurrence_counts: dict[tuple[str, SymbolType], int] = defaultdict(int)

        def _visit_body(
            stmts: list[ast.stmt],
            *,
            scope_prefix: str,
            enclosing_kind: str,  # "module" | "class" | "function"
            enclosing_class_name: str | None,
            parent_qualified_name: str | None,
        ) -> None:
            for stmt in stmts:
                if isinstance(stmt, ast.ClassDef):
                    qual_name = f"{scope_prefix}.{stmt.name}"
                    bases = [ast.unparse(base) for base in stmt.bases]
                    decorators = [ast.unparse(dec) for dec in stmt.decorator_list]
                    start_line = stmt.lineno
                    end_line = stmt.end_lineno or stmt.lineno

                    key = (qual_name, SymbolType.CLASS)
                    occurrence = occurrence_counts[key]
                    occurrence_counts[key] += 1

                    symbols.append(
                        ExtractedSymbol(
                            id=build_symbol_id(
                                repository_id,
                                file_path,
                                qual_name,
                                SymbolType.CLASS,
                                occurrence,
                            ),
                            file_path=file_path,
                            qualified_name=qual_name,
                            name=stmt.name,
                            symbol_type=SymbolType.CLASS,
                            signature=_build_class_signature(stmt, bases),
                            parent_qualified_name=parent_qualified_name,
                            parent_class=enclosing_class_name if enclosing_kind == "class" else None,
                            bases=bases,
                            decorators=decorators,
                            is_async=False,
                            start_line=start_line,
                            end_line=end_line,
                            content_hash=_compute_symbol_hash(source_lines, start_line, end_line, decorators),
                        )
                    )

                    _visit_body(
                        stmt.body,
                        scope_prefix=qual_name,
                        enclosing_kind="class",
                        enclosing_class_name=stmt.name,
                        parent_qualified_name=qual_name,
                    )

                elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    is_async = isinstance(stmt, ast.AsyncFunctionDef)
                    if enclosing_kind == "class":
                        symbol_type = SymbolType.ASYNC_METHOD if is_async else SymbolType.METHOD
                        parent_class = enclosing_class_name
                    else:
                        symbol_type = SymbolType.ASYNC_FUNCTION if is_async else SymbolType.FUNCTION
                        parent_class = None

                    qual_name = f"{scope_prefix}.{stmt.name}"
                    decorators = [ast.unparse(dec) for dec in stmt.decorator_list]
                    start_line = stmt.lineno
                    end_line = stmt.end_lineno or stmt.lineno

                    key = (qual_name, symbol_type)
                    occurrence = occurrence_counts[key]
                    occurrence_counts[key] += 1

                    symbols.append(
                        ExtractedSymbol(
                            id=build_symbol_id(
                                repository_id,
                                file_path,
                                qual_name,
                                symbol_type,
                                occurrence,
                            ),
                            file_path=file_path,
                            qualified_name=qual_name,
                            name=stmt.name,
                            symbol_type=symbol_type,
                            signature=_build_function_signature(stmt),
                            parent_qualified_name=parent_qualified_name,
                            parent_class=parent_class,
                            bases=[],
                            decorators=decorators,
                            is_async=is_async,
                            start_line=start_line,
                            end_line=end_line,
                            content_hash=_compute_symbol_hash(source_lines, start_line, end_line, decorators),
                        )
                    )

                    _visit_body(
                        stmt.body,
                        scope_prefix=qual_name,
                        enclosing_kind="function",
                        enclosing_class_name=None,
                        parent_qualified_name=qual_name,
                    )
                else:
                    # Recurse into compound control-flow statements (if, try, with, for, while, match)
                    for child in ast.iter_child_nodes(stmt):
                        if isinstance(child, ast.stmt):
                            _visit_body(
                                [child],
                                scope_prefix=scope_prefix,
                                enclosing_kind=enclosing_kind,
                                enclosing_class_name=enclosing_class_name,
                                parent_qualified_name=parent_qualified_name,
                            )

        _visit_body(
            tree.body,
            scope_prefix=module_name,
            enclosing_kind="module",
            enclosing_class_name=None,
            parent_qualified_name=None,
        )
        return symbols
