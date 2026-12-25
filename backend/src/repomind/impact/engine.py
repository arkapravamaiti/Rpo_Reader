"""Deterministic multi-level impact traversal, risk assessment, test/API/DB correlation, and report builder."""

from __future__ import annotations

import uuid
from collections import deque
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import networkx as nx

from repomind.contracts import (
    GraphEdge,
    GraphNode,
    RelationshipType,
    ResolutionType,
    ValidatedCitation,
    utc_now,
)
from repomind.graph.traversal import GraphTraversal, TraversalDirection
from repomind.rag.citation_validator import validate_citations

RISK_FORMULA_DOC = (
    "score = min(100, "
    "min(25, direct_dependents * 3) + "
    "min(20, indirect_dependents * 1) + "
    "min(15, affected_modules * 3) + "
    "(15 if api_exposed else 0) + "
    "(10 if database_touched else 0) + "
    "(10 if auth_security_touched else 0) + "
    "(10 if in_cycle else 0) + "
    "(5 if no_direct_tests else 0)). "
    "Thresholds: 0-19 LOW, 20-44 MODERATE, 45-69 HIGH, 70+ CRITICAL. "
    "Heuristic engineering indicator only — NOT a defect probability."
)

_AUTH_TERMS = ("auth", "login", "token", "jwt", "oauth", "permission", "secret", "password", "security", "traversal")
_API_TERMS = ("/api/", "router", "endpoint", "route", "fastapi", "handler", "controller", "app.")
_DB_TERMS = ("sqlite", "database", "store", "schema", "migration", "cursor", "repository_store", "graph_store", "search_store", "conversation_store")


def _classify_risk(
    *,
    direct_count: int,
    indirect_count: int,
    module_count: int,
    api_impact_count: int,
    db_impact_count: int,
    auth_touched: bool,
    in_cycle: bool,
    direct_test_count: int,
) -> tuple[str, int, list[str], dict[str, int]]:
    factors = {
        "direct_dependents": min(25, direct_count * 3),
        "indirect_dependents": min(20, indirect_count * 1),
        "affected_modules": min(15, module_count * 3),
        "api_exposure": 15 if api_impact_count > 0 else 0,
        "database_touch": 10 if db_impact_count > 0 else 0,
        "auth_security_touch": 10 if auth_touched else 0,
        "cycle_participation": 10 if in_cycle else 0,
        "no_direct_tests_identified": 5 if direct_test_count == 0 else 0,
    }
    score = min(100, sum(factors.values()))
    if score >= 70:
        level = "CRITICAL"
    elif score >= 45:
        level = "HIGH"
    elif score >= 20:
        level = "MODERATE"
    else:
        level = "LOW"

    reasons: list[str] = []
    if direct_count:
        reasons.append(f"{direct_count} directly connected component(s) (Level 1).")
    if indirect_count:
        reasons.append(f"{indirect_count} transitively reachable component(s) (Level 2+).")
    if module_count:
        reasons.append(f"Spans {module_count} distinct module(s)/file(s).")
    if api_impact_count:
        reasons.append(f"Touches or reaches {api_impact_count} API/router component(s).")
    if db_impact_count:
        reasons.append(f"Touches or reaches {db_impact_count} database/persistence component(s).")
    if auth_touched:
        reasons.append("Involves authentication, authorization, secret, or security-sensitive symbols.")
    if in_cycle:
        reasons.append("Participates in a statically detected dependency cycle.")
    if direct_test_count == 0:
        reasons.append(
            "No directly linked TESTS edges were identified (note: does not prove no tests exist — dynamic or integration tests may still cover this path)."
        )
    if not reasons:
        reasons.append("Isolated or leaf change with minimal statically observed blast radius.")

    return level, score, reasons, factors


