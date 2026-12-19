"""Resolve parsed Python imports, calls, inheritance, and tests into typed graph edges."""

from __future__ import annotations

import hashlib
from collections import defaultdict, deque
from collections.abc import Sequence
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
    if symbol.symbol_type in (SymbolType.FUNCTION, SymbolType.ASYNC_FUNCTION):
        return symbol.name.startswith("test_")
    if symbol.symbol_type in (SymbolType.METHOD, SymbolType.ASYNC_METHOD):
        return symbol.name.startswith("test_")
    return False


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


class _BindingTarget:
    """Represents what a local identifier in a scope is bound to."""

    __slots__ = ("kind", "target_id", "module_name", "class_qname")

    def __init__(
        self,
        kind: str,  # "symbol" | "module"
        target_id: str,
        module_name: str | None = None,
        class_qname: str | None = None,
    ) -> None:
        self.kind = kind
        self.target_id = target_id
        self.module_name = module_name
        self.class_qname = class_qname


class DependencyResolver:
    """Matches parsed AST symbols, imports, calls, and inheritance to repository targets."""

    def resolve(
        self,
        parsed_files: Sequence[ParsedFileResult],
        *,
        repository_id: str = "local",
    ) -> ResolvedGraph:
        """Resolve all parsed files into a validated ResolvedGraph with evidence."""
        parsed = [pf for pf in parsed_files if pf.parse_status == ParseStatus.PARSED]

        nodes_by_id: dict[str, GraphNode] = {}
        module_nodes: dict[str, GraphNode] = {}
        symbol_by_qname: dict[str, GraphNode] = {}
        module_symbols: dict[str, dict[str, GraphNode]] = defaultdict(dict)
        class_methods: dict[str, dict[str, GraphNode]] = defaultdict(dict)
        nested_symbols: dict[str, dict[str, GraphNode]] = defaultdict(dict)
        file_to_module: dict[str, str] = {}

        # 1. Index modules and extracted symbols
        pkg_dirs: set[str] = set()
        for pf in parsed:
            posix = PurePosixPath(pf.file_path)
            if posix.name == "__init__.py" and len(posix.parts) > 1:
                pkg_dirs.add(posix.parent.as_posix())

        scoped_module_nodes: dict[tuple[str, str], GraphNode] = {}
        global_alias_candidates: dict[str, list[GraphNode]] = defaultdict(list)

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
            nodes_by_id[mod_id] = mod_node
            module_nodes[pf.module_name] = mod_node
            file_to_module[pf.file_path] = pf.module_name

            # Register module aliases relative to any non-package ancestor directory (e.g., src/, subproject/)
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

            # Support src/<pkg>/... layout alias when no non-src module shadows it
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
                nodes_by_id[node.id] = node
                symbol_by_qname.setdefault(sym.qualified_name, node)

                if sym.parent_qualified_name is None:
                    module_symbols[pf.module_name].setdefault(sym.name, node)
                    if pf.module_name.startswith("src."):
                        module_symbols[pf.module_name[4:]].setdefault(sym.name, node)
                else:
                    if sym.symbol_type in (SymbolType.METHOD, SymbolType.ASYNC_METHOD):
                        class_methods[sym.parent_qualified_name].setdefault(sym.name, node)
                    nested_symbols[sym.parent_qualified_name].setdefault(sym.name, node)

        edges: list[GraphEdge] = []
        edge_occurrence: dict[tuple[str, str, str, str, int], int] = defaultdict(int)
        unresolved_count = 0

        def _get_or_create_external(expr: str) -> str:
            ext_id = f"ext:{expr}"
            if ext_id not in nodes_by_id:
                nodes_by_id[ext_id] = GraphNode(
                    id=ext_id,
                    node_kind="external",
                    qualified_name=expr,
                    name=expr.split(".")[-1] or expr,
                    symbol_type=None,
                    file_path=None,
                    is_test=False,
                )
            return ext_id

        def _add_edge(
            source_id: str,
            target_id: str,
            relationship: RelationshipType,
            resolution: ResolutionType,
            evidence_file_path: str | None,
            evidence_line: int | None,
            confidence: float,
            expression: str | None = None,
        ) -> None:
            nonlocal unresolved_count
            key = (
                source_id,
                target_id,
                relationship.value,
                evidence_file_path or "",
                evidence_line or 0,
            )
            occ = edge_occurrence[key]
            edge_occurrence[key] += 1
            if resolution != ResolutionType.RESOLVED:
                unresolved_count += 1
            edges.append(
                GraphEdge(
                    id=_build_edge_id(
                        repository_id,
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
                )
            )

        def _scope_node_id(scope_qname: str, module_name: str) -> str:
            if scope_qname == module_name:
                return module_nodes[module_name].id
            sym = symbol_by_qname.get(scope_qname)
            return sym.id if sym is not None else module_nodes[module_name].id

        # 2. Containment edges (CONTAINS)
        for pf in parsed:
            mod_id = module_nodes[pf.module_name].id
            for sym in pf.symbols:
                parent_id = (
                    symbol_by_qname[sym.parent_qualified_name].id
                    if sym.parent_qualified_name and sym.parent_qualified_name in symbol_by_qname
                    else mod_id
                )
                _add_edge(
                    source_id=parent_id,
                    target_id=sym.id,
                    relationship=RelationshipType.CONTAINS,
                    resolution=ResolutionType.RESOLVED,
                    evidence_file_path=pf.file_path,
                    evidence_line=sym.start_line,
                    confidence=1.0,
                    expression=sym.qualified_name,
                )

        def _lookup_module_node(importer_file_path: str, target_mod_name: str | None) -> GraphNode | None:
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

        # 3. Resolve imports and build per-scope bindings
        scope_bindings: dict[str, dict[str, _BindingTarget]] = defaultdict(dict)

        for pf in parsed:
            for imp in pf.imports:
                importer_id = _scope_node_id(imp.scope_qualified_name, pf.module_name)
                if not imp.is_from:
                    target_mod_name = imp.name
                    mod_node = _lookup_module_node(pf.file_path, target_mod_name)
                    if mod_node is not None:
                        _add_edge(
                            source_id=importer_id,
                            target_id=mod_node.id,
                            relationship=RelationshipType.IMPORTS,
                            resolution=ResolutionType.RESOLVED,
                            evidence_file_path=pf.file_path,
                            evidence_line=imp.line,
                            confidence=1.0,
                            expression=imp.name,
                        )
                        bind_name = imp.alias or imp.name
                        scope_bindings[imp.scope_qualified_name][bind_name] = _BindingTarget(
                            kind="module",
                            target_id=mod_node.id,
                            module_name=mod_node.qualified_name,
                        )
                    else:
                        ext_id = _get_or_create_external(imp.name)
                        _add_edge(
                            source_id=importer_id,
                            target_id=ext_id,
                            relationship=RelationshipType.IMPORTS,
                            resolution=ResolutionType.UNRESOLVED,
                            evidence_file_path=pf.file_path,
                            evidence_line=imp.line,
                            confidence=0.0,
                            expression=imp.name,
                        )
                    continue

                # from ... import ...
                resolved_mod = _resolve_relative_module(pf.file_path, pf.module_name, imp)
                target_mod_node = _lookup_module_node(pf.file_path, resolved_mod)
                if target_mod_node is None:
                    expr = f"{'.' * imp.level}{imp.module or ''}.{imp.name}".lstrip(".")
                    ext_id = _get_or_create_external(expr)
                    _add_edge(
                        source_id=importer_id,
                        target_id=ext_id,
                        relationship=RelationshipType.IMPORTS,
                        resolution=ResolutionType.UNRESOLVED,
                        evidence_file_path=pf.file_path,
                        evidence_line=imp.line,
                        confidence=0.0,
                        expression=expr,
                    )
                    continue
                if imp.is_star:
                    _add_edge(
                        source_id=importer_id,
                        target_id=target_mod_node.id,
                        relationship=RelationshipType.IMPORTS,
                        resolution=ResolutionType.RESOLVED,
                        evidence_file_path=pf.file_path,
                        evidence_line=imp.line,
                        confidence=0.9,
                        expression=f"{resolved_mod}.*",
                    )
                    for sym_name, sym_node in module_symbols.get(target_mod_node.qualified_name, {}).items():
                        if not sym_name.startswith("_"):
                            scope_bindings[imp.scope_qualified_name][sym_name] = _BindingTarget(
                                kind="symbol",
                                target_id=sym_node.id,
                                class_qname=(
                                    sym_node.qualified_name
                                    if sym_node.symbol_type == SymbolType.CLASS
                                    else None
                                ),
                            )
                    continue

                # Specific symbol or submodule imported from resolved_mod
                sym_node = module_symbols.get(target_mod_node.qualified_name, {}).get(imp.name)
                if sym_node is not None:
                    _add_edge(
                        source_id=importer_id,
                        target_id=sym_node.id,
                        relationship=RelationshipType.IMPORTS,
                        resolution=ResolutionType.RESOLVED,
                        evidence_file_path=pf.file_path,
                        evidence_line=imp.line,
                        confidence=1.0,
                        expression=f"{resolved_mod}.{imp.name}",
                    )
                    bind_name = imp.alias or imp.name
                    scope_bindings[imp.scope_qualified_name][bind_name] = _BindingTarget(
                        kind="symbol",
                        target_id=sym_node.id,
                        class_qname=(
                            sym_node.qualified_name
                            if sym_node.symbol_type == SymbolType.CLASS
                            else None
                        ),
                    )
                    continue

                submod_name = f"{resolved_mod}.{imp.name}"
                submod_node = _lookup_module_node(pf.file_path, submod_name)
                if submod_node is not None:
                    _add_edge(
                        source_id=importer_id,
                        target_id=submod_node.id,
                        relationship=RelationshipType.IMPORTS,
                        resolution=ResolutionType.RESOLVED,
                        evidence_file_path=pf.file_path,
                        evidence_line=imp.line,
                        confidence=1.0,
                        expression=submod_name,
                    )
                    bind_name = imp.alias or imp.name
                    scope_bindings[imp.scope_qualified_name][bind_name] = _BindingTarget(
                        kind="module",
                        target_id=submod_node.id,
                        module_name=submod_node.qualified_name,
                    )
                else:
                    expr = f"{resolved_mod}.{imp.name}"
                    ext_id = _get_or_create_external(expr)
                    _add_edge(
                        source_id=importer_id,
                        target_id=ext_id,
                        relationship=RelationshipType.IMPORTS,
                        resolution=ResolutionType.UNRESOLVED,
                        evidence_file_path=pf.file_path,
                        evidence_line=imp.line,
                        confidence=0.0,
                        expression=expr,
                    )

        def _lookup_name_in_scope(
            name: str,
            scope_qname: str,
            module_name: str,
        ) -> _BindingTarget | None:
            """Resolve a bare identifier across lexical scopes, same module, and imports."""
            # Walk up lexical scopes from inner to module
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
                        class_qname=(
                            sym_node.qualified_name
                            if sym_node.symbol_type == SymbolType.CLASS
                            else None
                        ),
                    )

            local_sym = module_symbols.get(module_name, {}).get(name)
            if local_sym is not None:
                return _BindingTarget(
                    kind="symbol",
                    target_id=local_sym.id,
                    class_qname=(
                        local_sym.qualified_name
                        if local_sym.symbol_type == SymbolType.CLASS
                        else None
                    ),
                )
            return None

        # 4. Resolve class inheritance (INHERITS)
        class_bases: dict[str, list[str]] = defaultdict(list)

        for pf in parsed:
            for sym in pf.symbols:
                if sym.symbol_type != SymbolType.CLASS or not sym.bases:
                    continue
                enclosing_scope = sym.parent_qualified_name or pf.module_name
                for base_expr in sym.bases:
                    resolved_base: GraphNode | None = None
                    if "." not in base_expr:
                        binding = _lookup_name_in_scope(base_expr, enclosing_scope, pf.module_name)
                        if binding and binding.kind == "symbol":
                            resolved_base = nodes_by_id.get(binding.target_id)
                    else:
                        recv, attr = base_expr.rsplit(".", 1)
                        binding = _lookup_name_in_scope(recv, enclosing_scope, pf.module_name)
                        if binding and binding.kind == "module" and binding.module_name:
                            resolved_base = module_symbols.get(binding.module_name, {}).get(attr)

                    if resolved_base is not None:
                        _add_edge(
                            source_id=sym.id,
                            target_id=resolved_base.id,
                            relationship=RelationshipType.INHERITS,
                            resolution=ResolutionType.RESOLVED,
                            evidence_file_path=pf.file_path,
                            evidence_line=sym.start_line,
                            confidence=1.0,
                            expression=base_expr,
                        )
                        class_bases[sym.qualified_name].append(resolved_base.qualified_name)
                    else:
                        ext_id = _get_or_create_external(base_expr)
                        _add_edge(
                            source_id=sym.id,
                            target_id=ext_id,
                            relationship=RelationshipType.INHERITS,
                            resolution=ResolutionType.UNRESOLVED,
                            evidence_file_path=pf.file_path,
                            evidence_line=sym.start_line,
                            confidence=0.0,
                            expression=base_expr,
                        )

        def _find_method_in_hierarchy(class_qname: str, method_name: str) -> GraphNode | None:
            visited: set[str] = set()
            queue: deque[str] = deque([class_qname])
            while queue:
                current = queue.popleft()
                if current in visited:
                    continue
                visited.add(current)
                method = class_methods.get(current, {}).get(method_name)
                if method is not None:
                    return method
                for base_qname in class_bases.get(current, []):
                    if base_qname not in visited:
                        queue.append(base_qname)
            return None

        def _enclosing_class_qname(scope_qname: str) -> str | None:
            parts = scope_qname.split(".")
            for end in range(len(parts) - 1, 0, -1):
                candidate = ".".join(parts[:end])
                node = symbol_by_qname.get(candidate)
                if node is not None and node.symbol_type == SymbolType.CLASS:
                    return candidate
            return None

        # 5. Resolve call expressions (CALLS) + test relationships (TESTS)
        emitted_test_links: set[tuple[str, str]] = set()

        for pf in parsed:
            for call in pf.calls:
                caller_id = _scope_node_id(call.caller_qualified_name, pf.module_name)
                caller_node = nodes_by_id.get(caller_id)

                target_node: GraphNode | None = None
                confidence = 1.0

                if not call.is_dynamic and call.callee_name:
                    if call.receiver is None:
                        binding = _lookup_name_in_scope(
                            call.callee_name,
                            call.caller_qualified_name,
                            pf.module_name,
                        )
                        if binding and binding.kind == "symbol":
                            target_node = nodes_by_id.get(binding.target_id)
                    elif call.receiver in {"self", "cls"}:
                        owner_cls = _enclosing_class_qname(call.caller_qualified_name)
                        if owner_cls is not None:
                            target_node = _find_method_in_hierarchy(owner_cls, call.callee_name)
                            confidence = 0.95
                    else:
                        # Receiver may be an imported module alias, dotted module, or local class
                        binding = _lookup_name_in_scope(
                            call.receiver,
                            call.caller_qualified_name,
                            pf.module_name,
                        )
                        if binding is None and "." in call.receiver:
                            # Support `import a.b` accessed via `a.b.func()`
                            top_name = call.receiver.split(".")[0]
                            top_binding = _lookup_name_in_scope(
                                top_name,
                                call.caller_qualified_name,
                                pf.module_name,
                            )
                            if (
                                top_binding is not None
                                and top_binding.kind == "module"
                                and call.receiver in module_nodes
                            ):
                                binding = _BindingTarget(
                                    kind="module",
                                    target_id=module_nodes[call.receiver].id,
                                    module_name=module_nodes[call.receiver].qualified_name,
                                )

                        if binding is not None:
                            if binding.kind == "module" and binding.module_name:
                                target_node = module_symbols.get(binding.module_name, {}).get(
                                    call.callee_name
                                )
                            elif binding.kind == "symbol" and binding.class_qname:
                                target_node = _find_method_in_hierarchy(
                                    binding.class_qname,
                                    call.callee_name,
                                )
                                confidence = 0.9

                if target_node is not None:
                    _add_edge(
                        source_id=caller_id,
                        target_id=target_node.id,
                        relationship=RelationshipType.CALLS,
                        resolution=ResolutionType.RESOLVED,
                        evidence_file_path=pf.file_path,
                        evidence_line=call.line,
                        confidence=confidence,
                        expression=call.callee_expression,
                    )
                    if (
                        caller_node is not None
                        and caller_node.is_test
                        and not target_node.is_test
                        and (caller_id, target_node.id) not in emitted_test_links
                    ):
                        emitted_test_links.add((caller_id, target_node.id))
                        _add_edge(
                            source_id=caller_id,
                            target_id=target_node.id,
                            relationship=RelationshipType.TESTS,
                            resolution=ResolutionType.RESOLVED,
                            evidence_file_path=pf.file_path,
                            evidence_line=call.line,
                            confidence=confidence,
                            expression=call.callee_expression,
                        )
                else:
                    label = (
                        f"dynamic:{call.callee_expression}"
                        if call.is_dynamic
                        else call.callee_expression
                    )
                    ext_id = _get_or_create_external(label)
                    _add_edge(
                        source_id=caller_id,
                        target_id=ext_id,
                        relationship=RelationshipType.CALLS,
                        resolution=ResolutionType.UNRESOLVED,
                        evidence_file_path=pf.file_path,
                        evidence_line=call.line,
                        confidence=0.0,
                        expression=call.callee_expression,
                    )

        ordered_nodes = sorted(nodes_by_id.values(), key=lambda n: (n.node_kind, n.qualified_name, n.id))
        return ResolvedGraph(
            repository_id=repository_id,
            nodes=ordered_nodes,
            edges=edges,
            unresolved_count=unresolved_count,
        )
