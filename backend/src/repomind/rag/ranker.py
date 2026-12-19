"""Rank retrieved symbols by textual relevance, symbol type, and graph proximity."""

from __future__ import annotations

from collections.abc import Sequence

import networkx as nx

from repomind.contracts import (
    RankedSymbol,
    RelationshipType,
    ResolutionType,
    RetrievalCandidate,
    SymbolType,
)

_SYMBOL_TYPE_BONUS: dict[SymbolType, float] = {
    SymbolType.FUNCTION: 1.2,
    SymbolType.ASYNC_FUNCTION: 1.2,
    SymbolType.METHOD: 1.15,
    SymbolType.ASYNC_METHOD: 1.15,
    SymbolType.CLASS: 0.9,
    SymbolType.MODULE: 0.4,
}


class ContextRanker:
    """Ranks retrieval candidates using relevance, symbol kind, and graph proximity."""

    def rank(
        self,
        candidates: Sequence[RetrievalCandidate],
        *,
        graph: nx.MultiDiGraph,
        query: str = "",
        limit: int = 10,
    ) -> list[RankedSymbol]:
        """Score and sort RetrievalCandidates deterministically."""
        if not candidates or limit <= 0:
            return []

        query_mentions_test = "test" in query.lower()

        # Identify high-confidence seed nodes to reward graph neighbors connected to seeds
        seed_ids: set[str] = set()
        for cand in candidates:
            if cand.exact_score >= 6.0 or cand.fts_score > 0.5:
                seed_ids.add(cand.symbol_id)

        ranked: list[RankedSymbol] = []
        for cand in candidates:
            is_test = bool(graph.nodes[cand.symbol_id].get("is_test", False)) if graph.has_node(cand.symbol_id) else False

            degree = 0
            seed_neighbor_hits = 0
            if graph.has_node(cand.symbol_id):
                for u, _v, _k, data in graph.in_edges(cand.symbol_id, keys=True, data=True):
                    if data.get("resolution") == ResolutionType.RESOLVED.value and data.get("relationship") in {
                        RelationshipType.CALLS.value,
                        RelationshipType.INHERITS.value,
                        RelationshipType.TESTS.value,
                    }:
                        degree += 1
                        if u in seed_ids and u != cand.symbol_id:
                            seed_neighbor_hits += 1
                for _u, v, _k, data in graph.out_edges(cand.symbol_id, keys=True, data=True):
                    if data.get("resolution") == ResolutionType.RESOLVED.value and data.get("relationship") in {
                        RelationshipType.CALLS.value,
                        RelationshipType.INHERITS.value,
                        RelationshipType.TESTS.value,
                    }:
                        degree += 1
                        if v in seed_ids and v != cand.symbol_id:
                            seed_neighbor_hits += 1

            type_bonus = _SYMBOL_TYPE_BONUS.get(cand.symbol_type, 0.5) if cand.symbol_type else 0.5
            proximity_bonus = min(degree, 8) * 0.15 + min(seed_neighbor_hits, 4) * 0.6
            test_adjustment = 0.0 if (not is_test or query_mentions_test) else -1.5

            total_score = (
                cand.exact_score * 3.0
                + cand.fts_score * 1.5
                + cand.semantic_score * 4.0
                + type_bonus
                + proximity_bonus
                + test_adjustment
            )

            ranked.append(
                RankedSymbol(
                    symbol_id=cand.symbol_id,
                    qualified_name=cand.qualified_name,
                    name=cand.name,
                    symbol_type=cand.symbol_type,
                    file_path=cand.file_path,
                    start_line=cand.start_line,
                    end_line=cand.end_line,
                    signature=cand.signature,
                    content=cand.content,
                    score=round(total_score, 4),
                    graph_degree=degree,
                    is_test=is_test,
                )
            )

        ranked.sort(key=lambda r: (-r.score, r.qualified_name, r.symbol_id))
        return ranked[:limit]
