"""Phase 9 tests for Git diff inspection, debounced watcher, change classification, and incremental sync."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

import pytest

from repomind.changes.git_diff import GitDiffInspector
from repomind.changes.watcher import DebouncedChangeQueue
from repomind.config import get_settings
from repomind.contracts import IndexStatus
from repomind.services import RepoMindService
from repomind.storage.database import DatabaseManager
from repomind.storage.graph_store import GraphStore


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _graph_signature(service: RepoMindService, repo_id: str) -> tuple[set[tuple], set[tuple]]:
    """Extract canonical node and edge tuples from active snapshot for parity comparisons."""
    db = DatabaseManager(service.settings.get_repository_db_path(repo_id))
    _, nx_graph = GraphStore(db).load_networkx_graph(repo_id)

    nodes = {
        (
            nid,
            attrs["node_kind"],
            attrs["qualified_name"],
            attrs["symbol_type"],
            attrs["file_path"],
            attrs["start_line"],
            attrs["end_line"],
            attrs["signature"],
        )
        for nid, attrs in nx_graph.nodes(data=True)
    }
    edges = {
        (
            d["source_id"],
            d["target_id"],
            d["relationship"],
            d["resolution"],
            d["evidence_file_path"],
            d["evidence_line"],
            d["expression"],
        )
        for _u, _v, _k, d in nx_graph.edges(keys=True, data=True)
    }
    return (nodes, edges)


def _assert_matches_clean_full_reindex(repo_dir: Path, service: RepoMindService, repo_id: str, tmp_root: Path) -> None:
    """Assert incremental graph matches a brand-new full re-index of repo_dir."""
    clean_settings = get_settings(data_dir=tmp_root / f"clean_{time.time_ns()}")
    clean_service = RepoMindService(clean_settings)
    clean_repo = clean_service.register_local_repository(repo_dir)
    clean_service.index_repository(clean_repo.id, force=True)

    inc_nodes, inc_edges = _graph_signature(service, repo_id)
    clean_nodes, clean_edges = _graph_signature(clean_service, clean_repo.id)

    # Compare by qualified_names/attributes and edge semantics (repo IDs differ only if ID hashes differ,
    # wait: _build_repository_id hashes canonical repo_dir, so repo IDs and symbol IDs match too!)
    assert inc_nodes == clean_nodes
    assert inc_edges == clean_edges


def test_debounced_change_queue_coalesces_rapid_edits() -> None:
    batches: list[set[str]] = []
    queue = DebouncedChangeQueue(lambda paths: batches.append(paths), debounce_seconds=0.05)
    try:
        queue.push("billing/calculator.py")
        queue.push("billing\\calculator.py")
        queue.push("billing/service.py")
        time.sleep(0.15)
        assert len(batches) == 1
        assert batches[0] == {"billing/calculator.py", "billing/service.py"}
    finally:
        queue.close()


def test_incremental_sync_matches_clean_reindex_across_all_change_types(tmp_path: Path) -> None:
    repo_dir = tmp_path / "billing_repo"
    _write(
        repo_dir / "billing" / "calculator.py",
        """\
def apply_tax(amount: float) -> float:
    return amount * 1.18


def calculate_total(price: float) -> float:
    return apply_tax(price)
""",
    )
    _write(
        repo_dir / "billing" / "service.py",
        """\
from billing.calculator import calculate_total


def create_invoice(price: float) -> float:
    return calculate_total(price)
""",
    )

    subprocess.run(["git", "init"], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "add", "."], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo_dir), check=True, capture_output=True)

    settings = get_settings(data_dir=tmp_path / "data")
    service = RepoMindService(settings)
    repo = service.register_local_repository(repo_dir)
    service.index_repository(repo.id)

    # 1. Change one function body
    _write(
        repo_dir / "billing" / "calculator.py",
        """\
def apply_tax(amount: float) -> float:
    return amount * 1.20


def calculate_total(price: float) -> float:
    return apply_tax(price)
