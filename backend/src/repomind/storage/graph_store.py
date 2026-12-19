"""Snapshot-versioned SQLite persistence for symbols, graph nodes, edges, and NetworkX graphs."""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from datetime import datetime

import networkx as nx

from repomind.contracts import (
    ExtractedSymbol,
    GraphEdge,
    GraphNode,
    IndexStatus,
    ParsedFileResult,
    ParseStatus,
    RelationshipType,
    ResolutionType,
    ResolvedGraph,
    SnapshotRecord,
    SymbolType,
    utc_now,
)
from repomind.exceptions import RepositoryNotFoundError, StorageError
from repomind.graph.builder import GraphBuilder
from repomind.storage.database import DatabaseManager


class GraphStore:
    """Persists and restores snapshot-scoped symbols, graph nodes, edges, and MultiDiGraphs."""

    def __init__(self, db: DatabaseManager, builder: GraphBuilder | None = None) -> None:
        self.db = db
        self.builder = builder or GraphBuilder()

    def save_parsed_symbols(
        self,
        repository_id: str,
        parsed_files: Sequence[ParsedFileResult],
    ) -> None:
        """Persist extracted symbols per file and update file parse_status atomically."""
        now_iso = utc_now().isoformat()
        with self.db.connect() as conn:
            file_rows = conn.execute(
                "SELECT id, path FROM files WHERE repository_id = ?",
                (repository_id,),
            ).fetchall()
            file_id_by_path = {row["path"]: row["id"] for row in file_rows}

            for pf in parsed_files:
                file_id = file_id_by_path.get(pf.file_path)
                if file_id is None:
                    continue

                conn.execute(
                    "UPDATE files SET parse_status = ?, updated_at = ? WHERE id = ?",
                    (pf.parse_status.value, now_iso, file_id),
                )

                if pf.parse_status != ParseStatus.PARSED:
                    continue

                # Replace symbols for this re-parsed file without creating duplicates
                conn.execute("DELETE FROM symbols WHERE file_id = ?", (file_id,))
                if pf.symbols:
                    conn.executemany(
                        """
                        INSERT INTO symbols (
                            id, file_id, qualified_name, name, symbol_type, signature,
                            parent_qualified_name, parent_class, bases_json, decorators_json,
                            is_async, is_test, start_line, end_line, content_hash
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        [
                            (
                                sym.id,
                                file_id,
                                sym.qualified_name,
                                sym.name,
                                sym.symbol_type.value,
                                sym.signature,
                                sym.parent_qualified_name,
                                sym.parent_class,
                                json.dumps(sym.bases),
                                json.dumps(sym.decorators),
                                1 if sym.is_async else 0,
                                0,
                                sym.start_line,
                                sym.end_line,
                                sym.content_hash,
                            )
                            for sym in pf.symbols
                        ],
                    )

    def get_symbols_for_repository(self, repository_id: str) -> list[ExtractedSymbol]:
        """Retrieve all stored ExtractedSymbol records for a repository."""
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT s.id, f.path AS file_path, s.qualified_name, s.name, s.symbol_type,
                       s.signature, s.parent_qualified_name, s.parent_class,
                       s.bases_json, s.decorators_json, s.is_async,
                       s.start_line, s.end_line, s.content_hash
                FROM symbols s
                JOIN files f ON s.file_id = f.id
                WHERE f.repository_id = ?
                ORDER BY f.path ASC, s.start_line ASC, s.id ASC
                """,
                (repository_id,),
            ).fetchall()

        return [
            ExtractedSymbol(
                id=row["id"],
                file_path=row["file_path"],
                qualified_name=row["qualified_name"],
                name=row["name"],
                symbol_type=SymbolType(row["symbol_type"]),
                signature=row["signature"],
                parent_qualified_name=row["parent_qualified_name"],
                parent_class=row["parent_class"],
                bases=json.loads(row["bases_json"] or "[]"),
                decorators=json.loads(row["decorators_json"] or "[]"),
                is_async=bool(row["is_async"]),
                start_line=row["start_line"],
                end_line=row["end_line"],
                content_hash=row["content_hash"],
            )
            for row in rows
        ]

    def save_snapshot(
        self,
        repository_id: str,
        resolved_graph: ResolvedGraph,
        *,
        commit_sha: str | None = None,
        status: IndexStatus = IndexStatus.READY,
        activate: bool = True,
    ) -> SnapshotRecord:
        """Validate and persist a candidate graph snapshot, optionally activating it atomically."""
        if resolved_graph.repository_id != repository_id:
            raise StorageError(
                "ResolvedGraph repository_id does not match target repository.",
                details={
                    "expected": repository_id,
                    "actual": resolved_graph.repository_id,
                },
            )

        # Validate structural graph invariants before writing anything to SQLite
        self.builder.build(resolved_graph)

        now = utc_now()
        now_iso = now.isoformat()

        with self.db.connect() as conn:
            repo_row = conn.execute(
                "SELECT id FROM repositories WHERE id = ?",
                (repository_id,),
            ).fetchone()
            if repo_row is None:
                raise RepositoryNotFoundError(
                    f"Cannot save snapshot for unknown repository '{repository_id}'.",
                    details={"repository_id": repository_id},
                )

            version_row = conn.execute(
                "SELECT COALESCE(MAX(graph_version), 0) AS max_ver FROM snapshots WHERE repository_id = ?",
                (repository_id,),
            ).fetchone()
            graph_version = int(version_row["max_ver"]) + 1
            snapshot_id = f"snap-v{graph_version}-{uuid.uuid4().hex[:8]}"

            file_rows = conn.execute(
                "SELECT id, path FROM files WHERE repository_id = ?",
                (repository_id,),
            ).fetchall()
            file_id_by_path = {row["path"]: row["id"] for row in file_rows}

            initial_status = status.value if activate else IndexStatus.INDEXING.value
            conn.execute(
                """
                INSERT INTO snapshots (id, repository_id, commit_sha, graph_version, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (snapshot_id, repository_id, commit_sha, graph_version, initial_status, now_iso),
            )

            if resolved_graph.nodes:
                conn.executemany(
                    """
                    INSERT INTO graph_nodes (
                        snapshot_id, id, node_kind, qualified_name, name, symbol_type,
                        file_path, start_line, end_line, signature, parent_class, is_test
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            snapshot_id,
                            node.id,
                            node.node_kind,
                            node.qualified_name,
                            node.name,
                            node.symbol_type.value if node.symbol_type else None,
                            node.file_path,
                            node.start_line,
                            node.end_line,
                            node.signature,
                            node.parent_class,
                            1 if node.is_test else 0,
                        )
                        for node in resolved_graph.nodes
                    ],
                )

            if resolved_graph.edges:
                conn.executemany(
                    """
                    INSERT INTO edges (
                        snapshot_id, id, source_id, target_id, relationship, resolution,
                        evidence_file_id, evidence_file_path, evidence_line, confidence, expression,
                        resolution_category
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            snapshot_id,
                            edge.id,
                            edge.source_id,
                            edge.target_id,
                            edge.relationship.value,
                            edge.resolution.value,
                            file_id_by_path.get(edge.evidence_file_path or ""),
                            edge.evidence_file_path,
                            edge.evidence_line,
                            edge.confidence,
                            edge.expression,
                            edge.resolution_category,
                        )
                        for edge in resolved_graph.edges
                    ],
                )

            if activate:
                conn.execute(
                    """
                    UPDATE repositories
                    SET active_snapshot_id = ?,
                        index_status = ?,
                        commit_sha = COALESCE(?, commit_sha),
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (snapshot_id, status.value, commit_sha, now_iso, repository_id),
                )

        return SnapshotRecord(
            id=snapshot_id,
            repository_id=repository_id,
            commit_sha=commit_sha,
            graph_version=graph_version,
            status=IndexStatus(initial_status),
            created_at=now,
        )

    def activate_snapshot(
        self,
        repository_id: str,
        snapshot_id: str,
        *,
        status: IndexStatus = IndexStatus.READY,
    ) -> SnapshotRecord:
        """Promote an existing validated snapshot to be the repository's active snapshot."""
        now_iso = utc_now().isoformat()
        with self.db.connect() as conn:
            snap_row = conn.execute(
                """
                SELECT id, repository_id, commit_sha, graph_version, status, created_at
                FROM snapshots
                WHERE id = ? AND repository_id = ?
                """,
                (snapshot_id, repository_id),
            ).fetchone()
            if snap_row is None:
                raise StorageError(
                    f"Snapshot '{snapshot_id}' not found for repository '{repository_id}'.",
                    details={"repository_id": repository_id, "snapshot_id": snapshot_id},
                )

            conn.execute(
                "UPDATE snapshots SET status = ? WHERE id = ?",
                (status.value, snapshot_id),
            )
            conn.execute(
                """
                UPDATE repositories
                SET active_snapshot_id = ?,
                    index_status = ?,
                    commit_sha = COALESCE(?, commit_sha),
                    updated_at = ?
                WHERE id = ?
                """,
                (snapshot_id, status.value, snap_row["commit_sha"], now_iso, repository_id),
            )

        return SnapshotRecord(
            id=snap_row["id"],
            repository_id=snap_row["repository_id"],
            commit_sha=snap_row["commit_sha"],
            graph_version=int(snap_row["graph_version"]),
            status=status,
            created_at=datetime.fromisoformat(snap_row["created_at"]),
        )

    def get_snapshot(self, snapshot_id: str) -> SnapshotRecord | None:
        """Retrieve snapshot metadata by ID."""
        with self.db.connect() as conn:
            row = conn.execute(
                """
                SELECT id, repository_id, commit_sha, graph_version, status, created_at
                FROM snapshots
                WHERE id = ?
                """,
                (snapshot_id,),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_snapshot(row)

    def get_active_snapshot(self, repository_id: str) -> SnapshotRecord | None:
        """Return the active SnapshotRecord for repository_id, or None if not yet indexed."""
        with self.db.connect() as conn:
            row = conn.execute(
                """
                SELECT s.id, s.repository_id, s.commit_sha, s.graph_version, s.status, s.created_at
                FROM repositories r
                JOIN snapshots s ON r.active_snapshot_id = s.id
                WHERE r.id = ?
                """,
                (repository_id,),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_snapshot(row)

    def list_snapshots(self, repository_id: str) -> list[SnapshotRecord]:
        """List all snapshots for a repository ordered from oldest to newest version."""
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, repository_id, commit_sha, graph_version, status, created_at
                FROM snapshots
                WHERE repository_id = ?
                ORDER BY graph_version ASC
                """,
                (repository_id,),
            ).fetchall()
        return [self._row_to_snapshot(row) for row in rows]

    def load_resolved_graph(
        self,
        repository_id: str,
        *,
        snapshot_id: str | None = None,
    ) -> tuple[SnapshotRecord, ResolvedGraph]:
        """Load nodes and edges for the active (or specified) snapshot into a ResolvedGraph."""
        snapshot = (
            self.get_snapshot(snapshot_id)
            if snapshot_id is not None
            else self.get_active_snapshot(repository_id)
        )
        if snapshot is None or snapshot.repository_id != repository_id:
            raise StorageError(
                f"No active or matching snapshot found for repository '{repository_id}'.",
                details={"repository_id": repository_id, "snapshot_id": snapshot_id},
            )

        with self.db.connect() as conn:
            node_rows = conn.execute(
                """
                SELECT id, node_kind, qualified_name, name, symbol_type,
                       file_path, start_line, end_line, signature, parent_class, is_test
                FROM graph_nodes
                WHERE snapshot_id = ?
                ORDER BY node_kind ASC, qualified_name ASC, id ASC
                """,
                (snapshot.id,),
            ).fetchall()

            edge_rows = conn.execute(
                """
                SELECT id, source_id, target_id, relationship, resolution,
                       evidence_file_path, evidence_line, confidence, expression,
                       resolution_category
                FROM edges
                WHERE snapshot_id = ?
                ORDER BY COALESCE(evidence_file_path, '') ASC, COALESCE(evidence_line, 0) ASC, id ASC
                """,
                (snapshot.id,),
            ).fetchall()

        nodes = [
            GraphNode(
                id=row["id"],
                node_kind=row["node_kind"],
                qualified_name=row["qualified_name"],
                name=row["name"],
                symbol_type=SymbolType(row["symbol_type"]) if row["symbol_type"] else None,
                file_path=row["file_path"],
                start_line=row["start_line"],
                end_line=row["end_line"],
                signature=row["signature"],
                parent_class=row["parent_class"],
                is_test=bool(row["is_test"]),
            )
            for row in node_rows
        ]

        edges = [
            GraphEdge(
                id=row["id"],
                source_id=row["source_id"],
                target_id=row["target_id"],
                relationship=RelationshipType(row["relationship"]),
                resolution=ResolutionType(row["resolution"]),
                evidence_file_path=row["evidence_file_path"],
                evidence_line=row["evidence_line"],
                confidence=float(row["confidence"]) if row["confidence"] is not None else 1.0,
                expression=row["expression"],
                resolution_category=row["resolution_category"],
            )
            for row in edge_rows
        ]
        unresolved_count = sum(1 for e in edges if e.resolution != ResolutionType.RESOLVED)

        resolved = ResolvedGraph(
            repository_id=repository_id,
            nodes=nodes,
            edges=edges,
            unresolved_count=unresolved_count,
        )
        return (snapshot, resolved)

    def load_networkx_graph(
        self,
        repository_id: str,
        *,
        snapshot_id: str | None = None,
    ) -> tuple[SnapshotRecord, nx.MultiDiGraph]:
        """Reload a persisted snapshot from SQLite into a validated NetworkX MultiDiGraph."""
        snapshot, resolved = self.load_resolved_graph(repository_id, snapshot_id=snapshot_id)
        nx_graph = self.builder.build(resolved)
        return (snapshot, nx_graph)

    @staticmethod
    def _row_to_snapshot(row) -> SnapshotRecord:
        return SnapshotRecord(
            id=row["id"],
            repository_id=row["repository_id"],
            commit_sha=row["commit_sha"],
            graph_version=int(row["graph_version"]),
            status=IndexStatus(row["status"]),
            created_at=datetime.fromisoformat(row["created_at"]),
        )
