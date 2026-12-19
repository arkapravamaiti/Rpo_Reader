"""Graph traversal algorithms for callers, callees, depth 1-N neighborhoods, and paths."""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from typing import Literal

import networkx as nx

from repomind.contracts import (
    GraphEdge,
    GraphNode,
    RelationshipType,
    ResolutionType,
    SymbolType,
)

TraversalDirection = Literal["incoming", "outgoing", "both"]


class GraphTraversal:
    """Deterministic BFS and path queries on a RepoMind MultiDiGraph."""

    @staticmethod
    def node_to_model(graph: nx.MultiDiGraph, node_id: str) -> GraphNode:
        """Convert a NetworkX node attribute dict back into a GraphNode contract."""
        attrs = graph.nodes[node_id]
        raw_sym_type = attrs.get("symbol_type")
        return GraphNode(
            id=node_id,
            node_kind=attrs["node_kind"],
            qualified_name=attrs["qualified_name"],
            name=attrs["name"],
            symbol_type=SymbolType(raw_sym_type) if raw_sym_type else None,
            file_path=attrs.get("file_path"),
            start_line=attrs.get("start_line"),
            end_line=attrs.get("end_line"),
            signature=attrs.get("signature"),
            parent_class=attrs.get("parent_class"),
            is_test=bool(attrs.get("is_test", False)),
        )

    @staticmethod
    def edge_to_model(data: dict) -> GraphEdge:
        """Convert a NetworkX edge attribute dict back into a GraphEdge contract."""
        return GraphEdge(
            id=data["id"],
            source_id=data["source_id"],
            target_id=data["target_id"],
            relationship=RelationshipType(data["relationship"]),
            resolution=ResolutionType(data["resolution"]),
            evidence_file_path=data.get("evidence_file_path"),
            evidence_line=data.get("evidence_line"),
            confidence=float(data.get("confidence", 1.0)),
            expression=data.get("expression"),
            resolution_category=data.get("resolution_category"),
        )

    def get_direct_dependencies(
        self,
        graph: nx.MultiDiGraph,
        node_id: str,
        *,
        direction: TraversalDirection = "both",
        relationship_types: Sequence[RelationshipType] = (RelationshipType.CALLS,),
        include_unresolved: bool = False,
    ) -> tuple[list[GraphEdge], list[GraphEdge]]:
        """Return (incoming_edges, outgoing_edges) matching relationship and resolution filters."""
        if not graph.has_node(node_id):
            return ([], [])

        allowed_rels = {rel.value for rel in relationship_types}
        incoming: list[GraphEdge] = []
        outgoing: list[GraphEdge] = []

        if direction in ("incoming", "both"):
            for _u, _v, _key, data in graph.in_edges(node_id, keys=True, data=True):
                if data.get("relationship") not in allowed_rels:
                    continue
                if not include_unresolved and data.get("resolution") != ResolutionType.RESOLVED.value:
                    continue
                incoming.append(self.edge_to_model(data))

        if direction in ("outgoing", "both"):
            for _u, _v, _key, data in graph.out_edges(node_id, keys=True, data=True):
                if data.get("relationship") not in allowed_rels:
                    continue
                if not include_unresolved and data.get("resolution") != ResolutionType.RESOLVED.value:
                    continue
                outgoing.append(self.edge_to_model(data))

        incoming.sort(key=lambda e: (e.evidence_file_path or "", e.evidence_line or 0, e.id))
        outgoing.sort(key=lambda e: (e.evidence_file_path or "", e.evidence_line or 0, e.id))
        return (incoming, outgoing)

    def traverse_levels(
        self,
        graph: nx.MultiDiGraph,
        root_id: str,
        *,
        max_depth: int = 3,
        direction: TraversalDirection = "both",
        relationship_types: Sequence[RelationshipType] = (RelationshipType.CALLS,),
        include_unresolved: bool = False,
    ) -> tuple[dict[int, list[GraphNode]], list[GraphEdge]]:
        """Find nodes at depths 1..max_depth and collect all traversed edges."""
        levels: dict[int, list[GraphNode]] = {depth: [] for depth in range(1, max_depth + 1)}
        if not graph.has_node(root_id) or max_depth < 1:
            return (levels, [])

        allowed_rels = {rel.value for rel in relationship_types}
        visited: set[str] = {root_id}
        queue: deque[tuple[str, int]] = deque([(root_id, 0)])
        collected_edges: dict[str, GraphEdge] = {}

        while queue:
            current_id, depth = queue.popleft()
            if depth >= max_depth:
                continue

            next_depth = depth + 1
            candidate_edges: list[tuple[str, GraphEdge]] = []

            if direction in ("incoming", "both"):
                for u, _v, _key, data in graph.in_edges(current_id, keys=True, data=True):
                    if data.get("relationship") not in allowed_rels:
                        continue
                    if not include_unresolved and data.get("resolution") != ResolutionType.RESOLVED.value:
                        continue
                    candidate_edges.append((u, self.edge_to_model(data)))

            if direction in ("outgoing", "both"):
                for _u, v, _key, data in graph.out_edges(current_id, keys=True, data=True):
                    if data.get("relationship") not in allowed_rels:
                        continue
                    if not include_unresolved and data.get("resolution") != ResolutionType.RESOLVED.value:
                        continue
                    candidate_edges.append((v, self.edge_to_model(data)))

            for neighbor_id, edge in candidate_edges:
                collected_edges[edge.id] = edge
                if neighbor_id not in visited:
                    visited.add(neighbor_id)
                    levels[next_depth].append(self.node_to_model(graph, neighbor_id))
                    queue.append((neighbor_id, next_depth))

        for depth in levels:
            levels[depth].sort(key=lambda n: (n.qualified_name, n.id))

        ordered_edges = sorted(
            collected_edges.values(),
            key=lambda e: (e.evidence_file_path or "", e.evidence_line or 0, e.id),
        )
        return (levels, ordered_edges)

    def find_execution_paths(
        self,
        graph: nx.MultiDiGraph,
        start_id: str,
        target_id: str,
        *,
        max_depth: int = 8,
        max_paths: int = 10,
    ) -> list[list[GraphNode]]:
        """Find simple directed CALLS paths from start_id to target_id up to max_depth."""
        if not graph.has_node(start_id) or not graph.has_node(target_id):
            return []
        if start_id == target_id:
            return [[self.node_to_model(graph, start_id)]]

        # Build lightweight directed CALLS view so simple_paths respects relationship type
        call_view = nx.DiGraph()
        for u, v, _key, data in graph.edges(keys=True, data=True):
            if (
                data.get("relationship") == RelationshipType.CALLS.value
                and data.get("resolution") == ResolutionType.RESOLVED.value
            ):
                call_view.add_edge(u, v)

        if not call_view.has_node(start_id) or not call_view.has_node(target_id):
            return []

        results: list[list[GraphNode]] = []
        for path in nx.all_simple_paths(call_view, source=start_id, target=target_id, cutoff=max_depth):
            results.append([self.node_to_model(graph, nid) for nid in path])
            if len(results) >= max_paths:
                break
        return results
