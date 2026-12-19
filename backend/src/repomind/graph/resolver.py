"""Resolve parsed Python imports, calls, inheritance, callbacks, and tests into typed graph edges."""

from __future__ import annotations

import builtins
import hashlib
import sys
from collections import defaultdict, deque
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

from repomind.contracts import (
    ExtractedCall,
    ExtractedImport,
    ExtractedSymbol,
    GraphEdge,
    GraphNode,
    ParsedFileResult,
    ParseStatus,
    RelationshipType,
    ResolutionType,
    ResolvedGraph,
    SymbolType,
)

_BUILTIN_FUNCTIONS: frozenset[str] = frozenset(dir(builtins)) | frozenset(
    {"print", "len", "range", "enumerate", "zip", "sorted", "reversed", "min", "max", "sum", "any", "all", "round", "isinstance", "issubclass", "callable", "iter", "next", "super", "open", "id", "hash", "repr", "type"}
)
_CONTAINER_METHODS: frozenset[str] = frozenset(
    {
        "append",
        "extend",
        "insert",
        "pop",
        "remove",
        "clear",
        "copy",
        "count",
        "index",
        "sort",
        "reverse",
        "get",
        "items",
        "keys",
        "values",
        "update",
        "setdefault",
        "popitem",
        "add",
        "discard",
        "union",
        "intersection",
        "difference",
        "strip",
        "lstrip",
        "rstrip",
        "split",
        "rsplit",
        "splitlines",
        "join",
        "replace",
        "lower",
        "upper",
        "title",
        "startswith",
        "endswith",
        "format",
        "encode",
        "decode",
        "isdigit",
        "isalpha",
        "isalnum",
        "isnumeric",
        "find",
        "rfind",
    }
)
_DYNAMIC_BUILTINS: frozenset[str] = frozenset({"getattr", "setattr", "delattr", "eval", "exec", "__import__"})
_STDLIB_MODULES: frozenset[str] = getattr(sys, "stdlib_module_names", frozenset())


def _is_test_file(file_path: str) -> bool:
    """Return True if the file path follows standard Python test layout conventions."""
    posix = PurePosixPath(file_path)
    name = posix.name
    if name.startswith("test_") or name.endswith("_test.py"):
        return True
    return any(part in {"tests", "test"} for part in posix.parts[:-1])


def _is_test_symbol(symbol: ExtractedSymbol) -> bool:
    """Return True if a symbol is a test function or test method inside a test file."""
    if not _is_test_file(symbol.file_path):
        return False
    return symbol.symbol_type in (
        SymbolType.FUNCTION,
        SymbolType.ASYNC_FUNCTION,
        SymbolType.METHOD,
        SymbolType.ASYNC_METHOD,
    ) and symbol.name.startswith("test_")


def _build_edge_id(
    repository_id: str,
    source_id: str,
    target_id: str,
    relationship: RelationshipType,
    evidence_file_path: str | None,
    evidence_line: int | None,
    occurrence: int,
) -> str:
    raw = (
        f"{repository_id}:{source_id}:{target_id}:{relationship.value}:"
        f"{evidence_file_path or ''}:{evidence_line or 0}:{occurrence}"
    )
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return f"edge-{digest}"


def _resolve_relative_module(
    file_path: str,
    module_name: str,
    imp: ExtractedImport,
) -> str | None:
    """Resolve an import statement's target dotted module name."""
    if imp.level == 0:
        return imp.module

    is_pkg_init = PurePosixPath(file_path).name == "__init__.py"
    parts = module_name.split(".")
    pkg_parts = parts if is_pkg_init else parts[:-1]

    up_levels = imp.level - 1
    if up_levels > len(pkg_parts):
        return None
    base_parts = pkg_parts[: len(pkg_parts) - up_levels]
    if imp.module:
        base_parts.extend(imp.module.split("."))
    return ".".join(base_parts) if base_parts else None


def _classify_external_module_name(mod_name: str | None) -> str:
    """Classify a non-repository module name as stdlib, builtin, or external_sdk."""
    if not mod_name:
        return "external_sdk"
    top = mod_name.split(".")[0]
    if top == "builtins":
        return "builtin"
    if top in _STDLIB_MODULES:
        return "stdlib"
    return "external_sdk"


@dataclass(slots=True)
class _BindingTarget:
    """Represents what a local identifier in a scope is bound to."""

    kind: str  # "symbol" | "module" | "external_mod" | "external_sym"
    target_id: str
    module_name: str | None = None
    class_qname: str | None = None
    origin_category: str | None = None  # "stdlib" | "external_sdk" | "builtin"


class _EdgeAccumulator:
    """Tracks graph nodes, deduplicated edges, and per-location occurrence IDs."""

    def __init__(self, repository_id: str) -> None:
        self.repository_id = repository_id
        self.nodes_by_id: dict[str, GraphNode] = {}
        self.edges: list[GraphEdge] = []
        self._edge_occurrence: dict[tuple[str, str, str, str, int], int] = defaultdict(int)
        self._seen_exact: set[tuple[str, str, str, str, int, str]] = set()
        self.unresolved_count = 0

    def get_or_create_external(self, expr: str) -> str:
        ext_id = f"ext:{expr}"
        if ext_id not in self.nodes_by_id:
            self.nodes_by_id[ext_id] = GraphNode(
                id=ext_id,
                node_kind="external",
                qualified_name=expr,
                name=expr.split(".")[-1] or expr,
                symbol_type=None,
                file_path=None,
                is_test=False,
            )
        return ext_id

    def add_edge(
        self,
        *,
        source_id: str,
        target_id: str,
        relationship: RelationshipType,
        resolution: ResolutionType,
        evidence_file_path: str | None,
        evidence_line: int | None,
        confidence: float,
        expression: str | None = None,
        resolution_category: str | None = None,
        allow_same_line_duplicates: bool = True,
    ) -> None:
        dedup_sig = (
            source_id,
            target_id,
            relationship.value,
            evidence_file_path or "",
            evidence_line or 0,
            expression or "",
        )
        if not allow_same_line_duplicates and dedup_sig in self._seen_exact:
            return
        self._seen_exact.add(dedup_sig)

        occ_key = (
            source_id,
            target_id,
            relationship.value,
            evidence_file_path or "",
            evidence_line or 0,
        )
        occ = self._edge_occurrence[occ_key]
        self._edge_occurrence[occ_key] += 1
        if resolution != ResolutionType.RESOLVED:
            self.unresolved_count += 1

        self.edges.append(
            GraphEdge(
                id=_build_edge_id(
                    self.repository_id,
                    source_id,
                    target_id,
                    relationship,
                    evidence_file_path,
                    evidence_line,
                    occ,
                ),
                source_id=source_id,
                target_id=target_id,
                relationship=relationship,
                resolution=resolution,
                evidence_file_path=evidence_file_path,
                evidence_line=evidence_line,
                confidence=confidence,
                expression=expression,
                resolution_category=resolution_category,
            )
        )


