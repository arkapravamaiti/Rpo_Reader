"""Extract import and from-import statements from a Python AST."""

from __future__ import annotations

import ast

from repomind.contracts import ExtractedImport


class ImportExtractor:
    """Extracts import statements while preserving lexical scope and relative import levels."""

    def extract(
        self,
        tree: ast.Module,
        *,
        file_path: str,
        module_name: str,
    ) -> list[ExtractedImport]:
        """Walk the AST and return all ExtractedImport statements in source order."""
        imports: list[ExtractedImport] = []
        scope_stack: list[str] = [module_name]

        def _visit(node: ast.AST) -> None:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append(
                        ExtractedImport(
                            file_path=file_path,
                            module=None,
                            name=alias.name,
                            alias=alias.asname,
                            level=0,
                            is_from=False,
                            is_star=False,
                            scope_qualified_name=scope_stack[-1],
                            line=node.lineno,
                            end_line=node.end_lineno or node.lineno,
                        )
                    )
                return

            if isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    imports.append(
                        ExtractedImport(
                            file_path=file_path,
                            module=node.module,
                            name=alias.name,
                            alias=alias.asname,
                            level=node.level,
                            is_from=True,
                            is_star=alias.name == "*",
                            scope_qualified_name=scope_stack[-1],
                            line=node.lineno,
                            end_line=node.end_lineno or node.lineno,
                        )
                    )
                return

            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                scope_stack.append(f"{scope_stack[-1]}.{node.name}")
                try:
                    for stmt in node.body:
                        _visit(stmt)
                finally:
                    scope_stack.pop()
                return

            for child in ast.iter_child_nodes(node):
                _visit(child)

        for stmt in tree.body:
            _visit(stmt)

        return imports
