"""Extract lexical parameter/attribute/local type bindings and callable/type references from AST."""

from __future__ import annotations

import ast
import re

from repomind.contracts import ExtractedReference, TypeBindingRecord

_IDENT_EXTRACT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")
_SKIP_TYPE_NAMES = frozenset(
    {
        "None",
        "Any",
        "object",
        "str",
        "int",
        "float",
        "bool",
        "bytes",
        "list",
        "dict",
        "set",
        "tuple",
        "Sequence",
        "Mapping",
        "Iterable",
        "Iterator",
        "Callable",
        "Literal",
        "Union",
        "Optional",
        "Annotated",
        "TypeVar",
        "Final",
        "ClassVar",
        "Self",
        "Path",
    }
)


def _dotted_name(expr: ast.AST | None) -> str | None:
    """Return dotted attribute chain if expr is Name or Attribute chain, else None."""
    if expr is None:
        return None
    parts: list[str] = []
    cur: ast.AST = expr
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        parts.reverse()
        return ".".join(parts)
    return None


def _unwrap_annotation_type(ann: ast.expr | None) -> str | None:
    """Extract primary class/type expression from an annotation (handling X | None, Optional[X], Annotated[X, ...])."""
    if ann is None:
        return None

    direct = _dotted_name(ann)
    if direct is not None:
        return None if direct == "None" else direct

    if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
        # String forward reference like 'RepoMindService'
        text = ann.value.strip()
        if "|" in text:
            for part in text.split("|"):
                cleaned = part.strip()
                if cleaned and cleaned != "None":
                    return cleaned
        return text if _IDENT_EXTRACT_RE.fullmatch(text) and text != "None" else None

    if isinstance(ann, ast.BinOp) and isinstance(ann.op, ast.BitOr):
        left = _unwrap_annotation_type(ann.left)
        if left:
            return left
        return _unwrap_annotation_type(ann.right)

    if isinstance(ann, ast.Subscript):
        base = _dotted_name(ann.value)
        if base in {"Optional", "typing.Optional", "Annotated", "typing.Annotated", "ClassVar", "typing.ClassVar", "Final", "typing.Final"}:
            inner = ann.slice.elts[0] if isinstance(ann.slice, ast.Tuple) and ann.slice.elts else ann.slice
            return _unwrap_annotation_type(inner)
        if base in {"Union", "typing.Union"} and isinstance(ann.slice, ast.Tuple):
            for elt in ann.slice.elts:
                resolved = _unwrap_annotation_type(elt)
                if resolved:
                    return resolved

    return None


def _annotation_identifiers(ann: ast.expr | None) -> list[str]:
    """Collect candidate referenced symbol/type identifiers from a type annotation AST."""
    if ann is None:
        return []
    found: list[str] = []
    if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
        for match in _IDENT_EXTRACT_RE.findall(ann.value):
            if match not in _SKIP_TYPE_NAMES:
                found.append(match)
        return found

    dotted = _dotted_name(ann)
    if dotted is not None:
        return [] if dotted in _SKIP_TYPE_NAMES else [dotted]

    for child in ast.iter_child_nodes(ann):
        found.extend(_annotation_identifiers(child))
    return list(dict.fromkeys(found))


def _infer_value_type(
    value: ast.expr | None,
    local_types: dict[str, str],
) -> str | None:
    """Infer static type expression or deferred @ret:call marker from an assignment RHS."""
    if value is None:
        return None
    if isinstance(value, ast.Await):
        value = value.value
    if isinstance(value, ast.BoolOp) and isinstance(value.op, ast.Or):
        for candidate in value.values:
            inferred = _infer_value_type(candidate, local_types)
            if inferred:
                return inferred
        return None
    if isinstance(value, ast.Name):
        return local_types.get(value.id)
    if isinstance(value, ast.Call):
        callee = _dotted_name(value.func)
        if callee:
            return f"@call:{callee}"
    return None


