"""Graph accuracy metrics: edge precision/recall, impact precision/recall, and path accuracy."""

from __future__ import annotations

from pydantic import BaseModel

from repomind.contracts import RelationshipType, ResolutionType, ResolvedGraph


class GraphEvaluationMetrics(BaseModel):
    """Aggregated graph accuracy metrics across evaluation cases."""

    edge_precision: float = 1.0
    edge_recall: float = 1.0
    impact_precision: float = 1.0
    impact_recall: float = 1.0
    execution_path_accuracy: float = 1.0
    evaluated_edge_cases: int = 0
    evaluated_impact_cases: int = 0
    evaluated_path_cases: int = 0


def compute_precision_recall(predicted: set, expected: set) -> tuple[float, float]:
    """Compute (precision, recall) handling empty sets deterministically."""
    if not expected and not predicted:
        return (1.0, 1.0)
    if not expected:
        return (0.0, 1.0)
    if not predicted:
        return (1.0, 0.0)
    tp = len(predicted & expected)
    return (tp / len(predicted), tp / len(expected))


def compute_graph_metrics(
    *,
    resolved_graph: ResolvedGraph,
    case_edge_expectations: list[list[tuple[str, str, str]]],
    case_impact_pairs: list[tuple[set[str], set[str]]],
    case_path_pairs: list[tuple[list[list[str]], list[str]]],
) -> GraphEvaluationMetrics:
    """Compute edge precision/recall, impact precision/recall, and execution path accuracy."""
    qname_by_id = {n.id: n.qualified_name for n in resolved_graph.nodes}
    actual_resolved_edges = {
        (qname_by_id[e.source_id], qname_by_id[e.target_id], e.relationship.value)
        for e in resolved_graph.edges
        if e.resolution == ResolutionType.RESOLVED
        and e.source_id in qname_by_id
        and e.target_id in qname_by_id
        and e.relationship in (RelationshipType.CALLS, RelationshipType.IMPORTS, RelationshipType.INHERITS, RelationshipType.TESTS)
    }

    edge_precisions: list[float] = []
    edge_recalls: list[float] = []
    for expected_edges in case_edge_expectations:
        if not expected_edges:
            continue
        exp_set = set(expected_edges)
        involved_roots = {src for src, _dst, _rel in exp_set} | {dst for _src, dst, _rel in exp_set}
        # Evaluate recall on all expected edges and precision on edges touching those expected roots
        # when checking CALLS edges in the case
        exp_rels = {rel for _s, _d, rel in exp_set}
        relevant_actual = {
            edge for edge in actual_resolved_edges
            if edge[2] in exp_rels and (edge[0] in involved_roots and edge[1] in involved_roots or edge in exp_set)
        }
        prec, rec = compute_precision_recall(relevant_actual, exp_set)
        edge_precisions.append(prec)
        edge_recalls.append(rec)

    impact_precisions: list[float] = []
    impact_recalls: list[float] = []
    for predicted_nodes, expected_nodes in case_impact_pairs:
        if not expected_nodes and not predicted_nodes:
            continue
        prec, rec = compute_precision_recall(predicted_nodes, expected_nodes)
        impact_precisions.append(prec)
        impact_recalls.append(rec)

    path_scores: list[float] = []
    for predicted_paths, expected_path in case_path_pairs:
        if not expected_path:
            continue
        path_scores.append(1.0 if expected_path in predicted_paths else 0.0)

    return GraphEvaluationMetrics(
        edge_precision=round(sum(edge_precisions) / len(edge_precisions), 4) if edge_precisions else 1.0,
        edge_recall=round(sum(edge_recalls) / len(edge_recalls), 4) if edge_recalls else 1.0,
        impact_precision=round(sum(impact_precisions) / len(impact_precisions), 4) if impact_precisions else 1.0,
        impact_recall=round(sum(impact_recalls) / len(impact_recalls), 4) if impact_recalls else 1.0,
        execution_path_accuracy=round(sum(path_scores) / len(path_scores), 4) if path_scores else 1.0,
        evaluated_edge_cases=len(edge_precisions),
        evaluated_impact_cases=len(impact_precisions),
        evaluated_path_cases=len(path_scores),
    )
