"""SQLite FTS5 indexing and search store for symbol-level code chunks."""

from __future__ import annotations

import re
from collections.abc import Sequence

from pydantic import BaseModel, Field

from repomind.storage.database import DatabaseManager

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")


class CodeChunkRecord(BaseModel):
    """Searchable symbol or file code chunk persisted in SQLite and FTS5."""

    id: str = Field(..., min_length=1)
    snapshot_id: str = Field(..., min_length=1)
    symbol_id: str | None = None
    file_id: str = Field(..., min_length=1)
    qualified_name: str = Field(..., min_length=1)
    file_path: str = Field(..., min_length=1)
    start_line: int = Field(..., ge=1)
    end_line: int = Field(..., ge=1)
    content: str
    content_hash: str = Field(..., pattern=r"^sha256:[0-9a-f]{64}$")


class SearchHit(BaseModel):
    """Single FTS5 search hit ordered by BM25 rank."""

    chunk_id: str
    snapshot_id: str
    symbol_id: str | None = None
    qualified_name: str
    file_path: str
    start_line: int
    end_line: int
    content: str
    score: float


def _build_safe_fts_query(raw_query: str) -> str:
    """Convert an arbitrary user query into a safe FTS5 MATCH expression."""
    tokens = _TOKEN_RE.findall(raw_query)
    if not tokens:
        return ""
    # Quote each alphanumeric/underscore token so FTS5 operators cannot trigger syntax errors
    return " OR ".join(f'"{tok}"' for tok in tokens)


class SearchStore:
    """Maintains snapshot-aligned code_chunks and code_chunks_fts indexes."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def replace_snapshot_chunks(
        self,
        snapshot_id: str,
        chunks: Sequence[CodeChunkRecord],
    ) -> int:
        """Atomically replace all indexed code chunks and FTS5 rows for a snapshot."""
        with self.db.connect() as conn:
            conn.execute("DELETE FROM code_chunks_fts WHERE snapshot_id = ?", (snapshot_id,))
            conn.execute("DELETE FROM code_chunks WHERE snapshot_id = ?", (snapshot_id,))

            if chunks:
                conn.executemany(
                    """
                    INSERT INTO code_chunks (
                        id, snapshot_id, symbol_id, file_id, qualified_name,
                        file_path, start_line, end_line, content, content_hash
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            c.id,
                            snapshot_id,
                            c.symbol_id,
                            c.file_id,
                            c.qualified_name,
                            c.file_path,
                            c.start_line,
                            c.end_line,
                            c.content,
                            c.content_hash,
                        )
                        for c in chunks
                    ],
                )
                conn.executemany(
                    """
                    INSERT INTO code_chunks_fts (
                        chunk_id, snapshot_id, symbol_id, qualified_name, file_path, content
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            c.id,
                            snapshot_id,
                            c.symbol_id or "",
                            c.qualified_name,
                            c.file_path,
                            c.content,
                        )
                        for c in chunks
                    ],
                )
        return len(chunks)

    def search(
        self,
        query: str,
        *,
        snapshot_id: str,
        limit: int = 10,
    ) -> list[SearchHit]:
        """Execute an FTS5 BM25 text search scoped strictly to snapshot_id."""
        fts_query = _build_safe_fts_query(query)
        if not fts_query or limit <= 0:
            return []

        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT c.id AS chunk_id,
                       c.snapshot_id,
                       c.symbol_id,
                       c.qualified_name,
                       c.file_path,
                       c.start_line,
                       c.end_line,
                       c.content,
                       bm25(code_chunks_fts) AS bm25_score
                FROM code_chunks_fts
                JOIN code_chunks c
                  ON c.id = code_chunks_fts.chunk_id
                 AND c.snapshot_id = code_chunks_fts.snapshot_id
                WHERE code_chunks_fts MATCH ?
                  AND code_chunks_fts.snapshot_id = ?
                ORDER BY bm25_score ASC, c.qualified_name ASC
                LIMIT ?
                """,
                (fts_query, snapshot_id, limit),
            ).fetchall()

        return [
            SearchHit(
                chunk_id=row["chunk_id"],
                snapshot_id=row["snapshot_id"],
                symbol_id=row["symbol_id"],
                qualified_name=row["qualified_name"],
                file_path=row["file_path"],
                start_line=int(row["start_line"]),
                end_line=int(row["end_line"]),
                content=row["content"],
                # SQLite bm25() returns negative scores where more negative = better match
                score=-float(row["bm25_score"]),
            )
            for row in rows
        ]
