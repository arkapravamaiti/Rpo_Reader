"""Serialize NetworkX graphs and projections for FastAPI and MCP responses."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

import networkx as nx

from repomind.contracts import (
    GraphEdge,
    GraphNode,
    IndexStatus,
    RelationshipType,
    ResolutionType,
    SerializedGraph,
)
from repomind.graph.traversal import GraphTraversal


class GraphSerializer:
    """Converts NetworkX MultiDiGraphs into filtered, JSON-serializable payloads."""

    def __init__(self, traversal: GraphTraversal | None = None) -> None:
        self.traversal = traversal or GraphTraversal()

    def serialize_subgraph(
        self,
        graph: nx.MultiDiGraph,
        *,
        node_ids: Iterable[str] | None = None,
        relationship_types: Sequence[RelationshipType] | None = None,
        include_unresolved: bool = True,
        snapshot_id: str | None = None,
        index_status: IndexStatus = IndexStatus.READY,
    ) -> SerializedGraph:
        """Serialize either the full graph or a filtered node/relationship projection."""
        selected_ids = set(node_ids) if node_ids is not None else set(graph.nodes)
        allowed_rels = {r.value for r in relationship_types} if relationship_types else None

        nodes: list[GraphNode] = [
            self.traversal.node_to_model(graph, nid)
            for nid in sorted(selected_ids)
            if graph.has_node(nid)
        ]

        edges: list[GraphEdge] = []
        for u, v, _key, data in graph.edges(keys=True, data=True):
            if u not in selected_ids or v not in selected_ids:
                continue
            if allowed_rels is not None and data.get("relationship") not in allowed_rels:
                continue
            if not include_unresolved and data.get("resolution") != ResolutionType.RESOLVED.value:
                continue
            edges.append(self.traversal.edge_to_model(data))

        edges.sort(key=lambda e: (e.evidence_file_path or "", e.evidence_line or 0, e.id))
        return SerializedGraph(
            nodes=nodes,
            edges=edges,
            snapshot_id=snapshot_id,
            index_status=index_status,
        )

    def project_architecture_graph(
        self,
        graph: nx.MultiDiGraph,
        *,
        include_external: bool = False,
        snapshot_id: str | None = None,
        index_status: IndexStatus = IndexStatus.READY,
    ) -> SerializedGraph:
        """Project module-level IMPORTS relationships for the Architecture Graph view."""
        # Map every node to its owning module node ID if available
        file_to_mod: dict[str, str] = {}
        module_nodes: dict[str, GraphNode] = {}
        for nid, attrs in graph.nodes(data=True):
            if attrs.get("node_kind") == "module":
                module_nodes[nid] = self.traversal.node_to_model(graph, nid)
                if attrs.get("file_path"):
                    file_to_mod[attrs["file_path"]] = nid

        projected_nodes: dict[str, GraphNode] = dict(module_nodes)
        projected_edges: dict[tuple[str, str], GraphEdge] = {}

        for u, v, _key, data in graph.edges(keys=True, data=True):
            if data.get("relationship") != RelationshipType.IMPORTS.value:
                continue

            u_attrs = graph.nodes[u]
            v_attrs = graph.nodes[v]

            src_mod = u if u_attrs.get("node_kind") == "module" else file_to_mod.get(u_attrs.get("file_path") or "")
            if src_mod is None:
                continue

            if v_attrs.get("node_kind") == "module":
                dst_mod = v
            elif v_attrs.get("node_kind") == "symbol" and v_attrs.get("file_path"):
                dst_mod = file_to_mod.get(v_attrs["file_path"])
            elif include_external and v_attrs.get("node_kind") == "external":
                dst_mod = v
                projected_nodes[v] = self.traversal.node_to_model(graph, v)
            else:
                continue

            if dst_mod is None or src_mod == dst_mod:
                continue

            pair = (src_mod, dst_mod)
            if pair not in projected_edges:
                projected_edges[pair] = GraphEdge(
                    id=f"arch-{src_mod}->{dst_mod}",
                    source_id=src_mod,
                    target_id=dst_mod,
                    relationship=RelationshipType.IMPORTS,
                    resolution=ResolutionType(data["resolution"]),
                    evidence_file_path=data.get("evidence_file_path"),
                    evidence_line=data.get("evidence_line"),
                    confidence=float(data.get("confidence", 1.0)),
                    expression=data.get("expression"),
                )

        return SerializedGraph(
            nodes=sorted(projected_nodes.values(), key=lambda n: (n.qualified_name, n.id)),
            edges=sorted(projected_edges.values(), key=lambda e: (e.source_id, e.target_id)),
            snapshot_id=snapshot_id,
            index_status=index_status,
        )