def analyze_change_impact(
    *,
    repository_id: str,
    repo_root: Path,
    snapshot_id: str | None,
    base_snapshot_id: str | None,
    input_mode: str,
    graph: nx.MultiDiGraph,
    seed_node_ids: Sequence[str],
    changed_files: Sequence[str],
    changed_symbols: Sequence[str],
    indexed_paths: set[str],
    cycle_node_ids: set[str],
    direction: TraversalDirection = "incoming",
    max_depth: int = 3,
    relationship_types: Sequence[RelationshipType] | None = None,
    max_nodes: int = 200,
    proposed_change: bool = False,
    change_description: str | None = None,
    snapshot_diff_summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run deterministic, bounded, evidence-backed Phase 6 impact analysis."""
    traversal = GraphTraversal()
    allowed_rels = {r.value for r in relationship_types} if relationship_types else {
        RelationshipType.CALLS.value,
        RelationshipType.IMPORTS.value,
        RelationshipType.INHERITS.value,
    }
    depth_limit = max(1, min(max_depth, 8))

    valid_seeds = [nid for nid in dict.fromkeys(seed_node_ids) if graph.has_node(nid)]
    seed_set = set(valid_seeds)

    # Multi-source bounded BFS with cycle protection and depth tracking
    depth_by_id: dict[str, int] = {nid: 0 for nid in valid_seeds}
    queue: deque[tuple[str, int]] = deque((nid, 0) for nid in valid_seeds)
    collected_edges: dict[str, GraphEdge] = {}
    truncated = False

    while queue:
        curr, d = queue.popleft()
        if d >= depth_limit:
            continue

        neighbors: list[tuple[str, dict[str, Any]]] = []
        if direction in ("incoming", "both"):
            for u, _v, _k, data in graph.in_edges(curr, keys=True, data=True):
                neighbors.append((u, data))
        if direction in ("outgoing", "both"):
            for _u, v, _k, data in graph.out_edges(curr, keys=True, data=True):
                neighbors.append((v, data))

        # Stable deterministic ordering
        neighbors.sort(key=lambda item: (item[0], item[1].get("id", "")))

        for nxt, data in neighbors:
            if data.get("relationship") not in allowed_rels:
                continue
            if data.get("resolution") != ResolutionType.RESOLVED.value:
                continue
            edge_model = traversal.edge_to_model(data)
            collected_edges[edge_model.id] = edge_model
            if nxt not in depth_by_id:
                if len(depth_by_id) >= max_nodes:
                    truncated = True
                    continue
                depth_by_id[nxt] = d + 1
                queue.append((nxt, d + 1))

    # Build node lists grouped by level
    changed_nodes: list[GraphNode] = [traversal.node_to_model(graph, nid) for nid in valid_seeds]
    direct_nodes: list[GraphNode] = []
    indirect_nodes: list[GraphNode] = []
    nodes_by_depth: dict[str, list[GraphNode]] = {}

    for nid in sorted(depth_by_id, key=lambda x: (depth_by_id[x], x)):
        lvl = depth_by_id[nid]
        if lvl == 0:
            continue
        model = traversal.node_to_model(graph, nid)
        nodes_by_depth.setdefault(str(lvl), []).append(model)
        if lvl == 1:
            direct_nodes.append(model)
        else:
            indirect_nodes.append(model)

    all_impacted_ids = set(depth_by_id.keys())
    all_impacted_nodes = changed_nodes + direct_nodes + indirect_nodes

    affected_files_set = {f.replace("\\", "/") for f in changed_files if f}
    for n in all_impacted_nodes:
        if n.file_path:
            affected_files_set.add(n.file_path.replace("\\", "/"))
    affected_files = sorted(affected_files_set)

    # Test Impact Analysis: direct (TESTS edge to seed), indirect (TESTS edge to L1+), uncertain (name/import heuristic)
    direct_tests: dict[str, GraphNode] = {}
    indirect_tests: dict[str, GraphNode] = {}
    uncertain_tests: dict[str, GraphNode] = {}

    for target_nid in all_impacted_ids:
        for u, _v, _k, data in graph.in_edges(target_nid, keys=True, data=True):
            if data.get("relationship") == RelationshipType.TESTS.value and data.get("resolution") == ResolutionType.RESOLVED.value:
                model = traversal.node_to_model(graph, u)
                if target_nid in seed_set:
                    direct_tests[u] = model
                elif u not in direct_tests:
                    indirect_tests[u] = model

    seed_names_lower = {n.name.lower() for n in changed_nodes if len(n.name) >= 4}
    if seed_names_lower:
        for nid, attrs in graph.nodes(data=True):
            if not attrs.get("is_test"):
                continue
            if nid in direct_tests or nid in indirect_tests:
                continue
            n_name = str(attrs.get("name", "")).lower()
            if any(sn in n_name for sn in seed_names_lower):
                uncertain_tests[nid] = traversal.node_to_model(graph, nid)

    # API, Database, and Auth/Security static correlation
    api_impact: list[dict[str, str]] = []
    db_impact: list[dict[str, str]] = []
    auth_touched = False

    for n in all_impacted_nodes:
        haystack = f"{n.qualified_name} {n.file_path or ''} {n.signature or ''}".lower()
        role_tag = "changed" if n.id in seed_set else ("direct" if depth_by_id.get(n.id) == 1 else "indirect")
        if any(t in haystack for t in _API_TERMS):
            api_impact.append({
                "qualified_name": n.qualified_name,
                "file_path": n.file_path or "",
                "kind": role_tag,
                "evidence_status": "inferred_from_path_or_symbol",
            })
        if any(t in haystack for t in _DB_TERMS):
            db_impact.append({
                "qualified_name": n.qualified_name,
                "file_path": n.file_path or "",
                "kind": role_tag,
                "evidence_status": "inferred_from_path_or_symbol",
            })
        if any(t in haystack for t in _AUTH_TERMS):
            auth_touched = True

    in_cycle = any(nid in cycle_node_ids for nid in all_impacted_ids)

    risk_level, risk_score, risk_reasons, risk_factors = _classify_risk(
        direct_count=len(direct_nodes),
        indirect_count=len(indirect_nodes),
        module_count=len(affected_files),
        api_impact_count=len(api_impact),
        db_impact_count=len(db_impact),
        auth_touched=auth_touched,
        in_cycle=in_cycle,
        direct_test_count=len(direct_tests),
    )

    # Collect & validate citations
    raw_citations: list[ValidatedCitation] = []
    for n in changed_nodes[:25]:
        if n.file_path:
            raw_citations.append(
                ValidatedCitation(
                    file_path=n.file_path,
                    start_line=n.start_line or 1,
                    end_line=n.end_line or n.start_line or 1,
                    symbol_id=n.id,
                    symbol_name=n.qualified_name,
                    evidence_type="SYMBOL",
                    retrieval_source="impact_seed",
                    snapshot_id=snapshot_id,
                )
            )
    for e in sorted(collected_edges.values(), key=lambda x: (x.evidence_file_path or "", x.evidence_line or 0))[:40]:
        if e.evidence_file_path:
            raw_citations.append(
                ValidatedCitation(
                    file_path=e.evidence_file_path,
                    start_line=e.evidence_line or 1,
                    end_line=e.evidence_line or 1,
                    symbol_name=f"{e.source_id} -> {e.target_id} ({e.relationship.value})",
                    evidence_type="GRAPH_RELATIONSHIP",
                    retrieval_source="impact_graph",
                    snapshot_id=snapshot_id,
                )
            )
    citations = validate_citations(
        raw_citations,
        repo_root=repo_root,
        indexed_paths=indexed_paths,
        snapshot_id=snapshot_id,
    )

    # Relationship breakdown
    rel_counts: dict[str, int] = {}
    for e in collected_edges.values():
        rel_counts[e.relationship.value] = rel_counts.get(e.relationship.value, 0) + 1

    # Validation plan (suggested tests — never executed automatically)
    suggested_test_files = sorted(
        {
            t.file_path
            for t in [*direct_tests.values(), *indirect_tests.values()]
            if t.file_path
        }
    )
    manual_checks = [
        "Verify static callers at each listed Level 1 evidence line before refactoring signatures.",
        "Confirm runtime behavior for dynamic dispatch, callbacks, or framework routing not captured by static AST analysis.",
    ]
    if api_impact:
        manual_checks.append("Validate affected API request/response contracts and frontend consumers.")
    if db_impact:
        manual_checks.append("Verify SQLite/database queries, migrations, and serialization compatibility manually.")
    if auth_touched:
        manual_checks.append("Review authentication, authorization, and secret-handling trust boundaries.")

    analysis_id = f"imp-{uuid.uuid4().hex[:14]}"
    return {
        "analysis_id": analysis_id,
        "repository_id": repository_id,
        "base_snapshot_id": base_snapshot_id,
        "target_snapshot_id": snapshot_id,
        "input_mode": input_mode,
        "proposed_change": proposed_change,
        "change_description": change_description,
        "direction": direction,
        "max_depth": depth_limit,
        "truncated": truncated,
        "created_at": utc_now().isoformat(),
        "changed_files": list(changed_files),
        "changed_symbols": list(changed_symbols),
        "changed_nodes": [n.model_dump(mode="json") for n in changed_nodes],
        "direct_impact": [n.model_dump(mode="json") for n in direct_nodes],
        "indirect_impact": [n.model_dump(mode="json") for n in indirect_nodes],
        "levels": {k: [n.model_dump(mode="json") for n in v] for k, v in nodes_by_depth.items()},
        "edges": [e.model_dump(mode="json") for e in collected_edges.values()],
        "relationship_counts": rel_counts,
        "affected_files": affected_files,
        "tests": {
            "direct": [n.model_dump(mode="json") for n in sorted(direct_tests.values(), key=lambda x: x.qualified_name)],
            "indirect": [n.model_dump(mode="json") for n in sorted(indirect_tests.values(), key=lambda x: x.qualified_name)],
            "uncertain": [n.model_dump(mode="json") for n in sorted(uncertain_tests.values(), key=lambda x: x.qualified_name)][:20],
            "suggested_files": suggested_test_files,
            "scope_disclaimer": "Tests are identified via static TESTS edges and name heuristics only. 'No tests identified' does not prove no tests exist.",
        },
        "api_impact": api_impact[:25],
        "database_impact": db_impact[:25],
        "risk": {
            "level": risk_level,
            "score": risk_score,
            "factors": risk_factors,
            "reasons": risk_reasons,
            "formula": RISK_FORMULA_DOC,
        },
        "in_cycle": in_cycle,
        "snapshot_diff_summary": snapshot_diff_summary,
        "validation_plan": {
            "suggested_test_files": suggested_test_files,
            "manual_checks": manual_checks,
            "limitations": [
                "Static analysis cannot establish runtime execution frequency or dynamic reflection.",
                "Non-Python files are excluded from AST symbol-level dependency traversal.",
            ],
        },
        "citations": [c.model_dump(mode="json") for c in citations],
        "ai_explanation": None,
    }


def render_markdown_report(report: dict[str, Any]) -> str:
    """Export a deterministic Markdown impact analysis report."""
    risk = report.get("risk", {})
    tests = report.get("tests", {})
    lines = [
        f"# RepoMind Change Impact Report — `{report.get('analysis_id')}`",
        "",
        f"- **Repository:** `{report.get('repository_id')}`",
        f"- **Input Mode:** `{report.get('input_mode')}`{' (Proposed Change — not observed)' if report.get('proposed_change') else ''}",
        f"- **Snapshots:** `{report.get('base_snapshot_id') or 'n/a'}` → `{report.get('target_snapshot_id') or 'n/a'}`",
        f"- **Risk Level:** **{risk.get('level')}** (heuristic score `{risk.get('score')}/100`)",
        f"- **Created:** `{report.get('created_at')}`",
        "",
        "## Risk Reasons",
    ]
    for r in risk.get("reasons", []):
        lines.append(f"- {r}")
    lines.extend([
        "",
        "## Impact Summary",
        f"- Changed components: **{len(report.get('changed_nodes', []))}**",
        f"- Direct impact (L1): **{len(report.get('direct_impact', []))}**",
        f"- Indirect impact (L2+): **{len(report.get('indirect_impact', []))}**",
        f"- Affected files: **{len(report.get('affected_files', []))}**",
        f"- Direct / Indirect / Uncertain tests: **{len(tests.get('direct', []))} / {len(tests.get('indirect', []))} / {len(tests.get('uncertain', []))}**",
        "",
        "## Suggested Validation Plan (Read-Only — Not Executed)",
    ])
    for tf in tests.get("suggested_files", []):
        lines.append(f"- Test file: `{tf}`")
    for mc in report.get("validation_plan", {}).get("manual_checks", []):
        lines.append(f"- {mc}")
    lines.extend(["", f"> {tests.get('scope_disclaimer', '')}"])
    if report.get("ai_explanation"):
        lines.extend(["", "## AI Explanation", str(report["ai_explanation"])])
    return "\n".join(lines)