class TypeAndReferenceExtractor:
    """Extracts static type bindings and non-call symbol references from Python ASTs."""

    def extract(
        self,
        tree: ast.Module,
        *,
        file_path: str,
        module_name: str,
    ) -> tuple[list[TypeBindingRecord], list[ExtractedReference]]:
        """Walk module AST and collect lexical type bindings and symbol references."""
        bindings: list[TypeBindingRecord] = []
        references: list[ExtractedReference] = []

        def _record_annotation_refs(expr: ast.expr | None, scope: str, line: int) -> None:
            for ref in _annotation_identifiers(expr):
                references.append(
                    ExtractedReference(
                        file_path=file_path,
                        scope_qualified_name=scope,
                        target_expression=ref,
                        ref_kind="annotation",
                        line=line,
                    )
                )

        def _record_call_refs(node: ast.AST, scope: str) -> None:
            if isinstance(node, ast.Call):
                for arg in node.args:
                    dotted = _dotted_name(arg)
                    if dotted:
                        references.append(
                            ExtractedReference(
                                file_path=file_path,
                                scope_qualified_name=scope,
                                target_expression=dotted,
                                ref_kind="callback_arg",
                                line=getattr(arg, "lineno", node.lineno),
                            )
                        )
                for kw in node.keywords:
                    dotted = _dotted_name(kw.value)
                    if dotted:
                        references.append(
                            ExtractedReference(
                                file_path=file_path,
                                scope_qualified_name=scope,
                                target_expression=dotted,
                                ref_kind="callback_arg",
                                line=getattr(kw.value, "lineno", node.lineno),
                            )
                        )

        def _visit_stmts(
            stmts: list[ast.stmt],
            scope: str,
            enclosing_class: str | None,
            local_types: dict[str, str],
        ) -> None:
            for stmt in stmts:
                if isinstance(stmt, ast.ClassDef):
                    class_scope = f"{scope}.{stmt.name}"
                    for dec in stmt.decorator_list:
                        dec_name = _dotted_name(dec.func if isinstance(dec, ast.Call) else dec)
                        if dec_name:
                            references.append(
                                ExtractedReference(
                                    file_path=file_path,
                                    scope_qualified_name=scope,
                                    target_expression=dec_name,
                                    ref_kind="decorator",
                                    line=dec.lineno,
                                )
                            )
                        _record_call_refs(dec, scope)
                    _visit_stmts(stmt.body, class_scope, class_scope, {})
                    continue

                if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    fn_scope = f"{scope}.{stmt.name}"
                    fn_locals: dict[str, str] = {}

                    for dec in stmt.decorator_list:
                        dec_name = _dotted_name(dec.func if isinstance(dec, ast.Call) else dec)
                        if dec_name:
                            references.append(
                                ExtractedReference(
                                    file_path=file_path,
                                    scope_qualified_name=scope,
                                    target_expression=dec_name,
                                    ref_kind="decorator",
                                    line=dec.lineno,
                                )
                            )
                        _record_call_refs(dec, scope)

                    all_args = list(stmt.args.posonlyargs) + list(stmt.args.args) + list(stmt.args.kwonlyargs)
                    if stmt.args.vararg:
                        all_args.append(stmt.args.vararg)
                    if stmt.args.kwarg:
                        all_args.append(stmt.args.kwarg)

                    for arg in all_args:
                        _record_annotation_refs(arg.annotation, scope, getattr(arg, "lineno", stmt.lineno))
                        if arg.arg in {"self", "cls"}:
                            continue
                        primary = _unwrap_annotation_type(arg.annotation)
                        if primary:
                            fn_locals[arg.arg] = primary
                            bindings.append(
                                TypeBindingRecord(
                                    scope_qualified_name=fn_scope,
                                    target_name=arg.arg,
                                    type_expression=primary,
                                    binding_kind="param",
                                    line=getattr(arg, "lineno", stmt.lineno),
                                )
                            )

                    _record_annotation_refs(stmt.returns, scope, stmt.lineno)
                    ret_primary = _unwrap_annotation_type(stmt.returns)
                    if ret_primary:
                        bindings.append(
                            TypeBindingRecord(
                                scope_qualified_name=scope,
                                target_name=stmt.name,
                                type_expression=ret_primary,
                                binding_kind="return_type",
                                line=stmt.lineno,
                            )
                        )

                    for default in stmt.args.defaults:
                        _record_call_refs(default, scope)
                    for kw_default in stmt.args.kw_defaults:
                        if kw_default is not None:
                            _record_call_refs(kw_default, scope)

                    _visit_stmts(stmt.body, fn_scope, enclosing_class, fn_locals)
                    continue

                # Scan non-def statements for assignments, annotations, and nested call args
                for sub in ast.walk(stmt):
                    if isinstance(sub, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                        continue
                    if isinstance(sub, ast.Call):
                        _record_call_refs(sub, scope)

                if isinstance(stmt, ast.AnnAssign):
                    _record_annotation_refs(stmt.annotation, scope, stmt.lineno)
                    primary = _unwrap_annotation_type(stmt.annotation) or _infer_value_type(stmt.value, local_types)
                    if primary:
                        if isinstance(stmt.target, ast.Name):
                            local_types[stmt.target.id] = primary
                            kind = "attr" if scope == enclosing_class else "local"
                            target_name = f"self.{stmt.target.id}" if scope == enclosing_class else stmt.target.id
                            bindings.append(
                                TypeBindingRecord(
                                    scope_qualified_name=scope,
                                    target_name=target_name,
                                    type_expression=primary,
                                    binding_kind=kind,
                                    line=stmt.lineno,
                                )
                            )
                        elif (
                            enclosing_class
                            and isinstance(stmt.target, ast.Attribute)
                            and isinstance(stmt.target.value, ast.Name)
                            and stmt.target.value.id in {"self", "cls"}
                        ):
                            bindings.append(
                                TypeBindingRecord(
                                    scope_qualified_name=enclosing_class,
                                    target_name=f"self.{stmt.target.attr}",
                                    type_expression=primary,
                                    binding_kind="attr",
                                    line=stmt.lineno,
                                )
                            )
                elif isinstance(stmt, ast.Assign):
                    inferred = _infer_value_type(stmt.value, local_types)
                    if inferred:
                        for tgt in stmt.targets:
                            if isinstance(tgt, ast.Name):
                                local_types[tgt.id] = inferred
                                bindings.append(
                                    TypeBindingRecord(
                                        scope_qualified_name=scope,
                                        target_name=tgt.id,
                                        type_expression=inferred,
                                        binding_kind="local",
                                        line=stmt.lineno,
                                    )
                                )
                            elif (
                                enclosing_class
                                and isinstance(tgt, ast.Attribute)
                                and isinstance(tgt.value, ast.Name)
                                and tgt.value.id in {"self", "cls"}
                            ):
                                bindings.append(
                                    TypeBindingRecord(
                                        scope_qualified_name=enclosing_class,
                                        target_name=f"self.{tgt.attr}",
                                        type_expression=inferred,
                                        binding_kind="attr",
                                        line=stmt.lineno,
                                    )
                                )
                elif isinstance(stmt, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try)):
                    # Walk nested compound blocks for assignments inside same scope
                    for field_name in ("body", "orelse", "finalbody"):
                        block = getattr(stmt, field_name, None)
                        if isinstance(block, list):
                            _visit_stmts(block, scope, enclosing_class, local_types)
                    handlers = getattr(stmt, "handlers", None)
                    if isinstance(handlers, list):
                        for h in handlers:
                            if getattr(h, "body", None):
                                _visit_stmts(h.body, scope, enclosing_class, local_types)

        _visit_stmts(tree.body, module_name, None, {})
        return (bindings, references)
