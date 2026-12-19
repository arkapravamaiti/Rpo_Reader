"""Construct and validate a NetworkX MultiDiGraph from resolved nodes and edges."""

from __future__ import annotations

import networkx as nx

from repomind.contracts import ResolvedGraph
from repomind.exceptions import StorageError


class GraphBuilder:
    """Builds a directed, typed NetworkX MultiDiGraph from a ResolvedGraph."""

    def build(self, resolved: ResolvedGraph) -> nx.MultiDiGraph:
        """Construct an nx.MultiDiGraph and validate all node and edge references."""
        graph = nx.MultiDiGraph(repository_id=resolved.repository_id)

        for node in resolved.nodes:
            graph.add_node(
                node.id,
                node_kind=node.node_kind,
                qualified_name=node.qualified_name,
                name=node.name,
                symbol_type=node.symbol_type.value if node.symbol_type else None,
                file_path=node.file_path,
                start_line=node.start_line,
                end_line=node.end_line,
                signature=node.signature,
                parent_class=node.parent_class,
                is_test=node.is_test,
            )

        for edge in resolved.edges:
            if not graph.has_node(edge.source_id) or not graph.has_node(edge.target_id):
                raise StorageError(
                    "Edge references missing source or target node.",
                    details={
                        "edge_id": edge.id,
                        "source_id": edge.source_id,
                        "target_id": edge.target_id,
                    },
                )
            graph.add_edge(
                edge.source_id,
                edge.target_id,
                key=edge.id,
                id=edge.id,
                source_id=edge.source_id,
                target_id=edge.target_id,
                relationship=edge.relationship.value,
                resolution=edge.resolution.value,
                evidence_file_path=edge.evidence_file_path,
                evidence_line=edge.evidence_line,
                confidence=edge.confidence,
                expression=edge.expression,
                resolution_category=edge.resolution_category,
            )

        self.validate(graph)
        return graph

    @staticmethod
    def validate(graph: nx.MultiDiGraph) -> None:
        """Verify structural invariants of the dependency multigraph."""
        for u, v, _key, data in graph.edges(keys=True, data=True):
            if not graph.has_node(u) or not graph.has_node(v):
                raise StorageError(
                    "Graph contains an edge with a dangling node reference.",
                    details={"source_id": u, "target_id": v},
                )
            if "relationship" not in data or "resolution" not in data:
                raise StorageError(
                    "Graph edge is missing required relationship or resolution metadata.",
                    details={"source_id": u, "target_id": v},
                )
