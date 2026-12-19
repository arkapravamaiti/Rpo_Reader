"""Assemble token-budgeted, evidence-backed Graph RAG context packages."""

from __future__ import annotations

from collections.abc import Sequence

import networkx as nx

from repomind.contracts import (
    ContextSymbolEntry,
    EvidenceItem,
    EvidencePack,
    GraphEdge,
    GraphNode,
    IndexStatus,
    RankedSymbol,
    RelationshipType,
)
from repomind.graph.impact import ImpactAnalyzer
from repomind.rag.ranker import ContextRanker
from repomind.rag.retriever import CodeRetriever
from repomind.storage.database import DatabaseManager


def estimate_tokens(text: str) -> int:
    """Deterministically approximate token count (~4 characters per token)."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def _truncate_to_tokens(text: str, max_tokens: int) -> str:
    """Truncate text cleanly to fit within max_tokens."""
    if max_tokens <= 0:
        return ""
    max_chars = max_tokens * 4
    if len(text) <= max_chars:
        return text
    suffix = "\n# ...[truncated]"
    if max_chars <= len(suffix):
        return text[:max_chars]
    return text[: max_chars - len(suffix)].rstrip() + suffix


class ContextBuilder:
    """Builds bounded EvidencePacks combining retrieved roots, graph neighbors, tests, and citations."""

    def __init__(
        self,
        retriever: CodeRetriever,
        ranker: ContextRanker,
        impact_analyzer: ImpactAnalyzer,
        db: DatabaseManager,
    ) -> None:
        self.retriever = retriever
        self.ranker = ranker
        self.impact_analyzer = impact_analyzer
        self.db = db

    def _load_chunks_for_symbols(
        self,
        snapshot_id: str,
        symbol_ids: Sequence[str],
    ) -> dict[str, str]:
        """Fetch stored symbol source chunks for snapshot_id."""
        unique_ids = list(dict.fromkeys(symbol_ids))
        if not unique_ids:
            return {}
        placeholders = ",".join("?" for _ in unique_ids)
        with self.db.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT symbol_id, content
                FROM code_chunks
                WHERE snapshot_id = ? AND symbol_id IN ({placeholders})
                """,
                [snapshot_id, *unique_ids],
            ).fetchall()
        return {row["symbol_id"]: row["content"] for row in rows if row["symbol_id"]}

    @staticmethod
    def _edge_to_evidence(graph: nx.MultiDiGraph, edge: GraphEdge) -> EvidenceItem:
        src_qname = (
            graph.nodes[edge.source_id].get("qualified_name", edge.source_id)
            if graph.has_node(edge.source_id)
            else edge.source_id
        )
        dst_qname = (
            graph.nodes[edge.target_id].get("qualified_name", edge.target_id)
            if graph.has_node(edge.target_id)
            else edge.target_id
        )
        return EvidenceItem(
            source_qualified_name=src_qname,
            target_qualified_name=dst_qname,
            relationship=edge.relationship,
            resolution=edge.resolution,
            file_path=edge.evidence_file_path,
            line=edge.evidence_line,
            expression=edge.expression,
        )

    def build_context(
        self,
        query: str,
        *,
        snapshot_id: str,
        graph: nx.MultiDiGraph,
        index_status: IndexStatus = IndexStatus.READY,
        token_budget: int = 4_000,
        max_roots: int = 2,
        max_depth: int = 3,
        precomputed_ranked: Sequence[RankedSymbol] | None = None,
    ) -> EvidencePack:
        """Retrieve, rank, traverse, and package bounded Graph RAG context for query."""
        if precomputed_ranked is not None:
            ranked_roots = list(precomputed_ranked)[: max(1, max_roots)]
        else:
            candidates = self.retriever.retrieve(
                query,
                snapshot_id=snapshot_id,
                graph=graph,
                limit=12,
            )
            ranked_roots = self.ranker.rank(
                candidates,
                graph=graph,
                query=query,
                limit=max(1, max_roots),
            )

        if not ranked_roots:
            return EvidencePack(
                query=query,
                snapshot_id=snapshot_id,
                index_status=index_status,
                token_budget=token_budget,
                estimated_tokens=0,
                truncated=False,
            )

        remaining_tokens = token_budget
        truncated = False
        used_tokens = 0

        def _consume(text: str) -> tuple[str, bool]:
            nonlocal remaining_tokens, used_tokens, truncated
            cost = estimate_tokens(text)
            if cost <= remaining_tokens:
                remaining_tokens -= cost
                used_tokens += cost
                return (text, True)
            if remaining_tokens > 0:
                clipped = _truncate_to_tokens(text, remaining_tokens)
                clipped_cost = estimate_tokens(clipped)
                remaining_tokens = max(0, remaining_tokens - clipped_cost)
                used_tokens += clipped_cost
                truncated = True
                return (clipped, True)
            truncated = True
            return ("", False)

        # 1. Expand graph around top ranked root symbol(s)
        primary_root = ranked_roots[0]
        impact = self.impact_analyzer.analyze(
            graph,
            primary_root.symbol_id,
            max_depth=max_depth,
            relationship_types=(RelationshipType.CALLS, RelationshipType.INHERITS),
            direction="both",
            snapshot_id=snapshot_id,
            index_status=index_status,
        )

        # Determine incoming/outgoing direction tags for Level 1 nodes
        incoming_sources = {e.source_id for e in impact.incoming}
        outgoing_targets = {e.target_id for e in impact.outgoing}

        # Pre-load chunks only for symbols whose content is not already cached on ranked_roots
        level1_nodes = impact.levels.get(1, [])
        have_content = {r.symbol_id for r in ranked_roots if r.content}
        needed_ids = [
            *(r.symbol_id for r in ranked_roots if r.symbol_id not in have_content),
            *(n.id for n in level1_nodes if n.id not in have_content),
            *(t.id for t in impact.related_tests if t.id not in have_content),
        ]
        chunk_map = self._load_chunks_for_symbols(snapshot_id, needed_ids)

        # 2. Root symbols (Always include source within budget)
        root_entries: list[ContextSymbolEntry] = []
        seen_symbol_ids: set[str] = set()
        for root in ranked_roots:
            seen_symbol_ids.add(root.symbol_id)
            raw_source = root.content or chunk_map.get(root.symbol_id, "") or (root.signature or root.qualified_name)
            header = f"{root.qualified_name} ({root.file_path}:{root.start_line}-{root.end_line})"
            _, header_ok = _consume(header)
            if not header_ok:
                break
            source_text, src_ok = _consume(raw_source)
            root_entries.append(
                ContextSymbolEntry(
                    symbol_id=root.symbol_id,
                    qualified_name=root.qualified_name,
                    name=root.name,
                    symbol_type=root.symbol_type,
                    file_path=root.file_path,
                    start_line=root.start_line,
                    end_line=root.end_line,
                    signature=root.signature,
                    depth=0,
                    direction="root",
                    source=source_text if src_ok else None,
                    is_test=root.is_test,
                )
            )

        # 3. Direct dependencies metadata (Level 1 — always include metadata before spending budget on snippets)
        direct_entries: list[ContextSymbolEntry] = []
        for node in level1_nodes:
            if node.id in seen_symbol_ids or node.node_kind != "symbol":
                continue
            seen_symbol_ids.add(node.id)
            direction = (
                "both"
                if (node.id in incoming_sources and node.id in outgoing_targets)
                else ("caller" if node.id in incoming_sources else "callee")
            )
            meta = f"{node.qualified_name} ({node.file_path or ''}:{node.start_line or 0})"
            _, meta_ok = _consume(meta)
            if not meta_ok:
                break

            direct_entries.append(
                ContextSymbolEntry(
                    symbol_id=node.id,
                    qualified_name=node.qualified_name,
                    name=node.name,
                    symbol_type=node.symbol_type,
                    file_path=node.file_path,
                    start_line=node.start_line,
                    end_line=node.end_line,
                    signature=node.signature,
                    depth=1,
                    direction=direction,
                    source=None,
                    is_test=node.is_test,
                )
            )

        # 4. Related tests metadata (Section 13: Always retrieve test metadata)
        test_entries: list[ContextSymbolEntry] = []
        for test_node in impact.related_tests:
            meta = f"test {test_node.qualified_name} ({test_node.file_path or ''}:{test_node.start_line or 0})"
            _, meta_ok = _consume(meta)
            if not meta_ok:
                break
            test_entries.append(
                ContextSymbolEntry(
                    symbol_id=test_node.id,
                    qualified_name=test_node.qualified_name,
                    name=test_node.name,
                    symbol_type=test_node.symbol_type,
                    file_path=test_node.file_path,
                    start_line=test_node.start_line,
                    end_line=test_node.end_line,
                    signature=test_node.signature,
                    depth=1,
                    direction="test",
                    source=None,
                    is_test=True,
                )
            )

        # 4b. Allocate remaining budget to Level 1 dependency snippets, then test snippets
        for entry in direct_entries:
            snippet = chunk_map.get(entry.symbol_id, "")
            if snippet and remaining_tokens >= estimate_tokens(snippet):
                entry.source, _ = _consume(snippet)
            elif snippet:
                truncated = True

        for entry in test_entries:
            snippet = chunk_map.get(entry.symbol_id, "")
            if snippet and remaining_tokens >= estimate_tokens(snippet):
                entry.source, _ = _consume(snippet)

        # 5. Indirect dependencies (Level 2..N metadata only per context policy)
        indirect_entries: list[ContextSymbolEntry] = []
        for depth in sorted(impact.levels.keys()):
            if depth < 2:
                continue
            for node in impact.levels[depth]:
                if node.id in seen_symbol_ids or node.node_kind != "symbol":
                    continue
                seen_symbol_ids.add(node.id)
                meta = f"{node.qualified_name} ({node.file_path or ''}:{node.start_line or 0})"
                _, meta_ok = _consume(meta)
                if not meta_ok:
                    break
                indirect_entries.append(
                    ContextSymbolEntry(
                        symbol_id=node.id,
                        qualified_name=node.qualified_name,
                        name=node.name,
                        symbol_type=node.symbol_type,
                        file_path=node.file_path,
                        start_line=node.start_line,
                        end_line=node.end_line,
                        signature=node.signature,
                        depth=depth,
                        direction="transitive",
                        source=None,
                        is_test=node.is_test,
                    )
                )

        # 6. Deduplicated source evidence and unresolved dependencies
        evidence_items: list[EvidenceItem] = []
        seen_evidence: set[tuple[str, str, str, str | None, int | None]] = set()
        for edge in impact.edges:
            item = self._edge_to_evidence(graph, edge)
            ev_key = (
                item.source_qualified_name,
                item.target_qualified_name,
                item.relationship.value,
                item.file_path,
                item.line,
            )
            if ev_key not in seen_evidence:
                seen_evidence.add(ev_key)
                evidence_items.append(item)

        unresolved_items: list[EvidenceItem] = []
        seen_unres: set[tuple[str, str, str, str | None, int | None]] = set()
        for edge in impact.unresolved_dependencies:
            item = self._edge_to_evidence(graph, edge)
            ev_key = (
                item.source_qualified_name,
                item.target_qualified_name,
                item.relationship.value,
                item.file_path,
                item.line,
            )
            if ev_key not in seen_unres:
                seen_unres.add(ev_key)
                unresolved_items.append(item)

        return EvidencePack(
            query=query,
            root_symbols=root_entries,
            direct_dependencies=direct_entries,
            indirect_dependencies=indirect_entries,
            relevant_tests=test_entries,
            source_evidence=evidence_items,
            unresolved_dependencies=unresolved_items,
            snapshot_id=snapshot_id,
            index_status=index_status,
            token_budget=token_budget,
            estimated_tokens=used_tokens,
            truncated=truncated,
        )