class DependencyResolver:
    """Matches parsed AST symbols, imports, calls, types, callbacks, and inheritance to repository targets."""

    def resolve(
        self,
        parsed_files: Sequence[ParsedFileResult],
        *,
        repository_id: str = "local",
    ) -> ResolvedGraph:
        """Resolve all parsed files into a validated ResolvedGraph with evidence."""
        parsed = [pf for pf in parsed_files if pf.parse_status == ParseStatus.PARSED]
        acc = _EdgeAccumulator(repository_id)

        module_nodes: dict[str, GraphNode] = {}
        symbol_by_qname: dict[str, GraphNode] = {}
        module_symbols: dict[str, dict[str, GraphNode]] = defaultdict(dict)
        class_methods: dict[str, dict[str, GraphNode]] = defaultdict(dict)
        nested_symbols: dict[str, dict[str, GraphNode]] = defaultdict(dict)
        scoped_module_nodes: dict[tuple[str, str], GraphNode] = {}
        global_alias_candidates: dict[str, list[GraphNode]] = defaultdict(list)

        self._index_symbols_and_modules(
            parsed,
            acc=acc,
            module_nodes=module_nodes,
            symbol_by_qname=symbol_by_qname,
            module_symbols=module_symbols,
            class_methods=class_methods,
            nested_symbols=nested_symbols,
            scoped_module_nodes=scoped_module_nodes,
            global_alias_candidates=global_alias_candidates,
        )

        # 2. Containment edges (CONTAINS)
        for pf in parsed:
            mod_id = module_nodes[pf.module_name].id
            for sym in pf.symbols:
                parent_id = (
                    symbol_by_qname[sym.parent_qualified_name].id
                    if sym.parent_qualified_name and sym.parent_qualified_name in symbol_by_qname
                    else mod_id
                )
                acc.add_edge(
                    source_id=parent_id,
                    target_id=sym.id,
                    relationship=RelationshipType.CONTAINS,
                    resolution=ResolutionType.RESOLVED,
                    evidence_file_path=pf.file_path,
                    evidence_line=sym.start_line,
                    confidence=1.0,
                    expression=sym.qualified_name,
                    resolution_category="static",
                )

        # 3. Resolve imports and build per-scope lexical bindings (including stdlib & third-party SDK markers)
        scope_bindings: dict[str, dict[str, _BindingTarget]] = defaultdict(dict)
        self._resolve_imports(
            parsed,
            acc=acc,
            module_nodes=module_nodes,
            symbol_by_qname=symbol_by_qname,
            module_symbols=module_symbols,
            scoped_module_nodes=scoped_module_nodes,
            global_alias_candidates=global_alias_candidates,
            scope_bindings=scope_bindings,
        )

        # 4. Resolve class inheritance (INHERITS)
        class_bases: dict[str, list[str]] = defaultdict(list)
        external_bases: dict[str, list[str]] = defaultdict(list)
        self._resolve_inheritance(
            parsed,
            acc=acc,
            symbol_by_qname=symbol_by_qname,
            module_symbols=module_symbols,
            nested_symbols=nested_symbols,
            scope_bindings=scope_bindings,
            class_bases=class_bases,
            external_bases=external_bases,
        )

        # 5. Index static type bindings (parameters, self.<attr>, local vars, return annotations)
        class_attr_types: dict[str, dict[str, tuple[str, str, str]]] = defaultdict(dict)
        scope_var_types: dict[str, dict[str, tuple[str, str]]] = defaultdict(dict)
        symbol_return_types: dict[str, tuple[str, str]] = {}

        for pf in parsed:
            for tb in pf.type_bindings:
                if tb.binding_kind == "attr":
                    attr_name = tb.target_name.removeprefix("self.")
                    class_attr_types[tb.scope_qualified_name].setdefault(
                        attr_name,
                        (tb.scope_qualified_name, pf.module_name, tb.type_expression),
                    )
                elif tb.binding_kind in {"param", "local"}:
                    scope_var_types[tb.scope_qualified_name].setdefault(
                        tb.target_name,
                        (pf.module_name, tb.type_expression),
                    )
                elif tb.binding_kind == "return_type":
                    fn_qname = f"{tb.scope_qualified_name}.{tb.target_name}"
                    symbol_return_types[fn_qname] = (pf.module_name, tb.type_expression)

        # 6. Resolve call expressions (CALLS), callbacks, and tests (TESTS)
        self._resolve_calls_and_refs(
            parsed,
            acc=acc,
            module_nodes=module_nodes,
            symbol_by_qname=symbol_by_qname,
            module_symbols=module_symbols,
            class_methods=class_methods,
            nested_symbols=nested_symbols,
            scope_bindings=scope_bindings,
            class_bases=class_bases,
            external_bases=external_bases,
            class_attr_types=class_attr_types,
            scope_var_types=scope_var_types,
            symbol_return_types=symbol_return_types,
        )

        ordered_nodes = sorted(acc.nodes_by_id.values(), key=lambda n: (n.node_kind, n.qualified_name, n.id))
        return ResolvedGraph(
            repository_id=repository_id,
            nodes=ordered_nodes,
            edges=acc.edges,
            unresolved_count=acc.unresolved_count,
        )

    @staticmethod
    def _index_symbols_and_modules(
        parsed: Sequence[ParsedFileResult],
        *,
        acc: _EdgeAccumulator,
        module_nodes: dict[str, GraphNode],
        symbol_by_qname: dict[str, GraphNode],
        module_symbols: dict[str, dict[str, GraphNode]],
        class_methods: dict[str, dict[str, GraphNode]],
        nested_symbols: dict[str, dict[str, GraphNode]],
        scoped_module_nodes: dict[tuple[str, str], GraphNode],
        global_alias_candidates: dict[str, list[GraphNode]],
    ) -> None:
        pkg_dirs: set[str] = set()
        for pf in parsed:
            posix = PurePosixPath(pf.file_path)
            if posix.name == "__init__.py" and len(posix.parts) > 1:
                pkg_dirs.add(posix.parent.as_posix())

        for pf in parsed:
            mod_id = f"mod:{pf.module_name}"
            mod_node = GraphNode(
                id=mod_id,
                node_kind="module",
                qualified_name=pf.module_name,
                name=pf.module_name.split(".")[-1],
                symbol_type=SymbolType.MODULE,
                file_path=pf.file_path,
                start_line=1,
                end_line=None,
                is_test=_is_test_file(pf.file_path),
            )
            acc.nodes_by_id[mod_id] = mod_node
            module_nodes[pf.module_name] = mod_node

            parts = PurePosixPath(pf.file_path).with_suffix("").parts
            clean_parts = parts[:-1] if parts and parts[-1] == "__init__" else parts
            for idx in range(1, len(clean_parts)):
                prefix = "/".join(parts[:idx])
                if prefix in pkg_dirs:
                    continue
                rel_mod = ".".join(clean_parts[idx:])
                if rel_mod:
                    scoped_module_nodes[(prefix, rel_mod)] = mod_node
                    global_alias_candidates[rel_mod].append(mod_node)

            if pf.module_name.startswith("src."):
                stripped = pf.module_name[4:]
                if stripped and stripped not in module_nodes:
                    module_nodes[stripped] = mod_node

            for sym in pf.symbols:
                node = GraphNode(
                    id=sym.id,
                    node_kind="symbol",
                    qualified_name=sym.qualified_name,
                    name=sym.name,
                    symbol_type=sym.symbol_type,
                    file_path=sym.file_path,
                    start_line=sym.start_line,
                    end_line=sym.end_line,
                    signature=sym.signature,
                    parent_class=sym.parent_class,
                    is_test=_is_test_symbol(sym),
                )
                acc.nodes_by_id[node.id] = node
                symbol_by_qname.setdefault(sym.qualified_name, node)

                if sym.parent_qualified_name is None:
                    module_symbols[pf.module_name].setdefault(sym.name, node)
                    if pf.module_name.startswith("src."):
                        module_symbols[pf.module_name[4:]].setdefault(sym.name, node)
                else:
                    if sym.symbol_type in (SymbolType.METHOD, SymbolType.ASYNC_METHOD):
                        class_methods[sym.parent_qualified_name].setdefault(sym.name, node)
                    nested_symbols[sym.parent_qualified_name].setdefault(sym.name, node)

    @staticmethod
    def _scope_node_id(
        scope_qname: str,
        module_name: str,
        module_nodes: dict[str, GraphNode],
        symbol_by_qname: dict[str, GraphNode],
    ) -> str:
        if scope_qname == module_name:
            return module_nodes[module_name].id
        sym = symbol_by_qname.get(scope_qname)
        return sym.id if sym is not None else module_nodes[module_name].id

    @staticmethod
    def _lookup_module_node(
        importer_file_path: str,
        target_mod_name: str | None,
        module_nodes: dict[str, GraphNode],
        scoped_module_nodes: dict[tuple[str, str], GraphNode],
        global_alias_candidates: dict[str, list[GraphNode]],
    ) -> GraphNode | None:
        if not target_mod_name:
            return None
        direct = module_nodes.get(target_mod_name)
        if direct is not None:
            return direct

        dir_parts = PurePosixPath(importer_file_path).parent.parts
        for idx in range(len(dir_parts), 0, -1):
            prefix = "/".join(dir_parts[:idx])
            scoped = scoped_module_nodes.get((prefix, target_mod_name))
            if scoped is not None:
                return scoped

        candidates = global_alias_candidates.get(target_mod_name, [])
        if len(candidates) == 1:
            return candidates[0]
        return None

    @staticmethod
    def _lookup_name_in_scope(
        name: str,
        scope_qname: str,
        module_name: str,
        *,
        scope_bindings: dict[str, dict[str, _BindingTarget]],
        nested_symbols: dict[str, dict[str, GraphNode]],
        module_symbols: dict[str, dict[str, GraphNode]],
    ) -> _BindingTarget | None:
        """Resolve a bare identifier across lexical scopes, same module, and imports."""
        parts = scope_qname.split(".")
        mod_parts = module_name.split(".")
        for end in range(len(parts), len(mod_parts) - 1, -1):
            prefix = ".".join(parts[:end])
            if prefix in scope_bindings and name in scope_bindings[prefix]:
                return scope_bindings[prefix][name]
            if prefix != module_name and name in nested_symbols.get(prefix, {}):
                sym_node = nested_symbols[prefix][name]
                return _BindingTarget(
                    kind="symbol",
                    target_id=sym_node.id,
                    class_qname=sym_node.qualified_name if sym_node.symbol_type == SymbolType.CLASS else None,
                )

        local_sym = module_symbols.get(module_name, {}).get(name)
        if local_sym is not None:
            return _BindingTarget(
                kind="symbol",
                target_id=local_sym.id,
                class_qname=local_sym.qualified_name if local_sym.symbol_type == SymbolType.CLASS else None,
            )
        return None

    def _resolve_imports(
        self,
        parsed: Sequence[ParsedFileResult],
        *,
        acc: _EdgeAccumulator,
        module_nodes: dict[str, GraphNode],
        symbol_by_qname: dict[str, GraphNode],
        module_symbols: dict[str, dict[str, GraphNode]],
        scoped_module_nodes: dict[tuple[str, str], GraphNode],
        global_alias_candidates: dict[str, list[GraphNode]],
        scope_bindings: dict[str, dict[str, _BindingTarget]],
    ) -> None:
        for pf in parsed:
            for imp in pf.imports:
                importer_id = self._scope_node_id(imp.scope_qualified_name, pf.module_name, module_nodes, symbol_by_qname)
                if not imp.is_from:
                    target_mod_name = imp.name
                    mod_node = self._lookup_module_node(
                        pf.file_path,
                        target_mod_name,
                        module_nodes,
                        scoped_module_nodes,
                        global_alias_candidates,
                    )
                    if mod_node is not None:
                        acc.add_edge(
                            source_id=importer_id,
                            target_id=mod_node.id,
                            relationship=RelationshipType.IMPORTS,
                            resolution=ResolutionType.RESOLVED,
                            evidence_file_path=pf.file_path,
                            evidence_line=imp.line,
                            confidence=1.0,
                            expression=imp.name,
                            resolution_category="static",
                        )
                        bind_name = imp.alias or imp.name
                        scope_bindings[imp.scope_qualified_name][bind_name] = _BindingTarget(
                            kind="module",
                            target_id=mod_node.id,
                            module_name=mod_node.qualified_name,
                        )
                    else:
                        ext_id = acc.get_or_create_external(imp.name)
                        ext_cat = _classify_external_module_name(imp.name)
                        acc.add_edge(
                            source_id=importer_id,
                            target_id=ext_id,
                            relationship=RelationshipType.IMPORTS,
                            resolution=ResolutionType.UNRESOLVED,
                            evidence_file_path=pf.file_path,
                            evidence_line=imp.line,
                            confidence=0.0,
                            expression=imp.name,
                            resolution_category=ext_cat,
                        )
                        bind_name = imp.alias or imp.name.split(".")[0]
                        scope_bindings[imp.scope_qualified_name][bind_name] = _BindingTarget(
                            kind="external_mod",
                            target_id=ext_id,
                            module_name=imp.name,
                            origin_category=ext_cat,
                        )
                    continue

                resolved_mod = _resolve_relative_module(pf.file_path, pf.module_name, imp)
                target_mod_node = self._lookup_module_node(
                    pf.file_path,
                    resolved_mod,
                    module_nodes,
                    scoped_module_nodes,
                    global_alias_candidates,
                )
                if target_mod_node is None:
                    expr = f"{'.' * imp.level}{imp.module or ''}.{imp.name}".lstrip(".")
                    ext_id = acc.get_or_create_external(expr)
                    ext_cat = "unresolved_project" if imp.level > 0 else _classify_external_module_name(resolved_mod)
                    acc.add_edge(
                        source_id=importer_id,
                        target_id=ext_id,
                        relationship=RelationshipType.IMPORTS,
                        resolution=ResolutionType.UNRESOLVED,
                        evidence_file_path=pf.file_path,
                        evidence_line=imp.line,
                        confidence=0.0,
                        expression=expr,
                        resolution_category=ext_cat,
                    )
                    if not imp.is_star:
                        bind_name = imp.alias or imp.name
                        scope_bindings[imp.scope_qualified_name][bind_name] = _BindingTarget(
                            kind="external_sym",
                            target_id=ext_id,
                            module_name=resolved_mod,
                            origin_category=ext_cat,
                        )
                    continue

                if imp.is_star:
                    acc.add_edge(
                        source_id=importer_id,
                        target_id=target_mod_node.id,
                        relationship=RelationshipType.IMPORTS,
                        resolution=ResolutionType.RESOLVED,
                        evidence_file_path=pf.file_path,
                        evidence_line=imp.line,
                        confidence=0.9,
                        expression=f"{resolved_mod}.*",
                        resolution_category="wildcard_import",
                    )
                    for sym_name, sym_node in module_symbols.get(target_mod_node.qualified_name, {}).items():
                        if not sym_name.startswith("_"):
                            scope_bindings[imp.scope_qualified_name][sym_name] = _BindingTarget(
                                kind="symbol",
                                target_id=sym_node.id,
                                class_qname=sym_node.qualified_name if sym_node.symbol_type == SymbolType.CLASS else None,
                            )
                    continue

                sym_node = module_symbols.get(target_mod_node.qualified_name, {}).get(imp.name)
                if sym_node is not None:
                    acc.add_edge(
                        source_id=importer_id,
                        target_id=sym_node.id,
                        relationship=RelationshipType.IMPORTS,
                        resolution=ResolutionType.RESOLVED,
                        evidence_file_path=pf.file_path,
                        evidence_line=imp.line,
                        confidence=1.0,
                        expression=f"{resolved_mod}.{imp.name}",
                        resolution_category="static",
                    )
                    bind_name = imp.alias or imp.name
                    scope_bindings[imp.scope_qualified_name][bind_name] = _BindingTarget(
                        kind="symbol",
                        target_id=sym_node.id,
                        class_qname=sym_node.qualified_name if sym_node.symbol_type == SymbolType.CLASS else None,
                    )
                    continue

                submod_name = f"{resolved_mod}.{imp.name}"
                submod_node = self._lookup_module_node(
                    pf.file_path,
                    submod_name,
                    module_nodes,
                    scoped_module_nodes,
                    global_alias_candidates,
                )
                if submod_node is not None:
                    acc.add_edge(
                        source_id=importer_id,
                        target_id=submod_node.id,
                        relationship=RelationshipType.IMPORTS,
                        resolution=ResolutionType.RESOLVED,
                        evidence_file_path=pf.file_path,
                        evidence_line=imp.line,
                        confidence=1.0,
                        expression=submod_name,
                        resolution_category="static",
                    )
                    bind_name = imp.alias or imp.name
                    scope_bindings[imp.scope_qualified_name][bind_name] = _BindingTarget(
                        kind="module",
                        target_id=submod_node.id,
                        module_name=submod_node.qualified_name,
                    )
                else:
                    expr = f"{resolved_mod}.{imp.name}"
                    ext_id = acc.get_or_create_external(expr)
                    acc.add_edge(
                        source_id=importer_id,
                        target_id=ext_id,
                        relationship=RelationshipType.IMPORTS,
                        resolution=ResolutionType.UNRESOLVED,
                        evidence_file_path=pf.file_path,
                        evidence_line=imp.line,
                        confidence=0.0,
                        expression=expr,
                        resolution_category="unresolved_project",
                    )

    def _resolve_inheritance(
        self,
        parsed: Sequence[ParsedFileResult],
        *,
        acc: _EdgeAccumulator,
        symbol_by_qname: dict[str, GraphNode],
        module_symbols: dict[str, dict[str, GraphNode]],
        nested_symbols: dict[str, dict[str, GraphNode]],
        scope_bindings: dict[str, dict[str, _BindingTarget]],
        class_bases: dict[str, list[str]],
        external_bases: dict[str, list[str]],
    ) -> None:
        for pf in parsed:
            for sym in pf.symbols:
                if sym.symbol_type != SymbolType.CLASS or not sym.bases:
                    continue
                enclosing_scope = sym.parent_qualified_name or pf.module_name
                for base_expr in sym.bases:
                    resolved_base: GraphNode | None = None
                    ext_category = "external_sdk"
                    if "." not in base_expr:
                        binding = self._lookup_name_in_scope(
                            base_expr,
                            enclosing_scope,
                            pf.module_name,
                            scope_bindings=scope_bindings,
                            nested_symbols=nested_symbols,
                            module_symbols=module_symbols,
                        )
                        if binding and binding.kind == "symbol":
                            resolved_base = acc.nodes_by_id.get(binding.target_id)
                        elif binding and binding.origin_category:
                            ext_category = binding.origin_category
                    else:
                        recv, attr = base_expr.rsplit(".", 1)
                        binding = self._lookup_name_in_scope(
                            recv,
                            enclosing_scope,
                            pf.module_name,
                            scope_bindings=scope_bindings,
                            nested_symbols=nested_symbols,
                            module_symbols=module_symbols,
                        )
                        if binding and binding.kind == "module" and binding.module_name:
                            resolved_base = module_symbols.get(binding.module_name, {}).get(attr)
                        elif binding and binding.origin_category:
                            ext_category = binding.origin_category

                    if resolved_base is not None:
                        acc.add_edge(
                            source_id=sym.id,
                            target_id=resolved_base.id,
                            relationship=RelationshipType.INHERITS,
                            resolution=ResolutionType.RESOLVED,
                            evidence_file_path=pf.file_path,
                            evidence_line=sym.start_line,
                            confidence=1.0,
                            expression=base_expr,
                            resolution_category="static",
                        )
                        class_bases[sym.qualified_name].append(resolved_base.qualified_name)
                    else:
                        ext_id = acc.get_or_create_external(base_expr)
                        acc.add_edge(
                            source_id=sym.id,
                            target_id=ext_id,
                            relationship=RelationshipType.INHERITS,
                            resolution=ResolutionType.UNRESOLVED,
                            evidence_file_path=pf.file_path,
                            evidence_line=sym.start_line,
                            confidence=0.0,
                            expression=base_expr,
                            resolution_category=ext_category,
                        )
                        external_bases[sym.qualified_name].append(ext_category)

    @staticmethod
    def _mro_for_class(class_qname: str, class_bases: dict[str, list[str]]) -> list[str]:
        """Compute left-to-right MRO list safely guarded against inheritance cycles."""
        visited: set[str] = set()
        order: list[str] = []
        queue: deque[str] = deque([class_qname])
        while queue:
            cur = queue.popleft()
            if cur in visited:
                continue
            visited.add(cur)
            order.append(cur)
            for base in class_bases.get(cur, []):
                if base not in visited:
                    queue.append(base)
        return order

    def _find_method_in_hierarchy(
        self,
        class_qname: str,
        method_name: str,
        *,
        class_methods: dict[str, dict[str, GraphNode]],
        class_bases: dict[str, list[str]],
        skip_self: bool = False,
    ) -> GraphNode | None:
        mro = self._mro_for_class(class_qname, class_bases)
        for cls_name in (mro[1:] if skip_self else mro):
            method = class_methods.get(cls_name, {}).get(method_name)
            if method is not None:
                return method
        return None

    @staticmethod
    def _enclosing_class_qname(scope_qname: str, symbol_by_qname: dict[str, GraphNode]) -> str | None:
        parts = scope_qname.split(".")
        for end in range(len(parts) - 1, 0, -1):
            candidate = ".".join(parts[:end])
            node = symbol_by_qname.get(candidate)
            if node is not None and node.symbol_type == SymbolType.CLASS:
                return candidate
        return None

    def _resolve_type_expr(
        self,
        type_expr: str,
        scope_qname: str,
        module_name: str,
        *,
        acc: _EdgeAccumulator,
        module_nodes: dict[str, GraphNode],
        symbol_by_qname: dict[str, GraphNode],
        module_symbols: dict[str, dict[str, GraphNode]],
        class_methods: dict[str, dict[str, GraphNode]],
        nested_symbols: dict[str, dict[str, GraphNode]],
        scope_bindings: dict[str, dict[str, _BindingTarget]],
        class_bases: dict[str, list[str]],
        class_attr_types: dict[str, dict[str, tuple[str, str, str]]],
        scope_var_types: dict[str, dict[str, tuple[str, str]]],
        symbol_return_types: dict[str, tuple[str, str]],
        depth: int = 0,
    ) -> tuple[str | None, str | None]:
        """Resolve a type/constructor expression to (kind, target_qname_or_category).

        Returns ("class", class_qname), ("stdlib", expr), ("external_sdk", expr), or (None, None).
        """
        if depth > 4 or not type_expr:
            return (None, None)

        if type_expr.startswith("@call:"):
            callee_expr = type_expr[6:]
            if "." not in callee_expr:
                binding = self._lookup_name_in_scope(
                    callee_expr,
                    scope_qname,
                    module_name,
                    scope_bindings=scope_bindings,
                    nested_symbols=nested_symbols,
                    module_symbols=module_symbols,
                )
                if binding and binding.kind == "symbol":
                    node = acc.nodes_by_id.get(binding.target_id)
                    if node and node.symbol_type == SymbolType.CLASS:
                        return ("class", node.qualified_name)
                    if node and node.qualified_name in symbol_return_types:
                        ret_mod, ret_type = symbol_return_types[node.qualified_name]
                        return self._resolve_type_expr(
                            ret_type,
                            node.qualified_name,
                            ret_mod,
                            acc=acc,
                            module_nodes=module_nodes,
                            symbol_by_qname=symbol_by_qname,
                            module_symbols=module_symbols,
                            class_methods=class_methods,
                            nested_symbols=nested_symbols,
                            scope_bindings=scope_bindings,
                            class_bases=class_bases,
                            class_attr_types=class_attr_types,
                            scope_var_types=scope_var_types,
                            symbol_return_types=symbol_return_types,
                            depth=depth + 1,
                        )
                elif binding and binding.origin_category in {"stdlib", "external_sdk"}:
                    return (binding.origin_category, callee_expr)
            else:
                recv, attr = callee_expr.rsplit(".", 1)
                resolved_target = self._resolve_receiver_target(
                    recv,
                    scope_qname,
                    module_name,
                    acc=acc,
                    module_nodes=module_nodes,
                    symbol_by_qname=symbol_by_qname,
                    module_symbols=module_symbols,
                    class_methods=class_methods,
                    nested_symbols=nested_symbols,
                    scope_bindings=scope_bindings,
                    class_bases=class_bases,
                    class_attr_types=class_attr_types,
                    scope_var_types=scope_var_types,
                    symbol_return_types=symbol_return_types,
                    depth=depth + 1,
                )
                if resolved_target[0] == "class" and resolved_target[1]:
                    method = self._find_method_in_hierarchy(
                        resolved_target[1],
                        attr,
                        class_methods=class_methods,
                        class_bases=class_bases,
                    )
                    if method and method.qualified_name in symbol_return_types:
                        ret_mod, ret_type = symbol_return_types[method.qualified_name]
                        return self._resolve_type_expr(
                            ret_type,
                            method.qualified_name,
                            ret_mod,
                            acc=acc,
                            module_nodes=module_nodes,
                            symbol_by_qname=symbol_by_qname,
                            module_symbols=module_symbols,
                            class_methods=class_methods,
                            nested_symbols=nested_symbols,
                            scope_bindings=scope_bindings,
                            class_bases=class_bases,
                            class_attr_types=class_attr_types,
                            scope_var_types=scope_var_types,
                            symbol_return_types=symbol_return_types,
                            depth=depth + 1,
                        )
                elif resolved_target[0] == "module" and resolved_target[1]:
                    sym = module_symbols.get(resolved_target[1], {}).get(attr)
                    if sym and sym.symbol_type == SymbolType.CLASS:
                        return ("class", sym.qualified_name)
                    if sym and sym.qualified_name in symbol_return_types:
                        ret_mod, ret_type = symbol_return_types[sym.qualified_name]
                        return self._resolve_type_expr(
                            ret_type,
                            sym.qualified_name,
                            ret_mod,
                            acc=acc,
                            module_nodes=module_nodes,
                            symbol_by_qname=symbol_by_qname,
                            module_symbols=module_symbols,
                            class_methods=class_methods,
                            nested_symbols=nested_symbols,
                            scope_bindings=scope_bindings,
                            class_bases=class_bases,
                            class_attr_types=class_attr_types,
                            scope_var_types=scope_var_types,
                            symbol_return_types=symbol_return_types,
                            depth=depth + 1,
                        )
                elif resolved_target[0] in {"stdlib", "external_sdk"}:
                    return (resolved_target[0], callee_expr)
            return (None, None)

        if "." not in type_expr:
            binding = self._lookup_name_in_scope(
                type_expr,
                scope_qname,
                module_name,
                scope_bindings=scope_bindings,
                nested_symbols=nested_symbols,
                module_symbols=module_symbols,
            )
            if binding and binding.kind == "symbol" and binding.class_qname:
                return ("class", binding.class_qname)
            if binding and binding.origin_category in {"stdlib", "external_sdk"}:
                return (binding.origin_category, type_expr)
            return (None, None)

        mod_part, cls_part = type_expr.rsplit(".", 1)
        binding = self._lookup_name_in_scope(
            mod_part,
            scope_qname,
            module_name,
            scope_bindings=scope_bindings,
            nested_symbols=nested_symbols,
            module_symbols=module_symbols,
        )
        if binding and binding.kind == "module" and binding.module_name:
            sym = module_symbols.get(binding.module_name, {}).get(cls_part)
            if sym and sym.symbol_type == SymbolType.CLASS:
                return ("class", sym.qualified_name)
        if binding and binding.origin_category in {"stdlib", "external_sdk"}:
            return (binding.origin_category, type_expr)
        return (None, None)

    def _resolve_receiver_target(
        self,
        receiver: str,
        scope_qname: str,
        module_name: str,
        *,
        acc: _EdgeAccumulator,
        module_nodes: dict[str, GraphNode],
        symbol_by_qname: dict[str, GraphNode],
        module_symbols: dict[str, dict[str, GraphNode]],
        class_methods: dict[str, dict[str, GraphNode]],
        nested_symbols: dict[str, dict[str, GraphNode]],
        scope_bindings: dict[str, dict[str, _BindingTarget]],
        class_bases: dict[str, list[str]],
        class_attr_types: dict[str, dict[str, tuple[str, str, str]]],
        scope_var_types: dict[str, dict[str, tuple[str, str]]],
        symbol_return_types: dict[str, tuple[str, str]],
        depth: int = 0,
    ) -> tuple[str | None, str | None]:
        """Resolve a call receiver chain (e.g. `self.db`, `db`, `nx`) to (kind, target)."""
        if depth > 4 or not receiver:
            return (None, None)

        if receiver == "<literal>":
            return (None, None)

        if receiver.startswith("@call:"):
            return self._resolve_type_expr(
                receiver,
                scope_qname,
                module_name,
                acc=acc,
                module_nodes=module_nodes,
                symbol_by_qname=symbol_by_qname,
                module_symbols=module_symbols,
                class_methods=class_methods,
                nested_symbols=nested_symbols,
                scope_bindings=scope_bindings,
                class_bases=class_bases,
                class_attr_types=class_attr_types,
                scope_var_types=scope_var_types,
                symbol_return_types=symbol_return_types,
                depth=depth + 1,
            )

        parts = receiver.split(".")
        head = parts[0]

        cur_kind: str | None = None
        cur_target: str | None = None

        if head in {"self", "cls"}:
            owner_cls = self._enclosing_class_qname(scope_qname, symbol_by_qname)
            if owner_cls is None:
                return (None, None)
            cur_kind, cur_target = ("class", owner_cls)
        else:
            binding = self._lookup_name_in_scope(
                head,
                scope_qname,
                module_name,
                scope_bindings=scope_bindings,
                nested_symbols=nested_symbols,
                module_symbols=module_symbols,
            )
            if binding is not None:
                if binding.kind == "module" and binding.module_name:
                    cur_kind, cur_target = ("module", binding.module_name)
                elif binding.kind == "symbol" and binding.class_qname:
                    cur_kind, cur_target = ("class", binding.class_qname)
                elif binding.origin_category in {"stdlib", "external_sdk"}:
                    cur_kind, cur_target = (binding.origin_category, binding.module_name or head)
            elif "." in receiver and receiver in module_nodes:
                return ("module", module_nodes[receiver].qualified_name)
            else:
                # Check typed parameter or local variable binding across enclosing scopes
                scope_parts = scope_qname.split(".")
                mod_len = len(module_name.split("."))
                for end in range(len(scope_parts), mod_len - 1, -1):
                    cand_scope = ".".join(scope_parts[:end])
                    var_entry = scope_var_types.get(cand_scope, {}).get(head)
                    if var_entry is not None:
                        var_mod, var_type = var_entry
                        cur_kind, cur_target = self._resolve_type_expr(
                            var_type,
                            cand_scope,
                            var_mod,
                            acc=acc,
                            module_nodes=module_nodes,
                            symbol_by_qname=symbol_by_qname,
                            module_symbols=module_symbols,
                            class_methods=class_methods,
                            nested_symbols=nested_symbols,
                            scope_bindings=scope_bindings,
                            class_bases=class_bases,
                            class_attr_types=class_attr_types,
                            scope_var_types=scope_var_types,
                            symbol_return_types=symbol_return_types,
                            depth=depth + 1,
                        )
                        break

        if cur_kind is None or cur_target is None:
            return (None, None)

        # Traverse dotted attributes (`self.traversal`, `a.b`)
        for attr in parts[1:]:
            if cur_kind == "module":
                submod = f"{cur_target}.{attr}"
                if submod in module_nodes:
                    cur_kind, cur_target = ("module", module_nodes[submod].qualified_name)
                    continue
                sym = module_symbols.get(cur_target, {}).get(attr)
                if sym and sym.symbol_type == SymbolType.CLASS:
                    cur_kind, cur_target = ("class", sym.qualified_name)
                    continue
                return (None, None)
            if cur_kind == "class":
                attr_entry = None
                for cls_name in self._mro_for_class(cur_target, class_bases):
                    attr_entry = class_attr_types.get(cls_name, {}).get(attr)
                    if attr_entry is not None:
                        break
                if attr_entry is not None:
                    attr_cls_scope, attr_mod, attr_type = attr_entry
                    cur_kind, cur_target = self._resolve_type_expr(
                        attr_type,
                        attr_cls_scope,
                        attr_mod,
                        acc=acc,
                        module_nodes=module_nodes,
                        symbol_by_qname=symbol_by_qname,
                        module_symbols=module_symbols,
                        class_methods=class_methods,
                        nested_symbols=nested_symbols,
                        scope_bindings=scope_bindings,
                        class_bases=class_bases,
                        class_attr_types=class_attr_types,
                        scope_var_types=scope_var_types,
                        symbol_return_types=symbol_return_types,
                        depth=depth + 1,
                    )
                    if cur_kind is None:
                        return (None, None)
                    continue
                return (None, None)
            # External or stdlib receiver stays external/stdlib
            return (cur_kind, f"{cur_target}.{attr}")

        return (cur_kind, cur_target)

    @staticmethod
    def _classify_non_project_call(
        call: ExtractedCall,
        *,
        receiver_origin: str | None,
        external_bases_for_super: list[str] | None,
        scope_qname: str,
        module_name: str,
        scope_bindings: dict[str, dict[str, _BindingTarget]],
    ) -> str:
        """Classify an unresolved call cleanly into dynamic_dispatch, stdlib, external_sdk, builtin, or unresolved_project."""
        if call.is_dynamic or call.callee_name in _DYNAMIC_BUILTINS:
            return "dynamic_dispatch"

        if call.receiver == "super" and external_bases_for_super:
            return external_bases_for_super[0]

        if receiver_origin in {"stdlib", "external_sdk", "builtin"}:
            return receiver_origin

        if call.receiver is None and call.callee_name:
            # Check direct binding to imported stdlib/external symbol
            parts = scope_qname.split(".")
            mod_len = len(module_name.split("."))
            for end in range(len(parts), mod_len - 1, -1):
                prefix = ".".join(parts[:end])
                b = scope_bindings.get(prefix, {}).get(call.callee_name)
                if b and b.origin_category:
                    return b.origin_category
            if call.callee_name in _BUILTIN_FUNCTIONS:
                return "builtin"
            return "unresolved_project"

        if call.receiver == "<literal>" or call.callee_name in _CONTAINER_METHODS:
            return "builtin"

        return "unresolved_project"

    def _resolve_calls_and_refs(
        self,
        parsed: Sequence[ParsedFileResult],
        *,
        acc: _EdgeAccumulator,
        module_nodes: dict[str, GraphNode],
        symbol_by_qname: dict[str, GraphNode],
        module_symbols: dict[str, dict[str, GraphNode]],
        class_methods: dict[str, dict[str, GraphNode]],
        nested_symbols: dict[str, dict[str, GraphNode]],
        scope_bindings: dict[str, dict[str, _BindingTarget]],
        class_bases: dict[str, list[str]],
        external_bases: dict[str, list[str]],
        class_attr_types: dict[str, dict[str, tuple[str, str, str]]],
        scope_var_types: dict[str, dict[str, tuple[str, str]]],
        symbol_return_types: dict[str, tuple[str, str]],
    ) -> None:
        emitted_test_links: set[tuple[str, str]] = set()
        resolved_call_lines: set[tuple[str, str, int]] = set()

        for pf in parsed:
            for call in pf.calls:
                caller_id = self._scope_node_id(call.caller_qualified_name, pf.module_name, module_nodes, symbol_by_qname)
                caller_node = acc.nodes_by_id.get(caller_id)

                target_node: GraphNode | None = None
                confidence = 1.0
                res_category = "static"
                receiver_origin: str | None = None
                super_ext_bases: list[str] | None = None

                if not call.is_dynamic and call.callee_name:
                    if call.receiver is None:
                        binding = self._lookup_name_in_scope(
                            call.callee_name,
                            call.caller_qualified_name,
                            pf.module_name,
                            scope_bindings=scope_bindings,
                            nested_symbols=nested_symbols,
                            module_symbols=module_symbols,
                        )
                        if binding and binding.kind == "symbol":
                            target_node = acc.nodes_by_id.get(binding.target_id)
                    elif call.receiver == "super":
                        owner_cls = self._enclosing_class_qname(call.caller_qualified_name, symbol_by_qname)
                        if owner_cls is not None:
                            target_node = self._find_method_in_hierarchy(
                                owner_cls,
                                call.callee_name,
                                class_methods=class_methods,
                                class_bases=class_bases,
                                skip_self=True,
                            )
                            confidence = 0.95
                            res_category = "super_call"
                            super_ext_bases = external_bases.get(owner_cls)
                    elif call.receiver in {"self", "cls"}:
                        owner_cls = self._enclosing_class_qname(call.caller_qualified_name, symbol_by_qname)
                        if owner_cls is not None:
                            target_node = self._find_method_in_hierarchy(
                                owner_cls,
                                call.callee_name,
                                class_methods=class_methods,
                                class_bases=class_bases,
                            )
                            confidence = 0.95
                            res_category = "static"
                    else:
                        recv_kind, recv_target = self._resolve_receiver_target(
                            call.receiver,
                            call.caller_qualified_name,
                            pf.module_name,
                            acc=acc,
                            module_nodes=module_nodes,
                            symbol_by_qname=symbol_by_qname,
                            module_symbols=module_symbols,
                            class_methods=class_methods,
                            nested_symbols=nested_symbols,
                            scope_bindings=scope_bindings,
                            class_bases=class_bases,
                            class_attr_types=class_attr_types,
                            scope_var_types=scope_var_types,
                            symbol_return_types=symbol_return_types,
                        )
                        if recv_kind == "module" and recv_target:
                            target_node = module_symbols.get(recv_target, {}).get(call.callee_name)
                            confidence = 1.0
                            res_category = "static"
                        elif recv_kind == "class" and recv_target:
                            target_node = self._find_method_in_hierarchy(
                                recv_target,
                                call.callee_name,
                                class_methods=class_methods,
                                class_bases=class_bases,
                            )
                            if call.receiver.startswith(("self.", "cls.")):
                                confidence = 0.88
                                res_category = "inferred_attr"
                            elif "." not in call.receiver and call.receiver in scope_var_types.get(call.caller_qualified_name, {}):
                                confidence = 0.86
                                res_category = "inferred_type"
                            else:
                                confidence = 0.90
                                res_category = "static"
                        elif recv_kind in {"stdlib", "external_sdk", "builtin"}:
                            receiver_origin = recv_kind

                if target_node is not None:
                    resolved_call_lines.add((caller_id, target_node.id, call.line))
                    acc.add_edge(
                        source_id=caller_id,
                        target_id=target_node.id,
                        relationship=RelationshipType.CALLS,
                        resolution=ResolutionType.RESOLVED,
                        evidence_file_path=pf.file_path,
                        evidence_line=call.line,
                        confidence=confidence,
                        expression=call.callee_expression,
                        resolution_category=res_category,
                    )
                    if (
                        caller_node is not None
                        and caller_node.is_test
                        and not target_node.is_test
                        and (caller_id, target_node.id) not in emitted_test_links
                    ):
                        emitted_test_links.add((caller_id, target_node.id))
                        acc.add_edge(
                            source_id=caller_id,
                            target_id=target_node.id,
                            relationship=RelationshipType.TESTS,
                            resolution=ResolutionType.RESOLVED,
                            evidence_file_path=pf.file_path,
                            evidence_line=call.line,
                            confidence=confidence,
                            expression=call.callee_expression,
                            resolution_category=res_category,
                        )
                else:
                    label = f"dynamic:{call.callee_expression}" if call.is_dynamic else call.callee_expression
                    ext_id = acc.get_or_create_external(label)
                    unres_category = self._classify_non_project_call(
                        call,
                        receiver_origin=receiver_origin,
                        external_bases_for_super=super_ext_bases,
                        scope_qname=call.caller_qualified_name,
                        module_name=pf.module_name,
                        scope_bindings=scope_bindings,
                    )
                    acc.add_edge(
                        source_id=caller_id,
                        target_id=ext_id,
                        relationship=RelationshipType.CALLS,
                        resolution=ResolutionType.UNRESOLVED,
                        evidence_file_path=pf.file_path,
                        evidence_line=call.line,
                        confidence=0.0,
                        expression=call.callee_expression,
                        resolution_category=unres_category,
                    )

            # Resolve callback/DI argument references (e.g. Depends(get_service), on_sync=handler)
            for ref in pf.references:
                if ref.ref_kind != "callback_arg":
                    continue
                target_node: GraphNode | None = None
                if "." not in ref.target_expression:
                    binding = self._lookup_name_in_scope(
                        ref.target_expression,
                        ref.scope_qualified_name,
                        pf.module_name,
                        scope_bindings=scope_bindings,
                        nested_symbols=nested_symbols,
                        module_symbols=module_symbols,
                    )
                    if binding and binding.kind == "symbol":
                        target_node = acc.nodes_by_id.get(binding.target_id)
                else:
                    recv, attr = ref.target_expression.rsplit(".", 1)
                    recv_kind, recv_target = self._resolve_receiver_target(
                        recv,
                        ref.scope_qualified_name,
                        pf.module_name,
                        acc=acc,
                        module_nodes=module_nodes,
                        symbol_by_qname=symbol_by_qname,
                        module_symbols=module_symbols,
                        class_methods=class_methods,
                        nested_symbols=nested_symbols,
                        scope_bindings=scope_bindings,
                        class_bases=class_bases,
                        class_attr_types=class_attr_types,
                        scope_var_types=scope_var_types,
                        symbol_return_types=symbol_return_types,
                    )
                    if recv_kind == "module" and recv_target:
                        target_node = module_symbols.get(recv_target, {}).get(attr)
                    elif recv_kind == "class" and recv_target:
                        target_node = self._find_method_in_hierarchy(
                            recv_target,
                            attr,
                            class_methods=class_methods,
                            class_bases=class_bases,
                        )

                if target_node is not None:
                    caller_id = self._scope_node_id(ref.scope_qualified_name, pf.module_name, module_nodes, symbol_by_qname)
                    if caller_id != target_node.id and (caller_id, target_node.id, ref.line) not in resolved_call_lines:
                        resolved_call_lines.add((caller_id, target_node.id, ref.line))
                        acc.add_edge(
                            source_id=caller_id,
                            target_id=target_node.id,
                            relationship=RelationshipType.CALLS,
                            resolution=ResolutionType.RESOLVED,
                            evidence_file_path=pf.file_path,
                            evidence_line=ref.line,
                            confidence=0.82,
                            expression=ref.target_expression,
                            resolution_category="callback_ref",
                            allow_same_line_duplicates=False,
                        )
