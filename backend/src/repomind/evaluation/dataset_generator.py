"""Generate deterministic benchmark datasets from known AST and graph ground truth."""

from __future__ import annotations

from collections import defaultdict

from repomind.contracts import RelationshipType, ResolutionType, ResolvedGraph
from repomind.evaluation.ground_truth import (
    CitationExpectation,
    DatasetType,
    EvaluationCase,
    GroundTruthDataset,
)


class DeterministicDatasetGenerator:
    """Derives reproducible evaluation cases from a validated ResolvedGraph."""

    def generate_from_graph(
        self,
        resolved: ResolvedGraph,
        *,
        dataset_name: str = "deterministic-baseline",
        max_cases: int = 25,
    ) -> GroundTruthDataset:
        """Create deterministic caller, callee, and citation questions from resolved graph facts."""
        node_by_id = {n.id: n for n in resolved.nodes}
        incoming_callers: dict[str, list[tuple[str, str | None, int | None]]] = defaultdict(list)
        outgoing_callees: dict[str, list[tuple[str, str | None, int | None]]] = defaultdict(list)

        for edge in resolved.edges:
            if (
                edge.relationship == RelationshipType.CALLS
                and edge.resolution == ResolutionType.RESOLVED
                and edge.source_id in node_by_id
                and edge.target_id in node_by_id
            ):
                src = node_by_id[edge.source_id]
                dst = node_by_id[edge.target_id]
                if src.node_kind == "symbol" and dst.node_kind == "symbol":
                    incoming_callers[dst.id].append((src.qualified_name, edge.evidence_file_path, edge.evidence_line))
                    outgoing_callees[src.id].append((dst.qualified_name, edge.evidence_file_path, edge.evidence_line))

        cases: list[EvaluationCase] = []
        idx = 1

        # 1. Caller questions ("Which functions call <target>?")
        for target_id in sorted(incoming_callers.keys(), key=lambda nid: node_by_id[nid].qualified_name):
            if len(cases) >= max_cases:
                break
            target = node_by_id[target_id]
            caller_entries = incoming_callers[target_id]
            callers = sorted({c[0] for c in caller_entries})
            citations = [
                CitationExpectation(file_path=fp, line=ln)
                for _c, fp, ln in caller_entries
                if fp and ln
            ]
            cases.append(
                EvaluationCase(
                    id=f"det-{idx:03d}",
                    dataset_type=DatasetType.DETERMINISTIC,
                    question=f"Which functions call {target.qualified_name}?",
                    root_symbol=target.qualified_name,
                    expected_symbols=[target.qualified_name],
                    expected_dependencies=callers,
                    expected_edges=[(c, target.qualified_name, RelationshipType.CALLS.value) for c in callers],
                    expected_impact_nodes=callers,
                    expected_citations=citations,
                )
            )
            idx += 1

        # 2. Callee questions ("What does <source> call?")
        for src_id in sorted(outgoing_callees.keys(), key=lambda nid: node_by_id[nid].qualified_name):
            if len(cases) >= max_cases:
                break
            src = node_by_id[src_id]
            callee_entries = outgoing_callees[src_id]
            callees = sorted({c[0] for c in callee_entries})
            citations = [
                CitationExpectation(file_path=fp, line=ln)
                for _c, fp, ln in callee_entries
                if fp and ln
            ]
            cases.append(
                EvaluationCase(
                    id=f"det-{idx:03d}",
                    dataset_type=DatasetType.DETERMINISTIC,
                    question=f"Where is {src.qualified_name} defined and which functions does it call?",
                    root_symbol=src.qualified_name,
                    expected_symbols=[src.qualified_name],
                    expected_dependencies=callees,
                    expected_edges=[(src.qualified_name, c, RelationshipType.CALLS.value) for c in callees],
                    expected_citations=citations,
                )
            )
            idx += 1

        return GroundTruthDataset(
            name=dataset_name,
            repository_id=resolved.repository_id,
            cases=cases,
        )
