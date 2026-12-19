"""Extract function and method call expressions with source locations from a Python AST."""

from __future__ import annotations

import ast

from repomind.contracts import ExtractedCall


def _extract_attribute_chain(expr: ast.expr) -> list[str] | None:
    """Return dotted parts if expr is a static Name or nested Attribute chain, else None."""
    parts: list[str] = []
    current: ast.expr = expr
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
        parts.reverse()
        return parts
    return None


def _classify_callee(func_expr: ast.expr) -> tuple[str, str | None, str | None, bool]:
    """Return (callee_expression, receiver, callee_name, is_dynamic) for a Call.func node."""
    if isinstance(func_expr, ast.Name):
        return (func_expr.id, None, func_expr.id, False)

    chain = _extract_attribute_chain(func_expr)
    if chain is not None:
        callee_expression = ".".join(chain)
        receiver = ".".join(chain[:-1]) if len(chain) > 1 else None
        callee_name = chain[-1]
        return (callee_expression, receiver, callee_name, False)

    if isinstance(func_expr, ast.Attribute):
        if (
            isinstance(func_expr.value, ast.Call)
            and isinstance(func_expr.value.func, ast.Name)
            and func_expr.value.func.id == "super"
        ):
            return (f"super().{func_expr.attr}", "super", func_expr.attr, False)
        if isinstance(func_expr.value, ast.Call):
            ctor_chain = _extract_attribute_chain(func_expr.value.func)
            if ctor_chain is not None:
                ctor_expr = ".".join(ctor_chain)
                return (f"{ctor_expr}().{func_expr.attr}", f"@call:{ctor_expr}", func_expr.attr, False)
        if isinstance(func_expr.value, ast.Constant) and isinstance(func_expr.value.value, (str, bytes)):
            return (ast.unparse(func_expr), "<literal>", func_expr.attr, False)
        # Dynamic receiver such as items[0].run()
        return (ast.unparse(func_expr), None, func_expr.attr, True)

    return (ast.unparse(func_expr), None, None, True)


class CallExtractor:
    """Extracts call expressions and attributes each call to its lexical caller scope."""

    def extract(
        self,
        tree: ast.Module,
        *,
        file_path: str,
        module_name: str,
    ) -> list[ExtractedCall]:
        """Walk the AST and return ExtractedCall records in source order."""
        calls: list[ExtractedCall] = []
        scope_stack: list[str] = [module_name]

        def _visit_expr_or_non_scope(node: ast.AST) -> None:
            if isinstance(node, ast.Call):
                callee_expression, receiver, callee_name, is_dynamic = _classify_callee(node.func)
                calls.append(
                    ExtractedCall(
                        file_path=file_path,
                        caller_qualified_name=scope_stack[-1],
                        callee_expression=callee_expression,
                        receiver=receiver,
                        callee_name=callee_name,
                        is_dynamic=is_dynamic,
                        line=node.lineno,
                        end_line=node.end_lineno or node.lineno,
                        col_offset=node.col_offset,
                    )
                )

            if isinstance(node, ast.ClassDef):
                # Decorators, bases, and keywords execute in the enclosing scope
                for dec in node.decorator_list:
                    _visit_expr_or_non_scope(dec)
                for base in node.bases:
                    _visit_expr_or_non_scope(base)
                for kw in node.keywords:
                    _visit_expr_or_non_scope(kw)

                scope_stack.append(f"{scope_stack[-1]}.{node.name}")
                try:
                    for stmt in node.body:
                        _visit_expr_or_non_scope(stmt)
                finally:
                    scope_stack.pop()
                return

            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                # Decorators, argument defaults, and annotations execute in the enclosing scope
                for dec in node.decorator_list:
                    _visit_expr_or_non_scope(dec)
                for default in node.args.defaults:
                    _visit_expr_or_non_scope(default)
                for kw_default in node.args.kw_defaults:
                    if kw_default is not None:
                        _visit_expr_or_non_scope(kw_default)
                if node.returns is not None:
                    _visit_expr_or_non_scope(node.returns)

                scope_stack.append(f"{scope_stack[-1]}.{node.name}")
                try:
                    for stmt in node.body:
                        _visit_expr_or_non_scope(stmt)
                finally:
                    scope_stack.pop()
                return

            for child in ast.iter_child_nodes(node):
                _visit_expr_or_non_scope(child)

        for stmt in tree.body:
            _visit_expr_or_non_scope(stmt)

        return calls
