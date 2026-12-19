"""Phase 5 tests for SQLite graph persistence, snapshot recovery, FK integrity, and FTS5 search."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from repomind.config import get_settings
from repomind.contracts import IndexStatus, ParseStatus
from repomind.exceptions import StorageError
from repomind.graph.builder import GraphBuilder
from repomind.graph.resolver import DependencyResolver
from repomind.graph.traversal import GraphTraversal
from repomind.ingestion.repository import RepositoryManager
from repomind.parser.python_parser import PythonParser
from repomind.storage.database import DatabaseManager
from repomind.storage.graph_store import GraphStore
from repomind.storage.repository_store import RepositoryStore
from repomind.storage.search_store import CodeChunkRecord, SearchStore


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _sha256_text(text: str) -> str:
    return f"sha256:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"


def test_graph_save_restart_reload_matches_nodes_edges_and_evidence(tmp_path: Path) -> None:
    repo_dir = tmp_path / "app_repo"
    _write(
        repo_dir / "billing" / "calculator.py",
        "def calculate_total(price: float) -> float:\n    return price * 1.18\n",
    )
    _write(
        repo_dir / "billing" / "service.py",
        """\
from billing.calculator import calculate_total

class InvoiceService:
    def create_invoice(self, price: float) -> float:
        return calculate_total(price)
""",
    )
    _write(
        repo_dir / "tests" / "test_service.py",
        """\
from billing.service import InvoiceService

def test_create_invoice():
    assert InvoiceService.create_invoice(None, 10.0) > 0