""",
    )
    sync1 = service.sync_repository_changes(repo.id)
    assert sync1.reparsed_files == ["billing/calculator.py"]
    assert sync1.reused_cached_files == ["billing/service.py"]
    assert any(
        sc.qualified_name == "billing.calculator.apply_tax" and sc.change_kind == "body_modified"
        for sc in sync1.classified_changes.symbol_changes
    )
    _assert_matches_clean_full_reindex(repo_dir, service, repo.id, tmp_path)

    # GitDiffInspector detects the uncommitted modification and line range
    git_changes = GitDiffInspector().get_changed_files(repo_dir)
    assert len(git_changes) == 1
    assert git_changes[0].path == "billing/calculator.py"
    assert git_changes[0].status == "modified"
    assert git_changes[0].changed_lines == [(2, 2)]

    # 2. Change signature + add new function + add import
    _write(
        repo_dir / "billing" / "helpers.py",
        "def round_currency(val: float) -> float:\n    return round(val, 2)\n",
    )
    _write(
        repo_dir / "billing" / "calculator.py",
        """\
from billing.helpers import round_currency


def apply_tax(amount: float, rate: float = 0.20) -> float:
    return round_currency(amount * (1 + rate))


def calculate_total(price: float) -> float:
    return apply_tax(price)


def preview_total(price: float) -> float:
    return calculate_total(price)
""",
    )
    sync2 = service.sync_repository_changes(repo.id)
    assert "billing/helpers.py" in sync2.classified_changes.added_files
    assert "billing/calculator.py" in sync2.classified_changes.import_changes
    kinds = {sc.qualified_name: sc.change_kind for sc in sync2.classified_changes.symbol_changes}
    assert kinds["billing.calculator.apply_tax"] == "signature_modified"
    assert kinds["billing.calculator.preview_total"] == "added"
    assert kinds["billing.helpers.round_currency"] == "added"
    _assert_matches_clean_full_reindex(repo_dir, service, repo.id, tmp_path)

    # 3. Delete function & delete import
    _write(
        repo_dir / "billing" / "calculator.py",
        """\
def apply_tax(amount: float, rate: float = 0.20) -> float:
    return amount * (1 + rate)


def calculate_total(price: float) -> float:
    return apply_tax(price)
""",
    )
    sync3 = service.sync_repository_changes(repo.id)
    kinds3 = {sc.qualified_name: sc.change_kind for sc in sync3.classified_changes.symbol_changes}
    assert kinds3["billing.calculator.preview_total"] == "removed"
    assert "billing/calculator.py" in sync3.classified_changes.import_changes
    _assert_matches_clean_full_reindex(repo_dir, service, repo.id, tmp_path)

    # 4. Rename a file (identical content)
    (repo_dir / "billing" / "helpers.py").rename(repo_dir / "billing" / "rounding.py")
    sync4 = service.sync_repository_changes(repo.id)
    assert sync4.classified_changes.renamed_files == [("billing/helpers.py", "billing/rounding.py")]
    _assert_matches_clean_full_reindex(repo_dir, service, repo.id, tmp_path)

    # 5. Revert changes back to original state
    (repo_dir / "billing" / "rounding.py").unlink()
    subprocess.run(["git", "checkout", "--", "billing/calculator.py"], cwd=str(repo_dir), check=True, capture_output=True)
    sync5 = service.sync_repository_changes(repo.id)
    assert sync5.index_status == IndexStatus.READY
    _assert_matches_clean_full_reindex(repo_dir, service, repo.id, tmp_path)

    # Verify change history & change context reflect recorded events
    events = service.get_change_history(repo.id)
    assert len(events) >= 4


def test_failed_sync_preserves_previous_snapshot_and_marks_stale(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo_dir = tmp_path / "fail_sync_repo"
    _write(repo_dir / "mod.py", "def stable():\n    return 1\n")

    settings = get_settings(data_dir=tmp_path / "data")
    service = RepoMindService(settings)
    repo = service.register_local_repository(repo_dir)
    job = service.index_repository(repo.id)

    _write(repo_dir / "mod.py", "def updated():\n    return 2\n")

    def boom(*_args, **_kwargs):
        raise RuntimeError("Simulated resolver failure")

    monkeypatch.setattr(service.synchronizer.resolver, "resolve", boom)

    with pytest.raises(RuntimeError, match="Simulated resolver failure"):
        service.sync_repository_changes(repo.id)

    status = service.get_index_status(repo.id)
    assert status.index_status == IndexStatus.STALE
    assert status.active_snapshot is not None
    assert status.active_snapshot.id == job.snapshot_id
