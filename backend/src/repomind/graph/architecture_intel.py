"""Circular dependency detection (Tarjan SCC / cycles) and architectural anti-pattern analysis."""

from __future__ import annotations

from collections import defaultdict

import networkx as nx

from repomind.contracts import (
    AuditFindingItem,
    CircularDependencyItem,
    RelationshipType,
    ResolutionType,
    SymbolType,
)


class ArchitectureIntelligenceAnalyzer:
    """Detects import/package/inheritance cycles and evidence-backed architecture anti-patterns."""

    def analyze(
        self,
        nx_graph: nx.MultiDiGraph,
        *,
        source_by_path: dict[str, str] | None = None,
    ) -> tuple[list[CircularDependencyItem], list[AuditFindingItem]]:
        """Run cycle detection and architecture anti-pattern detectors on an active graph."""
        cycles: list[CircularDependencyItem] = []
        cycles.extend(self._detect_module_import_cycles(nx_graph))
        cycles.extend(self._detect_package_cycles(nx_graph))
        cycles.extend(self._detect_inheritance_cycles(nx_graph))

        findings: list[AuditFindingItem] = []
        for cyc in cycles[:10]:
            findings.append(
                AuditFindingItem(
                    category="circular_dependency",
                    severity=cyc.severity,
                    title=f"{cyc.cycle_kind.replace('_', ' ').title()}: {cyc.cycle_path}",
                    detail=cyc.explanation,
                    file_path=cyc.files[0] if cyc.files else None,
                    confidence=cyc.confidence,
                    evidence=[f"{n} ({f})" for n, f in zip(cyc.nodes, cyc.files)] if cyc.files else cyc.nodes,
                    recommended_fix=cyc.recommended_fix,
                )
            )

        findings.extend(self._detect_god_modules(nx_graph, source_by_path or {}))
        findings.extend(self._detect_high_coupling_hotspots(nx_graph))
        findings.extend(self._detect_duplicate_symbols(nx_graph))

        return (cycles, findings[:30])

    @staticmethod
    def _build_module_import_digraph(nx_graph: nx.MultiDiGraph) -> nx.DiGraph:
        """Build a directed graph over module nodes using top-level module IMPORTS only.

        Imports originating inside function/method scopes are excluded to avoid false positives
        from intentional lazy/runtime imports used specifically to break import cycles.
        """
        mod_by_file: dict[str, str] = {}
        mod_by_sym: dict[str, str] = {}
        for nid, attrs in nx_graph.nodes(data=True):
            if attrs.get("node_kind") == "module" and attrs.get("file_path"):
                mod_by_file[attrs["file_path"]] = nid

        for nid, attrs in nx_graph.nodes(data=True):
            if attrs.get("node_kind") == "symbol" and attrs.get("file_path"):
                owner = mod_by_file.get(attrs["file_path"])
                if owner:
                    mod_by_sym[nid] = owner

        digraph = nx.DiGraph()
        for nid, attrs in nx_graph.nodes(data=True):
            if attrs.get("node_kind") == "module":
                digraph.add_node(nid, **attrs)

        for u, v, _k, data in nx_graph.edges(keys=True, data=True):
            if data.get("relationship") != RelationshipType.IMPORTS.value:
                continue
            if data.get("resolution") != ResolutionType.RESOLVED.value:
                continue
            # Only treat module-level imports (u is a module node) as static top-level import edges
            if not digraph.has_node(u):
                continue
            target_mod = v if digraph.has_node(v) else mod_by_sym.get(v)
            if target_mod and target_mod != u:
                digraph.add_edge(u, target_mod, evidence_file_path=data.get("evidence_file_path"), evidence_line=data.get("evidence_line"))
        return digraph

    def _detect_module_import_cycles(self, nx_graph: nx.MultiDiGraph) -> list[CircularDependencyItem]:
        digraph = self._build_module_import_digraph(nx_graph)
        cycles: list[CircularDependencyItem] = []
        seen_sets: set[frozenset[str]] = set()

        for scc in nx.strongly_connected_components(digraph):
            if len(scc) < 2:
                continue
            sub = digraph.subgraph(scc)
            for raw_cycle in nx.simple_cycles(sub):
                if len(cycles) >= 15:
                    break
                key = frozenset(raw_cycle)
                if key in seen_sets:
                    continue
                seen_sets.add(key)
                qnames = [digraph.nodes[nid].get("qualified_name", nid) for nid in raw_cycle]
                files = [digraph.nodes[nid].get("file_path") or "" for nid in raw_cycle]
                path_str = " -> ".join([*qnames, qnames[0]])
                cycles.append(
                    CircularDependencyItem(
                        cycle_kind="module_import",
                        severity="warning",
                        nodes=qnames,
                        files=[f for f in files if f],
                        cycle_path=path_str,
                        explanation=(
                            f"Top-level module import cycle across {len(qnames)} modules ({path_str}). "
                            "Mutual top-level imports cause fragile initialization order and tight module coupling."
                        ),
                        recommended_fix=(
                            "Extract shared interfaces/models into a leaf module or move one import behind a function/TYPE_CHECKING guard."
                        ),
                        confidence=0.98,
                    )
                )
        return cycles

    def _detect_package_cycles(self, nx_graph: nx.MultiDiGraph) -> list[CircularDependencyItem]:
        mod_digraph = self._build_module_import_digraph(nx_graph)
        pkg_graph = nx.DiGraph()
        pkg_files: dict[str, set[str]] = defaultdict(set)

        def _pkg_for(qname: str) -> str:
            return qname.rsplit(".", 1)[0] if "." in qname else qname

        for nid, attrs in mod_digraph.nodes(data=True):
            qname = attrs.get("qualified_name", nid)
            pkg = _pkg_for(qname)
            pkg_graph.add_node(pkg)
            if attrs.get("file_path"):
                pkg_files[pkg].add(attrs["file_path"])

        for u, v in mod_digraph.edges():
            pu = _pkg_for(mod_digraph.nodes[u].get("qualified_name", u))
            pv = _pkg_for(mod_digraph.nodes[v].get("qualified_name", v))
            if pu != pv:
                pkg_graph.add_edge(pu, pv)

        cycles: list[CircularDependencyItem] = []
        seen: set[frozenset[str]] = set()
        for scc in nx.strongly_connected_components(pkg_graph):
            if len(scc) < 2:
                continue
            sub = pkg_graph.subgraph(scc)
            for raw_cycle in nx.simple_cycles(sub):
                if len(cycles) >= 10:
                    break
                key = frozenset(raw_cycle)
                if key in seen:
                    continue
                seen.add(key)
                path_str = " -> ".join([*raw_cycle, raw_cycle[0]])
                involved_files = sorted({fp for pkg in raw_cycle for fp in pkg_files.get(pkg, set())})
                cycles.append(
                    CircularDependencyItem(
                        cycle_kind="package_import",
                        severity="action",
                        nodes=list(raw_cycle),
                        files=involved_files[:10],
                        cycle_path=path_str,
                        explanation=(
                            f"Package-level dependency cycle across {len(raw_cycle)} packages ({path_str}). "
                            "Bidirectional dependencies between packages blur architectural boundaries."
                        ),
                        recommended_fix=(
                            "Introduce a clean dependency direction (e.g., shared `contracts`/`models` package at the base of the DAG)."
                        ),
                        confidence=0.92,
                    )
                )
        return cycles

    @staticmethod
    def _detect_inheritance_cycles(nx_graph: nx.MultiDiGraph) -> list[CircularDependencyItem]:
        inh_graph = nx.DiGraph()
        for u, v, _k, data in nx_graph.edges(keys=True, data=True):
            if (
                data.get("relationship") == RelationshipType.INHERITS.value
                and data.get("resolution") == ResolutionType.RESOLVED.value
            ):
                inh_graph.add_edge(u, v)

        cycles: list[CircularDependencyItem] = []
        for raw_cycle in nx.simple_cycles(inh_graph):
            qnames = [nx_graph.nodes[n].get("qualified_name", n) for n in raw_cycle if nx_graph.has_node(n)]
            files = sorted({nx_graph.nodes[n].get("file_path") or "" for n in raw_cycle if nx_graph.has_node(n)} - {""})
            path_str = " -> ".join([*qnames, qnames[0]])
            cycles.append(
                CircularDependencyItem(
                    cycle_kind="inheritance",
                    severity="action",
                    nodes=qnames,
                    files=files,
                    cycle_path=path_str,
                    explanation=f"Circular class inheritance detected ({path_str}), which fails at Python runtime with TypeError.",
                    recommended_fix="Break the base-class cycle using composition or an abstract base protocol.",
                    confidence=1.0,
                )
            )
        return cycles

    @staticmethod
    def _detect_god_modules(
        nx_graph: nx.MultiDiGraph,
        source_by_path: dict[str, str],
    ) -> list[AuditFindingItem]:
        mod_symbols: dict[str, list[str]] = defaultdict(list)
        mod_attrs: dict[str, dict] = {}
        for nid, attrs in nx_graph.nodes(data=True):
            if attrs.get("node_kind") == "module":
                mod_attrs[nid] = attrs
            elif attrs.get("node_kind") == "symbol" and attrs.get("file_path"):
                mod_symbols[attrs["file_path"]].append(attrs.get("qualified_name", nid))

        findings: list[AuditFindingItem] = []
        for mod_id, attrs in mod_attrs.items():
            fpath = attrs.get("file_path") or ""
            if not fpath or attrs.get("is_test") or "/tests/" in f"/{fpath}" or fpath.startswith("tests/"):
                continue
            sym_list = mod_symbols.get(fpath, [])
            line_count = len(source_by_path[fpath].splitlines()) if fpath in source_by_path else 0
            out_imports = sum(
                1
                for _u, _v, _k, d in nx_graph.out_edges(mod_id, keys=True, data=True)
                if d.get("relationship") == RelationshipType.IMPORTS.value
                and d.get("resolution") == ResolutionType.RESOLVED.value
            )
            if len(sym_list) >= 20 and (line_count >= 500 or out_imports >= 10):
                findings.append(
                    AuditFindingItem(
                        category="god_module",
                        severity="warning",
                        title=f"God module candidate: {fpath} ({len(sym_list)} symbols, {line_count} lines)",
                        detail=(
                            f"`{attrs.get('qualified_name')}` concentrates {len(sym_list)} symbols and {out_imports} "
                            f"resolved module imports in {line_count} lines, increasing change blast radius."
                        ),
                        symbol_id=mod_id,
                        qualified_name=attrs.get("qualified_name"),
                        file_path=fpath,
                        line=1,
                        confidence=0.88,
                        evidence=[f"symbols={len(sym_list)}", f"lines={line_count}", f"resolved_imports={out_imports}"],
                        recommended_fix="Split cohesive domain responsibilities into smaller sub-modules with narrow facades.",
                    )
                )
        return findings

    @staticmethod
    def _detect_high_coupling_hotspots(nx_graph: nx.MultiDiGraph) -> list[AuditFindingItem]:
        findings: list[AuditFindingItem] = []
        for nid, attrs in nx_graph.nodes(data=True):
            if attrs.get("node_kind") != "symbol" or attrs.get("is_test"):
                continue
            if attrs.get("symbol_type") == SymbolType.CLASS.value:
                continue
            fpath = attrs.get("file_path") or ""
            if fpath.startswith("tests/") or "/tests/" in f"/{fpath}":
                continue
            fan_in = sum(
                1
                for _u, _v, _k, d in nx_graph.in_edges(nid, keys=True, data=True)
                if d.get("relationship") == RelationshipType.CALLS.value
                and d.get("resolution") == ResolutionType.RESOLVED.value
            )
            fan_out = sum(
                1
                for _u, _v, _k, d in nx_graph.out_edges(nid, keys=True, data=True)
                if d.get("relationship") == RelationshipType.CALLS.value
                and d.get("resolution") == ResolutionType.RESOLVED.value
            )
            if fan_in >= 6 and fan_out >= 6:
                findings.append(
                    AuditFindingItem(
                        category="high_coupling",
                        severity="action",
                        title=f"High fan-in/fan-out hotspot: {attrs.get('name')} ({fan_in} in / {fan_out} out)",
                        detail=(
                            f"`{attrs.get('qualified_name')}` sits on a critical hub with {fan_in} incoming callers and "
                            f"{fan_out} outgoing callees (total degree={fan_in + fan_out})."
                        ),
                        symbol_id=nid,
                        qualified_name=attrs.get("qualified_name"),
                        file_path=fpath,
                        line=int(attrs.get("start_line") or 1),
                        confidence=0.92,
                        evidence=[f"fan_in={fan_in}", f"fan_out={fan_out}"],
                        recommended_fix="Separate orchestration logic from leaf helpers and pin integration tests around this hub.",
                    )
                )
        findings.sort(key=lambda f: f.title)
        return findings[:8]

    @staticmethod
    def _detect_duplicate_symbols(nx_graph: nx.MultiDiGraph) -> list[AuditFindingItem]:
        # Detect identical normalized signature + line-span matches across distinct production files (structural duplicates)
        by_sig: dict[tuple[str, str, int], list[dict]] = defaultdict(list)
        for nid, attrs in nx_graph.nodes(data=True):
            if attrs.get("node_kind") != "symbol" or attrs.get("is_test"):
                continue
            fpath = attrs.get("file_path") or ""
            if fpath.startswith("tests/") or "/tests/" in f"/{fpath}":
                continue
            sig = attrs.get("signature")
            name = attrs.get("name", "")
            span = int(attrs.get("end_line") or 0) - int(attrs.get("start_line") or 0) + 1
            if sig and span >= 6 and not (name.startswith("__") and name.endswith("__")):
                by_sig[(name, sig, span)].append({"id": nid, **attrs})

        findings: list[AuditFindingItem] = []
        for (name, _sig, span), matches in by_sig.items():
            distinct_files = {m["file_path"] for m in matches if m.get("file_path")}
            if len(distinct_files) >= 2:
                locs = [f"{m['file_path']}:{m['start_line']}" for m in matches[:4]]
                first = matches[0]
                findings.append(
                    AuditFindingItem(
                        category="duplicate_code",
                        severity="info",
                        title=f"Duplicate symbol `{name}` across {len(distinct_files)} files ({span} lines)",
                        detail=f"Identical signature and {span}-line body size detected in: {', '.join(locs)}.",
                        symbol_id=first["id"],
                        qualified_name=first.get("qualified_name"),
                        file_path=first.get("file_path"),
                        line=int(first.get("start_line") or 1),
                        confidence=0.80,
                        evidence=locs,
                        recommended_fix="Verify whether these implementations can share a single helper module.",
                    )
                )
        return findings[:6]