""",
    )

    settings = get_settings(data_dir=tmp_path / "data")
    manager = RepositoryManager(settings)
    repo = manager.register_local_repository(repo_dir)
    inventory, stored_files = manager.scan_and_save_inventory(repo.id)

    parsed = PythonParser().parse_repository_files(repo_dir, inventory.eligible_files, repository_id=repo.id)
    resolved = DependencyResolver().resolve(parsed, repository_id=repo.id)
    original_nx = GraphBuilder().build(resolved)

    # Session 1: persist symbols and snapshot in repository SQLite DB
    db_path = settings.get_repository_db_path(repo.id)
    db1 = DatabaseManager(db_path)
    repo_store1 = RepositoryStore(db1)
    graph_store1 = GraphStore(db1)

    graph_store1.save_parsed_symbols(repo.id, parsed)
    snap1 = graph_store1.save_snapshot(repo.id, resolved, commit_sha="abc123", status=IndexStatus.READY)
    assert snap1.graph_version == 1
    assert repo_store1.require_repository(repo.id).active_snapshot_id == snap1.id

    # Re-saving parsed symbols for the same files must not duplicate symbols
    graph_store1.save_parsed_symbols(repo.id, parsed)
    symbols_before = graph_store1.get_symbols_for_repository(repo.id)
    assert len(symbols_before) == sum(len(pf.symbols) for pf in parsed)

    # Simulate complete restart with brand-new DatabaseManager / GraphStore / RepositoryStore
    db2 = DatabaseManager(db_path)
    repo_store2 = RepositoryStore(db2)
    graph_store2 = GraphStore(db2)

    reloaded_repo = repo_store2.require_repository(repo.id)
    assert reloaded_repo.index_status == IndexStatus.READY
    assert reloaded_repo.active_snapshot_id == snap1.id
    assert all(f.parse_status == ParseStatus.PARSED for f in repo_store2.get_file_inventory(repo.id))

    loaded_snap, reloaded_nx = graph_store2.load_networkx_graph(repo.id)
    assert loaded_snap.id == snap1.id
    assert set(reloaded_nx.nodes) == set(original_nx.nodes)
    for nid in original_nx.nodes:
        assert reloaded_nx.nodes[nid] == original_nx.nodes[nid]

    orig_edges = {(u, v, k, tuple(sorted(d.items()))) for u, v, k, d in original_nx.edges(keys=True, data=True)}
    reloaded_edges = {(u, v, k, tuple(sorted(d.items()))) for u, v, k, d in reloaded_nx.edges(keys=True, data=True)}
    assert reloaded_edges == orig_edges

    # Traversal works identically on reloaded graph
    id_by_qname = {d["qualified_name"]: n for n, d in reloaded_nx.nodes(data=True)}
    traversal = GraphTraversal()
    incoming, _ = traversal.get_direct_dependencies(
        reloaded_nx,
        id_by_qname["billing.calculator.calculate_total"],
        direction="incoming",
    )
    assert len(incoming) == 1
    assert incoming[0].evidence_file_path == "billing/service.py"
    assert incoming[0].evidence_line == 5


def test_snapshot_isolation_failed_candidate_and_rollback(tmp_path: Path) -> None:
    repo_dir = tmp_path / "versioned_repo"
    _write(repo_dir / "mod.py", "def v1_func():\n    return 1\n")

    settings = get_settings(data_dir=tmp_path / "data")
    manager = RepositoryManager(settings)
    repo = manager.register_local_repository(repo_dir)
    inventory, _ = manager.scan_and_save_inventory(repo.id)

    db = DatabaseManager(settings.get_repository_db_path(repo.id))
    repo_store = RepositoryStore(db)
    graph_store = GraphStore(db)

    parsed_v1 = PythonParser().parse_repository_files(repo_dir, inventory.eligible_files, repository_id=repo.id)
    resolved_v1 = DependencyResolver().resolve(parsed_v1, repository_id=repo.id)
    snap_v1 = graph_store.save_snapshot(repo.id, resolved_v1, commit_sha="commit-1", activate=True)

    # Modify source for v2
    _write(repo_dir / "mod.py", "def v2_func():\n    return 2\n")
    inv_v2, _ = manager.scan_and_save_inventory(repo.id)
    parsed_v2 = PythonParser().parse_repository_files(repo_dir, inv_v2.eligible_files, repository_id=repo.id)
    resolved_v2 = DependencyResolver().resolve(parsed_v2, repository_id=repo.id)

    # Save candidate v2 WITHOUT activating yet: active snapshot must remain v1
    snap_v2_candidate = graph_store.save_snapshot(
        repo.id,
        resolved_v2,
        commit_sha="commit-2",
        activate=False,
    )
    assert snap_v2_candidate.graph_version == 2
    assert snap_v2_candidate.status == IndexStatus.INDEXING
    assert repo_store.require_repository(repo.id).active_snapshot_id == snap_v1.id

    # Activate v2
    graph_store.activate_snapshot(repo.id, snap_v2_candidate.id, status=IndexStatus.READY)
    assert repo_store.require_repository(repo.id).active_snapshot_id == snap_v2_candidate.id
    _, g2 = graph_store.load_networkx_graph(repo.id)
    qnames_v2 = {d["qualified_name"] for _, d in g2.nodes(data=True)}
    assert "mod.v2_func" in qnames_v2
    assert "mod.v1_func" not in qnames_v2

    # Previous snapshot v1 remains 100% recoverable!
    _, g1_recovered = graph_store.load_networkx_graph(repo.id, snapshot_id=snap_v1.id)
    qnames_v1 = {d["qualified_name"] for _, d in g1_recovered.nodes(data=True)}
    assert "mod.v1_func" in qnames_v1
    assert "mod.v2_func" not in qnames_v1

    # Rollback active pointer back to v1
    graph_store.activate_snapshot(repo.id, snap_v1.id)
    assert repo_store.require_repository(repo.id).active_snapshot_id == snap_v1.id


def test_foreign_key_constraints_and_fts5_snapshot_search(tmp_path: Path) -> None:
    repo_dir = tmp_path / "search_repo"
    _write(
        repo_dir / "billing.py",
        "def calculate_invoice_total(amount):\n    return amount * 1.18\n",
    )

    settings = get_settings(data_dir=tmp_path / "data")
    manager = RepositoryManager(settings)
    repo = manager.register_local_repository(repo_dir)
    inventory, stored_files = manager.scan_and_save_inventory(repo.id)

    db = DatabaseManager(settings.get_repository_db_path(repo.id))
    graph_store = GraphStore(db)
    search_store = SearchStore(db)

    # Foreign key check: inserting snapshot for nonexistent repository fails with StorageError
    with pytest.raises(StorageError):
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO snapshots (id, repository_id, commit_sha, graph_version, status, created_at) "
                "VALUES ('bad-snap', 'missing-repo', NULL, 1, 'READY', '2026-01-01T00:00:00Z')"
            )

    parsed = PythonParser().parse_repository_files(repo_dir, inventory.eligible_files, repository_id=repo.id)
    graph_store.save_parsed_symbols(repo.id, parsed)
    resolved = DependencyResolver().resolve(parsed, repository_id=repo.id)
    snap1 = graph_store.save_snapshot(repo.id, resolved)
    snap2 = graph_store.save_snapshot(repo.id, resolved)

    sym = parsed[0].symbols[0]
    file_id = stored_files[0].id
    chunk_text_v1 = "def calculate_invoice_total(amount):\n    return amount * 1.18"
    chunk_text_v2 = "def calculate_invoice_total(amount):\n    return amount * 1.20"

    search_store.replace_snapshot_chunks(
        snap1.id,
        [
            CodeChunkRecord(
                id=f"chunk-{sym.id}",
                snapshot_id=snap1.id,
                symbol_id=sym.id,
                file_id=file_id,
                qualified_name=sym.qualified_name,
                file_path=sym.file_path,
                start_line=sym.start_line,
                end_line=sym.end_line,
                content=chunk_text_v1,
                content_hash=_sha256_text(chunk_text_v1),
            )
        ],
    )
    search_store.replace_snapshot_chunks(
        snap2.id,
        [
            CodeChunkRecord(
                id=f"chunk-{sym.id}",
                snapshot_id=snap2.id,
                symbol_id=sym.id,
                file_id=file_id,
                qualified_name=sym.qualified_name,
                file_path=sym.file_path,
                start_line=sym.start_line,
                end_line=sym.end_line,
                content=chunk_text_v2,
                content_hash=_sha256_text(chunk_text_v2),
            )
        ],
    )

    # Punctuation-safe FTS5 query scoped strictly to snap1 vs snap2
    hits_v1 = search_store.search("billing.calculate_invoice_total (1.18)?", snapshot_id=snap1.id)
    hits_v2 = search_store.search("billing.calculate_invoice_total", snapshot_id=snap2.id)

    assert len(hits_v1) == 1
    assert hits_v1[0].snapshot_id == snap1.id
    assert "1.18" in hits_v1[0].content

    assert len(hits_v2) == 1
    assert hits_v2[0].snapshot_id == snap2.id
    assert "1.20" in hits_v2[0].content
