"""Hybrid exact-identifier, FTS5, and optional local embedding code retriever."""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence
from typing import Protocol

import networkx as nx

from repomind.contracts import RetrievalCandidate, SymbolType
from repomind.storage.database import DatabaseManager
from repomind.storage.search_store import SearchStore

_DOTTED_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+")
_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_CAMEL_SPLIT_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_TOKEN_SPLIT_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "do",
        "does",
        "for",
        "from",
        "how",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "what",
        "where",
        "which",
        "who",
        "why",
        "with",
    }
)


class EmbeddingProvider(Protocol):
    """Optional local embedding provider interface (no external API required)."""

    def embed_query(self, text: str) -> list[float]:
        """Return embedding vector for a query string."""

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        """Return embedding vectors for a sequence of candidate texts."""


def extract_query_terms(query: str) -> tuple[list[str], list[str]]:
    """Return (exact_identifiers, search_keywords) extracted from a query string."""
    dotted = _DOTTED_IDENT_RE.findall(query)
    raw_idents = _IDENT_RE.findall(query)

    exact_identifiers: list[str] = []
    seen_exact: set[str] = set()
    for ident in [*dotted, *raw_idents]:
        if ident.lower() in _STOPWORDS:
            continue
        if ident not in seen_exact:
            seen_exact.add(ident)
            exact_identifiers.append(ident)

    keywords: list[str] = []
    seen_kw: set[str] = set()
    for ident in raw_idents:
        lower = ident.lower()
        if lower in _STOPWORDS or len(lower) < 2:
            continue
        if lower not in seen_kw:
            seen_kw.add(lower)
            keywords.append(lower)
        # Expand snake_case and CamelCase sub-tokens for FTS5 recall
        for part in ident.split("_"):
            for camel_part in _CAMEL_SPLIT_RE.split(part):
                sub = camel_part.lower()
                if len(sub) >= 2 and sub not in _STOPWORDS and sub not in seen_kw:
                    seen_kw.add(sub)
                    keywords.append(sub)

    return (exact_identifiers, keywords)


def _cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return max(0.0, dot / (norm_a * norm_b))


class LocalLexicalEmbedder:
    """Zero-dependency hashed sub-token & trigram cosine embedder for local semantic scoring."""

    def __init__(self, dims: int = 128) -> None:
        self.dims = dims

    def _featurize(self, text: str) -> list[float]:
        vec = [0.0] * self.dims
        sample = text[:360]
        raw_tokens = _TOKEN_SPLIT_RE.findall(_CAMEL_SPLIT_RE.sub(" ", sample).lower())
        features = [t for t in raw_tokens if len(t) >= 2 and t not in _STOPWORDS]
        if not features and sample:
            features = [sample.lower()]
        for feat in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=4).digest()
            idx = int.from_bytes(digest, "little") % self.dims
            vec[idx] += 1.0
        return vec

    def embed_query(self, text: str) -> list[float]:
        return self._featurize(text)

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._featurize(t) for t in texts]


