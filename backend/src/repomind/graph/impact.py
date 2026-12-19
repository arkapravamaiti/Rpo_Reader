"""Impact analysis computing direct/transitive callers, related tests, and unresolved calls."""

from __future__ import annotations

from collections.abc import Sequence

import networkx as nx

from repomind.contracts import (
    GraphEdge,
    GraphNode,
    ImpactAnalysisResult,
    IndexStatus,
    RelationshipType,
    ResolutionType,
)
from repomind.graph.traversal import GraphTraversal, TraversalDirection


class ImpactAnalyzer:
    """Computes level 1-N dependency impact, related tests, and unresolved dependencies."""

    def __init__(self, traversal: GraphTraversal | None = None) -> None:
        self.traversal = traversal or GraphTraversal()

    def analyze(
        self,
        graph: nx.MultiDiGraph,
        symbol_id: str,
        *,
        max_depth: int = 3,
        relationship_types: Sequence[RelationshipType] = (RelationshipType.CALLS,),
        direction: TraversalDirection = "both",
        snapshot_id: str | None = None,
        index_status: IndexStatus = IndexStatus.READY,
    ) -> ImpactAnalysisResult:
        """Compute direct and transitive impact around symbol_id."""
        if not graph.has_node(symbol_id):
            return ImpactAnalysisResult(
                root=symbol_id,
                root_node=None,
                snapshot_id=snapshot_id,
                index_status=index_status,
                levels={d: [] for d in range(1, max_depth + 1)},
            )

        root_node = self.traversal.node_to_model(graph, symbol_id)
        levels, traversed_edges = self.traversal.traverse_levels(
            graph,
            symbol_id,
            max_depth=max_depth,
            direction=direction,
            relationship_types=relationship_types,
            include_unresolved=False,
        )
        incoming, outgoing = self.traversal.get_direct_dependencies(
            graph,
            symbol_id,
            direction="both",
            relationship_types=relationship_types,
            include_unresolved=False,
        )

        # Collect related tests targeting root or any impacted node
        relevant_node_ids: set[str] = {symbol_id}
        for nodes in levels.values():
            for node in nodes:
                relevant_node_ids.add(node.id)

        tests_by_id: dict[str, GraphNode] = {}
        for target_nid in relevant_node_ids:
            for u, _v, _key, data in graph.in_edges(target_nid, keys=True, data=True):
                if (
                    data.get("relationship") == RelationshipType.TESTS.value
                    and data.get("resolution") == ResolutionType.RESOLVED.value
                    and u not in tests_by_id
                ):
                    tests_by_id[u] = self.traversal.node_to_model(graph, u)

        # Collect unresolved outgoing calls/imports from root and traversed nodes
        unresolved: dict[str, GraphEdge] = {}
        for nid in relevant_node_ids:
            for _u, _v, _key, data in graph.out_edges(nid, keys=True, data=True):
                if data.get("resolution") != ResolutionType.RESOLVED.value:
                    edge = self.traversal.edge_to_model(data)
                    unresolved[edge.id] = edge

        return ImpactAnalysisResult(
            root=symbol_id,
            root_node=root_node,
            snapshot_id=snapshot_id,
            index_status=index_status,
            levels=levels,
            incoming=incoming,
            outgoing=outgoing,
            related_tests=sorted(tests_by_id.values(), key=lambda n: (n.qualified_name, n.id)),
            unresolved_dependencies=sorted(
                unresolved.values(),
                key=lambda e: (e.evidence_file_path or "", e.evidence_line or 0, e.id),
            ),
            edges=traversed_edges,
        )