class CodeRetriever:
    """Retrieves relevant symbols using exact graph matching, FTS5, and local semantic embeddings."""

    def __init__(
        self,
        search_store: SearchStore,
        db: DatabaseManager,
        embedding_provider: EmbeddingProvider | None = None,
    ) -> None:
        self.search_store = search_store
        self.db = db
        self.embedding_provider: EmbeddingProvider = embedding_provider or LocalLexicalEmbedder()

    def _load_chunk_by_symbol(self, snapshot_id: str, symbol_ids: Sequence[str]) -> dict[str, str]:
        """Fetch stored chunk content for symbol IDs in snapshot_id."""
        if not symbol_ids:
            return {}
        placeholders = ",".join("?" for _ in symbol_ids)
        with self.db.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT symbol_id, content
                FROM code_chunks
                WHERE snapshot_id = ? AND symbol_id IN ({placeholders})
                """,
                [snapshot_id, *symbol_ids],
            ).fetchall()
        return {row["symbol_id"]: row["content"] for row in rows if row["symbol_id"]}

    def retrieve(
        self,
        query: str,
        *,
        snapshot_id: str,
        graph: nx.MultiDiGraph,
        limit: int = 10,
    ) -> list[RetrievalCandidate]:
        """Retrieve candidate symbols combining exact symbol match, FTS5 BM25, and optional embeddings."""
        exact_idents, keywords = extract_query_terms(query)
        candidates: dict[str, RetrievalCandidate] = {}

        # 1. Exact / suffix / substring identifier matching on graph symbol nodes
        exact_matched_ids: list[str] = []
        for nid, attrs in graph.nodes(data=True):
            if attrs.get("node_kind") != "symbol":
                continue
            qname = attrs.get("qualified_name", "")
            name = attrs.get("name", "")
            qname_lower = qname.lower()
            name_lower = name.lower()

            best_exact = 0.0
            for ident in exact_idents:
                ident_lower = ident.lower()
                if qname == ident:
                    best_exact = max(best_exact, 10.0)
                elif qname_lower == ident_lower:
                    best_exact = max(best_exact, 9.0)
                elif name == ident:
                    best_exact = max(best_exact, 7.5)
                elif name_lower == ident_lower:
                    best_exact = max(best_exact, 6.5)
                elif qname_lower.endswith(f".{ident_lower}"):
                    best_exact = max(best_exact, 6.0)
                elif ident_lower in qname_lower and len(ident_lower) >= 4:
                    best_exact = max(best_exact, 2.5)

            if best_exact > 0.0:
                raw_sym_type = attrs.get("symbol_type")
                candidates[nid] = RetrievalCandidate(
                    symbol_id=nid,
                    qualified_name=qname,
                    name=name,
                    symbol_type=SymbolType(raw_sym_type) if raw_sym_type else None,
                    file_path=attrs.get("file_path") or "",
                    start_line=int(attrs.get("start_line") or 1),
                    end_line=int(attrs.get("end_line") or 1),
                    signature=attrs.get("signature"),
                    content="",
                    exact_score=best_exact,
                )
                exact_matched_ids.append(nid)

        if exact_matched_ids:
            chunk_map = self._load_chunk_by_symbol(snapshot_id, exact_matched_ids)
            for sid, content in chunk_map.items():
                if sid in candidates:
                    candidates[sid].content = content

        # 2. FTS5 text search using extracted keywords + original query
        fts_query_text = " ".join(keywords) if keywords else query
        fts_hits = self.search_store.search(fts_query_text, snapshot_id=snapshot_id, limit=max(limit * 3, 20))

        for hit in fts_hits:
            sid = hit.symbol_id or hit.chunk_id
            if sid in candidates:
                candidates[sid].fts_score = max(candidates[sid].fts_score, hit.score)
                if not candidates[sid].content:
                    candidates[sid].content = hit.content
            elif graph.has_node(sid):
                attrs = graph.nodes[sid]
                raw_sym_type = attrs.get("symbol_type")
                candidates[sid] = RetrievalCandidate(
                    symbol_id=sid,
                    qualified_name=attrs.get("qualified_name", hit.qualified_name),
                    name=attrs.get("name", hit.qualified_name.split(".")[-1]),
                    symbol_type=SymbolType(raw_sym_type) if raw_sym_type else None,
                    file_path=attrs.get("file_path") or hit.file_path,
                    start_line=int(attrs.get("start_line") or hit.start_line),
                    end_line=int(attrs.get("end_line") or hit.end_line),
                    signature=attrs.get("signature"),
                    content=hit.content,
                    fts_score=hit.score,
                )

        # 3. Local or custom semantic embedding reranking
        candidate_list = list(candidates.values())
        if candidate_list:
            q_vec = self.embedding_provider.embed_query(query)
            texts = [f"{c.qualified_name} {c.signature or ''}\n{c.content[:240]}" for c in candidate_list]
            doc_vecs = self.embedding_provider.embed_texts(texts)
            for cand, vec in zip(candidate_list, doc_vecs):
                cand.semantic_score = round(_cosine_similarity(q_vec, vec), 4)

        return candidate_list
